#include <Arduino.h>
#include <Preferences.h>
#include "tinyml.h"
#include "app_state.h"
#include "elapsed.h"
#include "level_hold.h"
#include "actuators.h"
#include "mqtt_bridge.h"
#include "ota.h"
#include "sampling_config.h"

AppConfig g_config;
AppState g_state;

namespace {
constexpr uint32_t kDistanceFreshMs = 2000;

const char* last_wc_result = nullptr;
WcPhase last_wc_phase = WcPhase::Idle;

FanPi fan_pi;
uint8_t fan_pi_mode_seen = 0xFF;  // last fan mode control_tick ran with; a change re-enters the PI bumplessly

// "Kiểm tra quạt" (web only): ramp the fan from kTestStartPct by kTestStepPct every kTestStepMs until the user
// says it spins; that duty + 5 becomes fan_min_duty (capped at kTestMaxMinDuty). Gives up after kTestTimeoutMs.
constexpr uint8_t kTestStartPct = 10, kTestStepPct = 5, kTestMaxMinDuty = 80;
constexpr uint32_t kTestStepMs = 2000, kTestTimeoutMs = 60000;
// Manual pump runs (web, MQTT, HA, Jarvis) stop on their own after g_config.manual_max_s. 0 = not running.
uint32_t manual_in_since = 0, manual_out_since = 0;
bool wc_was_active = false;  // water change running on the last control_tick (pump-stop reason)
bool fan_test_active = false;
uint32_t fan_test_started = 0;
uint8_t fan_test_duty_now = 0;

// Auto top-up ("Giữ mức nước"), see level_hold.h. Its settings live in their own NVS namespace "hold" (like TinyML),
// so AppConfig keeps its layout and a rollback to 1.4.x still reads the tank settings.
constexpr char kHoldNamespace[] = "hold";
HoldSettings hold_cfg = default_hold();
LevelHold hold;
HoldStatus hold_status_seen = HoldStatus::Off;

void hold_load() {
    Preferences prefs;
    if (prefs.begin(kHoldNamespace, true)) {  // read-only: fails (defaults stay) before the first save
        hold_cfg.enabled = prefs.getBool("on", false);
        hold_cfg.target_cm = prefs.getFloat("target", NAN);
        hold_cfg.drop_cm = prefs.getFloat("drop", kHoldDropDefaultCm);
        prefs.end();
    }
    if (!valid_hold_drop(hold_cfg.drop_cm)) hold_cfg.drop_cm = kHoldDropDefaultCm;
    if (hold_settings_error(hold_cfg, g_config.full_distance_cm)) hold_cfg.enabled = false;  // e.g. full level reset
}

bool hold_save(const HoldSettings& h) {
    Preferences prefs;
    if (!prefs.begin(kHoldNamespace, false)) return false;
    const bool ok = prefs.putBool("on", h.enabled) > 0 && prefs.putFloat("target", h.target_cm) == sizeof(float) &&
                    prefs.putFloat("drop", h.drop_cm) == sizeof(float);
    prefs.end();
    return ok;
}

bool read_number(JsonVariantConst v, const char* key, float& out) {
    JsonVariantConst x = v[key];
    if (x.isNull()) return true;  // absent: keep current value
    if (!x.is<float>()) return false;
    out = x.as<float>();
    return isfinite(out);
}

template <typename T>
bool read_int(JsonVariantConst v, const char* key, T& out, long lo, long hi) {
    JsonVariantConst x = v[key];
    if (x.isNull()) return true;
    if (!x.is<long>()) return false;
    const long value = x.as<long>();
    if (value < lo || value > hi) return false;
    out = static_cast<T>(value);
    return true;
}

void set_output(Actuator a, uint8_t duty) {
    if (actuator_duty(a) == duty) return;
    actuator_write(a, duty);
    mqtt_notify_state();
}
}  // namespace

