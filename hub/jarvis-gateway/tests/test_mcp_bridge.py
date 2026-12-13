"""MCP bridge: what the Xiaozhi cloud can and cannot do, against a fake cloud and a fake Home Assistant."""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import websockets
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gateway"))
from mcp_bridge import TimedTools, handle, serve_connection

CONFIG = {
    "search_model": "x",
    "xiaozhi_search_daily_limit": 2,
    "devices": {
        "switch.loc": {"name": "máy lọc", "critical": True},
        "light.den": {"name": "đèn"},
        "sensor.nhiet": {"name": "nhiệt độ", "readonly": True},
    },
}


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def make_tools():
    requests = []
    clock = Clock()

    def handler(request):
        requests.append(request.url.path)
        if request.url.path == "/v1/responses":
            body = json.loads(request.content)
            return httpx.Response(200, json={"output": [{"type": "message", "content": [
                {"type": "output_text", "text": f"kết quả: {body['input']}"}]}]})
        return httpx.Response(200, json={"state": "28", "attributes": {"unit_of_measurement": "°C"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = TimedTools(CONFIG, {"HA_URL": "http://ha", "HA_TOKEN": "t", "OPENAI_API_KEY": "k"}, client, clock=clock)
    return tools, requests, clock


def rpc(tools, method, params=None):
    return asyncio.run(handle(tools, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}))


def call_tool(tools, name, **arguments):
    return rpc(tools, "tools/call", {"name": name, "arguments": arguments})


def tool_output(reply):
    return json.loads(reply["result"]["content"][0]["text"])


def turn_off_filter(tools):
    return tool_output(call_tool(tools, "control_device", entity_id="switch.loc", action="off"))


def test_initialize_echoes_protocol_version():
    tools, _, _ = make_tools()
    reply = rpc(tools, "initialize", {"protocolVersion": "2025-03-26"})
    assert reply["result"]["protocolVersion"] == "2025-03-26"
    assert reply["result"]["capabilities"] == {"tools": {}}


def test_notification_gets_no_reply():
    tools, _, _ = make_tools()
    assert asyncio.run(handle(tools, {"jsonrpc": "2.0", "method": "notifications/initialized"})) is None


def test_ping_and_unknown_method():
    tools, _, _ = make_tools()
    assert rpc(tools, "ping")["result"] == {}
    assert rpc(tools, "resources/list")["error"]["code"] == -32601


def test_only_exposed_tools_are_listed_with_device_names():
    tools, _, _ = make_tools()
    listed = {t["name"]: t for t in rpc(tools, "tools/list")["result"]["tools"]}
    assert set(listed) == {"control_device", "get_device_state", "get_gold_price", "get_weather", "web_search"}
    assert "máy lọc = switch.loc" in listed["control_device"]["description"]
    schema = listed["control_device"]["inputSchema"]["properties"]["entity_id"]["enum"]
    assert schema == ["switch.loc", "light.den"]


def test_hidden_tools_cannot_be_called():
    tools, requests, _ = make_tools()
    for name in ["remember", "list_memories", "forget", "os.system"]:
        assert call_tool(tools, name, query="x", text="x", id=1)["error"]["code"] == -32601
    assert requests == []


def test_web_search_works_until_daily_limit():
    tools, requests, _ = make_tools()
    assert tool_output(call_tool(tools, "web_search", query="a"))["result"] == "kết quả: a"
    assert tool_output(call_tool(tools, "web_search", query="b"))["result"] == "kết quả: b"
    reply = call_tool(tools, "web_search", query="c")
    assert reply["result"]["isError"] is True
    assert requests == ["/v1/responses", "/v1/responses"]


def test_search_count_resets_on_a_new_day():
    tools, requests, _ = make_tools()
    tools.search_day, tools.search_count = "01/01/2000", 2
    assert tool_output(call_tool(tools, "web_search", query="a"))["result"] == "kết quả: a"
    assert tools.search_count == 1


def test_long_query_is_cut():
    tools, _, _ = make_tools()
    result = tool_output(call_tool(tools, "web_search", query="x" * 500))["result"]
    assert len(result) == len("kết quả: ") + 200


def test_unlisted_device_is_an_error():
    tools, requests, _ = make_tools()
    reply = call_tool(tools, "control_device", entity_id="switch.aquarium_socket_outlet_3", action="off")
    assert reply["result"]["isError"] is True
    assert requests == []


def test_sensor_read_and_normal_device():
    tools, requests, _ = make_tools()
    assert tool_output(call_tool(tools, "get_device_state", entity_id="sensor.nhiet"))["state"] == "28"
    assert tool_output(call_tool(tools, "control_device", entity_id="light.den", action="off"))["ok"]
    assert requests == ["/api/states/sensor.nhiet", "/api/services/light/turn_off"]


def test_immediate_repeat_does_not_confirm():
    tools, requests, clock = make_tools()
    assert "needs_confirmation" in turn_off_filter(tools)
    clock.now += 1
    assert "needs_confirmation" in turn_off_filter(tools)
    assert requests == []


def test_repeats_cannot_keep_the_first_request_from_counting_down():
    tools, requests, clock = make_tools()
    turn_off_filter(tools)
    clock.now += 2
    turn_off_filter(tools)
    clock.now += 2  # 4 s after the first request
    assert turn_off_filter(tools)["ok"]
    assert requests == ["/api/services/switch/turn_off"]


def test_confirmation_inside_window_then_consumed():
    tools, requests, clock = make_tools()
    turn_off_filter(tools)
    clock.now += 10
    assert turn_off_filter(tools)["ok"]
    assert len(requests) == 1
    assert "needs_confirmation" in turn_off_filter(tools)


def test_stale_confirmation_restarts():
    tools, requests, clock = make_tools()
    turn_off_filter(tools)
    clock.now += 61
    assert "needs_confirmation" in turn_off_filter(tools)
    assert requests == []


def test_critical_device_can_be_turned_on():
    tools, requests, _ = make_tools()
    assert tool_output(call_tool(tools, "control_device", entity_id="switch.loc", action="on"))["ok"]
    assert requests == ["/api/services/switch/turn_on"]


def test_real_config_names_the_sockets_and_keeps_the_pumps_safe():
    config = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    devices = config["devices"]
    assert devices["switch.aquarium_socket_outlet_1"]["critical"] is True  # filter
    assert devices["switch.aquarium_socket_outlet_3"]["critical"] is True  # heater
    power = devices["switch.work_desk_aquarium_socket_outlet_5"]  # powers the IoT devices: never switchable
    assert power["readonly"] is True and not power.get("control") and power.get("panel") is False
    assert not devices["switch.aquarium_socket_outlet_4"].get("readonly")  # CO2 bubbler: a button
    assert "switch.living_room_aquarium_socket_usb_switch" not in devices  # removed from Home Assistant
    for pump in ("number.aquanode_pump_in", "number.aquanode_pump_out"):
        assert devices[pump]["voice"] is False and devices[pump]["confirm_on"] is True
        assert 0 < devices[pump]["max_on_s"] <= 600 and devices[pump]["on_value"] > 0
    assert sum(1 for d in devices.values() if d.get("control")) <= 8  # the screen has eight buttons
    main_page = [e for e, d in devices.items() if d.get("panel", True) and not d.get("readonly")]
    assert len(main_page) <= 3  # the fourth cell is "Xem thêm"
    assert devices["jarvis.pumps_off"]["turns_off"] == ["number.aquanode_pump_in", "number.aquanode_pump_out"]
    fan_mode = devices["select.aquanode_fan_mode"]
    assert fan_mode["options"] == {"Tự động": "Tự động", "Cố định": "Cố định"}  # HA labels; "Tự động" = setpoint
    from tools import Tools
    assert Tools.action_allowed("select.aquanode_fan_mode", fan_mode, "Tự động")
    assert not Tools.action_allowed("select.aquanode_fan_mode", fan_mode, "auto")
    assert devices["number.aquanode_fan_setpoint"]["control"] is True
    never_off = {"switch.aquarium_socket_outlet_1", "switch.aquarium_socket_outlet_3",
                 "switch.work_desk_aquarium_socket_outlet_5"}
    steps = [step for scene in (config.get("scenes") or {}).values() for step in scene]
    assert not [step for step in steps if step.get("device") in never_off]
    assert (config.get("presence_light") or {}).get("entity") not in never_off


def test_over_websocket_and_survives_bad_json():
    tools, _, _ = make_tools()

    async def scenario():
        replies = {}
        done = asyncio.Event()

        async def cloud(ws):
            await ws.send("not json")
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "get_device_state", "arguments": {"entity_id": "sensor.nhiet"}}}))
            for _ in range(2):
                reply = json.loads(await ws.recv())
                replies[reply["id"]] = reply
            done.set()

        async with websockets.serve(cloud, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                task = asyncio.create_task(serve_connection(ws, tools))
                await asyncio.wait_for(done.wait(), 5)
                task.cancel()
        return replies

    replies = asyncio.run(scenario())
    assert len(replies[1]["result"]["tools"]) == 5
    assert tool_output(replies[2])["state"] == "28"
