#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "mqtt_bridge.h"
#include "app_state.h"
#include "ota.h"
#include "sampling_config.h"
#include "tinyml.h"

namespace {
constexpr uint32_t kStateMinIntervalMs = 250;

WiFiClient transport;
PubSubClient mqtt(transport);
char device_id[32];   // MAC-based: MQTT client id and topics
char ha_id[48];       // per tank: Home Assistant device and unique ids (ha_identity)
char ha_prefix[48];   // entity id prefix (ha_entity_prefix)
char ha_name[48];     // device name in Home Assistant
char boot_id[24];
char status_text[48] = "not started";
struct Topics {
    char distance[128], water[128], status[128], state[128], settings[128], set_prefix[128], ota[128], fw[128];
    char room[128];  // Jarvis room sensor, input of the TinyML forecast
} topics;
bool attempted = false, state_dirty = true, settings_dirty = true, ota_dirty = false;
uint32_t last_attempt_ms = 0, last_publish_ms = 0, last_state_ms = 0;

void build_topics() {
    const char* tank = g_config.tank_id;
    snprintf(topics.distance, sizeof(topics.distance), "aquarium/v1/%s/telemetry/distance/%s", tank, device_id);
    snprintf(topics.water, sizeof(topics.water), "aquarium/v1/%s/telemetry/water_temperature/%s", tank, device_id);
    snprintf(topics.status, sizeof(topics.status), "aquarium/v1/%s/nodes/%s/status", tank, device_id);
    snprintf(topics.state, sizeof(topics.state), "aquarium/v1/%s/nodes/%s/state", tank, device_id);
    snprintf(topics.settings, sizeof(topics.settings), "aquarium/v1/%s/nodes/%s/settings", tank, device_id);
    snprintf(topics.set_prefix, sizeof(topics.set_prefix), "aquarium/v1/%s/nodes/%s/set/", tank, device_id);
    snprintf(topics.ota, sizeof(topics.ota), "aquarium/v1/%s/nodes/%s/ota", tank, device_id);
    snprintf(topics.fw, sizeof(topics.fw), "aquarium/v1/%s/nodes/%s/fw", tank, device_id);
    snprintf(topics.room, sizeof(topics.room), "aquarium/v1/%s/telemetry/room_environment", tank);
}

bool publish_json(const char* topic, JsonDocument& doc, bool retain) {
    char payload[1024];
    if (doc.overflowed() || measureJson(doc) >= sizeof(payload)) return false;
    const size_t n = serializeJson(doc, payload, sizeof(payload));
    return mqtt.publish(topic, reinterpret_cast<const uint8_t*>(payload), n, retain);
}

bool publish_state() {
    StaticJsonDocument<1024> doc;
    write_state_json(doc.to<JsonObject>(), millis());
    return publish_json(topics.state, doc, false);
}

bool publish_settings() {
    StaticJsonDocument<768> doc;
    write_settings_json(doc.to<JsonObject>());
    return publish_json(topics.settings, doc, true);
}

bool publish_ota() {
    StaticJsonDocument<256> doc;
    write_ota_json(doc.to<JsonObject>());
    return publish_json(topics.ota, doc, true);
}

bool publish_fw() {
    StaticJsonDocument<192> doc;
    JsonObject o = doc.to<JsonObject>();
    write_fw_json(o);
    o["ip"] = WiFi.localIP().toString();  // the Pi web links to this board's own page
    return publish_json(topics.fw, doc, true);
}

bool publish_discovery() {
    char payload[1024], topic[128], command[160];
    const uint32_t expire = expire_after_seconds(g_config.publish_period_s);
    // Older firmware announced this board under its MAC-based id: clear those retained configs first, so Home
    // Assistant drops the old entities and frees their entity ids before the per-tank ones arrive.
    // Once per boot: it blocks the loop for half a second.
    static bool old_cleared = false;
    if (!old_cleared) {
        for (const auto& spec : kDiscoveryEntities) {
            snprintf(topic, sizeof(topic), "homeassistant/%s/%s/%s/config", spec.component, device_id, spec.key);
            if (!mqtt.publish(topic, "", true)) return false;
        }
        mqtt.loop();
        delay(500);  // let Home Assistant process the removals before the new configs
        old_cleared = true;
    }
    for (const auto& spec : kDiscoveryEntities) {
        snprintf(topic, sizeof(topic), "homeassistant/%s/%s/%s/config", spec.component, ha_id, spec.key);
        snprintf(command, sizeof(command), "%s%s", topics.set_prefix, spec.command ? spec.command : spec.key);
        const char* state = spec.from_settings ? topics.settings
                          : spec.from_state ? topics.state
                          : strcmp(spec.key, "water_temperature") == 0 ? topics.water : topics.distance;
        if (!write_discovery(payload, sizeof(payload), ha_id, state, spec, expire, command, ha_prefix, device_id, ha_name) ||
            !mqtt.publish(topic, payload, true)) return false;
    }
    return true;
}

void publish_telemetry() {
    char payload[512];
    if (write_telemetry(payload, sizeof(payload), g_state.distance, device_id, boot_id))
        mqtt.publish(topics.distance, payload);
    if (write_water_telemetry(payload, sizeof(payload), g_state.water, device_id, boot_id))
        mqtt.publish(topics.water, payload);
}

void on_message(char* topic, uint8_t* payload, unsigned int length) {
    if (strcmp(topic, topics.room) == 0) {
        StaticJsonDocument<256> doc;
        if (!deserializeJson(doc, payload, length))
            tinyml_room(doc["air_temp_c"] | NAN, doc["humidity_pct"] | NAN, millis());
        return;
    }
    const size_t prefix = strlen(topics.set_prefix);
    if (strncmp(topic, topics.set_prefix, prefix) != 0) return;
    const char* name = topic + prefix;
    const char* error = nullptr;
    bool ok;
    if (strcmp(name, "ota") == 0) {
        StaticJsonDocument<768> doc;  // url up to 255 chars
        if (deserializeJson(doc, payload, length)) {
            ok = false;
            error = "BAD_JSON";
        } else {
            ok = ota_request(doc.as<JsonVariantConst>(), error);
        }
    } else if (strcmp(name, "water_change") == 0 || strcmp(name, "settings") == 0) {
        StaticJsonDocument<768> doc;  // full settings object has 22 keys
        if (deserializeJson(doc, payload, length)) {
            ok = false;
            error = "BAD_JSON";
        } else {
            ok = name[0] == 'w' ? control_water_change(doc.as<JsonVariantConst>(), error)
                                : control_apply_settings(doc.as<JsonVariantConst>(), error);
        }
    } else {
        char value[16];
        if (length >= sizeof(value)) length = sizeof(value) - 1;
        memcpy(value, payload, length);
        value[length] = '\0';
        ok = control_set(name, value, error);
    }
    Serial.printf("MQTT cmd %s: %s%s\n", name, ok ? "OK" : "REFUSED ", ok ? "" : error);
    strlcpy(g_state.cmd_name, name, sizeof(g_state.cmd_name));
    g_state.cmd_error = ok ? nullptr : (error ? error : "ERROR");
    ++g_state.cmd_seq;
    state_dirty = true;
}

bool connect_broker() {
    IPAddress broker;
    if (!g_config.mqtt_host[0] || !broker.fromString(g_config.mqtt_host) || !g_config.mqtt_user[0] ||
        g_config.mqtt_port == 0 || !valid_tank_id(g_config.tank_id)) {
        strlcpy(status_text, "config incomplete (need IPv4 host/user)", sizeof(status_text));
        return false;
    }
    mqtt.setServer(broker, g_config.mqtt_port);
    // Bounded TCP connect first; PubSubClient then reuses the open socket.
    if (!transport.connect(broker, g_config.mqtt_port, 2000)) {
        strlcpy(status_text, "TCP connect failed", sizeof(status_text));
        return false;
    }
    if (!mqtt.connect(device_id, g_config.mqtt_user, g_config.mqtt_pass, topics.status, 1, true, "offline")) {
        snprintf(status_text, sizeof(status_text), "MQTT refused state=%d", mqtt.state());
        transport.stop();
        return false;
    }
    char sub[160];
    snprintf(sub, sizeof(sub), "%s+", topics.set_prefix);
    const bool ok = mqtt.publish(topics.status, "online", true) && publish_fw() && publish_discovery() &&
                    mqtt.subscribe(sub, 1);
    if (!ok) {
        strlcpy(status_text, "publish/subscribe failed", sizeof(status_text));
        mqtt.disconnect();
        transport.stop();
        return false;
    }
    // Optional: needs "topic read .../telemetry/room_environment" for this user in the broker ACL. Without it the
    // broker refuses or drops the subscription and the forecast runs on the training mean (tinyml_status ok_no_room).
    mqtt.subscribe(topics.room, 0);
    strlcpy(status_text, "connected", sizeof(status_text));
    state_dirty = settings_dirty = true;
    return true;
}
}  // namespace

