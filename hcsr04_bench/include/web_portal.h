#pragma once
#include <stdint.h>

void web_begin();               // call after wifi_begin()
void web_loop(uint32_t now_ms);  // handles clients and a pending restart
