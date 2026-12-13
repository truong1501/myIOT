"""API keys and tokens of the hub services, shown masked and replaced from the page.

Each value lives in one or more KEY=value lines of the services' .env files on the Pi (bind-mounted into this
container one by one, so they are rewritten in place, never renamed). A value never leaves the server: the page
only gets "••••" plus its last 4 characters.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
from dataclasses import dataclass

log = logging.getLogger("secrets")

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# Tokens and API keys only: no spaces, quotes, '#' or '$' (docker compose reads .env with interpolation).
_VALUE = re.compile(r"^[A-Za-z0-9._~+/=:-]{8,4096}$")


@dataclass(frozen=True)
class Field:
    id: str
    label: str
    hint: str        # what it is for and where to get it, in plain Vietnamese
    key: str         # variable name in the .env files
    files: tuple     # service ids whose .env holds it (see SecretStore.paths)
    restart: tuple   # services to restart after a change


FIELDS = (
    Field("gemini", "Khoá API Gemini",
          "Jarvis dùng để nói chuyện (Gemini Live) và hỏi model lớn. Lấy ở aistudio.google.com → Get API key.",
          "GEMINI_API_KEY", ("jarvis",), ("jarvis",)),
    Field("openai", "Khoá API OpenAI",
          "Dùng khi Jarvis chạy OpenAI Realtime, và cho tìm kiếm web. Lấy ở platform.openai.com → API keys.",
          "OPENAI_API_KEY", ("jarvis",), ("jarvis",)),
    Field("ha", "Token Home Assistant",
          "Cho Jarvis, trang này và cầu nối CoreIOT bật/tắt ổ cắm qua Home Assistant. Lấy trong Home Assistant: "
          "bấm tên bạn (góc dưới trái) → Bảo mật → Long-lived access tokens → Tạo token.",
          "HA_TOKEN", ("jarvis", "coreiot", "web"), ("jarvis", "coreiot", "web")),
    Field("coreiot", "Token gateway CoreIOT",
          "Cầu nối dùng để gửi dữ liệu hồ cá lên CoreIOT. Lấy ở app.coreiot.io → Gateway → myIOT gateway → "
          "Sao chép access token.",
          "COREIOT_TOKEN", ("coreiot",), ("coreiot",)),
    Field("aquanode", "Token thiết bị AquaNode",
          "AI trên Pi gửi dự đoán nhiệt độ, cầu nối tải gói cập nhật (OTA). Lấy ở CoreIOT → Thiết bị → "
          "AquaNode tank_01 → Sao chép access token.",
          "AQUANODE_ACCESS_TOKEN", ("coreiot", "aqua_ai"), ("coreiot",)),
)
BY_ID = {f.id: f for f in FIELDS}


def mask(value: str) -> str:
    if not value:
        return ""
    return "••••" + (value[-4:] if len(value) >= 12 else "")


def parse_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = _LINE.match(line)
        if m and not line.lstrip().startswith("#"):
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def replace_in_env(text: str, key: str, value: str) -> str:
    """Every KEY= line gets the new value (comments and other lines kept); appended if missing."""
    lines, found = text.splitlines(), False
    for i, line in enumerate(lines):
        m = _LINE.match(line)
        if m and m.group(1) == key and not line.lstrip().startswith("#"):
            lines[i] = f"{key}={value}"
            found = True
    if not found:
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


class SecretStore:
    def __init__(self, paths: dict[str, str], backup_dir: str):
        self.paths = paths            # service id -> .env path ("" = not mounted)
        self.backup_dir = backup_dir
        self._lock = threading.Lock()

    def _read(self, service: str) -> dict[str, str] | None:
        path = self.paths.get(service)
        if not path:
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return parse_env(f.read())
        except OSError:
            return None

    def list(self) -> list[dict]:
        out = []
        for f in FIELDS:
            values = [env.get(f.key, "") for env in (self._read(s) for s in f.files) if env is not None]
            missing = len(values) < len(f.files)
            current = next((v for v in values if v), "")
            out.append({"id": f.id, "label": f.label, "hint": f.hint, "masked": mask(current), "set": bool(current),
                        "differs": len({v for v in values if v}) > 1, "missing_file": missing})
        return out

    def replace(self, field_id: str, value: str) -> list[str]:
        """Writes the new value into every .env that holds it. Returns the services to restart."""
        f = BY_ID.get(field_id)
        if not f:
            raise ValueError("Không có mục này")
        value = (value or "").strip()
        if not _VALUE.match(value):
            raise ValueError("Giá trị không hợp lệ: dán đúng token (ít nhất 8 ký tự, không có dấu cách)")
        with self._lock:
            targets = [(s, self.paths.get(s)) for s in f.files]
            missing = [s for s, p in targets if not p or not os.path.exists(p)]
            if missing:
                raise ValueError("Không thấy file cấu hình của: " + ", ".join(missing))
            os.makedirs(self.backup_dir, mode=0o700, exist_ok=True)
            for service, path in targets:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                backup = os.path.join(self.backup_dir, f"{service}.env.bak")  # one step back, same secrecy as .env
                shutil.copyfile(path, backup)
                os.chmod(backup, 0o600)
                new = replace_in_env(text, f.key, value)
                with open(path, "r+", encoding="utf-8", newline="") as fh:  # in place: a bind-mounted file cannot be renamed
                    fh.write(new)
                    fh.truncate()
                log.info("%s changed in %s", f.key, service)
        return list(f.restart)
