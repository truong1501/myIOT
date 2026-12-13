"""Panel path: no model session, device list, today's tasks, and no new way around the critical two-step."""
import asyncio
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import panel
from main import make_handler
from panel import panel_session
from test_assistant_tools import CONFIG, DEVICES, make_ms_todo, make_tools
from tools import VIETNAM

DAY = date(2030, 1, 7)
SWITCH_OFF = "/api/services/switch/turn_off"


class FakeClient:
    def __init__(self, messages=(), path="/panel"):
        self.messages = messages
        self.request = SimpleNamespace(path=path)
        self.sent = []

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for message in self.messages:
            yield message if isinstance(message, (str, bytes)) else json.dumps(message)

    async def send(self, message):
        self.sent.append(json.loads(message))


def run_panel(tools, *messages):
    client = FakeClient(messages)
    asyncio.run(panel_session(client, tools))
    return client.sent


def due(days, hour=0):
    return datetime(DAY.year, DAY.month, DAY.day, hour, tzinfo=VIETNAM) + timedelta(days=days)


def tools_with_tasks(tmp_path, monkeypatch, tasks):
    monkeypatch.setattr(panel, "vietnam_today", lambda: DAY)
    tools, _ = make_tools(tmp_path)

    async def todo_items():
        return tasks

    tools.todo_items = todo_items
    return tools


def set_message(entity_id, action):
    return {"type": "set", "entity_id": entity_id, "action": action}


def ha_calls(requests):
    return [r.url.path for r in requests if r.url.path.startswith("/api/services/switch/")]


def refuse_connect(*args, **kwargs):
    raise AssertionError("a billed session was opened")


def test_panel_path_opens_no_model_session(tmp_path, monkeypatch):
    monkeypatch.setattr("websockets.connect", refuse_connect)
    tools, _ = make_tools(tmp_path)
    config = {**CONFIG, "provider": "gemini", "gemini_model": "x", "instructions": "x"}
    memory = SimpleNamespace(prompt=lambda: "")
    handler = make_handler(config, {"GEMINI_API_KEY": "k"}, tools.http, memory, None, None)
    client = FakeClient([{"type": "bogus"}])
    asyncio.run(handler(client))
    assert client.sent == []

    # The same handler on any other path does try to connect, so the check above means something.
    with pytest.raises(AssertionError, match="billed"):
        asyncio.run(handler(FakeClient(path="/")))


def test_get_lists_devices_in_order_and_one_failure_stays_local(tmp_path, monkeypatch):
    for name in ("TEMP_PATH", "LOAD_PATH", "MEMINFO_PATH"):
        monkeypatch.setattr(panel, name, str(tmp_path / "missing"))
    tools, _ = make_tools(tmp_path)
    real_state = tools.get_device_state

    async def flaky(entity_id):
        if entity_id == "switch.loc":
            raise RuntimeError("offline")
        return await real_state(entity_id)

    tools.get_device_state = flaky
    [reply] = run_panel(tools, {"type": "get"})
    assert reply["type"] == "panel"
    assert reply["devices"] == [
        {"entity_id": "switch.den", "name": "đèn", "state": "27", "unit": "°C", "readonly": False, "critical": False, "role": None},
        {"entity_id": "switch.loc", "name": "lọc", "state": "unavailable", "unit": None, "readonly": False, "critical": True, "role": None},
        {"entity_id": "sensor.nhiet", "name": "nhiệt độ", "state": "27", "unit": "°C", "readonly": True, "critical": False, "role": None},
    ]
    assert reply["level_delta_cm"] is None
    assert [d["entity_id"] for d in reply["devices"]] == list(DEVICES)
    assert reply["system"] == {"cpu_temp_c": None, "load": None, "ram_used_pct": None}


NOW = datetime(2026, 11, 3, 12, 0, tzinfo=VIETNAM)


def run_level(tmp_path, rows, level=None, status=200):
    tools, _ = make_tools(tmp_path)
    calls = []

    class FakeHttp:
        async def get(self, url, headers=None, params=None):
            calls.append((url, params))
            return SimpleNamespace(status_code=status, json=lambda: [rows], raise_for_status=lambda: None if status == 200 else 1 / 0)

    tools.http = FakeHttp()
    level = level or panel.DailyLevel("sensor.khoang_cach", now=lambda: NOW)
    return asyncio.run(level.delta(tools)), calls, tools, level


