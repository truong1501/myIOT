# MQTT reference

Broker: Mosquitto 2.0.22 on the Pi (`hub/mosquitto`), `<PI_LAN_IP>:1883`, no anonymous access, password file +
[ACL](../hub/mosquitto/config/acl), no TLS (LAN only). Topic base: `<base>` = `aquarium/v1/<tank_id>`, today
`aquarium/v1/tank_01`.

## Broker users

| User | Owner | May write | May read |
| --- | --- | --- | --- |
| `aquanode_01` | AquaNode firmware | `<base>/telemetry/{distance,water_temperature}/+`, `<base>/nodes/+/{status,state,settings}`, HA discovery (sensor, binary_sensor, number) | `<base>/nodes/+/set/+`, `<base>/telemetry/room_environment` (TinyML input, firmware 1.4.2+) |
| `aquarium_web` | aquarium dashboard | `<base>/nodes/+/set/+` | `<base>/#` |
| `jarvis_01` | Jarvis device | `<base>/telemetry/room_environment`, `<base>/nodes/jarvis/status`, HA sensor discovery | — |
| `ha_01` | Home Assistant | `homeassistant/status`, `<base>/nodes/+/set/+` | `homeassistant/#`, `<base>/#` |
| `coreiot_bridge` | [CoreIOT bridge](../hub/coreiot-bridge/README.md) | `<base>/nodes/+/set/+` | `<base>/#` |

