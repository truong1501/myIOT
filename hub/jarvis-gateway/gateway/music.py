"""YouTube music logic on the Pi. The PC agent only opens a video id and presses media keys."""
import asyncio
import re

import httpx
import yt_dlp

MAX_QUERY = 200
RESULTS = 5
TIMEOUT = 10
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
ACTIONS = {"play", "pause", "resume", "next", "volume_up", "volume_down"}
OFFLINE = "Không kết nối được máy tính. Có thể máy đang tắt hoặc chưa chạy chương trình nhạc."


def search_youtube(query):
    """Metadata only; nothing is downloaded. The ytsearch prefix makes the query plain search words."""
    options = {"quiet": True, "no_warnings": True, "extract_flat": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(f"ytsearch{RESULTS}:{query}", download=False)
    return [{"id": e["id"], "title": e.get("title") or ""} for e in info.get("entries", [])
            if VIDEO_ID.fullmatch(e.get("id") or "")]


class Music:
    """Shared across sessions, so "next" still works after reconnecting."""

    def __init__(self, env, http, search=search_youtube):
        self.url = env["MUSIC_AGENT_URL"]
        self.headers = {"Authorization": f"Bearer {env['MUSIC_AGENT_TOKEN']}"}
        self.http = http
        self.search = search
        self.results = []
        self.position = 0

    async def pc(self, path, body):
        try:
            resp = await self.http.post(f"{self.url}{path}", json=body, headers=self.headers, timeout=TIMEOUT)
            resp.raise_for_status()
        except httpx.TransportError:
            return {"error": OFFLINE}
        return resp.json()

    async def open_current(self):
        video = self.results[self.position]
        result = await self.pc("/open", {"video_id": video["id"]})
        if "error" in result:
            return result
        return {"ok": True, "title": video["title"], "note": "Đã mở trong trình duyệt trên máy tính; có thể có quảng cáo."}

    async def play(self, query):
        query = " ".join(str(query or "").split())[:MAX_QUERY]
        if not query:
            return {"error": "Chưa có tên bài hát."}
        results = await asyncio.to_thread(self.search, query)
        if not results:
            return {"error": "Không tìm thấy trên YouTube."}
        self.results, self.position = results, 0
        return await self.open_current()

    async def next(self):
        if self.position + 1 >= len(self.results):
            return {"error": "Không còn kết quả tiếp theo."}
        self.position += 1
        return await self.open_current()

    async def control_pc(self, action, app=None):
        if action == "lock":
            return await self.pc("/pc", {"action": "lock"})
        if action == "open_app":
            return await self.pc("/pc", {"action": "open_app", "app": app})
        return {"error": "Thao tác không được phép."}

    async def control(self, action, query=None):
        if action not in ACTIONS:
            return {"error": "Thao tác không được phép."}
        if action == "play":
            return await self.play(query)
        if action == "next":
            return await self.next()
        return await self.pc("/control", {"action": action})