def reading(state, stamp):
    return {"state": state, "last_changed": stamp}


def test_level_delta_is_yesterday_minus_today_since_a_longer_distance_is_lower_water(tmp_path):
    rows = [reading("9.0", "2026-11-02T03:00:00+00:00"), reading("9.2", "2026-11-02T04:00:00+00:00"),
            reading("unavailable", "2026-11-02T05:00:00+00:00"), reading("9.5", "2026-11-03T03:00:00+00:00")]
    assert run_level(tmp_path, rows)[0] == -0.4


def test_one_bad_echo_does_not_move_the_level(tmp_path):
    rows = [reading("9.0", "2026-11-02T03:00:00+00:00"), reading("9.0", "2026-11-02T04:00:00+00:00"),
            reading("236", "2026-11-02T05:00:00+00:00"), reading("9.0", "2026-11-03T03:00:00+00:00")]
    assert run_level(tmp_path, rows)[0] == 0


def test_level_delta_uses_vietnam_days(tmp_path):
    # 18:00 UTC on the 1st is already the 2nd in Vietnam, so this counts as yesterday.
    rows = [reading("9.0", "2026-11-01T18:00:00+00:00"), reading("8.5", "2026-11-03T03:00:00+00:00")]
    assert run_level(tmp_path, rows)[0] == 0.5


def test_level_delta_waits_for_both_days(tmp_path):
    assert run_level(tmp_path, [reading("9.0", "2026-11-03T03:00:00+00:00")])[0] is None
    assert run_level(tmp_path, [])[0] is None


def test_level_delta_reads_history_only_once_an_hour(tmp_path):
    level = panel.DailyLevel("sensor.khoang_cach", now=lambda: NOW)
    _, calls, tools, _ = run_level(tmp_path, [], level)
    asyncio.run(level.delta(tools))
    assert len(calls) == 1


def test_level_delta_failure_is_blank_not_an_error(tmp_path):
    assert run_level(tmp_path, [], status=500)[0] is None


def test_panel_false_device_is_left_off_the_screen(tmp_path):
    tools, _ = make_tools(tmp_path)
    tools.devices = {**tools.devices, "switch.den": {"name": "đèn", "panel": False}}
    [reply] = run_panel(tools, {"type": "get"})
    assert "switch.den" not in [d["entity_id"] for d in reply["devices"]]


def test_system_values_come_from_the_files(tmp_path, monkeypatch):
    (tmp_path / "temp").write_text("48750\n", encoding="utf-8")
    (tmp_path / "load").write_text("0.52 0.40 0.30 1/200 1234\n", encoding="utf-8")
    (tmp_path / "mem").write_text("MemTotal:  1000 kB\nMemFree:  100 kB\nMemAvailable:  250 kB\n", encoding="utf-8")
    monkeypatch.setattr(panel, "TEMP_PATH", str(tmp_path / "temp"))
    monkeypatch.setattr(panel, "LOAD_PATH", str(tmp_path / "load"))
    monkeypatch.setattr(panel, "MEMINFO_PATH", str(tmp_path / "mem"))
    assert panel.system_values() == {"cpu_temp_c": 48.8, "load": 0.52, "ram_used_pct": 75.0}


def test_system_values_null_on_garbage(tmp_path, monkeypatch):
    (tmp_path / "bad").write_text("not a number", encoding="utf-8")
    for name in ("TEMP_PATH", "LOAD_PATH", "MEMINFO_PATH"):
        monkeypatch.setattr(panel, name, str(tmp_path / "bad"))
    assert panel.system_values() == {"cpu_temp_c": None, "load": None, "ram_used_pct": None}


