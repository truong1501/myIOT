# CoreIOT bridge (hub service)

Puts the aquarium on **CoreIOT** (`app.coreiot.io`, built on ThingsBoard) **without changing any firmware**.
It runs on the Pi next to Mosquitto, reads the hub topics from [docs/MQTT.md](../../docs/MQTT.md), and talks to
CoreIOT through the **ThingsBoard Gateway MQTT API**: CoreIOT sees one *gateway* device, and the gateway creates
and feeds one device per node. Home Assistant, aquarium-web and Jarvis keep working as before.

```
AquaNode ─┐                        ┌─ v1/gateway/connect | disconnect
Jarvis  ──┼─MQTT─► Mosquitto ◄─► coreiot-bridge ─MQTT─► CoreIOT ─┼─ v1/gateway/telemetry | attributes
          │        (LAN :1883)      (this folder)    (Internet)   └─ v1/gateway/rpc  (dashboard → set/<name>)
HA, web ──┘
```

This is phase 1. Phase 2 is a CoreIOT mode in the AquaNode firmware itself
(hostname + DNS instead of IPv4 only, `v1/devices/me/*` topics, RPC, TLS); see [docs/known-issues.md](../../docs/known-issues.md).

```
bridge/mapping.py   pure translation: topics, flat telemetry, RPC -> set/<name>   (unit tested)
bridge/core.py      Bridge: device sessions, rate limit, RPC wait on state.cmd.seq (unit tested with fakes)
bridge/ota.py       OTA through CoreIOT: package download, HTTPS :8443 for the node, fw_state (docs/ota.md)
bridge/main.py      paho-mqtt wiring: two clients, reconnect, TLS option
tests/              python -m unittest discover -s tests   (no network, no paho needed)
```

## What CoreIOT receives

Devices (created automatically on the first `v1/gateway/connect`):

If a board is replaced, the bridge follows the AquaNode that sends live (non-retained) messages; retained status/settings left by the old board are ignored.

| Device name | Device profile | From |
| --- | --- | --- |
| `AquaNode tank_01` | `AquaNode` | `nodes/<aquanode_id>/{status,state,settings}`, `telemetry/distance/<id>` |
| `Jarvis room tank_01` | `JarvisRoomSensor` | `telemetry/room_environment` |
| `Aquarium sockets tank_01` | `AquariumSockets` | Tuya sockets read and switched through the Home Assistant REST API (optional, see below) |

**Telemetry** (time series). Nested JSON is flattened (`wc.phase` → `wc_phase`) and `null` values are dropped,
because ThingsBoard refuses a message with a null in it. Error keys send `""` instead of null, so alarms can clear.
The node has no NTP, so the bridge stamps each point with its receive time. At most one message per device
every `TELEMETRY_MIN_INTERVAL_S` (default 2 s); newer values replace older ones while waiting.

| Device | Keys |
| --- | --- |
| AquaNode | `water_temperature_c`, `temperature_ok`, `temperature_error`, `distance_cm`, `distance_raw_cm`, `distance_median_cm`, `distance_ok`, `distance_valid`, `distance_error_code`, `below_full_cm`, `level_mv`, `overflow`, `pump_in`, `pump_out`, `fan`, `fan_mode`, `wc_phase`, `wc_target_cm`, `wc_result`, `cmd_seq`, `cmd_name`, `cmd_error`, `uptime_s` |
| Jarvis room | `room_temperature_c`, `room_humidity_pct` |

**Client attributes**: the tank settings (`fan_on_c`, `fan_full_c`, `fan_min_duty`, `full_distance_cm`,
`overflow_mv`, `max_phase_s`, `fill_duty`, `drain_duty`, `publish_period_s`, `fan_mode`, `fan_fixed_duty`), plus
`node_status` (`online`/`offline` from the retained LWT topic), `node_id`, `tank_id`. The node's NVS stays the
single source of truth: change settings with the `setSettings` RPC, never by editing attributes.

**RPC** (two-way; the dashboard gets `{"ok": true}` or `{"ok": false, "error": "<code>"}`). The bridge publishes
`set/<name>` and waits up to 4 s for `state.cmd.seq` to move, exactly like aquarium-web.

