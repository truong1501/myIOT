#include <Arduino.h>
#include <WiFi.h>
#include <driver/gpio.h>
#include "actuators.h"
#include "app_state.h"
#include "board_pins.h"
#include "mqtt_bridge.h"
#include "sampling_config.h"
#include "web_portal.h"
#include "wifi_manager.h"

namespace {
DistanceFilter distance_filter;
uint32_t distance_seq = 0;
uint32_t last_distance_ms = 0, last_level_ms = 0, last_log_ms = 0;
uint32_t boot_pressed_since = 0;

void sample_distance(uint32_t now) {
    digitalWrite(kTrigPin, LOW);
    delayMicroseconds(2);
    digitalWrite(kTrigPin, HIGH);
    delayMicroseconds(10);
    digitalWrite(kTrigPin, LOW);
    const uint32_t pulse = pulseIn(kEchoPin, HIGH, kEchoTimeoutUs);
    g_state.distance = {distance_filter.update(pulse), now, distance_seq++};
}

void sample_level() {
    uint32_t sum = 0;
    for (unsigned i = 0; i < kLevelAdcSamples; ++i) sum += analogReadMilliVolts(kWaterLevelPin);
    g_state.level_mv = static_cast<uint16_t>(sum / kLevelAdcSamples);
    const bool overflow = g_state.level_mv >= g_config.overflow_mv;
    if (overflow != g_state.overflow) {
        g_state.overflow = overflow;
        Serial.printf("Overflow probe %s (%u mV, threshold %u mV)\n", overflow ? "WET -> OVERFLOW" : "dry",
                      g_state.level_mv, g_config.overflow_mv);
        mqtt_notify_state();
    }
}

void check_factory_reset(uint32_t now) {
    if (digitalRead(kBootButtonPin) == HIGH) {
        boot_pressed_since = 0;
        return;
    }
    if (!boot_pressed_since) boot_pressed_since = now ? now : 1;
    if (now - boot_pressed_since >= kFactoryResetHoldMs) {
        Serial.println("BOOT held 5 s: factory reset, restarting");
        config_factory_reset();
        delay(100);
        ESP.restart();
    }
}

void log_status(uint32_t now) {
    bool dist_ok = false;
    const float d = control_distance_cm(now, dist_ok);
    char temp[16] = "--";
    if (control_temperature_valid(now)) snprintf(temp, sizeof(temp), "%.2fC", g_state.water.temperature_c);
    Serial.printf("T=%s dist=%s%.1fcm level=%umV%s | in=%u%% out=%u%% fan=%u%%(%s) wc=%s | wifi=%s mqtt=%s\n",
                  temp, dist_ok ? "" : "~", dist_ok ? d : g_state.distance.reading.raw_cm, g_state.level_mv,
                  g_state.overflow ? " OVERFLOW" : "", actuator_duty(kPumpIn), actuator_duty(kPumpOut),
                  actuator_duty(kFan), g_config.fan_fixed ? "fixed" : "auto", wc_phase_name(g_state.wc.phase()),
                  WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString().c_str() : "down", mqtt_status());
}
}  // namespace

void setup() {
    // Release pins the old deep-sleep firmware may still hold, preloading OFF.
    gpio_deep_sleep_hold_dis();
    for (uint8_t pin : {kPump1Pin, kPump2Pin, kFanPin, kTrigPin}) {
        digitalWrite(pin, LOW);
        pinMode(pin, OUTPUT);
        gpio_hold_dis(static_cast<gpio_num_t>(pin));
    }
    actuators_begin();
    Serial.begin(115200);
    pinMode(kEchoPin, INPUT);
    pinMode(kBootButtonPin, INPUT_PULLUP);
    analogSetPinAttenuation(kWaterLevelPin, ADC_11db);
    delay(1500);  // give USB CDC time to enumerate so the banner is visible

    config_load(g_config);
    mqtt_begin();
    Serial.printf("\nAquaNode %s | pumps IN=A0/GPIO1 OUT=A1/GPIO2 fan=A3/GPIO4 | level=GPIO8\n",
                  node_device_id());
    Serial.printf("Web login: admin / (ADMIN_PASSWORD in secrets.h or set on web) | full level %.1f cm\n",
                  g_config.full_distance_cm);
    wifi_begin();
    web_begin();
}

void loop() {
    const uint32_t now = millis();
    wifi_loop(now);
    web_loop(now);
    mqtt_loop(now);

    if (now - last_distance_ms >= kDistanceSpacingMs) {
        last_distance_ms = now;
        sample_distance(now);
    }
    WaterSample water;
    if (water_temperature_poll(now, water)) g_state.water = water;
    if (now - last_level_ms >= kLevelPeriodMs) {
        last_level_ms = now;
        sample_level();
    }
    control_tick(now);
    check_factory_reset(now);
    if (now - last_log_ms >= kSerialLogMs) {
        last_log_ms = now;
        log_status(now);
    }
    delay(2);
}
