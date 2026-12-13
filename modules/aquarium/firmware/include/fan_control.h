#pragma once
// Fan "setpoint" mode: the user picks only the water temperature to hold and how fast it may cool
// (°C per 30 min); the firmware works out the fan duty. Pure logic shared by firmware and host tests.
//
// Cascade control on the 60 s EMA of the DS18B20 reading:
//   outer: wanted cooling rate c* (°C/h, + = cooling) = clamp(k_outer * (T - sp), ±2 * rate_30min),
//          0 inside the deadband, so the water lands on the setpoint like an exponential.
//   inner: PI on (c* - measured cooling rate); measured rate = linear regression of the EMA over the last
//          kRateWindowMin minutes. The integral is the fan's "base" duty that holds the temperature.
//   duty in [min_duty, max_duty], changes at most slew %/min (x2 for the fastest rate).
// Anti short-cycle:
//   OFF --(T > sp + hyst, off >= min_off_s)--> KICK (kKickPct for kKickMs) --> RUN
//   RUN --(PI pinned at min_duty and T < sp - hyst, for off_delay_s)--> OFF
//   RUN --(T < sp - hyst: no cooling wanted)--> duty and integral drop to min_duty at once (no slew down), then
//         OFF after off_delay_s. Entering this mode with the fan running and the water already below sp - hyst
//         turns the fan OFF on the first step (it used to hold the old duty until rate data came, then slew down).
// Sensor lost: duty ramps to 100 % at kFailsafeRampPctPerMin.
#include <math.h>
#include <stdint.h>

struct FanPiSettings {
    float setpoint_c;         // water temperature to hold
    float cool_rate_30min;    // user choice: °C per 30 min (0.25 / 0.5 / 1.0)
    float kp;                 // inner loop: % duty per °C/h of rate error
    uint16_t ti_s;            // inner loop integral time
    float k_outer;            // outer loop: wanted °C/h per °C above the setpoint
    float deadband_c;         // |T - sp| below this: wanted rate 0
    float hyst_c;             // on/off band around the setpoint
    uint8_t max_duty;         // ceiling, percent
    uint8_t slew_pct_per_min; // base slew; doubled at the fastest cooling rate
    uint16_t min_off_s;       // stay off at least this long once stopped
    uint16_t off_delay_s;     // conditions to stop must hold this long
    float heater_c;           // heater setting as told by the user, 0 = unknown (web warning only)
};

inline FanPiSettings default_fan_pi() {
    return {28.5f, 0.5f, 20.0f, 300, 3.0f, 0.1f, 0.2f, 100, 2, 600, 600, 0.0f};
}

inline bool valid_fan_pi(const FanPiSettings& s, uint8_t min_duty) {
    return isfinite(s.setpoint_c) && s.setpoint_c >= 15.0f && s.setpoint_c <= 35.0f &&
           isfinite(s.cool_rate_30min) && s.cool_rate_30min >= 0.1f && s.cool_rate_30min <= 1.0f &&
           isfinite(s.kp) && s.kp > 0.0f && s.kp <= 200.0f && s.ti_s >= 60 && s.ti_s <= 36000 &&
           isfinite(s.k_outer) && s.k_outer >= 0.2f && s.k_outer <= 20.0f && isfinite(s.deadband_c) &&
           s.deadband_c >= 0.0f && s.deadband_c <= 2.0f && isfinite(s.hyst_c) && s.hyst_c >= 0.05f &&
           s.hyst_c <= 3.0f && s.max_duty <= 100 && s.max_duty >= min_duty && s.slew_pct_per_min >= 1 &&
           s.slew_pct_per_min <= 50 && s.min_off_s <= 7200 && s.off_delay_s <= 7200 &&
           isfinite(s.heater_c) && s.heater_c >= 0.0f && s.heater_c <= 40.0f;
}

enum class FanState : uint8_t { Off, Kick, Run };
enum class FanStatus : uint8_t { Idle, Approaching, Holding, CannotReach, SensorFail };

inline const char* fan_state_name(FanState s) {
    return s == FanState::Off ? "off" : s == FanState::Kick ? "kick" : "run";
}

inline const char* fan_status_name(FanStatus s) {
    switch (s) {
        case FanStatus::Approaching: return "approaching";
        case FanStatus::Holding: return "holding";
        case FanStatus::CannotReach: return "cannot_reach";
        case FanStatus::SensorFail: return "sensor_fail";
        default: return "idle";
    }
}

