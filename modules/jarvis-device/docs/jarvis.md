# Jarvis: how it works

Jarvis is a Vietnamese voice assistant. It has three parts:

- the **device** (ESP32-S3 with screen, mic, speaker, button, PIR and DHT22);
- the **gateway** (Python on the hub);
- a realtime **voice model**: Gemini Live by default, or OpenAI Realtime.

The device only moves audio and draws screens. All the intelligence and every tool live in the gateway.

Sequence diagram: [../../../docs/diagrams/jarvis-voice-session.html](../../../docs/diagrams/jarvis-voice-session.html).

## Device modes (`firmware/src/main.cpp`)

| Mode | Shows | Entered by | Leaves |
| --- | --- | --- | --- |
| `SLEEP` | screen off | idle | PIR motion → `WORKING` |
| `WORKING` | big clock (`clockface.cpp`) + water alert | PIR, or end of a session | click → `ASSISTANT` |
| `ASSISTANT` | face animation + transcript | single click | click again, `end_session`, or 5 min idle (`IDLE_CLOSE_MS`) |
| `AQUARIUM` | **Hồ cá**: water / room temperature, humidity, level delta, then a 2x2 grid: up to 3 device buttons (devices without `panel: false`, e.g. aquarium light, CO2, "Tắt bơm") and "Xem thêm >". **Xem thêm**: a 3x3 grid of up to 8 devices with `control: true` and "< Hồ cá". **Hệ thống**: the title bar on Hồ cá opens it, the title bar on the other pages goes back to Hồ cá. Buttons show state by colour only (lit = on, grey = off, dim with "?" = unknown); a select shows its option, a stepper its value with - and + at the ends; a `turns_off` action always sends off | double click (Hồ cá), `show_aquarium_screen` (Hồ cá), `show_control_screen` (Xem thêm) | 5 min without touch |

The device runs four FreeRTOS tasks, pinned to cores:

- `micTask` (I2S RX): mic samples go into `micRing` in PSRAM.
- `speakerTask` (I2S TX): plays `speakerRing`. The mic stays muted for 300 ms after playback, to skip room echo.
- `netTask`: Wi-Fi and the two WebSockets.
- `mqttTask`: the DHT22 room sensor and HA discovery.

`loop()` polls the button, touch, PIR, modes and screen.

## Voice session (`/`)

1. A click opens `ws://<GATEWAY_HOST>:8765/` with the header `Authorization: Bearer <GATEWAY_TOKEN>`. The token is compiled in from `~/.jarvis.env`.
2. The gateway checks the token (`hmac.compare_digest`). It builds the system prompt from:
   - `instructions` and `profile`;
   - the stored memories;
   - `learned_profile.md`;
   - today's date;
   - the device allowlist.

   Then it opens the model session through `gemini_live.run_session` (or `Bridge` for OpenAI).
3. The device sends a greeting text, then streams **PCM16 mono 24 kHz**. The model's audio comes back the same way.
4. JSON events from the gateway drive the screen:
   - `state` (listening / thinking / speaking);
   - `transcript`;
   - `emotion`, which comes from `emotions.py` keywords or from the `set_face` tool;
   - `clear` (barge-in);
   - `mode` (`aquarium`, or `control` for the aquarium mode on its control page);
   - `turn_done {timers}`;
   - `end_session`;
   - `error`.
5. **Tools** run in the gateway while the model waits (`run_tools`). The results go back into the model, which then speaks.
6. The session ends on `end_session`, a second click, or 5 minutes idle. After it closes, `learning.py` asks the big model to update `data/learned_profile.md` from the session.

### Tools (`gateway/tools.py`)

| Group | Tools |
| --- | --- |
| Home Assistant | `control_device` (allowlist only; turning off a `critical` device needs a spoken confirmation), `get_device_state`, `run_scene` |
| Info | `get_time`, `get_weather` (Open-Meteo), `get_gold_price` (vang.today), `web_search` (OpenAI Responses), `ask_big_model` (Gemini Flash, 20 calls a day) |
| Personal | `remember` / `list_memories` / `forget` (`data/memory.json`), `manage_notes` (`kind=aquarium` is the aquarium journal), `manage_todo` (HA todo or Microsoft To Do), `manage_calendar` (HA Google Calendar), `morning_brief` |
| Device | `set_face`, `show_aquarium_screen`, `show_control_screen`, `set_timer` (at most 5; up to 24 h; lives in the session), `manage_alarm` (stored on the device, rings with a beep; see [design/alarm.md](../../../docs/design/alarm.md)), `end_session` |
| PC | `control_music` (yt-dlp search, then the PC agent plays it), `control_pc` (lock, open an allowlisted app) |

