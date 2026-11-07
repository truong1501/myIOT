# Aquarium web dashboard (hub service)

A Flask + Waitress app that runs in Docker on the Pi, at `~/hub/aquarium-web`. It listens on `<PI_LAN_IP>:8080` and asks for Basic auth (`admin` / `WEB_PASSWORD`).

What it does:

- **Live view:** water temperature, water level, overflow, fan and pumps. Data comes from the AquaNode `state`, `settings` and `status` topics.
- **Light schedule:** on and off times for Tuya lights (HA `light.*` / `switch.*`). It switches only at the scheduled times, so if you flip a light by hand in HA, that state holds until the next scheduled time. On startup, or after you edit the schedule, the current schedule is applied straight away. The schedule is saved in `data/lights.json`, with at most 10 entries.
- **Water change, manual pumps, tank settings:** each one is sent to the node as an MQTT `set/<name>`. The ESP32 checks safety itself; the dashboard waits up to 4 s for `state.cmd` and shows any refusal reason.

| Route | Purpose |
| --- | --- |
| `GET /`, `GET /api/status` | page, cached node state + schedule |
| `POST /api/node/control`, `/api/node/water_change`, `/api/node/settings` | commands → `set/*` (200 / 409 refusal / 504 no reply / 503 offline) |
| `GET /api/ha/lights`, `PUT /api/lights`, `POST /api/lights/switch` | HA light list, save schedule, switch now |

| File | Role |
| --- | --- |
| `app.py` | Flask routes, the `NodeStore` cache (threading.Condition), the paho-mqtt client, HA REST calls |
| `lights.py` | schedule parsing and validation, plus `LightScheduler`, which is edge-triggered and ticks every 20 s |
| `test_lights.py` | unittest with a fake clock |

## Deploy (from the PC; the Pi is `myraspberry@myraspberry`)

1. Copy the folder:

   ```powershell
   scp -r modules\aquarium\web myraspberry@myraspberry:~/hub/aquarium-web
   ```

2. Create the broker user `aquarium_web`. The ACL already contains it; see [hub/mosquitto/README.md](../../../hub/mosquitto/README.md#users).

3. Create a Home Assistant long-lived token: **Profile → Security → Long-lived access tokens**.

4. Configure and start the service:

   ```bash
   cd ~/hub/aquarium-web
   cp -n .env.example .env && nano .env     # WEB_PASSWORD, MQTT_PASSWORD, HA_TOKEN
   mkdir -p data
   docker compose up -d --build
   docker compose logs --tail=30 web        # expect "MQTT connected" and "serving on :8080"
   ```

5. Open `http://192.168.1.7:8080/`.

The container runs as UID 1000. If your Pi user has a different UID, run `sudo chown 1000 data`.

The watchdog (`hub/scripts/ensure_containers.sh`) restarts the `aquarium-web-web-1` container if it stops.

## First use

1. Fill the tank to the level you want as "full", then go to **Tank settings → Current level = full**.
2. Dip the overflow probe in water and read its mV value. Set **Overflow threshold** halfway between the dry and wet readings.
3. In **Light schedule → Load list**, pick a light, press **Add**, set the times, then **Save schedule**.
4. Try **Drain only 1 cm** and watch it before you run a real water change.

## Test

```bash
python -m unittest test_lights
```

MQTT on 1883 and the web on 8080 are not encrypted. Keep them on the LAN and don't open these ports to the Internet.
