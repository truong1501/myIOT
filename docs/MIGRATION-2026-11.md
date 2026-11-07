# Migration 2026-11: module layout and rename

This records what changed on 2026-11-07, what has already been done, and what is still left.

Backups on the Pi: `~/backup-2026-11-07/` holds `ai_api.tgz`, `aquarium-mqtt.tgz` and `crontab.txt`.
Repo snapshot from before the change: git commit `738674d`.

## Name map

| Old | New |
| --- | --- |
| `RaspberryPi/AI_API/` | `hub/jarvis-gateway/` (gateway, config, tests, tools) and `modules/jarvis-device/` (firmware, pc/agent, pc/client) |
| `RaspberryPi/AI_API/firmware/bringup` | deleted (it was a DHT22 → MQTT test; jarvis-device covers it) |
| `hcsr04_bench/` | `modules/aquarium/firmware/` (+ `web/` from `pi_web/`, `docs/`), `hub/mosquitto/` (from `broker/`), `docs/MQTT.md` |
| `YoloUNO_PlatformIO_template/` | `templates/yolouno-platformio/` (unchanged upstream clone) |
| AquaNode `device_id` `hcsr04_<mac>` | `aquanode_<mac>` |
| HA device "Aquarium node" + `sensor.hc_sr04_bench_*` / `*_2` / `sensor.aquarium_node_*` | device "AquaNode", `*.aquanode_<key>` (fixed through `default_entity_id`) |
| MQTT users `esp32_bench`, `web_01`, `env_01` | `aquanode_01`, `aquarium_web`, (removed) |
| Pi `~/ai_api`, project `ai_api` | `~/hub/jarvis-gateway`, project `jarvis` (`jarvis-gateway-1`, `jarvis-xiaozhi-bridge-1`) |
| Pi `~/aquarium-mqtt`, project `aquarium-mqtt` | `~/hub/mosquitto`, project `mosquitto` (`mosquitto-mosquitto-1`) |
| — | `~/hub/aquarium-web` (new deploy, `aquarium-web-web-1`, :8080) |
| cron `$HOME/ai_api/ensure_containers.sh` | `$HOME/hub/scripts/ensure_containers.sh` |
| PC `~/.ai_api.env`, `~/.venvs/ai_api`, `%LOCALAPPDATA%\ai_api` | `~/.jarvis.env`, `~/.venvs/jarvis`, `%LOCALAPPDATA%\myIOT\...` |
| Startup shortcut "AI Assistant" | "Jarvis agent" |
| HA automations `ai_api_aquarium_fan`, `ai_api_aquarium_alert` | `jarvis_aquarium_fan`, `jarvis_aquarium_alert` |

## Found during the migration

- **HA was already reading dead sensors.**
  - What Jarvis read: `config.yaml` and both HA automations pointed at `sensor.hc_sr04_bench_water_temperature` and `sensor.hc_sr04_bench_distance_median`.
  - What HA showed: both were `unavailable`. The live values were on `..._2` duplicates, created when the board's discovery changed.
  - Effect: the Jarvis aquarium screen and both automations had no data.
  - Fix: the fixed `default_entity_id` stops this from happening again.