def test_today_keeps_due_today_and_overdue_with_overdue_first(tmp_path, monkeypatch):
    tasks = [{"summary": "Hôm nay", "due": due(0)},
             {"summary": "Tối nay", "due": due(0, 23)},
             {"summary": "Mai", "due": due(1)},
             {"summary": "Không hạn", "due": None},
             {"summary": "Trễ một", "due": due(-1, 23)},
             {"summary": "Trễ hai", "due": due(-9)}]
    tools = tools_with_tasks(tmp_path, monkeypatch, tasks)
    assert run_panel(tools, {"type": "today"}) == [{"type": "today", "ok": True, "more": 0, "items": [
        {"title": "Trễ một", "overdue": True}, {"title": "Trễ hai", "overdue": True},
        {"title": "Hôm nay", "overdue": False}, {"title": "Tối nay", "overdue": False}]}]


def test_today_caps_at_five_and_counts_the_rest(tmp_path, monkeypatch):
    tasks = [{"summary": f"Nay {i}", "due": due(0)} for i in range(5)]
    tasks += [{"summary": f"Trễ {i}", "due": due(-1)} for i in range(2)]
    tools = tools_with_tasks(tmp_path, monkeypatch, tasks)
    [reply] = run_panel(tools, {"type": "today"})
    assert [i["title"] for i in reply["items"]] == ["Trễ 0", "Trễ 1", "Nay 0", "Nay 1", "Nay 2"]
    assert reply["more"] == 2


def test_today_reads_microsoft_utc_dates_as_vietnam_days(tmp_path, monkeypatch):
    """17:00 UTC is already the next morning in Vietnam."""
    monkeypatch.setattr(panel, "vietnam_today", lambda: DAY)
    tasks = [{"id": "1", "title": "Hôm nay", "dueDateTime": {"dateTime": "2030-01-06T17:00:00.0000000", "timeZone": "UTC"}},
             {"id": "2", "title": "Hôm qua", "dueDateTime": {"dateTime": "2030-01-05T17:00:00.0000000", "timeZone": "UTC"}},
             {"id": "3", "title": "Ngày mai", "dueDateTime": {"dateTime": "2030-01-07T17:00:00.0000000", "timeZone": "UTC"}},
             {"id": "4", "title": "Không hạn"}]
    tools, _ = make_ms_todo(tmp_path, tasks)
    [reply] = run_panel(tools, {"type": "today"})
    assert reply["items"] == [{"title": "Hôm qua", "overdue": True}, {"title": "Hôm nay", "overdue": False}]


def test_today_uses_the_vietnam_date():
    assert panel.vietnam_today() == datetime.now(timezone(timedelta(hours=7))).date()


def test_today_with_home_assistant_list_has_no_dates(tmp_path):
    tools, _ = make_tools(tmp_path)
    assert run_panel(tools, {"type": "today"}) == [{"type": "today", "ok": True, "items": [], "more": 0}]


def test_today_failure_is_reported_and_connection_survives(tmp_path, monkeypatch):
    tools = tools_with_tasks(tmp_path, monkeypatch, [])

    async def broken():
        raise RuntimeError("offline")

    tools.todo_items = broken
    replies = run_panel(tools, {"type": "today"}, set_message("switch.den", "on"))
    assert replies[0] == {"type": "today", "ok": False}
    assert replies[1]["ok"] is True


def test_set_on_normal_device(tmp_path):
    tools, requests = make_tools(tmp_path)
    assert run_panel(tools, set_message("switch.den", "off")) == [
        {"type": "set_result", "entity_id": "switch.den", "ok": True}]
    assert ha_calls(requests) == [SWITCH_OFF]


@pytest.mark.parametrize("entity_id, action", [
    ("sensor.nhiet", "on"), ("switch.pi", "off"), ("switch.den", "toggle"), (None, "on"), (["switch.den"], "on")])
def test_set_refuses_sensor_unlisted_and_malformed(tmp_path, entity_id, action):
    tools, requests = make_tools(tmp_path)
    [reply] = run_panel(tools, set_message(entity_id, action))
    assert reply["type"] == "set_result" and reply["entity_id"] == entity_id and "error" in reply
    assert "ok" not in reply and requests == []


