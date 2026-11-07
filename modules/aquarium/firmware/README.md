# AquaNode firmware (YOLO UNO ESP32-S3)

PlatformIO + Arduino, env `yolo_uno`, board `shared/boards/yolo_uno.json`. The board runs continuously (no deep sleep).

- **Water temperature:** DS18B20.
- **Distance to the water surface:** HY-SRF05, median of 5 samples.
- **Overflow protection:** analog probe.
- **12 V fan:** speed follows the water temperature (auto curve), or runs at a fixed duty.
- **Two pumps:** PWM 0–100 %. The water change works in **cm of water level** and stops on the ultrasonic reading.
- **On-board web page** for Wi-Fi, MQTT and tank settings. It falls back to an AP + captive portal when Wi-Fi is lost.
- **MQTT** to the hub broker, with Home Assistant discovery (device **AquaNode**, 9 entities). See [docs/MQTT.md](../../../docs/MQTT.md).

How it works in depth: [../docs/aquarium.md](../docs/aquarium.md).

## Pins

| Device | Header | GPIO | Role |
| --- | --- | --- | --- |
| D4184 pump 1 | A0 | 1 | **Pump in** (fill) |
| D4184 pump 2 | A1 | 2 | **Pump out** (drain) |
| D4184 12 V fan | A3 | 4 | Cooling fan (GPIO3 is a strapping pin, so it is avoided) |
| DS18B20 DATA | D2 | 5 | Water temperature |
| HY-SRF05 TRIG | D3 | 6 | |
| HY-SRF05 ECHO (after divider) | D4 | 7 | |
| Level probe OUT | D5 | 8 | ADC1_CH7, **overflow** |
| BOOT button | – | 0 | Hold 5 s while running = factory reset |

All pins are defined in `include/board_pins.h`. PWM is 1 kHz, 10-bit, on LEDC channels 0–2.

Hardware notes:

- **Power the level probe from 3.3 V**, or use a divider. The ADC only reads up to about 3.1 V, and GPIO8 is not 5 V tolerant. The default overflow threshold is 1500 mV; change it on the web page.
- The D4184 gate is driven at 3.3 V. That is enough for small pumps and fans, but check MOSFET temperature with bigger loads. Add an external pull-down on each PWM pin so the pumps stay off during reset and flashing. See [docs/design/actuators.md](../../../docs/design/actuators.md).
- Wire ECHO → 1 kΩ → GPIO7 → 2 kΩ → GND. Pull DS18B20 DATA up to 3V3 with 4.7 kΩ.

## Safety (runs on the ESP32, independent of the network)

1. **Overflow:** when the probe reads at or above the threshold, pump IN is cut immediately and every pump-in command is refused.
2. **Full level:** you set the sensor-to-surface distance of a full tank. Filling never goes past it, and an automatic fill is refused until it is set.
3. **Phase time limit:** each pump phase stops after `max_phase_s` (default 600 s), and a water change stops if the ultrasonic signal is lost for more than 5 s.
4. **Fan failsafe:** if the temperature reading is older than 10 s, the fan runs at 100 %.
5. **On boot:** every pump is off and the fan is in auto mode. If you saved a fixed fan duty, it comes back after boot.

## Water change

The ultrasonic sensor looks down at the water, so draining makes the distance **grow** and filling makes it **shrink**.

- **Change:** pump out `drain_cm`, then pump in `fill_cm`, never past the full level.
- **Drain only** or **Fill only:** one phase.
- **Stop:** all pumps off. Moving a pump by hand also cancels the program.

## On-board web

Open `http://<board IP>/` (the IP is printed on serial) and log in as `admin` with `ADMIN_PASSWORD`. You can change the password on the page.

If the board can't join Wi-Fi within 20 s, it starts the AP `AquaNode-XXXX`. The AP password is the admin password. Then open `http://192.168.4.1/`.

Settings live in NVS. On the first boot, or after holding BOOT for 5 s, they are seeded from `include/secrets.h`.

| Route | Purpose |
| --- | --- |
| `GET /`, `GET /api/status` | page, live state |
| `POST /api/control` | pump_in / pump_out / fan |
| `POST /api/water_change` | change / drain / fill / stop |
| `POST /api/settings` | tank settings (same validation as MQTT) |
| `POST /api/network`, `GET /api/scan` | Wi-Fi + MQTT settings (the board restarts after saving), Wi-Fi scan |

## Build, flash, test

```powershell
# from the repo root
scripts\flash.ps1 aquarium -Port COM5 -Monitor
# or plain PlatformIO, from this folder
pio run -e yolo_uno -t upload --upload-port COM5
pio device monitor -e yolo_uno --port COM5 --baud 115200
# pure-logic tests on the PC (g++ or MSVC; ArduinoJson from the PIO libdeps)
scripts\run_host_tests.ps1
```

Build output goes to `%LOCALAPPDATA%\myIOT\pio\aquarium`, outside OneDrive.

If the board is stuck at `waiting for download` and prints nothing, it is in download mode. Unplug and replug the USB cable, or use another port. Don't hold BOOT.

The tests are in `test/`:
- `test_control.cpp`: fan curve, parsers, every water-change path.
- `test_distance.cpp`: the median filter.
- `test_mqtt.cpp`: telemetry and discovery JSON, and buffer bounds.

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
| `include/water_change.h` | `WaterChange` state machine (pure) |
| `include/app_state.h`, `src/control.cpp` | global state + the control API shared by web and MQTT (`control_set`, `control_water_change`, `control_apply_settings`, `control_tick`) |
| `include/app_config.h`, `src/app_config.cpp` | `AppConfig` in NVS (`aquanode` namespace, version 2), defaults, validation |
| `src/actuators.cpp` | LEDC PWM outputs |
| `include/mqtt_messages.h`, `src/mqtt_bridge.cpp` | JSON builders, discovery table, PubSubClient connection + command dispatch |
| `src/wifi_manager.cpp` | STA with AP fallback + captive DNS |
| `src/web_portal.cpp`, `include/web_page.h` | on-board web server + embedded page |
