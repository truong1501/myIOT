# AquaNode firmware (YOLO UNO ESP32-S3 or ESP32 NodeMCU)

PlatformIO + Arduino. One code base, two boards:

| Env | Board | Notes |
| --- | --- | --- |
| `yolo_uno` (default) | YOLO UNO ESP32-S3, `shared/boards/yolo_uno.json` | Native USB |
| `nodemcu32` | ESP32 NodeMCU / DevKit V1 (ESP32-WROOM-32, 30 or 38 pins), `esp32dev` | USB-UART (CP2102/CH340); build flag `BOARD_NODEMCU32` |

The board runs continuously (no deep sleep).

- **Water temperature:** DS18B20.
- **Distance to the water surface:** HY-SRF05, median of 5 samples.
- **Overflow protection:** analog probe.
- **12 V fan:** speed follows the water temperature (auto curve), runs at a fixed duty, or **holds a set water temperature** (setpoint mode: the user picks the temperature and a cooling speed in °C per 30 min, the firmware works out the duty; see [docs/design/actuators.md](../../../docs/design/actuators.md)).
- **Two pumps:** PWM 0–100 %, default speed **40 %** (`fill_duty`, `drain_duty`, set on the web page). The water change works in **cm of water level** and stops on the ultrasonic reading.
- **On-board web page** for Wi-Fi, MQTT and tank settings. It falls back to an AP + captive portal when Wi-Fi is lost.
- **MQTT** to the hub broker, with Home Assistant discovery (device **AquaNode**, 9 entities). See [docs/MQTT.md](../../../docs/MQTT.md).

How it works in depth: [../docs/aquarium.md](../docs/aquarium.md).

## Pins

| Device | YOLO UNO header | YOLO UNO GPIO | NodeMCU GPIO | Role |
| --- | --- | --- | --- | --- |
| D4184 pump 1 | A0 | 1 | **25** | **Pump in** (fill) |
| D4184 pump 2 | A1 | 2 | **26** | **Pump out** (drain) |
| D4184 12 V fan | A3 | 4 | **27** | Cooling fan (YOLO: GPIO3 is a strapping pin, so it is avoided) |
| DS18B20 DATA | D2 | 5 | **4** | Water temperature |
| HY-SRF05 TRIG | D3 | 6 | **18** | |
| HY-SRF05 ECHO (after divider) | D4 | 7 | **19** | |
| Level probe OUT | D5 | 8 | **34** | ADC1 (NodeMCU: ADC1_CH6, input only), **overflow** |
| BOOT button | – | 0 | 0 | Hold 5 s while running = factory reset |

All pins are defined in `include/board_pins.h`. On the NodeMCU the pins avoid the strapping pins (0, 2, 5, 12, 15),
the flash pins (6–11) and ADC2 (it does not work while Wi-Fi is on); they exist on both the 30- and 38-pin boards. PWM is 20 kHz, 10-bit, on LEDC channels 0–2 (it was 1 kHz until 2026-11-30; see the LC filter note below).

Hardware notes:

- **Power the level probe from 3.3 V**, or use a divider. The ADC only reads up to about 3.1 V, and GPIO8 is not 5 V tolerant. The default overflow threshold is 1500 mV; change it on the web page.
- The D4184 gate is driven at 3.3 V. That is enough for small pumps and fans, but check MOSFET temperature with bigger loads. Add an external pull-down on each PWM pin so the pumps stay off during reset and flashing. See [docs/design/actuators.md](../../../docs/design/actuators.md).
- Wire ECHO → 1 kΩ → ECHO GPIO (YOLO 7, NodeMCU 19) → 2 kΩ → GND. Pull DS18B20 DATA up to 3V3 with 4.7 kΩ.
- **NodeMCU power:** 5 V from the buck converter into the **VIN** (5V) pin, GND shared with the buck, pumps, fan and
  sensors. Do not feed VIN while USB is plugged into a computer. Never put 12 V on VIN or 3V3.
