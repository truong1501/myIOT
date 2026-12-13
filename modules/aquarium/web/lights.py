"""On/off schedule for lights and sockets through Home Assistant (pure logic, unit-tested) and the scheduler loop."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime
from typing import Callable

log = logging.getLogger("lights")

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_ENTITY = re.compile(r"^(light|switch)\.[a-z0-9_]+$")


def parse_hhmm(value: str) -> int:
    m = _HHMM.match(value or "")
    if not m:
        raise ValueError(f"giờ không hợp lệ: {value!r} (dạng HH:MM)")
    return int(m.group(1)) * 60 + int(m.group(2))


def desired_on(now_min: int, on_min: int, off_min: int) -> bool:
    """True when `now` is inside [on, off). Handles windows that cross midnight."""
    if on_min < off_min:
        return on_min <= now_min < off_min
    return now_min >= on_min or now_min < off_min


def validate_entry(raw: dict) -> dict:
    entity = str(raw.get("entity_id", "")).strip()
    if not _ENTITY.match(entity):
        raise ValueError("entity_id phải có dạng light.xxx hoặc switch.xxx")
    on, off = str(raw.get("on", "")), str(raw.get("off", ""))
    if parse_hhmm(on) == parse_hhmm(off):
        raise ValueError("giờ bật và giờ tắt phải khác nhau")
    return {
        "entity_id": entity,
        "name": str(raw.get("name", "")).strip()[:40] or entity,
        "on": on,
        "off": off,
        "enabled": bool(raw.get("enabled", True)),
    }


def validate_schedule(raw) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 10:
        raise ValueError("lịch phải là danh sách tối đa 10 mục")
    entries = [validate_entry(e) for e in raw]
    ids = [e["entity_id"] for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("mỗi thiết bị chỉ có một lịch")
    return entries


class LightScheduler:
    """Edge-triggered: switches a light only when the schedule window changes,
    so a manual on/off in Home Assistant holds until the next scheduled edge.
    After start-up (or a schedule edit) the current window is applied once."""

    def __init__(self, path: str, switch: Callable[[str, bool], None], now: Callable[[], datetime]):
        self._path = path
        self._switch = switch
        self._now = now
        self._lock = threading.Lock()
        self._applied: dict[str, bool] = {}
        self.events: list[dict] = []
        self.entries: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            with open(self._path, encoding="utf-8") as f:
                return validate_schedule(json.load(f))
        except FileNotFoundError:
            return []
        except (ValueError, json.JSONDecodeError) as e:
            log.error("ignoring invalid %s: %s", self._path, e)
            return []

    def replace(self, raw) -> list[dict]:
        entries = validate_schedule(raw)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path)
        with self._lock:
            self.entries = entries
            self._applied.clear()  # apply the new windows right away
        return entries

    def _record(self, entity: str, on: bool, source: str, error: str | None = None):
        self.events.insert(0, {"time": self._now().strftime("%Y-%m-%d %H:%M"), "entity_id": entity,
                               "on": on, "source": source, "error": error})
        del self.events[20:]

    def set_now(self, entity: str, on: bool) -> None:
        try:
            self._switch(entity, on)
            self._record(entity, on, "tay")
        except Exception as e:  # surfaced to the caller and the event log
            self._record(entity, on, "tay", str(e))
            raise

    def tick(self) -> None:
        now = self._now()
        now_min = now.hour * 60 + now.minute
        with self._lock:
            entries = list(self.entries)
        for e in entries:
            if not e["enabled"]:
                continue
            want = desired_on(now_min, parse_hhmm(e["on"]), parse_hhmm(e["off"]))
            if self._applied.get(e["entity_id"]) == want:
                continue
            try:
                self._switch(e["entity_id"], want)
                self._applied[e["entity_id"]] = want
                self._record(e["entity_id"], want, "lịch")
                log.info("%s -> %s", e["entity_id"], "on" if want else "off")
            except Exception as ex:  # retried next tick
                self._record(e["entity_id"], want, "lịch", str(ex))
                log.warning("switch %s failed: %s", e["entity_id"], ex)

    def run_forever(self, stop: threading.Event, period_s: float = 20.0) -> None:
        while not stop.is_set():
            self.tick()
            stop.wait(period_s)
