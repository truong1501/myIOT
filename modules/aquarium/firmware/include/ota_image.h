#pragma once
// Signed OTA image format (pure logic, host tested in test/test_ota.cpp).
//
//   signed file = image (the firmware.bin from `pio run`) + trailer
//   trailer     = "AQSG" | uint32 LE image length | 64-byte ECDSA P-256 signature r||s (big endian, 32 + 32)
//   signature   = over SHA-256(image), made by tools/sign_fw.py with a key kept outside the repo
//
// CoreIOT stores and checksums the whole signed file. The node streams the image part into the OTA partition,
// keeps the trailer aside, and checks: file SHA-256 (from the bridge) -> trailer -> chip id -> signature.
// Only then is Update.end() allowed to switch the boot partition.
#include <stddef.h>
#include <stdint.h>
#include <string.h>

constexpr uint8_t kOtaTrailerMagic[4] = {'A', 'Q', 'S', 'G'};
constexpr size_t kOtaSigLen = 64;
constexpr size_t kOtaTrailerLen = 4 + 4 + kOtaSigLen;  // 72
constexpr size_t kOtaPubKeyLen = 65;                    // uncompressed point 0x04 | X | Y
constexpr size_t kEspImageHeaderLen = 24;               // esp_image_header_t
constexpr uint8_t kEspImageMagic = 0xE9;
constexpr uint16_t kChipIdEsp32 = 0x0000, kChipIdEsp32S3 = 0x0009;  // esp_image_header_t.chip_id

struct OtaTrailer {
    uint32_t image_len = 0;
    uint8_t sig[kOtaSigLen] = {};
};

// `t` points at the last kOtaTrailerLen bytes of a file of `file_len` bytes. nullptr = ok, else an error code.
inline const char* ota_parse_trailer(const uint8_t* t, size_t file_len, OtaTrailer& out) {
    if (file_len < kOtaTrailerLen + kEspImageHeaderLen) return "TOO_SMALL";
    if (memcmp(t, kOtaTrailerMagic, sizeof(kOtaTrailerMagic)) != 0) return "NO_SIGNATURE";
    const uint32_t len = static_cast<uint32_t>(t[4]) | static_cast<uint32_t>(t[5]) << 8 |
                         static_cast<uint32_t>(t[6]) << 16 | static_cast<uint32_t>(t[7]) << 24;
    if (len != file_len - kOtaTrailerLen) return "BAD_TRAILER";
    out.image_len = len;
    memcpy(out.sig, t + 8, kOtaSigLen);
    return nullptr;
}

// Magic byte and chip id of an ESP-IDF app image: a YOLO UNO (S3) image must never land on a classic ESP32.
inline const char* ota_check_image_header(const uint8_t* h, size_t n, uint16_t expected_chip) {
    if (n < kEspImageHeaderLen || h[0] != kEspImageMagic) return "NOT_AN_ESP_IMAGE";
    const uint16_t chip = static_cast<uint16_t>(h[12] | h[13] << 8);
    return chip == expected_chip ? nullptr : "WRONG_CHIP";
}

// "9f86d0...": 64 hex digits -> 32 bytes. Upper or lower case.
inline bool ota_parse_hex32(const char* s, uint8_t out[32]) {
    if (!s || strlen(s) != 64) return false;
    for (size_t i = 0; i < 32; ++i) {
        uint8_t b = 0;
        for (size_t k = 0; k < 2; ++k) {
            const char c = s[2 * i + k];
            uint8_t v;
            if (c >= '0' && c <= '9') v = c - '0';
            else if (c >= 'a' && c <= 'f') v = c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') v = c - 'A' + 10;
            else return false;
            b = static_cast<uint8_t>(b << 4 | v);
        }
        out[i] = b;
    }
    return true;
}

inline bool ota_key_configured(const uint8_t pub[kOtaPubKeyLen]) {
    if (pub[0] != 0x04) return false;
    for (size_t i = 1; i < kOtaPubKeyLen; ++i)
        if (pub[i]) return true;
    return false;
}

// Routes a signed file, streamed in chunks of any size, into image bytes (sink) and the trailer (kept here).
// The total size comes from the bridge (CoreIOT fw_size) and the HTTP Content-Length, so the split point is known
// before the first byte arrives.
class OtaSplitter {
public:
    bool begin(size_t file_len) {
        file_len_ = file_len;
        received_ = 0;
        header_len_ = 0;
        return file_len >= kOtaTrailerLen + kEspImageHeaderLen;
    }
    size_t image_len() const { return file_len_ - kOtaTrailerLen; }
    size_t received() const { return received_; }
    bool complete() const { return file_len_ && received_ == file_len_; }
    const uint8_t* trailer() const { return trailer_; }
    const uint8_t* header() const { return header_; }
    size_t header_len() const { return header_len_; }

    // sink(const uint8_t*, size_t) gets image bytes in order. Returns false if more bytes arrive than announced.
    template <typename Sink>
    bool feed(const uint8_t* data, size_t n, Sink&& sink) {
        if (n > file_len_ - received_) return false;
        const size_t img = image_len();
        if (received_ < img) {
            const size_t take = n < img - received_ ? n : img - received_;
            for (size_t i = 0; i < take && header_len_ < kEspImageHeaderLen; ++i) header_[header_len_++] = data[i];
            sink(data, take);
            received_ += take;
            data += take;
            n -= take;
        }
        if (n) {
            memcpy(trailer_ + (received_ - img), data, n);
            received_ += n;
        }
        return true;
    }

private:
    size_t file_len_ = 0, received_ = 0, header_len_ = 0;
    uint8_t trailer_[kOtaTrailerLen] = {};
    uint8_t header_[kEspImageHeaderLen] = {};
};

// verify(hash, sig, pub) -> true when the ECDSA P-256 signature over the SHA-256 hash is valid.
using OtaVerifyFn = bool (*)(const uint8_t hash[32], const uint8_t sig[kOtaSigLen], const uint8_t pub[kOtaPubKeyLen]);

// The checks after the last byte, in order. The caller computed both hashes while streaming.
// `checksum_ok` is reported separately so the node can say DOWNLOADED before VERIFIED.
inline const char* ota_check_download(const OtaSplitter& s, const uint8_t file_sha[32], const uint8_t expected_sha[32]) {
    if (!s.complete()) return "DOWNLOAD_INCOMPLETE";
    if (memcmp(file_sha, expected_sha, 32) != 0) return "CHECKSUM_MISMATCH";
    return nullptr;
}

inline const char* ota_check_signature(const OtaSplitter& s, const uint8_t image_sha[32], const uint8_t pub[kOtaPubKeyLen],
                                       uint16_t expected_chip, OtaVerifyFn verify) {
    OtaTrailer t;
    if (const char* e = ota_parse_trailer(s.trailer(), s.image_len() + kOtaTrailerLen, t)) return e;
    if (const char* e = ota_check_image_header(s.header(), s.header_len(), expected_chip)) return e;
    if (!ota_key_configured(pub)) return "NO_PUBLIC_KEY";
    return verify(image_sha, t.sig, pub) ? nullptr : "BAD_SIGNATURE";
}