float control_distance_cm(uint32_t now, bool& valid) {
    const auto& d = g_state.distance;
    valid = d.reading.status == ReadingStatus::Ok && d.reading.median_ready &&
            now - d.uptime_ms < kDistanceFreshMs;
    return valid ? d.reading.median_cm : NAN;
}

void control_begin() {
    hold_load();
    if (hold_cfg.enabled)
        Serial.printf("Level hold: on, keep %.1f cm, top up after %.1f cm drop\n", hold_cfg.target_cm, hold_cfg.drop_cm);
}

bool control_temperature_valid(uint32_t now) {
    return valid_water_sample(g_state.water) && now - g_state.water.uptime_ms < kTemperatureStaleMs;
}

bool control_set(const char* name, const char* value, const char*& error) {
    uint8_t duty = 0;
    if (strcmp(name, "fan") == 0) {
        // Same persisted setting as the web "Chế độ quạt", so every UI agrees after reboot.
        AppConfig next = g_config;
        const int mode = fan_mode_from_name(value);
        if (mode == kFanModeSetpoint) {
            next.fan_fixed = kFanModeSetpoint;
        } else if (mode < 0 && parse_duty(value, duty)) {
            next.fan_fixed = kFanModeFixed;
            next.fan_fixed_duty = duty;
        } else {
            error = "BAD_VALUE";
            return false;
        }
        if (!config_save(next)) {
            error = "NVS_WRITE_FAILED";
            return false;
        }
        g_config = next;
        mqtt_notify_settings();
        return true;
    }
    const bool in = strcmp(name, "pump_in") == 0;
    if (!in && strcmp(name, "pump_out") != 0) {
        error = "UNKNOWN_TARGET";
        return false;
    }
    if (!parse_duty(value, duty)) {
        error = "BAD_VALUE";
        return false;
    }
    if (duty > 0 && ota_locked()) {
        error = "OTA_IN_PROGRESS";
        return false;
    }
    if (in && duty > 0 && g_state.overflow) {
        error = "OVERFLOW";
        return false;
    }
    if (g_state.wc.active()) g_state.wc.stop("STOPPED_MANUAL");
    (in ? g_state.manual_in : g_state.manual_out) = duty;
    uint32_t& since = in ? manual_in_since : manual_out_since;
    since = duty ? (millis() | 1) : 0;  // a new "on" restarts the limit
    mqtt_notify_state();
    return true;
}

bool control_fan_test(const char* action, const char*& error) {
    if (strcmp(action, "start") == 0) {
        fan_test_active = true;
        fan_test_started = millis();
        fan_test_duty_now = kTestStartPct;
        Serial.println("Fan test: started");
    } else if (strcmp(action, "cancel") == 0) {
        if (fan_test_active) Serial.println("Fan test: cancelled");
        fan_test_active = false;
        fan_pi_mode_seen = 0xFF;
    } else if (strcmp(action, "spinning") == 0) {
        if (!fan_test_active) {
            error = "NOT_RUNNING";
            return false;
        }
        AppConfig next = g_config;
        const uint8_t d = fan_test_duty_now + 5;
        next.fan.min_duty = d > kTestMaxMinDuty ? kTestMaxMinDuty : d;
        if (next.fan_pi.max_duty < next.fan.min_duty) next.fan_pi.max_duty = next.fan.min_duty;
        if (!valid_tank_settings(next) || !config_save(next)) {
            error = "NVS_WRITE_FAILED";
            return false;
        }
        g_config = next;
        fan_test_active = false;
        fan_pi_mode_seen = 0xFF;
        Serial.printf("Fan test: spins at %u %%, fan_min_duty = %u %%\n", fan_test_duty_now, g_config.fan.min_duty);
        mqtt_notify_settings();
    } else {
        error = "BAD_VALUE";
        return false;
    }
    mqtt_notify_state();
    return true;
}

