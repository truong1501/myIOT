#pragma once
#include <stdint.h>

void wifi_begin();
void wifi_loop(uint32_t now_ms);
bool wifi_ap_active();
const char* wifi_ap_ssid();
