#pragma once
// TinyML forecast of the water temperature at +30/+60 min (TFLite Micro, YOLO UNO only). Display only.
#include <ArduinoJson.h>
#include <stdint.h>

void tinyml_begin();                                  // load the model, run the boot self-check
void tinyml_loop(uint32_t now_ms);                    // one sample + one inference a minute
void tinyml_room(float air_c, float humidity_pct, uint32_t now_ms);  // from Jarvis over MQTT
void write_tinyml_json(JsonObject out, uint32_t now_ms);             // tinyml_* keys of the state
// On/off switch kept in NVS (namespace "tinyml", default off since 1.4.3). Set with setSettings {"tinyml_enabled":true}.
// Off: no sampling, no inference, tinyml_status "disabled". Returns false if NVS write fails or the board has no TinyML.
bool tinyml_enabled();
bool tinyml_set_enabled(bool on);
