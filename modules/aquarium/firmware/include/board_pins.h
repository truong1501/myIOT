#pragma once
#include <stdint.h>

// YOLO UNO ESP32-S3: GPIO numbers, not Arduino header numbers.
constexpr uint8_t kPump1Pin = 1;  // A0, D4184 PWM
constexpr uint8_t kPump2Pin = 2;  // A1, D4184 PWM
constexpr uint8_t kFanPin = 4;    // A3, D4184 PWM; avoid strapping GPIO3/A2
constexpr uint8_t kWaterTemperaturePin = 5; // D2
constexpr uint8_t kTrigPin = 6;   // D3
constexpr uint8_t kEchoPin = 7;   // D4, after voltage divider
constexpr uint8_t kWaterLevelPin = 8; // D5, ADC1_CH7; module output must stay <= 3.1 V
constexpr uint8_t kBootButtonPin = 0; // runtime: hold 5 s = factory reset

// D4184 low-side MOSFET: 1 kHz keeps gate switching losses low with 3.3 V drive.
constexpr uint32_t kPwmFrequencyHz = 1000;
constexpr uint8_t kPwmResolutionBits = 10;
