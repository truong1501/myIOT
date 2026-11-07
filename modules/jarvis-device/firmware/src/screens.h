// The clock screen of Working mode and the screen of Aquarium mode. Screens are 320x240 and only draw:
// main.cpp owns the data, the touch input and pushing the canvas to the panel.
#pragma once
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <time.h>
#include <vector>

extern lgfx::U8g2font fontVietnamese;  // text font; the canvas must have it set again before returning

struct TaskLine {
  String title;
  bool overdue;
};

struct AlarmLine {
  String text;   // "06:30 T2-6"
  bool enabled;  // a disabled alarm is drawn grey
};

struct ClockView {
  bool hasTime;        // false until the clock has synchronised
  struct tm now;       // valid when hasTime
  float temperature;   // NAN when there is no reading
  float humidity;      // NAN when there is no reading
  bool tasksKnown;     // false: show "Chưa lấy được việc", never an empty list
  std::vector<TaskLine> tasks;  // at most 5, already in order
  int moreTasks;       // shown as "và N việc nữa" when above 0
  String linkWarning;  // not empty: what is disconnected, red under the climate
  String alert;        // not empty: a red pop-up under the date, ahead of personSeen
  bool personSeen;     // the motion sensor just saw someone: a small pop-up under the date
  std::vector<AlarmLine> alarms;  // right column under the clock; empty: tasks use the full width
};

void drawClockScreen(LGFX_Sprite &canvas, const ClockView &view);

// Drawn over the clock while an alarm rings (big box) or is snoozed (small bar at the bottom).
struct AlarmOverlay {
  bool snoozed;     // false: ringing
  String label;     // may be empty
  String resumeAt;  // "06:39" while snoozed
  int snoozesLeft;  // shown in the ringing hint
};

void drawAlarmOverlay(LGFX_Sprite &canvas, const AlarmOverlay &view);

struct AquariumDevice {
  String entityId;
  String name;
  String state;     // "on", "off", a number, or "unavailable"
  String unit;      // may be empty
  bool readonly;    // a sensor tile; otherwise a coloured button
  bool critical;    // turning it off needs confirmation
  bool pending;     // `state` shows what was asked for, until Home Assistant agrees
  uint32_t pendingUntil;
  String role;      // "water", "room_temperature", "room_humidity", or empty
};

struct AquariumView {
  std::vector<AquariumDevice> devices;  // in the gateway's order
  bool known;                  // false until the first answer: show "Đang tải"
  bool showSystem;             // the system page instead of tiles and buttons
  std::vector<String> systemLines;
  String confirmName;          // not empty: a dialog over everything, "Tắt <name>?", Xác nhận and Hủy
  String notice;               // not empty: a short red line at the bottom
  float levelDelta;            // cm since yesterday, negative when lower; NAN until two days are known
  bool waterAlert;             // the water temperature is out of range: show it in red
  bool offline;                // no link to the gateway: the buttons are dimmed
  String linkWarning;          // not empty: red in the title bar
};

void drawAquariumScreen(LGFX_Sprite &canvas, const AquariumView &view);

enum class AquariumHitKind { None, Title, Device, Confirm, Cancel };

struct AquariumHit {
  AquariumHitKind kind;
  int deviceIndex;  // into view.devices, for Device
};

// While a dialog is open only Confirm and Cancel can be hit. On the system page only Title can be hit.
AquariumHit aquariumHitTest(const AquariumView &view, int x, int y);
