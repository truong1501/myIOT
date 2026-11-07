#include <Arduino.h>
#include <Preferences.h>
#include "app_config.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

namespace {
constexpr char kNamespace[] = "aquanode";
constexpr uint32_t kConfigVersion = 2;  // bump when AppConfig layout changes
constexpr size_t kConfigV1Size = offsetof(AppConfig, fan_fixed);  // v1 ended before the fan mode

template <size_t N>
void copy_str(char (&dst)[N], const char* src) { strlcpy(dst, src ? src : "", N); }

void set_tank_defaults(AppConfig& c) {
    c.fan = {27.0f, 30.0f, 35};
    c.full_distance_cm = 0.0f;  // user must measure and set before filling
    c.overflow_mv = 1500;
    c.max_phase_s = 600;
    c.fill_duty = 100;
    c.drain_duty = 100;
    c.publish_period_s = 10;
    c.fan_fixed = 0;
    c.fan_fixed_duty = 100;
}

void set_defaults(AppConfig& c) {
    memset(&c, 0, sizeof(c));
    copy_str(c.wifi_ssid, settings::WIFI_SSID);
    copy_str(c.wifi_pass, settings::WIFI_PASSWORD);
    copy_str(c.mqtt_host, settings::MQTT_HOST);
    c.mqtt_port = settings::MQTT_PORT;
    copy_str(c.mqtt_user, settings::MQTT_USER);
    copy_str(c.mqtt_pass, settings::MQTT_PASSWORD);
    copy_str(c.tank_id, settings::TANK_ID);
    copy_str(c.admin_pass, settings::ADMIN_PASSWORD);
    set_tank_defaults(c);
}

void sanitize(AppConfig& c) {
    c.wifi_ssid[sizeof(c.wifi_ssid) - 1] = c.wifi_pass[sizeof(c.wifi_pass) - 1] = '\0';
    c.mqtt_host[sizeof(c.mqtt_host) - 1] = c.mqtt_user[sizeof(c.mqtt_user) - 1] = '\0';
    c.mqtt_pass[sizeof(c.mqtt_pass) - 1] = c.tank_id[sizeof(c.tank_id) - 1] = '\0';
    c.admin_pass[sizeof(c.admin_pass) - 1] = '\0';
    if (!valid_tank_settings(c)) set_tank_defaults(c);
    if (strlen(c.admin_pass) < 8) {
        // WPA2 needs >= 8 chars; derive a per-board fallback and print it at boot.
        const uint64_t mac = ESP.getEfuseMac();
        snprintf(c.admin_pass, sizeof(c.admin_pass), "aqua%08lx",
                 static_cast<unsigned long>(mac >> 16));
    }
}
}  // namespace

void config_load(AppConfig& config) {
    set_defaults(config);
    Preferences prefs;
    if (prefs.begin(kNamespace, false)) {  // read-write: creates the namespace on first boot
        const uint32_t version = prefs.getUInt("ver", 0);
        const size_t stored = prefs.getBytesLength("cfg");
        if (version == kConfigVersion && stored == sizeof(AppConfig)) {
            prefs.getBytes("cfg", &config, sizeof(AppConfig));
        } else if (version == 1 && stored >= kConfigV1Size && stored <= sizeof(AppConfig)) {
            // v1 blob is a prefix of v2; its trailing padding may overlap the new
            // fields, so reset them to defaults after reading.
            prefs.getBytes("cfg", &config, stored);
            config.fan_fixed = 0;
            config.fan_fixed_duty = 100;
        }
        prefs.end();
    }
    sanitize(config);
}

bool config_save(const AppConfig& config) {
    Preferences prefs;
    if (!prefs.begin(kNamespace, false)) return false;
    const bool ok = prefs.putBytes("cfg", &config, sizeof(AppConfig)) == sizeof(AppConfig) &&
                    prefs.putUInt("ver", kConfigVersion) == sizeof(uint32_t);
    prefs.end();
    return ok;
}

void config_factory_reset() {
    Preferences prefs;
    if (prefs.begin(kNamespace, false)) {
        prefs.clear();
        prefs.end();
    }
}
