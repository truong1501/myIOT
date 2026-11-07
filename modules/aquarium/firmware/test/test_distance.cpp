#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "distance.h"
#include "seven_segment.h"

bool near(float a, float b) { return fabsf(a - b) < 0.001f; }

int main() {
    DistanceFilter filter;
    auto sample = filter.update(580);
    assert(sample.status == ReadingStatus::Ok && near(sample.raw_cm, 10.0f));
    assert(!sample.median_ready);
    assert(!filter.update(2900).median_ready);  // 50 cm outlier
    assert(!filter.update(1160).median_ready);
    assert(!filter.update(1740).median_ready);
    sample = filter.update(2320);
    assert(sample.median_ready && near(sample.median_cm, 30.0f));
    sample = filter.update(3480);  // Oldest 10 cm sample is evicted.
    assert(near(sample.median_cm, 40.0f));

    sample = filter.update(0);
    assert(sample.status == ReadingStatus::Timeout && !sample.median_ready);
    assert(near(sample.raw_cm, 0.0f) && near(sample.median_cm, 0.0f));
    for (int i = 0; i < 4; ++i) assert(!filter.update(5800).median_ready);
    sample = filter.update(5800);
    assert(sample.median_ready && near(sample.median_cm, 100.0f));

    assert(filter.update(115).status == ReadingStatus::OutOfRange);
    assert(!filter.update(116).median_ready);  // Inclusive 2 cm boundary.
    assert(filter.update(23200).status == ReadingStatus::Ok);  // 400 cm
    sample = filter.update(23201);
    assert(sample.status == ReadingStatus::OutOfRange && !sample.median_ready);
    assert(filter.update(30000).status == ReadingStatus::OutOfRange);
    assert(!filter.update(580).median_ready);
    // Median deliberately differs from raw; warmup must not hide a valid raw sample.
    assert(encode_display({ReadingStatus::Ok, 2.0f, 30.0f, false}) == 0xc024c0c0);
    assert(encode_display({ReadingStatus::Ok, 2.35f, 30.0f, true}) == 0xc024b092);
    assert(encode_display({ReadingStatus::Ok, 20.35f, 30.0f, true}) == 0xa440b092);
    assert(encode_display({ReadingStatus::Ok, 20.496f, 30.0f, true}) == 0xa44092c0);
    assert(encode_display({ReadingStatus::Ok, 99.994f, 0.0f, false}) == 0x90109090);
    assert(encode_display({ReadingStatus::Ok, 99.996f, 0.0f, false}) == 0xf9c040c0);
    assert(encode_display({ReadingStatus::Ok, 100.0f, 0.0f, false}) == 0xf9c040c0);
    assert(encode_display({ReadingStatus::Ok, 123.4f, 0.0f, false}) == 0xf9a43099);
    assert(encode_display({ReadingStatus::Ok, 400.0f, 0.0f, false}) == 0x99c040c0);
    assert(encode_display({ReadingStatus::Timeout, 20.0f, 20.0f, true}) == kDisplayDashes);
    assert(encode_display({ReadingStatus::OutOfRange, 20.0f, 20.0f, true}) == kDisplayDashes);
    assert(encode_display({ReadingStatus::Ok, NAN, 0.0f, false}) == kDisplayDashes);
    assert(encode_display({ReadingStatus::Ok, INFINITY, 0.0f, false}) == kDisplayDashes);
    assert(encode_display({ReadingStatus::Ok, 1.99f, 0.0f, false}) == kDisplayDashes);
    assert(encode_display({ReadingStatus::Ok, 400.1f, 0.0f, false}) == kDisplayDashes);
    assert(encode_display(filter.update(0)) == kDisplayDashes);
    // A new burst must not reuse a previous burst's median.
    filter = DistanceFilter{};
    for (unsigned i = 0; i < 5; ++i) {
        const auto burst_reading = filter.update(1450);
        assert(burst_reading.median_ready == (i == 4));
    }
    filter = DistanceFilter{};
    assert(!filter.update(2900).median_ready);
    puts("PASS: conversion, median, timeout, range, recovery, four-digit display, burst filter reset");
}
