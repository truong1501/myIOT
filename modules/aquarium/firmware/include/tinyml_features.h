#pragma once
// TinyML water temperature forecast: inputs of the MLP trained in hub/aqua-ai/tinyml/train_tinyml.py.
// Header-only and free of Arduino/TFLM so the feature code is tested on the PC (test/test_tinyml.cpp).
// Display only: nothing in the firmware acts on the forecast.
#include <math.h>
#include <stdint.h>

namespace tinyml {

constexpr int kHistory = 31;          // one sample a minute, t-30 .. t
constexpr int kFeatures = 13;
constexpr int kLags[6] = {5, 10, 15, 20, 25, 30};
constexpr uint32_t kSampleMs = 60000;
constexpr uint32_t kRoomFreshMs = 10UL * 60 * 1000;   // Jarvis publishes every minute

// 1-minute history of water temperature (NAN = no valid reading) and fan duty (0-1).
class History {
public:
    void push(float water_c, float fan) {
        head_ = (head_ + 1) % kHistory;
        water_[head_] = water_c;
        fan_[head_] = fan;
        if (count_ < kHistory) ++count_;
    }
    int count() const { return count_; }
    // ago = 0 is the newest sample.
    float water(int ago) const { return ago < count_ ? water_[(head_ - ago + kHistory) % kHistory] : NAN; }
    float fan(int ago) const { return ago < count_ ? fan_[(head_ - ago + kHistory) % kHistory] : NAN; }
    void clear() { count_ = 0; }

private:
    float water_[kHistory] = {};
    float fan_[kHistory] = {};
    int head_ = -1;
    int count_ = 0;
};

enum class Status : uint8_t { Ok, OkNoRoom, Warmup, NoWater };

inline const char* status_name(Status s) {
    switch (s) {
        case Status::Ok: return "ok";
        case Status::OkNoRoom: return "ok_no_room";   // room temp/RH not received: training mean used instead
        case Status::Warmup: return "warmup";         // less than 30 minutes of history
        default: return "no_water_temp";
    }
}

// Feature order: T, dT_5..dT_30 (T(t-k) - T(t)), room_minus_T, rh (0-1), u, u_mean30, heater, light.
// room_ok = false or an unknown input -> the training mean (normalises to 0, "no information").
inline Status build_features(const History& h, bool room_ok, float room_c, float rh_pct, float heater, float light,
                             const float* mean, float out[kFeatures]) {
    if (h.count() < kHistory) return Status::Warmup;
    const float t = h.water(0);
    if (!isfinite(t)) return Status::NoWater;
    out[0] = t;
    for (int i = 0; i < 6; ++i) {
        const float past = h.water(kLags[i]);
        if (!isfinite(past)) return Status::NoWater;
        out[1 + i] = past - t;
    }
    room_ok = room_ok && isfinite(room_c) && isfinite(rh_pct);
    out[7] = room_ok ? room_c - t : mean[7];
    out[8] = room_ok ? rh_pct / 100.0f : mean[8];
    out[9] = h.fan(0);
    float sum = 0;
    for (int i = 0; i < kHistory; ++i) sum += h.fan(i);
    out[10] = sum / kHistory;
    out[11] = isfinite(heater) ? heater : mean[11];
    out[12] = isfinite(light) ? light : mean[12];
    return room_ok ? Status::Ok : Status::OkNoRoom;
}

inline int8_t quantize(float x, float mean, float std, float scale, int zero) {
    const float q = roundf(((x - mean) / std) / scale) + zero;
    return static_cast<int8_t>(q < -128 ? -128 : q > 127 ? 127 : q);
}

inline float dequantize(int8_t q, float scale, int zero) { return (static_cast<int>(q) - zero) * scale; }

}  // namespace tinyml
