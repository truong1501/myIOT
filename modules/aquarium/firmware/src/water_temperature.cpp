#include <Arduino.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include "water_temperature.h"
#include "board_pins.h"
#include "sampling_config.h"

namespace {
DallasTemperature& sensors() {
    // Constructed on first use, after Arduino init, not during static init.
    static OneWire bus(kWaterTemperaturePin);
    static DallasTemperature instance(&bus);
    return instance;
}

DeviceAddress address;
bool device_ok = false;
bool converting = false;
uint32_t conversion_started_ms = 0;
bool first_cycle = true;
uint32_t seq = 0;

const char* probe() {
    auto& s = sensors();
    s.begin();
    if (s.getDeviceCount() == 0 || !s.getAddress(address, 0)) return "SENSOR_NOT_FOUND";
    if (s.getDeviceCount() != 1) return "EXPECTED_ONE_SENSOR";
    if (address[0] != 0x28) return "NOT_DS18B20";
    // Some clone DS18B20s answer READ POWER SUPPLY (0xB4) as parasite even with VCC wired.
    // Warn once and keep reading: an unpowered sensor still fails the -127/range checks below.
    static bool parasite_warned = false;
    if (s.isParasitePowerMode() && !parasite_warned) {
        parasite_warned = true;
        Serial.println("DS18B20 reports parasite power (clone?); assuming external VCC");
    }
    s.setResolution(address, 12);
    s.setWaitForConversion(false);
    return nullptr;
}
}  // namespace

bool water_temperature_poll(uint32_t now, WaterSample& out) {
    if (!converting) {
        if (!first_cycle && now - conversion_started_ms < kTemperaturePeriodMs) return false;
        first_cycle = false;
        conversion_started_ms = now;
        if (!device_ok) {
            if (const char* error = probe()) {
                out = {NAN, error, now, seq++};
                return true;
            }
            device_ok = true;
        }
        sensors().requestTemperaturesByAddress(address);
        converting = true;
        return false;
    }
    if (now - conversion_started_ms < kTemperatureConversionMs) return false;
    converting = false;
    WaterSample sample{sensors().getTempC(address), nullptr, now, seq++};
    if (sample.temperature_c == DEVICE_DISCONNECTED_C) {
        sample.error = "READ_OR_CRC_FAILED";
        device_ok = false;  // re-probe next cycle (sensor unplugged/replaced)
    } else if (!valid_water_sample(sample)) {
        sample.error = "OUT_OF_RANGE";
    }
    out = sample;
    return true;
}
