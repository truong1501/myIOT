"""Pure translation between the hub's MQTT contract (docs/MQTT.md) and the ThingsBoard/CoreIOT Gateway API.

No network code here, so every rule can be unit tested on the PC.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

# ThingsBoard's JSON parser rejects a whole message when one value is null, so nulls are dropped.
# Error keys are the exception: they become "" so an alarm on "error is not empty" can clear again.
ERROR_SUFFIXES = ("error", "error_code")

PUMP_METHODS = {"setPumpIn": "pump_in", "setPumpOut": "pump_out"}
GET_METHODS = {"getPumpIn": "pump_in", "getPumpOut": "pump_out", "getFan": "fan",
               "getFanMode": "fan_mode", "getState": None}
WATER_CHANGE_ACTIONS = {"change", "drain", "fill", "stop"}


class RpcError(Exception):
    """Refused before reaching the node; the code goes back to the dashboard."""


@dataclass(frozen=True)
class Message:
    kind: str     # state | settings | status | ota | fw | distance | water | room
    node_id: str  # aquanode_<mac>, or "jarvis" for the room sensor


def parse_topic(base: str, topic: str) -> Message | None:
    prefix = base + "/"
    if not topic.startswith(prefix):
        return None
    parts = topic[len(prefix):].split("/")
    if len(parts) == 3 and parts[0] == "nodes" and parts[2] in ("state", "settings", "status", "ota", "fw"):
        return Message(parts[2], parts[1])
    if len(parts) == 3 and parts[0] == "telemetry" and parts[1] == "distance":
        return Message("distance", parts[2])
    if len(parts) == 3 and parts[0] == "telemetry" and parts[1] == "water_temperature":
        return Message("water", parts[2])
    if parts == ["telemetry", "room_environment"]:
        return Message("room", "jarvis")
    return None


def clean(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if value is None:
            if key.endswith(ERROR_SUFFIXES):
                out[key] = ""
            continue
        out[key] = value
    return out


def flatten(obj: dict, prefix: str = "") -> dict:
    """{"wc": {"phase": "idle"}} -> {"wc_phase": "idle"}. ThingsBoard keys must be flat to chart them."""
    out = {}
    for key, value in obj.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(flatten(value, name + "_"))
        else:
            out[name] = value
    return out


def state_telemetry(state: dict) -> dict:
    values = flatten(state)
    values["temperature_ok"] = state.get("water_temperature_c") is not None
    values["distance_ok"] = state.get("distance_cm") is not None
    return clean(values)


def distance_telemetry(sample: dict) -> dict:
    # raw_cm is already in state (distance_raw_cm); the median only comes from this topic.
    return clean({"distance_median_cm": sample.get("median_cm"),
                  "distance_valid": sample.get("valid"),
                  "distance_error_code": sample.get("error_code")})


def room_telemetry(sample: dict) -> dict:
    return clean({"room_temperature_c": sample.get("air_temp_c"),
                  "room_humidity_pct": sample.get("humidity_pct")})


def settings_attributes(settings: dict) -> dict:
    return clean(flatten(settings))


def _value(params):
    """Dashboard widgets send either a bare value or {"value": ...}."""
    if isinstance(params, dict) and "value" in params:
        return params["value"]
    return params


def _duty(value) -> str:
    if isinstance(value, bool):
        return "100" if value else "0"
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise RpcError("BAD_VALUE") from None
    if not 0 <= number <= 100:
        raise RpcError("BAD_VALUE")
    return str(round(number))


def _json_object(params) -> dict:
    if isinstance(params, str):
        try:
            params = json.loads(params)
        except json.JSONDecodeError:
            raise RpcError("BAD_JSON") from None
    if not isinstance(params, dict) or not params:
        raise RpcError("BAD_VALUE")
    return params


def rpc_to_command(method: str, params) -> tuple[str, str]:
    """RPC method + params -> (set/<name>, payload) for the AquaNode. The node still enforces every safety rule."""
    if method in PUMP_METHODS:
        return PUMP_METHODS[method], _duty(_value(params))
    if method == "setFan":
        value = _value(params)
        return "fan", "auto" if value == "auto" else _duty(value)
    if method == "setFanMode":  # a switch widget: true = "Tự động" (setpoint), false = fixed at fan_fixed_duty
        value = _value(params)
        if value in (True, "setpoint"):
            return "fan", "setpoint"   # keep the water at fan_sp_c (the only automatic mode the UIs offer now)
        if value == "auto":
            return "fan", "auto"       # old name, the node (1.4.7+) treats it as setpoint
        if value in (False, "fixed"):
            return "settings", '{"fan_mode":"fixed"}'
        raise RpcError("BAD_VALUE")
    if method == "waterChange":
        cmd = _json_object(params)
        if cmd.get("action") not in WATER_CHANGE_ACTIONS:
            raise RpcError("BAD_ACTION")
        return "water_change", json.dumps(cmd, separators=(",", ":"))
    if method == "setSettings":
        return "settings", json.dumps(_json_object(params), separators=(",", ":"))
    raise RpcError("UNKNOWN_METHOD")


def rpc_read(method: str, state: dict | None):
    """Answer get* methods from the last cached state, without touching the node."""
    if state is None:
        raise RpcError("NODE_OFFLINE")
    key = GET_METHODS[method]
    if method == "getFanMode":  # the switch widget's state: true = setpoint ("Tự động")
        return state.get("fan_mode") == "setpoint"
    return state_telemetry(state) if key is None else state.get(key)
