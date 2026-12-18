#pragma once
// Water change state machine (pure logic, host-tested).
// The HY-SRF05 looks down at the surface: draining INCREASES the distance,
// filling DECREASES it. full_cm is the user-set distance when the tank is full;
// filling never goes past it. The analog overflow probe always wins.
#include <math.h>
#include <stdint.h>
#include "elapsed.h"

enum class WcPhase : uint8_t { Idle, Draining, Filling };

constexpr float kWcMaxStepCm = 100.0f;
constexpr uint32_t kWcDistanceLostMs = 5000;

struct WcOutput {
    bool fill_on;
    bool drain_on;
};

class WaterChange {
public:
    WcPhase phase() const { return phase_; }
    float target_cm() const { return target_cm_; }
    const char* result() const { return result_; }  // last outcome / refusal reason
    bool active() const { return phase_ != WcPhase::Idle; }
    uint32_t run_id() const { return run_id_; }  // +1 at every accepted start (tells runs apart, e.g. a top-up)

    // drain_cm then fill_cm (either may be 0). Returns false and sets result() on refusal.
    bool start(float drain_cm, float fill_cm, float distance_cm, bool distance_valid,
               float full_cm, bool overflow, uint32_t now) {
        if (!(drain_cm >= 0.0f && fill_cm >= 0.0f && drain_cm <= kWcMaxStepCm &&
              fill_cm <= kWcMaxStepCm) || (drain_cm == 0.0f && fill_cm == 0.0f))
            return refuse("BAD_AMOUNT");
        if (!distance_valid || !isfinite(distance_cm)) return refuse("DISTANCE_INVALID");
        if (fill_cm > 0.0f && !(full_cm > 0.0f)) return refuse("FULL_LEVEL_NOT_SET");
        if (fill_cm > 0.0f && drain_cm == 0.0f && overflow) return refuse("OVERFLOW");
        pending_fill_cm_ = fill_cm;
        last_valid_ms_ = now;
        ++run_id_;
        if (drain_cm > 0.0f) {
            enter(WcPhase::Draining, distance_cm + drain_cm, now);
        } else {
            begin_fill(distance_cm, full_cm, now);
        }
        result_ = "RUNNING";
        return true;
    }

    void stop(const char* why) {
        phase_ = WcPhase::Idle;
        target_cm_ = NAN;
        pending_fill_cm_ = 0.0f;
        result_ = why;
    }

    WcOutput tick(float distance_cm, bool distance_valid, bool overflow, float full_cm,
                  uint32_t max_phase_ms, uint32_t now) {
        if (phase_ == WcPhase::Idle) return {false, false};
        const bool valid = distance_valid && isfinite(distance_cm);
        if (valid) last_valid_ms_ = now;
        else if (elapsed_ms(now, last_valid_ms_) > kWcDistanceLostMs) return halt("DISTANCE_LOST");
        if (elapsed_ms(now, phase_started_ms_) > max_phase_ms) return halt("TIMEOUT");
        if (phase_ == WcPhase::Draining) {
            if (valid && distance_cm >= target_cm_) {
                if (pending_fill_cm_ > 0.0f) {
                    begin_fill(distance_cm, full_cm, now);
                    return tick_fill(distance_cm, valid, overflow);
                }
                return halt("DONE");
            }
            return {false, true};
        }
        return tick_fill(distance_cm, valid, overflow);
    }

private:
    bool refuse(const char* why) {
        if (phase_ == WcPhase::Idle) result_ = why;
        return false;
    }
    WcOutput halt(const char* why) {
        stop(why);
        return {false, false};
    }
    void enter(WcPhase phase, float target, uint32_t now) {
        phase_ = phase;
        target_cm_ = target;
        phase_started_ms_ = now;
    }
    void begin_fill(float distance_cm, float full_cm, uint32_t now) {
        const float target = distance_cm - pending_fill_cm_;
        pending_fill_cm_ = 0.0f;
        enter(WcPhase::Filling, target > full_cm ? target : full_cm, now);
    }
    WcOutput tick_fill(float distance_cm, bool valid, bool overflow) {
        if (overflow) return halt("OVERFLOW");
        if (valid && distance_cm <= target_cm_) return halt("DONE");
        return {true, false};
    }

    WcPhase phase_ = WcPhase::Idle;
    float target_cm_ = NAN;
    float pending_fill_cm_ = 0.0f;
    uint32_t phase_started_ms_ = 0;
    uint32_t last_valid_ms_ = 0;
    uint32_t run_id_ = 0;
    const char* result_ = "IDLE";
};

inline const char* wc_phase_name(WcPhase p) {
    return p == WcPhase::Draining ? "draining" : p == WcPhase::Filling ? "filling" : "idle";
}
