#pragma once
// OTA through CoreIOT (docs/ota.md). The bridge on the Pi downloads the signed package from CoreIOT and sends
//   aquarium/v1/<tank>/nodes/<id>/set/ota  {"title","version","url","size","sha256"}
// The node downloads it over HTTPS (pinned to the Pi CA) in its own FreeRTOS task, checks SHA-256 and the ECDSA
// signature, and only then switches the boot partition. Progress goes out on nodes/<id>/ota (retained):
//   {"fw_state": DOWNLOADING|DOWNLOADED|VERIFIED|UPDATING|UPDATED|FAILED, "fw_error", "fw_progress", "fw_title", "fw_version"}
// and the running firmware on nodes/<id>/fw (retained) {"current_fw_title","current_fw_version"}.
#include <ArduinoJson.h>
#include <stdint.h>

void ota_begin();                     // at boot, after config_load: rollback / self-test bookkeeping
void ota_loop(uint32_t now_ms);       // self-test of a new image, rollback on failure
bool ota_request(JsonVariantConst cmd, const char*& error);  // set/ota; refused while a pump runs etc.
bool ota_locked();                    // an OTA runs: pumps forced off, pump commands refused
bool ota_take_dirty();                // state changed since last call (MQTT publishes nodes/<id>/ota)
void write_ota_json(JsonObject out);
void write_fw_json(JsonObject out);
const char* fw_title();
const char* fw_version();
