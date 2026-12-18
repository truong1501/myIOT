// Host test of the level hold ("Giữ mức nước") logic: include/level_hold.h together with the WaterChange fill it uses.
#include <assert.h>
#include <initializer_list>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "level_hold.h"
#include "water_change.h"

static bool is(const char* a, const char* b) { return a && b && strcmp(a, b) == 0; }

static const float kFull = 10.0f;     // full level: 10 cm from the sensor
static const float kTarget = 12.0f;   // held level
static const HoldSettings kOn{true, kTarget, 1.0f};

static void test_settings() {
    assert(hold_settings_error(default_hold(), 0.0f) == nullptr);  // off: no full level needed
    assert(is(hold_settings_error(HoldSettings{true, 12.0f, 1.0f}, 0.0f), "FULL_LEVEL_NOT_SET"));
    assert(hold_settings_error(HoldSettings{true, 12.0f, 1.0f}, kFull) == nullptr);
    assert(hold_settings_error(HoldSettings{true, kFull, 0.5f}, kFull) == nullptr);       // hold at the full level
    assert(is(hold_settings_error(HoldSettings{true, 9.9f, 1.0f}, kFull), "INVALID_SETTINGS"));  // above full
    assert(is(hold_settings_error(HoldSettings{true, NAN, 1.0f}, kFull), "INVALID_SETTINGS"));
    assert(is(hold_settings_error(HoldSettings{false, NAN, 0.4f}, kFull), "INVALID_SETTINGS"));  // drop too small
    assert(is(hold_settings_error(HoldSettings{false, NAN, 10.5f}, kFull), "INVALID_SETTINGS"));
    assert(is(hold_settings_error(HoldSettings{false, NAN, NAN}, kFull), "INVALID_SETTINGS"));
}

static void test_off_and_watching() {
    LevelHold h;
    assert(h.tick(HoldSettings{false, kTarget, 1.0f}, 20.0f, true, true, 1000) == 0.0f);
    assert(h.status() == HoldStatus::Off && is(hold_status_name(h.status()), "off"));
    assert(h.tick(kOn, 12.9f, true, true, 2000) == 0.0f);  // 0.9 cm low < 1 cm
    assert(h.status() == HoldStatus::Watching && fabsf(h.deficit_cm() - 0.9f) < 1e-4f);
    assert(h.tick(kOn, NAN, false, true, 3000) == 0.0f && h.status() == HoldStatus::Watching);
    assert(isnan(h.deficit_cm()));
}

static void test_confirm_then_start() {
    LevelHold h;
    uint32_t t = 1000;
    assert(h.tick(kOn, 13.2f, true, true, t) == 0.0f && h.status() == HoldStatus::Low);
    assert(h.tick(kOn, 13.2f, true, true, t + kHoldConfirmMs - 1) == 0.0f);
    const float fill = h.tick(kOn, 13.2f, true, true, t + kHoldConfirmMs);
    assert(fabsf(fill - 1.2f) < 1e-4f);
}

static void test_ripple_and_busy_restart_confirm() {
    LevelHold h;
    assert(h.tick(kOn, 13.5f, true, true, 0) == 0.0f);
    assert(h.tick(kOn, 12.5f, true, true, 20000) == 0.0f);         // a wave: back above threshold
    assert(h.tick(kOn, 13.5f, true, true, 25000) == 0.0f);         // confirm starts again here
    assert(h.tick(kOn, 13.5f, true, true, 25000 + kHoldConfirmMs - 1) == 0.0f);
    assert(h.tick(kOn, 13.5f, true, false, 60000) == 0.0f);        // a water change runs: wait
    assert(h.status() == HoldStatus::Low);
    assert(h.tick(kOn, 13.5f, true, true, 61000) == 0.0f);         // idle again: 30 s from now
    assert(h.tick(kOn, 13.5f, true, true, 61000 + kHoldConfirmMs) > 0.0f);
}

static void test_cycle_with_water_change() {
    LevelHold h;
    WaterChange wc;
    uint32_t t = 5000;
    float d = 13.5f;  // 1.5 cm low
    h.tick(kOn, d, true, true, t);
    t += kHoldConfirmMs;
    const float fill = h.tick(kOn, d, true, true, t);
    assert(fill > 0.0f);
    const uint32_t before = wc.run_id();
    assert(wc.start(0.0f, fill, d, true, kFull, false, t));
    assert(wc.run_id() == before + 1);
    assert(fabsf(wc.target_cm() - kTarget) < 1e-4f);  // fills back to the held level
    h.started(wc.run_id(), t);
    assert(h.filling() && h.status() == HoldStatus::Filling && h.run() == wc.run_id());
    // Fill: the distance shrinks, the hold just reports Filling.
    for (int i = 0; i < 5; ++i) {
        t += 1000;
        d -= 0.3f;
        const WcOutput out = wc.tick(d, true, false, kFull, 900000, t);
        assert(h.tick(kOn, d, true, false, t) == 0.0f && h.status() == HoldStatus::Filling);
        if (!wc.active()) break;
        assert(out.fill_on && !out.drain_on);
    }
    assert(!wc.active() && is(wc.result(), "DONE"));
    h.ended(wc.result(), t);
    assert(!h.filling() && h.topups() == 1 && is(h.last_result(), "DONE") && h.fault() == nullptr);
    // Cooldown: even 5 cm low does nothing for 10 min.
    assert(h.tick(kOn, 17.0f, true, true, t + 1000) == 0.0f && h.status() == HoldStatus::Cooldown);
    assert(h.tick(kOn, 17.0f, true, true, t + kHoldCooldownMs - 1) == 0.0f);
    assert(h.tick(kOn, 12.2f, true, true, t + kHoldCooldownMs) == 0.0f && h.status() == HoldStatus::Watching);
}

