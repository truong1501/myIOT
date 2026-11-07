#include "alarm.h"
#include <Preferences.h>
#include <freertos/semphr.h>
#include "alarm_schedule.h"

namespace {

constexpr char kNamespace[] = "alarms";
constexpr uint32_t kVersion = 1;
constexpr time_t kClockValidAfter = 1704067200;  // 2024-01-01: before NTP the clock reads 1970
constexpr int kToneHz = 2000;                    // a square wave: the classic bedside "beep beep"

AlarmList alarms = {};
Ringer ringer;
SemaphoreHandle_t lock = nullptr;  // the list is changed by netTask and read by loop()
long lastMinute = 0;               // minutes since the epoch already checked
uint32_t lastPollMs = 0;
uint32_t toneSamples = 0;          // samples rendered since the current ring started
Ringer::State lastState = Ringer::State::Off;
volatile bool listChanged = true;

void save() {
  Preferences prefs;
  if (!prefs.begin(kNamespace, false)) return;
  prefs.putBytes("list", &alarms, sizeof(alarms));
  prefs.putUInt("ver", kVersion);
  prefs.end();
  listChanged = true;
}

void writeAlarmJson(JsonArray out) {
  for (int i = 0; i < alarms.count; ++i) {
    const Alarm &a = alarms.items[i];
    JsonObject o = out.createNestedObject();
    char time[6];
    snprintf(time, sizeof(time), "%02u:%02u", a.hh, a.mm);
    o["id"] = a.id;
    o["time"] = time;
    o["days"] = a.days;
    o["date"] = a.date;
    o["enabled"] = a.enabled != 0;
    o["label"] = a.label;
  }
}

}  // namespace

void alarmBegin() {
  lock = xSemaphoreCreateMutex();
  Preferences prefs;
  if (prefs.begin(kNamespace, true)) {
    if (prefs.getUInt("ver", 0) == kVersion && prefs.getBytesLength("list") == sizeof(alarms)) {
      prefs.getBytes("list", &alarms, sizeof(alarms));
      if (alarms.count > kMaxAlarms) alarms.count = 0;  // corrupt blob
    }
    prefs.end();
  }
  Serial.printf("Bao thuc: %u trong NVS\n", alarms.count);
}

AlarmEvent alarmPoll() {
  const uint32_t now = millis();
  AlarmEvent event = AlarmEvent::None;
  if (ringer.tick(now)) {
    if (ringer.ringing()) toneSamples = 0;  // snooze over: ring again from the quiet start
  }
  if (now - lastPollMs >= 1000) {
    lastPollMs = now;
    const time_t t = time(nullptr);
    if (t >= kClockValidAfter) {
      const long minute = t / 60;
      if (lastMinute == 0 || minute - lastMinute > kAlarmCatchUpMinutes) lastMinute = minute - kAlarmCatchUpMinutes;
      for (long m = lastMinute + 1; m <= minute; ++m) {
        const time_t at = m * 60;
        tm local;
        localtime_r(&at, &local);
        xSemaphoreTake(lock, portMAX_DELAY);
        const int index = alarm_find_due(alarms, local);
        if (index >= 0 && ringer.state == Ringer::State::Off) {
          Serial.printf("Bao thuc: reo %02d:%02d %s\n", local.tm_hour, local.tm_min, alarms.items[index].label);
          ringer.start(alarms.items[index].label, now);
          toneSamples = 0;
          if (alarm_consume(alarms, index)) save();
        }
        xSemaphoreGive(lock);
      }
      lastMinute = minute;
    }
  }
  if (ringer.state != lastState) {
    // Snoozed or off: either way the tone must stop and the screen change.
    event = ringer.ringing() ? AlarmEvent::Started : AlarmEvent::Stopped;
    lastState = ringer.state;
  }
  return event;
}

bool alarmRinging() { return ringer.ringing(); }
bool alarmSnoozed() { return ringer.state == Ringer::State::Snoozed; }
void alarmStop() { ringer.stop(); }
bool alarmSnooze() { return ringer.snooze(millis()); }

