// Alarms owned by the device: stored in NVS, checked against the NTP clock, rung with a beep tone.
// Logic lives in include/alarm_schedule.h (host-tested); this file is the Arduino glue.
#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <vector>
#include "screens.h"

enum class AlarmEvent { None, Started, Stopped };

void alarmBegin();                    // loads the list from NVS; call once in setup()
AlarmEvent alarmPoll();               // call from loop(): due check (1 Hz) and ringer timing
bool alarmRinging();                  // the tone should play now
bool alarmSnoozed();
void alarmStop();                     // user stopped it (touch or click)
bool alarmSnooze();                   // false when no snooze is left: it stopped instead
void alarmTestRing();                 // serial command "ring"
size_t alarmRenderTone(int16_t *out, size_t samples, int sampleRate);  // mono PCM for the speaker ring
String alarmLabel();
String alarmResumeAt();               // "HH:MM" while snoozed
int alarmSnoozesLeft();
std::vector<AlarmLine> alarmScreenLines();   // sorted by time, for the clock screen column
bool alarmListChanged();                     // true once after the list changed (redraw the clock)
String alarmHandleCommand(JsonDocument &doc);  // {"type":"alarm",...} from the gateway -> alarm_result JSON
