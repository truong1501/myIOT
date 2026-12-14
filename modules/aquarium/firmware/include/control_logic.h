#pragma once
// Pure logic shared by firmware and host tests: no Arduino dependencies.
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct FanCurve {
    float temp_on_c;    // fan starts at min_duty here
    float temp_full_c;  // fan reaches 100% here
    uint8_t min_duty;   // percent, avoids stalling 12 V fans at low duty
};

constexpr float kFanHysteresisC = 0.3f;
constexpr uint8_t kFanFailsafeDuty = 100;  // sensor lost: cool rather than risk overheating

inline bool valid_fan_curve(const FanCurve& c) {
    return isfinite(c.temp_on_c) && isfinite(c.temp_full_c) && c.temp_on_c >= 5.0f &&
           c.temp_full_c <= 60.0f && c.temp_full_c - c.temp_on_c >= 0.5f && c.min_duty <= 100;
}

// Linear min_duty..100% between temp_on and temp_full. A running fan only stops
// once the water drops kFanHysteresisC below temp_on, so it does not chatter.
inline uint8_t fan_auto_duty(float temp_c, bool temp_valid, const FanCurve& c, uint8_t current) {
    if (!temp_valid || !isfinite(temp_c) || !valid_fan_curve(c)) return kFanFailsafeDuty;
    if (temp_c >= c.temp_full_c) return 100;
    const float off_below = current > 0 ? c.temp_on_c - kFanHysteresisC : c.temp_on_c;
    if (temp_c < off_below) return 0;
    float t = (temp_c - c.temp_on_c) / (c.temp_full_c - c.temp_on_c);
    if (t < 0.0f) t = 0.0f;
    return static_cast<uint8_t>(c.min_duty + t * (100 - c.min_duty) + 0.5f);
}

// Accepts "0".."100" (optional surrounding spaces). Used for web and MQTT commands.
inline bool parse_duty(const char* s, uint8_t& out) {
    if (!s) return false;
    while (*s == ' ') ++s;
    if (*s < '0' || *s > '9') return false;
    char* end = nullptr;
    const long v = strtol(s, &end, 10);
    while (*end == ' ') ++end;
    if (*end != '\0' || v < 0 || v > 100) return false;
    out = static_cast<uint8_t>(v);
    return true;
}

inline bool valid_ipv4(const char* s) {
    if (!s || !*s) return false;
    for (int part = 0; part < 4; ++part) {
        if (*s < '0' || *s > '9') return false;
        int value = 0, digits = 0;
        while (*s >= '0' && *s <= '9') {
            value = value * 10 + (*s++ - '0');
            if (++digits > 3 || value > 255) return false;
        }
        if (part < 3 && *s++ != '.') return false;
    }
    return *s == '\0';
}

inline uint32_t expire_after_seconds(uint16_t publish_period_s) {
    const uint32_t s = 3u * publish_period_s + 30u;
    return s < 60u ? 60u : s;
}

// Why a pump that ran on the last tick is off now (pump-stop notice for the web page, MQTT state, CoreIOT).
// wc_was_active/wc_active: water change running on the last tick / now; wc_result is its result string.
inline const char* pump_stop_reason(bool is_in, bool ota, bool overflow, bool wc_was_active, bool wc_active,
                                    const char* wc_result, bool manual_timeout) {
    if (ota) return "OTA";
    if (is_in && overflow) return "OVERFLOW";
    if (wc_was_active && !wc_active) return wc_result;    // DONE, TIMEOUT, DISTANCE_LOST, STOPPED, ...
    if (wc_active) return is_in ? "FILL_DONE" : "DRAIN_DONE";  // drain reached its target, fill starts
    if (manual_timeout) return "MANUAL_TIMEOUT";
    return "USER_STOP";
}
