# Aquarium web page (hub service)

A Flask + Waitress app that runs in Docker on the Pi, at `~/hub/aquarium-web`. It listens on `<PI_LAN_IP>:8080`.
It is the one place for the hub's settings, written for someone who does not flash firmware or edit files on the Pi.
Tank details and pump/fan control stay on the AquaNode's own page.

**Login:** `admin` / `admin` at first. The page does not force a change; a banner suggests it, and **Tài khoản đăng
nhập** at the bottom changes the user name and/or password (at least 4 characters). They are stored hashed in
`data/auth.json`; delete that file to go back to `admin` / `admin`.

What the page has:

- **Tổng quan:** water temperature, AquaNode online/offline, its firmware version, a link to its page (from the IP it
  publishes on `nodes/<id>/fw`, firmware ≥ 1.4.4), and an overflow warning. Data comes from MQTT `state`, `status`, `fw`.
- **Ổ cắm:** state of the five Tuya sockets from Home Assistant, read only.
- **Lịch tự động:** on/off times for the aquarium light, CO2 and other HA `light.*` / `switch.*`. It switches only at
  the scheduled times, so a manual change holds until the next one. The filter, the heater and the IoT power socket
  (`SCHEDULE_BLOCKED`) can never be scheduled or switched from here. Saved in `data/lights.json`, at most 10 entries.
- **Dữ liệu và AI:** the aqua-ai data (mounted read only from `~/hub/aqua-ai/data`): last prediction (+30/+60 min,
  anomaly), the model's RMSE against "keep the current value", a water/room temperature chart for chosen local days
  (at most 62 days, averaged to ≤ 720 points) and a CSV export of the same days (`time_local` column), the list of
  aqua-ai files (dataset, model, predictions, monthly archives) and the test plot. Only the files aqua-ai's own
  download page (`web.py`, port 8090) offers can be fetched; that page stays for the Mac training script.
- **Nạp firmware:** drop a signed AquaNode image; it is checked here (`fw_upload.py`) and handed to coreiot-bridge,
  which runs its usual OTA job (docs/ota.md, "Flash from the Pi page"). Needs `~/hub/coreiot-bridge/data/ota/local`.
- **Trợ lý Jarvis:** provider (Gemini Live / OpenAI Realtime), models, voices, tone, the system prompt, the
  hand-written profile, the memory list and the learned profile. Written to `jarvis-gateway/config/config.yaml`
  (comments and other keys kept; previous file as `config.yaml.bak-web`), `data/memory.json`,
  `data/learned_profile.md`.
- **Khoá API và token:** Gemini, OpenAI, Home Assistant, CoreIOT gateway, AquaNode device token, each with a line on
  what it is for and where to get it. Shown as `••••` + last 4 characters; **Thay** writes the new value into every
  service's `.env` that uses it (previous file in `data/backups/<service>.env.bak`). Values never reach the browser.
- **Áp dụng thay đổi:** after a save, only the service concerned is restarted, and the outcome is shown.

How the restart works: the container has no Docker access. It writes `data/apply/<service>.request`; on the Pi the
systemd `--user` path unit `aquarium-web-apply.path` runs `deploy/apply.sh`, which recreates `jarvis`
(gateway + xiaozhi bridge), `coreiot` or `web` (nothing else) and writes `data/apply/<service>.result`.
aqua-ai needs no restart: its timers read `.env` on every run.

| Route | Purpose |
| --- | --- |
| `GET /`, `GET /api/status` | page; node basics, sockets, schedule + recent switching, account, restart results |
| `GET /api/devices`, `PUT /api/schedule`, `POST /api/schedule/switch` | schedulable devices, save schedule, switch one now |
| `GET/PUT /api/jarvis` | Jarvis settings |
| `GET /api/secrets`, `PUT /api/secrets/<id>` | masked list, replace one value |
| `PUT /api/account` | `{"user", "password"}` (empty password = keep) |

| File | Role |
| --- | --- |
| `app.py` | Flask routes, MQTT cache of the node, Home Assistant calls |
| `lights.py` | schedule validation and the edge-triggered `LightScheduler` (ticks every 20 s) |
| `ai_data.py` | read-only aqua-ai data: file list, model summary, date-range chart and CSV |
| `auth.py`, `secrets_store.py`, `jarvis_settings.py`, `apply.py` | login, tokens, Jarvis files, restart requests |
| `deploy/apply.sh`, `deploy/aquarium-web-apply.*`, `deploy/install_apply.sh` | host-side restart helper |
| `test_lights.py`, `test_settings.py` | unittest, no network |

## Deploy (from the PC; the Pi is `myraspberry@myraspberry`)

1. Copy the folder (keeps `.env` and `data/` on the Pi):

   ```powershell
   scp -r modules\aquarium\web\* myraspberry@myraspberry:~/hub/aquarium-web/
   ```

2. Create the broker user `aquarium_web` (first install only). The ACL already contains it; see
   [hub/mosquitto/README.md](../../../hub/mosquitto/README.md#users).

3. Configure and start the service. `HA_TOKEN` may stay empty and be set on the page.

   ```bash
   cd ~/hub/aquarium-web
   cp -n .env.example .env && nano .env     # MQTT_PASSWORD (HA_TOKEN optional)
   mkdir -p data
   docker compose up -d --build
   docker compose logs --tail=30 web        # expect "MQTT connected" and "serving on :8080"
   sh deploy/install_apply.sh               # once: the restart helper (systemd --user, no sudo)
   ```

   The compose file mounts `../jarvis-gateway/{.env,config,data}`, `../coreiot-bridge/.env` and `../aqua-ai/.env`.
   They must exist before `up` (Docker would create a missing one as an empty directory).

4. Open `http://192.168.1.7:8080/` and log in with `admin` / `admin`.

The container runs as UID 1000. If your Pi user has a different UID, run `sudo chown 1000 data`.

The watchdog (`hub/scripts/ensure_containers.sh`) restarts the `aquarium-web-web-1` container if it stops.

## Test

```bash
pip install -r requirements.txt
python -m unittest test_lights test_settings
```

The page is plain HTTP on the LAN and can change every token of the hub: keep port 8080 off the Internet, and change
the factory password.
