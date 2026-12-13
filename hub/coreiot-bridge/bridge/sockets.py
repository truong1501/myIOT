"""Tuya sockets (light, filter, CO2, ...) on CoreIOT, through Home Assistant.

The sockets are Tuya devices that only Home Assistant talks to (aquarium-web and Jarvis use its REST API too),
so the bridge does the same: it polls HA for a short allowlist of entities and drives them with
homeassistant.turn_on / turn_off. CoreIOT sees one more gateway device, "Aquarium sockets <tank_id>":

  HA state of each entity     ->  v1/gateway/telemetry  <name>_on (bool), <name>_available (bool), on change
  RPC setSwitch / set<Name>   ->  POST /api/services/homeassistant/turn_on|off, then state read back
  RPC getSwitch / get<Name>   <-  last polled state

Safety: a socket listed in confirm (the filter) is only switched OFF when params carry "confirm": true.
A socket listed in readonly (the fan socket, which an HA automation drives on water temperature) is reported
but never switched from CoreIOT, so the two never fight.
"""
from __future__ import annotations

import json
import logging
import threading
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("coreiot-bridge")

Publish = Callable[[str, str], bool]


class SocketError(Exception):
    """RPC refused; str(err) is the error code sent back to CoreIOT."""


@dataclass
class SocketConfig:
    entities: dict[str, str]                       # short name -> HA entity id, e.g. {"light": "switch.x"}
    device_name: str = "Aquarium sockets tank_01"
    profile: str = "AquariumSockets"
    readonly: set[str] = field(default_factory=set)
    confirm: set[str] = field(default_factory=set)
    poll_s: float = 5.0
    # CoreIOT/ThingsBoard closes a gateway sub-device session after ~10 min without traffic, and then refuses
    # RPCs to it (HTTP 409 "device offline"). Telemetry only goes out on change, so re-announce on a timer.
    heartbeat_s: float = 240.0


def parse_entities(text: str) -> dict[str, str]:
    """"light=switch.a, filter=switch.b" -> {"light": "switch.a", "filter": "switch.b"}."""
    out = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, entity = part.partition("=")
        name, entity = name.strip().lower(), entity.strip()
        if not sep or not name.isidentifier() or "." not in entity:
            raise ValueError(f"bad SOCKETS entry {part!r} (want name=domain.entity)")
        out[name] = entity
    return out


def parse_names(text: str) -> set[str]:
    return {n.strip().lower() for n in text.split(",") if n.strip()}


class HomeAssistant:
    """Minimal HA REST client (stdlib only, so the image needs no new package)."""

    def __init__(self, url: str, token: str, timeout_s: float = 8.0):
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.timeout_s = timeout_s

    def _request(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=self.headers)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read() or b"null")

    def states(self) -> dict[str, str]:
        """entity_id -> state ("on", "off", "unavailable", ...) for every entity."""
        return {s["entity_id"]: s["state"] for s in self._request("GET", "/api/states")}

    def turn(self, entity_id: str, on: bool) -> None:
        self._request("POST", f"/api/services/homeassistant/turn_{'on' if on else 'off'}", {"entity_id": entity_id})


def _bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("on", "true", "1", "off", "false", "0"):
        return value.strip().lower() in ("on", "true", "1")
    raise SocketError("BAD_VALUE")


def _params(params) -> dict:
    """ThingsBoard widgets send params as a bare value, an object, or a JSON string of either."""
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except ValueError:
            pass
    return params if isinstance(params, dict) else {"value": params}