static void test_never_past_full() {
    // A held level at the full level, and a fill that would overshoot: the water change stops at full.
    WaterChange wc;
    assert(wc.start(0.0f, 3.0f, 12.0f, true, kFull, false, 0));
    assert(fabsf(wc.target_cm() - kFull) < 1e-4f);
}

static void test_faults() {
    for (const char* bad : {"TIMEOUT", "DISTANCE_LOST", "OVERFLOW"}) {
        LevelHold h;
        h.started(1, 0);
        h.ended(bad, 1000);
        assert(is(h.fault(), bad) && h.topups() == 0);
        assert(h.tick(kOn, 15.0f, true, true, 2000) == 0.0f && h.status() == HoldStatus::Fault);
        assert(h.tick(kOn, 15.0f, true, true, 2000 + kHoldCooldownMs * 3) == 0.0f);  // latched, no time-out
        h.reset();  // user saves the hold settings again
        assert(h.fault() == nullptr);
        assert(h.tick(kOn, 13.5f, true, true, 5000) == 0.0f && h.status() == HoldStatus::Low);
    }
    // Stopped by the user or OTA: only a cooldown.
    for (const char* stop : {"STOPPED", "STOPPED_MANUAL", "STOPPED_OTA"}) {
        LevelHold h;
        h.started(1, 0);
        h.ended(stop, 1000);
        assert(h.fault() == nullptr && is(h.last_result(), stop));
        assert(h.tick(kOn, 15.0f, true, true, 2000) == 0.0f && h.status() == HoldStatus::Cooldown);
    }
    // Refused start (e.g. overflow raced in): cooldown, no fault.
    LevelHold r;
    r.refused("OVERFLOW", 100);
    assert(r.fault() == nullptr && r.tick(kOn, 15.0f, true, true, 200) == 0.0f && r.status() == HoldStatus::Cooldown);
}

static void test_drop_too_large() {
    LevelHold h;
    // During a water change drain the level may be far below: no fault while pumps are busy.
    assert(h.tick(kOn, 25.0f, true, false, 0) == 0.0f && h.status() == HoldStatus::Low && h.fault() == nullptr);
    // Pumps idle and still more than 10 cm low: refuse to refill, latched fault.
    assert(h.tick(kOn, 25.0f, true, true, 1000) == 0.0f);
    assert(h.status() == HoldStatus::Fault && is(h.fault(), "DROP_TOO_LARGE"));
    // Exactly 10 cm is still refilled.
    LevelHold ok;
    ok.tick(kOn, kTarget + kHoldMaxFillCm, true, true, 0);
    assert(ok.tick(kOn, kTarget + kHoldMaxFillCm, true, true, kHoldConfirmMs) > 0.0f);
}

static void test_millis_rollover() {
    LevelHold h;
    const uint32_t t0 = 0xFFFFFFFFu - 10000u;
    assert(h.tick(kOn, 13.5f, true, true, t0) == 0.0f);
    assert(h.tick(kOn, 13.5f, true, true, t0 + kHoldConfirmMs) > 0.0f);  // wraps past 0
    h.started(7, t0 + kHoldConfirmMs);
    h.ended("DONE", 5);  // ended just after the wrap
    assert(h.tick(kOn, 15.0f, true, true, 10) == 0.0f && h.status() == HoldStatus::Cooldown);
    assert(h.tick(kOn, 12.0f, true, true, 5 + kHoldCooldownMs) == 0.0f && h.status() == HoldStatus::Watching);
}

static void test_run_id() {
    WaterChange wc;
    assert(wc.run_id() == 0);
    assert(!wc.start(0.0f, 0.0f, 12.0f, true, kFull, false, 0));  // refused: id unchanged
    assert(wc.run_id() == 0);
    assert(wc.start(1.0f, 0.0f, 12.0f, true, kFull, false, 0) && wc.run_id() == 1);
    wc.stop("STOPPED");
    assert(wc.start(0.0f, 1.0f, 12.0f, true, kFull, false, 0) && wc.run_id() == 2);
}

int main() {
    test_settings();
    test_off_and_watching();
    test_confirm_then_start();
    test_ripple_and_busy_restart_confirm();
    test_cycle_with_water_change();
    test_never_past_full();
    test_faults();
    test_drop_too_large();
    test_millis_rollover();
    test_run_id();
    puts("test_level_hold: all passed");
    return 0;
}
