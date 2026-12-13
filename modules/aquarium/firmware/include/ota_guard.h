#pragma once
// When an OTA may start, when a new image counts as good, and what the boot after an update means.
// Pure logic, host tested in test/test_ota.cpp; src/ota.cpp feeds it the live values.
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "ota_image.h"

struct OtaRequest {
    const char* title = nullptr;    // CoreIOT package title, must equal FW_TITLE (one title per board type)
    const char* version = nullptr;
    const char* url = nullptr;      // https://<pi>:8443/fw/<file>, served by hub/coreiot-bridge
    uint32_t size = 0;              // signed file size in bytes
    bool sha256_ok = false;         // "sha256" field parsed as 64 hex digits
};

struct OtaGuardInput {
    OtaRequest req;
    const char* my_title = "";
    const char* my_version = "";
    uint32_t max_image = 0;         // OTA partition size
    bool busy = false;              // an OTA already runs
    bool keys_ready = false;        // public key and Pi CA compiled in
    uint8_t pump_in = 0, pump_out = 0;  // actual output duty, percent
    bool water_change = false;
    bool overflow = false;
    bool level_ok = false;          // HY-SRF05 distance valid (the water level sensor)
};

// nullptr = may start. Format problems first, then identity, then the tank's safety.
inline const char* ota_guard_check(const OtaGuardInput& in) {
    const OtaRequest& r = in.req;
    if (in.busy) return "OTA_BUSY";
    if (!r.title || !*r.title || !r.version || !*r.version || !r.url || r.size < kOtaTrailerLen + kEspImageHeaderLen || !r.sha256_ok) return "BAD_REQUEST";
    if (strlen(r.version) > 23 || strlen(r.title) > 39 || strlen(r.url) > 255) return "BAD_REQUEST";
    if (strncmp(r.url, "https://", 8) != 0) return "URL_NOT_HTTPS";
    if (strcmp(r.title, in.my_title) != 0) return "WRONG_TITLE";
    if (strcmp(r.version, in.my_version) == 0) return "SAME_VERSION";
    if (!in.keys_ready) return "NO_KEYS";
    if (in.max_image && r.size > in.max_image + kOtaTrailerLen) return "TOO_LARGE";
    if (in.pump_in || in.pump_out) return "PUMP_RUNNING";
    if (in.water_change) return "WATER_CHANGE_RUNNING";
    if (in.overflow) return "OVERFLOW";
    if (!in.level_ok) return "LEVEL_SENSOR_LOST";
    return nullptr;
}

// Self-test of a freshly updated image (state PENDING_VERIFY). Every check must hold for kStableMs in a row
// before the image is marked valid; anything still failing at kTimeoutMs rolls back to the previous image.
struct OtaSelfTestInput {
    bool wifi = false, mqtt = false, temperature = false, level = false, pwm = false;
    bool forced_fail = false;  // build flag OTA_SELFTEST_FAIL, for the rollback demo
};

enum class OtaSelfTestResult : uint8_t { Wait, Pass, Fail };

class OtaSelfTest {
public:
    static constexpr uint32_t kStableMs = 5000, kTimeoutMs = 120000, kForcedFailMs = 20000;

    void begin(uint32_t now) {
        start_ = now;
        ok_since_ = 0;
        ok_ = false;
        reason_ = "NOT_STARTED";
    }
    // reason(): the first failing check, reported as fw_error when the test fails.
    OtaSelfTestResult update(const OtaSelfTestInput& in, uint32_t now) {
        const uint32_t elapsed = now - start_;
        reason_ = !in.wifi ? "SELFTEST_WIFI" : !in.mqtt ? "SELFTEST_MQTT" : !in.temperature ? "SELFTEST_DS18B20"
                : !in.level ? "SELFTEST_LEVEL" : !in.pwm ? "SELFTEST_PWM" : nullptr;
        if (in.forced_fail) {
            // Fail once MQTT is up so CoreIOT sees FAILED before the rollback, or after kForcedFailMs anyway.
            reason_ = "SELFTEST_FORCED";
            return in.mqtt || elapsed >= kForcedFailMs ? OtaSelfTestResult::Fail : OtaSelfTestResult::Wait;
        }
        if (reason_) {
            ok_ = false;
            return elapsed >= kTimeoutMs ? OtaSelfTestResult::Fail : OtaSelfTestResult::Wait;
        }
        if (!ok_) {
            ok_ = true;
            ok_since_ = now;
        }
        if (now - ok_since_ >= kStableMs) return OtaSelfTestResult::Pass;
        if (elapsed >= kTimeoutMs) {
            reason_ = "SELFTEST_TIMEOUT";
            return OtaSelfTestResult::Fail;
        }
        return OtaSelfTestResult::Wait;
    }
    const char* reason() const { return reason_ ? reason_ : ""; }

private:
    uint32_t start_ = 0, ok_since_ = 0;
    bool ok_ = false;
    const char* reason_ = "NOT_STARTED";
};

// Before restarting into a new image the node saves target = new version, prev = running version (NVS).
// At the next boot:
enum class OtaBoot : uint8_t {
    Normal,      // nothing pending
    SelfTest,    // running the new image for the first time (bootloader state PENDING_VERIFY)
    RolledBack,  // back on prev: the new image failed its self-test or crashed, the bootloader reverted
    Confirmed,   // new image already marked valid; only the NVS record is left to clear
};

inline OtaBoot ota_boot_decide(bool pending_verify, const char* running, const char* target, const char* prev) {
    if (pending_verify) return OtaBoot::SelfTest;
    if (!target || !*target) return OtaBoot::Normal;
    if (strcmp(target, running) == 0) return OtaBoot::Confirmed;
    if (prev && strcmp(prev, running) == 0) return OtaBoot::RolledBack;
    return OtaBoot::Normal;  // stale record (e.g. a USB flash of another version): just clear it
}
