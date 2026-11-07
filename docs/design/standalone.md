# Design: running modules without the Raspberry Pi

The goal is that each module works on its own, and plugging it into the hub adds features.

## AquaNode: already standalone

| Feature | Without the hub |
| --- | --- |
| Safety interlocks, fan curve, water change | yes, on the ESP32 |
| Settings, manual control | yes, on the on-board web page `http://<ip>/` or the AP `AquaNode-XXXX` |
| Home Assistant entities, history, automations | no (HA lives on the Pi) |
| Dashboard and light schedule | no (`aquarium-web` is a hub service) |
| Jarvis voice control | no |

Still missing:
- **NTP:** without it, `observed_at_utc` stays `null`, and there can be no local schedules.
- **A small local log** of the last N events, so you can see what happened while the hub was down.

## Jarvis: why "no Pi" means "a gateway somewhere"

The device is a thin client. Voice works only through the gateway: tools, prompt, memory and the model session all live there. Talking to Gemini Live straight from the ESP32 is technically possible, because the S3 with 8 MB of PSRAM can run TLS and audio together. We **reject that for now**:

| Concern | Detail |
| --- | --- |
| API key on the chip | Anyone with the board can dump the flash, unless flash encryption and secure boot are on. Ephemeral tokens would need a server to mint them, and that server is a gateway |
| About 20 tools are Python | HA, MS To Do (OAuth refresh), memory, learning, web search, music through the PC, notes, calendar. Rewriting them in C++ is large; only time, alarms, weather and direct HA REST calls are realistic |
| HA and the broker are on the Pi too | Without the Pi, most device-control tools would have nothing to call |
| RAM and CPU | TLS (about 40–50 KB of internal heap), audio rings, LovyanGFX, the web server and MQTT all at once is tight. The internal RAM is the limit, not the PSRAM |

**So the plan is:**

1. **The gateway runs anywhere.** It already runs on a PC (`python gateway/main.py`, with `~/.jarvis.env`). It could also run on a cheap VPS. The device only needs `GATEWAY_HOST` and the token, both configurable through Round 3's web config.
2. **Discovery** via mDNS (`_jarvis._tcp`), with a configured address as the fallback, so moving the gateway doesn't mean reflashing.
3. **A degraded mode when the gateway is unreachable:**
   - the clock keeps running;
   - **alarms** keep ringing (device-only, Round 2);
   - the room sensor keeps working (if a broker is reachable);
   - the local web config stays available;
   - the screen shows "offline".
4. **Optional later:** a "direct HA" path for a handful of panel switches, which calls the HA REST API from the device when HA is reachable without the gateway.

## Broker without the Pi

Mosquitto is small. It can run on the PC (Docker Desktop) or on any always-on box. Both nodes take the broker address from their config (AquaNode: NVS, set on its web page; Jarvis: `secrets.h` today, NVS after Round 3). Nothing else in the firmware depends on the Pi.
