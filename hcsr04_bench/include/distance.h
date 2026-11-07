#pragma once

#include <stddef.h>
#include <stdint.h>

enum class ReadingStatus { Ok, Timeout, OutOfRange };

struct DistanceReading {
    ReadingStatus status;
    float raw_cm;
    float median_cm;
    bool median_ready;
};

class DistanceFilter {
public:
    DistanceReading update(uint32_t pulse_us) {
        const float cm = pulse_us / 58.0f;
        if (pulse_us == 0 || cm < 2.0f || cm > 400.0f) {
            // A fault starts a new window so recovered samples cannot reuse stale data.
            count_ = 0;
            next_ = 0;
            return {pulse_us == 0 ? ReadingStatus::Timeout : ReadingStatus::OutOfRange,
                    0.0f, 0.0f, false};
        }

        samples_[next_] = cm;
        next_ = (next_ + 1) % 5;
        if (count_ < 5) ++count_;
        if (count_ < 5) return {ReadingStatus::Ok, cm, 0.0f, false};

        float sorted[5];
        for (size_t i = 0; i < 5; ++i) {
            sorted[i] = samples_[i];
            for (size_t j = i; j > 0 && sorted[j] < sorted[j - 1]; --j) {
                const float tmp = sorted[j];
                sorted[j] = sorted[j - 1];
                sorted[j - 1] = tmp;
            }
        }
        return {ReadingStatus::Ok, cm, sorted[2], true};
    }

private:
    float samples_[5] = {};
    size_t count_ = 0;
    size_t next_ = 0;
};
