"""Log every MQTT message under the tank base with the Pi receive time (JSON lines), for latency and loss checks.

    cat tools/capture_mqtt.py | docker exec -i coreiot-bridge-bridge-1 python - 1500 > /tmp/cap.jsonl
    python tools/analyse_capture.py /tmp/cap.jsonl
"""
import json, os, sys, time
import paho.mqtt.client as mqtt
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60
out = sys.stdout
def on_connect(c, u, f, rc, p=None):
    c.subscribe("aquarium/v1/tank_01/#")
def on_message(c, u, m):
    t = time.time()
    try:
        j = json.loads(m.payload)
    except Exception:
        j = m.payload.decode(errors="replace")[:80]
    if not isinstance(j, dict):
        j = {"raw": j}
    keep = {k: j.get(k) for k in ("uptime_s", "uptime_ms", "seq", "water_temperature_c", "raw_cm", "median_cm",
                                  "distance_raw_cm", "distance_cm", "fan", "fan_status", "fan_pi_i", "fan_error_c",
                                  "cool_rate_c_per_h", "fan_target_rate_c_per_h", "ip", "current_fw_version",
                                  "temperature_c", "humidity", "raw", "level_mv") if k in j}
    out.write(json.dumps({"t": round(t, 3), "topic": m.topic, "retain": m.retain, "len": len(m.payload), **keep}) + "\n")
    out.flush()
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])
c.on_connect = on_connect
c.on_message = on_message
c.connect(os.environ.get("MQTT_HOST", "mosquitto"), int(os.environ.get("MQTT_PORT", 1883)), 30)
c.loop_start()
time.sleep(DUR)
c.loop_stop()