def test_critical_off_needs_two_consecutive_sets(tmp_path):
    tools, requests = make_tools(tmp_path)
    first = run_panel(tools, set_message("switch.loc", "off"))[0]
    assert first["entity_id"] == "switch.loc" and "needs_confirmation" in first and "ok" not in first
    assert requests == []
    assert run_panel(tools, set_message("switch.loc", "off"))[0]["ok"] is True
    assert ha_calls(requests) == [SWITCH_OFF]


def test_different_set_in_between_starts_again(tmp_path):
    tools, requests = make_tools(tmp_path)
    off, other = set_message("switch.loc", "off"), set_message("switch.den", "on")
    replies = run_panel(tools, off, other, off)
    assert "needs_confirmation" in replies[0] and replies[1]["ok"] is True and "needs_confirmation" in replies[2]
    assert SWITCH_OFF not in ha_calls(requests)
    assert run_panel(tools, off)[0]["ok"] is True
    assert ha_calls(requests).count(SWITCH_OFF) == 1


def test_refused_set_in_between_also_starts_again(tmp_path):
    tools, requests = make_tools(tmp_path)
    off = set_message("switch.loc", "off")
    replies = run_panel(tools, off, set_message("switch.pi", "off"), off)
    assert "needs_confirmation" in replies[2]
    assert requests == []


def test_critical_on_needs_no_confirmation(tmp_path):
    tools, requests = make_tools(tmp_path)
    assert run_panel(tools, set_message("switch.loc", "on"))[0]["ok"] is True
    assert ha_calls(requests) == ["/api/services/switch/turn_on"]


def test_home_assistant_failure_becomes_an_error_reply(tmp_path):
    tools, _ = make_tools(tmp_path)

    async def broken(path, **kwargs):
        raise RuntimeError("offline")

    tools.http.post = broken
    [reply] = run_panel(tools, set_message("switch.den", "on"))
    assert reply["entity_id"] == "switch.den" and "offline" in reply["error"]


def test_bad_messages_do_not_drop_the_connection(tmp_path):
    tools, requests = make_tools(tmp_path)
    junk = ["{not json", "", "null", "[1, 2]", "42", b"\x00\x01", {"type": "bogus"}, {"type": ["get"]}, {"no": "type"}]
    replies = run_panel(tools, *junk, set_message("switch.den", "on"))
    assert replies == [{"type": "set_result", "entity_id": "switch.den", "ok": True}]
    assert ha_calls(requests) == ["/api/services/switch/turn_on"]


PUMP = {"name": "bơm xả", "panel": False, "control": True, "voice": False, "confirm_on": True, "on_value": 100}


def test_control_devices_carry_their_flags_and_numbers_read_as_on_off(tmp_path):
    tools, _ = make_tools(tmp_path)
    tools.devices = {"switch.den": {"name": "đèn", "control": True}, "number.bom": PUMP,
                     "switch.an": {"name": "ẩn", "panel": False}}
    [reply] = run_panel(tools, {"type": "get"})
    by_id = {d["entity_id"]: d for d in reply["devices"]}
    assert set(by_id) == {"switch.den", "number.bom"}  # on neither page: voice only
    assert by_id["switch.den"]["control"] is True and "panel" not in by_id["switch.den"]
    assert by_id["number.bom"]["state"] == "on"  # the fake Home Assistant answers 27
    assert by_id["number.bom"]["panel"] is False and by_id["number.bom"]["confirm_on"] is True


@pytest.mark.parametrize("state, shown", [("0", "off"), ("0.0", "off"), ("100", "on"), ("unavailable", "unavailable"),
                                          ("abc", "abc")])
def test_on_off_of_a_number(state, shown):
    assert panel.on_off(PUMP, state) == shown
    assert panel.on_off({"name": "x"}, state) == state


