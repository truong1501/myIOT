# myIOT

Home IoT built from **modules** (ESP32 devices with their own firmware, web page and docs) and an optional **hub**
(a Raspberry Pi running the MQTT broker, Home Assistant and the Jarvis voice gateway). Each module runs on its own;
plugging it into the hub adds Home Assistant, voice control and history.

| Folder | What it is | Runs on |
| --- | --- | --- |
| [hub/](hub/README.md) | Pi core: [Mosquitto](hub/mosquitto/README.md), [Jarvis gateway](hub/jarvis-gateway/README.md), [CoreIOT bridge](hub/coreiot-bridge/README.md), watchdog | Raspberry Pi 4 (Docker) |
| [modules/aquarium/](modules/aquarium/README.md) | AquaNode: tank sensors, pumps, fan, water change; plus its web dashboard | YOLO UNO ESP32-S3 or ESP32 NodeMCU (+ optional Pi service) |
| [modules/jarvis-device/](modules/jarvis-device/README.md) | Jarvis: Vietnamese voice assistant device with screen, plus PC agent/client | ESP32-S3 DevKitC N16R8, Windows PC |
| [shared/boards/](shared/boards) | One copy of the custom `yolo_uno` PlatformIO board | — |
| [scripts/](scripts) | `flash.cmd` (build/upload a module), `run_host_tests.cmd` (AquaNode logic tests on the PC) | Windows |
| [docs/](docs) | System-wide docs, diagrams, design notes | — |
| [templates/yolouno-platformio/](templates/yolouno-platformio) | Upstream clone of `nhanksd85/YoloUNO_PlatformIO` (own `.git`, not tracked here) | — |
| `_archive/` | Bench captures, old diagrams, benchmark audio | — |

## Quick start

Building the whole system from zero, step by step with a check after each step (Vietnamese): [docs/QUICKSTART.md](docs/QUICKSTART.md).

**Flash a board** (PlatformIO; the VS Code extension installs it):

```powershell
scripts\flash.cmd aquarium -Monitor
scripts\flash.cmd jarvis-device
```

Or open [myIOT.code-workspace](myIOT.code-workspace) in VS Code: both firmware folders show up in the PlatformIO
sidebar with their own Build / Upload / Monitor. Each needs `include/secrets.h` (copy `secrets.example.h`).

**Run the tests**

```powershell
scripts\run_host_tests.cmd                                    # AquaNode pure logic (g++ or MSVC)
cd hub\jarvis-gateway; python -m pytest tests                 # Jarvis gateway
cd modules\aquarium\web; python -m unittest test_lights       # aquarium dashboard scheduler
```

**Deploy to the Pi** (`ssh myraspberry@myraspberry`, Tailscale): see [hub/README.md](hub/README.md).

## Docs

- [QUICKSTART.md](docs/QUICKSTART.md) — từ phần cứng tới CoreIOT, 10 bước có kiểm tra
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — what runs where, ports, data flow, standalone vs hub mode
- [MODULES.md](docs/MODULES.md) — module contract (`module.yaml`, MQTT node pattern), plugin roadmap
- [MQTT.md](docs/MQTT.md) — every topic, payload and broker user
- [Aquarium report](modules/aquarium/docs/aquarium.md) · [Jarvis report](modules/jarvis-device/docs/jarvis.md)
- [design/](docs/design) — alarm, standalone operation, web config, fan/pump control
- [known-issues.md](docs/known-issues.md) · [MIGRATION-2026-11.md](docs/MIGRATION-2026-11.md)
- Diagrams: [system overview](docs/diagrams/system-overview.html), [Jarvis voice session](docs/diagrams/jarvis-voice-session.html),
  aquarium diagrams in [modules/aquarium/docs/](modules/aquarium/docs)
