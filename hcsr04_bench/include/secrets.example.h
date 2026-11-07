#pragma once

namespace settings {
constexpr char WIFI_SSID[] = "";
constexpr char WIFI_PASSWORD[] = "";
constexpr char MQTT_HOST[] = "";  // Broker IP or hostname, not the Home Assistant URL.
constexpr unsigned short MQTT_PORT = 1883;
constexpr char MQTT_USER[] = "";
constexpr char MQTT_PASSWORD[] = "";
constexpr char TANK_ID[] = "tank_01";
constexpr char ADMIN_PASSWORD[] = "";  // web login user admin + setup AP, >= 8 chars
}
