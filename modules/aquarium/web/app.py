"""Aquarium web page on the Raspberry Pi (port 8080): the basics and every hub setting, for someone who does not
flash firmware or edit files on the Pi.

- Status: water temperature, AquaNode online/offline, its firmware and a link to its own page (all tank details and
  pump/fan control live there), the Tuya sockets (read only here).
- Automation schedule: on/off times for the aquarium light, CO2 and other allowed sockets/lights via Home Assistant.
  The filter, the heater and the IoT power socket are never scheduled.
- Jarvis: prompt, provider/model/voice, memory and learned profile (jarvis_settings.py).
- API keys and tokens of the hub services, masked, replaced in place (secrets_store.py).
- Saving restarts only the service concerned (apply.py + deploy/apply.sh) and the page shows the outcome.
- AI data: the aqua-ai files, model and last prediction, plus a date-range chart and CSV export of the 1-minute
  dataset, read only (ai_data.py; replaces the separate download page on port 8090 for people).
- Flash firmware: upload a signed AquaNode image, checked here, then handed to coreiot-bridge, which runs its usual
  OTA job (fw_upload.py; the node checks it again and rolls back on a failed self-test).
- Login admin / admin until changed at the bottom of the page (auth.py).
"""
from __future__ import annotations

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

from apply import Apply
from auth import Credentials
from jarvis_settings import JarvisSettings
from lights import LightScheduler, validate_schedule
from ai_data import AiData, content_type
from fw_upload import MAX_FILE, Flasher, FirmwareError
from secrets_store import SecretStore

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
HA_URL = env("HA_URL").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "")  # may be empty on a fresh install: set it on the page
DATA_DIR = env("DATA_DIR", "/data")
NODE_STALE_S = 60.0  # the node sends state every 10 s by default
SOCKET_LABELS = {"filter": "Lọc nước", "light": "Đèn hồ", "heater": "Sưởi", "co2": "Sủi CO2",
                 "iotpower": "Nguồn thiết bị IoT"}
# Same format as the CoreIOT bridge: name=entity pairs.
SOCKETS = [tuple(p.split("=", 1)) for p in env(
    "SOCKETS", "filter=switch.aquarium_socket_outlet_1,light=switch.aquarium_socket_outlet_2,"
               "heater=switch.aquarium_socket_outlet_3,co2=switch.aquarium_socket_outlet_4,"
               "iotpower=switch.work_desk_aquarium_socket_outlet_5").split(",") if "=" in p]
# Never on a timer: the filter and the heater must stay on, the IoT socket powers the AquaNode itself.
BLOCKED = {e for n, e in SOCKETS if n in env("SCHEDULE_BLOCKED", "filter,heater,iotpower").split(",")}


# ---------------------------------------------------------------- node store
class NodeStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.nodes: dict[str, dict] = {}
        self.mqtt_connected = False

    def update(self, device_id: str, kind: str, value):
        with self.lock:
            node = self.nodes.setdefault(device_id, {"device_id": device_id})
            node[kind] = value
            if kind == "state":
                node["last_seen"] = time.time()

    def summary(self) -> dict | None:
        """The node that reported state most recently (one node per tank today), reduced to the basics."""
        with self.lock:
            seen = [n for n in self.nodes.values() if "last_seen" in n]
            if not seen:
                return None
            n = max(seen, key=lambda x: x["last_seen"])
            state, fw = n.get("state") or {}, n.get("fw") or {}
            age = time.time() - n["last_seen"]
            return {"device_id": n["device_id"], "online": n.get("status") == "online" and age < NODE_STALE_S,
                    "age_s": round(age, 1), "temperature_c": state.get("water_temperature_c"),
                    "temperature_error": state.get("temperature_error"), "overflow": bool(state.get("overflow")),
                    "fw_version": fw.get("current_fw_version"), "fw_title": fw.get("current_fw_title"),
                    "ip": fw.get("ip") or "",
                    "pumps_running": bool(state.get("pump_in") or state.get("pump_out")),
                    "ota": n.get("ota") or None}


store = NodeStore()


def on_connect(client, _userdata, _flags, reason_code, _props):
    store.mqtt_connected = not reason_code.is_failure
    if reason_code.is_failure:
        log.error("MQTT connect refused: %s", reason_code)
        return
    log.info("MQTT connected")
    client.subscribe([(f"{BASE}/nodes/+/{k}", 1) for k in ("state", "status", "fw", "ota")])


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
mqttc.username_pw_set(env("MQTT_USER", "aquarium_web"), os.environ.get("MQTT_PASSWORD", ""))
mqttc.on_connect = on_connect
mqttc.on_disconnect = on_disconnect
mqttc.on_message = on_message
mqttc.reconnect_delay_set(1, 30)


# ------------------------------------------------------------ home assistant
def ha_headers() -> dict:
    return {"Authorization": f"Bearer {HA_TOKEN}"}