void alarmTestRing() {
  ringer.start("Thử chuông", millis());
  toneSamples = 0;
}

size_t alarmRenderTone(int16_t *out, size_t samples, int sampleRate) {
  const int half = sampleRate / kToneHz / 2;
  for (size_t i = 0; i < samples; ++i, ++toneSamples) {
    const uint32_t ms = (uint64_t)toneSamples * 1000 / sampleRate;
    const int16_t amplitude = ring_amplitude(ms);
    out[i] = beep_on(ms) ? ((toneSamples / half) % 2 ? amplitude : -amplitude) : 0;
  }
  return samples;
}

bool alarmListChanged() {
  if (!listChanged) return false;
  listChanged = false;
  return true;
}

std::vector<AlarmLine> alarmScreenLines() {
  std::vector<AlarmLine> lines;
  uint32_t today = 0, tomorrow = 0;
  const time_t t = time(nullptr);
  if (t >= kClockValidAfter) {
    tm local;
    localtime_r(&t, &local);
    today = date_key(local);
    const time_t next = t + 86400;
    localtime_r(&next, &local);
    tomorrow = date_key(local);
  }
  xSemaphoreTake(lock, portMAX_DELAY);
  Alarm sorted[kMaxAlarms];
  const int n = alarms.count;
  for (int i = 0; i < n; ++i) sorted[i] = alarms.items[i];
  xSemaphoreGive(lock);
  for (int i = 1; i < n; ++i)  // insertion sort: ten items at most
    for (int j = i; j > 0 && alarm_before(sorted[j], sorted[j - 1]); --j) {
      const Alarm tmp = sorted[j];
      sorted[j] = sorted[j - 1];
      sorted[j - 1] = tmp;
    }
  for (int i = 0; i < n; ++i) {
    char text[32];
    alarm_short_text(sorted[i], today, tomorrow, text, sizeof(text));
    lines.push_back({String(text), sorted[i].enabled != 0});
  }
  return lines;
}

String alarmLabel() { return String(ringer.label); }
int alarmSnoozesLeft() { return kAlarmMaxSnoozes - ringer.snoozes; }

String alarmResumeAt() {
  if (!alarmSnoozed()) return "";
  const time_t at = time(nullptr) + (kAlarmSnoozeMs - (millis() - ringer.since_ms)) / 1000;
  tm local;
  localtime_r(&at, &local);
  char text[6];
  snprintf(text, sizeof(text), "%02d:%02d", local.tm_hour, local.tm_min);
  return String(text);
}

String alarmHandleCommand(JsonDocument &doc) {
  const char *op = doc["op"] | "list";
  AlarmError error = AlarmError::None;
  uint8_t id = 0;
  xSemaphoreTake(lock, portMAX_DELAY);
  if (!strcmp(op, "add")) {
    Alarm a = {};
    a.hh = doc["hh"] | 255;
    a.mm = doc["mm"] | 255;
    a.days = doc["days"] | 0;
    a.date = doc["date"] | 0;
    strlcpy(a.label, doc["label"] | "", sizeof(a.label));
    error = alarm_add(alarms, a, id);
  } else if (!strcmp(op, "delete")) {
    error = alarm_remove(alarms, doc["id"] | 0);
  } else if (!strcmp(op, "toggle")) {
    error = alarm_set_enabled(alarms, doc["id"] | 0, doc["enabled"] | true);
  } else if (strcmp(op, "list")) {
    error = AlarmError::Invalid;
  }
  if (error == AlarmError::None && strcmp(op, "list")) save();
  DynamicJsonDocument reply(3072);
  reply["type"] = "alarm_result";
  reply["ok"] = error == AlarmError::None;
  if (error != AlarmError::None) reply["error"] = alarm_error_name(error);
  if (id) reply["id"] = id;
  writeAlarmJson(reply.createNestedArray("alarms"));
  xSemaphoreGive(lock);
  String out;
  serializeJson(reply, out);
  Serial.printf("Bao thuc: lenh %s -> %s\n", op, error == AlarmError::None ? "ok" : alarm_error_name(error));
  return out;
}
