# Architecture

Diagram: [diagrams/system-overview.html](diagrams/system-overview.html).

## Machines

| Machine | Address | Runs |
| --- | --- | --- |
| Raspberry Pi 4 (`myraspberry`) | LAN `192.168.1.7`, Tailscale `100.114.77.19` / `myraspberry` | Docker: `mosquitto`, `homeassistant`, `jarvis` (gateway + optional xiaozhi bridge), `aquarium-web`; cron watchdog |
| AquaNode (YOLO UNO ESP32-S3 or ESP32 NodeMCU) | DHCP on the LAN; AP `AquaNode-XXXX` → `192.168.4.1` when Wi-Fi fails | `modules/aquarium/firmware` |
| Jarvis device (ESP32-S3 DevKitC N16R8) | DHCP on the LAN | `modules/jarvis-device/firmware` |
| Windows PC | Tailscale | `modules/jarvis-device/pc/agent` (music/PC control), `pc/client` (voice from the PC mic) |

SSH: `ssh myraspberry@myraspberry`. Pi layout:

```
~/hub/mosquitto/        compose.yaml, config/{mosquitto.conf,acl,passwords}, data/
~/hub/jarvis-gateway/   compose.yaml, Dockerfile, gateway/, config/, data/ (memory, notes, ms_todo, learned profile), .env
~/hub/aquarium-web/     compose.yaml, Dockerfile, app.py, ..., data/lights.json, .env
~/hub/scripts/ensure_containers.sh   cron */2: starts any stopped hub container
~/docker/homeassistant/ Home Assistant config (not managed from this repo)
```

## Ports

| Port | Where | Who uses it |
| --- | --- | --- |
| 1883/tcp | Pi LAN IP | MQTT, password + ACL, no TLS (`hub/mosquitto`) |
| 8123/tcp | Pi | Home Assistant UI + REST API |
| 8765/tcp | Pi LAN + Tailscale IP | Jarvis gateway WebSocket: `/` voice session, `/panel` screen data (Bearer token) |
| 8080/tcp | Pi LAN IP | Aquarium web dashboard (Basic auth) |
| 8766/tcp | PC Tailscale IP | PC agent: music, lock, open app (Bearer token) |
| 80/tcp | AquaNode | On-board config web (Basic auth `admin`) |

## Data flow

1. **AquaNode** samples the HY-SRF05 (500 ms), DS18B20 (2 s) and the overflow probe (1 s), runs the safety
   interlocks, the fan curve and the water-change state machine **on the chip**, and drives three D4184 PWM outputs.
2. It publishes telemetry/state/settings to **Mosquitto** as `aquanode_01` and announces 9 entities with HA
   MQTT Discovery. Commands come back on `nodes/<id>/set/<name>`; results show up in `state.cmd`.
3. **Home Assistant** (`ha_01`) turns that into `sensor.aquanode_*`, `number.aquanode_pump_*`, and controls the
   Tuya sockets (lights, filter, fan socket) itself.
4. **aquarium-web** (`aquarium_web`) is a Flask dashboard: caches node state from MQTT, sends commands, and
   switches lights on a schedule through the HA REST API.
5. **Jarvis device** opens a WebSocket to the **gateway** when the button is pressed; the gateway bridges
   PCM audio to Gemini Live (or OpenAI Realtime) and runs ~20 tools — most call the HA REST API
   (devices, sensors, todo, calendar), others call weather/gold/web search or the PC agent. A second socket,
   `/panel`, feeds the clock/aquarium screens without opening a billed model session.
6. Jarvis also publishes room temperature/humidity over MQTT as `jarvis_01` (`sensor.jarvis_room_*`).

```
 sensors ─► AquaNode ──MQTT──► Mosquitto ◄──MQTT── Home Assistant ──► Tuya sockets
              ▲  │ :80 web        ▲    ▲                 ▲ REST
              │  └ AP fallback    │    └─MQTT── aquarium-web (:8080) ─REST─┘
              │                   │
   Jarvis ────┼── MQTT room sensor┘
   device ────┴── WS :8765 ──► jarvis-gateway ──► Gemini Live / OpenAI · HA REST · PC agent :8766
```

## Standalone vs hub mode

| Lose… | AquaNode | Jarvis device |
| --- | --- | --- |
| Pi / broker | Keeps controlling the tank; local web on :80; no HA, no history, no dashboard | Clock still runs; no voice (gateway gone), no room sensor in HA |
| Wi-Fi | Opens `AquaNode-XXXX` AP after 20 s for setup; safety still runs | Offline clock only |
| Internet | Fully local | No voice (needs Gemini/OpenAI) |

Details and the plan to make Jarvis more independent: [design/standalone.md](design/standalone.md).

## Where secrets live

Never in git (see root `.gitignore`):

- `modules/*/firmware/include/secrets.h`: Wi-Fi, broker, admin password. These only seed NVS on AquaNode.
- `~/.jarvis.env` on the PC holds `GATEWAY_TOKEN` (read at build time by `gateway_token.py`), `MUSIC_AGENT_TOKEN` and the API keys used when the gateway runs on a PC.
- `.env` files next to each compose file on the Pi.
- `hub/mosquitto/config/passwords` exists only on the Pi.