- **NodeMCU ADC:** the reading goes through `analogReadMilliVolts` (eFuse calibrated, 11 dB attenuation, up to about
  3.1 V). Its curve differs from the S3, so measure the probe dry and wet again and reset the overflow threshold on the
  web page after switching boards.
- **Level probe pull-down (NodeMCU):** GPIO34–39 have no internal pull-up/down, and the red "Water Sensor" module
  (NPN emitter follower) leaves its S output floating when dry, so the pin reads about 300 mV of noise. Put
  **47 kΩ (10–100 kΩ) from S/GPIO34 to GND**; dry then reads close to 0 mV. The classic ESP32 ADC is also inaccurate
  below about 100–150 mV.
- **Level probe response:** that module is very non-linear. On 3.3 V it reads about 1800 mV with only 1 cm in the
  water and saturates around 2.5–2.7 V, so the overflow threshold is set by dipping the probe to the depth that should
  trip and using that mV (or halfway between dry and that value), not as a percentage of its length. Powered all the
  time, its copper tracks corrode within weeks in tank water.
- **PWM and LC filter:** each output is a D4184 followed by an LC filter (300 µH + 220 µF) and a 1N5819 freewheel
  diode, so PWM runs at **20 kHz** (the LC corner is about 620 Hz; at 1 kHz the filter barely worked). The boot log
  prints the frequency LEDC actually set, e.g. `PWM 20000 Hz, 10 bit`. Check the D4184 temperature at 50 % duty.
  Details: [../docs/pcb-notes.md](../docs/pcb-notes.md).
- **DS18B20 clones:** some clones answer READ POWER SUPPLY (0xB4) as if they were parasite-powered even with VCC wired.
  The firmware logs `DS18B20 reports parasite power (clone?); assuming external VCC` once and keeps reading; an
  unpowered sensor still fails the -127 / range checks (`READ_OR_CRC_FAILED`, `OUT_OF_RANGE`).

## Bench test (2026-11-29)

| | YOLO UNO ESP32-S3 (`yolo_uno`) | ESP32 NodeMCU-32S (`nodemcu32`) |
| --- | --- | --- |
| Chip / USB | ESP32-S3, native USB (`/dev/cu.usbmodem…`) | ESP32-D0WD-V3, CH340 USB-UART (`/dev/cu.usbserial-…`) |
| Upload | default speed | `upload_speed = 460800`: the CH340 failed at 921600 ("Serial data stream stopped") |
| Build (RAM / flash) | 14.5 % / 24.2 % | 14.5 % / 65.7 % of the 1.3 MB app partition |
| DS18B20 | 29.8 °C (clone, see above) | 27.7 °C |
| HY-SRF05 | 6.7–8.3 cm on the bench | 49.9–50.3 cm |
| Level probe, dry | 0–60 mV | about 300 mV without the pull-down |
| Level probe, 1 cm in water | about 1800 mV | measure after adding the pull-down |

After swapping boards:

- The new board has a new node id `aquanode_<mac>` and empty NVS, so it starts from `secrets.h`: set the **overflow
  threshold** (dry vs. dipped 1 cm, threshold halfway) and the **full level** (before any water change) again on its
  web page.
- The Mosquitto ACL (`nodes/+/…`) accepts it as is. The CoreIOT bridge follows whichever AquaNode sends live
  messages (log `AquaNode changed: <old> -> <new>`), so the CoreIOT device, its history and the dashboard stay the
  same. Home Assistant shows a new device: delete the old one(s).
- The web page (`http://<board IP>/`, HTTP Basic auth, factory login `admin` / `admin`, changeable at the bottom of the
  page) is only reachable from the same LAN as the board. In this house the bench Wi-Fi is behind a second router
  (192.168.101.x, NAT), so a phone on the main network (192.168.1.x) cannot open it. The board's own setup AP only
  appears when it cannot join Wi-Fi.
