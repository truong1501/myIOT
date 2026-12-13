#pragma once
#include <stdint.h>

// GPIO numbers, not Arduino header numbers. The board is picked by the PlatformIO env:
//   yolo_uno   -> YOLO UNO ESP32-S3 (default)
//   nodemcu32  -> ESP32 NodeMCU / DevKit V1 (ESP32-WROOM-32, 30 or 38 pins), build flag BOARD_NODEMCU32
#if defined(BOARD_NODEMCU32)
// Classic ESP32: avoid strapping pins (0, 2, 5, 12, 15), flash pins (6-11) and ADC2 (unusable with Wi-Fi).
constexpr char kBoardName[] = "ESP32 NodeMCU";
constexpr char kBoardModel[] = "ESP32 NodeMCU (WROOM-32) + HY-SRF05 + DS18B20 + 3x D4184";
constexpr uint8_t kPump1Pin = 25;  // D4184 PWM, pump in
constexpr uint8_t kPump2Pin = 26;  // D4184 PWM, pump out
constexpr uint8_t kFanPin = 27;    // D4184 PWM, 12 V fan
constexpr uint8_t kWaterTemperaturePin = 4;  // DS18B20 DATA, 4.7 kOhm pull-up to 3V3
constexpr uint8_t kTrigPin = 18;  // HY-SRF05 TRIG
constexpr uint8_t kEchoPin = 19;  // HY-SRF05 ECHO, after voltage divider
constexpr uint8_t kWaterLevelPin = 34;  // ADC1_CH6, input only; module output must stay <= 3.1 V
constexpr uint8_t kBootButtonPin = 0;   // BOOT button; runtime: hold 5 s = factory reset
#else
constexpr char kBoardName[] = "YOLO UNO ESP32-S3";
constexpr char kBoardModel[] = "YOLO UNO ESP32-S3 + HY-SRF05 + DS18B20 + 3x D4184";
constexpr uint8_t kPump1Pin = 1;  // A0, D4184 PWM
constexpr uint8_t kPump2Pin = 2;  // A1, D4184 PWM
constexpr uint8_t kFanPin = 4;    // A3, D4184 PWM; avoid strapping GPIO3/A2
constexpr uint8_t kWaterTemperaturePin = 5; // D2
constexpr uint8_t kTrigPin = 6;   // D3
constexpr uint8_t kEchoPin = 7;   // D4, after voltage divider
constexpr uint8_t kWaterLevelPin = 8; // D5, ADC1_CH7; module output must stay <= 3.1 V
constexpr uint8_t kBootButtonPin = 0; // runtime: hold 5 s = factory reset
#endif

// D4184 low-side MOSFET + LC filter (L = 300 uH, C = 220 uF, 1N5819 freewheel diode) on each output.
// The LC corner is 1 / (2*pi*sqrt(LC)) ~ 620 Hz, so 1 kHz was barely filtered and drove ~10 A of inductor ripple at
// 50 % duty. 20 kHz is inaudible, ~30x the corner (ripple ~0.5 A), and LEDC still gives 10 bits (80 MHz / 1024 / 20 kHz).
// Faster switching costs more MOSFET loss with 3.3 V gate drive: check the D4184 temperature.
constexpr uint32_t kPwmFrequencyHz = 20000;
constexpr uint8_t kPwmResolutionBits = 10;