bool control_water_change(JsonVariantConst cmd, const char*& error) {
    const char* action = cmd["action"] | "";
    if (strcmp(action, "stop") == 0) {
        g_state.wc.stop("STOPPED");
        g_state.manual_in = g_state.manual_out = 0;
        mqtt_notify_state();
        return true;
    }
    if (ota_locked()) {
        error = "OTA_IN_PROGRESS";
        return false;
    }
    float drain = 0.0f, fill = 0.0f;
    if (strcmp(action, "change") == 0) {
        drain = cmd["drain_cm"] | NAN;
        fill = cmd["fill_cm"] | NAN;
    } else if (strcmp(action, "drain") == 0) {
        drain = cmd["cm"] | NAN;
    } else if (strcmp(action, "fill") == 0) {
        fill = cmd["cm"] | NAN;
    } else {
        error = "UNKNOWN_ACTION";
        return false;
    }
    if (g_state.wc.active()) {
        error = "BUSY";
        return false;
    }
    const uint32_t now = millis();
    bool valid = false;
    const float distance = control_distance_cm(now, valid);
    if (!g_state.wc.start(drain, fill, distance, valid, g_config.full_distance_cm,
                          g_state.overflow, now)) {
        error = g_state.wc.result();
        return false;
    }
    g_state.manual_in = g_state.manual_out = 0;
    mqtt_notify_state();
    return true;
}

