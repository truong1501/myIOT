# OTA for the AquaNode through CoreIOT (T14)

CoreIOT starts and tracks the update. The Pi fetches the package. The node checks it, flashes it and can roll it back.

```
laptop: pio run -> tools/sign_fw.py (ECDSA P-256, key in ~/.aquanode-keys) -> CoreIOT OTA package
CoreIOT --fw_* shared attributes--> coreiot-bridge (Pi) --GET /api/v1/<AquaNode token>/firmware--> CoreIOT
coreiot-bridge: size + checksum OK -> data/ota/<title>-<version>.bin, HTTPS :8443 (LAN, own CA)
coreiot-bridge --MQTT nodes/<id>/set/ota {title,version,url,size,sha256}--> AquaNode
AquaNode: guard -> HTTPS download (CA pinned) -> SHA-256 -> signature -> Update.end -> reboot -> self-test -> valid
AquaNode --nodes/<id>/ota, nodes/<id>/fw--> bridge --telemetry fw_state, fw_error, current_fw_version--> CoreIOT
```

## What protects the tank and the board

| Risk | Defence |
| --- | --- |
| Update while water moves | Node refuses (`FAILED`) if a pump runs, a water change runs, overflow, or the level sensor (HY-SRF05) has no valid reading. While the download runs the pumps are forced off, pump and water-change commands get `OTA_IN_PROGRESS`, and the fan follows the plain temperature curve (100 % if the sensor is lost). |
| Wrong board | Package title must be the env's `FW_TITLE` (`aquanode-nodemcu32` / `aquanode-yolo_uno`). The ESP image header's chip id is checked too. |
| Broken or altered file | CoreIOT checksum checked by the bridge. SHA-256 of the whole file checked by the node. ECDSA P-256 signature over the image checked by the node **before** the boot partition changes. |
| Someone on the LAN serves a file | Node accepts HTTPS only, from a certificate signed by our CA (pinned in the firmware). The signature still has to match. |
| Someone publishes `set/ota` | Mosquitto ACL: only `coreiot_bridge` may write `set/ota` ([acl.ota.example](../hub/mosquitto/config/acl.ota.example)). The image must still be signed. |
| New image does not work | Rollback, below. |

## Rollback

The Arduino-ESP32 2.0.17 prebuilt bootloader (both esp32 and esp32s3) has `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`.
The firmware overrides `verifyRollbackLater()` to return `true`, so Arduino does not mark a new image valid by itself.
Instead, `src/ota.cpp` runs a self-test after the first boot of the new image:

- Wi-Fi connected, MQTT connected, DS18B20 reading valid, level sensor valid, PWM set up.
- All checks must hold for 5 s in a row, within 120 s. Then `esp_ota_mark_app_valid_cancel_rollback()` runs and the node reports `UPDATED`.
- If the self-test fails, the node reports `FAILED` with the failing check (`SELFTEST_DS18B20`, ...) and then calls `esp_ota_mark_app_invalid_rollback_and_reboot()`.
- If the new image crashes or resets before it is marked valid, the bootloader goes back to the old image by itself.
- An `esp_timer` backstop at 150 s rolls back even if `loop()` hangs.
- The old image sees the NVS record (`ota/target`, `ota/prev`) and reports `FAILED` / `ROLLED_BACK`.

Demo build: env `nodemcu32_rollback_demo` (version `<fw.version>-rbdemo`, build flag `OTA_SELFTEST_FAIL`). Its
self-test always fails once MQTT is up, so CoreIOT shows `UPDATING` → `FAILED SELFTEST_FORCED`, then the old
version reconnects and reports `FAILED ROLLED_BACK`. `current_fw_version` stays at the old version.

## fw_state seen on CoreIOT

| From | fw_state |
| --- | --- |
| bridge | `DOWNLOADING` (from CoreIOT), `DOWNLOADED` (checksum OK, sent to the node), `FAILED` (`SIZE_MISMATCH`, `CHECKSUM_MISMATCH`, `DOWNLOAD_HTTP_<code>`, `NODE_OFFLINE`, `TIMEOUT` after 10 min) |
| node | `DOWNLOADING` + `fw_progress`, `DOWNLOADED`, `VERIFIED`, `UPDATING` (rebooting, self-test), `UPDATED`, `FAILED` (guard: `PUMP_RUNNING`, `WATER_CHANGE_RUNNING`, `OVERFLOW`, `LEVEL_SENSOR_LOST`, `WRONG_TITLE`, `SAME_VERSION`, `NO_KEYS`; download: `HTTPS_CONNECT_FAILED`, `SIZE_MISMATCH`, `CHECKSUM_MISMATCH`, `BAD_SIGNATURE`, `NO_SIGNATURE`, `WRONG_CHIP`; boot: `SELFTEST_*`, `ROLLED_BACK`) |

The node also sends `current_fw_title` / `current_fw_version` at each MQTT connect. The local web page shows them too, in the Firmware tile.
Fallback without a package assignment: RPC `startOta` `{"title":"aquanode-nodemcu32","version":"1.4.1"}` (the package must exist on CoreIOT).

