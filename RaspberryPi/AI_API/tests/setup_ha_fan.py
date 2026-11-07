"""Create or update the aquarium fan automation in Home Assistant. It runs there, without AI or the gateway.

Usage: python tests/setup_ha_fan.py [--on 27.8] [--off 26]
"""
import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from main import load_env

SENSOR = "sensor.hc_sr04_bench_water_temperature"
FAN = "switch.aquarium_socket_outlet_4"
AUTOMATION_ID = "ai_api_aquarium_fan"
# A broken temperature probe can report values like 85 or -127; those must not move the fan.
LOWEST_REAL = 10
HIGHEST_REAL = 45


def build(on, off):
    hot = {"entity_id": SENSOR, "above": on, "below": HIGHEST_REAL}
    cool = {"entity_id": SENSOR, "above": LOWEST_REAL, "below": off}
    return {
        "alias": "Quạt hồ cá theo nhiệt độ (AI_API)",
        "description": f"Bật quạt trên {on} °C, tắt dưới {off} °C.",
        "mode": "single",
        "triggers": [
            {"trigger": "numeric_state", **hot},
            {"trigger": "numeric_state", **cool},
            {"trigger": "homeassistant", "event": "start"},  # a crossing during a restart would be missed
        ],
        "conditions": [],
        "actions": [
            {"choose": [
                {"conditions": [{"condition": "numeric_state", **hot}],
                 "sequence": [{"action": "switch.turn_on", "target": {"entity_id": FAN}}]},
                {"conditions": [{"condition": "numeric_state", **cool}],
                 "sequence": [{"action": "switch.turn_off", "target": {"entity_id": FAN}}]},
            ]},
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--on", type=float, default=27.8)
    parser.add_argument("--off", type=float, default=26)
    args = parser.parse_args()
    if args.off >= args.on:
        raise SystemExit("--off phải thấp hơn --on.")
    env = load_env()
    resp = httpx.post(f"{env['HA_URL']}/api/config/automation/config/{AUTOMATION_ID}",
                      headers={"Authorization": f"Bearer {env['HA_TOKEN']}"},
                      json=build(args.on, args.off), timeout=20)
    print(resp.status_code, resp.text[:200])
    resp.raise_for_status()


if __name__ == "__main__":
    main()
