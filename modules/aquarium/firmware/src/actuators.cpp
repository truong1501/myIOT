#include <Arduino.h>
#include "actuators.h"
#include "board_pins.h"

namespace {
constexpr uint8_t kPins[kActuatorCount] = {kPump1Pin, kPump2Pin, kFanPin};
constexpr uint32_t kMaxDuty = (1u << kPwmResolutionBits) - 1;
uint8_t duty_percent[kActuatorCount] = {};
}  // namespace

void actuators_begin() {
    for (uint8_t i = 0; i < kActuatorCount; ++i) {
        ledcSetup(i, kPwmFrequencyHz, kPwmResolutionBits);
        ledcWrite(i, 0);
        ledcAttachPin(kPins[i], i);
    }
}

void actuator_write(Actuator a, uint8_t percent) {
    if (a >= kActuatorCount) return;
    if (percent > 100) percent = 100;
    duty_percent[a] = percent;
    ledcWrite(a, (percent * kMaxDuty + 50) / 100);
}

uint8_t actuator_duty(Actuator a) { return a < kActuatorCount ? duty_percent[a] : 0; }
