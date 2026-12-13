"""Expose allowlisted tools to the Xiaozhi cloud over its MCP endpoint.

The Pi connects out to XIAOZHI_MCP_ENDPOINT; no port is opened. The cloud is treated as untrusted:
only the tools in EXPOSED can be called, and Tools enforces the device allowlist.
"""
import asyncio
import json
import logging
import time

import httpx
import websockets

from main import load_config, load_env
from tools import Tools, today

log = logging.getLogger("mcp_bridge")

# Left out: memory would send personal notes to a third party.
EXPOSED = {"control_device", "get_device_state", "get_gold_price", "get_weather", "web_search"}
DEFAULT_SEARCH_LIMIT = 20
MAX_QUERY_CHARS = 200
PROTOCOL_VERSION = "2024-11-05"
CONFIRM_MIN_SECONDS = 3  # blocks the model repeating the call without waiting for an answer
CONFIRM_MAX_SECONDS = 60
MAX_BACKOFF = 300
STABLE_SECONDS = 60


class TimedTools(Tools):
    """The cloud hides user turns from the Pi, so confirmation uses a time window instead."""

    def __init__(self, config, *args, clock=time.monotonic, **kwargs):
        super().__init__(config, *args, **kwargs)
        self.clock = clock
        self.search_limit = config.get("xiaozhi_search_daily_limit", DEFAULT_SEARCH_LIMIT)
        self.search_day = None
        self.search_count = 0

    async def web_search(self, query):
        """Each search costs money and the cloud decides when to call, so cap it per day."""
        # shortcut: the count lives in memory, so restarting the bridge resets it.
        day = today()
        if day != self.search_day:
            self.search_day, self.search_count = day, 0
        if self.search_count >= self.search_limit:
            return {"error": "Đã hết lượt tìm kiếm hôm nay."}
        self.search_count += 1
        return await super().web_search(query[:MAX_QUERY_CHARS])

    def confirmed(self, key):
        now = self.clock()
        asked_at = self.pending.get(key)
        if asked_at is not None:
            elapsed = now - asked_at
            if elapsed < CONFIRM_MIN_SECONDS:
                return False
            if elapsed <= CONFIRM_MAX_SECONDS:
                del self.pending[key]
                return True
        self.pending[key] = now
        return False


def tool_list(tools):
    names = "; ".join(f"{tools.device_name(entity)} = {entity}" for entity in tools.voice_devices())
    result = []
    for tool in tools.definitions():
        if tool["name"] not in EXPOSED:
            continue
        description = tool["description"]
        if tool["name"] in ("control_device", "get_device_state"):
            description += f" Thiết bị: {names}."
        if tool["name"] == "control_device":
            description += (" Nếu kết quả có needs_confirmation, hãy hỏi người dùng và chỉ gọi lại khi họ đồng ý."
                            " Chỉ điều khiển đúng thiết bị được yêu cầu, không tự làm thêm hay tự đảo ngược thao tác."
                            " Chỉ báo xong khi kết quả có ok.")
        result.append({"name": tool["name"], "description": description, "inputSchema": tool["parameters"]})
    return result


async def handle(tools, message):
    """Returns the JSON-RPC response for one message, or None for a notification."""
    method = message.get("method")
    if method != "ping":
        log.info("received %s", method)
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    params = message.get("params") or {}
    if method == "initialize":
        reply["result"] = {
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "home-pi", "version": "1.0"},
        }
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        await tools.load_names()
        reply["result"] = {"tools": tool_list(tools)}
    elif method == "tools/call":
        name = params.get("name")
        if name not in EXPOSED:
            reply["error"] = {"code": -32601, "message": f"Unknown tool: {name}"}
            return reply
        output = await tools.call(name, json.dumps(params.get("arguments") or {}))
        log.info("tool %s(%s) -> %s", name, params.get("arguments"), output[:200])
        reply["result"] = {"content": [{"type": "text", "text": output}], "isError": "error" in json.loads(output)}
    else:
        reply["error"] = {"code": -32601, "message": f"Unknown method: {method}"}
    return reply


async def serve_connection(ws, tools):
    pending = set()

    async def respond(message):
        reply = await handle(tools, message)
        if reply:
            await ws.send(json.dumps(reply, ensure_ascii=False))

    async for raw in ws:
        try:
            message = json.loads(raw)
        except ValueError:
            log.warning("ignored a message that is not JSON")
            continue
        # Separate tasks so a slow tool does not delay ping replies.
        task = asyncio.create_task(respond(message))
        pending.add(task)
        task.add_done_callback(pending.discard)


async def run(endpoint, tools):
    backoff = 1
    while True:
        started = time.monotonic()
        try:
            async with websockets.connect(endpoint, max_size=None) as ws:
                log.info("connected to Xiaozhi")
                await serve_connection(ws, tools)
        except (OSError, websockets.WebSocketException) as e:
            # Only the type: the endpoint URL holds a secret token.
            log.warning("connection lost: %s", type(e).__name__)
        if time.monotonic() - started > STABLE_SECONDS:
            backoff = 1
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, MAX_BACKOFF)


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    env = load_env()
    async with httpx.AsyncClient(timeout=20) as http_client:
        await run(env["XIAOZHI_MCP_ENDPOINT"], TimedTools(load_config(), env, http_client))


if __name__ == "__main__":
    asyncio.run(main())
