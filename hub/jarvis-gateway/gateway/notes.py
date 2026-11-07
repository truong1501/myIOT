"""Spoken notes and aquarium journal entries, stored as a JSON file on the Pi."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from memory import SENSITIVE

KINDS = ("note", "aquarium")
MAX_ITEMS = 2000
MAX_CHARS = 500
MAX_RESULTS = 10
VIETNAM = timezone(timedelta(hours=7))


class NoteStore:
    def __init__(self, path, now=lambda: datetime.now(VIETNAM)):
        self.path = Path(path)
        self.now = now
        self.items = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, text, kind="note"):
        text = " ".join(str(text or "").split())
        if not text:
            return {"error": "Nội dung trống."}
        if kind not in KINDS:
            return {"error": "Loại ghi chú không hợp lệ."}
        if len(text) > MAX_CHARS:
            return {"error": f"Quá dài, hãy rút gọn dưới {MAX_CHARS} ký tự."}
        if SENSITIVE.search(text):
            return {"error": "Không lưu mật khẩu hoặc thông tin nhạy cảm."}
        if len(self.items) >= MAX_ITEMS:
            return {"error": "Đã đầy, hãy xoá bớt ghi chú cũ."}
        new_id = max((item["id"] for item in self.items), default=0) + 1
        self.items.append({"id": new_id, "kind": kind, "at": self.now().strftime("%Y-%m-%d %H:%M"), "text": text})
        self.save()
        return {"ok": True, "id": new_id}

    def search(self, query=None, kind=None):
        """Newest first; words must all appear, in any order."""
        words = str(query or "").casefold().split()
        found = [item for item in reversed(self.items)
                 if (not kind or item["kind"] == kind) and all(w in item["text"].casefold() for w in words)]
        return {"items": found[:MAX_RESULTS], "total": len(found)}

    def delete(self, item_id):
        remaining = [item for item in self.items if item["id"] != item_id]
        if len(remaining) == len(self.items):
            return {"error": "Không có ghi chú này."}
        self.items = remaining
        self.save()
        return {"ok": True}