def ha_switch(entity_id: str, on: bool) -> None:
    if entity_id in BLOCKED:  # belt and braces: the schedule validation already refuses these
        raise ValueError(f"{entity_id} không được bật/tắt từ trang này")
    r = requests.post(f"{HA_URL}/api/services/homeassistant/turn_{'on' if on else 'off'}",
                      headers=ha_headers(), json={"entity_id": entity_id}, timeout=8)
    r.raise_for_status()


class HaStates:
    """/api/states, cached a few seconds (the page polls)."""

    def __init__(self, ttl_s: float = 8.0):
        self.ttl_s, self.lock, self.at, self.states, self.error = ttl_s, threading.Lock(), 0.0, [], None

    def get(self) -> tuple[list[dict], str | None]:
        with self.lock:
            if time.time() - self.at > self.ttl_s:
                try:
                    r = requests.get(f"{HA_URL}/api/states", headers=ha_headers(), timeout=8)
                    r.raise_for_status()
                    self.states, self.error = r.json(), None
                except (requests.RequestException, ValueError) as e:
                    self.error = f"Home Assistant: {type(e).__name__}"
                self.at = time.time()
            return self.states, self.error


ha_states = HaStates()


def sockets_view() -> tuple[list[dict], str | None]:
    states, error = ha_states.get()
    by_id = {s.get("entity_id"): s for s in states}
    out = []
    for name, entity in SOCKETS:
        s = by_id.get(entity) or {}
        out.append({"name": name, "label": SOCKET_LABELS.get(name, name), "entity_id": entity,
                    "state": s.get("state", "unknown"), "scheduled_ok": entity not in BLOCKED})
    return out, error


def schedulable() -> list[dict]:
    states, error = ha_states.get()
    if error:
        raise requests.RequestException(error)
    labels = {e: SOCKET_LABELS.get(n, n) for n, e in SOCKETS}
    return sorted(({"entity_id": s["entity_id"],
                    "name": labels.get(s["entity_id"]) or s.get("attributes", {}).get("friendly_name", s["entity_id"]),
                    "state": s["state"]}
                   for s in states
                   if s["entity_id"].split(".")[0] in ("light", "switch") and s["entity_id"] not in BLOCKED),
                  key=lambda x: (x["entity_id"] not in labels, x["name"].lower()))


scheduler = LightScheduler(os.path.join(DATA_DIR, "lights.json"), ha_switch, lambda: datetime.now(TZ))
credentials = Credentials(os.path.join(DATA_DIR, "auth.json"))
jarvis = JarvisSettings(env("JARVIS_CONFIG", "/hub/jarvis-gateway/config/config.yaml"),
                        env("JARVIS_DATA", "/hub/jarvis-gateway/data"))
secret_store = SecretStore({"jarvis": os.environ.get("ENV_JARVIS", "/hub/jarvis-gateway/.env"),
                            "coreiot": os.environ.get("ENV_COREIOT", "/hub/coreiot-bridge/.env"),
                            "aqua_ai": os.environ.get("ENV_AQUA_AI", "/hub/aqua-ai/.env"),
                            "web": os.environ.get("ENV_WEB", "/hub/aquarium-web/.env")},
                           os.path.join(DATA_DIR, "backups"))
applier = Apply(os.path.join(DATA_DIR, "apply"))
ai_data = AiData(env("AQUA_AI_DATA", "/hub/aqua-ai/data"), TZ)
flasher = Flasher(DATA_DIR, env("OTA_LOCAL_DIR", "/hub/ota-local"))

