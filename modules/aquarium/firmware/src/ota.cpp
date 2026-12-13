#include <Arduino.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Update.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_ota_ops.h>
#include <esp_timer.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/sha256.h>
#include <sdkconfig.h>
#include "actuators.h"
#include "app_state.h"
#include "fw_version.h"
#include "mqtt_bridge.h"
#include "ota.h"
#include "ota_guard.h"
#include "ota_image.h"

// The bootloader of Arduino-ESP32 2.x (esp32 and esp32s3) is built with CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE:
// a new image boots in state PENDING_VERIFY and is reverted at the next reset unless it is marked valid.
// Arduino marks it valid in initArduino() unless this returns true; we mark it ourselves after the self-test.
extern "C" bool verifyRollbackLater() { return true; }

// Identity string kept in the binary: tools/sign_fw.py reads it to check title and version before signing.
extern "C" const char kAquaFwId[] = "AQUANODE-FW|" FW_TITLE "|" FW_VERSION "|";

namespace {
#if CONFIG_IDF_TARGET_ESP32S3
constexpr uint16_t kChipId = kChipIdEsp32S3;
#else
constexpr uint16_t kChipId = kChipIdEsp32;
#endif
constexpr uint32_t kTaskStack = 12288;          // TLS handshake + ECDSA; the buffers below are static
constexpr uint32_t kDownloadTimeoutMs = 300000; // whole download
constexpr uint32_t kStallTimeoutMs = 30000;     // no byte for this long
constexpr uint64_t kSelfTestBackstopUs = 150ULL * 1000 * 1000;  // esp_timer, fires even if loop() hangs
constexpr uint32_t kRollbackDelayMs = 2000;     // let MQTT carry FAILED before the reset

enum class Phase : uint8_t { Idle, Downloading, Downloaded, Verified, Updating, Updated, Failed };
const char* phase_name(Phase p) {
    switch (p) {
        case Phase::Downloading: return "DOWNLOADING";
        case Phase::Downloaded: return "DOWNLOADED";
        case Phase::Verified: return "VERIFIED";
        case Phase::Updating: return "UPDATING";
        case Phase::Updated: return "UPDATED";
        case Phase::Failed: return "FAILED";
        default: return "IDLE";
    }
}

struct Job {
    char title[40];
    char version[24];
    char url[256];
    uint32_t size;
    uint8_t sha256[32];
};

Job job;
volatile Phase phase = Phase::Idle;
const char* volatile error = nullptr;  // static strings only
volatile uint8_t progress = 0;
volatile bool dirty = false;
volatile bool locked = false;
TaskHandle_t task = nullptr;
char report_title[40] = "", report_version[24] = "";  // what fw_state is about

OtaSplitter splitter;
mbedtls_sha256_context file_ctx, image_ctx;
uint8_t buf[2048];
bool write_failed = false;

OtaSelfTest selftest;
bool selftest_pending = false;
uint32_t rollback_at = 0;  // 0 = none
esp_timer_handle_t backstop = nullptr;

void set_phase(Phase p, const char* err = nullptr) {
    phase = p;
    error = err;
    dirty = true;
    Serial.printf("OTA %s %s%s%s\n", report_version, phase_name(p), err ? " " : "", err ? err : "");
}

void save_record(const char* target, const char* prev) {
    Preferences prefs;
    if (!prefs.begin("ota", false)) return;
    prefs.putString("target", target);
    prefs.putString("prev", prev);
    prefs.end();
}

bool ecdsa_verify(const uint8_t hash[32], const uint8_t sig[kOtaSigLen], const uint8_t pub[kOtaPubKeyLen]) {
    mbedtls_ecp_group grp;
    mbedtls_ecp_point q;
    mbedtls_mpi r, s;
    mbedtls_ecp_group_init(&grp);
    mbedtls_ecp_point_init(&q);
    mbedtls_mpi_init(&r);
    mbedtls_mpi_init(&s);
    const bool ok = mbedtls_ecp_group_load(&grp, MBEDTLS_ECP_DP_SECP256R1) == 0 &&
                    mbedtls_ecp_point_read_binary(&grp, &q, pub, kOtaPubKeyLen) == 0 &&
                    mbedtls_ecp_check_pubkey(&grp, &q) == 0 && mbedtls_mpi_read_binary(&r, sig, 32) == 0 &&
                    mbedtls_mpi_read_binary(&s, sig + 32, 32) == 0 &&
                    mbedtls_ecdsa_verify(&grp, hash, 32, &q, &r, &s) == 0;
    mbedtls_mpi_free(&s);
    mbedtls_mpi_free(&r);
    mbedtls_ecp_point_free(&q);
    mbedtls_ecp_group_free(&grp);
    return ok;
}

// Runs in the OTA task. nullptr = image accepted and Update.end() done.
const char* download_and_verify() {
    WiFiClientSecure tls;
    tls.setCACert(kOtaCaCert);  // only the Pi's certificate (signed by our CA) is accepted
    tls.setTimeout(15);
    HTTPClient http;
    http.setTimeout(15000);
    http.setReuse(false);
    if (!http.begin(tls, job.url)) return "BAD_URL";
    const int code = http.GET();
    if (code != HTTP_CODE_OK) {
        Serial.printf("OTA HTTP %d\n", code);
        http.end();
        return code < 0 ? "HTTPS_CONNECT_FAILED" : "HTTP_ERROR";
    }
    if (http.getSize() != static_cast<int>(job.size)) {
        http.end();
        return "SIZE_MISMATCH";
    }
    if (!splitter.begin(job.size) || !Update.begin(splitter.image_len(), U_FLASH)) {
        http.end();
        return "NO_SPACE";
    }
    mbedtls_sha256_init(&file_ctx);
    mbedtls_sha256_init(&image_ctx);
    mbedtls_sha256_starts_ret(&file_ctx, 0);
    mbedtls_sha256_starts_ret(&image_ctx, 0);
    write_failed = false;

    WiFiClient* stream = http.getStreamPtr();
    const uint32_t start = millis();
    uint32_t last_byte = start;
    uint8_t reported = 0;
    const char* err = nullptr;
    while (!splitter.complete()) {
        const uint32_t now = millis();
        if (now - start > kDownloadTimeoutMs) { err = "DOWNLOAD_TIMEOUT"; break; }
        const int avail = stream->available();
        if (avail <= 0) {
            if (!http.connected()) { err = "DOWNLOAD_INCOMPLETE"; break; }
            if (now - last_byte > kStallTimeoutMs) { err = "DOWNLOAD_STALLED"; break; }
            vTaskDelay(pdMS_TO_TICKS(5));
            continue;
        }
        const size_t want = static_cast<size_t>(avail) < sizeof(buf) ? avail : sizeof(buf);
        const size_t n = stream->readBytes(buf, want);
        if (!n) continue;
        last_byte = now;
        mbedtls_sha256_update_ret(&file_ctx, buf, n);
        const bool fits = splitter.feed(buf, n, [](const uint8_t* p, size_t len) {
            mbedtls_sha256_update_ret(&image_ctx, p, len);
            if (!write_failed && Update.write(const_cast<uint8_t*>(p), len) != len) write_failed = true;
        });
        if (!fits) { err = "SIZE_MISMATCH"; break; }
        if (write_failed) { err = "FLASH_WRITE_FAILED"; break; }
        progress = static_cast<uint8_t>(100ULL * splitter.received() / job.size);
        if (progress >= reported + 10) {
            reported = progress - progress % 10;
            dirty = true;
        }
    }
    http.end();
    uint8_t file_sha[32], image_sha[32];
    mbedtls_sha256_finish_ret(&file_ctx, file_sha);
    mbedtls_sha256_finish_ret(&image_ctx, image_sha);
    mbedtls_sha256_free(&file_ctx);
    mbedtls_sha256_free(&image_ctx);
    if (err) return err;

    if ((err = ota_check_download(splitter, file_sha, job.sha256))) return err;
    set_phase(Phase::Downloaded);
    if ((err = ota_check_signature(splitter, image_sha, kOtaPublicKey, kChipId, ecdsa_verify))) return err;
    set_phase(Phase::Verified);
    if (!Update.end()) {  // also checks the image's own header/hash, then sets the boot partition
        Serial.printf("OTA Update.end: %s\n", Update.errorString());
        return "FLASH_FINISH_FAILED";
    }
    return nullptr;
}

void ota_task(void*) {
    const char* err = download_and_verify();
    if (err) {
        if (Update.isRunning()) Update.abort();
        locked = false;
        set_phase(Phase::Failed, err);
    } else {
        save_record(job.version, FW_VERSION);
        set_phase(Phase::Updating);
        vTaskDelay(pdMS_TO_TICKS(1500));  // loop() publishes UPDATING
        Serial.println("OTA: restarting into the new image");
        ESP.restart();
    }
    task = nullptr;
    vTaskDelete(nullptr);
}

void backstop_fired(void*) {
    // loop() did not finish the self-test in time (hung or too slow): revert to the previous image.
    if (selftest_pending) esp_ota_mark_app_invalid_rollback_and_reboot();
}

bool pending_verify() {
    esp_ota_img_states_t st;
    const esp_partition_t* running = esp_ota_get_running_partition();
    return running && esp_ota_get_state_partition(running, &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY;
}
}  // namespace

const char* fw_title() { return FW_TITLE; }
const char* fw_version() { return FW_VERSION; }

void ota_begin() {
    Serial.printf("Firmware %s\n", kAquaFwId);
    char target[24] = "", prev[24] = "";
    Preferences prefs;
    if (prefs.begin("ota", true)) {
        prefs.getString("target", target, sizeof(target));
        prefs.getString("prev", prev, sizeof(prev));
        prefs.end();
    }
    strlcpy(report_title, FW_TITLE, sizeof(report_title));
    switch (ota_boot_decide(pending_verify(), FW_VERSION, target, prev)) {
        case OtaBoot::SelfTest:
            strlcpy(report_version, FW_VERSION, sizeof(report_version));
            selftest_pending = true;
            selftest.begin(millis());
            {
                const esp_timer_create_args_t args = {backstop_fired, nullptr, ESP_TIMER_TASK, "ota_backstop"};
                if (esp_timer_create(&args, &backstop) == ESP_OK) esp_timer_start_once(backstop, kSelfTestBackstopUs);
            }
            set_phase(Phase::Updating);
            break;
        case OtaBoot::RolledBack:
            strlcpy(report_version, target, sizeof(report_version));
            save_record("", "");
            set_phase(Phase::Failed, "ROLLED_BACK");
            break;
        case OtaBoot::Confirmed:
        case OtaBoot::Normal:
            if (target[0]) save_record("", "");
            break;
    }
}

void ota_loop(uint32_t now) {
    if (rollback_at && static_cast<int32_t>(now - rollback_at) >= 0) {
        Serial.println("OTA self-test failed: rolling back to the previous image");
        delay(50);
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
    if (!selftest_pending || rollback_at) return;
    OtaSelfTestInput in;
    in.wifi = WiFi.status() == WL_CONNECTED;
    in.mqtt = mqtt_connected();
    in.temperature = control_temperature_valid(now);
    control_distance_cm(now, in.level);
    in.pwm = actuators_pwm_hz() > 0;
#ifdef OTA_SELFTEST_FAIL
    in.forced_fail = true;
#endif
    switch (selftest.update(in, now)) {
        case OtaSelfTestResult::Pass:
            selftest_pending = false;
            if (backstop) esp_timer_stop(backstop);
            esp_ota_mark_app_valid_cancel_rollback();
            save_record("", "");
            set_phase(Phase::Updated);
            break;
        case OtaSelfTestResult::Fail:
            set_phase(Phase::Failed, selftest.reason());
            rollback_at = now + kRollbackDelayMs;
            if (!rollback_at) rollback_at = 1;
            break;
        case OtaSelfTestResult::Wait:
            break;
    }
}

bool ota_request(JsonVariantConst cmd, const char*& err) {
    OtaGuardInput in;
    uint8_t sha[32];
    in.req.title = cmd["title"] | "";
    in.req.version = cmd["version"] | "";
    in.req.url = cmd["url"] | "";
    in.req.size = cmd["size"] | 0UL;
    in.req.sha256_ok = ota_parse_hex32(cmd["sha256"] | "", sha);
    in.my_title = FW_TITLE;
    in.my_version = FW_VERSION;
    const esp_partition_t* next = esp_ota_get_next_update_partition(nullptr);
    in.max_image = next ? next->size : 0;
    in.busy = task != nullptr || selftest_pending;
    in.keys_ready = ota_key_configured(kOtaPublicKey) && kOtaCaCert[0];
    const uint32_t now = millis();
    in.pump_in = actuator_duty(kPumpIn);
    in.pump_out = actuator_duty(kPumpOut);
    in.water_change = g_state.wc.active();
    in.overflow = g_state.overflow;
    control_distance_cm(now, in.level_ok);
    if (!next) err = "NO_OTA_PARTITION";
    else err = ota_guard_check(in);
    if (err) {
        if (!in.busy) {  // a refusal is a FAILED attempt for CoreIOT; a busy node keeps reporting its own job
            strlcpy(report_title, in.req.title, sizeof(report_title));
            strlcpy(report_version, in.req.version, sizeof(report_version));
            set_phase(Phase::Failed, err);
        }
        return false;
    }
    strlcpy(job.title, in.req.title, sizeof(job.title));
    strlcpy(job.version, in.req.version, sizeof(job.version));
    strlcpy(job.url, in.req.url, sizeof(job.url));
    job.size = in.req.size;
    memcpy(job.sha256, sha, sizeof(sha));
    strlcpy(report_title, job.title, sizeof(report_title));
    strlcpy(report_version, job.version, sizeof(report_version));
    locked = true;  // control_tick forces the pumps off from the next tick
    progress = 0;
    set_phase(Phase::Downloading);
    if (xTaskCreate(ota_task, "ota", kTaskStack, nullptr, 1, &task) != pdPASS) {
        task = nullptr;
        locked = false;
        err = "NO_MEMORY";
        set_phase(Phase::Failed, err);
        return false;
    }
    return true;
}

bool ota_locked() { return locked; }

bool ota_take_dirty() {
    if (!dirty) return false;
    dirty = false;
    return true;
}

void write_ota_json(JsonObject o) {
    const Phase p = phase;
    const char* e = error;
    o["fw_state"] = phase_name(p);
    o["fw_error"] = e ? e : "";
    o["fw_progress"] = p == Phase::Downloading ? progress : (p == Phase::Failed || p == Phase::Idle ? 0 : 100);
    o["fw_title"] = report_title;
    o["fw_version"] = report_version;
}

void write_fw_json(JsonObject o) {
    o["current_fw_title"] = FW_TITLE;
    o["current_fw_version"] = FW_VERSION;
}