bool control_apply_settings(JsonVariantConst s, const char*& error) {
    AppConfig next = g_config;
    bool ok = read_number(s, "fan_on_c", next.fan.temp_on_c) &&
              read_number(s, "fan_full_c", next.fan.temp_full_c) &&
              read_int(s, "fan_min_duty", next.fan.min_duty, 0, 100) &&
              read_int(s, "overflow_mv", next.overflow_mv, 0, 65535) &&
              read_int(s, "max_phase_s", next.max_phase_s, 0, 65535) &&
              read_int(s, "fill_duty", next.fill_duty, 0, 100) &&
              read_int(s, "drain_duty", next.drain_duty, 0, 100) &&
              read_int(s, "manual_max_s", next.manual_max_s, 0, 65535) &&
              read_int(s, "publish_period_s", next.publish_period_s, 0, 65535) &&
              read_int(s, "fan_fixed_duty", next.fan_fixed_duty, 0, 100) &&
              read_number(s, "fan_sp_c", next.fan_pi.setpoint_c) &&
              read_number(s, "fan_cool_rate_c_per_30min", next.fan_pi.cool_rate_30min) &&
              read_number(s, "fan_kp", next.fan_pi.kp) &&
              read_int(s, "fan_ti_s", next.fan_pi.ti_s, 0, 65535) &&
              read_number(s, "fan_k_outer", next.fan_pi.k_outer) &&
              read_number(s, "fan_db_c", next.fan_pi.deadband_c) &&
              read_number(s, "fan_hyst_c", next.fan_pi.hyst_c) &&
              read_int(s, "fan_max_duty", next.fan_pi.max_duty, 0, 100) &&
              read_int(s, "fan_slew", next.fan_pi.slew_pct_per_min, 0, 255) &&
              read_int(s, "fan_min_off_s", next.fan_pi.min_off_s, 0, 65535) &&
              read_int(s, "fan_off_delay_s", next.fan_pi.off_delay_s, 0, 65535) &&
              read_number(s, "fan_heater_c", next.fan_pi.heater_c);
    JsonVariantConst mode = s["fan_mode"];
    if (ok && !mode.isNull()) {
        const int m = fan_mode_from_name(mode.as<const char*>());
        ok = m >= 0;
        if (ok) next.fan_fixed = static_cast<uint8_t>(m);
    }
    JsonVariantConst full = s["full_distance_cm"];
    if (ok && full.is<const char*>() && strcmp(full.as<const char*>(), "current") == 0) {
        bool valid = false;
        next.full_distance_cm = control_distance_cm(millis(), valid);
        if (!valid) {
            error = "DISTANCE_INVALID";
            return false;
        }
    } else if (ok) {
        ok = read_number(s, "full_distance_cm", next.full_distance_cm);
    }
    JsonVariantConst tinyml_on = s["tinyml_enabled"];  // kept in its own NVS namespace, not in AppConfig
    if (!tinyml_on.isNull() && !tinyml_on.is<bool>()) ok = false;
    // Level hold (own NVS namespace): hold_enabled, hold_drop_cm, hold_target_cm (cm or "current").
    // Switching it on without hold_target_cm keeps the level of that moment ("mức ban đầu").
    HoldSettings hold_next = hold_cfg;
    JsonVariantConst hold_on = s["hold_enabled"], hold_target = s["hold_target_cm"];
    const bool hold_touched = !hold_on.isNull() || !hold_target.isNull() || !s["hold_drop_cm"].isNull();
    if (ok && !hold_on.isNull()) {
        ok = hold_on.is<bool>();
        if (ok) hold_next.enabled = hold_on.as<bool>();
    }
    if (ok) ok = read_number(s, "hold_drop_cm", hold_next.drop_cm);
    bool hold_current = hold_target.is<const char*>() && strcmp(hold_target.as<const char*>(), "current") == 0;
    if (ok && !hold_current) ok = read_number(s, "hold_target_cm", hold_next.target_cm);
    if (ok && hold_next.enabled && !hold_cfg.enabled && hold_target.isNull()) hold_current = true;
    if (!ok || !valid_tank_settings(next)) {
        error = "INVALID_SETTINGS";
        return false;
    }
    if (hold_current) {
        bool valid = false;
        hold_next.target_cm = control_distance_cm(millis(), valid);
        if (!valid) {
            error = "DISTANCE_INVALID";
            return false;
        }
    }
    // Never hold above the full level: a level taken a hair above it (sensor noise) is held at the full level.
    if (hold_next.enabled && isfinite(hold_next.target_cm) && next.full_distance_cm > 0.0f &&
        hold_next.target_cm < next.full_distance_cm)
        hold_next.target_cm = next.full_distance_cm;
    if (const char* hold_error = hold_settings_error(hold_next, next.full_distance_cm)) {
        error = hold_error;
        return false;
    }
    if (!config_save(next) || (hold_touched && !hold_save(hold_next))) {
        error = "NVS_WRITE_FAILED";
        return false;
    }
    g_config = next;
    if (hold_touched) {
        // New hold settings while a top-up runs (e.g. "Tắt"): stop that fill, the new settings decide from here.
        if (hold.filling() && g_state.wc.active() && g_state.wc.run_id() == hold.run()) g_state.wc.stop("STOPPED");
        hold_cfg = hold_next;
        hold.reset();  // saving the hold settings again also clears a latched fault
        if (hold_cfg.enabled)
            Serial.printf("Level hold: on, keep %.1f cm, top up after %.1f cm drop\n", hold_cfg.target_cm, hold_cfg.drop_cm);
        else
            Serial.println("Level hold: off");
        mqtt_notify_state();
    }
    if (!tinyml_on.isNull() && !tinyml_set_enabled(tinyml_on.as<bool>())) {
        error = "TINYML_NOT_AVAILABLE";
        return false;
    }
    mqtt_notify_settings();
    return true;
}

