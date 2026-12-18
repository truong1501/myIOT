#pragma once
// Auto top-up ("Giữ mức nước", 1.5.0): keeps the water at a saved level by filling from a reservoir.
// Pure logic, host-tested (test/test_level_hold.cpp). control.cpp starts the actual fill as a WaterChange "fill"
// to the held level, so every water-change safety applies: overflow probe, full level, phase time limit,
// distance-sensor loss, OTA lock, DỪNG TẤT CẢ BƠM.
//
// The HY-SRF05 looks down at the surface: evaporation makes the distance GROW. With the held level target_cm
// (sensor -> surface distance), a top-up starts once distance - target_cm >= drop_cm has held for kHoldConfirmMs
// while no other pump runs, and fills back to target_cm (never past the full level).
//
// Protections on top of the water-change ones:
//   - kHoldConfirmMs: the level must stay low for 30 s (ripples, fish, a hand in the tank do not trigger).
//   - kHoldCooldownMs: at least 10 min between two top-ups (no pump chatter around the threshold).
//   - kHoldMaxFillCm: a deficit above 10 cm is not refilled (leak, drained tank or sensor fault): latched fault.
//   - A top-up that ends in TIMEOUT / DISTANCE_LOST / OVERFLOW latches a fault (reservoir empty, pump dead, target
//     too high). No more top-ups until the user saves the hold settings again (that clears the fault).
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "elapsed.h"

constexpr float kHoldDropMinCm = 0.5f;
constexpr float kHoldDropMaxCm = 10.0f;
constexpr float kHoldDropDefaultCm = 1.0f;
constexpr float kHoldMaxFillCm = 10.0f;
constexpr uint32_t kHoldConfirmMs = 30000;
constexpr uint32_t kHoldCooldownMs = 600000;

struct HoldSettings {
    bool enabled;
    float target_cm;  // sensor -> surface distance to keep; NAN = not set
    float drop_cm;    // start a top-up when the level is this much below target
};

inline HoldSettings default_hold() { return {false, NAN, kHoldDropDefaultCm}; }

inline bool valid_hold_drop(float drop_cm) {
    return isfinite(drop_cm) && drop_cm >= kHoldDropMinCm && drop_cm <= kHoldDropMaxCm;
}

// A held level must lie between the full level (closest to the sensor) and 400 cm.
inline bool valid_hold_target(float target_cm, float full_cm) {
    return isfinite(target_cm) && target_cm > 0.0f && target_cm <= 400.0f && full_cm > 0.0f &&
           target_cm >= full_cm;
}

// Error code for a hold setting the board would refuse, or nullptr when it is fine.
inline const char* hold_settings_error(const HoldSettings& s, float full_cm) {
    if (!valid_hold_drop(s.drop_cm)) return "INVALID_SETTINGS";
    if (!s.enabled) return nullptr;
    if (!(full_cm > 0.0f)) return "FULL_LEVEL_NOT_SET";
    if (!valid_hold_target(s.target_cm, full_cm)) return "INVALID_SETTINGS";
    return nullptr;
}

enum class HoldStatus : uint8_t { Off, Watching, Low, Filling, Cooldown, Fault };

inline const char* hold_status_name(HoldStatus s) {
    switch (s) {
        case HoldStatus::Watching: return "watching";  // level fine, waiting for a drop
        case HoldStatus::Low: return "low";            // below the threshold, confirming / waiting for idle pumps
        case HoldStatus::Filling: return "filling";
        case HoldStatus::Cooldown: return "cooldown";
        case HoldStatus::Fault: return "fault";
        default: return "off";
    }
}

