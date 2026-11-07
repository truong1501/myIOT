#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "distance.h"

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
    assert(filter.update(0).status == ReadingStatus::Timeout);
    // A new burst must not reuse a previous burst's median.
    filter = DistanceFilter{};
    for (unsigned i = 0; i < 5; ++i) {
        const auto burst_reading = filter.update(1450);
        assert(burst_reading.median_ready == (i == 4));
    }
    filter = DistanceFilter{};
    assert(!filter.update(2900).median_ready);
    puts("PASS: conversion, median, timeout, range, recovery, burst filter reset");
}
