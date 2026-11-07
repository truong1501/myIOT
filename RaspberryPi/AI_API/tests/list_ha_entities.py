"""List Home Assistant switches and sensors, to help fill `devices` in config/config.yaml.

Usage: python tests/list_ha_entities.py
"""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from main import load_env

DOMAINS = ("switch", "light", "fan", "sensor", "binary_sensor")


def main():
    env = load_env()
    resp = httpx.get(f"{env['HA_URL']}/api/states", headers={"Authorization": f"Bearer {env['HA_TOKEN']}"}, timeout=15)
    resp.raise_for_status()
    for state in sorted(resp.json(), key=lambda s: s["entity_id"]):
        if state["entity_id"].split(".")[0] in DOMAINS:
            attrs = state["attributes"]
            print(f"{state['entity_id']} | {attrs.get('friendly_name')} | {state['state']} {attrs.get('unit_of_measurement') or ''}")


if __name__ == "__main__":
    main()
