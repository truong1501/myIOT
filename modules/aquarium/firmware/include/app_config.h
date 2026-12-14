#pragma once
#include <stdint.h>
#include <string.h>
#include "control_logic.h"
#include "fan_control.h"

// Persisted in NVS. First boot (or after factory reset) is seeded from secrets.h.
struct AppConfig {
    char wifi_ssid[33];
    char wifi_pass[65];
    char mqtt_host[16];  // LAN IPv4 only: avoids unbounded DNS waits
    uint16_t mqtt_port;
    char mqtt_user[33];
    char mqtt_pass[65];
    char tank_id[33];
    char admin_pass[65];  // web login password (the setup AP itself is open)
    FanCurve fan;
    float full_distance_cm;  // sensor -> water surface when tank is full; 0 = not set
    uint16_t overflow_mv;    // analog probe at/above this = overflow, fill pump cut
    uint16_t max_phase_s;    // water change: max pump run per drain/fill phase
    uint8_t fill_duty;       // pump 1 (in) duty during water change, percent
    uint8_t drain_duty;      // pump 2 (out) duty during water change, percent
    uint16_t publish_period_s;
    // v2 (appended so a v1 blob loads as a prefix):
    uint8_t fan_fixed;       // fan mode: 0 = auto curve, 1 = fixed duty, 2 = hold setpoint (v3)
    uint8_t fan_fixed_duty;  // percent; 100 = pin held high, no PWM whine
    // v3 (appended): fan setpoint mode, see fan_control.h
    FanPiSettings fan_pi;
    // v4 (appended): web login user name (was always "admin") and the manual pump run limit
    char admin_user[33];
    uint16_t manual_max_s;   // a pump switched on by hand (web, MQTT, HA, Jarvis) stops after this many seconds
};

constexpr uint8_t kDefaultPumpDuty = 40;     // fill/drain duty, also what "pump on" means for HA and Jarvis
constexpr uint16_t kDefaultManualMaxS = 30;

// Factory login for the web page: admin / admin. Not forced to change; the page offers it at the bottom.
constexpr char kDefaultAdminUser[] = "admin";
constexpr char kDefaultAdminPass[] = "admin";
constexpr size_t kAdminPassMin = 4;

// User name: 1..32 printable ASCII, no ':' (HTTP Basic auth splits user:password at the first colon).
inline bool valid_admin_user(const char* s) {
    if (!s || !*s) return false;
    size_t n = 0;
    for (; s[n]; ++n) {
        if (n >= 32 || s[n] < 0x21 || s[n] > 0x7e || s[n] == ':') return false;
    }
    return true;
}

inline bool valid_admin_pass(const char* s) {
    if (!s) return false;
    size_t n = 0;
    for (; s[n]; ++n) {
        if (n >= 64 || s[n] < 0x20 || s[n] > 0x7e) return false;
    }
    return n >= kAdminPassMin;
}

constexpr uint8_t kFanModeAuto = 0, kFanModeFixed = 1, kFanModeSetpoint = 2;

inline const char* fan_mode_name(uint8_t m) {
    return m == kFanModeFixed ? "fixed" : m == kFanModeSetpoint ? "setpoint" : "auto";
}

// The UIs offer two modes (owner, 2026-12-13): "Cố định" = fixed, "Tự động" = setpoint. The old temperature curve is
// no longer selectable (it only runs as the safe fan during OTA); its name "auto" is accepted and means setpoint.
// Returns -1 for an unknown name.
inline int fan_mode_from_name(const char* m) {
    if (!m) return -1;
    if (strcmp(m, "fixed") == 0) return kFanModeFixed;
    if (strcmp(m, "setpoint") == 0 || strcmp(m, "auto") == 0) return kFanModeSetpoint;
    return -1;
}

// Shared validation for web form, MQTT and NVS load.
inline bool valid_tank_settings(const AppConfig& c) {
    return valid_fan_curve(c.fan) && c.full_distance_cm >= 0.0f && c.full_distance_cm <= 400.0f &&
           c.overflow_mv >= 100 && c.overflow_mv <= 3100 && c.max_phase_s >= 10 &&
           c.max_phase_s <= 3600 && c.fill_duty >= 10 && c.fill_duty <= 100 &&
           c.drain_duty >= 10 && c.drain_duty <= 100 && c.publish_period_s >= 5 &&
           c.publish_period_s <= 3600 && c.fan_fixed <= 2 && c.fan_fixed_duty <= 100 &&
           valid_fan_pi(c.fan_pi, c.fan.min_duty) && c.manual_max_s >= 5 && c.manual_max_s <= 600;
}

void config_load(AppConfig& config);
bool config_save(const AppConfig& config);
void config_factory_reset();
