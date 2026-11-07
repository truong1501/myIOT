"""manage_alarm: parsing, forwarding to the device over the session socket, replies and failures."""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gateway"))
from device_link import DeviceLink, device_features
from tools import VIETNAM, Tools, describe_alarm, describe_days, parse_alarm

CONFIG = {"search_model": "x", "devices": {}}
NOW = datetime(2026, 11, 9, 7, 0, tzinfo=VIETNAM)  # Monday 07:00


class FakeDevice:
    """Plays the device: stores alarms and answers like alarm.cpp does."""

    def __init__(self, link_holder, silent=False):
        self.alarms = []
        self.sent = []
        self.link_holder = link_holder
        self.silent = silent

    async def send(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        if self.silent:
            return
        reply = {"type": "alarm_result", "ok": True}
        if msg["op"] == "add":
            if len(self.alarms) >= 10:
                reply = {"type": "alarm_result", "ok": False, "error": "FULL"}
            else:
                new_id = len(self.alarms) + 1
                self.alarms.append({"id": new_id, "time": f"{msg['hh']:02d}:{msg['mm']:02d}", "days": msg["days"],
                                    "date": msg["date"], "enabled": True, "label": msg["label"]})
                reply["id"] = new_id
        elif msg["op"] == "delete":
            before = len(self.alarms)
            self.alarms = [a for a in self.alarms if a["id"] != msg["id"]]
            if len(self.alarms) == before:
                reply = {"type": "alarm_result", "ok": False, "error": "NOT_FOUND"}
        reply["alarms"] = self.alarms
        asyncio.get_running_loop().call_soon(self.link_holder.device_link.resolve, reply)


def make_tools(silent=False):
    tools = Tools(CONFIG, {}, None)
    device = FakeDevice(tools, silent)
    tools.device_link = DeviceLink(device, timeout=0.05)
    return tools, device


def call(tools, **args):
    return json.loads(asyncio.run(tools.call("manage_alarm", json.dumps(args))))


def test_parse_repeat_once_and_errors():
    assert parse_alarm({"time": "6:30", "days": [1, 2, 3, 4, 5]}, NOW) == \
        {"hh": 6, "mm": 30, "days": 0x1F, "date": 0, "label": ""}
    assert parse_alarm({"time": "06:30", "days": [7, 7]}, NOW)["days"] == 0x40
    # No days, no date: the next 06:30 is tomorrow; the next 08:00 is today.
    assert parse_alarm({"time": "06:30"}, NOW)["date"] == 20261110
    assert parse_alarm({"time": "08:00"}, NOW)["date"] == 20261109
    assert parse_alarm({"time": "08:00", "date": "2026-12-24"}, NOW)["date"] == 20261224
    for bad in [{"time": "25:00"}, {"time": "6h30"}, {}, {"time": "06:30", "days": [0]},
                {"time": "06:30", "days": [True]}, {"time": "06:30", "date": "24/12"},
                {"time": "06:00", "date": "2026-11-09"}]:
        assert "error" in parse_alarm(bad, NOW), bad


def test_label_fits_device_bytes_on_utf8_boundary():
    label = parse_alarm({"time": "08:00", "label": "Dậy đi làm " * 10}, NOW)["label"]
    assert len(label.encode("utf-8")) <= 47 and label.startswith("Dậy đi làm")


def test_describe():
    assert describe_days(0x1F) == "thứ hai đến thứ sáu" and describe_days(0x7F) == "hằng ngày"
    assert describe_days(0x60) == "cuối tuần" and describe_days(0x05) == "Thứ hai, Thứ tư"
    once = describe_alarm({"id": 2, "time": "07:00", "days": 0, "date": 20261110, "enabled": True, "label": "x"})
    assert once["lap_lai"] == "một lần, ngày 10/11/2026" and once["so"] == 2


def test_add_list_delete_through_device():
    tools, device = make_tools()
    result = call(tools, action="add", time="06:30", days=[1, 2, 3, 4, 5], label="Đi làm")
    assert result["ok"] and result["so_moi"] == 1 and result["bao_thuc"][0]["lap_lai"] == "thứ hai đến thứ sáu"
    assert device.sent[-1] == {"type": "alarm", "op": "add", "hh": 6, "mm": 30, "days": 0x1F, "date": 0, "label": "Đi làm"}
    assert len(call(tools, action="list")["bao_thuc"]) == 1
    assert call(tools, action="delete", id=1)["ok"]
    gone = call(tools, action="delete", id=1)
    assert not gone["ok"] and gone["error"] == "Không có báo thức này."


def test_toggle_sends_flag_and_validates_id():
    tools, device = make_tools()
    call(tools, action="toggle", id=3, enabled=False)
    assert device.sent[-1] == {"type": "alarm", "op": "toggle", "id": 3, "enabled": False}
    for bad in [None, 0, 100, True, "1"]:
        assert "error" in call(tools, action="delete", id=bad)
    assert "error" in call(tools, action="explode")


def test_invalid_add_never_reaches_device():
    tools, device = make_tools()
    assert "error" in call(tools, action="add", time="99:99")
    assert device.sent == []


def test_silent_device_times_out():
    tools, _ = make_tools(silent=True)
    assert call(tools, action="list")["error"] == "Thiết bị không phản hồi."


def test_tool_offered_only_when_device_supports_alarms():
    plain = Tools(CONFIG, {}, None)
    assert "manage_alarm" not in [t["name"] for t in plain.definitions()]
    assert "error" in json.loads(asyncio.run(plain.call("manage_alarm", json.dumps({"action": "list"}))))
    tools, _ = make_tools()
    assert "manage_alarm" in [t["name"] for t in tools.definitions()]


def test_feature_header_parsing():
    assert device_features(SimpleNamespace(headers={"X-Jarvis-Features": "alarm, other"})) == {"alarm", "other"}
    assert device_features(SimpleNamespace(headers={})) == set()
    assert device_features(SimpleNamespace(path="/")) == set()


def test_until_text():
    from tools import until_text
    assert until_text({"hh": 13, "mm": 28, "days": 0, "date": 20261109}, NOW) == "6 giờ 28 phút"
    assert until_text({"hh": 1, "mm": 28, "days": 0, "date": 20261110}, NOW) == "18 giờ 28 phút"
    assert until_text({"hh": 7, "mm": 1, "days": 0, "date": 20261109}, NOW) == "1 phút"
    # Repeating Mon-Fri at 06:30, asked on Monday 07:00: next is Tuesday 06:30.
    assert until_text({"hh": 6, "mm": 30, "days": 0x1F, "date": 0}, NOW) == "23 giờ 30 phút"
    # Sunday only: 6 days ahead.
    assert until_text({"hh": 7, "mm": 0, "days": 0x40, "date": 0}, NOW) == "6 ngày"


def test_add_reports_time_until_ring():
    tools, _ = make_tools()
    result = call(tools, action="add", time="23:59", label="x")
    assert result["ok"] and "reo_sau" in result
