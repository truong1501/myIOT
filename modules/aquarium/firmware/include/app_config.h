#pragma once
#include <stdint.h>
#include "control_logic.h"

// Persisted in NVS. First boot (or after factory reset) is seeded from secrets.h.
struct AppConfig {
    char wifi_ssid[33];
    char wifi_pass[65];
    char mqtt_host[16];  // LAN IPv4 only: avoids unbounded DNS waits
    uint16_t mqtt_port;
    char mqtt_user[33];
    char mqtt_pass[65];
    char tank_id[33];
    char admin_pass[65];  // web login (user "admin") and setup AP password
    FanCurve fan;
    float full_distance_cm;  // sensor -> water surface when tank is full; 0 = not set
    uint16_t overflow_mv;    // analog probe at/above this = overflow, fill pump cut
    uint16_t max_phase_s;    // water change: max pump run per drain/fill phase
    uint8_t fill_duty;       // pump 1 (in) duty during water change, percent
    uint8_t drain_duty;      // pump 2 (out) duty during water change, percent
    uint16_t publish_period_s;
    // v2 (appended so a v1 blob loads as a prefix):
    uint8_t fan_fixed;       // 0 = auto by temperature, 1 = fixed duty
    uint8_t fan_fixed_duty;  // percent; 100 = pin held high, no PWM whine
};

// Shared validation for web form, MQTT and NVS load.
inline bool valid_tank_settings(const AppConfig& c) {
    return valid_fan_curve(c.fan) && c.full_distance_cm >= 0.0f && c.full_distance_cm <= 400.0f &&
           c.overflow_mv >= 100 && c.overflow_mv <= 3100 && c.max_phase_s >= 10 &&
           c.max_phase_s <= 3600 && c.fill_duty >= 10 && c.fill_duty <= 100 &&
           c.drain_duty >= 10 && c.drain_duty <= 100 && c.publish_period_s >= 5 &&
           c.publish_period_s <= 3600 && c.fan_fixed <= 1 && c.fan_fixed_duty <= 100;
}

void config_load(AppConfig& config);
bool config_save(const AppConfig& config);
void config_factory_reset();
