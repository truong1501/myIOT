#pragma once
// Alarm list, due check and ringer state machine. Pure C++ (no Arduino), tested on the PC by test/test_alarm.cpp.
// The device owns the alarms: they live in NVS and ring from the local clock even when the gateway is down.
#include <stdint.h>
#include <string.h>
#include <time.h>

constexpr int kMaxAlarms = 10;
constexpr int kAlarmLabelBytes = 48;
constexpr int kAlarmCatchUpMinutes = 10;       // after boot / NTP sync, alarms missed this recently still ring
constexpr uint32_t kAlarmRingMs = 5 * 60000;   // stops by itself if nobody reacts
constexpr uint32_t kAlarmSnoozeMs = 9 * 60000;
constexpr uint8_t kAlarmMaxSnoozes = 3;
constexpr uint32_t kAlarmRampMs = 30000;       // volume rises over the first 30 s of each ring
constexpr int16_t kAlarmMinAmplitude = 2500, kAlarmMaxAmplitude = 14000;  // before SPEAKER_GAIN

// days: bit0 = Monday ... bit6 = Sunday, 0 for a one-shot alarm.
// date: yyyymmdd of a one-shot alarm, 0 when it repeats.
struct Alarm {
    uint8_t id;
    uint8_t hh, mm;
    uint8_t days;
    uint32_t date;
    uint8_t enabled;
    char label[kAlarmLabelBytes];
};

struct AlarmList {
    Alarm items[kMaxAlarms];
    uint8_t count;
};

enum class AlarmError { None, Invalid, Full, NotFound };

inline const char* alarm_error_name(AlarmError e) {
    switch (e) {
        case AlarmError::Invalid: return "INVALID";
        case AlarmError::Full: return "FULL";
        case AlarmError::NotFound: return "NOT_FOUND";
        default: return nullptr;
    }
}

inline uint8_t weekday_bit(int tm_wday) { return static_cast<uint8_t>(1u << ((tm_wday + 6) % 7)); }

inline uint32_t date_key(const tm& t) {
    return static_cast<uint32_t>(t.tm_year + 1900) * 10000u + static_cast<uint32_t>(t.tm_mon + 1) * 100u +
           static_cast<uint32_t>(t.tm_mday);
}

inline bool valid_date_key(uint32_t d) {
    const uint32_t y = d / 10000, m = d / 100 % 100, day = d % 100;
    return y >= 2024 && y <= 2099 && m >= 1 && m <= 12 && day >= 1 && day <= 31;
}

inline bool alarm_valid(const Alarm& a) {
    if (a.hh > 23 || a.mm > 59 || a.days > 0x7f) return false;
    if ((a.days != 0) == (a.date != 0)) return false;  // exactly one of: repeat days, one-shot date
    return a.date == 0 || valid_date_key(a.date);
}

inline bool alarm_due(const Alarm& a, const tm& t) {
    if (!a.enabled || a.hh != t.tm_hour || a.mm != t.tm_min) return false;
    return a.days ? (a.days & weekday_bit(t.tm_wday)) != 0 : a.date == date_key(t);
}

inline int alarm_index(const AlarmList& list, uint8_t id) {
    for (int i = 0; i < list.count; ++i)
        if (list.items[i].id == id) return i;
    return -1;
}

// Adds a copy of `a` with a fresh id (1..99) and returns that id in `id_out`.
inline AlarmError alarm_add(AlarmList& list, Alarm a, uint8_t& id_out) {
    a.label[kAlarmLabelBytes - 1] = '\0';
    if (!alarm_valid(a)) return AlarmError::Invalid;
    if (list.count >= kMaxAlarms) return AlarmError::Full;
    uint8_t id = 1;
    while (alarm_index(list, id) >= 0) ++id;
    a.id = id;
    a.enabled = 1;
    list.items[list.count++] = a;
    id_out = id;
    return AlarmError::None;
}

inline AlarmError alarm_remove(AlarmList& list, uint8_t id) {
    const int i = alarm_index(list, id);
    if (i < 0) return AlarmError::NotFound;
    for (int j = i; j + 1 < list.count; ++j) list.items[j] = list.items[j + 1];
    --list.count;
    return AlarmError::None;
}

inline AlarmError alarm_set_enabled(AlarmList& list, uint8_t id, bool enabled) {
    const int i = alarm_index(list, id);
    if (i < 0) return AlarmError::NotFound;
    list.items[i].enabled = enabled ? 1 : 0;
    return AlarmError::None;
}