| Method | Params | Becomes |
| --- | --- | --- |
| `setPumpIn`, `setPumpOut` | `0..100` or `{"value": n}` | `set/pump_in`, `set/pump_out` |
| `setFan` | `0..100` (fixed) or `"auto"` (= "Tự động"/setpoint since firmware 1.4.7) | `set/fan` |
| `setFanMode` | `true` = "Tự động" (setpoint: keep water at `fan_sp_c`), `false` = "Cố định" (fixed); `"auto"` = setpoint too (the curve mode is gone since 1.4.7) | `set/fan` `setpoint` / `set/settings {"fan_mode":"fixed"}` |
| `waterChange` | `{"action":"change","drain_cm":3,"fill_cm":3}`, `{"action":"drain","cm":3}`, `{"action":"fill","cm":3}`, `{"action":"stop"}` | `set/water_change` |
| `setSettings` | partial settings object | `set/settings` |
| `getPumpIn`, `getPumpOut`, `getFan`, `getFanMode`, `getState` | — | answered from the last state (`getFanMode`: `true` when setpoint) |
| `startOta` | `{"title":"aquanode-nodemcu32","version":"1.4.1"}` | OTA job without a package assignment (fallback, see below) |

Error codes: the node's own (`OVERFLOW`, `FULL_LEVEL_NOT_SET`, `DISTANCE_INVALID`, `BUSY`, `BAD_AMOUNT`,
`INVALID_SETTINGS`, `BAD_JSON`, `BAD_VALUE`), plus `NODE_OFFLINE`, `NO_REPLY`, `LOCAL_BROKER_DISCONNECTED`,
`BAD_ACTION`, `UNKNOWN_METHOD` from the bridge. Safety stays on the chip: the bridge only checks the format.

## Tuya sockets (light, filter, CO2) through Home Assistant

The sockets are Tuya devices and only Home Assistant talks to them, so the bridge goes through HA as well:
**CoreIOT → bridge → HA REST → Tuya**. Nothing changes on the HA side; it is off until `HA_TOKEN` and `SOCKETS` are set.
Code: `bridge/sockets.py` (stdlib only, no new package), tests: `tests/test_sockets.py`.

- Every `SOCKETS_POLL_S` (default 5 s) the bridge reads `/api/states` and sends **telemetry only for what changed**
  (also changes made in the Tuya app, HA or Jarvis): `<name>_on` (true/false) and `<name>_available` (false when
  HA says `unavailable`, e.g. the socket lost Wi-Fi; `<name>_on` is then not sent).
- Client attributes: `entities`, `readonly`, `confirm_off` (what the bridge was configured with).

| RPC method | Params | Result |
| --- | --- | --- |
| `set<Name>` (e.g. `setLight`, `setCo2`, `setFilter`, `setHeater`) | `true`/`false`, `"on"`/`"off"`, or `{"value": true}` | HA `turn_on`/`turn_off`, then state read back |
| `get<Name>` | — | `{"ok": true, "value": true}` from the last poll |
| `setSwitch` / `getSwitch` | `{"name": "light", "on": true}` / `{"name": "light"}` | same, socket by name |
| `getSwitches` | — | `{"light": true, "filter": true, ...}` |

Safety: a socket in `SOCKETS_CONFIRM_OFF` (the filter) is switched **off** only with `"confirm": true` in params
(`{"value": false, "confirm": true}`), so a stray click on a switch widget cannot stop it; use a button with a
confirmation dialog for that. A socket in `SOCKETS_READONLY` (the IoT power supply) is shown but never switched from CoreIOT.
Keep the IoT power outlet (`work_desk_aquarium_socket_outlet_5`, it feeds the AquaNode) in `SOCKETS_READONLY`.
Errors: `CONFIRM_REQUIRED`, `READ_ONLY`, `UNKNOWN_SOCKET`, `UNAVAILABLE`, `BAD_VALUE`, `HA_ERROR`, `UNKNOWN_METHOD`.

Setup: in HA, Profile → Security → **Long-lived access token** (a separate token for the bridge, so it can be revoked
alone). Put it in `.env` with `HA_URL` and `SOCKETS` (see `.env.example`), then `docker compose up -d --build`.
Expected log: `sockets enabled: {...}`. Dashboard: a Switch widget per socket on device `Aquarium sockets tank_01`,
RPC set method `setLight`, get method `getLight` (or "subscribe for attribute/timeseries" on `light_on`).

## Deploy

**1. CoreIOT.** Devices → **+ Add device** → name `myIOT gateway`, tick **Is gateway**, save, then
**Copy access token**. That token is `COREIOT_TOKEN`. Do not create the two node devices by hand: the bridge
creates them (and their profiles) on first connect.

