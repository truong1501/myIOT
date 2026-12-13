#pragma once

#include <ArduinoJson.h>
#include <math.h>
#include <string.h>
#include "board_pins.h"
#include "distance.h"
#include "water_temperature.h"

struct TelemetrySample {
    DistanceReading reading;
    uint32_t uptime_ms;
    uint32_t seq;
};

inline bool valid_tank_id(const char* id) {
    const size_t length = strlen(id);
    if (length == 0 || length > 32) return false;
    for (size_t i = 0; i < length; ++i) {
        const char c = id[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
    }
    return strcmp(id, "jarvis") != 0;  // the CoreIOT bridge treats "jarvis" as the Jarvis node
}

// Home Assistant identity: one per tank, not per board, so a replacement board keeps the same device, entities and
// history. MQTT topics and the client id still use the board's MAC-based node id.
//   identity "aquanode_<tank>" -> unique_id "aquanode_<tank>_<key>", device identifier, discovery node id
//   entity ids: tank_01 keeps the plain "sensor.aquanode_<key>"; any other tank gets "sensor.aquanode_<tank>_<key>"
inline bool ha_identity(char* output, size_t capacity, const char* tank_id) {
    const int n = snprintf(output, capacity, "aquanode_%s", tank_id);
    return n > 0 && static_cast<size_t>(n) < capacity;
}

inline bool ha_entity_prefix(char* output, size_t capacity, const char* tank_id) {
    const int n = strcmp(tank_id, "tank_01") == 0 ? snprintf(output, capacity, "aquanode")
                                                 : snprintf(output, capacity, "aquanode_%s", tank_id);
    return n > 0 && static_cast<size_t>(n) < capacity;
}

inline bool write_telemetry(char* output, size_t capacity, const TelemetrySample& sample,
                            const char* device_id, const char* boot_id) {
    StaticJsonDocument<512> doc;
    const auto& reading = sample.reading;
    const bool valid = reading.status == ReadingStatus::Ok &&
                       reading.raw_cm >= 2.0f && reading.raw_cm <= 400.0f;
    doc["schema_version"] = 1;
    doc["device_id"] = device_id;
    doc["boot_id"] = boot_id;
    doc["seq"] = sample.seq;
    doc["observed_at_utc"] = nullptr;
    doc["uptime_ms"] = sample.uptime_ms;
    doc["valid"] = valid;
    doc["raw_cm"] = nullptr;
    doc["median_cm"] = nullptr;
    doc["error_code"] = nullptr;
    if (valid) {
        doc["raw_cm"] = reading.raw_cm;
        if (reading.median_ready && isfinite(reading.median_cm) &&
            reading.median_cm >= 2.0f && reading.median_cm <= 400.0f) {
            doc["median_cm"] = reading.median_cm;
        }
    } else {
        doc["error_code"] = reading.status == ReadingStatus::Timeout ? "TIMEOUT" : "OUT_OF_RANGE";
    }
    if (doc.overflowed() || measureJson(doc) >= capacity) return false;
    serializeJson(doc, output, capacity);
    return true;
}

inline bool write_water_telemetry(char* output, size_t capacity, const WaterSample& sample,
                                  const char* device_id, const char* boot_id) {
    StaticJsonDocument<512> doc;
    const bool valid = valid_water_sample(sample);
    doc["schema_version"] = 1;
    doc["device_id"] = device_id;
    doc["boot_id"] = boot_id;
    doc["seq"] = sample.seq;
    doc["observed_at_utc"] = nullptr;
    doc["uptime_ms"] = sample.uptime_ms;
    doc["valid"] = valid;
    doc["water_temperature_c"] = nullptr;
    doc["error_code"] = nullptr;
    if (valid) doc["water_temperature_c"] = sample.temperature_c;
    else doc["error_code"] = sample.error ? sample.error : "OUT_OF_RANGE";
    if (doc.overflowed() || measureJson(doc) >= capacity) return false;
    serializeJson(doc, output, capacity);
    return true;
}

// One Home Assistant MQTT Discovery entity.
// Home Assistant offers two fan modes (owner, 2026-12-12): "Tự động" = setpoint (holds the set water temperature),
// "Cố định" = fixed. The curve mode ("auto") stays on the web page and the settings API; in HA it shows as unknown.
constexpr const char* kFanModeOptions[] = {"Tự động", "Cố định", nullptr};

struct DiscoverySpec {
    const char* component;       // "sensor" | "binary_sensor" | "number" | "select"
    const char* key;             // unique_id suffix, discovery object id, entity id suffix
    const char* name;
    const char* value_template;
    const char* unit;            // nullable
    const char* device_class;    // nullable
    bool from_state;             // true: node state topic, false: telemetry topic
    // Controls (number/select). Left out = zero/nullptr (no default member initializers: the ESP32 core
    // builds with gnu++11, where those would stop this being an aggregate).
    const char* command;           // set/<command>; nullptr = set/<key>
    const char* command_template;  // e.g. {"fan_mode":"{{ value }}"} for set/settings
    const char* const* options;    // select: nullptr-terminated list
    float min, max, step;          // number range; max == 0 means 0..100 step 1
    bool from_settings;            // state from the retained settings topic instead
};

// Unique IDs are <device_id>_<key>; Home Assistant entity ids are <component>.aquanode_<key>.
constexpr DiscoverySpec kDiscoveryEntities[] = {
    {"sensor", "distance_raw", "Khoảng cách thô", "{{ value_json.raw_cm }}", "cm", "distance", false},
    {"sensor", "distance_median", "Khoảng cách tới mặt nước", "{{ value_json.median_cm }}", "cm", "distance", false},
    {"sensor", "water_temperature", "Nhiệt độ nước", "{{ value_json.water_temperature_c }}",
     "°C", "temperature", false},
    {"sensor", "level_mv", "Cảm biến tràn", "{{ value_json.level_mv }}", "mV", "voltage", true},
    {"binary_sensor", "overflow", "Tràn nước", "{{ 'ON' if value_json.overflow else 'OFF' }}",
     nullptr, "problem", true},
    {"sensor", "fan", "Công suất quạt", "{{ value_json.fan }}", "%", nullptr, true},
    {"sensor", "water_change", "Thay nước", "{{ value_json.wc.phase }}", nullptr, nullptr, true},
    {"number", "pump_in", "Bơm cấp", "{{ value_json.pump_in }}", "%", nullptr, true},
    {"number", "pump_out", "Bơm xả", "{{ value_json.pump_out }}", "%", nullptr, true},
    // Fan controls, same commands as the web page and CoreIOT: set/fan <0..100> = fixed speed (switches the mode
    // to fixed), set/settings {"fan_mode":...} / {"fan_sp_c":...}. The slider shows the real duty in every mode.
    {"select", "fan_mode", "Chế độ quạt",
     "{{ {'setpoint': 'Tự động', 'fixed': 'Cố định'}.get(value_json.fan_mode, 'None') }}", nullptr, nullptr, true,
     "settings", "{\"fan_mode\":\"{{ 'fixed' if value == 'Cố định' else 'setpoint' }}\"}", kFanModeOptions},
    {"number", "fan_speed", "Tốc độ quạt", "{{ value_json.fan }}", "%", nullptr, true, "fan"},
    {"number", "fan_setpoint", "Nhiệt độ đặt", "{{ value_json.fan_sp_c }}", "°C", "temperature", false,
     "settings", "{\"fan_sp_c\":{{ value }}}", nullptr, 22, 32, 0.5f, true},
    // Pump power used by water change (persisted settings, same as the web page).
    {"number", "fill_duty", "Công suất bơm cấp", "{{ value_json.fill_duty }}", "%", nullptr, false,
     "settings", "{\"fill_duty\":{{ value | int }}}", nullptr, 0, 100, 1, true},
    {"number", "drain_duty", "Công suất bơm xả", "{{ value_json.drain_duty }}", "%", nullptr, false,
     "settings", "{\"drain_duty\":{{ value | int }}}", nullptr, 0, 100, 1, true},
};

// device_id is the Home Assistant identity (ha_identity); entity_prefix comes from ha_entity_prefix; node_id, the
// board's own id, is shown as the device's serial number.
inline bool write_discovery(char* output, size_t capacity, const char* device_id,
                            const char* state_topic, const DiscoverySpec& spec,
                            uint32_t expire_after_s, const char* command_topic = nullptr,
                            const char* entity_prefix = "aquanode", const char* node_id = nullptr,
                            const char* device_name = "AquaNode") {
    StaticJsonDocument<1024> doc;
    char unique_id[80];
    snprintf(unique_id, sizeof(unique_id), "%s_%s", device_id, spec.key);
    doc["name"] = spec.name;
    doc["unique_id"] = unique_id;
    char entity_id[80];
    snprintf(entity_id, sizeof(entity_id), "%s.%s_%s", spec.component, entity_prefix, spec.key);
    doc["default_entity_id"] = entity_id;
    doc["state_topic"] = state_topic;
    doc["value_template"] = spec.value_template;
    if (spec.unit) doc["unit_of_measurement"] = spec.unit;
    if (spec.device_class) doc["device_class"] = spec.device_class;
    const bool number = strcmp(spec.component, "number") == 0;
    const bool select = strcmp(spec.component, "select") == 0;
    if (number || select) {
        if (!command_topic) return false;
        doc["command_topic"] = command_topic;
        if (spec.command_template) doc["command_template"] = spec.command_template;
    }
    if (number) {
        const bool range = spec.max != 0;
        doc["min"] = range ? spec.min : 0;
        doc["max"] = range ? spec.max : 100;
        doc["step"] = range ? spec.step : 1;
        doc["mode"] = "slider";
    } else if (select) {
        if (!spec.options) return false;
        JsonArray options = doc.createNestedArray("options");
        for (const char* const* o = spec.options; *o; ++o) options.add(*o);
    } else {
        if (strcmp(spec.component, "sensor") == 0 && spec.unit) {
            doc["state_class"] = "measurement";
            doc["suggested_display_precision"] = 2;
        }
        doc["expire_after"] = expire_after_s;
    }
    auto device = doc.createNestedObject("device");
    device.createNestedArray("identifiers").add(device_id);
    device["name"] = device_name;
    device["model"] = kBoardModel;
    if (node_id) device["serial_number"] = node_id;
    if (doc.overflowed() || measureJson(doc) >= capacity) return false;
    serializeJson(doc, output, capacity);
    return true;
}