# ----------------------------------------------------------------------- web
app = Flask(__name__, static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE + 64 * 1024  # firmware upload; JSON bodies are tiny


def auth_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        a = request.authorization
        if not a or not credentials.check(a.username or "", a.password or ""):
            return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Aquarium", charset="UTF-8"'})
        return fn(*args, **kwargs)
    return wrapper


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def fail(message: str, code: int = 400):
    return jsonify(ok=False, error=message), code


@app.get("/")
@auth_required
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/status")
@auth_required
def status():
    sockets, ha_error = sockets_view()
    return jsonify(node=store.summary(), mqtt=store.mqtt_connected, now=datetime.now(TZ).strftime("%H:%M"),
                   sockets=sockets, ha_error=ha_error, schedule=scheduler.entries, events=scheduler.events,
                   account={"user": credentials.user, "factory": credentials.factory}, apply=applier.status())


# ---------------------------------------------------------------- schedule
@app.get("/api/devices")
@auth_required
def devices():
    try:
        return jsonify(schedulable())
    except requests.RequestException as e:
        return fail(str(e), 502)


@app.put("/api/schedule")
@auth_required
def put_schedule():
    raw = request.get_json(silent=True)
    try:
        entries = validate_schedule(raw)
        blocked = [e["entity_id"] for e in entries if e["entity_id"] in BLOCKED]
        if blocked:
            raise ValueError("Không đặt lịch cho lọc nước, sưởi hay nguồn thiết bị IoT: " + ", ".join(blocked))
        return jsonify(ok=True, schedule=scheduler.replace(entries))
    except ValueError as e:
        return fail(str(e))


@app.post("/api/schedule/switch")
@auth_required
def switch_now():
    b = body()
    entity = str(b.get("entity_id", ""))
    if entity not in {e["entity_id"] for e in scheduler.entries}:
        return fail("thiết bị chưa có trong lịch")
    try:
        scheduler.set_now(entity, bool(b.get("on")))
    except (requests.RequestException, ValueError) as e:
        return fail(f"Home Assistant: {e}", 502)
    return jsonify(ok=True)


# ------------------------------------------------------------------ jarvis
@app.get("/api/jarvis")
@auth_required
def get_jarvis():
    if not jarvis.available():
        return fail("Không thấy cấu hình Jarvis (thư mục jarvis-gateway chưa gắn vào container)", 404)
    return jsonify(jarvis.read())


@app.put("/api/jarvis")
@auth_required
def put_jarvis():
    if not jarvis.available():
        return fail("Không thấy cấu hình Jarvis", 404)
    try:
        changed = jarvis.save(body())
    except ValueError as e:
        return fail(str(e))
    if changed:
        applier.request(["jarvis"])
    return jsonify(ok=True, restart=["jarvis"] if changed else [])


# ----------------------------------------------------------------- secrets
@app.get("/api/secrets")
@auth_required
def get_secrets():
    return jsonify(secret_store.list())


@app.put("/api/secrets/<field_id>")
@auth_required
def put_secret(field_id):
    try:
        services = secret_store.replace(field_id, str(body().get("value", "")))
    except ValueError as e:
        return fail(str(e))
    applier.request(services)
    return jsonify(ok=True, restart=services)


# ----------------------------------------------------------------- AI data
@app.get("/api/data")
@auth_required
def data_summary():
    return jsonify(ai_data.summary())


@app.get("/api/data/series")
@auth_required
def data_series():
    try:
        return jsonify(ai_data.series(request.args.get("from", ""), request.args.get("to", "")))
    except ValueError as e:
        return fail(str(e))
    except FileNotFoundError as e:
        return fail(str(e), 404)


@app.get("/api/data/export")
@auth_required
def data_export():
    start, end = request.args.get("from", ""), request.args.get("to", "")
    try:
        text = ai_data.export_csv(start, end)
    except ValueError as e:
        return fail(str(e))
    except FileNotFoundError as e:
        return fail(str(e), 404)
    return Response(text, mimetype="text/csv", headers={
        "Content-Disposition": f'attachment; filename="aquarium_{start}_{end}.csv"'})


@app.get("/api/data/file/<path:rel>")
@auth_required
def data_file(rel):
    p = ai_data.resolve(rel)
    if p is None:
        return fail("Không có file này", 404)
    inline = p.suffix == ".png"
    return send_from_directory(p.parent, p.name, mimetype=content_type(p), as_attachment=not inline)


# ----------------------------------------------------------------- firmware
@app.get("/api/firmware")
@auth_required
def firmware_status():
    n = store.summary()
    node = {k: n[k] for k in ("online", "fw_title", "fw_version", "pumps_running", "ota")} if n else None
    return jsonify(staged=flasher.staged(), node=node, bridge=flasher.bridge_status())


@app.post("/api/firmware/upload")
@auth_required
def firmware_upload():
    f = request.files.get("file")
    if f is None:
        return fail("Chưa chọn file")
    data = f.read(MAX_FILE + 1)
    try:
        info = flasher.stage(data)
    except FirmwareError as e:
        return fail(str(e))
    log.info("firmware checked: %s %s (%d bytes)", info["title"], info["version"], info["size"])
    return jsonify(ok=True, staged=info)


@app.delete("/api/firmware/upload")
@auth_required
def firmware_discard():
    flasher.discard()
    return jsonify(ok=True)


@app.post("/api/firmware/flash")
@auth_required
def firmware_flash():
    b = body()
    if b.get("confirm") is not True:
        return fail("Cần xác nhận trước khi nạp")
    try:
        r = flasher.flash(str(b.get("sha256", "")), store.summary())
    except FirmwareError as e:
        return fail(str(e))
    log.info("firmware %s %s handed to coreiot-bridge (request %s)", r["title"], r["version"], r["request_id"])
    return jsonify(ok=True, **r)


# ----------------------------------------------------------------- account
@app.put("/api/account")
@auth_required
def put_account():
    b = body()
    password = b.get("password") or None
    try:
        credentials.change(str(b.get("user", "")).strip(), password if password is None else str(password))
    except ValueError as e:
        return fail(str(e))
    return jsonify(ok=True)


def main():
    from waitress import serve

    os.makedirs(DATA_DIR, exist_ok=True)
    mqttc.connect_async(env("MQTT_HOST"), int(env("MQTT_PORT", "1883")), keepalive=30)
    mqttc.loop_start()
    stop = threading.Event()
    threading.Thread(target=scheduler.run_forever, args=(stop,), daemon=True, name="schedule").start()
    port = int(env("WEB_PORT", "8080"))
    log.info("serving on :%d", port)
    serve(app, host="0.0.0.0", port=port, threads=8)


if __name__ == "__main__":
    main()
