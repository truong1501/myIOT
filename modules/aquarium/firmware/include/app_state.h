#pragma once
#include <ArduinoJson.h>
#include <math.h>
#include "app_config.h"
#include "mqtt_messages.h"
#include "water_change.h"

struct AppState {
    WaterSample water{NAN, "NOT_READ_YET", 0, 0};
    TelemetrySample distance{{ReadingStatus::Timeout, 0.0f, 0.0f, false}, 0, 0};
    uint16_t level_mv = 0;
    bool overflow = false;
    uint8_t manual_in = 0;   // manual pump duty when no water change runs
    uint8_t manual_out = 0;
    WaterChange wc;
    // Last MQTT command outcome, echoed in state so remote UIs can show refusals.
    uint32_t cmd_seq = 0;
    char cmd_name[24] = "";
    const char* cmd_error = nullptr;  // static string, nullptr = accepted
    // Last pump stop (pump_stop_reason): which pump, why, uptime in s. which == nullptr: none since boot.
    const char* pump_stop_which = nullptr;
    const char* pump_stop_reason = nullptr;
    uint32_t pump_stop_uptime_s = 0;
};

extern AppConfig g_config;
extern AppState g_state;

// Commands shared by the local web page and MQTT. On refusal they return false
// and set `error` to a short static code (e.g. "OVERFLOW", "BAD_VALUE").
bool control_set(const char* name, const char* value, const char*& error);  // pump_in|pump_out|fan
bool control_fan_test(const char* action, const char*& error);  // web only: start|spinning|cancel
bool control_water_change(JsonVariantConst cmd, const char*& error);  // {"action":"change|drain|fill|stop",...}
bool control_apply_settings(JsonVariantConst settings, const char*& error);  // tank + level hold settings, NVS

void control_begin();  // after config_load: level hold settings from NVS
void control_tick(uint32_t now_ms);  // overflow + water change + fan -> PWM outputs
float control_distance_cm(uint32_t now_ms, bool& valid);
bool control_temperature_valid(uint32_t now_ms);
void write_state_json(JsonObject out, uint32_t now_ms);
void write_settings_json(JsonObject out);
