# Design: per-module web configuration (Round 3)

The goal: someone who doesn't write code can set a module up with a phone, without PlatformIO.

## What AquaNode already has (the pattern to reuse)

| Piece | File | Behaviour |
| --- | --- | --- |
| Config store | `src/app_config.cpp` | `AppConfig` struct in NVS with a version number and migration. `secrets.h` only seeds it. `sanitize()` and the validators protect it |
| Wi-Fi manager | `src/wifi_manager.cpp` | STA mode. After 20 s with no connection it opens the AP `AquaNode-XXXX` and a captive DNS. It retries STA while no AP client is connected |
| Web portal | `src/web_portal.cpp`, `include/web_page.h` | `WebServer` on :80 with Basic auth. Pages: status, control, settings, network, scan. Saving the network settings restarts the board |
| Factory reset | `main.cpp` | Hold BOOT for 5 s to go back to the `secrets.h` defaults |

Jarvis has none of this today. Wi-Fi, `GATEWAY_HOST`, the broker and the token are compiled in.

## Plan

1. **Extract a `node_core` library** into `shared/lib/node_core`, with:
   - `ConfigStore<T>`: NVS blob with a version, migration and validation;
   - `WifiManager`: the AquaNode logic, with the AP name prefix as a parameter;
   - `Portal`: the HTTP server, auth, network and scan routes and the captive portal, with per-module routes and page registered by the module;
   - `FactoryReset`: pin plus hold time.

   Each module's `platformio.ini` adds `lib_extra_dirs = ../../../shared/lib`. AquaNode moves onto it first, without changing its behaviour; its host tests must stay green.
2. **Jarvis gets NVS config:** Wi-Fi, gateway host, port and token, MQTT host, user and password, timezone, alarm list (from Round 2), touch calibration. Calibration already uses `Preferences`.
3. **First-run setup:** when there's no Wi-Fi config or the STA connection fails, Jarvis opens the AP `Jarvis-XXXX`, shows the AP name and password on screen, and serves the setup page.
4. **OTA:** a `POST /api/ota` firmware upload using the ESP32 `Update` library, behind admin auth. The `default_16MB.csv` (Jarvis) and `default_8MB.csv` (AquaNode) partition tables already have two app slots. After this, you only need PlatformIO for the very first flash.

## Hard parts

| Issue | Why it matters | Approach |
| --- | --- | --- |
| `WebServer` is synchronous | Jarvis streams audio through FreeRTOS tasks; a slow HTTP client blocking `loop()` would stall the screen and touch | Serve the portal only in a "setup" mode, entered from a menu or a button combo, or switch to `ESPAsyncWebServer`. Measure first |
| RAM | A web server, TLS-free WebSockets, audio rings and graphics all share the internal heap | Keep the page in PROGMEM (as AquaNode does) and cap open connections at 2 |
| Security | HTTP and Basic auth are cleartext on the LAN, and the token and passwords sit in NVS | LAN only. Never send stored secrets back to the page (show `••••`). Enable NVS encryption together with flash encryption if the device leaves the house |
| A single source of truth | The web page, aquarium-web, HA and MQTT can all change settings | NVS on the device is the authority. Every other path goes through `set/settings`, so they all use the same validators (AquaNode already works this way) |
| Schema drift | A firmware update can add config fields | `kConfigVersion` and migrate-by-prefix, the way AquaNode v1 → v2 already works |
| Bricking through bad network settings | A typo in the SSID or password locks the user out | Fall back to the AP after 20 s. Factory reset is always available |
