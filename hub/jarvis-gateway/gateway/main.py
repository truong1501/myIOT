"""Voice gateway: bridges a device WebSocket to the OpenAI Realtime API.

Device protocol:
  device -> gateway: binary PCM16 mono 24 kHz, or JSON {"type": "text", "text": "..."}
  gateway -> device: binary PCM16 mono 24 kHz, or JSON events:
    {"type": "state", "state": "listening|thinking|speaking"}, {"type": "clear"},
    {"type": "transcript", "role": "user|assistant", "text": "..."},
    {"type": "turn_done"}, {"type": "error", "message": "..."}
Auth: "Authorization: Bearer <GATEWAY_TOKEN>" when connecting.
The path /panel opens no model session; see panel.py.
"""
import asyncio
import base64
import hmac
import http
import json
import logging
import os
import time
from pathlib import Path

import httpx
import websockets
import yaml

import gemini_live
from device_link import DeviceLink, device_features
from memory import Memory
from music import Music
from ms_todo import MsTodo
from notes import NoteStore
from learning import LearnedProfile, learn_from_session
from panel import DailyLevel, PresenceLight, panel_session
from tools import Tools, today

log = logging.getLogger("gateway")
ROOT = Path(__file__).resolve().parent.parent
RATE = 24000


def load_env():
    """Container env wins; ~/.jarvis.env is for running on a PC."""
    env = {}
    path = Path.home() / ".jarvis.env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                env[name.strip()] = value.strip().strip('"')
    env.update(os.environ)
    return env


def load_config():
    path = Path(os.environ.get("GATEWAY_CONFIG", ROOT / "config" / "config.yaml"))
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def build_instructions(config, tools, learned=None):
    tone = f"Giọng điệu: {config['tone']}\n" if config.get("tone") else ""
    learned_text = f"{learned.prompt()}\n" if learned else ""
    return (f"{config['instructions']}\n{tone}Hồ sơ người dùng:\n{config.get('profile') or 'Chưa có.'}\n"
            f"{tools.memory.prompt()}\n{learned_text}Hôm nay là {today()}.\n{tools.device_prompt()}")


def session_config(config, tools):
    session = {
        "type": "realtime",
        "output_modalities": ["audio"],
        "instructions": build_instructions(config, tools),
        "tools": tools.definitions(),
        "tool_choice": "auto",
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": RATE},
                "transcription": {"model": config["transcription_model"], "language": "vi"},
                "turn_detection": {"type": "server_vad", "silence_duration_ms": config["silence_ms"],
                                   "create_response": True, "interrupt_response": True},
            },
            "output": {"format": {"type": "audio/pcm", "rate": RATE}, "voice": config["voice"]},
        },
    }
    if config.get("reasoning_effort"):
        session["reasoning"] = {"effort": config["reasoning_effort"]}
    return session


class Bridge:
    def __init__(self, client, upstream, tools):
        self.client = client
        self.upstream = upstream
        self.tools = tools
        self.calls = []
        self.turn_start = None
        self.first_audio = True

    async def send_event(self, **event):
        await self.client.send(json.dumps(event, ensure_ascii=False))

    async def from_client(self):
        async for message in self.client:
            if isinstance(message, bytes):
                await self.upstream.send(json.dumps({
                    "type": "input_audio_buffer.append", "audio": base64.b64encode(message).decode()}))
                continue
            data = json.loads(message)
            if data.get("type") == "alarm_result" and self.tools.device_link:
                self.tools.device_link.resolve(data)
            elif data.get("type") == "text":
                self.tools.new_turn()
                self.start_turn()
                await self.upstream.send(json.dumps({"type": "conversation.item.create", "item": {
                    "type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": data["text"]}]}}))
                await self.upstream.send(json.dumps({"type": "response.create"}))

    def start_turn(self):
        self.turn_start = time.perf_counter()
        self.first_audio = True

    async def from_upstream(self):
        async for raw in self.upstream:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "input_audio_buffer.speech_started":
                # Stop playback at once; the server cancels the active response itself.
                await self.send_event(type="clear")
                await self.send_event(type="state", state="listening")
            elif kind == "input_audio_buffer.speech_stopped":
                self.tools.new_turn()
                self.start_turn()
                await self.send_event(type="state", state="thinking")
            elif kind == "response.output_audio.delta":
                if self.first_audio:
                    self.first_audio = False
                    if self.turn_start:
                        log.info("first audio %.3fs after turn start", time.perf_counter() - self.turn_start)
                    await self.send_event(type="state", state="speaking")
                await self.client.send(base64.b64decode(msg["delta"]))
            elif kind == "response.output_audio_transcript.done":
                await self.send_event(type="transcript", role="assistant", text=msg["transcript"])
            elif kind == "conversation.item.input_audio_transcription.completed":
                await self.send_event(type="transcript", role="user", text=msg["transcript"])
            elif kind == "response.output_item.done" and msg["item"].get("type") == "function_call":
                self.calls.append(msg["item"])
            elif kind == "response.done":
                await self.finish_response()
            elif kind == "error":
                log.error("upstream error: %s", msg.get("error"))
                await self.send_event(type="error", message=msg.get("error", {}).get("message", "unknown"))

    async def finish_response(self):
        if not self.calls:
            await self.send_event(type="turn_done")
            return
        calls, self.calls = self.calls, []
        # shortcut: reading upstream pauses during a tool call, so barge-in waits until it returns.
        outputs = await asyncio.gather(*(self.tools.call(c["name"], c.get("arguments")) for c in calls))
        for call, output in zip(calls, outputs):
            log.info("tool %s(%s) -> %s", call["name"], call.get("arguments"), output[:200])
            await self.upstream.send(json.dumps({"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": call["call_id"], "output": output}}))
        self.first_audio = True
        await self.upstream.send(json.dumps({"type": "response.create"}))


