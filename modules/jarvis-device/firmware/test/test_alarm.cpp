#include <assert.h>
#include <stdio.h>
#include "alarm_schedule.h"

static tm at(int y, int mon, int d, int hh, int mm) {
    tm t = {};
    t.tm_year = y - 1900;
    t.tm_mon = mon - 1;
    t.tm_mday = d;
    t.tm_hour = hh;
    t.tm_min = mm;
    t.tm_isdst = -1;
    mktime(&t);  // fills tm_wday
    return t;
}

static Alarm make(uint8_t hh, uint8_t mm, uint8_t days, uint32_t date, const char* label = "x") {
    Alarm a = {};
    a.hh = hh;
    a.mm = mm;
    a.days = days;
    a.date = date;
    strncpy(a.label, label, sizeof(a.label) - 1);
    return a;
}

int main() {
    // 2026-11-09 is a Monday.
    const tm mon_0630 = at(2026, 11, 9, 6, 30);
    assert(mon_0630.tm_wday == 1 && weekday_bit(mon_0630.tm_wday) == 0x01);
    assert(weekday_bit(0) == 0x40);  // Sunday is bit 6
    assert(date_key(mon_0630) == 20261109);

    // Validation: exactly one of days / date, sane ranges.
    assert(alarm_valid(make(6, 30, 0x1f, 0)));
    assert(alarm_valid(make(23, 59, 0, 20261109)));
    assert(!alarm_valid(make(24, 0, 0x1f, 0)));
    assert(!alarm_valid(make(6, 60, 0x1f, 0)));
    assert(!alarm_valid(make(6, 30, 0, 0)));
    assert(!alarm_valid(make(6, 30, 0x1f, 20261109)));
    assert(!alarm_valid(make(6, 30, 0x80, 0)));
    assert(!alarm_valid(make(6, 30, 0, 20261332)));

    // Add / ids / full / remove / toggle.
    AlarmList list = {};
    uint8_t id = 0;
    assert(alarm_add(list, make(6, 30, 0x1f, 0, "di lam"), id) == AlarmError::None && id == 1);
    assert(alarm_add(list, make(7, 0, 0, 20261109), id) == AlarmError::None && id == 2);
    assert(alarm_add(list, make(25, 0, 0x1f, 0), id) == AlarmError::Invalid);
    assert(list.items[0].enabled == 1);
    assert(alarm_remove(list, 1) == AlarmError::None && list.count == 1 && list.items[0].id == 2);
    assert(alarm_remove(list, 1) == AlarmError::NotFound);
    assert(alarm_add(list, make(6, 30, 0x1f, 0), id) == AlarmError::None && id == 1);  // id reused
    while (list.count < kMaxAlarms) assert(alarm_add(list, make(5, 0, 0x7f, 0), id) == AlarmError::None);
    assert(alarm_add(list, make(5, 0, 0x7f, 0), id) == AlarmError::Full);
    assert(alarm_set_enabled(list, 99, false) == AlarmError::NotFound);

    // Due: weekdays only, one-shot only on its date, disabled never, minute must match.
    AlarmList l = {};
    alarm_add(l, make(6, 30, 0x1f, 0, "weekday"), id);
    alarm_add(l, make(7, 0, 0, 20261109, "once"), id);
    assert(alarm_find_due(l, mon_0630) == 0);
    assert(alarm_find_due(l, at(2026, 11, 8, 6, 30)) == -1);   // Sunday
    assert(alarm_find_due(l, at(2026, 11, 9, 6, 31)) == -1);
    assert(alarm_find_due(l, at(2026, 11, 9, 7, 0)) == 1);
    assert(alarm_find_due(l, at(2026, 11, 10, 7, 0)) == -1);   // one-shot: other day
    alarm_set_enabled(l, 1, false);
    assert(alarm_find_due(l, mon_0630) == -1);
    alarm_set_enabled(l, 1, true);

    // Consume: one-shot removed after ringing, repeating kept.
    assert(!alarm_consume(l, 0) && l.count == 2);
    assert(alarm_consume(l, 1) && l.count == 1 && l.items[0].id == 1);

    // Beep pattern: 4 beeps then silence, 1.3 s cycle.
    assert(beep_on(0) && beep_on(99) && !beep_on(100) && beep_on(200) && beep_on(699));
    assert(!beep_on(799) && !beep_on(800) && !beep_on(1299) && beep_on(1300));
    assert(ring_amplitude(0) == kAlarmMinAmplitude && ring_amplitude(kAlarmRampMs) == kAlarmMaxAmplitude);
    assert(ring_amplitude(kAlarmRampMs / 2) > kAlarmMinAmplitude && ring_amplitude(kAlarmRampMs / 2) < kAlarmMaxAmplitude);

    // Ringer: stop, snooze x3 then stop, auto-stop after 5 min, snooze resumes ringing.
    Ringer r;
    r.start("di lam", 1000);
    assert(r.ringing() && strcmp(r.label, "di lam") == 0);
    assert(r.snooze(2000) && r.state == Ringer::State::Snoozed);
    assert(!r.tick(2000 + kAlarmSnoozeMs - 1));
    assert(r.tick(2000 + kAlarmSnoozeMs) && r.ringing());
    assert(r.snooze(3 * kAlarmSnoozeMs) && r.tick(4 * kAlarmSnoozeMs) && r.snooze(4 * kAlarmSnoozeMs + 1));
    assert(r.tick(5 * kAlarmSnoozeMs + 1) && r.ringing());
    assert(!r.snooze(5 * kAlarmSnoozeMs + 2) && r.state == Ringer::State::Off);  // budget used up
    r.start("x", 0);
    assert(!r.tick(kAlarmRingMs - 1) && r.tick(kAlarmRingMs) && r.state == Ringer::State::Off);
    r.start("x", 0);
    r.stop();
    assert(!r.ringing() && !r.snooze(1));

    // Short screen text.
    char text[24];
    alarm_short_text(make(6, 30, 0x1f, 0), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "06:30 T2-6") == 0);
    alarm_short_text(make(6, 5, 0x7f, 0), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "06:05 T2-CN") == 0);
    alarm_short_text(make(9, 0, 0x60, 0), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "09:00 T7,CN") == 0);
    alarm_short_text(make(9, 0, 0x15, 0), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "09:00 T2,4,6") == 0);
    alarm_short_text(make(9, 0, 0x41, 0), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "09:00 T2,CN") == 0);
    alarm_short_text(make(15, 0, 0, 20261109), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "15:00 hôm nay") == 0);
    alarm_short_text(make(7, 0, 0, 20261110), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "07:00 mai") == 0);
    alarm_short_text(make(8, 0, 0, 20261224), 20261109, 20261110, text, sizeof(text));
    assert(strcmp(text, "08:00 24/12") == 0);
    Alarm early = make(6, 0, 0x7f, 0), late = make(6, 30, 0x7f, 0);
    assert(alarm_before(early, late) && !alarm_before(late, early));

    puts("PASS: alarm validation, add/remove/toggle, due by weekday/date, consume, beep pattern, ringer, screen text");
}
