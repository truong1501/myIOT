#pragma once
// Copy to secrets.h (gitignored). These values only seed NVS on first boot / factory reset;
// afterwards change them on the device web page (Network).

namespace settings {
constexpr char WIFI_SSID[] = "";
constexpr char WIFI_PASSWORD[] = "";
constexpr char MQTT_HOST[] = "";  // Broker IPv4 address (hostnames are not supported), not the HA URL.
constexpr unsigned short MQTT_PORT = 1883;
constexpr char MQTT_USER[] = "aquanode_01";
constexpr char MQTT_PASSWORD[] = "";
constexpr char TANK_ID[] = "tank_01";
constexpr char ADMIN_PASSWORD[] = "";  // unused since 1.4.4: the web login starts as admin / admin (change it on the page)
}
