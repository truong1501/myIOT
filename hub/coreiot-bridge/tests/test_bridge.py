"""No network: python -m unittest discover -s tests (from hub/coreiot-bridge)."""
import json
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bridge import mapping  # noqa: E402
from bridge.core import Bridge, Config  # noqa: E402

BASE = "aquarium/v1/tank_01"
NODE = "aquanode_0000aabbccdd"
STATE = {"uptime_s": 44, "water_temperature_c": 28.5, "temperature_error": None, "distance_cm": 15.3,
         "distance_raw_cm": 15.7, "below_full_cm": 0.3, "level_mv": 420, "overflow": False, "pump_in": 0,
         "pump_out": 0, "fan": 68, "fan_mode": "auto",
         "wc": {"phase": "idle", "target_cm": None, "result": "DONE"},
         "cmd": {"seq": 3, "name": "water_change", "error": None}}


class MappingTest(unittest.TestCase):
    def test_topics(self):
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/nodes/{NODE}/state"), mapping.Message("state", NODE))
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/telemetry/distance/{NODE}"),
                         mapping.Message("distance", NODE))
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/telemetry/room_environment"),
                         mapping.Message("room", "jarvis"))
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/nodes/jarvis/status"), mapping.Message("status", "jarvis"))
        self.assertIsNone(mapping.parse_topic(BASE, f"{BASE}/nodes/{NODE}/set/fan"))
        self.assertIsNone(mapping.parse_topic(BASE, "homeassistant/sensor/x/y/config"))

    def test_state_is_flat_and_has_no_nulls(self):
        values = mapping.state_telemetry(STATE)
        self.assertEqual(values["wc_phase"], "idle")
        self.assertEqual(values["cmd_seq"], 3)
        self.assertNotIn("wc_target_cm", values)          # null dropped
        self.assertEqual(values["temperature_error"], "")  # error null -> "" so alarms clear
        self.assertEqual(values["cmd_error"], "")
        self.assertTrue(values["temperature_ok"])
        self.assertNotIn(None, values.values())
        self.assertFalse(any(isinstance(v, dict) for v in values.values()))

    def test_sensor_failure(self):
        values = mapping.state_telemetry({**STATE, "water_temperature_c": None, "temperature_error": "DISCONNECTED"})
        self.assertFalse(values["temperature_ok"])
        self.assertEqual(values["temperature_error"], "DISCONNECTED")
        self.assertNotIn("water_temperature_c", values)

    def test_room_and_distance(self):
        self.assertEqual(mapping.room_telemetry({"air_temp_c": 27.1, "humidity_pct": 61.0}),
                         {"room_temperature_c": 27.1, "room_humidity_pct": 61.0})
        self.assertEqual(mapping.distance_telemetry({"valid": False, "median_cm": None, "error_code": "TIMEOUT"}),
                         {"distance_valid": False, "distance_error_code": "TIMEOUT"})

    def test_rpc_commands(self):
        self.assertEqual(mapping.rpc_to_command("setPumpIn", 40), ("pump_in", "40"))
        self.assertEqual(mapping.rpc_to_command("setPumpOut", {"value": "12.6"}), ("pump_out", "13"))
        self.assertEqual(mapping.rpc_to_command("setFan", "auto"), ("fan", "auto"))
        self.assertEqual(mapping.rpc_to_command("setFanMode", True), ("fan", "setpoint"))
        self.assertEqual(mapping.rpc_to_command("setFanMode", "auto"), ("fan", "auto"))
        self.assertTrue(mapping.rpc_read("getFanMode", {"fan_mode": "setpoint"}))
        self.assertFalse(mapping.rpc_read("getFanMode", {"fan_mode": "fixed"}))
        self.assertEqual(mapping.rpc_to_command("setFanMode", False), ("settings", '{"fan_mode":"fixed"}'))
        self.assertEqual(mapping.rpc_to_command("waterChange", {"action": "drain", "cm": 3}),
                         ("water_change", '{"action":"drain","cm":3}'))
        self.assertEqual(mapping.rpc_to_command("setSettings", '{"fan_on_c": 27}'), ("settings", '{"fan_on_c":27}'))
        for method, params, code in [("setPumpIn", 150, "BAD_VALUE"), ("setFan", "x", "BAD_VALUE"),
                                     ("waterChange", {"action": "boil"}, "BAD_ACTION"),
                                     ("setSettings", "{", "BAD_JSON"), ("reboot", None, "UNKNOWN_METHOD")]:
            with self.assertRaises(mapping.RpcError) as ctx:
                mapping.rpc_to_command(method, params)
            self.assertEqual(str(ctx.exception), code)


