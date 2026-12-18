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
constexpr uint32_t kConfigVersion = 4;  // bump when AppConfig layout changes
constexpr size_t kConfigV1Size = offsetof(AppConfig, fan_fixed);  // v1 ended before the fan mode
constexpr size_t kConfigV2Size = offsetof(AppConfig, fan_pi);     // v2 ended before the setpoint mode
constexpr size_t kConfigV3Size = offsetof(AppConfig, admin_user); // v3 ended before the login user name

template <size_t N>
void copy_str(char (&dst)[N], const char* src) { strlcpy(dst, src ? src : "", N); }

void set_tank_defaults(AppConfig& c) {
    c.fan = {27.0f, 30.0f, 35};
    c.full_distance_cm = 0.0f;  // user must measure and set before filling
    c.overflow_mv = 1500;
    c.max_phase_s = 900;  // 15 min (owner, 2026-12-14; was 600)
    c.fill_duty = kDefaultPumpDuty;
    c.drain_duty = kDefaultPumpDuty;
    c.publish_period_s = 10;
    c.fan_fixed = kFanModeSetpoint;
    c.fan_fixed_duty = 100;
    c.fan_pi = default_fan_pi();
    c.manual_max_s = kDefaultManualMaxS;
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
    // Factory login admin / admin (secrets.h ADMIN_PASSWORD is no longer used: the BOOT reset must give admin/admin).
    copy_str(c.admin_user, kDefaultAdminUser);
    copy_str(c.admin_pass, kDefaultAdminPass);
    set_tank_defaults(c);
}

void sanitize(AppConfig& c) {
    c.wifi_ssid[sizeof(c.wifi_ssid) - 1] = c.wifi_pass[sizeof(c.wifi_pass) - 1] = '\0';
    c.mqtt_host[sizeof(c.mqtt_host) - 1] = c.mqtt_user[sizeof(c.mqtt_user) - 1] = '\0';
    c.mqtt_pass[sizeof(c.mqtt_pass) - 1] = c.tank_id[sizeof(c.tank_id) - 1] = '\0';
    c.admin_pass[sizeof(c.admin_pass) - 1] = c.admin_user[sizeof(c.admin_user) - 1] = '\0';
    if (!valid_tank_settings(c)) set_tank_defaults(c);
    if (c.fan_fixed == kFanModeAuto) c.fan_fixed = kFanModeSetpoint;  // curve mode retired in 1.4.7
    // shortcut: 600 s (old default) is read as 900 at every boot, so 600 cannot be chosen; a config version bump
    // would fix it but breaks rollback to 1.4.7 (it would drop a v5 config), so only if 600 is ever needed.
    if (c.max_phase_s == 600) c.max_phase_s = 900;
    if (!c.admin_user[0]) copy_str(c.admin_user, kDefaultAdminUser);
    if (!c.admin_pass[0]) copy_str(c.admin_pass, kDefaultAdminPass);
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
        } else if (version == 3 && stored >= kConfigV3Size && stored < sizeof(AppConfig)) {
            // v3 blob (plus its tail padding) is a prefix of v4: the stored password stays, the user is "admin".
            // Pump duties move to the new 40 % default (was 100 %), with the 30 s limit for manual runs.
            prefs.getBytes("cfg", &config, stored);
            copy_str(config.admin_user, kDefaultAdminUser);
            config.manual_max_s = kDefaultManualMaxS;
            config.fill_duty = config.drain_duty = kDefaultPumpDuty;
        } else if (version == 2 && stored == kConfigV2Size) {
            // v2 blob is a prefix of v3: keep it, the setpoint settings start at their defaults.
            prefs.getBytes("cfg", &config, stored);
            config.fan_pi = default_fan_pi();
        } else if (version == 1 && stored >= kConfigV1Size && stored <= sizeof(AppConfig)) {
            // v1 blob is a prefix of v2; its trailing padding may overlap the new
            // fields, so reset them to defaults after reading.
            prefs.getBytes("cfg", &config, stored);
            config.fan_fixed = 0;
            config.fan_fixed_duty = 100;
            config.fan_pi = default_fan_pi();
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
    if (prefs.begin("hold", false)) {  // level hold (control.cpp): off again after a factory reset
        prefs.clear();
        prefs.end();
    }
}
