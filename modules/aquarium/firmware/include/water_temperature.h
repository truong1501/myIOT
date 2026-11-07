#pragma once
#include <math.h>
#include <stdint.h>

struct WaterSample {
    float temperature_c;
    const char* error;
    uint32_t uptime_ms;
    uint32_t seq;
};

inline bool valid_water_sample(const WaterSample& sample) {
    return sample.error == nullptr && isfinite(sample.temperature_c) &&
           sample.temperature_c >= -55.0f && sample.temperature_c <= 125.0f;
}

// Non-blocking: call every loop; returns true when `out` holds a new sample.
bool water_temperature_poll(uint32_t now_ms, WaterSample& out);
