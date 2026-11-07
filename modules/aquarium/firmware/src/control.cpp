#include <Arduino.h>
#include "app_state.h"
#include "actuators.h"
#include "mqtt_bridge.h"
#include "sampling_config.h"

AppConfig g_config;
AppState g_state;

namespace {
constexpr uint32_t kDistanceFreshMs = 2000;

const char* last_wc_result = nullptr;
WcPhase last_wc_phase = WcPhase::Idle;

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

bool control_temperature_valid(uint32_t now) {
    return valid_water_sample(g_state.water) && now - g_state.water.uptime_ms < kTemperatureStaleMs;
}

bool control_set(const char* name, const char* value, const char*& error) {
    uint8_t duty = 0;
    if (strcmp(name, "fan") == 0) {
        // Same persisted setting as the web "Chế độ quạt", so every UI agrees after reboot.
        AppConfig next = g_config;
        if (strcmp(value, "auto") == 0) {
            next.fan_fixed = 0;
        } else if (parse_duty(value, duty)) {
            next.fan_fixed = 1;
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
    if (in && duty > 0 && g_state.overflow) {
        error = "OVERFLOW";
        return false;
    }
    if (g_state.wc.active()) g_state.wc.stop("STOPPED_MANUAL");
    (in ? g_state.manual_in : g_state.manual_out) = duty;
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
              read_int(s, "publish_period_s", next.publish_period_s, 0, 65535) &&
              read_int(s, "fan_fixed_duty", next.fan_fixed_duty, 0, 100);
    JsonVariantConst mode = s["fan_mode"];
    if (ok && !mode.isNull()) {
        const char* m = mode.as<const char*>();
        ok = m && (strcmp(m, "auto") == 0 || strcmp(m, "fixed") == 0);
        if (ok) next.fan_fixed = strcmp(m, "fixed") == 0;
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
    if (!ok || !valid_tank_settings(next)) {
        error = "INVALID_SETTINGS";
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

void control_tick(uint32_t now) {
    bool valid = false;
    const float distance = control_distance_cm(now, valid);
    const WcOutput wc = g_state.wc.tick(distance, valid, g_state.overflow, g_config.full_distance_cm,
                                        g_config.max_phase_s * 1000UL, now);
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
    set_output(kPumpIn, in);
    set_output(kPumpOut, out);

    const uint8_t fan = g_config.fan_fixed
        ? g_config.fan_fixed_duty
        : fan_auto_duty(g_state.water.temperature_c, control_temperature_valid(now), g_config.fan,
                        actuator_duty(kFan));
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
    o["fan_mode"] = g_config.fan_fixed ? "fixed" : "auto";
    JsonObject wc = o.createNestedObject("wc");
    wc["phase"] = wc_phase_name(g_state.wc.phase());
    if (g_state.wc.active()) wc["target_cm"] = g_state.wc.target_cm();
    else wc["target_cm"] = nullptr;
    wc["result"] = g_state.wc.result();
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
    o["publish_period_s"] = g_config.publish_period_s;
    o["fan_mode"] = g_config.fan_fixed ? "fixed" : "auto";
    o["fan_fixed_duty"] = g_config.fan_fixed_duty;
}
