# Known issues and technical debt

Found during the November 2026 review. None of them blocks normal use.

## AquaNode firmware

| Issue | Where | Impact | Fix idea |
| --- | --- | --- | --- |
| `pulseIn` blocks for up to 30 ms every 500 ms | `src/main.cpp` `sample_distance` | Loop jitter. The web and MQTT pause briefly | RMT or an interrupt on ECHO |
| `WiFi.scanNetworks()` blocks during `/api/scan` | `src/web_portal.cpp` | The loop, including `control_tick`, stalls for a few seconds | Async scan (`scanNetworks(true)`) and polling |
| MQTT connect can block for about 2 s | `src/mqtt_bridge.cpp` | Same stall, during retries | Already bounded. Moving it to its own task would remove it |
| Every `set/fan` writes NVS | `src/control.cpp` `control_set` | Flash wear if HA spams it | Write only on change, or on a delay |
| No NTP | — | `observed_at_utc` is always `null`, and there can be no local schedules | `configTzTime` like the Jarvis firmware |
| `MQTT_HOST` must be IPv4 | `app_config.h` (`char[16]`), `valid_ipv4` | No hostnames or mDNS | Wider field + `WiFi.hostByName` |
| No minimum or kick-start pump/fan duty | `src/actuators.cpp` | Motors stall at low duty | See [design/actuators.md](design/actuators.md) |
| Board JSON reuses the M5Stack AtomS3 variant and sets `ARDUINO_USB_MODE` twice | `shared/boards/yolo_uno.json` | Harmless today | A proper variant if pin macros are ever needed |
| `scripts\flash.cmd` / `boards.json` only know the YOLO UNO, and still list the replaced board (`D8:3B:DA:A4:64:20`, now `F0:F5:BD:45:1B:54`) | `scripts/flash.ps1`, `scripts/boards.json` | Windows flash refuses the current YOLO UNO; NodeMCU (CH340, no USB serial number) cannot be matched | Update the serial; flash the NodeMCU with `pio run -e nodemcu32 -t upload` |
| Overflow threshold is a raw mV value per board | `overflow_mv` | Must be recalibrated after a board or probe swap | Dip-and-save button + hysteresis (designed, not built) |
| Level probe powered all the time | wiring | Track corrosion in tank water | Power it from a GPIO only while sampling, see [../modules/aquarium/docs/pcb-notes.md](../modules/aquarium/docs/pcb-notes.md) |
| Retained `status`/`settings` of replaced boards stay on the broker (`aquanode_2064a4da3bd8`, `hcsr04_*`, `environment`) | Mosquitto | The CoreIOT bridge ignores them; Home Assistant may keep stale devices | Publish empty retained messages to clear them |

## Jarvis

| Issue | Where | Impact |
| --- | --- | --- |
| Timers live in the model session | `gateway/tools.py` `set_timer` | Closing the session cancels them. For clock-time alarms use `manage_alarm`, which is stored on the device ([design/alarm.md](design/alarm.md)) |
| Hardcoded hub IPs | `secrets.h` `GATEWAY_HOST`, `compose.yaml` defaults, `pc_client.py` default URL | Moving the Pi means rebuilding the firmware. Fix: mDNS + NVS config |
| No web config / OTA on the device | firmware | Wi-Fi changes need a reflash. Fix: [design/web-config.md](design/web-config.md) |
| Aquarium logic in the core gateway | `tools.py`, `panel.py` | Can't turn the aquarium off as a module. Fix: gateway plugin ([MODULES.md](MODULES.md)) |
| `main.py` docstring says "OpenAI Realtime" only | `gateway/main.py` | Misleading; Gemini Live is the default provider |
| `ask_big_model` daily count is in memory | `tools.py` | A restart resets the limit |
| `music_agent.py` also does PC lock and app launch | `pc/agent` | The name undersells it. It could be renamed `pc_agent.py` later |

## Security (LAN-only by design)

- MQTT 1883, the aquarium web on 8080 and the AquaNode web on 80 are all plaintext with Basic or password auth. Never forward these ports.
- The gateway's port 8765 needs a Bearer token and is bound to the LAN and Tailscale addresses only.
- Real secrets (`secrets.h`, `~/.jarvis.env`) sit in a OneDrive-synced folder. They are gitignored, but OneDrive still uploads them. This was accepted when the repo layout was chosen.
- The git repo itself lives in OneDrive, which can corrupt `.git` if OneDrive syncs in the middle of a write. Don't run git while OneDrive shows "syncing", and keep the history small.