> **Timers vs alarms.** `set_timer` lives inside the model session, so closing the session cancels it. Alarms (`manage_alarm`) are stored in the device's NVS and ring from its own clock, even with the Pi off: [design/alarm.md](../../../docs/design/alarm.md).

## Panel link (`/panel`)

`/panel` is a second WebSocket that **never opens a model session**, so it costs nothing. The device keeps it open in `WORKING`, `AQUARIUM` and `SLEEP`, and closes it during a voice session (it reopens when the session ends). The gateway logs every `panel open` / `panel closed` with the close code: `1000` is a normal close by the board, `1006` an abrupt drop, `1011` a keepalive timeout:

| Device → gateway | Gateway → device |
| --- | --- |
| `get` (every 5 s in `AQUARIUM`) | `panel {devices, system, water, level delta}` |
| `today` | `today {items, more}` (todo and calendar for today) |
| `set {entity_id, action}` | `set_result` (critical devices need a second tap) |
| `presence` / `away` | (no reply) the presence light turns on between `start` and `end` |

`DailyLevel` takes the median of `water_level_sensor` (`sensor.aquanode_distance_median`) for yesterday and for today from the HA history, and the screen shows the difference as the water-level change.

### Diagnosing "Mất gateway"

- **Gateway** (`docker logs jarvis-gateway-1`): every `panel open/closed` and `session open/closed` line carries the board's address and a close code (`1000` normal, `1006` dropped without a close, `1011` keepalive timeout).
- **Board serial:**
  - `Mang: netTask bi chan N ms`: the network task was blocked (a socket write waiting on a dead link), so pings, the panel and the session all froze.
  - `WiFi: mat ket noi, ly do N`: a Wi-Fi drop, with the ESP-IDF reason code.
- **Root cause seen on 2026-11-07:** a stalled TCP path to the Pi. `WiFiClient::write` waits up to 10 s per attempt and restarts whenever a few bytes get through, so mic writes into a stalled link kept `netTask` blocked until lwIP gave up (90 s, then 278 s). Board Wi-Fi was strong (−48 dBm). The boards sit behind a second router (192.168.101.x, NAT through 192.168.1.2), which is the prime suspect for the stalls.
- **What protects the board:**
  - The panel link runs in its own task (`panelTask`), so a stuck voice session no longer takes the clock data down with it.
  - If one mic frame takes more than 1 s to send, the session is aborted at once (TCP dropped without a close frame) and the screen shows "Mạng chập chờn, thử lại nhé".
  - Both sockets ping every 15 s; two missed pongs drop the link so it reconnects at once.
  - After the goodbye (`end_session`), the board stops uploading mic audio.
  - A link that closes during the goodbye counts as a normal end.

## Room sensor (MQTT)

`mqttTask` publishes the DHT22 temperature and humidity every 60 s to `aquarium/v1/tank_01/telemetry/room_environment` as `jarvis_01`. It also publishes HA discovery entries, which create `sensor.jarvis_room_temperature` and `sensor.jarvis_room_humidity`. The device skips this task when `MQTT_PASSWORD` is empty.

## Other clients

- **PC client** (`pc/client/pc_client.py`): the same `/` protocol, using the PC mic and speakers. With `--wake` it waits for "Hey Jarvis" (openwakeword). It does not support timers.
- **Xiaozhi** (`gateway/mcp_bridge.py`): an MCP server on the Xiaozhi cloud with a reduced tool set (`control_device`, `get_device_state`, `get_gold_price`, `get_weather`, `web_search`).

## Failure behaviour

| Failure | Effect |
| --- | --- |
| Gateway or Pi down | Clicking shows a connection error, and the clock keeps working. The panel link pings every 15 s (two missed pongs = dropped), so a restarted gateway is noticed within ~35 s and the board reconnects (measured: 3 s after a restart). It retries every 5 s |
| Internet down | The gateway can't reach Gemini/OpenAI, so the session fails. HA tools still work if the session were up |
| HA down | Device tools return errors, and the model says so |
| Broker down | Only the room sensor stops; the device keeps retrying every 10 s |
