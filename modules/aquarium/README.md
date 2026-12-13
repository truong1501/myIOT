# Aquarium module (AquaNode)

An aquarium controller that works on its own, built on a YOLO UNO (ESP32-S3) or an ESP32 NodeMCU, with an optional dashboard on the hub.

| Part | Folder | Docs |
| --- | --- | --- |
| Firmware | [firmware/](firmware) | [firmware/README.md](firmware/README.md): pins, safety, build and flash, on-board web |
| Web dashboard (hub service) | [web/](web) | [web/README.md](web/README.md): deploy to `~/hub/aquarium-web` |
| How it works (report) | [docs/aquarium.md](docs/aquarium.md) | sampling, control loop, water change, fan, MQTT, HA |
| Diagrams | [docs/](docs) | architecture, water-change state machine, fan curve, MQTT command sequence |
| Manifest | [module.yaml](module.yaml) | broker users, entities, hub services |
| PCB notes | [docs/pcb-notes.md](docs/pcb-notes.md) | wiring rules and lessons for the next board |

```powershell
scripts\flash.cmd aquarium -Monitor     # from the repo root (YOLO UNO)
cd modules\aquarium\firmware; pio run -e nodemcu32 -t upload   # ESP32 NodeMCU
scripts\run_host_tests.cmd                          # pure-logic tests on the PC
```

The firmware needs `firmware/include/secrets.h`: copy `secrets.example.h` and fill it in. It only seeds NVS. After the first boot, change the settings on the board's web page.
