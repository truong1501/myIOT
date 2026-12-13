// OTA pure logic: signed image format, download checks, start guard, self-test and boot decisions.
// The fixture (test/ota_fixture.h) is a fake ESP image signed by tools/make_ota_fixture.py, so this also checks that
// the Python signer and the firmware agree on the format.
// With -DOTA_TEST_OPENSSL (and -lcrypto) the signature is checked with real ECDSA P-256; without it a stand-in
// verifier compares hash and signature bytes with the fixture, which still catches every flipped bit.
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <string>
#include <vector>
#include "ota_guard.h"
#include "ota_image.h"
#include "ota_fixture.h"

#ifdef OTA_TEST_OPENSSL
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
#include <openssl/bn.h>
#include <openssl/ec.h>
#include <openssl/ecdsa.h>
#include <openssl/obj_mac.h>
#endif

namespace {

// ---- minimal SHA-256 (FIPS 180-4), enough for the test
struct Sha256 {
    uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    uint8_t block[64];
    size_t used = 0;
    uint64_t total = 0;
    static uint32_t rotr(uint32_t x, int n) { return x >> n | x << (32 - n); }
    void compress() {
        static const uint32_t k[64] = {
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98,
            0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
            0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8,
            0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
            0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819,
            0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
            0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
            0xc67178f2};
        uint32_t w[64];
        for (int i = 0; i < 16; ++i)
            w[i] = uint32_t(block[4 * i]) << 24 | uint32_t(block[4 * i + 1]) << 16 | uint32_t(block[4 * i + 2]) << 8 | block[4 * i + 3];
        for (int i = 16; i < 64; ++i) {
            const uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; ++i) {
            const uint32_t t1 = hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + k[i] + w[i];
            const uint32_t t2 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
            hh = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    void update(const uint8_t* p, size_t n) {
        total += n;
        while (n--) {
            block[used++] = *p++;
            if (used == 64) { compress(); used = 0; }
        }
    }
    void finish(uint8_t out[32]) {
        const uint64_t bits = total * 8;
        const uint8_t pad = 0x80, zero = 0;
        update(&pad, 1);
        while (used != 56) update(&zero, 1);
        for (int i = 7; i >= 0; --i) { const uint8_t b = uint8_t(bits >> (8 * i)); update(&b, 1); }
        for (int i = 0; i < 8; ++i)
            for (int j = 0; j < 4; ++j) out[4 * i + j] = uint8_t(h[i] >> (24 - 8 * j));
    }
};

uint8_t g_fixture_sig[64];
uint8_t g_fixture_image_sha[32];

#ifdef OTA_TEST_OPENSSL
bool verify(const uint8_t hash[32], const uint8_t sig[64], const uint8_t pub[65]) {
    EC_KEY* key = EC_KEY_new_by_curve_name(NID_X9_62_prime256v1);
    EC_POINT* pt = EC_POINT_new(EC_KEY_get0_group(key));
    ECDSA_SIG* s = ECDSA_SIG_new();
    bool ok = EC_POINT_oct2point(EC_KEY_get0_group(key), pt, pub, 65, nullptr) == 1 && EC_KEY_set_public_key(key, pt) == 1 &&
              ECDSA_SIG_set0(s, BN_bin2bn(sig, 32, nullptr), BN_bin2bn(sig + 32, 32, nullptr)) == 1 &&
              ECDSA_do_verify(hash, 32, s, key) == 1;
    ECDSA_SIG_free(s);
    EC_POINT_free(pt);
    EC_KEY_free(key);
    return ok;
}
const char* kVerifier = "OpenSSL ECDSA P-256";
#else
bool verify(const uint8_t hash[32], const uint8_t sig[64], const uint8_t pub[65]) {
    return memcmp(hash, g_fixture_image_sha, 32) == 0 && memcmp(sig, g_fixture_sig, 64) == 0 &&
           memcmp(pub, kFixturePub, 65) == 0;
}
const char* kVerifier = "stand-in (build with -DOTA_TEST_OPENSSL -lcrypto for real ECDSA)";
#endif

struct Result {
    const char* download;
    const char* signature;
    std::vector<uint8_t> image;
};

// Streams `file` through the splitter in chunks of `chunk`, hashing like src/ota.cpp does.
Result run(const std::vector<uint8_t>& file, size_t chunk, const char* expected_sha_hex, const uint8_t* pub = kFixturePub,
           uint16_t chip = kChipIdEsp32) {
    Result r{};
    OtaSplitter sp;
    assert(sp.begin(file.size()));
    Sha256 file_h, img_h;
    for (size_t off = 0; off < file.size(); off += chunk) {
        const size_t n = file.size() - off < chunk ? file.size() - off : chunk;
        file_h.update(&file[off], n);
        assert(sp.feed(&file[off], n, [&](const uint8_t* p, size_t len) {
            img_h.update(p, len);
            r.image.insert(r.image.end(), p, p + len);
        }));
    }
    uint8_t fsha[32], isha[32], expected[32];
    file_h.finish(fsha);
    img_h.finish(isha);
    assert(ota_parse_hex32(expected_sha_hex, expected));
    r.download = ota_check_download(sp, fsha, expected);
    r.signature = ota_check_signature(sp, isha, pub, chip, verify);
    return r;
}

std::string hex(const std::vector<uint8_t>& data) {
    Sha256 h;
    h.update(data.data(), data.size());
    uint8_t d[32];
    h.finish(d);
    char out[65];
    for (int i = 0; i < 32; ++i) snprintf(out + 2 * i, 3, "%02x", d[i]);
    return out;
}

bool same(const char* a, const char* b) { return (a == nullptr && b == nullptr) || (a && b && strcmp(a, b) == 0); }
#define EXPECT_ERR(got, want)                                                                 \
    do {                                                                                      \
        if (!same(got, want)) {                                                               \
            fprintf(stderr, "%s:%d: got %s, want %s\n", __FILE__, __LINE__, got ? got : "ok", \
                    want ? want : "ok");                                                      \
            return 1;                                                                         \
        }                                                                                     \
    } while (0)

int test_image() {
    const std::vector<uint8_t> file(kFixtureSigned, kFixtureSigned + kFixtureSignedLen);
    memcpy(g_fixture_sig, kFixtureSigned + kFixtureSignedLen - 64, 64);
    assert(ota_parse_hex32(kFixtureImageSha, g_fixture_image_sha));
    assert(hex(file) == kFixtureFileSha);  // the test's SHA-256 agrees with Python's hashlib

    uint8_t b[32];
    assert(!ota_parse_hex32("abc", b) && !ota_parse_hex32(nullptr, b));
    assert(!ota_parse_hex32(std::string(63, 'a').append("g").c_str(), b));
    assert(ota_parse_hex32(std::string(64, 'F').c_str(), b) && b[0] == 0xFF && b[31] == 0xFF);

    // Valid signature, any chunking (1 byte, odd sizes, across the trailer boundary, whole file).
    for (size_t chunk : {size_t(1), size_t(7), size_t(71), size_t(100), size_t(4096)}) {
        Result r = run(file, chunk, kFixtureFileSha);
        EXPECT_ERR(r.download, nullptr);
        EXPECT_ERR(r.signature, nullptr);
        assert(r.image.size() == kFixtureSignedLen - kOtaTrailerLen);
        assert(memcmp(r.image.data(), kFixtureSigned, r.image.size()) == 0);
    }

    // One bit flipped in the image: CoreIOT's checksum catches it ...
    std::vector<uint8_t> bad = file;
    bad[300] ^= 0x01;
    EXPECT_ERR(run(bad, 64, kFixtureFileSha).download, "CHECKSUM_MISMATCH");
    // ... and if someone also replaced the checksum, the signature still does.
    EXPECT_ERR(run(bad, 64, hex(bad).c_str()).download, nullptr);
    EXPECT_ERR(run(bad, 64, hex(bad).c_str()).signature, "BAD_SIGNATURE");

    // One bit flipped in the signature.
    bad = file;
    bad[file.size() - 5] ^= 0x80;
    EXPECT_ERR(run(bad, 64, hex(bad).c_str()).signature, "BAD_SIGNATURE");

    // Missing trailer: an unsigned firmware.bin (here: the image part alone).
    std::vector<uint8_t> unsigned_img(file.begin(), file.end() - kOtaTrailerLen);
    EXPECT_ERR(run(unsigned_img, 64, hex(unsigned_img).c_str()).signature, "NO_SIGNATURE");

    // Trailer length that does not match the file (bytes appended after signing).
    bad = file;
    bad[file.size() - kOtaTrailerLen + 4] ^= 0x01;
    EXPECT_ERR(run(bad, 64, hex(bad).c_str()).signature, "BAD_TRAILER");

    // Wrong board: same file, node expects an ESP32-S3.
    EXPECT_ERR(run(file, 64, kFixtureFileSha, kFixturePub, kChipIdEsp32S3).signature, "WRONG_CHIP");
    bad = file;
    bad[0] = 0x00;
    EXPECT_ERR(run(bad, 64, hex(bad).c_str()).signature, "NOT_AN_ESP_IMAGE");

    // Firmware still has the placeholder key.
    const uint8_t placeholder[65] = {0x04};
    EXPECT_ERR(run(file, 64, kFixtureFileSha, placeholder).signature, "NO_PUBLIC_KEY");

    // Other public key (a key that is not the signer's).
    uint8_t other[65];
    memcpy(other, kFixturePub, 65);
    other[64] ^= 0x01;
    EXPECT_ERR(run(file, 64, kFixtureFileSha, other).signature, "BAD_SIGNATURE");

    // More bytes than announced, and a truncated download.
    OtaSplitter sp;
    assert(sp.begin(200));
    uint8_t junk[201] = {};
    assert(!sp.feed(junk, 201, [](const uint8_t*, size_t) {}));
    assert(sp.feed(junk, 150, [](const uint8_t*, size_t) {}) && !sp.complete());
    uint8_t z[32] = {};
    EXPECT_ERR(ota_check_download(sp, z, z), "DOWNLOAD_INCOMPLETE");
    assert(!sp.begin(50));  // smaller than trailer + header
    return 0;
}

OtaGuardInput good_request() {
    OtaGuardInput in;
    in.req = {"aquanode-nodemcu32", "1.4.1", "https://192.168.101.7:8443/fw/aquanode-nodemcu32-1.4.1.bin", 1000000, true};
    in.my_title = "aquanode-nodemcu32";
    in.my_version = "1.4.0";
    in.max_image = 0x140000;
    in.keys_ready = true;
    in.level_ok = true;
    return in;
}

int test_guard() {
    OtaGuardInput in = good_request();
    EXPECT_ERR(ota_guard_check(in), nullptr);
    in = good_request(); in.req.title = "aquanode-yolo_uno";      EXPECT_ERR(ota_guard_check(in), "WRONG_TITLE");
    in = good_request(); in.req.version = "1.4.0";                EXPECT_ERR(ota_guard_check(in), "SAME_VERSION");
    in = good_request(); in.pump_in = 40;                         EXPECT_ERR(ota_guard_check(in), "PUMP_RUNNING");
    in = good_request(); in.pump_out = 100;                       EXPECT_ERR(ota_guard_check(in), "PUMP_RUNNING");
    in = good_request(); in.water_change = true;                  EXPECT_ERR(ota_guard_check(in), "WATER_CHANGE_RUNNING");
    in = good_request(); in.overflow = true;                      EXPECT_ERR(ota_guard_check(in), "OVERFLOW");
    in = good_request(); in.level_ok = false;                     EXPECT_ERR(ota_guard_check(in), "LEVEL_SENSOR_LOST");
    in = good_request(); in.busy = true;                          EXPECT_ERR(ota_guard_check(in), "OTA_BUSY");
    in = good_request(); in.keys_ready = false;                   EXPECT_ERR(ota_guard_check(in), "NO_KEYS");
    in = good_request(); in.req.url = "http://192.168.101.7/x";   EXPECT_ERR(ota_guard_check(in), "URL_NOT_HTTPS");
    in = good_request(); in.req.size = 0x140000 + 73;             EXPECT_ERR(ota_guard_check(in), "TOO_LARGE");
    in = good_request(); in.req.size = 0x140000 + 72;             EXPECT_ERR(ota_guard_check(in), nullptr);
    in = good_request(); in.req.sha256_ok = false;                EXPECT_ERR(ota_guard_check(in), "BAD_REQUEST");
    in = good_request(); in.req.version = "";                     EXPECT_ERR(ota_guard_check(in), "BAD_REQUEST");
    in = good_request(); in.req.size = 10;                        EXPECT_ERR(ota_guard_check(in), "BAD_REQUEST");
    // A wrong title is reported before a running pump: the request itself is wrong, whatever the tank does.
    in = good_request(); in.req.title = "x"; in.pump_in = 50;     EXPECT_ERR(ota_guard_check(in), "WRONG_TITLE");
    return 0;
}

int test_selftest() {
    OtaSelfTestInput all;
    all.wifi = all.mqtt = all.temperature = all.level = all.pwm = true;
    OtaSelfTest t;
    t.begin(1000);
    assert(t.update(all, 1000) == OtaSelfTestResult::Wait);
    assert(t.update(all, 5999) == OtaSelfTestResult::Wait);
    assert(t.update(all, 6000) == OtaSelfTestResult::Pass);

    // A check that flickers restarts the stable window.
    t.begin(0);
    assert(t.update(all, 0) == OtaSelfTestResult::Wait);
    OtaSelfTestInput no_temp = all;
    no_temp.temperature = false;
    assert(t.update(no_temp, 4000) == OtaSelfTestResult::Wait);
    assert(strcmp(t.reason(), "SELFTEST_DS18B20") == 0);
    assert(t.update(all, 4500) == OtaSelfTestResult::Wait);
    assert(t.update(all, 9000) == OtaSelfTestResult::Wait);
    assert(t.update(all, 9500) == OtaSelfTestResult::Pass);

    // A sensor that never comes back fails at 120 s with its name.
    t.begin(0);
    OtaSelfTestInput no_level = all;
    no_level.level = false;
    assert(t.update(no_level, 119999) == OtaSelfTestResult::Wait);
    assert(t.update(no_level, 120000) == OtaSelfTestResult::Fail);
    assert(strcmp(t.reason(), "SELFTEST_LEVEL") == 0);
    OtaSelfTestInput no_mqtt = all;
    no_mqtt.mqtt = false;
    t.begin(0);
    assert(t.update(no_mqtt, 130000) == OtaSelfTestResult::Fail && strcmp(t.reason(), "SELFTEST_MQTT") == 0);

    // OTA_SELFTEST_FAIL: waits for MQTT so CoreIOT hears FAILED, gives up waiting after 20 s.
    OtaSelfTestInput forced = all;
    forced.forced_fail = true;
    forced.mqtt = false;
    t.begin(0);
    assert(t.update(forced, 5000) == OtaSelfTestResult::Wait);
    assert(t.update(forced, 20000) == OtaSelfTestResult::Fail);
    forced.mqtt = true;
    t.begin(0);
    assert(t.update(forced, 100) == OtaSelfTestResult::Fail && strcmp(t.reason(), "SELFTEST_FORCED") == 0);
    return 0;
}

int test_boot() {
    assert(ota_boot_decide(true, "1.4.1", "1.4.1", "1.4.0") == OtaBoot::SelfTest);
    assert(ota_boot_decide(false, "1.4.0", "1.4.1", "1.4.0") == OtaBoot::RolledBack);
    assert(ota_boot_decide(false, "1.4.1", "1.4.1", "1.4.0") == OtaBoot::Confirmed);
    assert(ota_boot_decide(false, "1.4.0", "", "") == OtaBoot::Normal);
    assert(ota_boot_decide(false, "1.5.0", "1.4.1", "1.4.0") == OtaBoot::Normal);  // USB flash of another version
    return 0;
}

}  // namespace

int main() {
    if (test_image() || test_guard() || test_selftest() || test_boot()) return 1;
    printf("test_ota: all passed (signature check: %s)\n", kVerifier);
    return 0;
}
