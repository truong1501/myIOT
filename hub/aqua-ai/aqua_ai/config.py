"""Settings from .env (see .env.example). Secrets are never logged."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass
class Config:
    ha_db: str
    data_dir: Path
    water_entities: list[str]
    room_temp_entities: list[str]
    room_rh_entities: list[str]
    fan_entities: list[str]
    heater_entities: list[str]
    light_entities: list[str]
    history_days: float
    coreiot_host: str
    coreiot_port: int
    coreiot_tls: bool
    coreiot_token: str = field(repr=False)
    device_token: str = field(repr=False)
    device_name: str
    coreiot_http_tls: bool
    ac_entity: str
    ac_rh_below: float
    publish: bool

    @property
    def model_path(self) -> Path:
        return self.data_dir / "model.json"

    @property
    def archive_dir(self) -> Path:
        return self.data_dir / "archive"

    @property
    def dataset_path(self) -> Path:
        return self.data_dir / "dataset_1min.csv"


def load() -> Config:
    env = _load_env_file(ROOT / ".env")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("AQUA_AI_", "COREIOT_", "HA_"))})
    # The CoreIOT gateway token and device name are read from the bridge's .env, so no secret is copied here.
    # Default: the bridge next to this folder (~/hub/coreiot-bridge), which also works under sudo (~ is /root there).
    bridge_env = _load_env_file(Path(env.get("BRIDGE_ENV_FILE", str(ROOT.parent / "coreiot-bridge" / ".env"))))

    def get(key: str, default: str = "") -> str:
        return env.get(key) or bridge_env.get(key) or default

    tls = get("COREIOT_TLS", "false").lower() in ("1", "true", "yes", "on")
    tank = get("TANK_ID", "tank_01")
    return Config(
        ha_db=get("HA_DB", "/home/myraspberry/docker/homeassistant/config/home-assistant_v2.db"),
        data_dir=Path(os.path.expanduser(get("AQUA_AI_DATA_DIR", str(ROOT / "data")))),
        water_entities=_split(get("AQUA_AI_WATER", "sensor.aquanode_water_temperature_3,sensor.aquanode_water_temperature")),
        room_temp_entities=_split(get("AQUA_AI_ROOM_TEMP", "sensor.jarvis_room_temperature")),
        room_rh_entities=_split(get("AQUA_AI_ROOM_RH", "sensor.jarvis_room_humidity")),
        fan_entities=_split(get("AQUA_AI_FAN", "sensor.aquanode_fan_3,sensor.aquanode_fan")),
        heater_entities=_split(get("AQUA_AI_HEATER", "switch.aquarium_socket_outlet_3")),
        light_entities=_split(get("AQUA_AI_LIGHT", "switch.aquarium_socket_outlet_2")),
        history_days=float(get("AQUA_AI_HISTORY_DAYS", "14")),
        coreiot_host=get("COREIOT_HOST", "app.coreiot.io"),
        coreiot_port=int(get("COREIOT_PORT", "8883" if tls else "1883")),
        coreiot_tls=tls,
        coreiot_token=get("COREIOT_TOKEN"),
        device_token=get("AQUANODE_ACCESS_TOKEN"),
        device_name=get("AQUANODE_DEVICE_NAME") or f"AquaNode {tank}",
        coreiot_http_tls=get("COREIOT_HTTP_TLS", "true").lower() in ("1", "true", "yes", "on"),
        ac_entity=get("AQUA_AI_AC_ENTITY", "input_boolean.may_lanh"),
        ac_rh_below=float(get("AQUA_AI_AC_RH_BELOW", "0.53")),
        publish=get("AQUA_AI_PUBLISH", "true").lower() in ("1", "true", "yes", "on"),
    )