void control_tick(uint32_t now) {
    bool valid = false;
    const float distance = control_distance_cm(now, valid);
    const WcOutput wc = g_state.wc.tick(distance, valid, g_state.overflow, g_config.full_distance_cm,
                                        g_config.max_phase_s * 1000UL, now);
    const uint32_t limit_ms = g_config.manual_max_s * 1000UL;
    auto limit = [&](uint8_t& duty, uint32_t& since, const char* name) {
        if (!duty) {
            since = 0;
        } else if (manual_run_expired(now, since, limit_ms)) {
            duty = 0;
            since = 0;
            Serial.printf("Manual pump %s stopped after the %u s limit\n", name, g_config.manual_max_s);
            mqtt_notify_state();
        }
    };
    const bool timeout_in = g_state.manual_in && manual_run_expired(now, manual_in_since, limit_ms);
    const bool timeout_out = g_state.manual_out && manual_run_expired(now, manual_out_since, limit_ms);
    limit(g_state.manual_in, manual_in_since, "IN");
    limit(g_state.manual_out, manual_out_since, "OUT");

    // Level hold: notice the end of its own fill, then maybe start the next top-up (as a water-change fill, so all
    // of its limits apply). The fill itself starts on the next tick.
    bool hold_fill_ended = false;
    if (hold.filling() && (!g_state.wc.active() || g_state.wc.run_id() != hold.run())) {
        const char* result = g_state.wc.run_id() == hold.run() ? g_state.wc.result() : "STOPPED";
        hold.ended(result, now);
        hold_fill_ended = true;
        Serial.printf("Level hold: top-up ended, %s%s\n", result, hold.fault() ? " -> hold stopped (fault)" : "");
    }
    const bool hold_can_start = !g_state.wc.active() && !g_state.manual_in && !g_state.manual_out && !ota_locked() &&
                                !g_state.overflow && g_config.full_distance_cm > 0.0f;
    const float topup_cm = hold.tick(hold_cfg, distance, valid, hold_can_start, now);
    if (topup_cm > 0.0f) {
        if (g_state.wc.start(0.0f, topup_cm, distance, valid, g_config.full_distance_cm, g_state.overflow, now)) {
            hold.started(g_state.wc.run_id(), now);
            Serial.printf("Level hold: %.1f cm low, topping up to %.1f cm\n", topup_cm, g_state.wc.target_cm());
        } else {
            hold.refused(g_state.wc.result(), now);
            Serial.printf("Level hold: top-up refused, %s\n", g_state.wc.result());
        }
    }
    if (hold.status() != hold_status_seen) {
        hold_status_seen = hold.status();
        if (hold_status_seen == HoldStatus::Fault) Serial.printf("Level hold: fault %s\n", hold.fault());
        mqtt_notify_state();
    }

    uint8_t in = g_state.manual_in, out = g_state.manual_out;
    if (g_state.wc.active()) {
        in = wc.fill_on ? g_config.fill_duty : 0;
        out = wc.drain_on ? g_config.drain_duty : 0;
    }
    if (g_state.overflow) {
        in = 0;  // hard interlock, independent of who asked for the pump
        if (g_state.manual_in) {
            g_state.manual_in = 0;
            Serial.println("OVERFLOW: pump IN cut");
        }
    }
    const bool ota = ota_locked();
    if (ota) {
        // OTA running: both pumps off whatever asked for them (the guard already refused to start while one ran).
        in = out = 0;
        g_state.manual_in = g_state.manual_out = 0;
        if (g_state.wc.active()) g_state.wc.stop("STOPPED_OTA");
    }
    const bool wc_active = g_state.wc.active();
    auto note_stop = [&](uint8_t was, uint8_t is, bool is_in, bool timed_out) {
        if (!was || is) return;
        g_state.pump_stop_which = is_in ? "in" : "out";
        g_state.pump_stop_reason = pump_stop_reason(is_in, ota, g_state.overflow, wc_was_active, wc_active,
                                                    g_state.wc.result(), timed_out);
        if (hold_fill_ended && strcmp(g_state.pump_stop_reason, "DONE") == 0) g_state.pump_stop_reason = "HOLD_DONE";
        g_state.pump_stop_uptime_s = now / 1000;
        Serial.printf("Pump %s stopped: %s\n", is_in ? "IN" : "OUT", g_state.pump_stop_reason);
        mqtt_notify_state();
    };
    note_stop(actuator_duty(kPumpIn), in, true, timeout_in);
    note_stop(actuator_duty(kPumpOut), out, false, timeout_out);
    wc_was_active = wc_active;
    set_output(kPumpIn, in);
    set_output(kPumpOut, out);

    const bool temp_ok = control_temperature_valid(now);
    if (g_config.fan_fixed != fan_pi_mode_seen) {
        fan_pi_mode_seen = g_config.fan_fixed;
        if (fan_pi_mode_seen == kFanModeSetpoint) fan_pi.reset(actuator_duty(kFan), now);
    }
    uint8_t fan;
    if (ota) {
        // Safe fan during OTA: the stateless temperature curve (100 % failsafe if the sensor is lost).
        fan_test_active = false;
        fan_pi_mode_seen = 0xFF;  // the PI restarts bumplessly if the update fails
        fan = fan_auto_duty(g_state.water.temperature_c, temp_ok, g_config.fan, actuator_duty(kFan));
    } else if (fan_test_active) {
        const uint32_t t = elapsed_ms(now, fan_test_started);
        if (t >= kTestTimeoutMs) {
            fan_test_active = false;  // nobody confirmed: back to the saved mode
            fan_pi_mode_seen = 0xFF;
            Serial.println("Fan test: timed out, nothing saved");
            fan = 0;
        } else {
            const uint32_t d = kTestStartPct + kTestStepPct * (t / kTestStepMs);
            fan = fan_test_duty_now = d > 100 ? 100 : static_cast<uint8_t>(d);
        }
    } else if (g_config.fan_fixed == kFanModeFixed) {
        fan = g_config.fan_fixed_duty;
    } else if (g_config.fan_fixed == kFanModeSetpoint) {
        fan = fan_pi.update(g_state.water.temperature_c, temp_ok, g_config.fan_pi, g_config.fan.min_duty, now);
    } else {
        fan = fan_auto_duty(g_state.water.temperature_c, temp_ok, g_config.fan, actuator_duty(kFan));
    }
    set_output(kFan, fan);

    if (g_state.wc.phase() != last_wc_phase || g_state.wc.result() != last_wc_result) {
        last_wc_phase = g_state.wc.phase();
        last_wc_result = g_state.wc.result();
        if (g_state.wc.active())
            Serial.printf("Water change: %s -> target %.1f cm\n", wc_phase_name(last_wc_phase), g_state.wc.target_cm());
        else
            Serial.printf("Water change: idle, result=%s\n", last_wc_result);
        mqtt_notify_state();
    }
}

