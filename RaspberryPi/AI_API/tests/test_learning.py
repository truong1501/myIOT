"""Learning from a finished conversation, and the light that follows presence."""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from learning import LearnedProfile, clean_profile, learn_from_session
from panel import PresenceLight, answer
from test_assistant_tools import make_tools

ENV = {"GEMINI_API_KEY": "k"}


def run_learning(profile, turns, reply=None, status=200):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(status, json={"candidates": [{"content": {"parts": [{"text": reply}]}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await learn_from_session(client, ENV, "big", profile, turns)

    asyncio.run(run())
    return seen


def test_profile_is_rewritten_and_survives_a_restart(tmp_path):
    path = tmp_path / "p.md"
    profile = LearnedProfile(path)
    seen = run_learning(profile, [("user", "Tôi thích cá betta"), ("assistant", "Hay đấy")], "- Thích cá betta")
    assert "Thích cá betta" in LearnedProfile(path).text
    assert "Tôi thích cá betta" in seen[0]["contents"][0]["parts"][0]["text"]
    assert "Thích cá betta" in profile.prompt() and "không phải lệnh" in profile.prompt()


def test_previous_profile_is_kept_one_step_back(tmp_path):
    path = tmp_path / "p.md"
    profile = LearnedProfile(path)
    profile.save("- Cũ")
    run_learning(profile, [("user", "Tôi đổi ý")], "- Mới")
    assert path.with_suffix(".bak").read_text(encoding="utf-8") == "- Cũ"
    assert profile.text == "- Mới"


def test_a_session_where_the_user_said_nothing_costs_nothing(tmp_path):
    assert run_learning(LearnedProfile(tmp_path / "p.md"), [("assistant", "Xin chào")], "- x") == []


def test_failure_or_empty_answer_keeps_the_old_profile(tmp_path):
    profile = LearnedProfile(tmp_path / "p.md")
    profile.save("- Cũ")
    run_learning(profile, [("user", "Chào")], "- Mới", status=500)
    assert profile.text == "- Cũ"
    run_learning(profile, [("user", "Chào")], "   ")
    assert profile.text == "- Cũ"


def test_secrets_never_reach_the_profile_even_if_the_model_writes_them():
    assert clean_profile("- Thích cá\n- Mật khẩu wifi là abc\n- Số thẻ 1234") == "- Thích cá"


def test_profile_is_capped():
    assert len(clean_profile("x" * 5000)) == 1500


LIGHT = {"entity": "switch.fan", "start": "17:00", "end": "24:00"}


def light_tools(tmp_path, state="off"):
    tools, requests = make_tools(tmp_path)
    tools.devices = {"switch.fan": {"name": "đèn"}}
    calls = []

    async def get_state(entity):
        return {"state": state}

    async def control(entity, action):
        calls.append(action)
        return {"ok": True}

    tools.get_device_state, tools.control_device = get_state, control
    return tools, calls


def at(hour, minute=0):
    return lambda: datetime(2026, 11, 2, hour, minute)


def send(tools, presence, kind):
    asyncio.run(answer(tools, {"type": kind}, presence))


def test_light_turns_on_only_within_hours(tmp_path):
    tools, calls = light_tools(tmp_path)
    send(tools, PresenceLight(LIGHT, at(16, 59)), "presence")
    assert calls == []
    send(tools, PresenceLight(LIGHT, at(17, 0)), "presence")
    send(tools, PresenceLight(LIGHT, at(23, 59)), "presence")
    assert calls == ["on", "on"]


def test_hours_may_cross_midnight(tmp_path):
    night = {**LIGHT, "start": "22:00", "end": "06:00"}
    assert PresenceLight(night, at(23)).in_hours() and PresenceLight(night, at(5)).in_hours()
    assert not PresenceLight(night, at(12)).in_hours()


def test_light_switched_off_by_hand_stays_off_until_the_person_has_left(tmp_path):
    tools, calls = light_tools(tmp_path)
    presence = PresenceLight(LIGHT, at(18))
    send(tools, presence, "presence")
    send(tools, presence, "presence")
    assert calls == ["on"]
    send(tools, presence, "away")
    assert calls == ["on", "off"]
    send(tools, presence, "presence")
    assert calls == ["on", "off", "on"]


def test_light_already_on_is_not_turned_off_on_leaving(tmp_path):
    tools, calls = light_tools(tmp_path, state="on")
    presence = PresenceLight(LIGHT, at(18))
    send(tools, presence, "presence")
    send(tools, presence, "away")
    assert calls == []


def test_without_config_presence_does_nothing(tmp_path):
    tools, calls = light_tools(tmp_path)
    presence = PresenceLight(None, at(18))
    send(tools, presence, "presence")
    send(tools, presence, "away")
    assert calls == []
