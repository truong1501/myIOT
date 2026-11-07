"""Music: the Pi decides, the PC only opens a video id and presses media keys."""
import asyncio
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent.parent / "modules" / "jarvis-device" / "pc" / "agent"))
sys.path.insert(0, str(ROOT / "gateway"))
from music import Music
from music_agent import VK_MEDIA_PLAY_PAUSE, VK_VOLUME_UP, Player, make_handler
from tools import Tools

VIDEOS = [{"id": "aaaaaaaaaaa", "title": "Một"}, {"id": "bbbbbbbbbbb", "title": "Hai"}]
ENV = {"MUSIC_AGENT_URL": "http://pc:8766", "MUSIC_AGENT_TOKEN": "t"}


def make_player():
    opened, keys = [], []
    return Player(open_url=opened.append, press=keys.append), opened, keys


def test_agent_opens_only_a_youtube_watch_url():
    player, opened, _ = make_player()
    assert player.open("aaaaaaaaaaa")["ok"]
    assert opened == ["https://www.youtube.com/watch?v=aaaaaaaaaaa&autoplay=1"]


def test_agent_refuses_anything_that_is_not_a_video_id():
    player, opened, _ = make_player()
    for bad in ["https://evil.example/x", "short", "aaaaaaaaaa&x", "../../etc/pass", None, 12345678901]:
        assert "error" in player.open(bad)
    assert opened == []


def test_agent_pauses_the_previous_video():
    player, _, keys = make_player()
    player.open("aaaaaaaaaaa")
    assert keys == []
    player.open("bbbbbbbbbbb")
    assert keys == [VK_MEDIA_PLAY_PAUSE]


def test_agent_pause_and_resume_do_not_toggle_twice():
    player, _, keys = make_player()
    player.open("aaaaaaaaaaa")
    player.control("pause")
    player.control("pause")
    assert keys == [VK_MEDIA_PLAY_PAUSE]
    player.control("resume")
    player.control("resume")
    assert keys == [VK_MEDIA_PLAY_PAUSE, VK_MEDIA_PLAY_PAUSE]


def test_agent_volume_and_unknown_action():
    player, _, keys = make_player()
    player.control("volume_up")
    assert keys == [VK_VOLUME_UP] * 5
    for action in ["rm -rf", None, "shutdown", "next", "play"]:
        assert "error" in player.control(action)


def test_agent_http_requires_token_and_limits_body():
    player, opened, _ = make_player()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(player, "secret"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        body = {"video_id": "aaaaaaaaaaa"}
        assert httpx.post(f"{url}/open", json=body).status_code == 401
        assert httpx.post(f"{url}/open", json=body, headers={"Authorization": "Bearer no"}).status_code == 401
        assert opened == []
        auth = {"Authorization": "Bearer secret"}
        assert httpx.get(f"{url}/health", headers=auth).json() == {"ok": True}
        assert httpx.post(f"{url}/open", content=b"x" * 5000, headers=auth).status_code == 413
        assert httpx.post(f"{url}/play", json={}, headers=auth).status_code == 404
        assert httpx.post(f"{url}/open", json=body, headers=auth).json() == {"ok": True}
    finally:
        server.shutdown()


def make_music(results=VIDEOS, handler=None):
    requests, queries = [], []

    def default(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    def search(query):
        queries.append(query)
        return results

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler or default))
    return Music(ENV, client, search=search), requests, queries


def run(coroutine):
    return asyncio.run(coroutine)


def test_pi_searches_and_sends_only_the_video_id():
    music, requests, queries = make_music()
    assert run(music.control("play", "  nhạc   lofi "))["title"] == "Một"
    assert queries == ["nhạc lofi"]
    assert str(requests[0].url) == "http://pc:8766/open"
    assert json.loads(requests[0].content) == {"video_id": "aaaaaaaaaaa"}
    assert requests[0].headers["authorization"] == "Bearer t"


def test_pi_empty_long_and_missing_queries():
    music, requests, queries = make_music()
    assert "error" in run(music.control("play", "  "))
    assert "error" in run(music.control("play"))
    assert requests == []
    run(music.control("play", "x" * 500))
    assert len(queries[0]) == 200


def test_pi_no_results_does_not_touch_the_pc():
    music, requests, _ = make_music(results=[])
    assert "error" in run(music.control("play", "abc"))
    assert requests == []


def test_pi_next_moves_through_results_then_stops():
    music, requests, _ = make_music()
    assert "error" in run(music.control("next"))
    run(music.control("play", "a"))
    assert run(music.control("next"))["title"] == "Hai"
    assert json.loads(requests[-1].content) == {"video_id": "bbbbbbbbbbb"}
    assert "error" in run(music.control("next"))


def test_pi_forwards_fixed_actions_and_refuses_others():
    music, requests, _ = make_music()
    assert run(music.control("pause"))["ok"]
    assert json.loads(requests[-1].content) == {"action": "pause"}
    count = len(requests)
    assert "error" in run(music.control("delete"))
    assert len(requests) == count


def test_pi_reports_when_the_pc_is_off():
    def offline(request):
        raise httpx.ConnectError("offline")

    music, _, _ = make_music(handler=offline)
    assert "error" in run(music.control("play", "a"))
    assert "error" in run(music.control("pause"))


def test_tool_is_hidden_without_agent_config():
    plain = Tools({"search_model": "x", "devices": {}}, {}, None)
    assert "control_music" not in [t["name"] for t in plain.definitions()]
    configured = Tools({"search_model": "x", "devices": {}}, ENV, None)
    assert "control_music" in [t["name"] for t in configured.definitions()]


def test_tool_uses_the_shared_music_state():
    music, requests, _ = make_music()
    config = {"search_model": "x", "devices": {}}
    first = Tools(config, ENV, None, music=music)
    second = Tools(config, ENV, None, music=music)
    run(first.call("control_music", json.dumps({"action": "play", "query": "a"})))
    output = json.loads(run(second.call("control_music", json.dumps({"action": "next"}))))
    assert output["title"] == "Hai"
    assert len(requests) == 2