- PCB redesign notes: [../docs/pcb-notes.md](../docs/pcb-notes.md).

## Safety (runs on the ESP32, independent of the network)

1. **Overflow:** when the probe reads at or above the threshold, pump IN is cut immediately and every pump-in command is refused.
2. **Full level:** you set the sensor-to-surface distance of a full tank. Filling never goes past it, and an automatic fill is refused until it is set.
3. **Phase time limit:** each pump phase stops after `max_phase_s` (default 900 s = 15 min since 1.4.8; a stored 600, the old default, is read as 900), and a water change stops if the ultrasonic signal is lost for more than 5 s.
4. **Fan failsafe:** if the temperature reading is older than 10 s, the fan runs at 100 % (auto mode), or ramps up to 100 % at 5 %/min (setpoint mode). Fixed mode keeps its duty.
5. **Manual pump limit:** a pump started by hand (web, MQTT, Jarvis, CoreIOT RPC) stops by itself after `manual_max_s` (default 30 s, 5–600 s on the web page). The water change program uses its own phase limit instead. Every pump stop is reported with its reason in state `pump_stop` and shown as a banner on the board page (1.4.8+). Filling never goes past the full level; when a fill or water change asks for more than fits, the page says so in an orange banner ("only about x cm fit before the full level" or "already full") instead of promising the full amount (1.4.8+).
6. **On boot:** every pump is off. The fan follows its saved mode: auto, fixed duty, or setpoint.

## Water change

The ultrasonic sensor looks down at the water, so draining makes the distance **grow** and filling makes it **shrink**.

- **Change:** pump out `drain_cm`, then pump in `fill_cm`, never past the full level.
- **Drain only** or **Fill only:** one phase.
- **Stop:** all pumps off. Moving a pump by hand also cancels the program.

## Level hold (auto top-up, 1.5.0+)

"Giữ mức nước tự động" keeps the water at a saved level and refills what evaporates, from a reservoir on pump IN.

- **Switch on** (web section *Giữ mức nước tự động* → *Bật, giữ mức hiện tại*, or `setSettings`
  `{"hold_enabled": true, "hold_drop_cm": 1}`): the level of that moment becomes the held level `hold_target_cm`
  (sensor → surface distance). `hold_target_cm` can also be given in cm, or as `"current"`. A level closer to the sensor
  than the full level is held at the full level. Needs the full level to be set (`FULL_LEVEL_NOT_SET`).
- **Top-up:** once the water is `hold_drop_cm` (0.5–10 cm, default 1) or more below the held level **for 30 s in a row**
  while no other pump runs, the board starts a water-change fill back to the held level at `fill_duty`. So every
  water-change safety applies: overflow probe, full level, `max_phase_s`, distance-sensor loss, OTA lock and
  *DỪNG TẤT CẢ BƠM*. The pump stop shows as `HOLD_DONE`.
- **Cooldown:** at least 10 min between two top-ups.
- **Fault (latched):** a top-up that ends in `TIMEOUT` (reservoir empty or pump dead), `DISTANCE_LOST` or `OVERFLOW`
  (held level too high or probe badly calibrated), or a level more than 10 cm low with the pumps idle
  (`DROP_TOO_LARGE`: leak, drained tank, sensor fault) stops the hold. Saving the hold settings again (*Bật* on the page)
  clears it.
- A user stop, a manual pump or an OTA during a top-up only starts the cooldown. *Chỉ bơm ra* with the hold on is
  refilled afterwards (more than 10 cm: fault instead), so switch the hold off first for a real drain.
- Settings live in their own NVS namespace `hold` (keys `on`, `target`, `drop`), like TinyML, so `AppConfig` keeps its
  layout and a rollback to 1.4.x still reads the tank settings. BOOT 5 s clears it too.
- State: `hold` = `{status, deficit_cm, fault, last, topups}` (see [docs/MQTT.md](../../../docs/MQTT.md)); logic in
  `include/level_hold.h`, host test `test/test_level_hold.cpp`.

