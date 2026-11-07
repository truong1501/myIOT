#pragma once
#include <stdint.h>

// Always-on node: everything is polled from loop(), nothing blocks for long.
constexpr uint32_t kDistanceSpacingMs = 500;        // one HY-SRF05 ping; median of last 5
constexpr uint32_t kEchoTimeoutUs = 30000;
constexpr uint32_t kTemperaturePeriodMs = 2000;     // DS18B20 conversion start interval
constexpr uint32_t kTemperatureConversionMs = 800;  // 12-bit conversion needs 750 ms
constexpr uint32_t kTemperatureStaleMs = 10000;     // older than this -> fan failsafe
constexpr uint32_t kLevelPeriodMs = 1000;
constexpr unsigned kLevelAdcSamples = 16;
constexpr uint32_t kSerialLogMs = 5000;
constexpr uint32_t kMqttRetryMs = 5000;
constexpr uint32_t kWifiApFallbackMs = 20000;   // STA down this long -> open setup AP
constexpr uint32_t kStaRetryMs = 5000;          // STA retry while no AP
constexpr uint32_t kStaRetryWithApMs = 60000;   // retry rarely: scanning disturbs AP clients
constexpr uint32_t kFactoryResetHoldMs = 5000;  // hold BOOT (GPIO0) at runtime
