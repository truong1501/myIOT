"""Bridge logic, independent of paho: main.py wires it to two MQTT clients, tests wire it to fakes.

Local side (Mosquitto, docs/MQTT.md)        Cloud side (CoreIOT = ThingsBoard Gateway API)
  <base>/nodes/<id>/status   online   ->      v1/gateway/connect     {"device": name, "type": profile}
                             offline  ->      v1/gateway/attributes  + v1/gateway/disconnect
  <base>/nodes/<id>/state             ->      v1/gateway/telemetry   (flattened, nulls dropped)
  <base>/telemetry/distance/<id>      ->      v1/gateway/telemetry   (median distance)
  <base>/nodes/<id>/settings          ->      v1/gateway/attributes  (client attributes)
  <base>/telemetry/room_environment   ->      v1/gateway/telemetry   (Jarvis room sensor device)
  <base>/nodes/<id>/set/<name>        <-      v1/gateway/rpc         (reply sent once state.cmd.seq moves)
  <base>/nodes/<id>/ota, /fw          ->      v1/gateway/telemetry   (fw_state, current_fw_version: bridge/ota.py)
  <base>/nodes/<id>/set/ota           <-      v1/gateway/attributes  (fw_* shared attributes of a CoreIOT OTA package)
  Home Assistant (Tuya sockets)      <->     "Aquarium sockets" device: telemetry + RPC (bridge/sockets.py)
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import mapping
from .ota import OtaManager
from .sockets import SocketManager

log = logging.getLogger("coreiot-bridge")

Publish = Callable[[str, str], bool]  # (topic, payload) -> accepted for sending


@dataclass
class Config:
    tank_id: str = "tank_01"
    aquanode_name: str = ""      # CoreIOT device name; default "AquaNode <tank_id>"
    aquanode_profile: str = "AquaNode"
    jarvis_name: str = ""        # default "Jarvis room <tank_id>"
    jarvis_profile: str = "JarvisRoomSensor"
    command_timeout_s: float = 4.0
    telemetry_min_interval_s: float = 2.0

    @property
    def base(self) -> str:
        return f"aquarium/v1/{self.tank_id}"

    def __post_init__(self):
        self.aquanode_name = self.aquanode_name or f"AquaNode {self.tank_id}"
        self.jarvis_name = self.jarvis_name or f"Jarvis room {self.tank_id}"


def _dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


class Bridge:
    def __init__(self, config: Config, local_publish: Publish, cloud_publish: Publish,
                 clock: Callable[[], float] = time.time):
        self.cfg = config
        self.local_publish = local_publish
        self.cloud_publish = cloud_publish
        self.clock = clock
        self.cond = threading.Condition()
        self.states: dict[str, dict] = {}       # node_id -> last state
        self.settings: dict[str, dict] = {}     # node_id -> last settings (resent after a cloud reconnect)
        self.online: set[str] = set()           # node ids announced to CoreIOT
        self.pending: dict[str, dict] = {}      # device name -> telemetry not sent yet (coalesced)
        self.last_sent: dict[str, float] = {}
        self.aquanode_id: str | None = None     # the AquaNode that is live now (one per tank)
        self.parked: dict[str, dict] = {}       # node_id -> retained settings from a node not (yet) live
        self.parked_fw: dict[str, dict] = {}    # node_id -> retained nodes/<id>/fw from a node not (yet) live
        self.ota: OtaManager | None = None      # set by main.py when OTA is configured
        self.replay_fw: tuple[str, dict] | None = None
        self.sockets: SocketManager | None = None  # set by main.py when HA_URL/HA_TOKEN/SOCKETS are configured

    # ------------------------------------------------------------ naming
    def device_name(self, node_id: str) -> str:
        return self.cfg.jarvis_name if node_id == "jarvis" else self.cfg.aquanode_name

    def profile(self, node_id: str) -> str:
        return self.cfg.jarvis_profile if node_id == "jarvis" else self.cfg.aquanode_profile

    # ------------------------------------------------------------ local -> cloud
    def on_local(self, topic: str, payload: bytes, retained: bool = False) -> None:
        with self.cond:  # called from the local client's thread; the RLock also guards online/pending
            self._on_local(topic, payload, retained)

    def _on_local(self, topic: str, payload: bytes, retained: bool) -> None:
        msg = mapping.parse_topic(self.cfg.base, topic)
        if msg is None:
            return
        try:
            text = payload.decode()
            data = text if msg.kind == "status" else json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            log.warning("bad payload on %s", topic)
            return
        if msg.kind != "status" and not isinstance(data, dict):
            return
        if msg.node_id != "jarvis" and not self._is_live_aquanode(msg.node_id, msg.kind, data, retained):
            return
        if msg.kind == "status":
            self._status(msg.node_id, data.strip() == "online")
        elif msg.kind == "state":
            with self.cond:
                self.states[msg.node_id] = data
                self.cond.notify_all()
            self._ensure_online(msg.node_id)
            self._queue(msg.node_id, mapping.state_telemetry(data))
        elif msg.kind == "distance":
            self._ensure_online(msg.node_id)
            self._queue(msg.node_id, mapping.distance_telemetry(data))
        elif msg.kind == "room":
            self._ensure_online("jarvis")
            self._queue("jarvis", mapping.room_telemetry(data), force=True)  # once a minute
        elif msg.kind == "settings":
            self.settings[msg.node_id] = data
            self._ensure_online(msg.node_id)
            self._attributes(msg.node_id, mapping.settings_attributes(data))
        elif msg.kind == "fw":
            values = self.ota.on_node_fw(data) if self.ota else mapping.clean(data)
            self._queue(msg.node_id, values, force=True)
        elif msg.kind == "ota" and not retained:  # a retained state is history, not news
            values = self.ota.on_node_ota(data) if self.ota else {}
            self._queue(msg.node_id, values, force=True)  # every fw_state step must reach CoreIOT
        # "water" telemetry duplicates state.water_temperature_c, so it is not forwarded.
        if self.replay_fw:
            node_id, fw = self.replay_fw
            self.replay_fw = None
            if msg.kind != "fw":  # what the node runs, so a CoreIOT assignment made meanwhile can start
                self._queue(node_id, self.ota.on_node_fw(fw) if self.ota else mapping.clean(fw), force=True)

    def _is_live_aquanode(self, node_id: str, kind: str, data, retained: bool) -> bool:
        """All AquaNodes of a tank share one CoreIOT device. A replaced board leaves retained status
        ("offline") and settings on the broker, and those must not overwrite the live board. So a node
        becomes the tank's AquaNode only when it sends a live (non-retained) message; retained settings
        from other nodes are parked and replayed if that node goes live later."""
        if node_id == self.aquanode_id:
            return True
        if retained:
            if kind == "settings":
                self.parked[node_id] = data
            elif kind == "fw":
                self.parked_fw[node_id] = data
            log.info("ignoring retained %s from %s (not the live AquaNode)", kind, node_id)
            return False
        if kind == "status" and str(data).strip() != "online":
            return False  # the LWT of a board that is not the live one says nothing about the tank
        if self.aquanode_id is not None:
            log.warning("AquaNode changed: %s -> %s", self.aquanode_id, node_id)
            self.online.discard(self.aquanode_id)
        self.aquanode_id = node_id
        settings = self.parked.pop(node_id, None)
        if settings is not None:
            self.settings[node_id] = settings
        fw = self.parked_fw.pop(node_id, None)
        if fw is not None:
            self.replay_fw = (node_id, fw)  # handled once this message made the node online (end of _on_local)
        if kind != "status":  # a live message means the node is up: fresh connect + node_id attribute
            self.online.discard(node_id)
            self._ensure_online(node_id)
        return True

    def _status(self, node_id: str, online: bool) -> None:
        if online:
            self.online.discard(node_id)  # force a fresh connect + attributes
            self._ensure_online(node_id)
            return
        name = self.device_name(node_id)
        self.flush(force=True)
        self._attributes(node_id, {"node_status": "offline"})
        self.cloud_publish("v1/gateway/disconnect", _dumps({"device": name}))
        self.online.discard(node_id)

    def _ensure_online(self, node_id: str) -> None:
        if node_id in self.online:
            return
        name = self.device_name(node_id)
        if self.cloud_publish("v1/gateway/connect", _dumps({"device": name, "type": self.profile(node_id)})):
            self.online.add(node_id)
            self._attributes(node_id, {"node_status": "online", "node_id": node_id,
                                       "tank_id": self.cfg.tank_id})
            if node_id in self.settings:
                self._attributes(node_id, mapping.settings_attributes(self.settings[node_id]))
            if node_id != "jarvis" and self.ota:
                self.request_fw_attributes()

    def _attributes(self, node_id: str, values: dict) -> None:
        if values:
            self.cloud_publish("v1/gateway/attributes", _dumps({self.device_name(node_id): values}))

    def _queue(self, node_id: str, values: dict, force: bool = False) -> None:
        if not values:
            return
        name = self.device_name(node_id)
        with self.cond:
            self.pending.setdefault(name, {}).update(values)
        self.flush(force=force, only=name)

    def flush(self, force: bool = False, only: str | None = None) -> None:
        """Send coalesced telemetry. AquaNode sends state on every change (>= 250 ms apart);
        CoreIOT rate-limits devices, so at most one message per telemetry_min_interval_s per device."""
        now = self.clock()
        with self.cond:
            ready = {}
            for name, values in list(self.pending.items()):
                if only and name != only:
                    continue
                if force or now - self.last_sent.get(name, 0) >= self.cfg.telemetry_min_interval_s:
                    ready[name] = values
                    del self.pending[name]
                    self.last_sent[name] = now
        for name, values in ready.items():
            ts = int(now * 1000)  # the node has no NTP, so the bridge stamps the receive time
            self.cloud_publish("v1/gateway/telemetry", _dumps({name: [{"ts": ts, "values": values}]}))

    # ------------------------------------------------------------ OTA (bridge/ota.py)
    def request_fw_attributes(self) -> None:
        """Ask CoreIOT for the AquaNode's fw_* shared attributes (a package assigned while the bridge was down)."""
        for req in self.ota.attribute_requests():
            self.cloud_publish("v1/gateway/attributes/request", _dumps({**req, "device": self.cfg.aquanode_name}))

    def on_cloud_attributes(self, topic: str, payload: bytes) -> None:
        """v1/gateway/attributes (shared attribute update) and v1/gateway/attributes/response."""
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if not isinstance(msg, dict) or msg.get("device") != self.cfg.aquanode_name or not self.ota:
            return
        if topic.endswith("/response"):
            self.ota.on_attribute_response(msg)
        elif isinstance(msg.get("data"), dict):
            self.ota.on_attributes(msg["data"])

    def ota_report(self, values: dict) -> None:
        """fw_state etc. as AquaNode telemetry, sent at once (no coalescing: every step matters)."""
        with self.cond:
            self._queue(self.aquanode_id or "aquanode", values, force=True)

    def ota_send_command(self, payload: str) -> str | None:
        with self.cond:
            node_id = self.aquanode_id
            online = node_id in self.online
        if not node_id or not online:
            return "NODE_OFFLINE"
        if not self.local_publish(f"{self.cfg.base}/nodes/{node_id}/set/ota", payload):
            return "LOCAL_BROKER_DISCONNECTED"
        return None

    def ota_node_busy(self) -> str | None:
        """Why the AquaNode would refuse an OTA now (its own guard, ota.cpp). No lock: called holding the OTA lock
        (lock order), and reading one dict entry is atomic."""
        st = self.states.get(self.aquanode_id) or {}
        if st.get("pump_in") or st.get("pump_out"):
            return "a pump is running"
        if isinstance(st.get("wc"), dict) and st["wc"].get("phase") not in (None, "idle"):
            return "a water change is running"
        if st.get("overflow"):
            return "the overflow probe is wet"
        return None

    def tick(self) -> None:
        self.flush()
        if self.ota:
            self.ota.tick()

    def on_cloud_connected(self) -> None:
        """CoreIOT forgets the gateway's sessions when it reconnects: announce every known device again."""
        with self.cond:
            known = list(self.online)
            self.online.clear()
            for node_id in known:
                self._ensure_online(node_id)
        if self.sockets:
            self.sockets.on_cloud_connected()

    # ------------------------------------------------------------ cloud -> local (RPC)
    def on_rpc(self, payload: bytes) -> None:
        try:
            msg = json.loads(payload)
            device, data = msg["device"], msg["data"]
            rpc_id = data["id"]
        except (ValueError, KeyError, TypeError):
            log.warning("bad RPC payload: %r", payload[:200])
            return
        method = data.get("method") if isinstance(data, dict) else None
        if not method:
            return  # our own reply echoed back by a broker, not a request
        result = self.handle_rpc(device, method, data.get("params"))
        log.info("RPC %s %s -> %s", device, method, result)
        self.cloud_publish("v1/gateway/rpc", _dumps({"device": device, "id": rpc_id, "data": result}))

    def handle_rpc(self, device: str, method: str, params) -> dict:
        if self.sockets and device == self.sockets.cfg.device_name:
            return self.sockets.handle_rpc(method, params)
        if device != self.cfg.aquanode_name:
            return {"ok": False, "error": "UNKNOWN_METHOD"}  # the Jarvis sensor takes no commands
        node_id = self.aquanode_id
        if method == "startOta":
            return self.ota.start_rpc(params) if self.ota else {"ok": False, "error": "OTA_DISABLED"}
        try:
            if method in mapping.GET_METHODS:
                with self.cond:
                    state = self.states.get(node_id) if node_id else None
                return {"ok": True, "value": mapping.rpc_read(method, state)}
            name, command = mapping.rpc_to_command(method, params)
            with self.cond:
                online = node_id in self.online
            if not node_id or not online:
                raise mapping.RpcError("NODE_OFFLINE")
        except mapping.RpcError as err:
            return {"ok": False, "error": str(err)}
        with self.cond:
            before = self.states.get(node_id, {}).get("cmd", {}).get("seq", 0)
        if not self.local_publish(f"{self.cfg.base}/nodes/{node_id}/set/{name}", command):
            return {"ok": False, "error": "LOCAL_BROKER_DISCONNECTED"}
        cmd = self._wait_command(node_id, before)
        if cmd is None:
            return {"ok": False, "error": "NO_REPLY"}
        if cmd.get("error"):
            return {"ok": False, "error": cmd["error"]}
        return {"ok": True}

    def _wait_command(self, node_id: str, before: int) -> dict | None:
        """MQTT has no reply: the node bumps state.cmd.seq for every command (see docs/MQTT.md)."""
        deadline = time.monotonic() + self.cfg.command_timeout_s
        with self.cond:
            while True:
                cmd = self.states.get(node_id, {}).get("cmd", {})
                seq = cmd.get("seq", 0)
                if seq != before:  # != also catches a reboot that reset seq to 0 then 1
                    return cmd
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.cond.wait(remaining)
