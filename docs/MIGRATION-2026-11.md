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

## Left to do (in order)

### 1. You: reflash AquaNode and switch its MQTT user

The board keeps its MQTT user in NVS, so reflashing alone does not change it. Pick one of these:

- **Web page:** open `http://<board IP>/` → Network, set user `aquanode_01` with the password from `modules/aquarium/firmware/include/secrets.h`, save, then reflash:

  ```powershell
  scripts\flash.ps1 aquarium -Port COMx -Monitor
  ```

- **Factory reset:** reflash, then hold BOOT for 5 s. All settings come back from `secrets.h`, including Wi-Fi and the admin password. Tank settings are lost; they are not set yet anyway.

Expected result: serial shows `mqtt=connected`, and HA gets the device **AquaNode** with `sensor.aquanode_*`.

Also reflash the Jarvis device (`scripts\flash.ps1 jarvis-device -Port COMx`). Its behaviour is unchanged; this just builds from the new layout.

### 2. Clean up HA (I can do this after step 1)

```bash
# on the Pi: clear the old retained discovery (device id hcsr04_2064a4da3bd8), as aquanode_01
for c in sensor/raw sensor/median sensor/water_temperature sensor/level_mv binary_sensor/overflow \
         sensor/fan sensor/water_change number/pump_in number/pump_out; do
  t="homeassistant/${c%%/*}/hcsr04_2064a4da3bd8/${c#*/}/config"
  docker exec mosquitto-mosquitto-1 mosquitto_pub -u aquanode_01 -P '<pw>' -r -n -t "$t"
done
```

Then:

- Recreate the automations against the new sensor: `python tools/setup_ha_fan.py` and `python tools/setup_ha_alerts.py`, run in `hub/jarvis-gateway` on the PC.
- Delete the old automations: `DELETE /api/config/automation/config/ai_api_aquarium_fan` and `.../ai_api_aquarium_alert`.
- In HA → Settings → Devices, delete the leftover "Aquarium node" and "HC-SR04 bench" devices and the orphaned `sensor.hc_sr04_bench_*` entities.

### 3. Remove the old broker users

After `aquanode_01` is connected:

```bash
cd ~/hub/mosquitto
docker run --rm --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd -D /mosquitto/config/passwords esp32_bench
docker run --rm --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd -D /mosquitto/config/passwords env_01
sudo install -o 1883 -g 1883 -m 600 /tmp/myiot-stage/hub/mosquitto/config/acl config/acl   # the final ACL from the repo
docker compose kill -s SIGHUP mosquitto
```

### 4. PC cleanup (optional, once everything works)

Delete `~/.ai_api.env`, `~/.venvs/ai_api` and `%LOCALAPPDATA%\ai_api`.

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
