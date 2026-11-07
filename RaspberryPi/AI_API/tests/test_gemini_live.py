"""Gemini bridge: device events and, above all, when a critical action counts as confirmed."""
import asyncio
import base64
import json
import sys
import unicodedata
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from emotions import emotion_of
from gemini_live import GeminiBridge, setup_message
from tools import Tools

FILTER = "switch.loc"
CONFIG = {"search_model": "x", "gemini_model": "gemini-3.8-live",
          "devices": {FILTER: {"name": "máy lọc", "critical": True}}}


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send(self, message):
        self.sent.append(message)


def make_bridge():
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"state": "on", "attributes": {}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tools = Tools(CONFIG, {"HA_URL": "http://ha", "HA_TOKEN": "t"}, http)
    return GeminiBridge(FakeSocket(), FakeSocket(), tools), requests


def events(bridge):
    return [json.loads(m) for m in bridge.client.sent if isinstance(m, str)]


def off_call(bridge):
    call = {"id": "1", "name": "control_device", "args": {"entity_id": FILTER, "action": "off"}}
    asyncio.run(bridge.run_tools([call]))
    return json.loads(bridge.upstream.sent[-1])["toolResponse"]["functionResponses"][0]["response"]["output"]


def content(bridge, **fields):
    asyncio.run(bridge.handle_content(fields))


def audio():
    return {"parts": [{"inlineData": {"data": base64.b64encode(b"\0\0").decode()}}]}


def user_says(bridge, words):
    content(bridge, inputTranscription={"text": words})


def model_answers(bridge):
    content(bridge, modelTurn=audio())
    content(bridge, turnComplete=True)


def test_end_session_waits_for_the_goodbye():
    bridge, _ = make_bridge()
    assert "end_session" not in [t["name"] for t in bridge.tools.definitions()]
    bridge.tools.end_requested = False
    assert "end_session" in [t["name"] for t in bridge.tools.definitions()]
    model_answers(bridge)
    assert "end_session" not in [e["type"] for e in events(bridge)]

    asyncio.run(bridge.run_tools([{"id": "1", "name": "end_session", "args": {}}]))
    assert "end_session" not in [e["type"] for e in events(bridge)]
    model_answers(bridge)
    assert [e["type"] for e in events(bridge)].count("end_session") == 1
    model_answers(bridge)
    assert [e["type"] for e in events(bridge)].count("end_session") == 1


def test_end_session_still_ends_when_the_model_stays_silent(monkeypatch):
    monkeypatch.setattr("gemini_live.END_WAIT_SECONDS", 0.01)
    bridge, _ = make_bridge()
    bridge.tools.end_requested = False

    async def scenario():
        await bridge.run_tools([{"id": "1", "name": "end_session", "args": {}}])
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert "end_session" in [e["type"] for e in events(bridge)]


def test_setup_swaps_web_search_for_google_search():
    bridge, _ = make_bridge()
    setup = setup_message(CONFIG, "chỉ dẫn", bridge.tools)["setup"]
    names = [d["name"] for d in setup["tools"][1]["functionDeclarations"]]
    assert setup["tools"][0] == {"googleSearch": {}}
    assert "web_search" not in names and "control_device" in names
    assert setup["model"] == "models/gemini-3.8-live"


def test_repeated_call_in_same_turn_does_not_confirm():
    bridge, requests = make_bridge()
    user_says(bridge, "Tắt lọc nước")
    assert "needs_confirmation" in off_call(bridge)
    assert "needs_confirmation" in off_call(bridge)
    assert requests == []


def test_turn_complete_after_tool_call_does_not_confirm():
    """Gemini can complete a turn right after a tool call, before saying anything."""
    bridge, requests = make_bridge()
    user_says(bridge, "Tắt lọc nước")
    off_call(bridge)
    content(bridge, turnComplete=True)
    assert "needs_confirmation" in off_call(bridge)
    assert requests == []


def test_spoken_question_without_user_reply_does_not_confirm():
    bridge, requests = make_bridge()
    user_says(bridge, "Tắt lọc nước")
    off_call(bridge)
    model_answers(bridge)
    assert "needs_confirmation" in off_call(bridge)
    assert requests == []


def test_late_transcript_of_first_request_does_not_confirm():
    bridge, requests = make_bridge()
    off_call(bridge)
    user_says(bridge, "Tắt lọc nước")
    assert "needs_confirmation" in off_call(bridge)
    assert requests == []


def test_user_reply_after_question_confirms():
    bridge, requests = make_bridge()
    user_says(bridge, "Tắt lọc nước")
    off_call(bridge)
    model_answers(bridge)
    user_says(bridge, "Đồng ý")
    assert off_call(bridge)["ok"]
    assert requests == ["/api/services/switch/turn_off"]


def test_confirmation_expires_after_another_exchange():
    bridge, requests = make_bridge()
    user_says(bridge, "Tắt lọc nước")
    off_call(bridge)
    model_answers(bridge)
    user_says(bridge, "Thôi")
    model_answers(bridge)
    user_says(bridge, "Thời tiết thế nào")
    model_answers(bridge)
    user_says(bridge, "Tắt lọc nước")
    assert "needs_confirmation" in off_call(bridge)
    assert requests == []


