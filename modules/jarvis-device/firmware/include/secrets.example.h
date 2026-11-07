#pragma once
// Jarvis device secrets. Copy secrets.example.h to secrets.h and fill it in; secrets.h is gitignored.
// The gateway token is not here: gateway_token.py reads GATEWAY_TOKEN from ~/.jarvis.env at build time.

namespace settings {
constexpr char WIFI_SSID[] = "";
constexpr char WIFI_PASSWORD[] = "";
constexpr char GATEWAY_HOST[] = "192.168.1.7";  // IPv4 of the machine running hub/jarvis-gateway
constexpr char MQTT_HOST[] = "";    // IPv4 of the broker (hub/mosquitto); IPv4 only
constexpr unsigned short MQTT_PORT = 1883;
constexpr char MQTT_USER[] = "jarvis_01";
constexpr char MQTT_PASSWORD[] = "";  // while empty, the board skips the MQTT room sensor
}
