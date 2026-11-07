"""Small PC service: opens YouTube, presses media keys, locks the PC and opens listed apps when the Pi asks.

All decisions live on the Pi. This only accepts a video id and fixed actions, never a URL or a command.
Apps must be listed in apps.json next to this file. Restart this program after editing that file.
It listens on the Tailscale address and uses the browser, speakers and volume of this PC.
Usage: python modules/jarvis-device/pc/agent/music_agent.py [--dry-run]
Needs MUSIC_AGENT_TOKEN in ~/.jarvis.env. Uses the standard library only.
"""
import argparse
import ctypes
import hmac
import json
import re
import subprocess
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8766
MAX_BODY = 4096
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
ENV_FILE = Path.home() / ".jarvis.env"
APPS_FILE = Path(__file__).with_name("apps.json")

VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 2
VOLUME_STEPS = 5


def press_key(code):
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)


def lock_pc():
    ctypes.windll.user32.LockWorkStation()


def run_app(command):
    subprocess.Popen(command)  # a fixed argument list from apps.json, no shell


class Player:
    def __init__(self, open_url=webbrowser.open, press=press_key, apps=None, run_app=run_app, lock=lock_pc):
        self.open_url = open_url
        self.press = press
        self.apps = {name.casefold(): command for name, command in (apps or {}).items()}
        self.run_app = run_app
        self.lock = lock
        self.playing = False

    def pc(self, action, app=None):
        if action == "lock":
            self.lock()
            return {"ok": True, "action": "lock"}
        if action == "open_app":
            command = self.apps.get(str(app or "").casefold().strip())
            if command is None:
                return {"error": "Ứng dụng không nằm trong danh sách cho phép.", "allowed": list(self.apps)}
            self.run_app(command)
            return {"ok": True, "app": app}
        return {"error": "Thao tác không được phép."}

    def open(self, video_id):
        if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
            return {"error": "Mã video không hợp lệ."}
        if self.playing:
            self.press(VK_MEDIA_PLAY_PAUSE)  # the browser cannot be told to close the previous tab
        self.open_url(f"https://www.youtube.com/watch?v={video_id}&autoplay=1")
        self.playing = True
        return {"ok": True}

    def control(self, action):
        if action in ("pause", "resume"):
            wanted = action == "resume"
            if self.playing != wanted:
                self.press(VK_MEDIA_PLAY_PAUSE)
                self.playing = wanted
            return {"ok": True, "action": action}
        if action in ("volume_up", "volume_down"):
            for _ in range(VOLUME_STEPS):
                self.press(VK_VOLUME_UP if action == "volume_up" else VK_VOLUME_DOWN)
            return {"ok": True, "action": action}
        return {"error": "Thao tác không được phép."}


def make_handler(player, token):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            given = self.headers.get("Authorization", "")
            return hmac.compare_digest(given.encode(), f"Bearer {token}".encode())

        def do_GET(self):
            if not self.authorized():
                return self.respond(401, {"error": "unauthorized"})
            return self.respond(200 if self.path == "/health" else 404, {"ok": self.path == "/health"})

        def do_POST(self):
            if not self.authorized():
                return self.respond(401, {"error": "unauthorized"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self.respond(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/open":
                    return self.respond(200, player.open(body.get("video_id")))
                if self.path == "/control":
                    return self.respond(200, player.control(body.get("action")))
                if self.path == "/pc":
                    return self.respond(200, player.pc(body.get("action"), body.get("app")))
                return self.respond(404, {"error": "not found"})
            except Exception as e:
                return self.respond(500, {"error": type(e).__name__})

        def log_message(self, format, *args):
            print(self.address_string(), format % args, flush=True)

    return Handler


class AgentServer(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows reuse lets a second copy bind silently and never get requests


def load_token():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("MUSIC_AGENT_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("MUSIC_AGENT_TOKEN is missing from ~/.jarvis.env")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="do not open the browser or press keys")
    args = parser.parse_args()
    host = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, check=True).stdout.split()[0]
    apps = json.loads(APPS_FILE.read_text(encoding="utf-8"))
    if args.dry_run:
        player = Player(open_url=lambda url: print("would open", url, flush=True),
                        press=lambda code: print("would press", hex(code), flush=True), apps=apps,
                        run_app=lambda command: print("would run", command, flush=True),
                        lock=lambda: print("would lock", flush=True))
    else:
        player = Player(apps=apps)
    server = AgentServer((host, PORT), make_handler(player, load_token()))
    print(f"Music agent on http://{host}:{PORT}. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
