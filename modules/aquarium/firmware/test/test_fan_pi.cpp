// Fan setpoint mode: unit checks plus a simulated tank (first-order thermal model, DS18B20 quantisation).
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "fan_control.h"

namespace {

struct SimResult {
    float reach_h = -1;        // first time T <= sp + 0.2
    float settle_h = -1;       // from when |T - sp| <= 0.2 holds until the end
    float min_temp = 99;
    int starts = 0, stops = 0;
    float avg_cool_c_per_30 = 0;   // mean cooling, start -> first reach of sp + 0.3
    float worst_cool_c_per_30 = 0; // steepest true cooling over any 15-min window, per 30 min
    float worst_slew_pct_per_min = 0;
    float final_temp = 0, final_duty = 0;
    float max_starts_per_hour = 0;
    bool cannot_reach_seen = false;
};

// dT/dt = (T_room - k_fan * duty - T) / tau. Full fan holds the tank k_fan °C below the room.
SimResult simulate(float t0, float room, const FanPiSettings& s, uint8_t min_duty, float hours,
                   bool noise = true, float tau_s = 7200.0f, float k_fan = 4.0f) {
    SimResult r;
    FanPi pi;
    float T = t0, reading = t0;
    const uint32_t total = static_cast<uint32_t>(hours * 3600);
    static float hist[16 * 60];
    float duty_hist[61] = {};
    FanState prev = FanState::Off;
    uint32_t last_transition = 0, approach_end = 0;
    int starts_in_hour[100] = {};
    srand(42);
    pi.reset(0, 0);
    uint8_t duty = 0;
    for (uint32_t t = 0; t <= total; ++t) {
        if (t % 2 == 0) {  // DS18B20: a reading every 2 s, 0.0625 °C steps, occasional ±1 LSB flicker
            float q = roundf(T / 0.0625f) * 0.0625f;
            if (noise) {
                const int k = rand() % 7;
                q += k == 0 ? 0.0625f : k == 1 ? -0.0625f : 0.0f;
            }
            reading = q;
        }
        duty = pi.update(reading, true, s, min_duty, t * 1000);
        const FanState st = pi.state();
        if (st != prev) {
            if (prev == FanState::Off) { ++r.starts; ++starts_in_hour[t / 3600]; }
            if (st == FanState::Off) ++r.stops;
            last_transition = t;
            prev = st;
        }
        if (pi.status(s, t * 1000) == FanStatus::CannotReach) r.cannot_reach_seen = true;
        duty_hist[t % 61] = duty;
        if (st == FanState::Run && t - last_transition > 61 && t >= 61) {
            const float d = fabsf(duty_hist[t % 61] - duty_hist[(t + 1) % 61]);
            if (d > r.worst_slew_pct_per_min) r.worst_slew_pct_per_min = d;
        }
        hist[t % (16 * 60)] = T;
        if (t >= 15 * 60) {
            const float per30 = (hist[(t - 15 * 60) % (16 * 60)] - T) * 2.0f;  // + = cooling
            if (per30 > r.worst_cool_c_per_30) r.worst_cool_c_per_30 = per30;
        }
        if (T < r.min_temp) r.min_temp = T;
        if (!approach_end && T <= s.setpoint_c + 0.3f) {
            approach_end = t;
            if (t > 0) r.avg_cool_c_per_30 = (t0 - T) / (t / 1800.0f);
        }
        if (r.reach_h < 0 && T <= s.setpoint_c + 0.2f) r.reach_h = t / 3600.0f;
        T += (room - k_fan * duty / 100.0f - T) / tau_s;
        if (fabsf(T - s.setpoint_c) <= 0.2f) {
            if (r.settle_h < 0) r.settle_h = t / 3600.0f;
        } else {
            r.settle_h = -1;
        }
    }
    r.final_temp = T;
    r.final_duty = duty;
    for (int h = 0; h < 100; ++h)
        if (starts_in_hour[h] > r.max_starts_per_hour) r.max_starts_per_hour = starts_in_hour[h];
    return r;
}

void print(const char* name, const SimResult& r) {
    printf("  %-38s reach %5.2f h | settle %5.2f h | avg %.2f max %.2f °C/30min | Tmin %.2f | starts %d "
           "stops %d (max %.0f/h) | slew %.1f %%/min | final %.2f °C @ %.0f %%%s\n",
           name, r.reach_h, r.settle_h, r.avg_cool_c_per_30, r.worst_cool_c_per_30, r.min_temp, r.starts,
           r.stops, r.max_starts_per_hour, r.worst_slew_pct_per_min, r.final_temp, r.final_duty,
           r.cannot_reach_seen ? " | CANNOT_REACH" : "");
}

void test_validation() {
    const FanPiSettings d = default_fan_pi();
    assert(valid_fan_pi(d, 35));
    FanPiSettings b = d;
    b.max_duty = 30; assert(!valid_fan_pi(b, 35));  // ceiling below the minimum
    b = d; b.kp = 0; assert(!valid_fan_pi(b, 35));
    b = d; b.ti_s = 10; assert(!valid_fan_pi(b, 35));
    b = d; b.setpoint_c = NAN; assert(!valid_fan_pi(b, 35));
    b = d; b.cool_rate_30min = 1.5f; assert(!valid_fan_pi(b, 35));
    b = d; b.cool_rate_30min = 0.05f; assert(!valid_fan_pi(b, 35));
    // Outer loop: proportional, capped at twice the per-30-min choice, zero inside the deadband.
    assert(FanPi::target_rate(0.05f, d) == 0.0f);
    assert(fabsf(FanPi::target_rate(0.25f, d) - 0.25f * d.k_outer) < 1e-4f);
    assert(fabsf(FanPi::target_rate(3.0f, d) - 1.0f) < 1e-4f);
    assert(fabsf(FanPi::target_rate(-3.0f, d) + 1.0f) < 1e-4f);
    assert(fan_status_name(FanStatus::CannotReach)[0] == 'c');
}

void test_unit() {
    const FanPiSettings s = default_fan_pi();
    FanPi pi;
    pi.reset(0, 0);  // cold tank: stays off
    for (uint32_t t = 0; t < 600; ++t) assert(pi.update(27.0f, true, s, 35, t * 1000) == 0);
    assert(pi.status(s, 600000) == FanStatus::Idle);
    FanPi hot;  // above sp + hysteresis: kick 1.5 s, then the minimum, held until there is rate data
    hot.reset(0, 0);
    assert(hot.update(29.0f, true, s, 35, 1000) == FanPi::kKickPct && hot.state() == FanState::Kick);
    assert(hot.update(29.0f, true, s, 35, 2000) == FanPi::kKickPct);
    uint8_t d = hot.update(29.0f, true, s, 35, 3000);
    assert(hot.state() == FanState::Run && d == 35);
    for (uint32_t t = 4; t < 240; ++t) assert(hot.update(29.0f, true, s, 35, t * 1000) == 35);
    FanPi bump;  // entering from another mode with the fan running carries on from its duty
    bump.reset(60, 0);
    assert(bump.state() == FanState::Run && bump.update(28.55f, true, s, 35, 1000) == 60);
    for (uint32_t t = 2; t < 1800; ++t) assert(bump.update(28.55f, true, s, 35, t * 1000) == 60);  // deadband, flat
    assert(bump.status(s, 1800000) == FanStatus::Holding);
    uint8_t last = 60;  // sensor lost: ramps at 5 %/min, never jumps
    for (uint32_t t = 1800; t < 1800 + 600; ++t) {
        const uint8_t x = bump.update(NAN, false, s, 35, t * 1000);
        assert(x >= last && x - last <= 1);
        last = x;
    }
    assert(bump.sensor_lost() && last == 100 && bump.status(s, 2400000) == FanStatus::SensorFail);
    const uint8_t back = bump.update(28.5f, true, s, 35, 2401 * 1000);  // back: no jump
    assert(!bump.sensor_lost() && back >= 99);
    // Owner's report 2026-12-12: fixed 55 %, switched to the setpoint mode with the water 0.6 °C below the
    // setpoint, and the fan kept running at 55 %. Now it stops on the first step.
    {
        FanPiSettings sp = s;
        sp.setpoint_c = 27.5f;
        FanPi sw;
        sw.reset(55, 0);
        assert(sw.state() == FanState::Run);
        assert(sw.update(26.9f, true, sp, 35, 1000) == 0 && sw.state() == FanState::Off);
        for (uint32_t t = 2; t < 1200; ++t) assert(sw.update(26.9f, true, sp, 35, t * 1000) == 0);
        // Warms up past sp + hyst: starts once the filtered reading crosses it (no min_off_s rest needed).
        uint32_t t = 1200;
        while (sw.state() == FanState::Off && t < 1500) sw.update(28.0f, true, sp, 35, t++ * 1000);
        assert(sw.state() == FanState::Kick && t < 1300);
    }
    {   // Running in this mode and the water drops below sp - hyst: straight to the minimum, off after the delay.
        FanPi run;
        run.reset(60, 0);
        assert(run.update(28.55f, true, s, 35, 1000) == 60);
        uint32_t t = 2;
        for (; t < 400; ++t) run.update(28.55f, true, s, 35, t * 1000);
        uint8_t d = 0;
        for (uint32_t k = 0; k < 120; ++k, ++t) d = run.update(28.0f, true, s, 35, t * 1000);  // EMA settles
        assert(d == 35 && run.state() == FanState::Run);
        for (uint32_t k = 0; k < s.off_delay_s + 5; ++k, ++t) d = run.update(28.0f, true, s, 35, t * 1000);
        assert(d == 0 && run.state() == FanState::Off);
    }
    {   // Entering with the fan running and the water near the setpoint keeps the old duty (bumpless).
        FanPi near;
        near.reset(50, 0);
        assert(near.update(28.4f, true, s, 35, 1000) == 50 && near.state() == FanState::Run);
    }
}

void test_simulation() {
    printf("Fan setpoint simulation (sp 28.5 °C, min duty 35 %%, tank tau 2 h, 24 h):\n");
    const float rates[3] = {0.25f, 0.5f, 1.0f};
    for (float rate : rates) {  // strong fan (full fan = room - 6 °C): every choice is reachable
        FanPiSettings s = default_fan_pi();
        s.cool_rate_30min = rate;
        char name[64];
        snprintf(name, sizeof(name), "%.2f °C/30min, room 31, start 30.5, fan -6", rate);
        const SimResult r = simulate(30.5f, 31.0f, s, 35, 24, true, 7200.0f, 6.0f);
        print(name, r);
        assert(r.reach_h > 0 && r.settle_h >= 0);
        assert(r.avg_cool_c_per_30 > 0.7f * rate && r.avg_cool_c_per_30 < 1.2f * rate);
        // Never much faster than chosen. At 0.25 the minimum duty alone already cools ~0.38 °C/30min here.
        assert(r.worst_cool_c_per_30 < 1.25f * rate + 0.15f);
        assert(r.min_temp > s.setpoint_c - 0.3f);
        assert(r.starts == 1 && r.stops == 0);
        assert(r.worst_slew_pct_per_min <= (rate > 0.75f ? 5.0f : 3.0f));
        assert(fabsf(r.final_temp - s.setpoint_c) < 0.2f);
    }
    for (float rate : rates) {  // weaker fan (room - 4 °C): the fast choices are limited by physics
        FanPiSettings s = default_fan_pi();
        s.cool_rate_30min = rate;
        char name[64];
        snprintf(name, sizeof(name), "%.2f °C/30min, room 31, start 30.5, fan -4", rate);
        const SimResult r = simulate(30.5f, 31.0f, s, 35, 24);
        print(name, r);
        assert(r.worst_cool_c_per_30 < 1.25f * rate + 0.15f && r.min_temp > s.setpoint_c - 0.3f);
        assert(r.starts == 1 && r.stops == 0 && fabsf(r.final_temp - s.setpoint_c) < 0.2f);
    }

    FanPiSettings s = default_fan_pi();
    SimResult big = simulate(31.0f, 33.0f, s, 35, 24, true, 14400.0f, 6.0f);  // big slow tank, 2.5 °C to go
    print("0.50, big tank tau 4 h, room 33, start 31", big);
    assert(big.worst_cool_c_per_30 < 1.25f * 0.5f + 0.15f && fabsf(big.final_temp - s.setpoint_c) < 0.25f);
    assert(!big.cannot_reach_seen);  // slow but still cooling: not "cannot reach"

    SimResult hot = simulate(31.0f, 34.0f, s, 35, 6);  // full fan only reaches 30 °C
    print("0.50, room 34 (cannot reach)", hot);
    assert(hot.cannot_reach_seen && hot.final_duty == 100);

    SimResult mild = simulate(28.8f, 29.0f, s, 35, 24);  // needs less than the minimum duty: slow cycling
    print("0.50, room 29 (needs < min duty)", mild);
    assert(mild.max_starts_per_hour <= 2 && mild.starts >= 1 && mild.starts <= 12);
    assert(mild.min_temp > s.setpoint_c - 1.2f);

    SimResult cool = simulate(28.0f, 27.0f, s, 35, 12);
    print("0.50, room 27", cool);
    assert(cool.starts == 0);

    SimResult clean = simulate(30.5f, 31.0f, s, 35, 24, false);
    print("0.50, room 31, no sensor noise", clean);
    assert(clean.starts == 1 && clean.stops == 0 && fabsf(clean.final_temp - s.setpoint_c) < 0.2f);
}

}  // namespace

int main() {
    test_validation();
    test_unit();
    test_simulation();
    puts("PASS: fan setpoint (temperature + cooling speed): outer/inner loop, kick, deadband, bumpless entry, "
         "failsafe ramp, cannot-reach flag, 24 h tank simulation for 0.25/0.5/1.0 °C per 30 min");
    return 0;
}
