"""Microsoft To Do through Microsoft Graph, using only the Tasks.ReadWrite permission.

Needs MS_TODO_CLIENT_ID in .env. Sign in once on the Pi, then restart the gateway:
    docker compose run --rm -it gateway python gateway/ms_todo.py login
The sign-in is kept in data/ms_todo.json, readable only by the gateway user.
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

AUTH_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0"  # personal accounts, as the app is registered
GRAPH_URL = "https://graph.microsoft.com/v1.0/me/todo/lists"
SCOPE = "Tasks.ReadWrite offline_access"
GRANT_DEVICE = "urn:ietf:params:oauth:grant-type:device_code"
GRAPH_TIME_ZONE = "SE Asia Standard Time"
VIETNAM = timezone(timedelta(hours=7))
MAX_TASKS = 100
EXPIRY_MARGIN = 60


def save_tokens(path, tokens):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"refresh_token": tokens["refresh_token"]}, f)
    os.replace(tmp, path)


def graph_time(value):
    return {"dateTime": value.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": GRAPH_TIME_ZONE}


def parse_due(due):
    """Graph answers in UTC unless told otherwise, so a due date can look like the evening before."""
    if not due:
        return None
    zone = timezone.utc if due.get("timeZone") == "UTC" else VIETNAM
    return datetime.fromisoformat(due["dateTime"][:19]).replace(tzinfo=zone).astimezone(VIETNAM)


class MsTodo:
    def __init__(self, client_id, path, http, clock=time.monotonic):
        self.client_id = client_id
        self.path = Path(path)
        self.http = http
        self.clock = clock
        self.lock = asyncio.Lock()  # sessions share one sign-in, and each refresh replaces the refresh token
        self.access_token = None
        self.expires_at = 0
        self.list_id = None

    @classmethod
    def from_env(cls, env, path, http):
        """None until both the client id and a finished sign-in exist."""
        if env.get("MS_TODO_CLIENT_ID") and Path(path).exists():
            return cls(env["MS_TODO_CLIENT_ID"], path, http)
        return None

    async def token(self):
        async with self.lock:
            if self.access_token and self.clock() < self.expires_at:
                return self.access_token
            refresh = json.loads(self.path.read_text(encoding="utf-8"))["refresh_token"]
            resp = await self.http.post(f"{AUTH_URL}/token", data={
                "client_id": self.client_id, "grant_type": "refresh_token", "refresh_token": refresh, "scope": SCOPE})
            if resp.status_code >= 400:
                raise RuntimeError("Cần đăng nhập lại Microsoft To Do.")
            tokens = resp.json()
            save_tokens(self.path, {"refresh_token": tokens.get("refresh_token", refresh)})
            self.access_token = tokens["access_token"]
            self.expires_at = self.clock() + tokens["expires_in"] - EXPIRY_MARGIN
            return self.access_token

    async def request(self, method, url, **kwargs):
        headers = {"Authorization": f"Bearer {await self.token()}"}
        resp = await self.http.request(method, url, headers=headers, **kwargs)
        resp.raise_for_status()
        return resp.json()

    async def default_list(self):
        if self.list_id is None:
            lists = (await self.request("GET", GRAPH_URL))["value"]
            self.list_id = next(item["id"] for item in lists if item.get("wellknownListName") == "defaultList")
        return f"{GRAPH_URL}/{self.list_id}/tasks"

    async def items(self):
        """Open tasks, soonest deadline first, with tasks that have no deadline last."""
        data = await self.request("GET", await self.default_list(),
                                  params={"$filter": "status ne 'completed'", "$top": MAX_TASKS})
        tasks = [{"uid": t["id"], "summary": t["title"], "due": parse_due(t.get("dueDateTime"))} for t in data["value"]]
        tasks.sort(key=lambda t: (t["due"] is None, t["due"] or datetime.min.replace(tzinfo=VIETNAM)))
        return tasks

    async def add(self, title, due=None, reminder=None):
        body = {"title": title}
        if due:
            body["dueDateTime"] = graph_time(due)
        if reminder:
            body |= {"isReminderOn": True, "reminderDateTime": graph_time(reminder)}
        return await self.request("POST", await self.default_list(), json=body)

    async def reschedule(self, uid, due, reminder=None):
        body = {"dueDateTime": graph_time(due), "isReminderOn": bool(reminder)}  # the old reminder must not still ring
        if reminder:
            body["reminderDateTime"] = graph_time(reminder)
        return await self.request("PATCH", f"{await self.default_list()}/{uid}", json=body)

    async def done(self, uid):
        return await self.request("PATCH", f"{await self.default_list()}/{uid}", json={"status": "completed"})


def login(client_id, path):
    """Prints a code for the user to enter in their own browser; this program never sees the password."""
    start = httpx.post(f"{AUTH_URL}/devicecode", data={"client_id": client_id, "scope": SCOPE}, timeout=30)
    start.raise_for_status()
    device = start.json()
    print(f"Mở {device['verification_uri']} và nhập mã: {device['user_code']}", flush=True)
    deadline = time.monotonic() + device["expires_in"]
    interval = device.get("interval", 5)
    while time.monotonic() < deadline:
        time.sleep(interval)
        resp = httpx.post(f"{AUTH_URL}/token", timeout=30, data={
            "client_id": client_id, "grant_type": GRANT_DEVICE, "device_code": device["device_code"]})
        data = resp.json()
        if resp.status_code == 200:
            save_tokens(path, data)
            print("Đăng nhập xong. Hãy khởi động lại gateway.")
            return
        if data.get("error") == "slow_down":
            interval += 5
        elif data.get("error") != "authorization_pending":
            raise SystemExit(f"Đăng nhập thất bại: {data.get('error')}")
    raise SystemExit("Mã đã hết hạn, hãy chạy lại.")


if __name__ == "__main__":
    if sys.argv[1:] != ["login"]:
        raise SystemExit("Usage: python gateway/ms_todo.py login")
    login(os.environ["MS_TODO_CLIENT_ID"],
          Path(os.environ.get("GATEWAY_MEMORY", "data/memory.json")).with_name("ms_todo.json"))
