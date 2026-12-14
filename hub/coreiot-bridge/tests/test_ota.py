"""OTA through CoreIOT (bridge/ota.py) with fakes: no network, no files outside a temp dir."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bridge import mapping  # noqa: E402
from bridge.core import Bridge, Config  # noqa: E402
from bridge.ota import OtaConfig, OtaManager  # noqa: E402

BASE = "aquarium/v1/tank_01"
NODE = "aquanode_0000aabbccdd"
DEV = "AquaNode tank_01"
IMAGE = b"\xe9" + bytes(range(256)) * 40 + b"AQSG"  # content does not matter to the bridge
SHA = hashlib.sha256(IMAGE).hexdigest()
FW = {"current_fw_title": "aquanode-nodemcu32", "current_fw_version": "1.4.0"}
ASSIGN = {"fw_title": "aquanode-nodemcu32", "fw_version": "1.4.1", "fw_size": len(IMAGE),
          "fw_checksum": SHA, "fw_checksum_algorithm": "SHA256"}
STATE = {"uptime_s": 44, "pump_in": 0, "pump_out": 0, "fan": 0, "cmd": {"seq": 1, "name": "", "error": None}}


class Clock:
    now = 1_700_000_000.0

    def __call__(self):
        return self.now


class OtaBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cloud, self.local, self.fetched = [], [], []
        self.clock = Clock()
        self.image = IMAGE
        self.bridge = Bridge(Config(), self.local_pub, self.cloud_pub, clock=self.clock)
        self.bridge.ota = OtaManager(OtaConfig(public_url="https://192.168.101.7:8443/", cache_dir=Path(self.tmp.name)),
                                     self.fetch, self.bridge.ota_report, self.bridge.ota_send_command,
                                     clock=self.clock, spawn=lambda fn: fn())  # synchronous download

    def tearDown(self):
        self.tmp.cleanup()

    def fetch(self, title, version):
        self.fetched.append((title, version))
        return self.image

    def cloud_pub(self, topic, payload):
        self.cloud.append((topic, json.loads(payload)))
        return True

    def local_pub(self, topic, payload):
        self.local.append((topic, payload))
        return True

    def send(self, suffix, payload, retained=False):
        self.bridge.on_local(f"{BASE}/{suffix}", json.dumps(payload).encode(), retained)

    def assign(self, attrs=ASSIGN):
        self.bridge.on_cloud_attributes("v1/gateway/attributes", json.dumps({"device": DEV, "data": attrs}).encode())

    def fw_states(self):
        out = []
        for topic, body in self.cloud:
            if topic == "v1/gateway/telemetry" and DEV in body:
                values = body[DEV][0]["values"]
                if "fw_state" in values:
                    out.append((values["fw_state"], values.get("fw_error", "")))
        return out

    def ota_commands(self):
        return [json.loads(p) for t, p in self.local if t == f"{BASE}/nodes/{NODE}/set/ota"]

    def node_live(self):
        self.send(f"nodes/{NODE}/state", STATE)
        self.send(f"nodes/{NODE}/fw", FW)

    # ------------------------------------------------------------------ tests
    def test_topics(self):
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/nodes/{NODE}/ota"), mapping.Message("ota", NODE))
        self.assertEqual(mapping.parse_topic(BASE, f"{BASE}/nodes/{NODE}/fw"), mapping.Message("fw", NODE))
        self.assertIsNone(mapping.parse_topic(BASE, f"{BASE}/nodes/{NODE}/set/ota"))

    def test_assignment_to_update(self):
        self.node_live()
        values = self.cloud[-1][1][DEV][0]["values"]
        self.assertEqual(values["current_fw_version"], "1.4.0")
        self.assign()
        self.assertEqual(self.fetched, [("aquanode-nodemcu32", "1.4.1")])
        self.assertEqual(self.fw_states(), [("DOWNLOADING", ""), ("DOWNLOADED", "")])
        cmd = self.ota_commands()[0]
        self.assertEqual(cmd, {"title": "aquanode-nodemcu32", "version": "1.4.1", "size": len(IMAGE), "sha256": SHA,
                               "url": "https://192.168.101.7:8443/fw/aquanode-nodemcu32-1.4.1.bin"})
        self.assertEqual((Path(self.tmp.name) / "aquanode-nodemcu32-1.4.1.bin").read_bytes(), IMAGE)

        # The node reports each step; all of them reach CoreIOT, none coalesced away by the rate limit.
        for state, progress in [("DOWNLOADING", 0), ("DOWNLOADING", 50), ("DOWNLOADED", 100), ("VERIFIED", 100),
                                ("UPDATING", 100)]:
            self.send(f"nodes/{NODE}/ota", {"fw_state": state, "fw_error": "", "fw_progress": progress,
                                            "fw_title": "aquanode-nodemcu32", "fw_version": "1.4.1"})
        self.assertEqual([s for s, _ in self.fw_states()][2:], ["DOWNLOADING", "DOWNLOADING", "DOWNLOADED", "VERIFIED",
                                                                "UPDATING"])
        self.assertEqual(self.cloud[-1][1][DEV][0]["values"]["fw_progress"], 100)
        # New image boots: it publishes its version at once, then self-tests (UPDATING) for up to 120 s.
        # The bridge must not call it UPDATED yet (it used to: UPDATED -> UPDATING -> UPDATED on CoreIOT).
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.1"})
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATING", "fw_error": "", "fw_version": "1.4.1"})
        self.assertEqual(self.fw_states()[-1], ("UPDATING", ""))
        self.assertNotIn(("UPDATED", ""), self.fw_states())
        self.assertEqual(self.bridge.ota.job.phase, "sent")
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_progress": 100,
                                        "fw_version": "1.4.1"})
        self.assertEqual(self.fw_states()[-1], ("UPDATED", ""))
        self.assertEqual(self.fw_states().count(("UPDATED", "")), 1)
        self.assertEqual(self.bridge.ota.job.phase, "done")
        # Ten minutes later: no timeout for a finished job, and the same assignment is not run again.
        self.clock.now += 700
        self.bridge.tick()
        self.assign()
        self.assertEqual(len(self.fetched), 1)
        self.assertNotIn(("FAILED", "TIMEOUT"), self.fw_states())

    def test_assignment_waits_for_the_node(self):
        self.assign()  # package assigned before the bridge knows what the node runs
        self.assertEqual(self.fetched, [])
        self.node_live()
        self.assertEqual(len(self.ota_commands()), 1)

    def test_already_running_that_version(self):
        self.node_live()
        self.assign({**ASSIGN, "fw_version": "1.4.0"})
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.fw_states(), [("UPDATED", "")])  # CoreIOT's INITIATED ends: nothing to update

    def test_checksum_and_size_checks(self):
        self.node_live()
        self.image = IMAGE[:-1] + b"X"
        self.assign()
        self.assertEqual(self.fw_states()[-1], ("FAILED", "CHECKSUM_MISMATCH"))
        self.assertEqual(self.ota_commands(), [])
        self.image = IMAGE + b"!"
        self.assign({**ASSIGN, "fw_version": "1.4.2", "fw_checksum": hashlib.sha256(self.image).hexdigest()})
        self.assertEqual(self.fw_states()[-1], ("FAILED", "SIZE_MISMATCH"))
        self.assertEqual(self.ota_commands(), [])

    def test_node_refusal_ends_the_job(self):
        self.node_live()
        self.assign()
        self.send(f"nodes/{NODE}/ota", {"fw_state": "FAILED", "fw_error": "PUMP_RUNNING", "fw_progress": 0,
                                        "fw_version": "1.4.1"})
        self.assertEqual(self.fw_states()[-1], ("FAILED", "PUMP_RUNNING"))
        self.assertEqual(self.bridge.ota.job.phase, "done")
        # Retry from the dashboard once the pump is off: RPC startOta, same flow.
        self.assertEqual(self.rpc("startOta", {"title": "aquanode-nodemcu32", "version": "1.4.1"}),
                         {"ok": True, "fw_state": "DOWNLOADING"})
        self.assertEqual(len(self.ota_commands()), 2)

    def test_timeout(self):
        self.node_live()
        self.assign()
        self.clock.now += 601
        self.bridge.tick()
        self.assertEqual(self.fw_states()[-1], ("FAILED", "TIMEOUT"))

    def test_self_test_failure_rolls_back(self):
        self.node_live()
        self.assign()
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.1"})
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATING", "fw_version": "1.4.1"})
        self.send(f"nodes/{NODE}/ota", {"fw_state": "FAILED", "fw_error": "SELFTEST_MQTT", "fw_version": "1.4.1"})
        self.assertEqual(self.bridge.ota.job.phase, "done")
        self.send(f"nodes/{NODE}/fw", FW)  # old image again
        self.send(f"nodes/{NODE}/ota", {"fw_state": "FAILED", "fw_error": "ROLLED_BACK", "fw_version": "1.4.1"})
        self.assertNotIn(("UPDATED", ""), self.fw_states())
        self.assertEqual(self.fw_states()[-1], ("FAILED", "ROLLED_BACK"))
        self.clock.now += 700
        self.bridge.tick()
        self.assertNotIn(("FAILED", "TIMEOUT"), self.fw_states())
        self.assertEqual(len(self.fetched), 1)  # no retry loop after a rollback

    def test_lost_updated_message(self):
        self.node_live()
        self.assign()
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.1"})
        self.clock.now += 601
        self.bridge.tick()
        self.assertEqual(self.fw_states()[-1], ("UPDATED", ""))
        self.assertNotIn(("FAILED", "TIMEOUT"), self.fw_states())

    def test_node_offline(self):
        self.send(f"nodes/{NODE}/fw", FW)
        self.send(f"nodes/{NODE}/status", "offline")
        self.assign()
        self.assertEqual(self.fw_states()[-1], ("FAILED", "NODE_OFFLINE"))

    def rpc(self, method, params):
        self.bridge.on_rpc(json.dumps({"device": DEV, "data": {"id": 9, "method": method, "params": params}}).encode())
        topic, body = [(t, b) for t, b in self.cloud if t == "v1/gateway/rpc"][-1]
        return body["data"]

    def test_rpc_start_ota(self):
        self.node_live()
        self.assertEqual(self.rpc("startOta", {"title": "aquanode-yolo_uno"}), {"ok": False, "error": "BAD_VALUE"})
        self.assertEqual(self.rpc("startOta", {"title": "jarvis", "version": "2"}), {"ok": False, "error": "WRONG_TITLE"})
        self.assertEqual(self.rpc("startOta", {"title": "aquanode-nodemcu32", "version": "1.4.1"}),
                         {"ok": True, "fw_state": "DOWNLOADING"})
        cmd = self.ota_commands()[-1]
        self.assertEqual((cmd["version"], cmd["sha256"]), ("1.4.1", SHA))  # no CoreIOT checksum: sha256 of the file
        self.assertEqual(self.rpc("startOta", {"title": "aquanode-nodemcu32", "version": "1.4.2"}),
                         {"ok": False, "error": "OTA_BUSY"})

    def test_attribute_request_and_response(self):
        self.node_live()
        reqs = [b for t, b in self.cloud if t == "v1/gateway/attributes/request"]
        self.assertEqual(sorted(r["key"] for r in reqs), sorted(ASSIGN))
        self.assertTrue(all(r["device"] == DEV and r["client"] is False for r in reqs))
        for r in reqs:
            self.bridge.on_cloud_attributes("v1/gateway/attributes/response", json.dumps(
                {"id": r["id"], "device": DEV, "value": ASSIGN[r["key"]]}).encode())
        self.assertEqual(len(self.ota_commands()), 1)
        # Other devices and unknown ids are ignored.
        self.bridge.on_cloud_attributes("v1/gateway/attributes", json.dumps(
            {"device": "Jarvis room tank_01", "data": {**ASSIGN, "fw_version": "9"}}).encode())
        self.bridge.on_cloud_attributes("v1/gateway/attributes/response", b'{"id": 999, "device": "AquaNode tank_01"}')
        self.assertEqual(len(self.ota_commands()), 1)

    def test_retained_fw_is_used_once_the_node_is_live(self):
        self.send(f"nodes/{NODE}/fw", FW, retained=True)        # bridge restarted: retained first ...
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_version": "1.4.0"}, retained=True)
        self.assertEqual(self.cloud, [])
        self.assign()
        self.assertEqual(self.fetched, [])
        self.send(f"nodes/{NODE}/state", STATE)                   # ... then the node's live state
        self.assertEqual(len(self.ota_commands()), 1)
        self.assertNotIn(("UPDATED", ""), self.fw_states())       # the retained history was not forwarded

    # ------------------------------------------------------------------ local flash from the Pi page
    def local_request(self, version="1.4.5", data=None, sha=None, title="aquanode-nodemcu32"):
        d = Path(self.tmp.name) / "local"
        d.mkdir(exist_ok=True)
        self.bridge.ota.cfg.local_dir = d
        data = IMAGE if data is None else data
        (d / f"{title}-{version}.bin").write_bytes(data)
        (d / "request.json").write_text(json.dumps({"title": title, "version": version, "request_id": "r1",
                                                    "sha256": sha or hashlib.sha256(data).hexdigest()}))
        self.bridge.tick()
        return json.loads((d / "status.json").read_text()), d

    def test_local_flash_runs_the_same_job(self):
        self.node_live()
        status, d = self.local_request()
        self.assertEqual((status["state"], status["error"], status["request_id"]), ("SENT", "", "r1"))
        self.assertFalse((d / "request.json").exists())
        self.assertEqual(self.fetched, [])  # nothing downloaded from CoreIOT
        cmd = self.ota_commands()[0]
        self.assertEqual(cmd["url"], "https://192.168.101.7:8443/fw/aquanode-nodemcu32-1.4.5.bin")
        self.assertEqual(cmd["sha256"], SHA)
        self.assertEqual((Path(self.tmp.name) / "aquanode-nodemcu32-1.4.5.bin").read_bytes(), IMAGE)
        self.assertEqual(self.fw_states(), [("DOWNLOADED", "")])
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_version": "1.4.5"})
        self.assertEqual(self.bridge.ota.job.phase, "done")

    def test_local_flash_is_not_undone_by_the_coreiot_assignment(self):
        self.node_live()
        self.bridge.ota.attrs.update({**ASSIGN, "fw_version": "1.4.0"})  # CoreIOT still assigns what runs now
        self.local_request()
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_version": "1.4.5"})
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.5"})
        self.assertEqual(len(self.ota_commands()), 1)  # no flash back to 1.4.0
        # also after a bridge restart: the skip is kept on disk
        again = OtaManager(self.bridge.ota.cfg, self.fetch, self.bridge.ota_report, self.bridge.ota_send_command,
                           clock=self.clock, spawn=lambda fn: fn())
        self.assertEqual(again.skip, ("aquanode-nodemcu32", "1.4.0"))
        # a new assignment on CoreIOT still runs
        self.assign({**ASSIGN, "fw_version": "1.4.6"})
        self.assertEqual(self.fetched, [("aquanode-nodemcu32", "1.4.6")])

    def test_local_flash_refusals(self):
        self.node_live()
        self.assertEqual(self.local_request(sha="0" * 64)[0]["error"], "CHECKSUM_MISMATCH")
        self.assertEqual(self.local_request(title="other-board")[0]["error"], "WRONG_TITLE")
        self.assertEqual(self.local_request(data=b"x" * (5 * 1024 * 1024))[0]["error"], "BAD_SIZE")
        self.assign()  # a CoreIOT job is running: no second one
        self.assertEqual(self.local_request()[0]["error"], "OTA_BUSY")
        self.assertEqual(len(self.ota_commands()), 1)

    def test_local_flash_node_offline(self):
        status, _ = self.local_request()
        self.assertEqual(status["error"], "NODE_OFFLINE")
        self.assertEqual(self.fw_states()[-1], ("FAILED", "NODE_OFFLINE"))

    # ------------------------------------------------------------ poll (CoreIOT push lost, 2026-12-13)
    def with_poll(self, assigned):
        self.polled = []
        def poll():
            self.polled.append(dict(assigned))
            return dict(assigned)
        self.bridge.ota.poll = poll
        self.bridge.ota.node_busy = self.bridge.ota_node_busy
        return assigned

    def poll_now(self):
        self.clock.now += 61
        self.bridge.tick()

    def test_poll_starts_an_assignment_whose_push_was_lost(self):
        self.node_live()
        self.local_request()  # flash from the Pi page, as on 2026-12-13
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_version": "1.4.5"})
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.5"})
        assigned = self.with_poll({**ASSIGN, "fw_version": "1.4.6"})  # assigned on CoreIOT, no push arrives
        self.poll_now()
        self.assertEqual(self.fetched, [("aquanode-nodemcu32", "1.4.6")])
        self.assertEqual(self.ota_commands()[-1]["version"], "1.4.6")
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_version": "1.4.6"})
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.6"})
        for _ in range(3):  # same assignment, already running: no second OTA
            self.poll_now()
        self.assertEqual(len(self.fetched), 1)
        self.assertEqual(len(self.polled), 4)
        self.assertEqual(assigned["fw_version"], "1.4.6")

    def test_poll_waits_while_a_pump_runs(self):
        self.node_live()
        self.send(f"nodes/{NODE}/state", {**STATE, "pump_in": 40})
        self.with_poll(ASSIGN)
        self.poll_now()
        self.assertEqual(self.fetched, [])  # node would refuse: wait, do not burn the assignment
        self.send(f"nodes/{NODE}/state", {**STATE, "wc": {"phase": "drain"}})
        self.poll_now()
        self.assertEqual(self.fetched, [])
        self.send(f"nodes/{NODE}/state", {**STATE, "wc": {"phase": "idle"}})
        self.poll_now()
        self.assertEqual(self.fetched, [("aquanode-nodemcu32", "1.4.1")])

    def test_assignment_of_the_running_version_is_confirmed_once(self):
        self.node_live()
        self.with_poll({**ASSIGN, "fw_version": "1.4.0"})  # what the node runs: CoreIOT says INITIATED
        self.poll_now()
        self.poll_now()
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.fw_states(), [("UPDATED", "")])

    def test_poll_is_rate_limited_and_survives_errors(self):
        self.node_live()
        calls = []
        def poll():
            calls.append(1)
            raise OSError("network")
        self.bridge.ota.poll = poll
        self.bridge.tick()
        self.bridge.tick()  # within 60 s: no second request
        self.assertEqual(len(calls), 1)
        self.poll_now()
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.bridge.ota.polling)

    def test_skip_overridden_assignment_is_not_run_by_poll(self):
        self.node_live()
        self.bridge.ota.attrs.update({**ASSIGN, "fw_version": "1.4.0"})
        self.local_request()  # 1.4.0 assignment overridden by the Pi page
        self.send(f"nodes/{NODE}/ota", {"fw_state": "UPDATED", "fw_error": "", "fw_version": "1.4.5"})
        self.send(f"nodes/{NODE}/fw", {**FW, "current_fw_version": "1.4.5"})
        self.with_poll({**ASSIGN, "fw_version": "1.4.0"})
        self.poll_now()
        self.assertEqual(self.fetched, [])
        self.assertEqual(len(self.ota_commands()), 1)


if __name__ == "__main__":
    unittest.main()