**2. Mosquitto user.** The `coreiot_bridge` block is already in [hub/mosquitto/config/acl](../mosquitto/config/acl)
(read `aquarium/v1/tank_01/#`, write `nodes/+/set/+`). Copy the ACL to the Pi and add the password, as in
[hub/mosquitto/README.md](../mosquitto/README.md#users):

```bash
cd ~/hub/mosquitto
docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 \
  mosquitto_passwd /mosquitto/config/passwords coreiot_bridge
sudo chown 1883:1883 config/passwords && sudo chmod 600 config/passwords
docker compose kill -s SIGHUP mosquitto
```

**3. The service.** From the repo root on the PC:

```powershell
ssh myraspberry@myraspberry "mkdir -p ~/hub/coreiot-bridge"
scp -r hub\coreiot-bridge\bridge hub\coreiot-bridge\compose.yaml hub\coreiot-bridge\Dockerfile hub\coreiot-bridge\requirements.txt hub\coreiot-bridge\.env.example myraspberry@myraspberry:~/hub/coreiot-bridge/
```

On the Pi: `cp .env.example .env`, fill `MQTT_PASSWORD` and `COREIOT_TOKEN`, then

```bash
cd ~/hub/coreiot-bridge && docker compose up -d --build && docker compose logs -f bridge
```

Expected log: `connected to Mosquitto`, `connected to CoreIOT app.coreiot.io:1883`. In CoreIOT, the two devices
appear under Devices, with values in **Latest telemetry** and **Attributes → Client attributes**.
The watchdog already lists `coreiot-bridge-bridge-1` ([hub/scripts/ensure_containers.sh](../scripts/ensure_containers.sh)).

## Then, on CoreIOT

- **Alarm rules** (Device profiles → `AquaNode` → Alarm rules), matching the HA automation `jarvis_aquarium_alert`:
  - `Overflow`, Critical: `overflow` = true. Clear when it is false.
  - `Water temperature`, Major: `water_temperature_c` < 22 or > 31. The numbers are also good as server attributes so the dashboard can change them.
  - `Temperature sensor`, Major: `temperature_ok` = false.
  - `Distance sensor`, Warning: `distance_ok` = false.
  - `Command refused`, Warning (optional): `cmd_error` is not empty.
  - `Node offline`, Major: attribute `node_status` = `offline` (sent when the node's LWT fires). If the whole Pi
    goes down nothing is sent, so also set the device's server attribute `inactivityTimeout` (ms, for example
    `60000`) and watch the `active` flag.
- **Rule chain**: Root Rule Chain is enough to save telemetry and attributes and to create alarms. Add a notification
  node (email/Telegram/Slack) on "Alarm Created" if you want phone alerts.
- **Dashboard**: time-series chart (`water_temperature_c`, `room_temperature_c`), gauge (`distance_cm`/`below_full_cm`),
  LED (`overflow`), cards (`wc_phase`, `cmd_error`), sliders/knobs for pumps and fan (RPC `setPumpIn` / `getPumpIn`,
  etc.), a switch for `setFanMode`, buttons that send `waterChange`, and an alarm table.

## OTA (T14)

When `AQUANODE_ACCESS_TOKEN` is set, the bridge also handles OTA updates (full guide: [docs/ota.md](../../docs/ota.md)).

- It watches the AquaNode's `fw_*` shared attributes on `v1/gateway/attributes`. It also asks for them on
  `v1/gateway/attributes/request` each time the device connects.
- It also reads them every `OTA_POLL_S` (default 60 s, 0 = off) over the HTTP device API. CoreIOT can stop pushing
  them to the gateway: on 2026-12-13, after the AquaNode rebooted a few times in a row, assignments stayed at
  `INITIATED` while telemetry and RPC still worked. An assignment the node already runs, or one overridden by a flash
  from the Pi page, is not run again. One that arrives while a pump, a water change or the overflow probe is active
  waits for the next poll instead of failing. Each skip is logged once with its reason.
- It downloads the assigned package with the device token, checks its size and checksum, and keeps it in `data/ota/`.
- It serves the package at `https://<pi>:8443/fw/<title>-<version>.bin`. Port 8443 is published on `OTA_BIND_IP` only,
  with a certificate from `tools/make_ota_ca.sh` in `certs/`.
- It publishes `set/ota` and forwards `nodes/<id>/ota|fw` as `fw_state`, `fw_error`, `fw_progress`,
  `current_fw_title` and `current_fw_version`. These are sent at once, not rate-limited.
- No `UPDATED` or `FAILED` within `OTA_TIMEOUT_S` (default 600 s) gives `FAILED` / `TIMEOUT`.

## Jarvis

Voice stays on the gateway WebSocket; CoreIOT never carries audio. Jarvis keeps reading Home Assistant. To let Jarvis
use CoreIOT instead, add gateway tools calling the CoreIOT REST API (`/api/plugins/telemetry/DEVICE/{id}/values/timeseries`,
`/api/plugins/rpc/twoway/{id}`), which needs a CoreIOT user login or API key. Not done yet.

## Test

```powershell
cd hub\coreiot-bridge
python -m unittest discover -s tests -v
```