void write_state_json(JsonObject o, uint32_t now) {
    o["uptime_s"] = now / 1000;
    const bool temp_ok = control_temperature_valid(now);
    if (temp_ok) {
        o["water_temperature_c"] = g_state.water.temperature_c;
        o["temperature_error"] = nullptr;
    } else {
        o["water_temperature_c"] = nullptr;
        o["temperature_error"] = g_state.water.error ? g_state.water.error : "STALE";
    }
    bool dist_ok = false;
    const float d = control_distance_cm(now, dist_ok);
    if (dist_ok) o["distance_cm"] = d;
    else o["distance_cm"] = nullptr;
    if (g_state.distance.reading.status == ReadingStatus::Ok) o["distance_raw_cm"] = g_state.distance.reading.raw_cm;
    else o["distance_raw_cm"] = nullptr;
    if (dist_ok && g_config.full_distance_cm > 0.0f) o["below_full_cm"] = d - g_config.full_distance_cm;
    else o["below_full_cm"] = nullptr;
    o["level_mv"] = g_state.level_mv;
    o["overflow"] = g_state.overflow;
    o["pump_in"] = actuator_duty(kPumpIn);
    o["pump_out"] = actuator_duty(kPumpOut);
    o["fan"] = actuator_duty(kFan);
    o["fan_mode"] = fan_mode_name(g_config.fan_fixed);
    if (fan_test_active) {
        o["fan_status"] = "test";
        o["fan_test_duty"] = fan_test_duty_now;
    } else if (g_config.fan_fixed == kFanModeSetpoint) {
        const FanPiSettings& p = g_config.fan_pi;
        o["fan_status"] = fan_status_name(fan_pi.status(p, now));
        o["fan_state"] = fan_state_name(fan_pi.state());
        o["fan_setpoint_c"] = p.setpoint_c;
        const float err = fan_pi.error_c(p);
        if (isfinite(err)) o["fan_error_c"] = err;
        else o["fan_error_c"] = nullptr;
        o["fan_target_rate_c_per_h"] = fan_pi.target_rate_now(p);
        float rate = 0;
        if (fan_pi.cool_rate(rate)) o["cool_rate_c_per_h"] = rate;  // + = cooling
        else o["cool_rate_c_per_h"] = nullptr;
        const int eta = fan_pi.eta_min(p);
        if (eta >= 0) o["fan_eta_min"] = eta;
        else o["fan_eta_min"] = nullptr;
        o["fan_pi_i"] = fan_pi.integral();
    }
    o["chip_temp_c"] = roundf(temperatureRead() * 10) / 10;  // ESP32 internal sensor, rough (±few °C)
    write_tinyml_json(o, now);  // forecast, display only
    JsonObject wc = o.createNestedObject("wc");
    wc["phase"] = wc_phase_name(g_state.wc.phase());
    if (g_state.wc.active()) wc["target_cm"] = g_state.wc.target_cm();
    else wc["target_cm"] = nullptr;
    wc["result"] = g_state.wc.result();
    JsonObject hs = o.createNestedObject("hold");  // -> hold_status, hold_deficit_cm, ... on CoreIOT
    hs["status"] = hold_status_name(hold.status());
    const float deficit = hold.deficit_cm();
    if (isfinite(deficit)) hs["deficit_cm"] = roundf(deficit * 10) / 10;
    else hs["deficit_cm"] = nullptr;
    hs["fault"] = hold.fault();
    hs["last"] = hold.last_result();
    hs["topups"] = hold.topups();
    JsonObject ps = o.createNestedObject("pump_stop");  // -> pump_stop_which/_reason/_uptime_s on CoreIOT
    ps["which"] = g_state.pump_stop_which;
    ps["reason"] = g_state.pump_stop_reason;
    if (g_state.pump_stop_which) ps["uptime_s"] = g_state.pump_stop_uptime_s;
    else ps["uptime_s"] = nullptr;
    JsonObject cmd = o.createNestedObject("cmd");
    cmd["seq"] = g_state.cmd_seq;
    cmd["name"] = g_state.cmd_name;
    cmd["error"] = g_state.cmd_error;
}

