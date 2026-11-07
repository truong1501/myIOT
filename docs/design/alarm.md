# Alarm (set by voice, rings with a beep)

Status: **implemented in Round 2** (2026-11-07). The device owns the alarms. When an alarm goes off, the device plays a classic beep-beep tone. Jarvis does not speak.

## Why not `set_timer`

`set_timer` (`hub/jarvis-gateway/gateway/tools.py`) is an `asyncio` task **inside the model session**, which causes four problems:

- **Closing the session cancels it.** The device warns before it closes while a timer is active, so the session stays open and keeps costing money.
- **A restart loses it.** Restarting the gateway or the Pi drops every timer.
- **Relative times only.** Timers last at most 24 h.
- **Some clients can't use it.** The PC client and Xiaozhi get no timers at all.

`set_timer` stays for "remind me in N minutes". Alarms at a clock time use `manage_alarm`.

## How it works

```
user: "Đặt báo thức 6 giờ 30 thứ hai đến thứ sáu"
model ── manage_alarm{action:add, time:"06:30", days:[1,2,3,4,5], label} ──► gateway (validates)
gateway ── {"type":"alarm","op":"add","hh":6,"mm":30,"days":31,"date":0,"label":"…"} ──► device
device: alarm_add → NVS → {"type":"alarm_result","ok":true,"id":1,"alarms":[…]} ──► gateway ──► model reads it back
```

### Device (`modules/jarvis-device/firmware`)

| Part | File | What it does |
| --- | --- | --- |
| Logic, host-tested | `include/alarm_schedule.h` | Alarm list (max 10): `days` bit0 = Monday, or a one-shot `date` (yyyymmdd). Also the `alarm_due` check, the beep pattern, the volume ramp, and the `Ringer` state machine (ringing, snoozed, off) |
| Glue | `src/alarm.cpp` | NVS namespace `alarms`. Checks once a second against the NTP clock (ICT, so no DST). Renders the tone and handles gateway commands |
| Integration | `src/main.cpp` | `pollAlarm()` in `loop()`. Touch and button handling, the screen overlay, and the `X-Jarvis-Features: alarm` header |
| Screen | `src/screens.cpp` `drawAlarmOverlay`, `drawAlarms` | A large "BÁO THỨC" box while ringing, a small bar while snoozed. The clock screen shows a right-hand column of alarms (`06:30 weekday`, `09:00 weekend`, `06:00 daily`, `15:00 today`, `07:00 10/11` for other one-shot days; disabled ones in grey), with tasks in the wider left column |

**Ringing:**

- **Tone:** a 2 kHz square wave. Each cycle (1.3 s) has 4 beeps of 100 ms on and 100 ms off, then 500 ms of silence.
- **Volume:** rises from about 18 % to 100 % over 30 s.
- **No network needed:** it rings whether or not the gateway is up.
- **Interrupts a session:** if a voice session is open, it is closed first so the beeps own the speaker.

**Controls:**

| While | Action | Result |
| --- | --- | --- |
| Ringing | touch the screen, or click the button | stop |
| Ringing | double-click | snooze 9 min, at most 3 times |
| Ringing | nobody reacts for 5 min | stops by itself |
| Snoozed | click | cancel the snooze |

**Rules:**

- **One-shot alarms** are deleted once they ring. **Repeating alarms** stay.
- **Clock not synced:** until NTP sets the clock, nothing rings.
- **Catch-up:** right after the clock syncs (boot or Wi-Fi back), an alarm that came due in the last 10 minutes still rings.
- **Testing:** the serial command `ring` plays the tone immediately.

### Gateway (`hub/jarvis-gateway`)

- **`gateway/device_link.py`:** reads `X-Jarvis-Features` from the WebSocket handshake. `DeviceLink.request()` sends one JSON message and waits up to 3 s for `alarm_result`. Both bridges pass `alarm_result` messages to it.
- **`manage_alarm` tool** (`tools.py`):
  - Actions: `add` (`time` HH:MM, plus `days` 1–7 or `date` YYYY-MM-DD, plus `label`), `list`, `delete` (`id`), `toggle` (`id`, `enabled`).
  - With neither `days` nor `date`, the alarm is set for the next occurrence of that time.
  - Validation runs before anything is sent. Labels are trimmed to 47 UTF-8 bytes.
  - Replies are in Vietnamese: "thứ hai đến thứ sáu", "một lần, ngày 10/11/2026".
- **Availability:** the tool is offered only to clients that announce `alarm`, which today is the Jarvis device. The PC client and Xiaozhi don't see it.

## Tests

- **Host C++** (`test/test_alarm.cpp`, run by `scripts\run_host_tests.cmd`): validation, add/remove/toggle/full, due by weekday and by date, consuming one-shots, the beep pattern, the volume ramp, and snooze (including the snooze limit and the auto-stop).
- **pytest** (`tests/test_alarm.py`): parsing, labels trimmed on UTF-8 boundaries, add/list/delete/toggle against a fake device, a silent device timing out, and offering the tool only to clients that support it.
- **Gemini Live:** the setup was accepted on the Pi with `manage_alarm` enabled.

## Known limits

- **Offline device:** alarms can't be listed or edited by voice while the device is offline. This is the trade-off of keeping alarms on the device. A web editor is planned for Round 3.
- **A reboot can repeat an alarm:** if the board restarts within 10 minutes after a repeating alarm rang, it rings again (catch-up).
- **Volume:** the maximum level is set in `include/alarm_schedule.h` (`kAlarmMaxAmplitude`, before `SPEAKER_GAIN`). Change it if the speaker is too quiet or distorts.
