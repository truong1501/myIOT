import json
import os
import tempfile
import unittest
from datetime import datetime

from lights import LightScheduler, desired_on, parse_hhmm, validate_schedule


class Clock:
    def __init__(self, hhmm):
        self.set(hhmm)

    def set(self, hhmm):
        h, m = map(int, hhmm.split(":"))
        self.value = datetime(2026, 11, 6, h, m)

    def __call__(self):
        return self.value


class LightTests(unittest.TestCase):
    def test_window(self):
        on, off = parse_hhmm("08:00"), parse_hhmm("20:00")
        self.assertFalse(desired_on(parse_hhmm("07:59"), on, off))
        self.assertTrue(desired_on(on, on, off))
        self.assertFalse(desired_on(off, on, off))
        # Overnight window 22:00 -> 06:00.
        on, off = parse_hhmm("22:00"), parse_hhmm("06:00")
        self.assertTrue(desired_on(parse_hhmm("23:30"), on, off))
        self.assertTrue(desired_on(parse_hhmm("05:59"), on, off))
        self.assertFalse(desired_on(parse_hhmm("12:00"), on, off))

    def test_validation(self):
        for bad in ("24:00", "8:00", "08:60", "", "0800"):
            with self.assertRaises(ValueError):
                parse_hhmm(bad)
        with self.assertRaises(ValueError):
            validate_schedule([{"entity_id": "sensor.x", "on": "08:00", "off": "20:00"}])
        with self.assertRaises(ValueError):
            validate_schedule([{"entity_id": "light.a", "on": "08:00", "off": "08:00"}])
        with self.assertRaises(ValueError):
            validate_schedule([{"entity_id": "light.a", "on": "08:00", "off": "20:00"}] * 2)
        e = validate_schedule([{"entity_id": "switch.den_ho", "on": "08:00", "off": "20:00"}])[0]
        self.assertEqual(e["name"], "switch.den_ho")
        self.assertTrue(e["enabled"])

    def test_scheduler_edges_and_manual_override(self):
        calls = []
        clock = Clock("07:00")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "lights.json")
            s = LightScheduler(path, lambda e, on: calls.append((e, on)), clock)
            s.replace([{"entity_id": "light.ho", "on": "08:00", "off": "20:00"}])
            s.tick()
            self.assertEqual(calls, [("light.ho", False)])  # applies current window once
            s.tick()
            self.assertEqual(len(calls), 1)  # no repeat: manual changes in HA are respected
            clock.set("08:00")
            s.tick()
            self.assertEqual(calls[-1], ("light.ho", True))
            clock.set("20:00")
            s.tick()
            self.assertEqual(calls[-1], ("light.ho", False))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)[0]["entity_id"], "light.ho")
            # Reload from disk after a restart.
            self.assertEqual(LightScheduler(path, lambda e, on: None, clock).entries[0]["off"], "20:00")

    def test_failed_switch_is_retried(self):
        attempts = []

        def flaky(entity, on):
            attempts.append(on)
            if len(attempts) == 1:
                raise ConnectionError("HA down")

        with tempfile.TemporaryDirectory() as d:
            s = LightScheduler(os.path.join(d, "l.json"), flaky, Clock("09:00"))
            s.replace([{"entity_id": "light.ho", "on": "08:00", "off": "20:00"}])
            s.tick()
            s.tick()
            self.assertEqual(attempts, [True, True])
            self.assertIsNotNone(s.events[1]["error"])
            self.assertIsNone(s.events[0]["error"])

    def test_disabled_entry_is_ignored(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            s = LightScheduler(os.path.join(d, "l.json"), lambda e, on: calls.append(on), Clock("09:00"))
            s.replace([{"entity_id": "light.ho", "on": "08:00", "off": "20:00", "enabled": False}])
            s.tick()
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
