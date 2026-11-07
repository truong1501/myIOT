"""Create or update the aquarium alert in Home Assistant. It runs there, without AI or Internet model calls.

Usage: python tests/setup_ha_alerts.py [--notify notify.mobile_app_google_bing] [--low 22] [--high 31]
"""
import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from main import load_env

SENSOR = "sensor.hc_sr04_bench_water_temperature"
AUTOMATION_ID = "ai_api_aquarium_alert"


def build(notify, low, high):
    message = "{{ states('" + SENSOR + "') }} °C"
    return {
        "alias": "Cảnh báo hồ cá (AI_API)",
        "description": "Báo khi nhiệt độ nước ra ngoài ngưỡng hoặc cảm biến mất tín hiệu.",
        "mode": "single",
        "triggers": [
            {"trigger": "numeric_state", "entity_id": SENSOR, "below": low, "for": {"minutes": 10}, "id": "low"},
            {"trigger": "numeric_state", "entity_id": SENSOR, "above": high, "for": {"minutes": 10}, "id": "high"},
            {"trigger": "state", "entity_id": SENSOR, "to": ["unavailable", "unknown"], "for": {"minutes": 30}, "id": "lost"},
        ],
        "conditions": [],
        "actions": [
            {"choose": [
                {"conditions": [{"condition": "trigger", "id": "lost"}],
                 "sequence": [{"action": notify, "data": {"title": "Hồ cá", "message": "Cảm biến nhiệt độ nước mất tín hiệu."}}]},
            ], "default": [
                {"action": notify, "data": {"title": "Hồ cá", "message": f"Nhiệt độ nước ngoài ngưỡng {low}–{high} °C: {message}"}},
            ]},
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--notify", default="notify.mobile_app_google_bing")
    parser.add_argument("--low", type=float, default=22)
    parser.add_argument("--high", type=float, default=31)
    args = parser.parse_args()
    env = load_env()
    resp = httpx.post(f"{env['HA_URL']}/api/config/automation/config/{AUTOMATION_ID}",
                      headers={"Authorization": f"Bearer {env['HA_TOKEN']}"},
                      json=build(args.notify, args.low, args.high), timeout=20)
    print(resp.status_code, resp.text[:200])
    resp.raise_for_status()


if __name__ == "__main__":
    main()