// First alarm due at minute `t`, or -1.
inline int alarm_find_due(const AlarmList& list, const tm& t) {
    for (int i = 0; i < list.count; ++i)
        if (alarm_due(list.items[i], t)) return i;
    return -1;
}

// A one-shot alarm is used up once it rang; a repeating one stays. Returns true if the list changed.
inline bool alarm_consume(AlarmList& list, int index) {
    if (index < 0 || index >= list.count || list.items[index].days) return false;
    alarm_remove(list, list.items[index].id);
    return true;
}

// Classic alarm-clock pattern: 4 short beeps (100 ms on, 100 ms off), then 500 ms of silence.
constexpr uint32_t kBeepCycleMs = 1300;
inline bool beep_on(uint32_t ms_into_ring) {
    const uint32_t c = ms_into_ring % kBeepCycleMs;
    return c < 800 && (c % 200) < 100;
}

inline int16_t ring_amplitude(uint32_t ms_into_ring) {
    if (ms_into_ring >= kAlarmRampMs) return kAlarmMaxAmplitude;
    return static_cast<int16_t>(kAlarmMinAmplitude +
                                (int32_t)(kAlarmMaxAmplitude - kAlarmMinAmplitude) * (int32_t)ms_into_ring /
                                    (int32_t)kAlarmRampMs);
}

// Ringing / snoozed / off. Times are millis(); the caller feeds `now` on every tick.
struct Ringer {
    enum class State { Off, Ringing, Snoozed };
    State state = State::Off;
    uint32_t since_ms = 0;  // start of the current ring, or of the snooze
    uint8_t snoozes = 0;
    char label[kAlarmLabelBytes] = "";

    bool ringing() const { return state == State::Ringing; }

    void start(const char* text, uint32_t now) {
        strncpy(label, text ? text : "", kAlarmLabelBytes - 1);
        label[kAlarmLabelBytes - 1] = '\0';
        state = State::Ringing;
        since_ms = now;
        snoozes = 0;
    }
    void stop() { state = State::Off; }
    // Returns false (and stops) once the snooze budget is used up.
    bool snooze(uint32_t now) {
        if (state != State::Ringing) return false;
        if (snoozes >= kAlarmMaxSnoozes) {
            stop();
            return false;
        }
        ++snoozes;
        state = State::Snoozed;
        since_ms = now;
        return true;
    }
    // Returns true when the state changed.
    bool tick(uint32_t now) {
        if (state == State::Ringing && now - since_ms >= kAlarmRingMs) {
            stop();
            return true;
        }
        if (state == State::Snoozed && now - since_ms >= kAlarmSnoozeMs) {
            state = State::Ringing;
            since_ms = now;
            return true;
        }
        return false;
    }
    uint32_t ms_into_ring(uint32_t now) const { return now - since_ms; }
};

// Short text for the clock screen column (<= 13 characters): "06:30 weekday", "09:00 weekend", "06:00 daily",
// "15:00 today", "07:00 10/11" (any other one-shot day, tomorrow included), "09:00 T2,4,6" (other repeats).
// today is the yyyymmdd key of the local date.
inline void alarm_short_text(const Alarm& a, uint32_t today, char* out, size_t size) {
    char when[16] = "";
    if (a.days == 0x7f) {
        strcpy(when, "daily");
    } else if (a.days == 0x1f) {
        strcpy(when, "weekday");
    } else if (a.days == 0x60) {
        strcpy(when, "weekend");
    } else if (a.days) {
        // "T2,4,6": the first day spelled out, the rest as numbers; Sunday is "CN".
        size_t n = 0;
        bool first = true;
        for (int i = 0; i < 7 && n + 4 < sizeof(when); ++i) {
            if (!(a.days & (1 << i))) continue;
            if (!first) when[n++] = ',';
            if (i == 6) {
                n += snprintf(when + n, sizeof(when) - n, "CN");
            } else {
                n += snprintf(when + n, sizeof(when) - n, first ? "T%d" : "%d", i + 2);
            }
            first = false;
        }
    } else if (a.date == today) {
        strcpy(when, "today");
    } else {
        snprintf(when, sizeof(when), "%u/%u", (unsigned)(a.date % 100), (unsigned)(a.date / 100 % 100));
    }
    snprintf(out, size, "%02u:%02u %s", a.hh, a.mm, when);
}

// Order for the screen: by time of day, then id.
inline bool alarm_before(const Alarm& x, const Alarm& y) {
    if (x.hh != y.hh) return x.hh < y.hh;
    if (x.mm != y.mm) return x.mm < y.mm;
    return x.id < y.id;
}