- **The live broker ACL was older than the repo.** `esp32_bench` could not publish `state` or `settings`, and `ha_01` could not send `set/*`. The new ACL fixes both.
- **The AquaNode board reports `overflow: true`.** The probe reads about 2700 mV against the 1500 mV threshold, and `full_distance_cm` is 0, so pump IN is locked. Check the probe and threshold, then set the full level (see [aquarium web → First use](../modules/aquarium/web/README.md#first-use)).

## Done

| Step | Result |
| --- | --- |
| Repo restructure, build fixes, docs | Both firmware projects build. Tests pass: host 3/3, gateway pytest 190, web unittest 5 |
| Pi backup | `~/backup-2026-11-07/` |
| Broker users `aquanode_01`, `aquarium_web` added. Transitional ACL (new users + `esp32_bench`) | Reloaded with SIGHUP, no client dropped |
| Pi switchover to `~/hub/*`, new compose projects, cron path | All containers up. `esp32_bench`, `ha_01` and `jarvis_01` reconnected. Gateway listening on 192.168.1.7 and 100.114.77.19:8765, Xiaozhi bridge connected |
| aquarium-web deployed | `http://192.168.1.7:8080/`, user `admin`. The password was generated on the Pi; read it with `ssh myraspberry@myraspberry grep WEB_PASSWORD ~/hub/aquarium-web/.env`. It reuses the gateway's HA token |
| PC: `~/.jarvis.env` (copy of `.ai_api.env`), new `~/.venvs/jarvis` (same 35 packages), agent restarted from `modules/jarvis-device/pc/agent`, Startup shortcut "Jarvis agent", old `RaspberryPi/` folder removed | Agent answers on Tailscale :8766 (401 without token, as expected); pytest 190 in the new venv |

## Completed after the reflash (2026-11-07, 12:20–12:40)

| Step | Result |
| --- | --- |
| **Incident: firmwares swapped.** The docs used COM5 for aquarium and COM6 for Jarvis as examples, but on this PC it is the other way round, so AquaNode ended up on the Jarvis board and Jarvis on the tank board. For about 4 minutes the tank board ran no AquaNode safety logic (pumps undriven, fan pin toggled by the I2S clock) | AquaNode reflashed to the tank board (COM6). `flash.ps1` now identifies boards by USB serial (`scripts/boards.json`): without `-Port` it finds the right board, and it refuses a port that belongs to the other one |
| **Bug: broker password for `aquanode_01` had a trailing `
`** (piped from Windows Python) | Reset without it; the tank board connects as `aquanode_01` |
| AquaNode MQTT password in NVS | It had been changed to `aquanode_01` on the web page with a blank password field, which keeps the old one. Set through `/api/network` |
| Old retained discovery (`hcsr04_2064a4da3bd8`, `hcsr04_4882c0bd9e7c`) cleared | The "Aquarium node" and "HC-SR04 bench" devices, and every `sensor.hc_sr04_bench_*` / `*_2` / `aquarium_node_*` entity, are gone |
| HA automations recreated with `tools/setup_ha_fan.py` and `setup_ha_alerts.py` (default thresholds, same as before); old `ai_api_*` deleted | `automation.quat_ho_ca_theo_nhiet_do_jarvis`, `automation.canh_bao_ho_ca_jarvis` on `sensor.aquanode_water_temperature` |
| `esp32_bench` and `env_01` deleted, final ACL installed | Broker users: `aquanode_01`, `aquarium_web`, `jarvis_01`, `ha_01`; no denials |

## Finished (12:45)

- The Jarvis board's upload kept failing because a serial monitor was holding the port open. Once it was closed, `scriptslash.cmd jarvis-device` found the board and flashed it. The board is back on `jarvis_01`.
- The temporary devices from the swap are gone: the second AquaNode (`aquanode_8cb54d8fee68`, plus its retained status and settings) and the second Jarvis room sensor (`jarvis_2064a4da3bd8`).
- HA now has exactly one **AquaNode** device (`*.aquanode_*`) and one **Jarvis** device (`sensor.jarvis_room_*`), with no `_2` duplicates. aquarium-web shows only `aquanode_2064a4da3bd8`.

Tip: close any serial monitor before flashing. A port held open looks like "Could not open COMx, the port doesn't exist".

## Still open

1. **Overflow probe** reads about 2700 mV against the 1500 mV threshold, so pump IN stays locked. Check the probe and threshold, then set the full level.
2. **PC cleanup (optional):** delete `~/.ai_api.env`, `~/.venvs/ai_api` and `%LOCALAPPDATA%i_api`.

## Rollback

```bash
# Pi
cd ~/hub/jarvis-gateway && docker compose --profile xiaozhi down; cd ~/hub/mosquitto && docker compose down
cd ~/hub/aquarium-web && docker compose down
mv ~/hub ~/hub.failed && cd ~ && sudo tar xzf ~/backup-2026-11-07/ai_api.tgz && sudo tar xzf ~/backup-2026-11-07/aquarium-mqtt.tgz
crontab ~/backup-2026-11-07/crontab.txt
cd ~/aquarium-mqtt && docker compose up -d; cd ~/ai_api && docker compose --profile xiaozhi up -d
```

For the repo, `git checkout 738674d` gives you the old tree.