class SocketManager:
    def __init__(self, cfg: SocketConfig, ha, cloud_publish: Publish, clock: Callable[[], float]):
        self.cfg = cfg
        self.ha = ha
        self.cloud_publish = cloud_publish
        self.clock = clock
        self.lock = threading.RLock()
        self.states: dict[str, str] = {}    # short name -> last HA state
        self.online = False
        self.ha_ok: bool | None = None
        self.last_sent = 0.0                # clock() of the last telemetry, for the heartbeat
        self._methods = {}                  # "setlight" -> "light", "getco2" -> "co2" (case-insensitive)
        for name in cfg.entities:
            self._methods["set" + name] = self._methods["get" + name] = name

    # ------------------------------------------------------------ HA -> CoreIOT
    def poll(self) -> None:
        """Read HA once; send telemetry for what changed. Called every poll_s by main.py and after each RPC."""
        try:
            all_states = self.ha.states()
        except Exception as err:  # network, auth, HA restarting: keep the last values, retry next poll
            if self.ha_ok is not False:
                log.warning("Home Assistant unreachable: %s", err)
            self.ha_ok = False
            return
        if self.ha_ok is False:
            log.info("Home Assistant reachable again")
        self.ha_ok = True
        with self.lock:
            changed = {}
            for name, entity in self.cfg.entities.items():
                state = all_states.get(entity, "unavailable")
                if self.states.get(name) != state:
                    self.states[name] = state
                    changed.update(self._values(name, state))
            if changed:
                self._telemetry(changed)
            elif self.cfg.heartbeat_s > 0 and self.clock() - self.last_sent >= self.cfg.heartbeat_s:
                self._heartbeat()

    @staticmethod
    def _values(name: str, state: str) -> dict:
        available = state in ("on", "off")
        values = {f"{name}_available": available}
        if available:
            values[f"{name}_on"] = state == "on"
        return values

    def _ensure_online(self) -> None:
        if self.online:
            return
        if self.cloud_publish("v1/gateway/connect", json.dumps({"device": self.cfg.device_name,
                                                                 "type": self.cfg.profile})):
            self.online = True
            attrs = {"entities": ",".join(f"{n}={e}" for n, e in self.cfg.entities.items()),
                     "readonly": ",".join(sorted(self.cfg.readonly)),
                     "confirm_off": ",".join(sorted(self.cfg.confirm))}
            self.cloud_publish("v1/gateway/attributes", json.dumps({self.cfg.device_name: attrs}))

    def _telemetry(self, values: dict) -> None:
        self._ensure_online()
        point = {"ts": int(self.clock() * 1000), "values": values}
        if self.cloud_publish("v1/gateway/telemetry", json.dumps({self.cfg.device_name: [point]})):
            self.last_sent = self.clock()

    def _heartbeat(self) -> None:
        """Nothing changed for heartbeat_s: connect again and resend every state, so the session stays open."""
        values = {}
        for name, state in self.states.items():
            values.update(self._values(name, state))
        if values:
            self.online = False  # a fresh v1/gateway/connect too, in case CoreIOT already closed the session
            self._telemetry(values)

    def on_cloud_connected(self) -> None:
        """CoreIOT forgot the session: announce again and resend every known state."""
        with self.lock:
            self.online = False
            values = {}
            for name, state in self.states.items():
                values.update(self._values(name, state))
            if values:
                self._telemetry(values)

    # ------------------------------------------------------------ CoreIOT -> HA (RPC)
    def handle_rpc(self, method: str, params) -> dict:
        try:
            return self._rpc(method, params)
        except SocketError as err:
            return {"ok": False, "error": str(err)}

    def _rpc(self, method: str, params) -> dict:
        p = _params(params)
        key = method.lower()
        if key in ("setswitch", "getswitch"):
            name = str(p.get("name", "")).lower()
            if name not in self.cfg.entities:
                raise SocketError("UNKNOWN_SOCKET")
        elif key in self._methods:
            name = self._methods[key]
        elif key == "getswitches":
            with self.lock:
                return {"ok": True, "value": {n: self.states.get(n) == "on" for n in self.cfg.entities}}
        else:
            raise SocketError("UNKNOWN_METHOD")

        if key.startswith("get"):
            with self.lock:
                state = self.states.get(name)
            if state not in ("on", "off"):
                raise SocketError("UNAVAILABLE")
            return {"ok": True, "value": state == "on"}

        on = _bool(p.get("on", p.get("value")))
        if name in self.cfg.readonly:
            raise SocketError("READ_ONLY")
        if not on and name in self.cfg.confirm and p.get("confirm") is not True:
            raise SocketError("CONFIRM_REQUIRED")
        try:
            self.ha.turn(self.cfg.entities[name], on)
        except Exception as err:
            log.warning("HA turn %s %s failed: %s", name, on, err)
            raise SocketError("HA_ERROR") from err
        log.info("socket %s (%s) -> %s", name, self.cfg.entities[name], "on" if on else "off")
        self.poll()  # Tuya reports back within a second or two; the next poll catches a late update
        return {"ok": True}
