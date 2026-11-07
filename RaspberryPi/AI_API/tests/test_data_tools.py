"""Gold, weather and speech cleanup, using canned HTTP responses."""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from tools import Tools, clean_for_speech, weather_text

GOLD = {"time": "12:00", "date": "2026-10-31", "prices": {
    "SJL1L10": {"name": "SJC 9999", "buy": 136000000, "sell": 139000000, "currency": "VND"},
    "XAUUSD": {"name": "World Gold", "buy": 3876.4, "sell": 0, "currency": "USD"},
}}
FORECAST = {
    "current": {"temperature_2m": 26.6, "weather_code": 3},
    "daily": {"time": ["2026-11-01"], "weather_code": [95], "temperature_2m_min": [22.0],
              "temperature_2m_max": [29.0], "precipitation_probability_max": [60]},
}


def make_tools(places=True):
    def handler(request):
        host = request.url.host
        if host == "www.vang.today":
            return httpx.Response(200, json=GOLD)
        if host == "geocoding-api.open-meteo.com":
            results = [{"name": "Hà Nội", "latitude": 21.0, "longitude": 105.8}] if places else None
            return httpx.Response(200, json={"results": results})
        return httpx.Response(200, json=FORECAST)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Tools({"search_model": "x", "devices": {}}, {}, client)


def call(tools, name, **args):
    return json.loads(asyncio.run(tools.call(name, json.dumps(args))))


def test_gold_keeps_domestic_prices_and_update_time():
    result = call(make_tools(), "get_gold_price")
    assert result["gia_trong_nuoc"] == {"SJC 9999": "cửa hàng mua vào 136 triệu, bán ra 139 triệu một lượng"}
    assert result["the_gioi_usd_ounce"] == 3876.4
    assert result["cap_nhat"] == "12:00 2026-10-31"


def test_gold_brand_filter_excludes_other_sellers():
    GOLD["prices"]["BTSJC"] = {"name": "Bao Tin SJC", "buy": 133800000, "sell": 139000000, "currency": "VND"}
    try:
        assert list(call(make_tools(), "get_gold_price", brand="SJC")["gia_trong_nuoc"]) == ["SJC 9999"]
        assert list(call(make_tools(), "get_gold_price", brand="Bao Tin")["gia_trong_nuoc"]) == ["Bao Tin SJC"]
        assert len(call(make_tools(), "get_gold_price")["gia_trong_nuoc"]) == 2
    finally:
        del GOLD["prices"]["BTSJC"]


def test_weather_is_translated():
    result = call(make_tools(), "get_weather", location="Hà Nội")
    assert result["hien_tai"] == {"nhiet_do": 26.6, "troi": "có mây"}
    assert result["du_bao"][0]["troi"] == "dông"
    assert result["du_bao"][0]["kha_nang_mua_phan_tram"] == 60


def test_unknown_place_is_an_error():
    assert "error" in call(make_tools(places=False), "get_weather", location="xyz")


def test_clean_for_speech():
    text = "Giá **mua vào** tăng. ([sjc.com.vn](https://sjc.com.vn/?utm=x)) Xem [đây](https://a.vn) https://b.vn"
    assert clean_for_speech(text) == "Giá mua vào tăng.  Xem"


def test_every_weather_code_has_text():
    assert all(weather_text(code) for code in range(100))


def make_big_tools(limit=2, reply_text="Câu trả lời **dài**."):
    requests = []

    def handler(request):
        requests.append(request)
        parts = [{"text": "nghĩ", "thought": True}, {"text": reply_text}] if reply_text else []
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    config = {"search_model": "x", "devices": {}, "big_model": "gemini-3.8-flash", "big_model_daily_limit": limit}
    return Tools(config, {"GEMINI_API_KEY": "k"}, client), requests


def test_big_model_uses_search_and_cleans_text():
    tools, requests = make_big_tools()
    assert call(tools, "ask_big_model", question="Hỏi gì?") == {"result": "Câu trả lời dài."}
    assert "gemini-3.8-flash:generateContent" in str(requests[0].url)
    body = json.loads(requests[0].content)
    assert body["tools"] == [{"google_search": {}}]
    assert body["contents"][0]["parts"][0]["text"] == "Hỏi gì?"
    assert requests[0].headers["x-goog-api-key"] == "k" and "k" not in requests[0].url.query.decode()


def test_big_model_daily_limit():
    tools, requests = make_big_tools(limit=2)
    call(tools, "ask_big_model", question="a")
    call(tools, "ask_big_model", question="b")
    assert "error" in call(tools, "ask_big_model", question="c")
    assert len(requests) == 2
    tools.big_model_day = "01/01/2000"
    assert "result" in call(tools, "ask_big_model", question="d")


def test_big_model_empty_answer_is_an_error():
    tools, _ = make_big_tools(reply_text="")
    assert "error" in call(tools, "ask_big_model", question="a")


def test_big_model_is_hidden_without_a_key():
    plain = Tools({"search_model": "x", "devices": {}}, {}, None)
    assert "ask_big_model" not in [t["name"] for t in plain.definitions()]
    tools, _ = make_big_tools()
    assert "ask_big_model" in [t["name"] for t in tools.definitions()]