## On-board web

Open `http://<board IP>/` (the IP is printed on serial) and log in with `admin` / `admin`. The page does not force a change; the section **Tài khoản đăng nhập web** at the bottom changes the user name and/or password (at least 4 characters) at once, without a restart. A board updated from 1.4.3 or older keeps its old password, with user `admin`.

If the board can't join Wi-Fi within 20 s, it starts the AP `AquaNode-XXXX`. The AP has no Wi-Fi password (since 1.4.5); the web login protects every page. Then open `http://192.168.4.1/`.

Settings live in NVS. On the first boot, or after holding BOOT for 5 s, they are seeded from `include/secrets.h` (Wi-Fi, MQTT, tank ID) and the web login goes back to `admin` / `admin` (`ADMIN_PASSWORD` in `secrets.h` is no longer used).

| Route | Purpose |
| --- | --- |
| `GET /`, `GET /api/status` | page, live state |
| `POST /api/control` | pump_in / pump_out / fan |
| `POST /api/water_change` | change / drain / fill / stop |
| `POST /api/settings` | tank and level-hold settings (same validation as MQTT) |
| `POST /api/network`, `GET /api/scan` | Wi-Fi + MQTT settings (the board restarts after saving), Wi-Fi scan |
| `POST /api/account` | Web login `{"admin_user", "admin_pass"}` (blank password = keep), applied at once |

## TinyML water temperature forecast (YOLO UNO, 1.4.2+)

A small neural network on the board predicts the water temperature 30 and 60 minutes ahead. It is **display only**:
nothing in the control loop reads it.

- Model: MLP 13 → 16 → 16 → 2, int8, per-tensor quantization (TensorFlowLite_ESP32 1.0.0 predates per-channel
  FullyConnected), 2 920 bytes. Trained on the Mac (`hub/aqua-ai/tinyml/`), see `hub/aqua-ai/README.md`.
- Inputs: a 31-sample ring of the DS18B20 reading (one per minute), the fan duty, heater = 1, and room temperature/RH
  from Jarvis on `aquarium/v1/<tank>/telemetry/room_environment` (subscribe is optional; without room data, or when it
  is older than 10 min, the training means are used and the status is `ok_no_room`). Light: training mean.
- Boot self-check: a golden input vector from the training script must give the same int8 output; otherwise
  `tinyml_status` shows `mismatch`, `init_failed` or `invoke_failed` and no prediction is published.
- State JSON keys: `tinyml_status` (`warmup` for the first 30 min, then possibly one minute of `no_water_temp` because the sample taken at boot has no DS18B20 reading yet, `ok`, `ok_no_room`, `no_water`),
  `tinyml_pred_temp_30m`, `tinyml_pred_temp_60m`, `tinyml_infer_us`. The bridge forwards them to CoreIOT unchanged.
- Cost (yolo_uno build): flash 998 281 → 1 038 269 bytes (+40 KB, 31.1 %), RAM 52 196 → 57 000 bytes (+4.8 KB:
  4 KB tensor arena), inference measured on the board: 134 µs at the self-check, 169–172 µs per minute in operation.
- The MQTT ACL must let `aquanode_01` read the room topic (`hub/mosquitto/config/acl`).
- From 1.4.3 the forecast is **off by default** (NVS namespace `tinyml`, key `on`). Turn it on or off without OTA with
  the CoreIOT RPC `setSettings` `{"tinyml_enabled": true}` (or MQTT `set/settings`). Off: no sampling, no inference,
  `tinyml_status` = `disabled`, `tinyml_enabled` = false. 1.4.3 also reports `chip_temp_c` (internal sensor, rough:
  on the classic ESP32 it is known to be inaccurate). The nodemcu32 build has no TinyML at all (no flag, stubs only).

## Build, flash, test

