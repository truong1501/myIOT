#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "control_logic.h"
#include "mqtt_messages.h"

static const DiscoverySpec& spec(const char* key) {
    for (const auto& s : kDiscoveryEntities)
        if (strcmp(s.key, key) == 0) return s;
    assert(false && "missing discovery entity");
    return kDiscoveryEntities[0];
}

int main() {
    assert(valid_tank_id("tank_01"));
    assert(!valid_tank_id(""));
    assert(!valid_tank_id("tank/other"));
    assert(!valid_tank_id("jarvis"));  // reserved by the CoreIOT bridge
    assert(!valid_tank_id("tank+#"));
    char output[1024];
    StaticJsonDocument<2048> doc;

    TelemetrySample sample{{ReadingStatus::Ok, 20.35f, 21.0f, true}, 5000, 10};
    assert(write_telemetry(output, sizeof(output), sample, "bench_01", "boot_01"));
    assert(!deserializeJson(doc, output));
    assert(doc["schema_version"] == 1 && doc["seq"] == 10);
    assert(doc["valid"] == true && fabsf(doc["raw_cm"].as<float>() - 20.35f) < 0.001f);
    assert(doc["median_cm"] == 21 && doc["error_code"].isNull());
    sample.reading.median_ready = false;
    assert(write_telemetry(output, sizeof(output), sample, "bench_01", "boot_01"));
    assert(!deserializeJson(doc, output) && doc["median_cm"].isNull());
    sample.reading.status = ReadingStatus::Timeout;
    assert(write_telemetry(output, sizeof(output), sample, "bench_01", "boot_01"));
    assert(!deserializeJson(doc, output));
    assert(doc["valid"] == false && doc["raw_cm"].isNull() && doc["error_code"] == "TIMEOUT");
    assert(!write_telemetry(output, 4, sample, "bench_01", "boot_01"));

    WaterSample water{25.0625f, nullptr, 750, 1};
    assert(write_water_telemetry(output, sizeof(output), water, "bench_01", "boot_01"));
    assert(!deserializeJson(doc, output));
    assert(doc["valid"] == true && doc["water_temperature_c"] == 25.0625f);
    for (float invalid : {NAN, INFINITY, -127.0f, 125.0625f}) {
        water.temperature_c = invalid;
        assert(write_water_telemetry(output, sizeof(output), water, "bench_01", "boot_01"));
        assert(!deserializeJson(doc, output));
        assert(doc["valid"] == false && doc["error_code"] == "OUT_OF_RANGE");
    }
    water.error = "SENSOR_NOT_FOUND";
    assert(write_water_telemetry(output, sizeof(output), water, "bench_01", "boot_01"));
    assert(!deserializeJson(doc, output) && doc["error_code"] == "SENSOR_NOT_FOUND");

    // Discovery: unique IDs <device>_<key>, every entity fits the 1280-byte MQTT buffer.
    const uint32_t expire = expire_after_seconds(10);
    for (const auto& s : kDiscoveryEntities) {
        assert(write_discovery(output, sizeof(output), "aquanode_0123456789ab", "aquarium/v1/tank_01/nodes/x/state",
                               s, expire, "aquarium/v1/tank_01/nodes/x/set/key"));
        assert(strlen(output) + 80 < 1280);
        assert(!deserializeJson(doc, output));
        assert(doc["device"]["identifiers"][0] == "aquanode_0123456789ab");
    }
    // Per-tank identity: tank_01 keeps the plain entity ids; other tanks get their own; the board id is the serial.
    char id[48], prefix[48];
    assert(ha_identity(id, sizeof(id), "tank_01") && strcmp(id, "aquanode_tank_01") == 0);
    assert(ha_entity_prefix(prefix, sizeof(prefix), "tank_01") && strcmp(prefix, "aquanode") == 0);
    assert(ha_entity_prefix(prefix, sizeof(prefix), "tank_02") && strcmp(prefix, "aquanode_tank_02") == 0);
    assert(!ha_identity(id, 8, "tank_01"));
    assert(write_discovery(output, sizeof(output), "aquanode_tank_01", "t/water", spec("water_temperature"), expire,
                           nullptr, "aquanode", "aquanode_f0f5bd451b54"));
    assert(!deserializeJson(doc, output));
    assert(doc["unique_id"] == "aquanode_tank_01_water_temperature");
    assert(doc["default_entity_id"] == "sensor.aquanode_water_temperature");
    assert(doc["device"]["identifiers"][0] == "aquanode_tank_01" && doc["device"]["serial_number"] == "aquanode_f0f5bd451b54");
    assert(doc["device"]["name"] == "AquaNode");
    assert(write_discovery(output, sizeof(output), "aquanode_tank_02", "t/state", spec("fan_speed"), expire,
                           "t/set/fan", "aquanode_tank_02", "aquanode_0123456789ab", "AquaNode tank_02"));
    assert(!deserializeJson(doc, output));
    assert(doc["default_entity_id"] == "number.aquanode_tank_02_fan_speed" && doc["device"]["name"] == "AquaNode tank_02");
    assert(write_discovery(output, sizeof(output), "bench_01", "t/dist", spec("distance_raw"), expire));
    assert(!deserializeJson(doc, output));
    assert(doc["unique_id"] == "bench_01_distance_raw" && doc["default_entity_id"] == "sensor.aquanode_distance_raw" && doc["value_template"] == "{{ value_json.raw_cm }}");
    assert(doc["expire_after"] == 60 && doc["state_class"] == "measurement" && doc["command_topic"].isNull());
    assert(write_discovery(output, sizeof(output), "bench_01", "t/water", spec("water_temperature"), expire));
    assert(!deserializeJson(doc, output) && doc["unique_id"] == "bench_01_water_temperature");
    assert(doc["device_class"] == "temperature");
    // Numbers need a command topic and carry no expire_after.
    assert(!write_discovery(output, sizeof(output), "bench_01", "t/state", spec("pump_in"), expire));
    assert(write_discovery(output, sizeof(output), "bench_01", "t/state", spec("pump_in"), expire, "t/set/pump_in"));
    assert(!deserializeJson(doc, output));
    assert(doc["command_topic"] == "t/set/pump_in" && doc["max"] == 100 && doc["expire_after"].isNull());
    assert(write_discovery(output, sizeof(output), "bench_01", "t/state", spec("overflow"), expire));
    assert(!deserializeJson(doc, output) && doc["device_class"] == "problem" && doc["state_class"].isNull());
    assert(!write_discovery(output, 4, "bench_01", "t/state", spec("distance_raw"), expire));
    // Fan controls: select on set/settings with a template, speed on set/fan, setpoint from settings.
    assert(spec("fan_mode").command && strcmp(spec("fan_mode").command, "settings") == 0);
    assert(write_discovery(output, sizeof(output), "bench_01", "t/state", spec("fan_mode"), expire, "t/set/settings"));
    assert(!deserializeJson(doc, output));
    assert(doc["default_entity_id"] == "select.aquanode_fan_mode" && doc["options"].size() == 2);
    assert(doc["options"][0] == "Tự động" && doc["options"][1] == "Cố định" && doc["name"] == "Chế độ quạt");
    assert(doc["command_template"] == "{\"fan_mode\":\"{{ 'fixed' if value == 'Cố định' else 'setpoint' }}\"}");
    assert(doc["expire_after"].isNull() && doc["min"].isNull());
    assert(strcmp(spec("fan_speed").command, "fan") == 0 && spec("fan_speed").from_state);
    assert(write_discovery(output, sizeof(output), "bench_01", "t/state", spec("fan_speed"), expire, "t/set/fan"));
    assert(!deserializeJson(doc, output) && doc["max"] == 100 && doc["command_template"].isNull());
    assert(spec("fan_setpoint").from_settings);
    assert(write_discovery(output, sizeof(output), "bench_01", "t/settings", spec("fan_setpoint"), expire, "t/set/settings"));
    assert(!deserializeJson(doc, output));
    assert(doc["min"] == 22 && doc["max"] == 32 && doc["step"] == 0.5f && doc["value_template"] == "{{ value_json.fan_sp_c }}");
    assert(spec("fill_duty").from_settings && spec("drain_duty").from_settings);
    assert(write_discovery(output, sizeof(output), "bench_01", "t/settings", spec("drain_duty"), expire, "t/set/settings"));
    assert(!deserializeJson(doc, output));
    assert(doc["default_entity_id"] == "number.aquanode_drain_duty" && doc["max"] == 100 && doc["command_template"] == "{\"drain_duty\":{{ value | int }}}");
    puts("PASS: telemetry JSON, faults, discovery entities (sensor/binary_sensor/number/select), buffer bounds");
}
