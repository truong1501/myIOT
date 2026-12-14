#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "app_config.h"
#include "control_logic.h"
#include "water_change.h"
#include "elapsed.h"

static bool is(const char* a, const char* b) { return strcmp(a, b) == 0; }

static void test_pump_stop_reason() {
    // args: is_in, ota, overflow, wc_was_active, wc_active, wc_result, manual_timeout
    assert(is(pump_stop_reason(true, true, true, true, false, "DONE", true), "OTA"));
    assert(is(pump_stop_reason(true, false, true, true, true, "IDLE", false), "OVERFLOW"));
    assert(is(pump_stop_reason(false, false, true, false, false, "IDLE", true), "MANUAL_TIMEOUT"));  // overflow only cuts IN
    assert(is(pump_stop_reason(true, false, false, true, false, "TIMEOUT", false), "TIMEOUT"));
    assert(is(pump_stop_reason(false, false, false, true, false, "STOPPED", false), "STOPPED"));
    assert(is(pump_stop_reason(false, false, false, true, true, "IDLE", false), "DRAIN_DONE"));
    assert(is(pump_stop_reason(true, false, false, false, false, "IDLE", true), "MANUAL_TIMEOUT"));
    assert(is(pump_stop_reason(true, false, false, false, false, "IDLE", false), "USER_STOP"));
}

static void test_fan_mode_names() {
    assert(fan_mode_from_name("fixed") == kFanModeFixed);
    assert(fan_mode_from_name("setpoint") == kFanModeSetpoint);
    assert(fan_mode_from_name("auto") == kFanModeSetpoint);  // old curve name maps to the setpoint mode
    assert(fan_mode_from_name("curve") == -1 && fan_mode_from_name("") == -1 && fan_mode_from_name(nullptr) == -1);
}

static void test_fan() {
    const FanCurve c{27.0f, 30.0f, 35};
    assert(fan_auto_duty(26.0f, true, c, 0) == 0);
    assert(fan_auto_duty(27.0f, true, c, 0) == 35);
    assert(fan_auto_duty(28.5f, true, c, 0) == 68);  // halfway: 35 + 0.5*65 = 67.5 -> 68
    assert(fan_auto_duty(30.0f, true, c, 0) == 100);
    assert(fan_auto_duty(35.0f, true, c, 0) == 100);
    // Hysteresis: a running fan keeps going just below temp_on, a stopped one does not start.
    assert(fan_auto_duty(26.8f, true, c, 35) == 35);
    assert(fan_auto_duty(26.8f, true, c, 0) == 0);
    assert(fan_auto_duty(26.6f, true, c, 35) == 0);
    // Failsafe on lost sensor / bad curve.
    assert(fan_auto_duty(20.0f, false, c, 0) == kFanFailsafeDuty);
    assert(fan_auto_duty(NAN, true, c, 0) == kFanFailsafeDuty);
    assert(fan_auto_duty(20.0f, true, FanCurve{30.0f, 30.0f, 0}, 0) == kFanFailsafeDuty);
    assert(!valid_fan_curve({30.0f, 29.0f, 10}) && !valid_fan_curve({20.0f, 25.0f, 101}));
}

static void test_parsers() {
    uint8_t d = 7;
    assert(parse_duty("0", d) && d == 0);
    assert(parse_duty(" 100 ", d) && d == 100);
    assert(!parse_duty("101", d) && !parse_duty("-1", d) && !parse_duty("", d));
    assert(!parse_duty("5x", d) && !parse_duty("auto", d) && !parse_duty(nullptr, d));
    assert(valid_ipv4("192.168.1.7") && valid_ipv4("0.0.0.0"));
    assert(!valid_ipv4("192.168.1") && !valid_ipv4("192.168.1.256") && !valid_ipv4("a.b.c.d"));
    assert(!valid_ipv4("1.2.3.4.5") && !valid_ipv4("") && !valid_ipv4("1..2.3"));
    assert(expire_after_seconds(10) == 60 && expire_after_seconds(900) == 2730);
}

