"""No network: python -m unittest discover -s tests (from hub/coreiot-bridge)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bridge.core import Bridge, Config  # noqa: E402
from bridge.sockets import SocketConfig, SocketManager, parse_entities, parse_names  # noqa: E402

DEVICE = "Aquarium sockets tank_01"
ENTITIES = {"light": "switch.aquarium_socket_outlet_2", "filter": "switch.living_room_aquarium_socket_usb_switch",
            "co2": "switch.co2", "fan": "switch.aquarium_socket_outlet_4"}


class FakeHA:
    def __init__(self):
        self.st = {e: "off" for e in ENTITIES.values()}
        self.st["switch.other"] = "on"
        self.calls = []
        self.down = False

    def states(self):
        if self.down:
            raise OSError("connection refused")
        return dict(self.st)

    def turn(self, entity_id, on):
        if self.down:
            raise OSError("connection refused")
        self.calls.append((entity_id, on))
        self.st[entity_id] = "on" if on else "off"


class SocketTest(unittest.TestCase):
    def setUp(self):
        self.cloud, self.ha = [], FakeHA()
        self.bridge = Bridge(Config(), lambda t, p: True, self.pub, clock=lambda: 1_700_000_000.0)
        cfg = SocketConfig(entities=dict(ENTITIES), device_name=DEVICE, readonly={"fan"}, confirm={"filter"})
        self.bridge.sockets = self.sockets = SocketManager(cfg, self.ha, self.pub, self.bridge.clock)

    def pub(self, topic, payload):
        self.cloud.append((topic, json.loads(payload)))
        return True

    def telemetry(self):
        return [b[DEVICE][0]["values"] for t, b in self.cloud if t == "v1/gateway/telemetry"]

    def rpc(self, method, params=None):
        self.bridge.on_rpc(json.dumps({"device": DEVICE, "data": {"id": 9, "method": method,
                                                                    "params": params}}).encode())
        topic, body = self.cloud[-1]
        self.assertEqual((topic, body["device"], body["id"]), ("v1/gateway/rpc", DEVICE, 9))
        return body["data"]

    def test_parse_env(self):
        self.assertEqual(parse_entities(" Light=switch.a , co2=switch.b,"), {"light": "switch.a", "co2": "switch.b"})
        self.assertEqual(parse_names("Fan, filter"), {"fan", "filter"})
        for bad in ("light", "light=nodot", "my light=switch.a"):
            with self.assertRaises(ValueError):
                parse_entities(bad)

    def test_first_poll_connects_and_sends_every_socket(self):
        self.sockets.poll()
        self.assertEqual(self.cloud[0], ("v1/gateway/connect", {"device": DEVICE, "type": "AquariumSockets"}))
        self.assertEqual(self.cloud[1][0], "v1/gateway/attributes")
        values = self.telemetry()[0]
        self.assertEqual(values["light_on"], False)
        self.assertEqual(values["filter_available"], True)
        self.assertNotIn("other_on", values)

    def test_heartbeat_reconnects_and_resends_when_idle(self):
        now = [1_700_000_000.0]
        self.sockets.clock = lambda: now[0]
        self.sockets.poll()
        now[0] += 100                              # quiet, but before heartbeat_s: nothing sent
        self.sockets.poll()
        self.assertEqual(len(self.telemetry()), 1)
        self.cloud.clear()
        now[0] += 200                              # 300 s without traffic >= heartbeat_s (240)
        self.sockets.poll()
        self.assertEqual(self.cloud[0], ("v1/gateway/connect", {"device": DEVICE, "type": "AquariumSockets"}))
        values = self.telemetry()[-1]
        self.assertEqual(values["light_on"], False)
        self.assertEqual(len(values), 2 * len(ENTITIES))
        self.cloud.clear()
        now[0] += 10                               # the heartbeat reset the timer
        self.sockets.poll()
        self.assertEqual(self.cloud, [])

    def test_only_changes_are_sent(self):
        self.sockets.poll()
        self.sockets.poll()
        self.assertEqual(len(self.telemetry()), 1)
        self.ha.st["switch.co2"] = "on"           # switched in the Tuya app or HA
        self.sockets.poll()
        self.assertEqual(self.telemetry()[-1], {"co2_available": True, "co2_on": True})
        self.ha.st["switch.co2"] = "unavailable"  # socket lost Wi-Fi
        self.sockets.poll()
        self.assertEqual(self.telemetry()[-1], {"co2_available": False})

    def test_ha_down_keeps_last_values(self):
        self.sockets.poll()
        self.ha.down = True
        self.sockets.poll()
        self.assertEqual(len(self.telemetry()), 1)
        self.assertEqual(self.rpc("setLight", True), {"ok": False, "error": "HA_ERROR"})

    def test_set_and_get(self):
        self.sockets.poll()
        self.assertEqual(self.rpc("setLight", True), {"ok": True})            # ThingsBoard switch widget
        self.assertEqual(self.ha.calls[-1], ("switch.aquarium_socket_outlet_2", True))
        self.assertIn({"light_available": True, "light_on": True}, self.telemetry())
        self.assertEqual(self.rpc("getLight"), {"ok": True, "value": True})
        self.assertEqual(self.rpc("setSwitch", {"name": "co2", "on": "on"}), {"ok": True})
        self.assertEqual(self.rpc("getSwitch", '{"name":"co2"}'), {"ok": True, "value": True})
        self.assertEqual(self.rpc("setCo2", {"value": False}), {"ok": True})
        self.assertEqual(self.rpc("getSwitches")["value"], {"light": True, "filter": False, "co2": False,
                                                            "fan": False})

    def test_safety(self):
        self.sockets.poll()
        self.assertEqual(self.rpc("setFan", True), {"ok": False, "error": "READ_ONLY"})
        self.assertEqual(self.rpc("setFilter", True), {"ok": True})            # on needs no confirm
        self.assertEqual(self.rpc("setFilter", False), {"ok": False, "error": "CONFIRM_REQUIRED"})
        self.assertEqual(self.rpc("setSwitch", {"name": "filter", "on": False, "confirm": "yes"}),
                         {"ok": False, "error": "CONFIRM_REQUIRED"})
        self.assertEqual(self.rpc("setFilter", {"value": False, "confirm": True}), {"ok": True})
        self.assertEqual([c for c in self.ha.calls if c[0] == ENTITIES["fan"]], [])

    def test_bad_requests(self):
        self.sockets.poll()
        self.assertEqual(self.rpc("setSwitch", {"name": "heater", "on": True}), {"ok": False, "error": "UNKNOWN_SOCKET"})
        self.assertEqual(self.rpc("setLight", "maybe"), {"ok": False, "error": "BAD_VALUE"})
        self.assertEqual(self.rpc("reboot"), {"ok": False, "error": "UNKNOWN_METHOD"})
        self.assertEqual(self.ha.calls, [])

    def test_cloud_reconnect_resends(self):
        self.sockets.poll()
        self.cloud.clear()
        self.bridge.on_cloud_connected()
        self.assertEqual(self.cloud[0][0], "v1/gateway/connect")
        self.assertEqual(self.telemetry()[0]["light_on"], False)

    def test_aquanode_rpc_untouched(self):
        self.bridge.on_rpc(json.dumps({"device": "AquaNode tank_01",
                                       "data": {"id": 1, "method": "setLight", "params": True}}).encode())
        self.assertEqual(self.cloud[-1][1]["data"], {"ok": False, "error": "UNKNOWN_METHOD"})
        self.assertEqual(self.ha.calls, [])


if __name__ == "__main__":
    unittest.main()