def make_handler(config, env, http_client, memory, music, notes, ms_todo=None, learned=None, presence=None, level=None):
    learning_tasks = set()  # a task with no other reference can be collected before it finishes

    async def handler(client):
        tools = Tools(config, env, http_client, memory, music, notes, ms_todo)
        if client.request.path == "/panel":
            await panel_session(client, tools, presence, level)
            return
        if "alarm" in device_features(client.request):
            tools.device_link = DeviceLink(client)
        started = time.monotonic()
        log.info("session open from %s (%s)", getattr(client, "remote_address", None), ",".join(sorted(device_features(client.request))) or "-")
        try:
            await voice_session(client, tools)
        finally:
            log.info("session closed from %s after %.0f s: code=%s", getattr(client, "remote_address", None),
                     time.monotonic() - started, getattr(client, "close_code", None))

    async def voice_session(client, tools):
        await tools.load_names()  # the prompt lists devices by their Home Assistant names
        if config.get("provider") == "gemini":
            turns = await gemini_live.run_session(client, config, env, tools, build_instructions(config, tools, learned))
            if learned:
                task = asyncio.create_task(learn_from_session(http_client, env, tools.big_model, learned, turns))
                learning_tasks.add(task)
                task.add_done_callback(learning_tasks.discard)
            return
        async with websockets.connect(
            f"wss://api.openai.com/v1/realtime?model={config['model']}",
            additional_headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}"}, max_size=None) as upstream:
            await upstream.send(json.dumps({"type": "session.update", "session": session_config(config, tools)}))
            bridge = Bridge(client, upstream, tools)
            await bridge.send_event(type="state", state="listening")
            tasks = [asyncio.create_task(bridge.from_client()), asyncio.create_task(bridge.from_upstream())]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if task.exception() and not isinstance(task.exception(), websockets.ConnectionClosed):
                        log.error("session failed: %r", task.exception())
            finally:
                for task in tasks:
                    task.cancel()
    return handler


def make_auth(token):
    def check(connection, request):
        given = request.headers.get("Authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            return connection.respond(http.HTTPStatus.UNAUTHORIZED, "Unauthorized\n")
        return None
    return check


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    env = load_env()
    config = load_config()
    host = env.get("GATEWAY_HOST", "127.0.0.1")
    port = int(env.get("GATEWAY_PORT", "8765"))
    memory = Memory(env.get("GATEWAY_MEMORY", ROOT / "data" / "memory.json"))
    notes = NoteStore(memory.path.with_name("notes.json"))
    async with httpx.AsyncClient(timeout=20) as http_client:
        music = Music(env, http_client) if env.get("MUSIC_AGENT_URL") else None
        ms_todo = MsTodo.from_env(env, memory.path.with_name("ms_todo.json"), http_client)
        learned = LearnedProfile(memory.path.with_name("learned_profile.md"))
        presence = PresenceLight(config.get("presence_light"))
        level = DailyLevel(config.get("water_level_sensor"))
        async with websockets.serve(make_handler(config, env, http_client, memory, music, notes, ms_todo, learned, presence,
                                                 level),
                                    host, port,
                                    process_request=make_auth(env["GATEWAY_TOKEN"]), max_size=None):
            log.info("listening on %s:%s, provider %s", host, port, config.get("provider", "openai"))
            await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
