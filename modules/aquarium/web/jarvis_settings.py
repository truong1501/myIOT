"""Jarvis settings from the page: prompt, provider/model/voice, the hand-written profile, memory and the learned profile.

Files of hub/jarvis-gateway on the Pi, mounted into this container:
  config/config.yaml        instructions, tone, profile, provider, gemini_model, gemini_voice, model, voice
                            (rewritten with ruamel.yaml so the comments and the rest of the file stay as they are)
  data/memory.json          [{"id", "text"}] the "remember" tool's notes
  data/learned_profile.md   what a bigger model learned after each conversation
The gateway reads them at start, so every save asks for a Jarvis restart.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import LiteralScalarString

PROVIDERS = {"gemini": "Gemini Live (Google)", "openai": "OpenAI Realtime"}
# Suggestions only (the page offers them in a list); any name of this shape is accepted.
GEMINI_VOICES = ["", "Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]
OPENAI_VOICES = ["marin", "cedar", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"]

_NAME = re.compile(r"^[A-Za-z0-9._:/-]{0,80}$")
TEXT_LIMITS = {"instructions": 8000, "profile": 4000, "tone": 300}
MEMORY_MAX_ITEMS, MEMORY_MAX_CHARS, LEARNED_MAX_CHARS = 50, 200, 3000
# Same rule as the gateway's memory.py: no secrets in what the model reads back every session.
SENSITIVE = re.compile(r"mật khẩu|password|passcode|api[ _-]?key|\btoken\b|\botp\b|số thẻ|\bcvv\b|\bcccd\b|căn cước",
                       re.IGNORECASE)


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096  # never re-wrap long prompt lines
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def _value(key: str, value: str):
    """instructions/profile as `key: |` blocks like the hand-written file; an empty voice as an empty value."""
    if key in ("instructions", "profile"):
        text = value.replace("\r\n", "\n").strip("\n")
        return LiteralScalarString(text + "\n") if text else ""
    if key == "gemini_voice" and not value:
        return None
    return value


class JarvisSettings:
    def __init__(self, config_path: str, data_dir: str):
        self.config_path = config_path
        self.memory_path = os.path.join(data_dir, "memory.json")
        self.learned_path = os.path.join(data_dir, "learned_profile.md")
        self._lock = threading.Lock()

    def available(self) -> bool:
        return os.path.exists(self.config_path)

    def _load_config(self):
        with open(self.config_path, encoding="utf-8") as f:
            return _yaml().load(f)

    def read(self) -> dict:
        cfg = self._load_config()

        def s(key):
            v = cfg.get(key)
            return "" if v is None else str(v)

        try:
            with open(self.memory_path, encoding="utf-8-sig") as f:
                memory = [str(i.get("text", "")) for i in json.load(f) if isinstance(i, dict)]
        except (OSError, ValueError):
            memory = []
        try:
            with open(self.learned_path, encoding="utf-8-sig") as f:
                learned = f.read()
        except OSError:
            learned = ""
        return {"provider": s("provider") or "openai", "gemini_model": s("gemini_model"),
                "gemini_voice": s("gemini_voice"), "model": s("model"), "voice": s("voice"), "tone": s("tone"),
                "instructions": s("instructions").rstrip("\n"), "profile": s("profile").rstrip("\n"),
                "memory": memory, "learned_profile": learned.rstrip("\n"),
                "choices": {"providers": PROVIDERS, "gemini_voices": GEMINI_VOICES, "openai_voices": OPENAI_VOICES}}

    @staticmethod
    def validate(b: dict) -> dict:
        """Only the keys present are changed. Raises ValueError with the page's text."""
        out = {}
        if "provider" in b:
            if b["provider"] not in PROVIDERS:
                raise ValueError("Chọn Gemini hoặc OpenAI")
            out["provider"] = b["provider"]
        for key in ("gemini_model", "gemini_voice", "model", "voice"):
            if key in b:
                v = str(b[key] or "").strip()
                if not _NAME.match(v):
                    raise ValueError(f"Tên model/giọng không hợp lệ: {v[:40]}")
                if key in ("gemini_model", "model") and not v:
                    raise ValueError("Tên model không được trống")
                out[key] = v
        for key, limit in TEXT_LIMITS.items():
            if key in b:
                v = str(b[key] or "").replace("\r\n", "\n")
                if len(v) > limit:
                    raise ValueError(f"{key} dài quá {limit} ký tự")
                if key == "tone" and "\n" in v:
                    raise ValueError("Giọng điệu chỉ một dòng")
                if key == "instructions" and not v.strip():
                    raise ValueError("Lời dặn (prompt) không được trống")
                out[key] = v
        if "memory" in b:
            items = b["memory"]
            if not isinstance(items, list):
                raise ValueError("Bộ nhớ phải là danh sách")
            clean = [" ".join(str(t).split()) for t in items]
            clean = [t for t in clean if t]
            if len(clean) > MEMORY_MAX_ITEMS:
                raise ValueError(f"Bộ nhớ tối đa {MEMORY_MAX_ITEMS} dòng")
            for t in clean:
                if len(t) > MEMORY_MAX_CHARS:
                    raise ValueError(f"Mỗi dòng bộ nhớ dưới {MEMORY_MAX_CHARS} ký tự: {t[:40]}…")
                if SENSITIVE.search(t):
                    raise ValueError(f"Không lưu mật khẩu hay thông tin nhạy cảm: {t[:40]}…")
            out["memory"] = clean
        if "learned_profile" in b:
            v = str(b["learned_profile"] or "").replace("\r\n", "\n").strip()
            if len(v) > LEARNED_MAX_CHARS:
                raise ValueError(f"Hồ sơ học được dài quá {LEARNED_MAX_CHARS} ký tự")
            if SENSITIVE.search(v):
                raise ValueError("Không lưu mật khẩu hay thông tin nhạy cảm trong hồ sơ học được")
            out["learned_profile"] = v
        return out

    def save(self, b: dict) -> bool:
        """Writes what changed; True if anything did (then Jarvis must restart)."""
        changes = self.validate(b)
        if not changes:
            return False
        with self._lock:
            cfg_keys = [k for k in changes if k not in ("memory", "learned_profile")]
            if cfg_keys:
                cfg = self._load_config()
                for k in cfg_keys:
                    cfg[k] = _value(k, changes[k])
                buf = io.StringIO()
                _yaml().dump(cfg, buf)
                shutil.copyfile(self.config_path, self.config_path + ".bak-web")  # one step back
                self._write(self.config_path, buf.getvalue())
            if "memory" in changes:
                items = [{"id": i + 1, "text": t} for i, t in enumerate(changes["memory"])]
                self._write(self.memory_path, json.dumps(items, ensure_ascii=False, indent=2))
            if "learned_profile" in changes:
                text = changes["learned_profile"]
                if os.path.exists(self.learned_path):
                    shutil.copyfile(self.learned_path, self.learned_path[:-3] + ".bak")  # like the gateway does
                self._write(self.learned_path, text + "\n" if text else "")
        return True

    @staticmethod
    def _write(path: str, text: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:  # LF, as on the Pi
            f.write(text)
        os.replace(tmp, path)
