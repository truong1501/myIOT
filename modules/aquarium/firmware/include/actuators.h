#pragma once
#include <stdint.h>

// Pump 1 = fill (water IN), pump 2 = drain (water OUT), fan = 12 V cooling fan.
enum Actuator : uint8_t { kPumpIn = 0, kPumpOut = 1, kFan = 2, kActuatorCount = 3 };

void actuators_begin();
void actuator_write(Actuator a, uint8_t percent);  // raw output, no safety logic
uint8_t actuator_duty(Actuator a);
uint32_t actuators_pwm_hz();  // frequency LEDC actually set (0 = setup failed), logged at boot
