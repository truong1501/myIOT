#pragma once
#include <stdint.h>

void mqtt_begin();
void mqtt_loop(uint32_t now_ms);  // non-blocking except a bounded 2 s TCP connect attempt
void mqtt_notify_state();         // publish node state soon (actuator/phase changed)
void mqtt_notify_settings();      // republish retained settings
bool mqtt_connected();
const char* mqtt_status();
const char* node_device_id();
