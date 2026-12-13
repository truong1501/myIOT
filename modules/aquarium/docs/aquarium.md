# AquaNode: how it works

AquaNode is the aquarium controller: a YOLO UNO (ESP32-S3) or an ESP32 NodeMCU (env `nodemcu32`, see [../firmware/README.md](../firmware/README.md)) with an HY-SRF05 ultrasonic sensor looking down at the water, a DS18B20 in the water, an analog overflow probe and three D4184 MOSFET outputs (pump in, pump out, 12 V fan). **Every safety decision happens on the chip.** The network is only for viewing and sending commands.

Diagrams in this folder:
- [architecture.html](architecture.html)
- [water-change-state.html](water-change-state.html)
- [fan-curve.html](fan-curve.html)
- [mqtt-command-sequence.html](mqtt-command-sequence.html)

## Main loop

The firmware runs a single Arduino `loop()` with no FreeRTOS tasks of its own. Each pass:

```
wifi_loop → web_loop → mqtt_loop → sample_distance (500 ms) → water_temperature_poll
          → sample_level (1 s) → control_tick → check_factory_reset → log_status (5 s) → delay(2)
```

All the timing values are in `include/sampling_config.h`.

| Input | How it is read | Becomes |
| --- | --- | --- |
| Distance | 10 µs TRIG pulse, then a blocking `pulseIn` with a 30 ms timeout. `cm = µs / 58`; valid from 2 to 400 cm; median of 5 readings. Any fault resets the window | `distance_cm`, which counts as valid only if it is less than 2 s old |
| Water temperature | Non-blocking DS18B20 state machine: probe once, 12-bit, 800 ms conversion, one reading every 2 s. Error codes: `SENSOR_NOT_FOUND`, `EXPECTED_ONE_SENSOR`, `NOT_DS18B20`, `READ_OR_CRC_FAILED`, `OUT_OF_RANGE`. A clone that claims parasite power is only logged once | `water_temperature_c`, stale after 10 s |
| Overflow | Average of 16 `analogReadMilliVolts` samples at 11 dB attenuation, compared with `overflow_mv` (default 1500) | `overflow`, plus an immediate MQTT state push when it changes |

## Control (`control_tick`, `src/control.cpp`)

The order matters, and the interlock always wins:

1. **Water change** step (`WaterChange::tick`): returns which pumps should run.
2. **Manual pumps** (`manual_in` / `manual_out`): used when no water change is running.
3. **Overflow interlock:** if `overflow` is set, pump IN is forced to 0 and `manual_in` is cleared.
4. **Fan**:
   - `fan_mode=fixed` uses `fan_fixed_duty`.
   - `fan_mode=setpoint` holds the water at `fan_sp_c`, cooling at the chosen `fan_cool_rate_c_per_30min`: a cascade
     (wanted cooling rate → PI on the measured rate → duty) with deadband, hysteresis, minimum off time, %/min slew and a
     failsafe ramp. Details and defaults: [docs/design/actuators.md](../../../docs/design/actuators.md).
   - Otherwise `fan_auto_duty(T)`: 0 % below `fan_on_c` (27 °C), then a straight line from `fan_min_duty` (35 %) up to 100 % at `fan_full_c` (30 °C), with 0.3 °C of hysteresis. If the temperature is stale or invalid, the fan runs at **100 %**.
5. The duties go to `actuator_write`: 10-bit LEDC PWM at 20 kHz (1 kHz before 2026-11-30), smoothed by an LC filter on each output.

Speed control is real PWM for all three outputs. The pumps use `fill_duty` / `drain_duty` during a water change, or any 0–100 % value set by hand. What's missing (minimum duty, kick-start, tach feedback): [docs/design/actuators.md](../../../docs/design/actuators.md).

## Water change (`include/water_change.h`)

The state machine goes `Idle → Draining → Filling → Idle`. The sensor looks down, so **draining makes the distance grow** and filling makes it shrink.

- `start(drain_cm, fill_cm)` refuses with one of these codes:
  - `BAD_AMOUNT`: an amount over 100 cm, or both amounts zero;
  - `DISTANCE_INVALID`;
  - `FULL_LEVEL_NOT_SET` (for a fill);
  - `OVERFLOW`;
  - `BUSY`.
- Drain target = d₀ + `drain_cm`. Fill target = max(d − `fill_cm`, `full_distance_cm`), so a fill never goes past the full mark.
- The run ends with one of:
  - `DONE`;
  - `OVERFLOW`;
  - `TIMEOUT` (one phase took longer than `max_phase_s`, default 600 s);
  - `DISTANCE_LOST` (no valid distance for more than 5 s);
  - `STOPPED` / `STOPPED_MANUAL`.

## Configuration (`src/app_config.cpp`)

`AppConfig` is stored in NVS: namespace `aquanode`, key `cfg`, version 2. A v1 blob is migrated as a prefix.

- **Seeding:** on first boot, and after holding BOOT for 5 s, the values come from `include/secrets.h` (Wi-Fi, MQTT, `TANK_ID`, admin password).
- **Validation:** `sanitize()` restores the tank defaults when the stored values fail validation. An empty web user or password goes back to the factory `admin` / `admin`.
- **One validator:** the web form, MQTT `set/settings` and the NVS load all go through `valid_tank_settings()`.

## Network

- **Wi-Fi** (`src/wifi_manager.cpp`):
  - Runs in STA mode with hostname `aquanode-xxxx`.
  - After 20 s without a connection it also opens the AP `AquaNode-XXXX` (open network, web login still required), with a captive DNS.
  - Retries the STA every 5 s, or every 60 s while the AP is up and only when no client is on the AP.
- **Web** (`src/web_portal.cpp`): port 80, Basic auth as `admin`. Its routes call the same `control_*` functions as MQTT, so the page works even when the hub is down.
- **MQTT** (`src/mqtt_bridge.cpp`):
  - PubSubClient as `aquanode_01`, `device_id = aquanode_<mac>`, buffer 1280, keepalive 15 s, TCP connect limited to 2 s.
  - On connect it publishes `online`, the HA discovery entries and the retained settings, then subscribes to `set/+` at QoS 1.
  - Telemetry goes out every `publish_period_s`.
  - Topics: [docs/MQTT.md](../../../docs/MQTT.md).

## Hub integrations

- **Home Assistant:** discovery creates the 9 `*.aquanode_*` entities. The two `number` sliders write `set/pump_in` / `set/pump_out`. HA automations from `hub/jarvis-gateway/tools/setup_ha_*.py`:
  - `jarvis_aquarium_fan` switches the fan socket (`switch.aquarium_socket_outlet_4`) on water temperature;
  - `jarvis_aquarium_alert` sends notifications.
- **aquarium-web:** live view, water change, settings, light schedule. See [../web/README.md](../web/README.md).
- **Jarvis:**
  - The aquarium screen reads `sensor.aquanode_water_temperature` and the daily change of `sensor.aquanode_distance_median`.
  - Voice can switch the aquarium sockets that are in the allowlist.
  - The aquarium journal is stored with `manage_notes kind=aquarium`.

## Known limits

The full list is in [docs/known-issues.md](../../../docs/known-issues.md):

- `pulseIn`, the Wi-Fi scan and the MQTT connect can each block the loop for up to 30 ms, a few seconds, or 2 s.
- Every `fan` command writes NVS.
- There is no NTP, so `observed_at_utc` is always `null`.
- `MQTT_HOST` must be an IPv4 address.