void write_settings_json(JsonObject o) {
    o["fan_on_c"] = g_config.fan.temp_on_c;
    o["fan_full_c"] = g_config.fan.temp_full_c;
    o["fan_min_duty"] = g_config.fan.min_duty;
    o["full_distance_cm"] = g_config.full_distance_cm;
    o["overflow_mv"] = g_config.overflow_mv;
    o["max_phase_s"] = g_config.max_phase_s;
    o["fill_duty"] = g_config.fill_duty;
    o["drain_duty"] = g_config.drain_duty;
    o["manual_max_s"] = g_config.manual_max_s;
    o["publish_period_s"] = g_config.publish_period_s;
    o["fan_mode"] = fan_mode_name(g_config.fan_fixed);
    o["fan_fixed_duty"] = g_config.fan_fixed_duty;
    const FanPiSettings& p = g_config.fan_pi;
    o["fan_sp_c"] = p.setpoint_c;
    o["fan_kp"] = p.kp;
    o["fan_ti_s"] = p.ti_s;
    o["fan_db_c"] = p.deadband_c;
    o["fan_hyst_c"] = p.hyst_c;
    o["fan_max_duty"] = p.max_duty;
    o["fan_slew"] = p.slew_pct_per_min;
    o["fan_cool_rate_c_per_30min"] = p.cool_rate_30min;
    o["fan_k_outer"] = p.k_outer;
    o["fan_heater_c"] = p.heater_c;
    o["fan_min_off_s"] = p.min_off_s;
    o["fan_off_delay_s"] = p.off_delay_s;
    o["hold_enabled"] = hold_cfg.enabled;
    if (isfinite(hold_cfg.target_cm)) o["hold_target_cm"] = hold_cfg.target_cm;
    else o["hold_target_cm"] = nullptr;
    o["hold_drop_cm"] = hold_cfg.drop_cm;
}