def test_voice_is_only_set_when_configured():
    bridge, _ = make_bridge()
    assert "speechConfig" not in setup_message(CONFIG, "x", bridge.tools)["setup"]["generationConfig"]
    voiced = {**CONFIG, "gemini_voice": "Aoede"}
    speech = setup_message(voiced, "x", bridge.tools)["setup"]["generationConfig"]["speechConfig"]
    assert speech["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Aoede"


def test_slow_tool_does_not_block_interruption():
    class Upstream(FakeSocket):
        def __init__(self, messages):
            super().__init__()
            self.messages = messages

        def __aiter__(self):
            return self._iterate()

        async def _iterate(self):
            for message in self.messages:
                await asyncio.sleep(0)
                yield json.dumps(message)

    async def scenario():
        bridge, _ = make_bridge()
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(calls):
            started.set()
            await release.wait()

        bridge.run_tools = slow
        bridge.upstream = Upstream([
            {"toolCall": {"functionCalls": [{"id": "1", "name": "ask_big_model", "args": {}}]}},
            {"serverContent": {"interrupted": True}},
        ])
        await asyncio.wait_for(bridge.from_upstream(), 1)
        assert {"type": "clear"} in events(bridge)
        assert len(bridge.running) == 1
        release.set()
        await asyncio.sleep(0.01)
        assert bridge.running == {}

    asyncio.run(scenario())


def test_cancelled_tool_call_stops_the_task():
    async def scenario():
        bridge, _ = make_bridge()
        task = asyncio.create_task(asyncio.sleep(10))
        bridge.running[task] = {"1"}
        task.add_done_callback(bridge.tool_done)

        class Upstream(FakeSocket):
            def __aiter__(self):
                return self._iterate()

            async def _iterate(self):
                yield json.dumps({"toolCallCancellation": {"ids": ["1"]}})

        bridge.upstream = Upstream()
        await bridge.from_upstream()
        await asyncio.sleep(0.01)
        assert task.cancelled() and bridge.running == {}

    asyncio.run(scenario())


def test_turn_events_and_audio_reach_the_device():
    bridge, _ = make_bridge()
    user_says(bridge, "Xin chào")
    content(bridge, outputTranscription={"text": "Chào bạn"})
    model_answers(bridge)
    kinds = [e["type"] for e in events(bridge)]
    assert kinds.index("transcript") < kinds.index("turn_done")
    assert {"type": "transcript", "role": "user", "text": "Xin chào"} in events(bridge)
    assert {"type": "transcript", "role": "assistant", "text": "Chào bạn"} in events(bridge)
    assert b"\0\0" in bridge.client.sent


def test_no_turn_done_until_the_model_has_spoken():
    bridge, _ = make_bridge()
    content(bridge, turnComplete=True)
    assert "turn_done" not in [e["type"] for e in events(bridge)]


def test_interruption_clears_playback():
    bridge, _ = make_bridge()
    content(bridge, modelTurn=audio())
    content(bridge, interrupted=True)
    assert {"type": "clear"} in events(bridge)


@pytest.mark.parametrize("text, emotion", [
    ("Xin lỗi, tôi không làm được", "sad"), ("Không tìm thấy địa điểm", "sad"),
    ("CHÚC MỪNG bạn", "happy"), ("Cám ơn nhé", "happy"), ("Đã xong rồi", "happy"),
    ("Hì hì, đoán xem", "playful"), ("Mình đùa thôi", "playful"), ("Hừ, mình dỗi rồi nhé", "pout"),
    ("Hay đấy, mình tò mò quá", "curious"), ("Mình hiểu mà", "caring"), ("Hu hu", "crying"),
    ("Tức quá đi", "angry"), ("Ngại quá", "shy"), ("Thật tự hào", "proud"), ("Chán quá", "bored"),
    ("Sợ quá", "scared"), ("Chóng mặt thật", "dizzy"), ("Buồn cười ghê", "laughing"),
    ("Tuyệt vời!", "excited"), ("wow", "excited"), ("Quá đỉnh", "excited"),
    ("Thật sao?", "surprised"), ("Ồ, hay đấy", "surprised"), ("ồ", "surprised"),
    ("Mình yêu bạn", "love"), ("Dễ thương ghê", "love"),
    ("Tôi nghe không rõ", "confused"), ("Tôi chưa rõ", "confused"),
    ("Chúc ngủ ngon", "sleepy"), ("Buồn ngủ quá", "sleepy"),
    ("Hôm nay trời đẹp", None), ("", None),
])
def test_emotion_keywords(text, emotion):
    assert emotion_of(text) == emotion


@pytest.mark.parametrize("text", [
    "Cá trong hồ", "Hồ cá đã có đèn", "Cồng chiêng", "Sức khỏe yếu", "Nhiều yêuthương", "Wowza", "Đồ cũ",
])
def test_short_keywords_match_whole_words_only(text):
    assert emotion_of(text) is None


def test_short_keyword_matches_after_a_decomposed_transcript():
    assert emotion_of(unicodedata.normalize("NFD", "Ồ, bất ngờ")) == "surprised"
    assert emotion_of(unicodedata.normalize("NFD", "Cá trong hồ")) is None


def test_request_and_absolutely_are_not_feelings():
    assert emotion_of("Theo yêu cầu của bạn") is None
    assert emotion_of("Tuyệt đối an toàn") is None
    assert emotion_of("Theo yêu cầu, mình yêu bạn") == "love"


def test_latest_match_wins():
    assert emotion_of("Xin lỗi, à tuyệt vời") == "excited"
    assert emotion_of("Tuyệt vời, nhưng xin lỗi") == "sad"
    assert emotion_of("Cảm ơn bạn. Chúc ngủ ngon") == "sleepy"


def emotions(bridge):
    return [e["emotion"] for e in events(bridge) if e["type"] == "emotion"]


def test_emotion_is_sent_only_when_it_changes():
    bridge, _ = make_bridge()
    content(bridge, outputTranscription={"text": "Trời đẹp. "})
    assert emotions(bridge) == []
    content(bridge, outputTranscription={"text": "Xin lỗi, "})
    content(bridge, outputTranscription={"text": "rất tiếc. "})
    assert emotions(bridge) == ["sad"]
    content(bridge, outputTranscription={"text": "Tuyệt vời! "})
    content(bridge, outputTranscription={"text": "Trời đẹp."})
    assert emotions(bridge) == ["sad", "excited"]


def test_emotion_waits_for_the_whole_word():
    bridge, _ = make_bridge()
    content(bridge, outputTranscription={"text": "Theo yêu"})
    content(bridge, outputTranscription={"text": " cầu của bạn."})
    assert emotions(bridge) == []


def test_same_emotion_is_sent_again_in_the_next_turn():
    bridge, _ = make_bridge()
    content(bridge, outputTranscription={"text": "Xin lỗi."})
    model_answers(bridge)
    content(bridge, outputTranscription={"text": "Xin lỗi."})
    assert emotions(bridge) == ["sad", "sad"]


def test_emotion_does_not_carry_over_old_words_after_interruption():
    bridge, _ = make_bridge()
    content(bridge, outputTranscription={"text": "Xin lỗi."}, interrupted=True)
    content(bridge, outputTranscription={"text": "Trời đẹp."})
    assert emotions(bridge) == ["sad"]


def test_set_face_reaches_the_device_and_keywords_do_not_replace_it():
    bridge, _ = make_bridge()
    bridge.tools.end_requested = False
    asyncio.run(bridge.run_tools([{"id": "1", "name": "set_face", "args": {"face": "sad"}}]))
    assert {"type": "emotion", "emotion": "sad", "hold": True} in events(bridge)
    content(bridge, outputTranscription={"text": "Tuyệt vời, đây là mặt buồn."})
    assert emotions(bridge) == ["sad"]
    model_answers(bridge)
    content(bridge, outputTranscription={"text": "Tuyệt vời."})
    assert emotions(bridge) == ["sad", "excited"]


def test_set_face_refuses_an_unknown_face():
    bridge, _ = make_bridge()
    bridge.tools.end_requested = False
    asyncio.run(bridge.run_tools([{"id": "1", "name": "set_face", "args": {"face": "dragon"}}]))
    assert emotions(bridge) == []
    assert bridge.tools.requested_face is None


def test_aquarium_tool_only_when_the_provider_can_end_a_session():
    bridge, _ = make_bridge()
    assert "show_aquarium_screen" not in [t["name"] for t in bridge.tools.definitions()]
    bridge.tools.end_requested = False
    assert "show_aquarium_screen" in [t["name"] for t in bridge.tools.definitions()]
    names = [d["name"] for d in setup_message(CONFIG, "x", bridge.tools)["setup"]["tools"][1]["functionDeclarations"]]
    assert "show_aquarium_screen" in names


def test_mode_is_sent_once_right_before_end_session():
    bridge, _ = make_bridge()
    bridge.tools.end_requested = False
    asyncio.run(bridge.run_tools([{"id": "1", "name": "show_aquarium_screen", "args": {}}]))
    assert bridge.tools.requested_mode == "aquarium"
    assert "mode" not in [e["type"] for e in events(bridge)]  # the short reply comes first
    model_answers(bridge)
    model_answers(bridge)
    kinds = [e["type"] for e in events(bridge)]
    assert kinds.count("mode") == 1 and kinds.count("end_session") == 1
    assert kinds.index("end_session") == kinds.index("mode") + 1
    assert {"type": "mode", "mode": "aquarium"} in events(bridge)


def test_plain_end_session_sends_no_mode():
    bridge, _ = make_bridge()
    bridge.tools.end_requested = False
    asyncio.run(bridge.run_tools([{"id": "1", "name": "end_session", "args": {}}]))
    model_answers(bridge)
    kinds = [e["type"] for e in events(bridge)]
    assert "end_session" in kinds and "mode" not in kinds
