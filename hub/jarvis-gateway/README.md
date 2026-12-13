# Jarvis gateway (hub service)

A Python 3.13 asyncio WebSocket server that sits between the Jarvis device (or the PC client) and the realtime voice model. It also runs the assistant's tools. It is deployed with Docker, compose project `jarvis`, on the Pi at `~/hub/jarvis-gateway`.

How a voice session works, end to end: [modules/jarvis-device/docs/jarvis.md](../../modules/jarvis-device/docs/jarvis.md).

```
compose.yaml       gateway (+ xiaozhi-bridge with --profile xiaozhi); binds PI_LAN_IP / PI_TAILSCALE_IP :8765
Dockerfile         python:3.13-slim, CMD python gateway/main.py
gateway/           the service (below)
config/            config.yaml (live, mounted read-only) + config.example.yaml
tests/             pytest suite (190 tests, no network)
tools/             one-off scripts: HA automation setup, entity listing, latency benchmarks, Xiaozhi lockdown
data/              ON THE PI: memory.json, notes.json, ms_todo.json, learned_profile.md, watchdog log
.env               ON THE PI: secrets (below)
```

## Code map

| File | Role |
| --- | --- |
| `gateway/main.py` | Entry point. Loads config and env, checks the Bearer token, routes `/` to a voice session and `/panel` to `panel.py`. Holds the OpenAI Realtime `Bridge` |
| `gateway/gemini_live.py` | Gemini Live bridge with the same device protocol. This is the default (`provider: gemini`) |
| `gateway/tools.py` | Tool schemas and handlers: HA devices and sensors, memory, time, gold, weather, notes, todo, calendar, morning brief, scenes, timers, face, aquarium screen, PC, music, big model, web search |
| `gateway/panel.py` | `/panel`: device states for the screen, today's list, device switching with confirmation, presence light, daily water-level delta (`DailyLevel`) |
| `gateway/memory.py`, `notes.py` | JSON stores in `data/` |
| `gateway/learning.py` | After a session, the big model rewrites `data/learned_profile.md` |
| `gateway/ms_todo.py` | Microsoft To Do through Graph. Log in once: `docker compose run --rm -it gateway python gateway/ms_todo.py login` |
| `gateway/music.py` | yt-dlp search, then calls the PC agent over HTTP |
| `gateway/emotions.py` | Maps Vietnamese keywords to a face emotion |
| `gateway/mcp_bridge.py` | Second entry point: an MCP server for the Xiaozhi cloud, exposing a reduced tool set |

## Config

`config/config.yaml` has these keys:

- **Model choice:** `provider`, model and voice keys, `big_model_daily_limit`, `silence_ms`.
- **Persona:** `instructions` (the Vietnamese system prompt), `tone`, `profile`.
- **Integrations:** `todo_entity`, `calendars`, `brief_location`, `presence_light`, `water_level_sensor`, `scenes`.
- **`devices`:** the allowlist of Home Assistant entities the model may touch. Each entry takes:
  - names come from Home Assistant's `friendly_name` (rename the device in HA); `name` overrides it, `fallback_name` is used only while HA gives none;
  - `critical: true`: turning it off needs a spoken confirmation;
  - `readonly`;
  - `panel: false`: not on the aquarium page;
  - devices without `panel: false` are buttons on the aquarium page (at most 3); `control: true` puts one on "Xem thêm" (at most 8, in config order);
  - `turns_off: [entity, …]`: a pseudo-device (e.g. `jarvis.pumps_off`) that only turns those off, "on" while any runs;
  - `step` (with `min`, `max`): a `number.*` shown as a -/+ stepper (AquaNode fan duty);
  - `voice: false`: screen only, the model never sees it;
  - `confirm_on: true`: turning it on needs a confirmation (spoken, or the dialog on the screen);
  - `max_on_s`: the gateway turns it off again after this many seconds (lost if the gateway restarts);
  - `on_value`: for a `number.*` entity (AquaNode pump duty), the value "on" sets; "off" sets 0;
  - `options` (`value: name`): for a `select.*` entity (AquaNode fan mode), the button steps through them; keep it `voice: false`;
  - never list the socket that powers the AquaNode (or the Pi) as switchable: `readonly: true` at most;
  - `role`: `water`, `room_temperature` or `room_humidity`.

Env (`.env` on the Pi; names only):

| Name | Purpose |
| --- | --- |
| `GATEWAY_TOKEN` | Bearer token the device and clients must send |
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | model providers (OpenAI is also used for `web_search`) |
| `HA_URL`, `HA_TOKEN` | Home Assistant REST |
| `MUSIC_AGENT_URL`, `MUSIC_AGENT_TOKEN` | PC agent on Tailscale :8766 |
| `MS_TODO_CLIENT_ID` | Microsoft To Do app id |
| `XIAOZHI_MCP_ENDPOINT` | optional Xiaozhi bridge |
| `PI_LAN_IP`, `PI_TAILSCALE_IP` | compose bind addresses. They default to `192.168.1.7` / `100.114.77.19` |
| `GATEWAY_HOST/PORT/CONFIG/MEMORY` | set by compose |

When you run the gateway on a PC (`python gateway/main.py`), it also reads `~/.jarvis.env`.

## Deploy

```powershell
scp -r hub\jarvis-gateway\gateway hub\jarvis-gateway\config hub\jarvis-gateway\compose.yaml hub\jarvis-gateway\Dockerfile myraspberry@myraspberry:~/hub/jarvis-gateway/
ssh myraspberry@myraspberry "cd ~/hub/jarvis-gateway && docker compose up -d --build && docker compose logs --tail=20 gateway"
```

Xiaozhi bridge: `docker compose --profile xiaozhi up -d`.

## Tests and tools

```powershell
cd hub\jarvis-gateway
python -m pytest tests                      # needs: pip install -r tests\requirements.txt
python tools\list_ha_entities.py            # reads ~/.jarvis.env
python tools\setup_ha_fan.py --on 27.8 --off 26
```
