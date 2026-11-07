# Jarvis device module

A Vietnamese voice assistant on an ESP32-S3 DevKitC N16R8 with a 240×320 ILI9341 touch screen, an I2S mic and amp, a button, a PIR sensor and a DHT22. Its backend is the [Jarvis gateway](../../hub/jarvis-gateway/README.md) on the hub.

| Part | Folder | Notes |
| --- | --- | --- |
| Firmware | [firmware/](firmware) | PlatformIO env `jarvis`, board `esp32-s3-devkitc-1` |
| PC agent | [pc/agent/](pc/agent) | HTTP :8766 on Tailscale: YouTube playback, media keys, lock PC, open allowlisted apps (`apps.json`) |
| PC client | [pc/client/](pc/client) | `Jarvis.bat` talks to Jarvis from the PC mic; `pc_client.py --wake` waits for "Hey Jarvis" (openwakeword) |
| How it works | [docs/jarvis.md](docs/jarvis.md) | session flow, modes, tools, panel, memory |
| Manifest | [module.yaml](module.yaml) | |

## Hardware (GPIO)

| Part | Pins |
| --- | --- |
| I2S mic (INMP441) | WS 4, SCK 5, SD 6 |
| I2S amp | DIN 7, BCLK 15, LRC 16 |
| ILI9341 LCD | CS 41, RST 39, DC 40, MOSI 47, SCK 21, LED 42, MISO 14 |
| Resistive touch (SPI) | CLK 9, CS 10, DIN 8, DO 12, IRQ 11 |
| Button | 17 (to GND): single click toggles assistant / working, double click opens the aquarium screen |
| DHT22 | 18 |
| PIR | 13: wakes the screen; arrival and leaving drive the presence light |

## Build and flash

1. Copy `firmware/include/secrets.example.h` to `secrets.h`. Fill in Wi-Fi, `GATEWAY_HOST`, `MQTT_HOST`, and the `jarvis_01` password.
2. Put `GATEWAY_TOKEN=...` in `%USERPROFILE%\.jarvis.env`. `gateway_token.py` turns it into a header at build time, so the token never lands in the repo.
3. Flash:

   ```powershell
   scripts\flash.cmd jarvis-device -Monitor     # from the repo root
   # or, in firmware/: pio run -e jarvis -t upload --upload-port COMx
   ```

Build output goes to `%LOCALAPPDATA%\myIOT\pio\jarvis-device`. The serial monitor accepts these commands:
- `c`: calibrate the touch panel.
- `s`, `say <text>`, `mode <name>`, `face <name>`, `away`: testing.
- `ring`: play the alarm tone now (stop it with a touch or a click).
- `stat`: loop rate, slowest loop pass, mode, alarm state, raw button level, mic/speaker buffer bytes (send it twice: the rate is measured between two calls).

**Alarm:** say "Jarvis, đặt báo thức 6 giờ 30 thứ hai đến thứ sáu". When it rings: touch or click stops it, a double-click snoozes it 9 minutes. Details: [docs/design/alarm.md](../../docs/design/alarm.md).

## PC side

```powershell
py -m venv $HOME\.venvs\jarvis
& $HOME\.venvs\jarvis\Scripts\pip install -r hub\jarvis-gateway\tests\requirements.txt
powershell -ExecutionPolicy Bypass -File modules\jarvis-device\pc\agent\autostart.ps1    # start agent at login
modules\jarvis-device\pc\client\Jarvis.bat                                               # talk from the PC
```

The agent needs `MUSIC_AGENT_TOKEN` in `~/.jarvis.env`. Its logs are in `%LOCALAPPDATA%\myIOT\jarvis-agent`.
