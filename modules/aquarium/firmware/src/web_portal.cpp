#include <Arduino.h>
#include <WebServer.h>
#include <WiFi.h>
#include "web_portal.h"
#include "web_page.h"
#include "app_state.h"
#include "mqtt_bridge.h"
#include "ota.h"
#include "wifi_manager.h"

namespace {
WebServer server(80);
uint32_t restart_at_ms = 0;

bool authorized() {
    if (server.authenticate(g_config.admin_user, g_config.admin_pass)) return true;
    server.requestAuthentication(BASIC_AUTH, "AquaNode");
    return false;
}

void send_result(bool ok, const char* error, bool restart = false) {
    StaticJsonDocument<128> doc;
    doc["ok"] = ok;
    if (!ok) doc["error"] = error ? error : "ERROR";
    if (restart) doc["restart"] = true;
    String body;
    serializeJson(doc, body);
    server.send(ok ? 200 : 400, "application/json", body);
}

// Parses the JSON request body into `doc`; replies 400 itself on failure.
bool read_body(JsonDocument& doc) {
    if (deserializeJson(doc, server.arg("plain")) || !doc.is<JsonObject>()) {
        send_result(false, "BAD_JSON");
        return false;
    }
    return true;
}

void handle_index() {
    if (!authorized()) return;
    server.send_P(200, "text/html; charset=utf-8", kIndexHtml);
}

void handle_status() {
    if (!authorized()) return;
    const uint32_t now = millis();
    DynamicJsonDocument doc(3840);  // state + 22 settings + network + account + fw/ota
    doc["device_id"] = node_device_id();
    JsonObject wifi = doc.createNestedObject("wifi");
    const bool up = WiFi.status() == WL_CONNECTED;
    wifi["connected"] = up;
    wifi["ip"] = up ? WiFi.localIP().toString() : "";
    wifi["rssi"] = up ? WiFi.RSSI() : 0;
    wifi["ap"] = wifi_ap_active();
    wifi["ap_ssid"] = wifi_ap_ssid();
    doc["mqtt"] = mqtt_status();
    write_state_json(doc.createNestedObject("state"), now);
    write_settings_json(doc.createNestedObject("settings"));
    write_fw_json(doc.createNestedObject("fw"));
    write_ota_json(doc.createNestedObject("ota"));
    JsonObject net = doc.createNestedObject("network");  // passwords never leave the board
    net["wifi_ssid"] = g_config.wifi_ssid;
    net["mqtt_host"] = g_config.mqtt_host;
    net["mqtt_port"] = g_config.mqtt_port;
    net["mqtt_user"] = g_config.mqtt_user;
    net["tank_id"] = g_config.tank_id;
    JsonObject account = doc.createNestedObject("account");
    account["user"] = g_config.admin_user;
    account["factory"] = strcmp(g_config.admin_user, kDefaultAdminUser) == 0 &&
                         strcmp(g_config.admin_pass, kDefaultAdminPass) == 0;  // page suggests changing it
    String body;
    serializeJson(doc, body);
    server.send(200, "application/json", body);
}

void handle_control() {
    if (!authorized()) return;
    StaticJsonDocument<192> doc;
    if (!read_body(doc)) return;
    const char* error = nullptr;
    const char* name = doc["name"] | "";
    const bool ok = strcmp(name, "fan_test") == 0 ? control_fan_test(doc["value"] | "", error)
                                                  : control_set(name, doc["value"] | "", error);
    send_result(ok, error);
}

void handle_water_change() {
    if (!authorized()) return;
    StaticJsonDocument<256> doc;
    if (!read_body(doc)) return;
    const char* error = nullptr;
    const bool ok = control_water_change(doc.as<JsonVariantConst>(), error);
    send_result(ok, error);
}

void handle_settings() {
    if (!authorized()) return;
    StaticJsonDocument<1024> doc;
    if (!read_body(doc)) return;
    const char* error = nullptr;
    const bool ok = control_apply_settings(doc.as<JsonVariantConst>(), error);
    send_result(ok, error);
}

template <size_t N>
bool take_string(JsonVariantConst v, char (&dst)[N], bool keep_if_empty) {
    if (v.isNull()) return true;
    const char* s = v.as<const char*>();
    if (!s || strlen(s) >= N) return false;
    if (keep_if_empty && !*s) return true;  // blank password field = keep current
    strlcpy(dst, s, N);
    return true;
}

void handle_network() {
    if (!authorized()) return;
    StaticJsonDocument<768> doc;
    if (!read_body(doc)) return;
    AppConfig next = g_config;
    bool ok = take_string(doc["wifi_ssid"], next.wifi_ssid, false) &&
              take_string(doc["wifi_pass"], next.wifi_pass, true) &&
              take_string(doc["mqtt_host"], next.mqtt_host, false) &&
              take_string(doc["mqtt_user"], next.mqtt_user, false) &&
              take_string(doc["mqtt_pass"], next.mqtt_pass, true) &&
              take_string(doc["tank_id"], next.tank_id, false);
    if (!doc["mqtt_port"].isNull()) {
        const long port = doc["mqtt_port"] | 0L;
        ok = ok && port > 0 && port <= 65535;
        next.mqtt_port = static_cast<uint16_t>(port);
    }
    const size_t wifi_pass_len = strlen(next.wifi_pass);
    if (!ok || !next.wifi_ssid[0] || (wifi_pass_len > 0 && wifi_pass_len < 8) ||
        (next.mqtt_host[0] && !valid_ipv4(next.mqtt_host)) || !valid_tank_id(next.tank_id)) {
        send_result(false, "INVALID_NETWORK_SETTINGS");
        return;
    }
    if (!config_save(next)) {
        send_result(false, "NVS_WRITE_FAILED");
        return;
    }
    send_result(true, nullptr, true);
    restart_at_ms = millis() + 1500;  // let the response reach the browser first
    if (!restart_at_ms) restart_at_ms = 1;
}

// Web login (bottom of the page): user name and/or password, applied at once, no restart. Blank password = keep.
void handle_account() {
    if (!authorized()) return;
    StaticJsonDocument<256> doc;
    if (!read_body(doc)) return;
    AppConfig next = g_config;
    const char* user = doc["admin_user"] | "";
    const char* pass = doc["admin_pass"] | "";
    if (*user) {
        if (!valid_admin_user(user)) {
            send_result(false, "BAD_USER");
            return;
        }
        strlcpy(next.admin_user, user, sizeof(next.admin_user));
    }
    if (*pass) {
        if (!valid_admin_pass(pass)) {
            send_result(false, "BAD_PASSWORD");
            return;
        }
        strlcpy(next.admin_pass, pass, sizeof(next.admin_pass));
    }
    if (!config_save(next)) {
        send_result(false, "NVS_WRITE_FAILED");
        return;
    }
    strlcpy(g_config.admin_user, next.admin_user, sizeof(g_config.admin_user));
    strlcpy(g_config.admin_pass, next.admin_pass, sizeof(g_config.admin_pass));
    Serial.printf("Web login changed: user \"%s\"\n", g_config.admin_user);
    send_result(true, nullptr);
}

void handle_scan() {    if (!authorized()) return;
    const int n = WiFi.scanNetworks();
    DynamicJsonDocument doc(2048);
    JsonArray list = doc.to<JsonArray>();
    for (int i = 0; i < n && i < 20; ++i) {
        JsonObject o = list.createNestedObject();
        o["ssid"] = WiFi.SSID(i);
        o["rssi"] = WiFi.RSSI(i);
        o["ch"] = WiFi.channel(i);
        o["lock"] = WiFi.encryptionType(i) != WIFI_AUTH_OPEN;
    }
    WiFi.scanDelete();
    String body;
    serializeJson(doc, body);
    server.send(200, "application/json", body);
}

void handle_not_found() {
    if (wifi_ap_active()) {  // captive portal: send phones/laptops to the setup page
        server.sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/", true);
        server.send(302, "text/plain", "");
        return;
    }
    server.send(404, "text/plain", "Not found");
}
}  // namespace

void web_begin() {
    server.on("/", HTTP_GET, handle_index);
    server.on("/api/status", HTTP_GET, handle_status);
    server.on("/api/control", HTTP_POST, handle_control);
    server.on("/api/water_change", HTTP_POST, handle_water_change);
    server.on("/api/settings", HTTP_POST, handle_settings);
    server.on("/api/network", HTTP_POST, handle_network);
    server.on("/api/account", HTTP_POST, handle_account);
    server.on("/api/scan", HTTP_GET, handle_scan);
    server.onNotFound(handle_not_found);
    server.begin();
}

void web_loop(uint32_t now) {
    server.handleClient();
    if (restart_at_ms && static_cast<int32_t>(now - restart_at_ms) >= 0) {
        Serial.println("Network settings saved, restarting...");
        delay(100);
        ESP.restart();
    }
}