## One-time setup (by hand)

1. **Signing key** (laptop, once): `python3 tools/gen_ota_keys.py`. It writes the private key to
   `~/.aquanode-keys/ota_signing_key.pem` (chmod 600) and the public key to `include/ota_pubkey.h`. Back up the
   private key offline. Never copy it into the repo or onto the Pi. Needs `pip install cryptography`.
2. **HTTPS CA + Pi certificate** (laptop): `tools/make_ota_ca.sh <pi-ip>`. It writes the CA to `~/.aquanode-keys/ca/`,
   the server certificate to `hub/coreiot-bridge/certs/` (git-ignored) and the CA to `include/ota_ca_cert.h`. Copy `certs/` to the Pi:
   `scp -r hub/coreiot-bridge/certs myraspberry@myraspberry:~/hub/coreiot-bridge/`.
3. **Flash 1.4.0 once over USB**. Nothing else can carry the keys and the OTA code to the board.
   `LOCALAPPDATA=$HOME/Library/Caches pio run -e nodemcu32 -t upload`
4. **Mosquitto ACL**: merge [acl.ota.example](../hub/mosquitto/config/acl.ota.example) into the Pi's `acl`, then reload with SIGHUP.
   Without it the node cannot publish `nodes/<id>/ota|fw`.
5. **Bridge `.env`** on the Pi:
   - `AQUANODE_ACCESS_TOKEN`: CoreIOT → Devices → "AquaNode tank_01" → Copy access token.
   - `OTA_PUBLIC_URL=https://<pi-ip>:8443`
   - `OTA_BIND_IP=<pi-ip>`

   Then copy `bridge/`, `compose.yaml` and `Dockerfile` to the Pi, and run `mkdir -p data/ota && sudo chown 1000 data/ota && docker compose up -d --build`.
   Log: `OTA enabled ...`, `OTA file server on https://0.0.0.0:8443/fw/`.

## Each update

1. Bump `[fw] version` in `platformio.ini` (for example `1.4.1`).
2. Build with `LOCALAPPDATA=$HOME/Library/Caches pio run -e nodemcu32`, then sign with `python3 tools/sign_fw.py nodemcu32`. Signing prints the title, version and SHA256 checksum.
   Optional check: `python3 tools/verify_fw.py modules/aquarium/firmware/dist/aquanode-nodemcu32-1.4.1.signed.bin`.
3. In CoreIOT, open Advanced features → OTA updates → **+**:
   - Title `aquanode-nodemcu32`, version `1.4.1`, device profile `AquaNode`.
   - Upload the `.signed.bin`. Checksum algorithm SHA256, value from step 2.
4. In CoreIOT, open Devices → "AquaNode tank_01" → assign firmware `aquanode-nodemcu32 1.4.1`. Do not assign it to the whole profile unless every AquaNode is the same board.
5. Make sure no pump and no water change is running. Then watch `fw_state` in Latest telemetry, or in the dashboard's firmware widget.

The same steps for the YOLO UNO board use title `aquanode-yolo_uno` and `pio run -e yolo_uno` / `sign_fw.py yolo_uno`.
For a new TinyML model, `hub/aqua-ai/tinyml/train_and_ota.sh` does steps 1–5 in one go (it asks for the CoreIOT
username and password at the upload step and stores neither; `--dry-run` stops before the upload).

### Log: 1.4.2 (TinyML) on AquaNode tank_01, 2026-12-13

Package `aquanode-yolo_uno 1.4.2`, 1 038 712 bytes, SHA256 `b3b660ba…ac529a`, assigned at 00:22:56 with both pumps at 0
and the water change idle. `fw_state`: DOWNLOADING 30 → 100 % at 00:23:04–00:23:12 (about 1 MB in 8 s over the LAN
from the bridge's file server), DOWNLOADED, VERIFIED (signature), UPDATING, reboot at 00:23:19, back online at once
with `current_fw_version` 1.4.2, **UPDATED** at 00:23:24 after the self-test. Total about 30 s.

## Flash from the Pi page (no CoreIOT)

The aquarium-web page (`http://<Pi>:8080`, section "Nạp firmware") takes a `.signed.bin` by drag and drop. It checks the
file like the node will (AQSG trailer, ECDSA P-256 signature with the key of `include/ota_pubkey.h`, AQUANODE-FW title
and version, chip id against the board, size, SHA-256) and against the running node (same board, other version, online,
no pump running). "Nạp" (with a confirmation) copies the file and `request.json` into
`~/hub/coreiot-bridge/data/ota/local/` (mounted in both containers; create it before the first start). The bridge picks
the request up within a second and runs its normal job from that file: same HTTPS server on 8443, same `set/ota`, one
job at a time (`OTA_BUSY` otherwise), `fw_state` to CoreIOT. Its answer goes to `local/status.json`, which the page
shows. The CoreIOT assignment in place at that moment is stored in `data/ota/skip_assignment.json`, so the bridge does
not flash the old assigned version back after the local update (also after a restart); a new assignment on CoreIOT runs
as usual. `OTA_LOCAL_DIR=` (empty) in the bridge `.env` turns this off.