def test_pump_on_needs_two_sets_and_sets_the_number(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.bom": PUMP}
    on = set_message("number.bom", "on")
    first = run_panel(tools, on)[0]
    assert "needs_confirmation" in first and requests == []
    assert run_panel(tools, on)[0]["ok"] is True
    [request] = requests
    assert request.url.path == "/api/services/number/set_value"
    assert json.loads(request.content) == {"entity_id": "number.bom", "value": 100}


def test_pump_off_needs_no_confirmation_and_sets_zero(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.bom": PUMP}
    assert run_panel(tools, set_message("number.bom", "off"))[0]["ok"] is True
    assert json.loads(requests[0].content) == {"entity_id": "number.bom", "value": 0}


def test_number_without_on_value_is_an_error(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.x": {"name": "x"}}
    assert "error" in run_panel(tools, set_message("number.x", "off"))[0]
    assert requests == []


def test_max_on_s_turns_the_device_off_again(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.bom": {**PUMP, "confirm_on": False, "max_on_s": 0.01}}

    async def scenario():
        assert (await tools.control_device("number.bom", "on"))["ok"]
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert [json.loads(r.content)["value"] for r in requests] == [100, 0]


def test_turning_off_by_hand_cancels_the_auto_off(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.bom": {**PUMP, "confirm_on": False, "max_on_s": 0.02}}

    async def scenario():
        await tools.control_device("number.bom", "on")
        await tools.control_device("number.bom", "off")
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert [json.loads(r.content)["value"] for r in requests] == [100, 0]


FAN = {"name": "quạt", "panel": False, "control": True, "voice": False,
       "options": {"auto": "Tự động", "setpoint": "Theo nhiệt độ"}}


def test_select_sends_its_options_and_selects_one(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"select.quat": FAN}
    [reply] = run_panel(tools, {"type": "get"})
    assert reply["devices"][0]["options"] == [{"value": "auto", "name": "Tự động"},
                                              {"value": "setpoint", "name": "Theo nhiệt độ"}]
    assert run_panel(tools, set_message("select.quat", "setpoint"))[0]["ok"] is True
    assert requests[-1].url.path == "/api/services/select/select_option"
    assert json.loads(requests[-1].content) == {"entity_id": "select.quat", "option": "setpoint"}


@pytest.mark.parametrize("action", ["on", "fixed", None])
def test_select_refuses_what_is_not_an_option(tmp_path, action):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"select.quat": FAN}
    assert "error" in run_panel(tools, set_message("select.quat", action))[0]
    assert requests == []


def test_readonly_socket_cannot_be_switched_from_the_screen(tmp_path):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"switch.nguon": {"name": "nguồn", "readonly": True, "panel": False}}
    for action in ("on", "off"):
        assert "error" in run_panel(tools, set_message("switch.nguon", action))[0]
    assert requests == []


STEPPER = {"fallback_name": "tốc độ quạt", "panel": False, "control": True, "voice": False, "min": 0, "max": 100, "step": 10}


def test_stepper_number_is_sent_whole_with_its_range(tmp_path):
    tools, _ = make_tools(tmp_path)
    tools.devices = {"number.quat": STEPPER}
    [reply] = run_panel(tools, {"type": "get"})
    [device] = reply["devices"]
    assert device["stepper"] == {"min": 0, "max": 100, "step": 10} and device["state"] == "27"
    assert panel.shown_state(STEPPER, "60.0") == "60" and panel.shown_state(STEPPER, "unavailable") == "unavailable"


@pytest.mark.parametrize("action, ok", [("70", True), ("0", True), ("100", True), ("101", False), ("-1", False),
                                        ("on", False), ("7.5", False), ("abc", False), ("nan", False)])
def test_stepper_sets_a_value_in_range(tmp_path, action, ok):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.quat": STEPPER}
    [reply] = run_panel(tools, set_message("number.quat", action))
    assert ("ok" in reply) is ok
    if ok:
        assert json.loads(requests[-1].content) == {"entity_id": "number.quat", "value": int(action)}
    else:
        assert requests == []


SETPOINT = {"control": True, "voice": False, "panel": False, "min": 22, "max": 32, "step": 0.5}


@pytest.mark.parametrize("action, value", [("26.5", 26.5), ("22", 22), ("32", 32), ("26.3", None), ("21.5", None),
                                           ("32.5", None), ("on", None)])
def test_setpoint_stepper_takes_half_degrees_in_range(tmp_path, action, value):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"number.dat": SETPOINT}
    [reply] = run_panel(tools, set_message("number.dat", action))
    if value is None:
        assert "error" in reply and requests == []
    else:
        assert reply["ok"] and json.loads(requests[-1].content) == {"entity_id": "number.dat", "value": value}


def test_setpoint_state_is_sent_as_the_screen_writes_it():
    assert panel.shown_state(SETPOINT, "26.5") == "26.5" and panel.shown_state(SETPOINT, "27.0") == "27"


@pytest.mark.parametrize("duty, sent", [("60", 60), ("0", 100), ("unavailable", 100), ("150", 100)])
def test_pump_on_uses_the_duty_from_its_source_entity(tmp_path, duty, sent):
    import httpx
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/states/number.duty":
            return httpx.Response(200, json={"state": duty, "attributes": {}})
        return httpx.Response(200, json={})

    tools, _ = make_tools(tmp_path)
    tools.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools.devices = {"number.bom": {**PUMP, "confirm_on": False, "on_value_from": "number.duty"}}
    assert asyncio.run(tools.control_device("number.bom", "on"))["ok"]
    assert json.loads(requests[-1].content) == {"entity_id": "number.bom", "value": sent}


def test_panel_answer_carries_the_pi_clock(tmp_path):
    import time
    tools, _ = make_tools(tmp_path)
    [reply] = run_panel(tools, {"type": "get"})
    assert abs(reply["epoch"] - time.time()) < 5


def pumps_tools(tmp_path, states):
    import httpx
    requests = []

    def handler(request):
        requests.append(request)
        entity = request.url.path.rsplit("/", 1)[-1]
        if request.url.path.startswith("/api/states/"):
            if states.get(entity) is None:
                return httpx.Response(404, json={})
            return httpx.Response(200, json={"state": states[entity], "attributes": {}})
        return httpx.Response(200, json={})

    tools, _ = make_tools(tmp_path)
    tools.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools.devices = {"jarvis.pumps_off": {"fallback_name": "tắt bơm", "turns_off": ["number.in", "number.out"]},
                     "number.in": PUMP, "number.out": PUMP}
    return tools, requests


@pytest.mark.parametrize("states, shown", [({"number.in": "0", "number.out": "0"}, "off"),
                                           ({"number.in": "0", "number.out": "60.0"}, "on"),
                                           ({"number.in": "unavailable", "number.out": "0"}, "off"),
                                           ({}, "unavailable")])
def test_pumps_off_is_lit_while_a_pump_runs(tmp_path, states, shown):
    tools, _ = pumps_tools(tmp_path, states)
    [reply] = run_panel(tools, {"type": "get"})
    group = next(d for d in reply["devices"] if d["entity_id"] == "jarvis.pumps_off")
    assert group["state"] == shown and group["momentary"] is True and group["name"] == "tắt bơm"


def test_pumps_off_sets_every_pump_to_zero_and_never_turns_one_on(tmp_path):
    tools, requests = pumps_tools(tmp_path, {"number.in": "100", "number.out": "100"})
    assert run_panel(tools, set_message("jarvis.pumps_off", "off"))[0]["ok"] is True
    sets = [json.loads(r.content) for r in requests if r.url.path == "/api/services/number/set_value"]
    assert sets == [{"entity_id": "number.in", "value": 0}, {"entity_id": "number.out", "value": 0}]
    requests.clear()
    assert "error" in run_panel(tools, set_message("jarvis.pumps_off", "on"))[0]
    assert not [r for r in requests if r.method == "POST"]


def test_pumps_off_cancels_a_pending_auto_off(tmp_path):
    import tools as tools_module
    tools, requests = pumps_tools(tmp_path, {"number.in": "0", "number.out": "0"})
    tools.devices["number.in"] = {**PUMP, "confirm_on": False, "max_on_s": 0.05}

    async def scenario():
        await tools.control_device("number.in", "on")
        assert "number.in" in tools_module.AUTO_OFF_TASKS
        await tools.control_device("jarvis.pumps_off", "off")
        assert "number.in" not in tools_module.AUTO_OFF_TASKS
        await asyncio.sleep(0.08)

    asyncio.run(scenario())
    values = [json.loads(r.content)["value"] for r in requests if r.url.path == "/api/services/number/set_value"]
    assert values == [100, 0, 0]  # on, then the two pumps off; no late auto-off
