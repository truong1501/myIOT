"""Fan duty step test for model identification (report section 4.4). Runs inside the coreiot-bridge container.

    docker cp tools/fan_step_test.py coreiot-bridge-bridge-1:/tmp/
    docker exec -d coreiot-bridge-bridge-1 sh -c "python /tmp/fan_step_test.py 40:55 60:55 > /tmp/fanstep.log 2>&1"

Reads the node's current fan settings, holds each duty for the given minutes in fixed mode, then puts back the saved
fan_mode and fan_fixed_duty and checks the node reports them. Logs every MQTT message under the tank base as JSON
lines. Stops early and restores if the water leaves [24, 29.5] °C, the temperature sensor fails, the overflow probe
trips, a water change or pump starts, or the node goes silent for 60 s. The pumps are never commanded.

Second safety net, in case the test process dies (container restart):
    docker exec -d coreiot-bridge-bridge-1 sh -c "python /tmp/fan_step_test.py backup 7500 >> /tmp/fanstep.log 2>&1"
waits that many seconds, and if the node is still in fixed mode at a test duty, puts back the saved settings.
"""
import json
import os
import signal
import sys
import threading
import time

import paho.mqtt.client as mqtt

BASE = "aquarium/v1/tank_01"
NODE = os.environ.get("FANSTEP_NODE", "aquanode_a02b18ebd724")
T_MIN, T_MAX = 24.0, 29.5
BACKUP = sys.argv[1:2] == ["backup"]
STEPS = [] if BACKUP else [(int(a), float(b)) for a, b in (s.split(":") for s in sys.argv[1:])] or [(40, 55), (60, 55)]
LOG = open(os.environ.get("FANSTEP_LOG", "/tmp/fanstep.jsonl"), "a", buffering=1)

lock = threading.Condition()
node = {"id": None, "state": None, "settings": None, "status": None, "last": 0.0}


def log(kind, **kw):
    LOG.write(json.dumps({"t": round(time.time(), 3), "kind": kind, **kw}) + "\n")
    print(kind, kw, flush=True)


def on_connect(c, u, f, rc, p=None):
    c.subscribe(BASE + "/#")


def on_message(c, u, m):
    try:
        body = json.loads(m.payload)
    except ValueError:
        body = m.payload.decode(errors="replace")
    if not BACKUP:
        LOG.write(json.dumps({"t": round(time.time(), 3), "topic": m.topic, "retain": m.retain, "body": body}) + "\n")
    parts = m.topic.split("/")
    # only the live board: a replaced board leaves retained settings/status (offline) on the broker
    if len(parts) >= 6 and parts[3] == "nodes" and parts[4] == NODE:
        with lock:
            if parts[5] == "state" and isinstance(body, dict):
                node["id"], node["state"] = parts[4], body
                if not m.retain:
                    node["last"] = time.time()
            elif parts[5] == "settings" and isinstance(body, dict):
                node["settings"] = body
            elif parts[5] == "status":
                node["status"] = body
            lock.notify_all()


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])
c.on_connect, c.on_message = on_connect, on_message
c.connect(os.environ.get("MQTT_HOST", "mosquitto"), int(os.environ.get("MQTT_PORT", 1883)), 30)
c.loop_start()


def wait_for(pred, timeout):
    end = time.time() + timeout
    with lock:
        while not pred():
            left = end - time.time()
            if left <= 0:
                return False
            lock.wait(left)
    return True


def unsafe():
    """Reason to stop now, or None."""
    with lock:
        s, last, status = node["state"], node["last"], node["status"]
    if status == "offline":
        return "NODE_OFFLINE"
    if time.time() - last > 60:
        return "NO_STATE_60S"
    t = s.get("water_temperature_c")
    if s.get("temperature_error") or t is None:
        return "TEMP_SENSOR"
    if not T_MIN <= t <= T_MAX:
        return f"WATER_{t}"
    if s.get("overflow"):
        return "OVERFLOW"
    if s.get("pump_in") or s.get("pump_out") or (s.get("wc") or {}).get("phase", "idle") != "idle":
        return "PUMP_OR_WATER_CHANGE"
    return None


def send(name, payload):
    nid = node["id"]
    c.publish(f"{BASE}/nodes/{nid}/set/{name}", payload, qos=1)
    log("send", topic=name, payload=payload)


if BACKUP:
    time.sleep(float(sys.argv[2]))  # messages that arrived meanwhile only update node{}
    saved = [json.loads(line) for line in open(LOG.name) if '"kind": "saved"' in line]
    if not saved or not wait_for(lambda: node["settings"], 30):
        log("backup_skip", reason="nothing saved or no settings")
        sys.exit(0)
    orig, duties = saved[-1]["orig"], saved[-1].get("duties", [])
    st = node["settings"]
    if st.get("fan_mode") == "fixed" and st.get("fan_fixed_duty") in duties:
        c.publish(f"{BASE}/nodes/{saved[-1]['node']}/set/settings", json.dumps(orig), qos=1)
        log("backup_restore", orig=orig)
        time.sleep(3)
    else:
        log("backup_skip", reason="not in test state", fan_mode=st.get("fan_mode"))
    sys.exit(0)

if not wait_for(lambda: node["last"] and node["settings"], 60):
    log("abort", reason="NO_STATE_OR_SETTINGS")
    sys.exit(1)
orig = {"fan_mode": node["settings"]["fan_mode"], "fan_fixed_duty": node["settings"]["fan_fixed_duty"]}
log("saved", node=node["id"], orig=orig, duties=[d for d, _ in STEPS], settings=node["settings"])
reason = unsafe()
if reason:
    log("abort", reason="precheck " + reason)
    sys.exit(1)

restored = False


def restore(why):
    global restored
    if restored:
        return
    restored = True
    payload = json.dumps(orig)
    for attempt in range(5):
        send("settings", payload)
        ok = wait_for(lambda: node["settings"].get("fan_mode") == orig["fan_mode"]
                      and node["settings"].get("fan_fixed_duty") == orig["fan_fixed_duty"]
                      and node["state"].get("fan_mode") == orig["fan_mode"], 30)
        if ok:
            log("restored", why=why, settings={k: node["settings"].get(k) for k in orig},
                state_fan_mode=node["state"].get("fan_mode"), fan=node["state"].get("fan"))
            return
    log("restore_failed", why=why)


signal.signal(signal.SIGTERM, lambda *a: (restore("SIGTERM"), sys.exit(0)))
why = "DONE"
try:
    for duty, minutes in STEPS:
        send("fan", str(duty))
        if not wait_for(lambda: node["state"].get("fan") == duty and node["state"].get("fan_mode") == "fixed", 40):
            why = f"NO_ACK_{duty}"
            break
        log("step", duty=duty, minutes=minutes, water=node["state"].get("water_temperature_c"))
        end = time.time() + minutes * 60
        while time.time() < end:
            time.sleep(5)
            reason = unsafe()
            if reason:
                why = reason
                break
        if why != "DONE":
            break
finally:
    log("stop", why=why)
    restore(why)
    time.sleep(3)
    c.loop_stop()
