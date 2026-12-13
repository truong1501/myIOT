"""Settings from the page: login, tokens in .env files, Jarvis files, restart requests, and the Flask routes.
No network, no Docker: temp dirs and a fake Home Assistant.   python -m unittest test_settings
"""
import io
import json
import os
import sys
import tempfile
import unittest
from base64 import b64encode
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

from apply import Apply  # noqa: E402
from auth import Credentials  # noqa: E402
from jarvis_settings import JarvisSettings  # noqa: E402
from secrets_store import SecretStore, mask, parse_env, replace_in_env  # noqa: E402

CONFIG = """provider: gemini  # gemini or openai
gemini_model: gemini-x-live
gemini_voice:  # Empty is the default voice
tone: Thân thiện.
model: gpt-realtime-mini
voice: marin

instructions: |
  Tên bạn là Jarvis.
  Trả lời ngắn.

# Written by hand
profile: |
  "Đèn" là đèn bàn.

# Allowlist
devices:
  switch.aquarium_socket_outlet_2:  # SC2
    fallback_name: đèn hồ
"""
TOKEN_A = "eyJhbGciOiJIUzI1NiJ9.aaaa.bbbbWXYZ"
TOKEN_B = "AIzaSyNEWNEWNEWNEW1234"


class AuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "auth.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_factory_then_change(self):
        c = Credentials(self.path)
        self.assertTrue(c.check("admin", "admin"))
        self.assertFalse(c.check("admin", "admin1"))
        self.assertTrue(c.factory)
        c.change("truong", None)                     # rename only: password stays admin
        self.assertTrue(c.check("truong", "admin"))
        self.assertFalse(c.check("admin", "admin"))
        self.assertTrue(c.factory)
        c.change("truong", "ca-vang-2026")
        self.assertFalse(c.factory)
        self.assertTrue(c.check("truong", "ca-vang-2026"))
        self.assertFalse(c.check("truong", "admin"))
        self.assertNotIn("ca-vang", Path(self.path).read_text())  # hashed
        c2 = Credentials(self.path)                   # survives a restart
        self.assertTrue(c2.check("truong", "ca-vang-2026"))
        self.assertEqual(c2.user, "truong")

    def test_rules(self):
        c = Credentials(self.path)
        for user, pw in [("", "abcd"), ("a b", "abcd"), ("a:b", "abcd"), ("x" * 33, "abcd"), ("tên", "abcd"),
                         ("ok", "abc"), ("ok", "x" * 65), ("ok", "mật khẩu")]:
            with self.assertRaises(ValueError, msg=(user, pw)):
                c.change(user, pw)
        self.assertTrue(c.check("admin", "admin"))  # nothing was saved

    def test_corrupt_file_falls_back_to_factory(self):
        Path(self.path).write_text("{not json")
        self.assertTrue(Credentials(self.path).check("admin", "admin"))


class SecretsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.files = {"jarvis": d / "jarvis.env", "coreiot": d / "coreiot.env", "aqua_ai": d / "aqua.env",
                      "web": d / "web.env"}
        self.files["jarvis"].write_text(f"# keys\nOPENAI_API_KEY=sk-old1234567890\nHA_TOKEN={TOKEN_A}\nGEMINI_API_KEY=\n")
        self.files["coreiot"].write_text(f"TANK_ID=tank_01\nHA_TOKEN={TOKEN_A}\nAQUANODE_ACCESS_TOKEN=devtok12345678\n")
        self.files["aqua_ai"].write_text("AQUANODE_ACCESS_TOKEN=devtok12345678\n")
        self.files["web"].write_text(f"HA_TOKEN={TOKEN_A}\n")
        self.store = SecretStore({k: str(v) for k, v in self.files.items()}, str(d / "backups"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_helpers(self):
        self.assertEqual(mask(""), "")
        self.assertEqual(mask("short"), "••••")
        self.assertEqual(mask(TOKEN_A), "••••WXYZ")
        self.assertEqual(parse_env('A=1\n# B=2\nexport C="x y"\n'), {"A": "1", "C": "x y"})
        self.assertEqual(replace_in_env("# c\nA=1\nB=2", "A", "9"), "# c\nA=9\nB=2\n")
        self.assertEqual(replace_in_env("A=1\n", "Z", "9"), "A=1\nZ=9\n")

    def test_list_never_shows_values(self):
        listing = self.store.list()
        text = json.dumps(listing)
        for secret in (TOKEN_A, "sk-old1234567890", "devtok12345678"):
            self.assertNotIn(secret, text)
        by = {s["id"]: s for s in listing}
        self.assertEqual(by["ha"]["masked"], "••••WXYZ")
        self.assertFalse(by["gemini"]["set"])
        self.assertFalse(by["ha"]["differs"])

    def test_replace_everywhere_in_place(self):
        inode = os.stat(self.files["coreiot"]).st_ino
        self.assertEqual(self.store.replace("ha", TOKEN_B), ["jarvis", "coreiot", "web"])
        for k in ("jarvis", "coreiot", "web"):
            self.assertEqual(parse_env(self.files[k].read_text())["HA_TOKEN"], TOKEN_B)
        self.assertEqual(os.stat(self.files["coreiot"]).st_ino, inode)  # same file (bind mounts need that)
        self.assertIn("# keys", self.files["jarvis"].read_text())
        self.assertEqual(parse_env(self.files["coreiot"].read_text())["TANK_ID"], "tank_01")
        self.assertEqual(self.store.replace("gemini", TOKEN_B), ["jarvis"])
        self.assertEqual(self.store.replace("aquanode", "newdevice9876543"), ["coreiot"])
        self.assertEqual(parse_env(self.files["aqua_ai"].read_text())["AQUANODE_ACCESS_TOKEN"], "newdevice9876543")

    def test_bad_values(self):
        for bad in ("", "short", "has space 123456", "quote\"12345678", "a#comment12345", "${HOME}123456",
                    "line\nBREAK=1234"):
            with self.assertRaises(ValueError, msg=bad):
                self.store.replace("openai", bad)
        with self.assertRaises(ValueError):
            self.store.replace("nope", TOKEN_B)
        self.assertIn("sk-old1234567890", self.files["jarvis"].read_text())

    def test_missing_file(self):
        self.files["aqua_ai"].unlink()
        with self.assertRaises(ValueError):
            self.store.replace("aquanode", "newdevice9876543")
        self.assertIn("devtok12345678", self.files["coreiot"].read_text())  # nothing half-written
        self.assertTrue({s["id"]: s for s in self.store.list()}["aquanode"]["missing_file"])


class JarvisTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "config").mkdir()
        (d / "data").mkdir()
        self.cfg = d / "config" / "config.yaml"
        self.cfg.write_text(CONFIG, encoding="utf-8")
        (d / "data" / "memory.json").write_text('[{"id": 3, "text": "Thích cá betta"}]', encoding="utf-8")
        (d / "data" / "learned_profile.md").write_text("- Hay dậy sớm\n", encoding="utf-8")
        self.j = JarvisSettings(str(self.cfg), str(d / "data"))
        self.data = d / "data"

    def tearDown(self):
        self.tmp.cleanup()

    def test_read(self):
        r = self.j.read()
        self.assertEqual((r["provider"], r["gemini_voice"], r["voice"]), ("gemini", "", "marin"))
        self.assertEqual(r["instructions"], "Tên bạn là Jarvis.\nTrả lời ngắn.")
        self.assertEqual(r["memory"], ["Thích cá betta"])
        self.assertEqual(r["learned_profile"], "- Hay dậy sớm")

    def test_save_keeps_comments_and_other_keys(self):
        self.assertTrue(self.j.save({"provider": "openai", "voice": "cedar", "gemini_voice": "Kore",
                                     "instructions": "Dòng một.\nDòng hai.", "tone": "Vui vẻ."}))
        text = self.cfg.read_text(encoding="utf-8")
        for kept in ("# gemini or openai", "# Written by hand", "# Allowlist", "# SC2", "fallback_name: đèn hồ",
                     "# Empty is the default voice"):
            self.assertIn(kept, text)
        self.assertIn("instructions: |\n  Dòng một.\n  Dòng hai.\n", text)
        r = self.j.read()
        self.assertEqual((r["provider"], r["voice"], r["gemini_voice"], r["tone"]), ("openai", "cedar", "Kore", "Vui vẻ."))
        self.assertTrue(os.path.exists(str(self.cfg) + ".bak-web"))
        self.assertFalse(self.j.save({}))

    def test_memory_and_learned(self):
        self.j.save({"memory": ["  Thích cá  betta ", "", "Nuôi 10 con neon"], "learned_profile": "- Mới\n"})
        items = json.loads((self.data / "memory.json").read_text(encoding="utf-8"))
        self.assertEqual(items, [{"id": 1, "text": "Thích cá betta"}, {"id": 2, "text": "Nuôi 10 con neon"}])
        self.assertEqual((self.data / "learned_profile.md").read_text(encoding="utf-8"), "- Mới\n")
        self.assertEqual((self.data / "learned_profile.bak").read_text(encoding="utf-8"), "- Hay dậy sớm\n")

    def test_validation(self):
        for bad in ({"provider": "claude"}, {"model": ""}, {"voice": "a b"}, {"tone": "a\nb"},
                    {"instructions": "  "}, {"memory": ["mật khẩu wifi là 123"]}, {"memory": "x"},
                    {"memory": ["x" * 201]}, {"learned_profile": "token: abc"}):
            with self.assertRaises(ValueError, msg=bad):
                self.j.save(bad)
        self.assertEqual(self.cfg.read_text(encoding="utf-8"), CONFIG)


class ApplyTest(unittest.TestCase):
    def test_requests_and_results(self):
        with tempfile.TemporaryDirectory() as d:
            a = Apply(d)
            a.request(["jarvis", "coreiot", "jarvis"])
            self.assertEqual(sorted(os.listdir(d)), ["coreiot.request", "jarvis.request"])
            with self.assertRaises(ValueError):
                a.request(["homeassistant"])
            os.remove(os.path.join(d, "jarvis.request"))
            Path(d, "jarvis.result").write_text('{"ok": true, "time": "13/12 12:00:00", "message": ""}')
            st = {x["service"]: x for x in a.status()}
            self.assertEqual((st["jarvis"]["pending"], st["jarvis"]["ok"]), (False, True))
            self.assertTrue(st["coreiot"]["pending"])
            self.assertNotIn("ok", st["web"])


class FakeResponse:
    def __init__(self, data=None):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


HA_STATES = [{"entity_id": f"switch.aquarium_socket_outlet_{i}", "state": "on", "attributes": {}} for i in range(1, 5)] + [
    {"entity_id": "switch.work_desk_aquarium_socket_outlet_5", "state": "on", "attributes": {}},
    {"entity_id": "light.ban_lam_viec", "state": "off", "attributes": {"friendly_name": "Đèn bàn"}},
    {"entity_id": "sensor.x", "state": "1", "attributes": {}}]


def make_ai_data(d: Path):
    """A small aqua-ai data folder: 2 days of 1-minute rows (UTC) from 2026-12-10 17:00 = 11/12 00:00 local."""
    (d / "archive").mkdir(parents=True)
    rows = [",T,Troom,rh,u,heater,light,ac"]
    for k in range(2 * 24 * 60):
        h, m = divmod(17 * 60 + k, 60)
        day, h = 10 + h // 24, h % 24
        rows.append(f"2026-12-{day:02d} {h:02d}:{m:02d}:00+00:00,{26 + (k % 60) / 100:.4f},{28 if k % 2 else ''},0.6,0,1,0,0")
    (d / "dataset_1min.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (d / "archive" / "2026-12.csv").write_text(rows[0] + "\n" + rows[1] + "\n", encoding="utf-8")
    (d / "model.json").write_text(json.dumps({"trained_at": "2026-12-13T09:30:28+0700", "train_samples": 3332,
                                              "params": {"tau_min": 90.1, "name": "x"},
                                              "metrics": {"test": {"rmse_60m": 0.279, "baseline_rmse_60m": 0.158}}}))
    (d / "last_prediction.json").write_text(json.dumps({"ai_temp_now": 26.6, "ai_pred_temp_30m": 27.3,
                                                        "ai_pred_temp_60m": 27.8, "ai_anomaly": False}))
    (d / ".env").write_text("AQUANODE_ACCESS_TOKEN=secret\n")


def make_signed(title="aquanode-nodemcu32", version="1.4.5", chip=0, key=None):
    """A fake AquaNode image signed like tools/sign_fw.py does, with a test key."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    import struct
    image = bytes([0xE9]) + bytes(11) + bytes([chip & 0xFF, chip >> 8]) + bytes(10) + \
        f"..AQUANODE-FW|{title}|{version}|..".encode() + bytes(range(256)) * 8
    r, s_ = decode_dss_signature(key.sign(image, ec.ECDSA(hashes.SHA256())))
    return image + b"AQSG" + struct.pack("<I", len(image)) + r.to_bytes(32, "big") + s_.to_bytes(32, "big")


class FirmwareCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        cls.key = ec.generate_private_key(ec.SECP256R1())
        cls.hex = cls.key.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint).hex()

    def test_key_matches_the_firmware(self):
        import re
        import fw_upload
        header = Path(__file__).resolve().parent.parent / "firmware" / "include" / "ota_pubkey.h"
        if not header.is_file():
            self.skipTest("firmware sources not next to this folder")
        data = "".join(re.findall(r"0x([0-9a-fA-F]{2})", header.read_text().split("=", 1)[1]))
        self.assertEqual(data, fw_upload.PUBLIC_KEY_HEX)

    def test_check(self):
        from fw_upload import FirmwareError, check
        good = make_signed(key=self.key)
        info = check(good, self.hex)
        self.assertEqual((info["title"], info["version"], info["size"]), ("aquanode-nodemcu32", "1.4.5", len(good)))
        self.assertEqual(check(make_signed("aquanode-yolo_uno", "1.4.5", 9, self.key), self.hex)["board"],
                         "YOLO UNO (ESP32-S3)")
        bad = {"unsigned": good[:-72], "tampered": good[:100] + b"X" + good[101:],
               "wrong chip": make_signed("aquanode-yolo_uno", chip=0, key=self.key),
               "other device": make_signed("jarvis-device", key=self.key), "too big": good + bytes(4 * 1024 * 1024)}
        for name, data in bad.items():
            with self.assertRaises(FirmwareError, msg=name):
                check(data, self.hex)
        with self.assertRaises(FirmwareError):  # signed with another key than the firmware's
            check(good)


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "cfg").mkdir()
        (d / "cfg" / "config.yaml").write_text(CONFIG, encoding="utf-8")
        for name in ("jarvis", "coreiot", "aqua", "web"):
            (d / f"{name}.env").write_text(f"HA_TOKEN={TOKEN_A}\nAQUANODE_ACCESS_TOKEN=devtok12345678\n")
        os.environ.update(DATA_DIR=str(d / "data"), HA_URL="http://ha.test:8123", HA_TOKEN=TOKEN_A,
                          MQTT_HOST="127.0.0.1", JARVIS_CONFIG=str(d / "cfg" / "config.yaml"), JARVIS_DATA=str(d / "cfg"),
                          ENV_JARVIS=str(d / "jarvis.env"), ENV_COREIOT=str(d / "coreiot.env"),
                          ENV_AQUA_AI=str(d / "aqua.env"), ENV_WEB=str(d / "web.env"), AQUA_AI_DATA=str(d / "ai"),
                          OTA_LOCAL_DIR=str(d / "ota-local"))
        os.makedirs(d / "ota-local", exist_ok=True)
        os.makedirs(d / "data", exist_ok=True)
        make_ai_data(d / "ai")
        import app  # noqa: PLC0415 - needs the environment above
        cls.app = app
        cls.client = app.app.test_client()
        cls.calls = []

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.app.ha_states.at = 0.0
        self.calls.clear()
        self.patches = [mock.patch.object(self.app.requests, "get", lambda *a, **k: FakeResponse(HA_STATES)),
                        mock.patch.object(self.app.requests, "post",
                                          lambda url, **k: self.calls.append((url, k["json"])) or FakeResponse())]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def h(self, user="admin", pw="admin"):
        return {"Authorization": "Basic " + b64encode(f"{user}:{pw}".encode()).decode()}

    def test_login_required(self):
        self.assertEqual(self.client.get("/api/status").status_code, 401)
        self.assertEqual(self.client.get("/api/status", headers=self.h(pw="x")).status_code, 401)

    def test_status_basics(self):
        self.app.store.update("aquanode_1", "status", "online")
        self.app.store.update("aquanode_1", "fw", {"current_fw_version": "1.4.4", "ip": "192.168.101.27"})
        self.app.store.update("aquanode_1", "state", {"water_temperature_c": 27.5, "overflow": False, "pump_in": 0})
        j = self.client.get("/api/status", headers=self.h()).get_json()
        self.assertEqual(j["node"]["fw_version"], "1.4.4")
        self.assertTrue(j["node"]["online"])
        self.assertNotIn("pump_in", json.dumps(j["node"]))  # details stay on the AquaNode page
        self.assertEqual([s["label"] for s in j["sockets"]], ["Lọc nước", "Đèn hồ", "Sưởi", "Sủi CO2", "Nguồn thiết bị IoT"])
        self.assertTrue(j["account"]["factory"])

    def test_schedule_refuses_filter_heater_iot(self):
        devs = [d["entity_id"] for d in self.client.get("/api/devices", headers=self.h()).get_json()]
        self.assertEqual(devs[:2], ["switch.aquarium_socket_outlet_4", "switch.aquarium_socket_outlet_2"])
        for blocked in ("switch.aquarium_socket_outlet_1", "switch.aquarium_socket_outlet_3",
                        "switch.work_desk_aquarium_socket_outlet_5"):
            self.assertNotIn(blocked, devs)
            r = self.client.put("/api/schedule", headers=self.h(),
                                json=[{"entity_id": blocked, "on": "07:00", "off": "18:00"}])
            self.assertEqual(r.status_code, 400)
        r = self.client.put("/api/schedule", headers=self.h(),
                            json=[{"entity_id": "switch.aquarium_socket_outlet_4", "name": "Sủi CO2", "on": "08:00",
                                   "off": "16:00"}])
        self.assertEqual(r.status_code, 200)
        with self.assertRaises(ValueError):
            self.app.ha_switch("switch.aquarium_socket_outlet_3", False)
        self.assertEqual(self.calls, [])
        self.client.put("/api/schedule", headers=self.h(), json=[])

    def test_jarvis_and_secrets_request_restarts(self):
        r = self.client.put("/api/jarvis", headers=self.h(), json={"voice": "cedar"})
        self.assertEqual(r.get_json(), {"ok": True, "restart": ["jarvis"]})
        r = self.client.put("/api/secrets/ha", headers=self.h(), json={"value": TOKEN_B})
        self.assertEqual(r.get_json()["restart"], ["jarvis", "coreiot", "web"])
        listing = self.client.get("/api/secrets", headers=self.h()).get_data(as_text=True)
        self.assertNotIn(TOKEN_B, listing)
        pending = {x["service"] for x in self.client.get("/api/status", headers=self.h()).get_json()["apply"]
                   if x["pending"]}
        self.assertEqual(pending, {"jarvis", "coreiot", "web"})

    def test_ai_data_summary(self):
        self.assertEqual(self.client.get("/api/data").status_code, 401)
        j = self.client.get("/api/data", headers=self.h()).get_json()
        self.assertTrue(j["available"])
        self.assertEqual(j["dataset"], {"first": "2026-12-11", "last": "2026-12-12"})
        self.assertEqual(j["model"]["params"], {"tau_min": 90.1})
        self.assertEqual(j["last"]["ai_pred_temp_60m"], 27.8)
        files = {f["path"]: f for f in j["files"]}
        self.assertEqual(set(files), {"dataset_1min.csv", "model.json", "last_prediction.json", "archive/2026-12.csv"})
        self.assertIn("2880 dòng, 11/12/2026 00:00 → 12/12/2026 23:59", files["dataset_1min.csv"]["info"])

    def test_ai_data_export_uses_local_days(self):
        r = self.client.get("/api/data/export?from=2026-12-12&to=2026-12-12", headers=self.h())
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        lines = r.get_data(as_text=True).splitlines()
        self.assertEqual(lines[0], "time_local,T,Troom,rh,u,heater,light,ac")
        self.assertEqual(len(lines), 1 + 24 * 60)
        self.assertTrue(lines[1].startswith("2026-12-12 00:00,"))
        self.assertTrue(lines[-1].startswith("2026-12-12 23:59,"))
        for bad in ("from=2026-12-12&to=2026-12-11", "from=x&to=2026-12-11", "from=2026-01-01&to=2026-12-12"):
            self.assertEqual(self.client.get("/api/data/export?" + bad, headers=self.h()).status_code, 400, bad)

    def test_ai_data_series_is_downsampled(self):
        j = self.client.get("/api/data/series?from=2026-12-11&to=2026-12-12", headers=self.h()).get_json()
        self.assertEqual(j["rows"], 2880)
        self.assertEqual(j["step_min"], 4)
        self.assertEqual(len(j["points"]), 720)
        self.assertEqual(j["points"][0][0], "2026-12-11 00:00")
        self.assertAlmostEqual(j["points"][0][1], 26.015)
        self.assertEqual(j["points"][0][2], 28.0)  # empty room cells are skipped, not counted as 0

    def test_ai_data_files_only_listed_ones(self):
        r = self.client.get("/api/data/file/archive/2026-12.csv", headers=self.h())
        self.assertEqual(r.status_code, 200)
        r.close()
        for bad in (".env", "../data/auth.json", "archive/../.env", "%2e%2e/%2e%2e/etc/passwd"):
            self.assertEqual(self.client.get("/api/data/file/" + bad, headers=self.h()).status_code, 404, bad)
        self.assertEqual(self.client.get("/api/data/file/model.json").status_code, 401)

    def test_firmware_upload_and_hand_off(self):
        import fw_upload
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        hexkey = key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint).hex()
        local = Path(os.environ["OTA_LOCAL_DIR"])
        good = make_signed(key=key)
        with mock.patch.object(fw_upload, "PUBLIC_KEY_HEX", hexkey):
            self.assertEqual(self.client.post("/api/firmware/upload", data={"file": (io.BytesIO(good), "a.bin")}).status_code, 401)
            r = self.client.post("/api/firmware/upload", headers=self.h(),
                                 data={"file": (io.BytesIO(good[:-72]), "a.bin")})
            self.assertEqual(r.status_code, 400)
            self.assertIn("chưa được ký", r.get_json()["error"])
            r = self.client.post("/api/firmware/upload", headers=self.h(), data={"file": (io.BytesIO(good), "a.bin")})
            self.assertEqual(r.status_code, 200, r.get_json())
            sha = r.get_json()["staged"]["sha256"]
            self.assertEqual(self.client.get("/api/firmware", headers=self.h()).get_json()["staged"]["version"], "1.4.5")
            # needs the confirmation, and a live node that runs the same board and another version
            self.assertEqual(self.client.post("/api/firmware/flash", headers=self.h(), json={"sha256": sha}).status_code, 400)
            node = {"online": True, "fw_title": "aquanode-nodemcu32", "fw_version": "1.4.4", "pumps_running": False}
            for change, message in [({"online": False}, "mất kết nối"), ({"fw_title": "aquanode-yolo_uno"}, "sai loại board"),
                                    ({"fw_version": "1.4.5"}, "đã chạy"), ({"pumps_running": True}, "bơm")]:
                with mock.patch.object(self.app.store, "summary", return_value={**node, **change}):
                    r = self.client.post("/api/firmware/flash", headers=self.h(), json={"sha256": sha, "confirm": True})
                    self.assertEqual(r.status_code, 400)
                    self.assertIn(message, r.get_json()["error"])
            self.assertFalse((local / "request.json").exists())
            with mock.patch.object(self.app.store, "summary", return_value=node):
                r = self.client.post("/api/firmware/flash", headers=self.h(), json={"sha256": sha, "confirm": True})
                self.assertEqual(r.status_code, 200, r.get_json())
                req = json.loads((local / "request.json").read_text())
                self.assertEqual((req["title"], req["version"], req["sha256"]), ("aquanode-nodemcu32", "1.4.5", sha))
                self.assertEqual((local / "aquanode-nodemcu32-1.4.5.bin").read_bytes(), good)
                # a second click while the bridge has not picked the first one up
                r = self.client.post("/api/firmware/flash", headers=self.h(), json={"sha256": sha, "confirm": True})
                self.assertEqual(r.status_code, 400)
            (local / "request.json").unlink()
            (local / "status.json").write_text(json.dumps({"state": "SENT", "title": "aquanode-nodemcu32",
                                                           "version": "1.4.5", "error": "", "at": 1}))
            j = self.client.get("/api/firmware", headers=self.h()).get_json()
            self.assertEqual(j["bridge"], {"last": {"state": "SENT", "title": "aquanode-nodemcu32", "version": "1.4.5",
                                                    "error": "", "at": 1}, "waiting": False})
            self.assertEqual(self.client.delete("/api/firmware/upload", headers=self.h()).status_code, 200)
            self.assertIsNone(self.client.get("/api/firmware", headers=self.h()).get_json()["staged"])

    def test_account_change(self):
        r = self.client.put("/api/account", headers=self.h(), json={"user": "truong", "password": "bể-cá"})
        self.assertEqual(r.status_code, 400)  # not ASCII
        r = self.client.put("/api/account", headers=self.h(), json={"user": "truong", "password": "beca2026"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/status", headers=self.h()).status_code, 401)
        self.assertEqual(self.client.get("/api/status", headers=self.h("truong", "beca2026")).status_code, 200)
        self.client.put("/api/account", headers=self.h("truong", "beca2026"), json={"user": "admin", "password": "admin"})


if __name__ == "__main__":
    unittest.main()
