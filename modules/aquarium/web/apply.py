"""Restart requests for the hub services after a settings change.

This container has no Docker access. It drops data/apply/<service>.request; on the Pi a systemd --user path unit
(deploy/aquarium-web-apply.path) runs deploy/apply.sh, which recreates only that service (a whitelist) and writes
data/apply/<service>.result {"ok", "time", "message"} for the page.
"""
from __future__ import annotations

import json
import os
import time

SERVICES = {"jarvis": "Jarvis", "coreiot": "Cầu nối CoreIOT", "web": "Trang web này"}


class Apply:
    def __init__(self, directory: str):
        self.dir = directory

    def request(self, services) -> None:
        os.makedirs(self.dir, exist_ok=True)
        for s in dict.fromkeys(services):  # keep order, no duplicates
            if s not in SERVICES:
                raise ValueError(s)
            with open(os.path.join(self.dir, f"{s}.request"), "w", encoding="utf-8") as f:
                f.write(str(int(time.time())))

    def status(self) -> list[dict]:
        out = []
        for s, label in SERVICES.items():
            item = {"service": s, "label": label,
                    "pending": os.path.exists(os.path.join(self.dir, f"{s}.request"))}
            try:
                with open(os.path.join(self.dir, f"{s}.result"), encoding="utf-8") as f:
                    r = json.load(f)
                item.update(ok=bool(r.get("ok")), time=str(r.get("time", "")), message=str(r.get("message", ""))[:300])
            except (OSError, ValueError):
                pass
            out.append(item)
        return out