static void test_water_change() {
    const uint32_t max_ms = 60000;
    WaterChange wc;
    // Refusals.
    assert(!wc.start(0, 0, 20, true, 15, false, 0) && is(wc.result(), "BAD_AMOUNT"));
    assert(!wc.start(-1, 0, 20, true, 15, false, 0) && is(wc.result(), "BAD_AMOUNT"));
    assert(!wc.start(3, 0, NAN, false, 15, false, 0) && is(wc.result(), "DISTANCE_INVALID"));
    assert(!wc.start(0, 3, 20, true, 0, false, 0) && is(wc.result(), "FULL_LEVEL_NOT_SET"));
    assert(!wc.start(0, 3, 20, true, 15, true, 0) && is(wc.result(), "OVERFLOW"));
    assert(!wc.active());

    // Full change: surface at 15 cm (full), drain 3 cm -> 18 cm, then fill 3 cm back to 15.
    assert(wc.start(3, 3, 15, true, 15, false, 0) && wc.phase() == WcPhase::Draining);
    assert(fabsf(wc.target_cm() - 18.0f) < 0.01f);
    WcOutput o = wc.tick(16, true, false, 15, max_ms, 1000);
    assert(!o.fill_on && o.drain_on);
    o = wc.tick(18.1f, true, false, 15, max_ms, 2000);
    assert(wc.phase() == WcPhase::Filling && o.fill_on && !o.drain_on);
    assert(fabsf(wc.target_cm() - 15.1f) < 0.01f);
    o = wc.tick(16, true, false, 15, max_ms, 3000);
    assert(o.fill_on);
    o = wc.tick(15.0f, true, false, 15, max_ms, 4000);
    assert(!o.fill_on && !wc.active() && is(wc.result(), "DONE"));

    // Filling never targets above the full mark.
    assert(wc.start(0, 10, 18, true, 15, false, 0) && fabsf(wc.target_cm() - 15.0f) < 0.01f);
    // Overflow probe cuts the fill immediately.
    o = wc.tick(17, true, true, 15, max_ms, 100);
    assert(!o.fill_on && !wc.active() && is(wc.result(), "OVERFLOW"));

    // Timeout per phase.
    assert(wc.start(5, 0, 15, true, 15, false, 0));
    assert(wc.tick(16, true, false, 15, max_ms, max_ms).drain_on);
    o = wc.tick(16, true, false, 15, max_ms, max_ms + 1);
    assert(!o.drain_on && is(wc.result(), "TIMEOUT"));

    // Lost distance: short glitches tolerated, > 5 s stops.
    assert(wc.start(5, 0, 15, true, 15, false, 0));
    assert(wc.tick(NAN, false, false, 15, max_ms, 4000).drain_on);
    o = wc.tick(NAN, false, false, 15, max_ms, 5001);
    assert(!o.drain_on && is(wc.result(), "DISTANCE_LOST"));

    // Manual stop and refusal while busy keeps the running result.
    assert(wc.start(5, 0, 15, true, 15, false, 0));
    assert(!wc.start(0, 0, 15, true, 15, false, 0) && is(wc.result(), "RUNNING"));
    wc.stop("STOPPED");
    assert(!wc.active() && !wc.tick(15, true, false, 15, max_ms, 10).drain_on);
}

static void test_login() {
    assert(valid_admin_user(kDefaultAdminUser) && valid_admin_pass(kDefaultAdminPass));  // factory admin / admin
    assert(valid_admin_user("truong_01") && !valid_admin_user("") && !valid_admin_user("a:b"));
    assert(!valid_admin_user("hai tu") && !valid_admin_user("ten\xc3\xa1"));  // no spaces, ASCII only
    assert(!valid_admin_user("123456789012345678901234567890123"));            // 33 chars > 32
    assert(valid_admin_user("12345678901234567890123456789012"));              // 32 chars fit
    assert(valid_admin_pass("abcd") && !valid_admin_pass("abc") && valid_admin_pass("pass word:1"));
    char long_pass[70];
    memset(long_pass, 'x', 65);
    long_pass[65] = '\0';
    assert(!valid_admin_pass(long_pass));  // 65 chars do not fit admin_pass[65]
    long_pass[64] = '\0';
    assert(valid_admin_pass(long_pass));   // 64 chars fit
}

// Stamps taken by the web/MQTT handlers (millis() after loop() read now) are a few ms AHEAD of the now that
// control_tick gets. Before 1.4.6 plain now - since wrapped to ~4.29e9: a manual pump run was cut in the very loop
// it started (pump_in "40" accepted, pump stayed 0), a water change ended as TIMEOUT/DISTANCE_LOST at once.
static void test_stamp_ahead_of_now() {
    assert(elapsed_ms(1000, 1005) == 0 && elapsed_ms(1005, 1000) == 5 && elapsed_ms(7, 7) == 0);
    assert(elapsed_ms(0x100, 0xFFFFFF00u) == 0x200);  // millis() roll-over
    const uint32_t limit = 30000;  // manual_max_s = 30
    assert(!manual_run_expired(1000, 1005 | 1, limit));  // the bug: stamp 5 ms ahead
    assert(!manual_run_expired(1000, 0, limit));         // not running
    assert(!manual_run_expired(30000, 1, limit) && manual_run_expired(30001, 1, limit));
    assert(manual_run_expired(0x100, 0xFFFFFF00u - limit, limit));  // limit across the roll-over
    WaterChange wc;
    const uint32_t max_ms = 600000;
    assert(wc.start(5, 0, 15, true, 15, false, 1005));       // started from a handler at millis() = 1005
    WcOutput o = wc.tick(15, true, false, 15, max_ms, 1000);  // control_tick with the loop's older now
    assert(wc.active() && o.drain_on && !is(wc.result(), "TIMEOUT"));
    o = wc.tick(NAN, false, false, 15, max_ms, 1001);          // one bad distance reading: not "lost" yet
    assert(wc.active() && o.drain_on);
    o = wc.tick(15, true, false, 15, max_ms, 1005 + max_ms + 1);
    assert(!wc.active() && is(wc.result(), "TIMEOUT"));        // the real timeout still works
}

int main() {
    test_fan_mode_names();
    test_pump_stop_reason();
    test_fan();
    test_parsers();
    test_water_change();
    test_login();
    test_stamp_ahead_of_now();
    puts("PASS: fan curve + hysteresis + failsafe, parsers, water change drain/fill/overflow/timeout/sensor loss, web login rules, stamps ahead of now (1.4.6 pump fix)");
}
