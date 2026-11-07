"""Bridges a device WebSocket to the Gemini Live API, speaking the same device protocol as main.py."""
import asyncio
import base64
import json
import logging

import websockets

from emotions import emotion_of

log = logging.getLogger("gateway")

URL = ("wss://generativelanguage.googleapis.com/ws/"
       "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
INPUT_MIME = "audio/pcm;rate=24000"
END_WAIT_SECONDS = 8
MAX_AUDIO_FRAME = 4800  # 100 ms; the device's WebSocket library refuses frames over 15 KB


def setup_message(config, instructions, tools):
    declarations = [
        {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in tools.definitions() if t["name"] != "web_search"  # Google Search replaces it
    ]
    generation = {"responseModalities": ["AUDIO"]}
    if config.get("gemini_voice"):
        generation["speechConfig"] = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config["gemini_voice"]}}}
    return {"setup": {
        "model": f"models/{config['gemini_model']}",
        "generationConfig": generation,
        "systemInstruction": {"parts": [{"text": instructions}]},
        "tools": [{"googleSearch": {}}, {"functionDeclarations": declarations}],
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
        "contextWindowCompression": {"slidingWindow": {}},
    }}


class GeminiBridge:
    def __init__(self, client, upstream, tools):
        self.client = client
        self.upstream = upstream
        self.tools = tools
        self.heard = ""
        self.said = ""
        self.spoke = False
        self.emotion = None
        self.face_chosen = False
        self.turns = []  # (role, text) of the whole session, for learning once it has closed
        self.running = {}
        # True once the model has answered: the next words from the user start a new turn.
        # A repeated tool call without new user words therefore can never confirm a critical action.
        self.answered = False
        self.ended = False

    async def send_event(self, **event):
        await self.client.send(json.dumps(event, ensure_ascii=False))

    async def from_client(self):
        async for message in self.client:
            if isinstance(message, bytes):
                await self.upstream.send(json.dumps({"realtimeInput": {"audio": {
                    "data": base64.b64encode(message).decode(), "mimeType": INPUT_MIME}}}))
                continue
            data = json.loads(message)
            if data.get("type") == "alarm_result" and self.tools.device_link:
                self.tools.device_link.resolve(data)
            elif data.get("type") == "text":
                self.tools.new_turn()
                self.answered = False
                await self.upstream.send(json.dumps({"realtimeInput": {"text": data["text"]}}))

    async def from_upstream(self):
        async for raw in self.upstream:
            msg = json.loads(raw)
            if "toolCall" in msg:
                # In a task, so a slow tool does not stop interruptions from being handled.
                calls = msg["toolCall"]["functionCalls"]
                task = asyncio.create_task(self.run_tools(calls))
                self.running[task] = {call.get("id") for call in calls}
                task.add_done_callback(self.tool_done)
            elif "toolCallCancellation" in msg:
                cancelled = set(msg["toolCallCancellation"].get("ids", []))
                for task, ids in list(self.running.items()):
                    if ids & cancelled:
                        task.cancel()
            elif "goAway" in msg:
                log.warning("Gemini is closing the session soon: %s", msg["goAway"].get("timeLeft"))
            elif "serverContent" in msg:
                await self.handle_content(msg["serverContent"])

    def tool_done(self, task):
        self.running.pop(task, None)
        if not task.cancelled() and task.exception():
            log.error("tool task failed: %r", task.exception())

    async def handle_content(self, content):
        heard = content.get("inputTranscription", {}).get("text")
        if heard:
            if self.answered:
                self.tools.new_turn()
                self.answered = False
            if not self.heard:
                await self.send_event(type="state", state="thinking")
            self.heard += heard
        said = content.get("outputTranscription", {}).get("text")
        if said:
            self.said += said
            # Without a space or punctuation the last word may still be arriving: "yêu" could become "yêu cầu".
            emotion = emotion_of(self.said.rpartition(" ")[0] if self.said[-1].isalpha() else self.said)
            if emotion and emotion != self.emotion and not self.face_chosen:
                self.emotion = emotion
                await self.send_event(type="emotion", emotion=emotion)
        if content.get("interrupted"):
            await self.send_event(type="clear")
            await self.send_event(type="state", state="listening")
            await self.finish_turn()
            return
        for part in content.get("modelTurn", {}).get("parts", []):
            if "inlineData" in part:
                if not self.spoke:
                    self.spoke = True
                    await self.send_event(type="state", state="speaking")
                audio = base64.b64decode(part["inlineData"]["data"])
                for start in range(0, len(audio), MAX_AUDIO_FRAME):
                    await self.client.send(audio[start:start + MAX_AUDIO_FRAME])
        # A turn can complete right after a tool call, before any spoken answer: that is not the end.
        if content.get("turnComplete") and self.spoke:
            await self.finish_turn()
            await self.send_event(type="turn_done", timers=len(self.tools.timers))
            await self.send_event(type="state", state="listening")
            if self.tools.end_requested:
                await self.send_end()

    async def finish_turn(self):
        if self.heard.strip():
            self.turns.append(("user", self.heard.strip()))
            await self.send_event(type="transcript", role="user", text=self.heard.strip())
        if self.said.strip():
            self.turns.append(("assistant", self.said.strip()))
            await self.send_event(type="transcript", role="assistant", text=self.said.strip())
        self.answered = self.answered or self.spoke
        self.heard, self.said, self.spoke, self.emotion, self.face_chosen = "", "", False, None, False

    async def run_tools(self, calls):
        responses = []
        for call in calls:
            output = await self.tools.call(call["name"], json.dumps(call.get("args") or {}))
            log.info("tool %s(%s) -> %s", call["name"], call.get("args"), output[:200])
            responses.append({"id": call.get("id"), "name": call["name"], "response": {"output": json.loads(output)}})
        if self.tools.requested_face:
            # A face asked for on purpose must not be replaced by a keyword in the sentence that follows.
            self.face_chosen = True
            await self.send_event(type="emotion", emotion=self.tools.requested_face, hold=True)
            self.tools.requested_face = None
        await self.upstream.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
        if self.tools.end_requested:
            task = asyncio.create_task(self.end_soon())
            self.running[task] = set()
            task.add_done_callback(self.tool_done)

    async def end_soon(self):
        """The session ends after the goodbye; this covers a model that says nothing."""
        await asyncio.sleep(END_WAIT_SECONDS)
        await self.send_end()

    async def send_end(self):
        if not self.ended:
            self.ended = True
            if self.tools.requested_mode:
                await self.send_event(type="mode", mode=self.tools.requested_mode)
            await self.send_event(type="end_session")


async def run_session(client, config, env, tools, instructions):
    async with websockets.connect(URL, additional_headers={"x-goog-api-key": env["GEMINI_API_KEY"]},
                                  max_size=None) as upstream:
        async def announce(text):
            await upstream.send(json.dumps({"realtimeInput": {"text": text}}))

        tools.announce = announce
        tools.end_requested = False
        await upstream.send(json.dumps(setup_message(config, instructions, tools)))
        reply = json.loads(await asyncio.wait_for(upstream.recv(), 15))
        if "setupComplete" not in reply:
            raise RuntimeError(f"Gemini setup failed: {str(reply)[:300]}")
        bridge = GeminiBridge(client, upstream, tools)
        await bridge.send_event(type="state", state="listening")
        tasks = [asyncio.create_task(bridge.from_client()), asyncio.create_task(bridge.from_upstream())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task.exception() and not isinstance(task.exception(), websockets.ConnectionClosed):
                    log.error("session failed: %r", task.exception())
        finally:
            tools.cancel_timers()
            for task in [*tasks, *bridge.running]:
                task.cancel()
        return bridge.turns