class LevelHold {
public:
    // Every control tick. can_start: no water change, no manual pump, no OTA, no overflow.
    // Returns the cm to fill when a top-up should start now (> 0), else 0.
    float tick(const HoldSettings& s, float distance_cm, bool distance_valid, bool can_start, uint32_t now) {
        deficit_cm_ = NAN;
        if (!s.enabled) return idle(HoldStatus::Off);
        if (fault_) return idle(HoldStatus::Fault);
        if (filling_) {
            status_ = HoldStatus::Filling;
            return 0.0f;
        }
        const bool valid = distance_valid && isfinite(distance_cm) && isfinite(s.target_cm);
        if (valid) deficit_cm_ = distance_cm - s.target_cm;
        if (ended_) {
            if (elapsed_ms(now, ended_ms_) < kHoldCooldownMs) return idle(HoldStatus::Cooldown);
            ended_ = false;  // over: forget the stamp (elapsed_ms is only good for ~24 days)
        }
        if (!valid || deficit_cm_ < s.drop_cm) return idle(HoldStatus::Watching);
        status_ = HoldStatus::Low;
        if (!can_start) {
            low_ = false;  // other pumping going on (e.g. a water change drain): wait, then confirm again
            return 0.0f;
        }
        if (deficit_cm_ > kHoldMaxFillCm) {
            set_fault("DROP_TOO_LARGE");
            return idle(HoldStatus::Fault);
        }
        if (!low_) {
            low_ = true;
            low_since_ = now;
        }
        if (elapsed_ms(now, low_since_) < kHoldConfirmMs) return 0.0f;
        return deficit_cm_;
    }

    // The caller started the fill (run = WaterChange::run_id()) or could not (refused: cooldown, no fault).
    void started(uint32_t run, uint32_t now) {
        (void)now;
        filling_ = true;
        run_ = run;
        low_ = false;
        status_ = HoldStatus::Filling;
    }
    void refused(const char* why, uint32_t now) { finish(why, now, false); }

    // The fill of run `run` is over with `result` (WaterChange::result()).
    // DONE = topped up. TIMEOUT / DISTANCE_LOST / OVERFLOW = fault. Stopped by the user or OTA = just a cooldown.
    void ended(const char* result, uint32_t now) {
        const bool bad = result && (strcmp(result, "TIMEOUT") == 0 || strcmp(result, "DISTANCE_LOST") == 0 ||
                                    strcmp(result, "OVERFLOW") == 0);
        if (result && strcmp(result, "DONE") == 0) ++topups_;
        finish(result, now, bad);
    }

    // New settings saved (or enabled again): clear the fault and the timers, keep the counters.
    void reset() {
        fault_ = nullptr;
        filling_ = false;
        low_ = false;
        ended_ = false;
        status_ = HoldStatus::Off;
    }

    bool filling() const { return filling_; }
    uint32_t run() const { return run_; }
    HoldStatus status() const { return status_; }
    const char* fault() const { return fault_; }        // nullptr = none
    const char* last_result() const { return last_; }   // last top-up outcome, nullptr = none since boot
    uint32_t topups() const { return topups_; }          // successful top-ups since boot
    float deficit_cm() const { return deficit_cm_; }     // distance - target, NAN if unknown

private:
    float idle(HoldStatus st) {
        status_ = st;
        low_ = false;
        return 0.0f;
    }
    void set_fault(const char* why) {
        fault_ = why;
        last_ = why;
    }
    void finish(const char* why, uint32_t now, bool fault) {
        filling_ = false;
        low_ = false;
        ended_ = true;
        ended_ms_ = now;
        last_ = why;
        if (fault) fault_ = why;
    }

    HoldStatus status_ = HoldStatus::Off;
    bool filling_ = false;
    uint32_t run_ = 0;
    bool low_ = false;      // level below the threshold, confirming since low_since_
    uint32_t low_since_ = 0;
    bool ended_ = false;    // a top-up ended (or was refused) at ended_ms_: cooldown
    uint32_t ended_ms_ = 0;
    uint32_t topups_ = 0;
    const char* fault_ = nullptr;
    const char* last_ = nullptr;
    float deficit_cm_ = NAN;
};