class FanPi {
public:
    static constexpr uint32_t kStepMs = 1000;
    static constexpr float kFilterTauS = 60.0f;          // EMA on the DS18B20 reading
    static constexpr uint32_t kHistoryPeriodMs = 60000;  // one point per minute
    static constexpr uint8_t kHistory = 31;
    static constexpr uint8_t kRateWindowMin = 20;        // regression window: DS18B20 steps are 0.0625 °C, so slow
                                                         // rates need a long window to be smooth
    static constexpr uint8_t kRateMinPoints = 8;
    static constexpr uint8_t kKickPct = 100;             // spin-up pulse so a 12 V fan starts
    static constexpr uint32_t kKickMs = 1500;
    static constexpr float kFailsafeRampPctPerMin = 5.0f;
    static constexpr float kHoldBandC = 0.3f;            // |T - sp| within this = "holding"
    static constexpr uint32_t kCannotReachMs = 60UL * 60 * 1000;

    void reset(uint8_t current_duty, uint32_t now) {
        started_ = true;
        have_filter_ = false;
        hist_n_ = 0;
        hist_head_ = 0;
        last_step_ = now;
        last_hist_ = now;
        below_since_ = 0;
        at_max_since_ = 0;
        sensor_lost_ = false;
        duty_ = current_duty;
        integral_ = current_duty;
        just_reset_ = true;
        if (current_duty > 0) {
            state_ = FanState::Run;
        } else {
            state_ = FanState::Off;
            off_since_ = now;
            allow_start_now_ = true;
        }
        since_ = now;
    }

    // Call often; the controller steps once per kStepMs. Returns the duty to apply (0..100).
    uint8_t update(float temp_c, bool temp_valid, const FanPiSettings& s, uint8_t min_duty, uint32_t now) {
        if (!started_) reset(0, now);
        if (state_ == FanState::Kick) {
            if (now - since_ >= kKickMs) enter(FanState::Run, now);
            else return kKickPct;
        }
        while (now - last_step_ >= kStepMs) {
            last_step_ += kStepMs;
            step(temp_c, temp_valid, s, min_duty, last_step_);
            if (state_ == FanState::Kick) return kKickPct;
        }
        return output();
    }

    FanState state() const { return state_; }
    float filtered_c() const { return have_filter_ ? filtered_ : NAN; }
    float integral() const { return integral_; }
    bool sensor_lost() const { return sensor_lost_; }
    float error_c(const FanPiSettings& s) const { return have_filter_ ? filtered_ - s.setpoint_c : NAN; }

    // Wanted cooling rate (°C/h, + = cooling) for an error.
    static float target_rate(float error_c, const FanPiSettings& s) {
        if (!isfinite(error_c) || fabsf(error_c) <= s.deadband_c) return 0.0f;
        const float cap = 2.0f * s.cool_rate_30min;
        const float r = s.k_outer * error_c;
        return r > cap ? cap : r < -cap ? -cap : r;
    }
    float target_rate_now(const FanPiSettings& s) const {
        return have_filter_ && state_ != FanState::Off ? target_rate(filtered_ - s.setpoint_c, s) : 0.0f;
    }

    // Measured cooling rate, °C per hour (+ = cooling), over the last kRateWindowMin minutes.
    bool cool_rate(float& c_per_h) const {
        const uint8_t n = hist_n_ < kRateWindowMin + 1 ? hist_n_ : kRateWindowMin + 1;
        if (n < kRateMinPoints) return false;
        double sx = 0, sy = 0, sxx = 0, sxy = 0;
        for (uint8_t i = 0; i < n; ++i) {
            const double x = i;
            const double y = hist_[(hist_head_ + kHistory - n + i) % kHistory];
            sx += x; sy += y; sxx += x * x; sxy += x * y;
        }
        const double den = n * sxx - sx * sx;
        if (den <= 0) return false;
        c_per_h = static_cast<float>(-(n * sxy - sx * sy) / den * 60.0);
        return true;
    }

    FanStatus status(const FanPiSettings& s, uint32_t now) const {
        if (sensor_lost_) return FanStatus::SensorFail;
        if (!have_filter_) return FanStatus::Idle;
        const float e = filtered_ - s.setpoint_c;
        // Fan at full power for an hour and the water no longer gets cooler: the room is too hot.
        float c = 0;
        const bool stalled = !cool_rate(c) || c < 0.1f;
        if (state_ != FanState::Off && at_max_since_ && now - at_max_since_ >= kCannotReachMs && e > s.hyst_c &&
            stalled)
            return FanStatus::CannotReach;
        if (fabsf(e) <= kHoldBandC) return FanStatus::Holding;
        if (e > kHoldBandC && state_ != FanState::Off) return FanStatus::Approaching;
        return FanStatus::Idle;
    }

    // Minutes until the setpoint at the measured cooling rate, or -1 when not cooling towards it.
    int eta_min(const FanPiSettings& s) const {
        float c = 0;
        if (!have_filter_ || !cool_rate(c) || c < 0.05f) return -1;
        const float e = filtered_ - s.setpoint_c;
        if (e <= kHoldBandC) return -1;
        const float m = e / c * 60.0f;
        return m > 24 * 60 ? 24 * 60 : static_cast<int>(m + 0.5f);
    }

private:
    uint8_t output() const {
        if (state_ == FanState::Off) return 0;
        if (state_ == FanState::Kick) return kKickPct;
        const float d = duty_ < 0 ? 0 : duty_ > 100 ? 100 : duty_;
        return static_cast<uint8_t>(d + 0.5f);
    }

