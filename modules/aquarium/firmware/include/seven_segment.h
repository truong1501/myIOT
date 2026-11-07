#pragma once

#include <stdint.h>
#include "distance.h"

constexpr uint32_t kDisplayDashes = 0xbfbfbfbf;

inline uint32_t encode_display(const DistanceReading& reading) {
    // shortcut: standard common-anode 2x595 module mapping; adjust if bench digits differ.
    constexpr uint8_t digits[] = {0xc0, 0xf9, 0xa4, 0xb0, 0x99,
                                  0x92, 0x82, 0xf8, 0x80, 0x90};
    if (reading.status != ReadingStatus::Ok ||
        !(reading.raw_cm >= 2.0f && reading.raw_cm <= 400.0f)) return kDisplayDashes;
    int scaled = static_cast<int>(reading.raw_cm * 100.0f + 0.5f);
    unsigned decimals = 2;
    if (scaled >= 10000) {
        scaled = static_cast<int>(reading.raw_cm * 10.0f + 0.5f);
        decimals = 1;
    }
    uint32_t frame = 0;
    for (unsigned pos = 0; pos < 4; ++pos) {
        uint8_t segments = digits[scaled % 10];
        if (pos == decimals) segments &= 0x7f;
        frame |= uint32_t(segments) << (pos * 8);
        scaled /= 10;
    }
    return frame;
}
