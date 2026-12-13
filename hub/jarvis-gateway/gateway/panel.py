"""Device panel on /panel: reads and switches devices over the device WebSocket, with no billed model session.

Client -> gateway, JSON text: {"type": "get"}, {"type": "today"}, {"type": "set", "entity_id": "...", "action": "on|off"},
{"type": "presence"}, {"type": "away"}; the last two get no answer.
Gateway -> client, JSON text: {"type": "panel", ...}, {"type": "today", ...}, {"type": "set_result", ...}
"""
import asyncio
import json
import logging
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

import websockets

from tools import VIETNAM

log = logging.getLogger("gateway")

TEMP_PATH = "/sys/class/thermal/thermal_zone0/temp"
LOAD_PATH = "/proc/loadavg"
MEMINFO_PATH = "/proc/meminfo"
MAX_TODAY = 5
LEVEL_REFRESH = timedelta(hours=1)


def read_value(path, parse):
    """These files only exist on Linux, and a panel with a blank gauge is better than one with an error."""
    try:
        return parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        return None


def parse_ram_used(text):
    fields = {parts[0]: parts[1] for parts in map(str.split, text.splitlines()) if len(parts) > 1}
    total = int(fields["MemTotal:"])
    return round((total - int(fields["MemAvailable:"])) / total * 100, 1)


def system_values():
    return {
        "cpu_temp_c": read_value(TEMP_PATH, lambda text: round(int(text) / 1000, 1)),
        "load": read_value(LOAD_PATH, lambda text: float(text.split()[0])),
        "ram_used_pct": read_value(MEMINFO_PATH, parse_ram_used),
    }


class DailyLevel:
    """How much the water level changed from yesterday to today, in cm; None until both days have readings.

    The ultrasonic sensor measures down to the water, so a longer distance is a lower level.
    Home Assistant's history is only read once an hour: the answer hardly moves within a day.
    """

    def __init__(self, entity, now=lambda: datetime.now(VIETNAM)):
        self.entity = entity
        self.now = now
        self.value = None
        self.read_at = None

    async def delta(self, tools):
        if not self.entity:
            return None
        current = self.now()
        if self.read_at and current - self.read_at < LEVEL_REFRESH:
            return self.value
        self.read_at = current
        today = current.date()
        yesterday = today - timedelta(days=1)
        start = datetime(yesterday.year, yesterday.month, yesterday.day, tzinfo=VIETNAM)
        try:
            resp = await tools.http.get(
                f"{tools.env['HA_URL']}/api/history/period/{start.isoformat()}", headers=tools.ha_headers(),
                params={"filter_entity_id": self.entity, "end_time": current.isoformat(),
                        "minimal_response": "", "no_attributes": ""})
            resp.raise_for_status()
            rows = resp.json()
            before, after = (median_on_day(rows[0] if rows else [], day) for day in (yesterday, today))
            self.value = round(before - after, 1) if before is not None and after is not None else None
        except Exception as e:  # noqa: BLE001 - a blank figure is better than losing the whole panel
            log.warning("water level history failed: %s", type(e).__name__)
            self.value = None
        return self.value


def median_on_day(rows, day):
    """Median, as one bad echo of 236 cm once moved a day's mean by 5 cm. Skips "unavailable" and the like."""
    values = []
    for row in rows:
        try:
            changed = datetime.fromisoformat(row["last_changed"].replace("Z", "+00:00")).astimezone(VIETNAM)
            if changed.date() == day:
                values.append(float(row["state"]))
        except (KeyError, ValueError, TypeError, AttributeError):  # a null state or timestamp is skipped too
            continue
    return statistics.median(values) if values else None


def on_off(device, state):
    """A number with on_value (a pump duty) reads as on above 0, so the screen can show it as a toggle."""
    if "on_value" not in device or state in (None, "unavailable", "unknown"):
        return state
    try:
        return "on" if float(state) > 0 else "off"
    except ValueError:
        return state


def shown_state(device, state):
    """A stepped number is sent as the screen writes it ("60" not "60.0", "26.5"), so a press and the answer match."""
    if "step" in device and "on_value" not in device:
        try:
            value = round(float(state), 1)
        except (TypeError, ValueError):
            return state
        return str(int(value)) if value == int(value) else f"{value:.1f}"
    return on_off(device, state)