class FakeClock:
    def __init__(self):
        self.now = 1_700_000_000.0

    def __call__(self):
        return self.now


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.cloud, self.local = [], []
        self.clock = FakeClock()
        self.bridge = Bridge(Config(command_timeout_s=0.5), self.local_pub, self.cloud_pub, clock=self.clock)

    def cloud_pub(self, topic, payload):
        self.cloud.append((topic, json.loads(payload)))
        return True

    def local_pub(self, topic, payload):
        self.local.append((topic, payload))
        return True

    def send(self, suffix, payload, retained=False):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        self.bridge.on_local(f"{BASE}/{suffix}", data.encode(), retained)

    def topics(self):
        return [t for t, _ in self.cloud]

    def test_online_state_settings_offline(self):
        self.send(f"nodes/{NODE}/status", "online")
        self.assertEqual(self.cloud[0], ("v1/gateway/connect", {"device": "AquaNode tank_01", "type": "AquaNode"}))
        self.send(f"nodes/{NODE}/settings", {"fan_on_c": 27.0, "publish_period_s": 10})
        self.assertIn(("v1/gateway/attributes", {"AquaNode tank_01": {"fan_on_c": 27.0, "publish_period_s": 10}}),
                      self.cloud)
        self.send(f"nodes/{NODE}/state", STATE)
        topic, body = self.cloud[-1]
        self.assertEqual(topic, "v1/gateway/telemetry")
        point = body["AquaNode tank_01"][0]
        self.assertEqual(point["ts"], int(self.clock.now * 1000))
        self.assertEqual(point["values"]["water_temperature_c"], 28.5)
        self.send(f"nodes/{NODE}/status", "offline")
        self.assertEqual(self.cloud[-1], ("v1/gateway/disconnect", {"device": "AquaNode tank_01"}))

    def test_rate_limit_coalesces(self):
        self.send(f"nodes/{NODE}/state", STATE)
        sent = self.topics().count("v1/gateway/telemetry")
        self.send(f"nodes/{NODE}/state", {**STATE, "pump_in": 50})   # 0 s later: held back
        self.send(f"nodes/{NODE}/state", {**STATE, "pump_in": 60})
        self.assertEqual(self.topics().count("v1/gateway/telemetry"), sent)
        self.clock.now += 2
        self.bridge.flush()
        self.assertEqual(self.cloud[-1][1]["AquaNode tank_01"][0]["values"]["pump_in"], 60)

    def test_jarvis_is_its_own_device(self):
        self.send("telemetry/room_environment", {"air_temp_c": 27.1, "humidity_pct": 61.0})
        self.assertIn(("v1/gateway/connect", {"device": "Jarvis room tank_01", "type": "JarvisRoomSensor"}),
                      self.cloud)
        self.assertEqual(self.cloud[-1][1]["Jarvis room tank_01"][0]["values"]["room_humidity_pct"], 61.0)

    def test_cloud_reconnect_reannounces(self):
        self.send(f"nodes/{NODE}/settings", {"fan_on_c": 27.0})
        self.cloud.clear()
        self.bridge.on_cloud_connected()
        self.assertEqual(self.topics()[0], "v1/gateway/connect")
        self.assertIn(("v1/gateway/attributes", {"AquaNode tank_01": {"fan_on_c": 27.0}}), self.cloud)

    def test_retained_messages_of_a_replaced_board_are_ignored(self):
        old, new = "aquanode_2064a4da3bd8", NODE
        self.send(f"nodes/{new}/status", "online", retained=True)
        self.send(f"nodes/{new}/settings", {"overflow_mv": 1950}, retained=True)
        self.send(f"nodes/{old}/status", "offline", retained=True)
        self.send(f"nodes/{old}/settings", {"overflow_mv": 1500}, retained=True)
        self.assertEqual(self.cloud, [])
        self.send(f"nodes/{new}/state", STATE)
        self.assertEqual(self.cloud[0][0], "v1/gateway/connect")
        attrs = {}
        for topic, body in self.cloud:
            if topic == "v1/gateway/attributes":
                attrs.update(body["AquaNode tank_01"])
        self.assertEqual(attrs["node_status"], "online")
        self.assertEqual(attrs["node_id"], new)
        self.assertEqual(attrs["overflow_mv"], 1950)
        self.assertNotIn("v1/gateway/disconnect", self.topics())
        self.send(f"nodes/{old}/status", "offline")
        self.assertNotIn("v1/gateway/disconnect", self.topics())
        self.assertEqual(self.bridge.aquanode_id, new)

    def test_board_swapped_while_running(self):
        old = "aquanode_2064a4da3bd8"
        self.send(f"nodes/{old}/state", STATE)
        self.assertEqual(self.bridge.aquanode_id, old)
        self.cloud.clear()
        self.send(f"nodes/{NODE}/state", STATE)
        self.assertEqual(self.bridge.aquanode_id, NODE)
        self.assertEqual(self.cloud[0], ("v1/gateway/connect", {"device": "AquaNode tank_01", "type": "AquaNode"}))
        self.assertIn(("v1/gateway/attributes", {"AquaNode tank_01": {"node_status": "online", "node_id": NODE,
                                                                       "tank_id": "tank_01"}}), self.cloud)
        threading.Thread(target=lambda: (time.sleep(0.05), self.send(
            f"nodes/{NODE}/state", {**STATE, "cmd": {"seq": 4, "name": "fan", "error": None}}))).start()
        self.assertEqual(self.rpc("setFan", "auto"), {"ok": True})
        self.assertEqual(self.local[-1], (f"{BASE}/nodes/{NODE}/set/fan", "auto"))

    def rpc(self, method, params, device="AquaNode tank_01"):
        self.bridge.on_rpc(json.dumps({"device": device, "data": {"id": 7, "method": method,
                                                                    "params": params}}).encode())
        topic, body = self.cloud[-1]
        self.assertEqual(topic, "v1/gateway/rpc")
        self.assertEqual(body["id"], 7)
        return body["data"]

    def test_rpc_accepted_and_refused(self):
        self.send(f"nodes/{NODE}/state", STATE)

        def node_answers(seq, error):
            while not self.local:  # wait for the bridge to publish set/<name>
                time.sleep(0.01)
            self.send(f"nodes/{NODE}/state", {**STATE, "cmd": {"seq": seq, "name": "pump_in", "error": error}})

        threading.Thread(target=node_answers, args=(4, None)).start()
        self.assertEqual(self.rpc("setPumpIn", 40), {"ok": True})
        self.assertEqual(self.local[0], (f"{BASE}/nodes/{NODE}/set/pump_in", "40"))

        self.local.clear()
        threading.Thread(target=node_answers, args=(5, "OVERFLOW")).start()
        self.assertEqual(self.rpc("setPumpIn", 40), {"ok": False, "error": "OVERFLOW"})

    def test_rpc_errors(self):
        self.assertEqual(self.rpc("setPumpIn", 40), {"ok": False, "error": "NODE_OFFLINE"})
        self.send(f"nodes/{NODE}/state", STATE)
        self.assertEqual(self.rpc("setPumpIn", 400), {"ok": False, "error": "BAD_VALUE"})
        self.assertEqual(self.rpc("getFan", None), {"ok": True, "value": 68})
        self.assertEqual(self.rpc("setPumpIn", 40), {"ok": False, "error": "NO_REPLY"})  # node silent 0.5 s
        self.assertEqual(self.rpc("setPumpIn", 40, device="Jarvis room tank_01"),
                         {"ok": False, "error": "UNKNOWN_METHOD"})


if __name__ == "__main__":
    unittest.main()