```powershell
# from the repo root
scripts\flash.cmd aquarium -Monitor
# or plain PlatformIO, from this folder
pio run -e yolo_uno -t upload --upload-port COMx
pio device monitor -e yolo_uno --port COMx --baud 115200
# ESP32 NodeMCU instead (scripts\flash.cmd only knows yolo_uno)
pio run -e nodemcu32 -t upload --upload-port COMx
pio device monitor -e nodemcu32 --port COMx --baud 115200
# pure-logic tests on the PC (g++ or MSVC; ArduinoJson from the PIO libdeps)
scripts\run_host_tests.cmd
```

Build output goes to `%LOCALAPPDATA%\myIOT\pio\aquarium`, outside OneDrive.

If the board is stuck at `waiting for download` and prints nothing, it is in download mode. Unplug and replug the USB cable, or use another port. Don't hold BOOT.

The tests are in `test/`:
- `test_control.cpp`: fan curve, parsers, every water-change path, time stamps a few ms ahead of the loop's `now` (the 1.4.6 manual-pump fix).
- `test_level_hold.cpp`: level hold settings, 30 s confirmation, ripples, busy pumps, a full top-up through `WaterChange`, cooldown, latched faults, `DROP_TOO_LARGE`, `millis()` roll-over.
- `test_distance.cpp`: the median filter.
- `test_mqtt.cpp`: telemetry and discovery JSON, and buffer bounds.
- `test_tinyml.cpp`: TinyML features (history ring, warm-up, missing room data), int8 quantization, model header consistency.
- `test_fan_pi.cpp`: fan setpoint mode (temperature + cooling speed): outer/inner loop, kick, deadband, bumpless entry, failsafe ramp, cannot-reach flag, and a 24 h simulated tank for each cooling speed (average and worst cooling vs. the choice, undershoot, starts per hour, slew).

Serial prints a status line every 5 s, for example:

```text
T=28.50C dist=15.3cm level=420mV | in=0% out=0% fan=68%(auto) wc=idle | wifi=192.168.101.12 mqtt=connected
```

## Source map

| File | Role |
| --- | --- |
| `src/main.cpp` | setup + `loop()` scheduler: Wi-Fi, web, MQTT, distance (500 ms), DS18B20, level (1 s), `control_tick`, factory reset, log |
| `include/sampling_config.h` | all timing constants |
| `include/distance.h` | `DistanceFilter` (µs → cm, range check, 5-sample median) |
| `src/water_temperature.cpp` | non-blocking DS18B20 state machine with error codes |
| `include/control_logic.h` | pure helpers: fan curve, parsers, IPv4 check |
| `include/fan_control.h` | `FanPi`: fan setpoint mode (pure) |
| `include/water_change.h` | `WaterChange` state machine (pure) |
| `include/level_hold.h` | `LevelHold`: automatic top-up to a held level (pure, 1.5.0) |
| `include/app_state.h`, `src/control.cpp` | global state + the control API shared by web and MQTT (`control_set`, `control_water_change`, `control_apply_settings`, `control_tick`) |
| `include/app_config.h`, `src/app_config.cpp` | `AppConfig` in NVS (`aquanode` namespace, version 3; v1/v2 blobs load as a prefix), defaults, validation |
| `src/actuators.cpp` | LEDC PWM outputs |
| `include/mqtt_messages.h`, `src/mqtt_bridge.cpp` | JSON builders, discovery table, PubSubClient connection + command dispatch |
| `src/wifi_manager.cpp` | STA with AP fallback + captive DNS |
| `src/web_portal.cpp`, `include/web_page.h` | on-board web server + embedded page |
| `include/tinyml_features.h`, `include/tinyml.h`, `src/tinyml.cpp` | YOLO UNO only (`-D AQUANODE_TINYML`): 30-min history, feature vector, int8 MLP on TFLite Micro once a minute, `tinyml_*` in the state JSON |
| `include/tinyml_model_data.h` | the model (generated by `hub/aqua-ai/tinyml/train_tinyml.py`, 2 920 bytes) |
