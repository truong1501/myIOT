#pragma once

#include <ArduinoJson.h>
#include <math.h>
#include <string.h>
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
    return true;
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
struct DiscoverySpec {
    const char* component;       // "sensor" | "binary_sensor" | "number"
    const char* key;             // unique_id suffix, discovery object id, entity id suffix
    const char* name;
    const char* value_template;
    const char* unit;            // nullable
    const char* device_class;    // nullable
    bool from_state;             // true: node state topic, false: telemetry topic
};

// Unique IDs are <device_id>_<key>; Home Assistant entity ids are <component>.aquanode_<key>.
constexpr DiscoverySpec kDiscoveryEntities[] = {
    {"sensor", "distance_raw", "Distance raw", "{{ value_json.raw_cm }}", "cm", "distance", false},
    {"sensor", "distance_median", "Distance median", "{{ value_json.median_cm }}", "cm", "distance", false},
    {"sensor", "water_temperature", "Water temperature", "{{ value_json.water_temperature_c }}",
     "°C", "temperature", false},
    {"sensor", "level_mv", "Overflow probe", "{{ value_json.level_mv }}", "mV", "voltage", true},
    {"binary_sensor", "overflow", "Overflow", "{{ 'ON' if value_json.overflow else 'OFF' }}",
     nullptr, "problem", true},
    {"sensor", "fan", "Fan duty", "{{ value_json.fan }}", "%", nullptr, true},
    {"sensor", "water_change", "Water change", "{{ value_json.wc.phase }}", nullptr, nullptr, true},
    {"number", "pump_in", "Pump in", "{{ value_json.pump_in }}", "%", nullptr, true},
    {"number", "pump_out", "Pump out", "{{ value_json.pump_out }}", "%", nullptr, true},
};

inline bool write_discovery(char* output, size_t capacity, const char* device_id,
                            const char* state_topic, const DiscoverySpec& spec,
                            uint32_t expire_after_s, const char* command_topic = nullptr) {
    StaticJsonDocument<1024> doc;
    char unique_id[64];
    snprintf(unique_id, sizeof(unique_id), "%s_%s", device_id, spec.key);
    doc["name"] = spec.name;
    doc["unique_id"] = unique_id;
    char entity_id[64];
    snprintf(entity_id, sizeof(entity_id), "%s.aquanode_%s", spec.component, spec.key);
    doc["default_entity_id"] = entity_id;
    doc["state_topic"] = state_topic;
    doc["value_template"] = spec.value_template;
    if (spec.unit) doc["unit_of_measurement"] = spec.unit;
    if (spec.device_class) doc["device_class"] = spec.device_class;
    const bool number = strcmp(spec.component, "number") == 0;
    if (number) {
        if (!command_topic) return false;
        doc["command_topic"] = command_topic;
        doc["min"] = 0;
        doc["max"] = 100;
        doc["step"] = 1;
        doc["mode"] = "slider";
    } else {
        if (strcmp(spec.component, "sensor") == 0 && spec.unit) {
            doc["state_class"] = "measurement";
            doc["suggested_display_precision"] = 2;
        }
        doc["expire_after"] = expire_after_s;
    }
    auto device = doc.createNestedObject("device");
    device.createNestedArray("identifiers").add(device_id);
    device["name"] = "AquaNode";
    device["model"] = "YOLO UNO ESP32-S3 + HY-SRF05 + DS18B20 + 3x D4184";
    if (doc.overflowed() || measureJson(doc) >= capacity) return false;
    serializeJson(doc, output, capacity);
    return true;
}
