# Hub (Raspberry Pi)

The hub is optional, but it is what links the modules together. Everything runs in Docker on the Pi 4. Reach it with:

```bash
ssh myraspberry@myraspberry
```

That uses Tailscale. On the LAN the Pi is `192.168.1.7`.

| Service | Folder here | Pi path | Container(s) | Port |
| --- | --- | --- | --- | --- |
| MQTT broker | [mosquitto/](mosquitto/README.md) | `~/hub/mosquitto` | `mosquitto-mosquitto-1` | 1883 |
| Jarvis voice gateway | [jarvis-gateway/](jarvis-gateway/README.md) | `~/hub/jarvis-gateway` | `jarvis-gateway-1`, `jarvis-xiaozhi-bridge-1` (profile `xiaozhi`) | 8765 |
| Aquarium dashboard | [../modules/aquarium/web/](../modules/aquarium/web/README.md) | `~/hub/aquarium-web` | `aquarium-web-web-1` | 8080 |
| CoreIOT bridge (gateway, RPC, OTA file server) | [coreiot-bridge/](coreiot-bridge/README.md) | `~/hub/coreiot-bridge` | `coreiot-bridge-bridge-1` | 8443 (OTA, LAN) |
| aqua-ai (forecast, anomaly, data page) | [aqua-ai/](aqua-ai/README.md) | `~/hub/aqua-ai` | systemd timers, not Docker | 8090 |
| Home Assistant | not managed here | `~/docker/homeassistant` | `homeassistant` | 8123 |
| Watchdog | [scripts/ensure_containers.sh](scripts/ensure_containers.sh) | `~/hub/scripts/` | cron | — |

## Watchdog

After a power cut, Docker once left the broker stopped even though it had a restart policy. Cron now runs this every 2 minutes:

```
*/2 * * * * $HOME/hub/scripts/ensure_containers.sh
```

It starts any container from its list that isn't running, and logs to `~/hub/jarvis-gateway/data/ensure_containers.log`. When a module adds a hub service, add that container to the list.

To stop a container on purpose, comment out the cron line first.

## Deploying a change

The Pi doesn't hold a git checkout. Copy the files that changed, then rebuild:

```powershell
scp -r hub\jarvis-gateway\gateway myraspberry@myraspberry:~/hub/jarvis-gateway/
ssh myraspberry@myraspberry "cd ~/hub/jarvis-gateway && docker compose up -d --build"
```

Never copy over the Pi's `.env`, `data/` or `config/passwords`; those exist only on the Pi.

## Backups

Before a risky change, back up the hub:

```bash
mkdir -p ~/backup-$(date +%F) && cd ~ && sudo tar czf ~/backup-$(date +%F)/hub.tgz hub
```

`sudo` is needed because the Mosquitto files belong to UID 1883.