Add or change a user: [hub/mosquitto/README.md](../hub/mosquitto/README.md#users).

## AquaNode (`device_id` = `aquanode_<mac>`)

The node keeps a persistent connection (keepalive 15 s, retry every 5 s). Its LWT is `nodes/<id>/status` = `offline`,
retained.

| Topic | Dir | Retain | Payload |
| --- | --- | --- | --- |
| `<base>/telemetry/distance/<id>` | node → | no | `{schema_version:1, device_id, boot_id, seq, observed_at_utc:null, uptime_ms, valid, raw_cm, median_cm, error_code}` |
| `<base>/telemetry/water_temperature/<id>` | node → | no | same envelope + `water_temperature_c` |
| `<base>/nodes/<id>/status` | node → | yes | `online` / `offline` |
| `<base>/nodes/<id>/state` | node → | no | full state (below), each period and on change (≥ 250 ms apart) |
| `<base>/nodes/<id>/settings` | node → | yes | current tank settings |
| `<base>/nodes/<id>/set/<name>` | → node | no, QoS 1 | command (below) |
| `<base>/nodes/<id>/fw` | node → | yes | `{"current_fw_title":"aquanode-nodemcu32","current_fw_version":"1.4.4","ip":"192.168.101.27"}` at each connect (`ip` since 1.4.4, for the link on the Pi page) |
| `<base>/nodes/<id>/ota` | node → | yes | OTA progress: `{"fw_state","fw_error","fw_progress","fw_title","fw_version"}` ([ota.md](ota.md)) |
| `homeassistant/<component>/<id>/<key>/config` | node → | yes | discovery for 14 entities (sensors, pumps, fan mode/speed/setpoint, fill/drain duty) |

The publish period comes from `publish_period_s` and defaults to 10 s.

### state

```json
{"uptime_s":44,"water_temperature_c":28.5,"temperature_error":null,
 "distance_cm":15.3,"distance_raw_cm":15.7,"below_full_cm":0.3,
 "level_mv":420,"overflow":false,"pump_in":0,"pump_out":0,"fan":68,"fan_mode":"setpoint",
 "wc":{"phase":"idle","target_cm":null,"result":"DONE"},
 "hold":{"status":"watching","deficit_cm":0.4,"fault":null,"last":"DONE","topups":3},
 "pump_stop":{"which":"out","reason":"DRAIN_DONE","uptime_s":3400},
 "cmd":{"seq":3,"name":"water_change","error":null}}
```

`pump_stop` (1.4.8+) is the last time a pump went off: `which` (`in`/`out`, null = none since boot), `reason`
(`MANUAL_TIMEOUT`, `USER_STOP`, `OVERFLOW`, `OTA`, `DRAIN_DONE`, or the water change result `DONE`/`TIMEOUT`/
`DISTANCE_LOST`/`STOPPED`/`STOPPED_MANUAL`/`STOPPED_OTA`, or `HOLD_DONE` (1.5.0+) when a level-hold top-up reached its
level) and `uptime_s`. The bridge flattens it to
`pump_stop_which`/`pump_stop_reason`/`pump_stop_uptime_s` on CoreIOT (telemetry only, no alarm).

`hold` (1.5.0+) is the automatic level hold ("Giữ mức nước", [firmware README](../modules/aquarium/firmware/README.md#level-hold-auto-top-up-150)):
`status` (`off`/`watching`/`low` = below the threshold, confirming/`filling`/`cooldown` = 10 min after a top-up/`fault`),
`deficit_cm` (distance − held level, + = water below it, `null` without a level reading), `fault` (`null`, or
`TIMEOUT`/`DISTANCE_LOST`/`OVERFLOW` from a top-up, `DROP_TOO_LARGE` = more than 10 cm low; latched until the hold
settings are saved again), `last` (last top-up outcome since boot) and `topups` (successful top-ups since boot). A
top-up runs as a water-change fill, so `wc` shows it too. On CoreIOT: `hold_status`, `hold_deficit_cm`, ...

With `fan_mode` = `setpoint` the state also carries `fan_status` (`holding`/`approaching`/`cannot_reach`/`idle`/
`sensor_fail`), `fan_state` (`off`/`kick`/`run`), `fan_setpoint_c`, `fan_error_c` (filtered temperature − setpoint, or
`null`), `fan_target_rate_c_per_h` (wanted cooling rate, + = cooling), `cool_rate_c_per_h` (measured, 20-min slope,
+ = cooling, `null` until 8 minutes of data), `fan_eta_min` (minutes to the setpoint, or `null`) and `fan_pi_i` (integral,
% duty). During the web fan test: `fan_status` = `test` and `fan_test_duty`.

MQTT has no reply, so the node reports each command result in `cmd`:

- `seq` goes up by one for every command.
- `error` is `null` when the command was accepted. Otherwise it holds a refusal code: `OVERFLOW`, `FULL_LEVEL_NOT_SET`, `DISTANCE_INVALID`, `BUSY`, `BAD_AMOUNT`, `INVALID_SETTINGS`, or `OTA_IN_PROGRESS` (pump and water-change commands while an OTA download runs).
- aquarium-web waits up to 4 s for `seq` to change, then returns 504 `NO_REPLY`.

### Commands `set/<name>`

| name | payload |
| --- | --- |
| `pump_in`, `pump_out` | `0`..`100` (% duty; cancels a running water change) |
| `fan` | `0`..`100` (fixed duty, saved to NVS) or `setpoint` ("Tự động"); `auto` is the old name and means `setpoint` since 1.4.7 |
| `water_change` | `{"action":"change","drain_cm":3,"fill_cm":3}` · `{"action":"drain","cm":3}` · `{"action":"fill","cm":3}` · `{"action":"stop"}` |
| `ota` | `{"title","version","url":"https://<pi>:8443/fw/<file>","size","sha256"}`. Sent only by the CoreIOT bridge (ACL: [acl.ota.example](../hub/mosquitto/config/acl.ota.example)). Refused (reported on `nodes/<id>/ota` as `FAILED`) while a pump runs, a water change runs, on overflow, without level reading, for another title or the running version. See [ota.md](ota.md) |
| `settings` | partial JSON: `fan_on_c`, `fan_full_c`, `fan_min_duty`, `full_distance_cm` (number or `"current"`), `overflow_mv`, `max_phase_s`, `fill_duty`, `drain_duty`, `publish_period_s`, `fan_mode` (`setpoint` = "Tự động" / `fixed` = "Cố định"; the old curve name `auto` is accepted and means `setpoint` since 1.4.7), `fan_fixed_duty`, and for the setpoint mode `fan_sp_c`, `fan_cool_rate_c_per_30min` (0.1–1.0), `fan_heater_c` (0 = unknown), plus the advanced `fan_kp`, `fan_ti_s`, `fan_k_outer`, `fan_db_c`, `fan_hyst_c`, `fan_max_duty`, `fan_slew`, `fan_min_off_s`, `fan_off_delay_s`; level hold (1.5.0+): `hold_enabled` (bool; switching it on without `hold_target_cm` holds the level of that moment), `hold_target_cm` (cm from the sensor, at or below the full level, or `"current"`), `hold_drop_cm` (0.5–10, default 1). Refusals: `FULL_LEVEL_NOT_SET`, `DISTANCE_INVALID`, `INVALID_SETTINGS`. Same keys in CoreIOT RPC `setSettings` |

### Home Assistant entities

Device **AquaNode**. Each entity has `unique_id` `<device_id>_<key>` and `default_entity_id` `<component>.aquanode_<key>`:

| Entity | Source |
| --- | --- |
| `sensor.aquanode_distance_raw`, `sensor.aquanode_distance_median` | distance telemetry, cm |
| `sensor.aquanode_water_temperature` | water telemetry, °C |
| `sensor.aquanode_level_mv` | overflow probe, mV |
| `binary_sensor.aquanode_overflow` | state |
| `sensor.aquanode_fan` | fan duty %, read-only |
| `sensor.aquanode_water_change` | water-change phase |
| `number.aquanode_pump_in`, `number.aquanode_pump_out` | 0–100 % slider → `set/pump_*` |

## Jarvis room sensor (`jarvis_01`)

| Topic | Dir | Retain | Payload |
| --- | --- | --- | --- |
| `<base>/telemetry/room_environment` | device → | no | temperature °C, humidity %, every 60 s; the AquaNode (1.4.2+) also subscribes to it for its TinyML forecast |
| `<base>/nodes/jarvis/status` | device → | yes | `online` / `offline` (LWT) |
| `homeassistant/sensor/<clientId>/<kind>/config` | device → | yes | `sensor.jarvis_room_temperature`, `sensor.jarvis_room_humidity`, `expire_after` 300 |

This does not follow the node contract yet (no `state`/`set`). The plan is in [MODULES.md](MODULES.md).

## Debugging from the Pi

```bash
cd ~/hub/mosquitto
docker compose exec mosquitto mosquitto_sub -u ha_01 -P '<password>' -t 'aquarium/v1/tank_01/#' -v
docker compose logs --since 10m mosquitto | grep -i denied      # ACL problems show up here
```
