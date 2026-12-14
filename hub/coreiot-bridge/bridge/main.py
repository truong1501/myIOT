"""CoreIOT bridge: Mosquitto on the Pi <-> CoreIOT (app.coreiot.io) through the ThingsBoard Gateway API.

The bridge logs in to CoreIOT as ONE gateway device (its access token). CoreIOT then creates one device per node
on the first v1/gateway/connect: "AquaNode tank_01" and "Jarvis room tank_01". The firmware does not change.
Run: python -m bridge.main   (env: see .env.example)
"""
from __future__ import annotations

import logging
import os
import signal
import ssl
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paho.mqtt.client as mqtt

from .core import Bridge, Config
from .ota import OtaConfig, OtaManager, coreiot_assignment, coreiot_fetch, serve_firmware
from .sockets import HomeAssistant, SocketConfig, SocketManager, parse_entities, parse_names

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("coreiot-bridge")


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise SystemExit(f"missing environment variable {name} (see .env.example)")
    return value


def flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def setup_ota(bridge: Bridge, cloud_host: str) -> None:
    """OTA through CoreIOT (docs/ota.md). Off unless AQUANODE_ACCESS_TOKEN is set."""
    token = os.environ.get("AQUANODE_ACCESS_TOKEN", "")
    if not token or os.environ.get("OTA_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        log.info("OTA disabled (set AQUANODE_ACCESS_TOKEN and OTA_PUBLIC_URL to enable)")
        return
    ota_cfg = OtaConfig(public_url=env("OTA_PUBLIC_URL"),
                        cache_dir=Path(env("OTA_CACHE_DIR", "/data/ota")),
                        timeout_s=float(env("OTA_TIMEOUT_S", "600")))
    local = os.environ.get("OTA_LOCAL_DIR", "/data/ota/local").strip()  # flash from the Pi page; "" = off
    if local:
        ota_cfg.local_dir = Path(local)
        ota_cfg.local_dir.mkdir(parents=True, exist_ok=True)
    http_url = env("COREIOT_HTTP_URL", f"https://{cloud_host}")
    ota_cfg.poll_s = float(env("OTA_POLL_S", "60"))
    bridge.ota = OtaManager(ota_cfg, coreiot_fetch(http_url, token), bridge.ota_report, bridge.ota_send_command,
                            poll=coreiot_assignment(http_url, token), node_busy=bridge.ota_node_busy)
    serve_firmware(ota_cfg.cache_dir, env("OTA_TLS_CERT", "/certs/server.pem"), env("OTA_TLS_KEY", "/certs/server.key"),
                   int(env("OTA_PORT", "8443")))
    log.info("OTA enabled: CoreIOT %s, node fetches from %s", http_url, ota_cfg.public_url)


def setup_sockets(bridge: Bridge, cloud_publish, stop: threading.Event) -> None:
    """Tuya sockets through Home Assistant (bridge/sockets.py). Off unless HA_TOKEN and SOCKETS are set."""
    token, entities = os.environ.get("HA_TOKEN", ""), os.environ.get("SOCKETS", "")
    if not token or not entities.strip():
        log.info("sockets disabled (set HA_URL, HA_TOKEN and SOCKETS to enable)")
        return
    cfg = SocketConfig(entities=parse_entities(entities),
                       device_name=os.environ.get("SOCKETS_DEVICE_NAME", "") or f"Aquarium sockets {bridge.cfg.tank_id}",
                       readonly=parse_names(os.environ.get("SOCKETS_READONLY", "")),
                       confirm=parse_names(os.environ.get("SOCKETS_CONFIRM_OFF", "")),
                       poll_s=float(env("SOCKETS_POLL_S", "5")))
    unknown = (cfg.readonly | cfg.confirm) - set(cfg.entities)
    if unknown:
        raise SystemExit(f"SOCKETS_READONLY / SOCKETS_CONFIRM_OFF name sockets not in SOCKETS: {sorted(unknown)}")
    manager = SocketManager(cfg, HomeAssistant(env("HA_URL"), token), cloud_publish, bridge.clock)
    bridge.sockets = manager

    def loop():
        while not stop.is_set():
            manager.poll()
            stop.wait(cfg.poll_s)

    threading.Thread(target=loop, name="ha-poll", daemon=True).start()
    log.info("sockets enabled: %s via %s (read-only: %s, confirm off: %s)", cfg.entities,
             os.environ.get("HA_URL"), sorted(cfg.readonly), sorted(cfg.confirm))


def main() -> None:
    cfg = Config(tank_id=env("TANK_ID", "tank_01"),
                 aquanode_name=os.environ.get("AQUANODE_DEVICE_NAME", ""),
                 jarvis_name=os.environ.get("JARVIS_DEVICE_NAME", ""),
                 telemetry_min_interval_s=float(env("TELEMETRY_MIN_INTERVAL_S", "2")))

    local = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"coreiot-bridge-{cfg.tank_id}")
    local.username_pw_set(env("MQTT_USER", "coreiot_bridge"), env("MQTT_PASSWORD"))
    local.reconnect_delay_set(1, 30)

    cloud = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"myiot-gateway-{cfg.tank_id}")
    cloud.username_pw_set(env("COREIOT_TOKEN"))  # ThingsBoard: access token in the username, no password
    cloud.reconnect_delay_set(1, 60)
    cloud.max_queued_messages_set(1000)  # rides out a short Internet drop, then drops the oldest work
    tls = flag("COREIOT_TLS")
    if tls:
        cloud.tls_set(cert_reqs=ssl.CERT_REQUIRED)  # system CA bundle
    cloud_host = env("COREIOT_HOST", "app.coreiot.io")
    cloud_port = int(env("COREIOT_PORT", "8883" if tls else "1883"))

    def local_publish(topic: str, payload: str) -> bool:
        return local.is_connected() and local.publish(topic, payload, qos=1).rc == mqtt.MQTT_ERR_SUCCESS

    def cloud_publish(topic: str, payload: str) -> bool:
        # QoS 1 is queued by paho while offline, so telemetry survives a reconnect.
        return cloud.publish(topic, payload, qos=1).rc in (mqtt.MQTT_ERR_SUCCESS, mqtt.MQTT_ERR_NO_CONN)

    bridge = Bridge(cfg, local_publish, cloud_publish)
    setup_ota(bridge, cloud_host)
    stop = threading.Event()
    setup_sockets(bridge, cloud_publish, stop)
    rpc_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rpc")  # an RPC waits up to 4 s

    def on_local_connect(client, _u, _f, reason, _p):
        if reason.is_failure:
            log.error("Mosquitto refused the bridge: %s (check user/password/ACL)", reason)
            return
        log.info("connected to Mosquitto")
        client.subscribe(f"{cfg.base}/#", qos=1)  # retained status/settings arrive right away

    def on_cloud_connect(client, _u, _f, reason, _p):
        if reason.is_failure:
            log.error("CoreIOT refused the gateway: %s (check COREIOT_TOKEN, and that the device is a gateway)",
                      reason)
            return
        log.info("connected to CoreIOT %s:%s", cloud_host, cloud_port)
        client.subscribe("v1/gateway/rpc", qos=1)
        client.subscribe("v1/gateway/attributes", qos=1)           # shared attribute updates (fw_* of OTA)
        client.subscribe("v1/gateway/attributes/response", qos=1)  # answers to attributes/request
        bridge.on_cloud_connected()

    local.on_connect = on_local_connect
    local.on_message = lambda _c, _u, msg: bridge.on_local(msg.topic, msg.payload, bool(msg.retain))
    local.on_disconnect = lambda *_a: log.warning("Mosquitto disconnected")
    cloud.on_connect = on_cloud_connect
    def on_cloud_message(_c, _u, msg):
        if msg.topic.startswith("v1/gateway/attributes"):
            rpc_pool.submit(bridge.on_cloud_attributes, msg.topic, msg.payload)
        else:
            rpc_pool.submit(bridge.on_rpc, msg.payload)

    cloud.on_message = on_cloud_message
    cloud.on_disconnect = lambda *_a: log.warning("CoreIOT disconnected")

    local.connect_async(env("MQTT_HOST"), int(env("MQTT_PORT", "1883")), keepalive=30)
    cloud.connect_async(cloud_host, cloud_port, keepalive=60)
    local.loop_start()
    cloud.loop_start()

    signal.signal(signal.SIGTERM, lambda *_a: stop.set())
    signal.signal(signal.SIGINT, lambda *_a: stop.set())
    while not stop.wait(1.0):
        bridge.tick()  # sends telemetry held back by the rate limit; OTA timeout
    log.info("stopping")
    local.loop_stop()
    cloud.loop_stop()
    rpc_pool.shutdown(wait=False)


if __name__ == "__main__":
    main()
