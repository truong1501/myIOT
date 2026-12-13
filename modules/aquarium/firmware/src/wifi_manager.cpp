#include <Arduino.h>
#include <DNSServer.h>
#include <WiFi.h>
#include "wifi_manager.h"
#include "app_state.h"
#include "sampling_config.h"

namespace {
DNSServer dns;
bool ap_active = false;
bool was_connected = false;
uint32_t sta_down_since = 0;
uint32_t last_sta_attempt = 0;
char ap_ssid[24];
char hostname[24];

const char* reason_hint(uint8_t reason) {
    switch (reason) {
        case WIFI_REASON_NO_AP_FOUND: return "SSID not found (wrong name or 5 GHz only?)";
        case WIFI_REASON_AUTH_FAIL:
        case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
        case WIFI_REASON_HANDSHAKE_TIMEOUT: return "wrong password?";
        case WIFI_REASON_ASSOC_LEAVE: return "left network";
        default: return "";
    }
}

void on_wifi_event(WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
        const uint8_t r = info.wifi_sta_disconnected.reason;
        Serial.printf("WiFi STA disconnected, reason=%u %s\n", r, reason_hint(r));
    }
}

void start_sta(uint32_t now) {
    last_sta_attempt = now;
    if (!g_config.wifi_ssid[0]) return;
    Serial.printf("WiFi: connecting to \"%s\"...\n", g_config.wifi_ssid);
    WiFi.disconnect(false);
    WiFi.begin(g_config.wifi_ssid, g_config.wifi_pass);
}

void start_ap() {
    WiFi.mode(WIFI_AP_STA);
    // The setup AP is always open (no Wi-Fi password to remember); the web login still guards every page.
    WiFi.softAP(ap_ssid, nullptr);
    dns.start(53, "*", WiFi.softAPIP());
    ap_active = true;
    Serial.printf("Setup AP \"%s\" on (open network, web login required): http://%s\n", ap_ssid,
                  WiFi.softAPIP().toString().c_str());
}

void stop_ap() {
    dns.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    ap_active = false;
    Serial.println("Setup AP off (STA connected)");
}
}  // namespace

void wifi_begin() {
    const uint64_t mac = ESP.getEfuseMac();
    // Efuse MAC bytes are little-endian: byte 5 is the last octet printed on the label.
    const unsigned suffix = static_cast<unsigned>(((mac >> 32) & 0xff) << 8 | ((mac >> 40) & 0xff));
    snprintf(ap_ssid, sizeof(ap_ssid), "AquaNode-%04X", suffix);
    snprintf(hostname, sizeof(hostname), "aquanode-%04x", suffix);
    WiFi.persistent(false);
    WiFi.onEvent(on_wifi_event);
    WiFi.setHostname(hostname);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(false);  // retries are paced below so the setup AP stays usable
    const uint32_t now = millis();
    sta_down_since = now;
    if (g_config.wifi_ssid[0]) start_sta(now);
    else start_ap();
}

void wifi_loop(uint32_t now) {
    if (WiFi.status() == WL_CONNECTED) {
        if (!was_connected) {
            was_connected = true;
            Serial.printf("WiFi connected: IP %s RSSI %d dBm, web http://%s/\n",
                          WiFi.localIP().toString().c_str(), WiFi.RSSI(), WiFi.localIP().toString().c_str());
        }
        if (ap_active && WiFi.softAPgetStationNum() == 0) stop_ap();
    } else {
        if (was_connected) {
            was_connected = false;
            sta_down_since = now;
        }
        if (!ap_active && now - sta_down_since >= kWifiApFallbackMs) start_ap();
        const uint32_t retry = ap_active ? kStaRetryWithApMs : kStaRetryMs;
        if (now - last_sta_attempt >= retry && (!ap_active || WiFi.softAPgetStationNum() == 0))
            start_sta(now);
    }
    if (ap_active) dns.processNextRequest();
}

bool wifi_ap_active() { return ap_active; }
const char* wifi_ap_ssid() { return ap_ssid; }