async def panel_state(tools, level=None):
    # panel: false keeps a device off the aquarium page, control: true puts it on the control page;
    # a device on neither is voice only.
    shown = {entity: device for entity, device in tools.devices.items()
             if device.get("panel", True) or device.get("control")}
    states = await asyncio.gather(*(tools.get_device_state(e) for e in shown), return_exceptions=True)
    devices = []
    for (entity_id, device), state in zip(shown.items(), states):
        failed = isinstance(state, BaseException)
        item = {"entity_id": entity_id, "name": tools.device_name(entity_id),  # after the read: HA's name is known
                "state": "unavailable" if failed else shown_state(device, state.get("state", "unavailable")),
                "unit": None if failed else state.get("unit"),
                "readonly": bool(device.get("readonly")), "critical": bool(device.get("critical")),
                "role": device.get("role")}
        # Only sent when set, so an older device firmware sees the same list as before.
        if not device.get("panel", True):
            item["panel"] = False
        if device.get("control"):
            item["control"] = True
        if device.get("confirm_on"):
            item["confirm_on"] = True
        if "turns_off" in device:
            item["momentary"] = True
        if "step" in device:
            # A number the screen steps up and down: the fan duty.
            item["stepper"] = {"min": device.get("min", 0), "max": device.get("max", 100), "step": device["step"]}
        if device.get("options"):
            # A select: the screen steps through these, in order, and shows the name of the current one.
            item["options"] = [{"value": value, "name": name} for value, name in device["options"].items()]
        devices.append(item)
    # epoch: the Pi's clock (kept by NTP), which the device uses while its own NTP has not synced.
    return {"type": "panel", "devices": devices, "system": system_values(), "epoch": int(time.time()),
            "level_delta_cm": await level.delta(tools) if level else None}


def vietnam_today():
    return datetime.now(VIETNAM).date()


async def today_list(tools):
    try:
        day = vietnam_today()
        # A due value is an aware datetime or None; the Home Assistant list always has None.
        dated = [(task["summary"], task["due"].astimezone(VIETNAM).date()) for task in await tools.todo_items()
                 if task.get("due")]
        items = [{"title": title, "overdue": due < day} for title, due in dated if due <= day]
    except Exception as e:
        log.warning("panel to-do list failed: %s", type(e).__name__)
        return {"type": "today", "ok": False}
    items.sort(key=lambda item: not item["overdue"])  # stable, so each group keeps its order
    return {"type": "today", "ok": True, "items": items[:MAX_TODAY], "more": max(0, len(items) - MAX_TODAY)}


async def set_device(tools, message):
    entity_id = message.get("entity_id")
    reply = {"type": "set_result", "entity_id": entity_id}
    # Each set is a turn, so control_device's two-step needs the same set twice in a row.
    tools.new_turn()
    try:
        result = await tools.control_device(entity_id, message.get("action"))
    except Exception as e:
        return {**reply, "error": f"{type(e).__name__}: {e}"}
    for key in ("needs_confirmation", "error"):
        if key in result:
            return {**reply, key: result[key]}
    return {**reply, "ok": True}


class PresenceLight:
    """Turns a light on when someone arrives within set hours, and off when they have left.

    It acts once per stay: a light the person switched off by hand stays off until they have been away.
    A light that was already on, or turned on by hand, is not theirs to turn off.
    Config: presence_light: {entity: switch.x, start: "17:00", end: "24:00"}
    """

    def __init__(self, settings, now=lambda: datetime.now(VIETNAM)):
        self.settings = settings or {}
        self.now = now
        self.handled = False
        self.turned_on = False

    def in_hours(self):
        def minutes(text):
            hours, mins = text.split(":")
            return int(hours) * 60 + int(mins)

        current = self.now()
        current = current.hour * 60 + current.minute
        start, end = minutes(self.settings["start"]), minutes(self.settings["end"])
        return start <= current < end if start <= end else current >= start or current < end

    async def arrived(self, tools):
        if not self.settings or self.handled or not self.in_hours():
            return
        self.handled = True
        entity = self.settings["entity"]
        if (await tools.get_device_state(entity)).get("state") == "off":
            result = await tools.control_device(entity, "on")
            self.turned_on = bool(result.get("ok"))
            log.info("presence light on: %s", self.turned_on)

    async def left(self, tools):
        self.handled = False
        if self.turned_on:
            self.turned_on = False
            await tools.control_device(self.settings["entity"], "off")
            log.info("presence light off")


def parse_message(raw):
    if isinstance(raw, bytes):
        return None
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


async def answer(tools, message, presence=None, level=None):
    kind = message.get("type")
    if presence and kind in ("presence", "away"):
        try:
            await (presence.arrived(tools) if kind == "presence" else presence.left(tools))
        except Exception as e:  # noqa: BLE001 - a light that fails must not drop the panel
            log.warning("presence light failed: %s", type(e).__name__)
        return None
    if kind == "get":
        return await panel_state(tools, level)
    if kind == "today":
        return await today_list(tools)
    if kind == "set":
        return await set_device(tools, message)
    return None


async def panel_session(client, tools, presence=None, level=None):
    peer = getattr(client, "remote_address", None)
    log.info("panel open from %s", peer)
    try:
        async for raw in client:
            message = parse_message(raw)
            reply = await answer(tools, message, presence, level) if message else None
            if reply:
                await client.send(json.dumps(reply, ensure_ascii=False))
    except websockets.ConnectionClosed:
        pass
    finally:
        # Why the link dropped (e.g. 1011 "keepalive ping timeout") is the first thing to check when the device
        # shows the gateway as lost.
        log.info("panel closed from %s: code=%s reason=%r", peer, getattr(client, "close_code", None),
                 getattr(client, "close_reason", None))