void mqtt_begin() {
    const uint64_t mac = ESP.getEfuseMac();
    snprintf(device_id, sizeof(device_id), "aquanode_%04lx%08lx",
             static_cast<unsigned long>(mac >> 32), static_cast<unsigned long>(mac));
    snprintf(boot_id, sizeof(boot_id), "%08lx%08lx",
             static_cast<unsigned long>(esp_random()), static_cast<unsigned long>(esp_random()));
    build_topics();
    ha_identity(ha_id, sizeof(ha_id), g_config.tank_id);
    ha_entity_prefix(ha_prefix, sizeof(ha_prefix), g_config.tank_id);
    if (strcmp(g_config.tank_id, "tank_01") == 0) strlcpy(ha_name, "AquaNode", sizeof(ha_name));
    else snprintf(ha_name, sizeof(ha_name), "AquaNode %s", g_config.tank_id);
    mqtt.setCallback(on_message);
    mqtt.setBufferSize(1280);
    mqtt.setKeepAlive(15);
    mqtt.setSocketTimeout(2);
    transport.setTimeout(2);
}

void mqtt_loop(uint32_t now) {
    if (WiFi.status() != WL_CONNECTED) {
        if (strcmp(status_text, "waiting for WiFi") != 0)
            strlcpy(status_text, "waiting for WiFi", sizeof(status_text));
        return;
    }
    if (!mqtt.connected()) {
        if (attempted && now - last_attempt_ms < kMqttRetryMs) return;
        attempted = true;
        last_attempt_ms = now;
        if (!connect_broker()) {
            Serial.printf("MQTT: %s (broker %s:%u)\n", status_text, g_config.mqtt_host, g_config.mqtt_port);
            return;
        }
        Serial.printf("MQTT connected as %s\n", device_id);
        last_publish_ms = now - g_config.publish_period_s * 1000UL;  // publish right away
    }
    mqtt.loop();
    if (now - last_publish_ms >= g_config.publish_period_s * 1000UL) {
        last_publish_ms = now;
        publish_telemetry();
        state_dirty = true;
    }
    if (settings_dirty) settings_dirty = !publish_settings();
    if (ota_take_dirty()) ota_dirty = true;  // kept until a publish succeeds
    if (ota_dirty) ota_dirty = !publish_ota();
    if (state_dirty && now - last_state_ms >= kStateMinIntervalMs) {
        last_state_ms = now;
        state_dirty = !publish_state();
    }
}

void mqtt_notify_state() { state_dirty = true; }
void mqtt_notify_settings() { settings_dirty = state_dirty = true; }
bool mqtt_connected() { return mqtt.connected(); }
const char* mqtt_status() { return status_text; }
const char* node_device_id() { return device_id; }
