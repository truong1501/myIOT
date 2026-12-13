#pragma once
// Time since a millis() stamp, safe when the stamp is a little in the FUTURE of `now`.
// That happens all the time: loop() reads now = millis() once, then the web and MQTT handlers stamp
// "since = millis()" a few ms later, and control_tick(now) runs with the older now. Plain now - since then wraps
// to ~4.29e9 and every "has the limit passed?" check fires at once (manual pumps stopped in the same loop, a
// water change ended as TIMEOUT, the fan test timed out). A stamp ahead of now counts as just started.
// Valid for intervals up to ~24 days, far above any limit here; millis() roll-over is handled.
#include <stdint.h>

inline uint32_t elapsed_ms(uint32_t now, uint32_t since) {
    const int32_t d = static_cast<int32_t>(now - since);
    return d > 0 ? static_cast<uint32_t>(d) : 0;
}

// Manual pump run (since = 0: not running) that has reached its time limit.
inline bool manual_run_expired(uint32_t now, uint32_t since, uint32_t limit_ms) {
    return since != 0 && elapsed_ms(now, since) >= limit_ms;
}
