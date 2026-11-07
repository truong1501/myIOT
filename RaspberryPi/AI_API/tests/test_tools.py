"""Safety rules for device control, using a fake Home Assistant."""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from tools import Tools

CONFIG = {
    "search_model": "x",
    "devices": {
        "switch.loc": {"name": "máy lọc", "critical": True},
        "light.den": {"name": "đèn"},
        "sensor.nhiet": {"name": "nhiệt độ", "readonly": True},
    },
}


def make_tools():
    requests = []

    def handler(request):
        requests.append(str(request.url.path))
        return httpx.Response(200, json={"state": "on", "attributes": {}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Tools(CONFIG, {"HA_URL": "http://ha", "HA_TOKEN": "t"}, client), requests


def call(tools, name, **args):
    return json.loads(asyncio.run(tools.call(name, json.dumps(args))))


def test_unlisted_entity_is_refused():
    tools, requests = make_tools()
    assert "error" in call(tools, "control_device", entity_id="switch.khac", action="off")
    assert "error" in call(tools, "get_device_state", entity_id="switch.khac")
    assert requests == []


def test_readonly_device_cannot_be_controlled():
    tools, requests = make_tools()
    assert "error" in call(tools, "control_device", entity_id="sensor.nhiet", action="off")
    assert requests == []
    assert call(tools, "get_device_state", entity_id="sensor.nhiet")["state"] == "on"


def test_normal_device_runs_immediately():
    tools, requests = make_tools()
    assert call(tools, "control_device", entity_id="light.den", action="off")["ok"]
    assert requests == ["/api/services/light/turn_off"]


def test_critical_off_needs_confirmation_on_next_turn():
    tools, requests = make_tools()
    assert "needs_confirmation" in call(tools, "control_device", entity_id="switch.loc", action="off")
    assert requests == []
    tools.new_turn()
    assert call(tools, "control_device", entity_id="switch.loc", action="off")["ok"]
    assert requests == ["/api/services/switch/turn_off"]


def test_repeat_in_same_turn_does_not_confirm():
    tools, requests = make_tools()
    call(tools, "control_device", entity_id="switch.loc", action="off")
    assert "needs_confirmation" in call(tools, "control_device", entity_id="switch.loc", action="off")
    assert requests == []


def test_stale_confirmation_expires():
    tools, requests = make_tools()
    call(tools, "control_device", entity_id="switch.loc", action="off")
    tools.new_turn()
    tools.new_turn()
    assert "needs_confirmation" in call(tools, "control_device", entity_id="switch.loc", action="off")
    assert requests == []


def test_critical_on_needs_no_confirmation():
    tools, requests = make_tools()
    assert call(tools, "control_device", entity_id="switch.loc", action="on")["ok"]
    assert requests == ["/api/services/switch/turn_on"]