    void enter(FanState st, uint32_t now) {
        state_ = st;
        since_ = now;
        below_since_ = 0;
        if (st == FanState::Off) {
            off_since_ = now;
            allow_start_now_ = false;
            at_max_since_ = 0;
            duty_ = 0;
        }
    }

    void step(float temp_c, bool temp_valid, const FanPiSettings& s, uint8_t min_duty, uint32_t now) {
        const float dt = kStepMs / 1000.0f;
        if (!temp_valid || !isfinite(temp_c)) {
            sensor_lost_ = true;
            if (state_ == FanState::Off) enter(FanState::Run, now);
            duty_ += kFailsafeRampPctPerMin * dt / 60.0f;
            if (duty_ > 100) duty_ = 100;
            have_filter_ = false;
            hist_n_ = 0;
            at_max_since_ = 0;
            return;
        }
        if (!have_filter_) {
            filtered_ = temp_c;
            have_filter_ = true;
            last_hist_ = now - kHistoryPeriodMs;
        } else {
            filtered_ += (temp_c - filtered_) * dt / (kFilterTauS + dt);
        }
        if (now - last_hist_ >= kHistoryPeriodMs) {
            last_hist_ = now;
            hist_[hist_head_] = filtered_;
            hist_head_ = (hist_head_ + 1) % kHistory;
            if (hist_n_ < kHistory) ++hist_n_;
        }
        const float e = filtered_ - s.setpoint_c;
        const float lo = min_duty, hi = s.max_duty;
        if (sensor_lost_) {  // bumpless return from the failsafe ramp
            sensor_lost_ = false;
            integral_ = clampf(duty_, lo, hi);
        }
        const bool fresh = just_reset_;
        just_reset_ = false;
        if (fresh && state_ != FanState::Off && e < -s.hyst_c) {  // entered with the water already cool enough
            enter(FanState::Off, now);
            allow_start_now_ = true;  // the fan never ran under this mode: no rest needed before a start
            return;
        }

        if (state_ == FanState::Off) {
            const bool rested = allow_start_now_ || now - off_since_ >= s.min_off_s * 1000UL;
            if (e > s.hyst_c && rested) {
                integral_ = lo;
                duty_ = lo;
                enter(FanState::Kick, now);
            }
            return;
        }

        // RUN: inner PI on the cooling-rate error. Without enough rate data yet, hold the duty.
        float measured = 0;
        const bool rate_ok = cool_rate(measured);
        const float wanted = target_rate(e, s);
        float target = duty_;
        if (e < -s.hyst_c) {  // clearly below the setpoint: cooling is pointless, go to the minimum now
            integral_ = lo;
            target = lo;
            duty_ = lo;
        } else if (rate_ok) {
            const float err = wanted - measured;  // + = needs more cooling
            // Anti-windup by clamping the integral to the duty range: it can never run past what the fan can do.
            integral_ = clampf(integral_ + s.kp * err * dt / s.ti_s, lo, hi);
            target = clampf(integral_ + s.kp * err, lo, hi);
        }
        const float slew = s.slew_pct_per_min * (s.cool_rate_30min > 0.75f ? 2.0f : 1.0f);
        const float max_step = slew * dt / 60.0f;
        if (target > duty_ + max_step) duty_ += max_step;
        else if (target < duty_ - max_step) duty_ -= max_step;
        else duty_ = target;

        if (duty_ >= hi - 0.5f) {
            if (!at_max_since_) at_max_since_ = now ? now : 1;
        } else {
            at_max_since_ = 0;
        }
        // Stop only when the loop is pinned at the minimum and the water is clearly below the setpoint.
        if (integral_ <= lo + 0.5f && duty_ <= lo + 0.5f && e < -s.hyst_c) {
            if (!below_since_) below_since_ = now ? now : 1;
            if (now - below_since_ >= s.off_delay_s * 1000UL) enter(FanState::Off, now);
        } else {
            below_since_ = 0;
        }
    }

    static float clampf(float x, float lo, float hi) { return x < lo ? lo : x > hi ? hi : x; }

    bool started_ = false;
    FanState state_ = FanState::Off;
    uint32_t since_ = 0, off_since_ = 0, below_since_ = 0, at_max_since_ = 0, last_step_ = 0, last_hist_ = 0;
    bool allow_start_now_ = true;
    bool have_filter_ = false;
    bool sensor_lost_ = false;
    bool just_reset_ = false;
    float filtered_ = 0, integral_ = 0, duty_ = 0;
    float hist_[kHistory] = {};
    uint8_t hist_n_ = 0, hist_head_ = 0;
};
