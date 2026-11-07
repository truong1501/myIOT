"""Aquarium web dashboard for the Raspberry Pi.

- Reads node state/settings from MQTT (retained settings, periodic state).
- Sends commands to the ESP32 node over MQTT; the node enforces all safety rules
  (overflow cut, full level, per-phase timeout) and reports refusals in state.cmd.
- Schedules the Tuya aquarium light through the Home Assistant REST API.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import threading
import time
from datetime import datetime
from functools import wraps
from zoneinfo import ZoneInfo

import paho.mqtt.client as mqtt
import requests
from flask import Flask, Response, jsonify, request, send_from_directory

from lights import LightScheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aquarium-web")


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise SystemExit(f"missing environment variable {name} (see .env.example)")
    return value


TANK_ID = env("TANK_ID", "tank_01")
BASE = f"aquarium/v1/{TANK_ID}"
TZ = ZoneInfo(env("TZ", "Asia/Ho_Chi_Minh"))
WEB_PASSWORD = env("WEB_PASSWORD")
HA_URL = env("HA_URL").rstrip("/")
HA_TOKEN = env("HA_TOKEN")
DATA_DIR = env("DATA_DIR", "/data")
COMMAND_TIMEOUT_S = 4.0
CONTROL_NAMES = {"pump_in", "pump_out", "fan"}

if len(WEB_PASSWORD) < 8:
    raise SystemExit("WEB_PASSWORD must be at least 8 characters")


# ---------------------------------------------------------------- node store
class NodeStore:
    def __init__(self):
        self.cond = threading.Condition()
        self.nodes: dict[str, dict] = {}
        self.mqtt_connected = False

    def update(self, device_id: str, kind: str, value):
        with self.cond:
            node = self.nodes.setdefault(device_id, {"device_id": device_id})
            node[kind] = value
            if kind == "state":
                node["last_seen"] = time.time()
            self.cond.notify_all()

    def current(self) -> dict | None:
        """The node that reported state most recently (one node per tank today)."""
        with self.cond:
            seen = [n for n in self.nodes.values() if "last_seen" in n]
            return dict(max(seen, key=lambda n: n["last_seen"])) if seen else None

    def wait_command(self, device_id: str, after_seq: int, timeout: float):
        deadline = time.time() + timeout
        with self.cond:
            while True:
                cmd = self.nodes.get(device_id, {}).get("state", {}).get("cmd", {})
                if cmd.get("seq", 0) > after_seq:
                    return cmd
                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                self.cond.wait(remaining)


store = NodeStore()


def on_connect(client, _userdata, _flags, reason_code, _props):
    store.mqtt_connected = not reason_code.is_failure
    if reason_code.is_failure:
        log.error("MQTT connect refused: %s", reason_code)
        return
    log.info("MQTT connected")
    client.subscribe([(f"{BASE}/nodes/+/state", 1), (f"{BASE}/nodes/+/settings", 1),
                      (f"{BASE}/nodes/+/status", 1)])


def on_disconnect(_client, _userdata, _flags, reason_code, _props):
    store.mqtt_connected = False
    log.warning("MQTT disconnected: %s", reason_code)


def on_message(_client, _userdata, msg):
    parts = msg.topic.split("/")  # aquarium/v1/<tank>/nodes/<id>/<kind>
    if len(parts) != 6:
        return
    device_id, kind = parts[4], parts[5]
    try:
        value = msg.payload.decode() if kind == "status" else json.loads(msg.payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        log.warning("bad payload on %s", msg.topic)
        return
    store.update(device_id, kind, value)


mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"aquarium-web-{TANK_ID}")
mqttc.username_pw_set(env("MQTT_USER", "aquarium_web"), env("MQTT_PASSWORD"))
mqttc.on_connect = on_connect
mqttc.on_disconnect = on_disconnect
mqttc.on_message = on_message
mqttc.reconnect_delay_set(1, 30)


def send_command(name: str, payload: str):
    """Publish set/<name> and wait for the node to echo the outcome in state.cmd."""
    node = store.current()
    if not node:
        return {"ok": False, "error": "NODE_OFFLINE"}, 503
    if not store.mqtt_connected:
        return {"ok": False, "error": "MQTT_DISCONNECTED"}, 503
    before = node.get("state", {}).get("cmd", {}).get("seq", 0)
    info = mqttc.publish(f"{BASE}/nodes/{node['device_id']}/set/{name}", payload, qos=1)
    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        return {"ok": False, "error": "PUBLISH_FAILED"}, 502
    cmd = store.wait_command(node["device_id"], before, COMMAND_TIMEOUT_S)
    if cmd is None:
        return {"ok": False, "error": "NO_REPLY (node busy or ACL missing)"}, 504
    if cmd.get("error"):
        return {"ok": False, "error": cmd["error"]}, 409
    return {"ok": True}, 200


# ------------------------------------------------------------ home assistant
def ha_switch(entity_id: str, on: bool) -> None:
    r = requests.post(f"{HA_URL}/api/services/homeassistant/turn_{'on' if on else 'off'}",
                      headers={"Authorization": f"Bearer {HA_TOKEN}"},
                      json={"entity_id": entity_id}, timeout=8)
    r.raise_for_status()


def ha_lights() -> list[dict]:
    r = requests.get(f"{HA_URL}/api/states", headers={"Authorization": f"Bearer {HA_TOKEN}"}, timeout=8)
    r.raise_for_status()
    return sorted(({"entity_id": s["entity_id"],
                    "name": s.get("attributes", {}).get("friendly_name", s["entity_id"]),
                    "state": s["state"]}
                   for s in r.json() if s["entity_id"].split(".")[0] in ("light", "switch")),
                  key=lambda x: x["name"].lower())


scheduler = LightScheduler(os.path.join(DATA_DIR, "lights.json"), ha_switch, lambda: datetime.now(TZ))

# ----------------------------------------------------------------------- web
app = Flask(__name__, static_folder="static")


def auth_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        a = request.authorization
        if not a or a.username != "admin" or not hmac.compare_digest(a.password or "", WEB_PASSWORD):
            return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Aquarium"'})
        return fn(*args, **kwargs)
    return wrapper


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@app.get("/")
@auth_required
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/status")
@auth_required
def status():
    node = store.current()
    if node:
        node["age_s"] = round(time.time() - node.pop("last_seen"), 1)
    return jsonify(node=node, mqtt=store.mqtt_connected, now=datetime.now(TZ).strftime("%H:%M"),
                   lights=scheduler.entries, light_events=scheduler.events)


@app.post("/api/node/control")
@auth_required
def node_control():
    b = body()
    name, value = str(b.get("name", "")), str(b.get("value", ""))
    if name not in CONTROL_NAMES or len(value) > 8:
        return jsonify(ok=False, error="BAD_REQUEST"), 400
    result, code = send_command(name, value)
    return jsonify(result), code


@app.post("/api/node/water_change")
@auth_required
def node_water_change():
    b = body()
    if b.get("action") not in ("change", "drain", "fill", "stop"):
        return jsonify(ok=False, error="BAD_ACTION"), 400
    result, code = send_command("water_change", json.dumps(b))
    return jsonify(result), code


@app.post("/api/node/settings")
@auth_required
def node_settings():
    b = body()
    if not b:
        return jsonify(ok=False, error="BAD_REQUEST"), 400
    result, code = send_command("settings", json.dumps(b))
    return jsonify(result), code


@app.get("/api/ha/lights")
@auth_required
def list_ha_lights():
    try:
        return jsonify(ha_lights())
    except requests.RequestException as e:
        return jsonify(ok=False, error=f"Home Assistant: {e}"), 502


@app.put("/api/lights")
@auth_required
def put_lights():
    try:
        return jsonify(ok=True, lights=scheduler.replace(request.get_json(silent=True)))
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400


@app.post("/api/lights/switch")
@auth_required
def switch_light():
    b = body()
    entity = str(b.get("entity_id", ""))
    if entity not in {e["entity_id"] for e in scheduler.entries}:
        return jsonify(ok=False, error="đèn chưa có trong lịch"), 400
    try:
        scheduler.set_now(entity, bool(b.get("on")))
    except requests.RequestException as e:
        return jsonify(ok=False, error=f"Home Assistant: {e}"), 502
    return jsonify(ok=True)


def main():
    from waitress import serve

    os.makedirs(DATA_DIR, exist_ok=True)
    mqttc.connect_async(env("MQTT_HOST"), int(env("MQTT_PORT", "1883")), keepalive=30)
    mqttc.loop_start()
    stop = threading.Event()
    threading.Thread(target=scheduler.run_forever, args=(stop,), daemon=True, name="lights").start()
    port = int(env("WEB_PORT", "8080"))
    log.info("serving on :%d", port)
    serve(app, host="0.0.0.0", port=port, threads=8)


if __name__ == "__main__":
    main()
