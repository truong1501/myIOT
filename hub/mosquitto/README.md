# Mosquitto broker (hub)

`eclipse-mosquitto:2.0.22` in Docker, compose project `mosquitto` (container `mosquitto-mosquitto-1`). The Pi path is `~/hub/mosquitto`.

The broker listens only on `${PI_LAN_IP}:1883`. Anonymous access is off; every client needs a password from the password file, and the [ACL](config/acl) limits what it can publish or subscribe to. Traffic is not encrypted, so keep it on the LAN. Topics and users are listed in [docs/MQTT.md](../../docs/MQTT.md).

```
compose.yaml          image, UID 1883, port, volumes
config/mosquitto.conf listener 1883, password_file, acl_file, persistence
config/acl            one block per user, kept in sync with each module.yaml
config/passwords      ON THE PI ONLY (hashes, gitignored)
data/                 retained messages / persistence (gitignored)
.env                  PI_LAN_IP=192.168.1.7
```

## Deploy / update

Run from the repo root on the PC:

```powershell
scp hub\mosquitto\compose.yaml hub\mosquitto\config\mosquitto.conf myraspberry@myraspberry:/tmp/
scp hub\mosquitto\config\acl myraspberry@myraspberry:/tmp/acl
```

Then on the Pi:

```bash
cd ~/hub/mosquitto
sudo install -o 1883 -g 1883 -m 600 /tmp/acl config/acl
cp /tmp/compose.yaml .
docker compose kill -s SIGHUP mosquitto     # reload acl + passwords without dropping clients
docker compose logs --tail=20 mosquitto
```

`config/` and `data/` belong to UID 1883 with mode 700, so use `sudo` to read or replace them.

## Users

Each user gets its own password. `mosquitto_passwd` asks for it twice. Without `-c`, it appends the user and leaves the others untouched.

```bash
cd ~/hub/mosquitto
docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 \
  mosquitto_passwd /mosquitto/config/passwords <user>
sudo chown 1883:1883 config/passwords && sudo chmod 600 config/passwords
docker compose kill -s SIGHUP mosquitto
```

To delete a user, use `mosquitto_passwd -D /mosquitto/config/passwords <user>` and remove its block from `config/acl`.

| User | Used by | Password stored in |
| --- | --- | --- |
| `aquanode_01` | AquaNode | `modules/aquarium/firmware/include/secrets.h` (seed), then the board's NVS (change it on the board's web page → Network) |
| `aquarium_web` | aquarium dashboard | `~/hub/aquarium-web/.env` |
| `jarvis_01` | Jarvis device | `modules/jarvis-device/firmware/include/secrets.h` |
| `ha_01` | Home Assistant | HA → Settings → Devices & services → MQTT |
| `coreiot_bridge` | CoreIOT bridge | `~/hub/coreiot-bridge/.env` |

## Home Assistant integration

In HA, add an **MQTT** integration with broker = the Pi's LAN IP, port `1883`, user `ha_01`. Don't use `localhost`: inside the HA container it means the container itself.

## Checks

```bash
docker compose ps
docker compose logs --since 10m mosquitto | grep -iE "denied|error"
# an anonymous client must be refused (a non-zero exit is the expected result)
docker compose exec mosquitto mosquitto_sub -h 127.0.0.1 -t 'aquarium/v1/tank_01/#' -W 3
```

PubSubClient connect results on the boards:
- `state=4` / `5`: wrong user, password or ACL.
- `-2`: TCP failed. Check the IP, the port and that the broker is running.

To stop the broker, run `docker compose stop`. Keep `data/` and `passwords`.
