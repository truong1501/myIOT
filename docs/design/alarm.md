# Design: voice alarm (Round 2)

Status: **design approved**: the device owns the alarms. Not implemented yet.

## Problem with today's timers

`set_timer` (`hub/jarvis-gateway/gateway/tools.py`) is an `asyncio` task **inside the model session**. That causes four problems:

- **Closing the session cancels every timer.** The device warns before it closes while a timer is active (`onSingleClick`, `main.cpp`), so the session stays open and keeps costing money.
- **Restarts lose them.** Restarting the gateway or the Pi drops every timer.
- **Relative times only.** Timers last at most 24 h. There is no "7:00 tomorrow" and no "weekdays".
- **Some clients can't use them.** The PC client and Xiaozhi get no timers at all (`announce is None`).

## Decision: device-only alarms

The Jarvis device stores the alarms and rings them itself. The gateway only forwards commands.

```
user: "Đặt báo thức 6 giờ 30 sáng thứ hai đến thứ sáu"
model ── manage_alarm{action:add, time:"06:30", days:[1..5], label} ──► gateway
gateway ── JSON {"type":"alarm", "op":"add", ...} over the session socket ──► device
device: validate → save NVS → reply {"type":"alarm_result", ok, alarms:[...]} ──► gateway ──► model speaks
```

### Device side (`modules/jarvis-device/firmware`)

- **Storage:**
  - NVS namespace `alarms`, a fixed array of at most 10 entries.
  - Each entry is `{id, hh, mm, days_mask (bit0=Mon), once_date?, label[48], enabled}`.
  - Write NVS only when the list changes.
- **Clock:**
  - `configTzTime("ICT-7", "pool.ntp.org")` already runs. ICT has no DST, so there is no DST edge case.
  - Until the first NTP sync (`time(nullptr) < 2024-01-01`), alarms are **held**.
  - After the sync, an alarm that came due less than 10 min ago **rings late**. Older ones are skipped, and a one-shot alarm is cleared.
- **Scheduler:** a pure function `next_fire(alarms, now) -> (index, epoch)` in a header, so it can be tested on the host. `loop()` checks it once a second.
- **Ringing:**
  - Wake the screen out of `SLEEP` and show the label.
  - Play a tone generated into `speakerRing` (no file needed), with volume ramping up over 30 s.
  - Stop it with a touch or a button click.
  - Snooze with a double click: 9 min, at most 3 times.
  - If nobody responds, stop ringing after 5 min.
- **Spoken alarm:**
  - If the gateway is reachable, open a short session with a text prompt like "Báo thức <label>…".
  - Jarvis says it once, optionally adding weather and today's list from `morning_brief`, then the session closes itself.
  - Without the gateway, the device only plays the tone.
- **Protocol:**
  - New JSON on the `/` session socket: device ← `{"type":"alarm","op":"add|delete|toggle|list", ...}`, device → `{"type":"alarm_result","ok":bool,"error"?,"alarms":[...]}`.
  - The panel socket could also carry `alarm` messages, so the alarm editor page in Round 3 can share the code.

### Gateway side

- **Tool:** a `manage_alarm` tool with the actions `add`, `list`, `delete`, `toggle`.
  - It takes the time in `HH:MM` plus a `days` list, or a `date`. The **model** turns "6 giờ rưỡi sáng mai" into that form; the tool validates it.
- **Forwarding:** the handler sends the message to the device, then waits up to 3 s for `alarm_result`.
- **Unsupported clients:** if the client can't take alarms, the tool returns "Thiết bị này không đặt được báo thức." This covers the PC client and Xiaozhi; the device announces support in its first message.
- **Prompt:** the system prompt says "báo thức" means `manage_alarm`, and "hẹn giờ N phút" keeps `set_timer`.

## Hard parts and risks

| Risk | Mitigation |
| --- | --- |
| No time before NTP sync | hold alarms; catch up within 10 min |
| Device offline → model can't list or edit alarms | accepted trade-off of the device-only choice; the tool says the device is unreachable |
| Speaker volume and amp clipping | pick the tone amplitude by testing; ramp it up |
| Screen in `SLEEP` | ringing forces `WORKING` and turns the backlight on |
| Audio tasks are busy during a session | ring only when no session is active; if a session is running, the model announces the alarm |
| Flash wear | NVS is written only when the list changes |

## Tests

- **Host C++:** `next_fire` covering repeat days, one-shot alarms, the end of a day, the catch-up window, disabled entries, and 10 alarms.
- **pytest:** `manage_alarm` validation, the forward and reply flow against a fake device socket, the timeout, and unsupported clients.
- **On hardware:** set an alarm 2 minutes ahead, power-cycle the board, check that it still rings, then check snooze and stop.
