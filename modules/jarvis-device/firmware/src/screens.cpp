#include <U8g2lib.h>
#include "clockface.h"
#include "screens.h"
#include <cmath>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace {

const int SCREEN_W = 320, SCREEN_H = 240;
const int MARGIN = 8;
const int TEXT_H = 16;
const int LINE_H = 18;
const int FIT_BYTES = 160;  // 320 px of 8 px glyphs at 3 bytes each, plus "..."

const uint16_t COLOR_BLACK = lgfx::color565(0, 0, 0);
const uint16_t COLOR_WHITE = lgfx::color565(255, 255, 255);
const uint16_t COLOR_MUTED = lgfx::color565(142, 152, 168);
const uint16_t COLOR_RED = lgfx::color565(235, 80, 80);
const uint16_t COLOR_DIVIDER = lgfx::color565(60, 66, 78);

lgfx::U8g2font fontClock(u8g2_font_logisoso92_tn);

void putText(LGFX_Sprite &canvas, const char *text, int x, int y, textdatum_t datum, uint16_t color) {
  canvas.setTextDatum(datum);
  canvas.setTextColor(color);
  canvas.drawString(text, x, y);
}

// Stepping back over UTF-8 continuation bytes keeps every cut on a character boundary.
void fitText(LGFX_Sprite &canvas, const char *text, int maxWidth, char *out, size_t outSize) {
  const size_t length = strlen(text);
  if (length < outSize) {
    memcpy(out, text, length + 1);
    if (canvas.textWidth(out) <= maxWidth) return;
  }
  size_t cut = length < outSize - 4 ? length : outSize - 4;
  for (;;) {
    while (cut > 0 && (text[cut] & 0xC0) == 0x80) cut--;
    while (cut > 0 && text[cut - 1] == ' ') cut--;
    memcpy(out, text, cut);
    strcpy(out + cut, "...");
    if (cut == 0 || canvas.textWidth(out) <= maxWidth) return;
    cut--;
  }
}

void putFitted(LGFX_Sprite &canvas, const char *text, int x, int y, int maxWidth, textdatum_t datum, uint16_t color) {
  char fitted[FIT_BYTES];
  fitText(canvas, text, maxWidth, fitted, sizeof(fitted));
  putText(canvas, fitted, x, y, datum, color);
}

// ---------- Clock ----------

// The date needs up to 168 px and the climate 88 px, so they share the top row; warnings go on the row under it.
const int STATUS_Y = 2;
const int CLOCK_TOP = 20;
const int POPUP_Y = 21, POPUP_H = 20, POPUP_PADDING = 10;
const uint16_t COLOR_PERSON = lgfx::color565(40, 200, 90);
const int PERSON_DOT_R = 6;  // the motion sensor saw someone
const uint16_t COLOR_ALERT = lgfx::color565(210, 40, 40);
const int DIGITS_H = 92;  // about 290 px wide with the gaps between digits
const int TASKS_BOTTOM = SCREEN_H - 2;
const int MIN_TASKS_Y = 127;
const int TASK_LINES = (TASKS_BOTTOM - MIN_TASKS_Y) / LINE_H;
const int DIVIDER_GAP = 4;
const int BULLET_X = MARGIN + 2, BULLET_R = 2;
const int TASK_TEXT_X = MARGIN + 10;
// With alarms the bottom area has two columns: tasks (wide) | alarms ("15:00 weekday" is 13 glyphs of 8 px).
const int ALARM_COL_W = 108;
const int ALARM_DIVIDER_X = SCREEN_W - MARGIN - ALARM_COL_W - 6;
const int ALARM_X = ALARM_DIVIDER_X + 6;

const char *const WEEKDAYS[] = {"Chủ Nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"};

void drawClimate(LGFX_Sprite &canvas, const ClockView &view) {
  char temperature[16] = "--.-°C", humidity[8] = "--%", line[32];
  if (!std::isnan(view.temperature)) snprintf(temperature, sizeof(temperature), "%.1f°C", view.temperature);
  if (!std::isnan(view.humidity)) snprintf(humidity, sizeof(humidity), "%.0f%%", view.humidity);
  snprintf(line, sizeof(line), "%s  %s", temperature, humidity);
  putText(canvas, line, SCREEN_W - MARGIN, STATUS_Y, textdatum_t::top_right, COLOR_MUTED);
}

void drawDate(LGFX_Sprite &canvas, const struct tm &now) {
  char line[48];
  snprintf(line, sizeof(line), "%s, %d tháng %d", WEEKDAYS[now.tm_wday], now.tm_mday, now.tm_mon + 1);
  putText(canvas, line, MARGIN, STATUS_Y, textdatum_t::top_left, COLOR_WHITE);
}

// Returns the right edge, so the presence dot can sit beside it.
int drawPopup(LGFX_Sprite &canvas, const char *text, uint16_t color) {
  const int width = canvas.textWidth(text) + POPUP_PADDING * 2;
  canvas.fillRoundRect(MARGIN, POPUP_Y, width, POPUP_H, POPUP_H / 2, color);
  putText(canvas, text, MARGIN + width / 2, POPUP_Y + 2, textdatum_t::top_center, COLOR_WHITE);
  return MARGIN + width;
}

// Clock colour by time of day; the first entry whose end hour is still ahead wins.
struct ClockColor {
  int untilHour;
  uint16_t color;
};
const ClockColor CLOCK_COLORS[] = {
    {5, lgfx::color565(57, 112, 255)},    // night: blue
    {11, lgfx::color565(57, 212, 104)},   // morning: green
    {14, lgfx::color565(255, 205, 57)},   // noon: yellow
    {24, lgfx::color565(57, 112, 255)},   // afternoon and evening: blue
};

uint16_t clockColor(const ClockView &view) {
  if (!view.hasTime) return COLOR_WHITE;
  for (const ClockColor &entry : CLOCK_COLORS) {
    if (view.now.tm_hour < entry.untilHour) return entry.color;
  }
  return COLOR_WHITE;
}

void drawClockDigits(LGFX_Sprite &canvas, const ClockView &view, int top, int height) {
  if (view.hasTime) {
    drawRoundClock(canvas, SCREEN_W / 2, top, height, view.now.tm_hour, view.now.tm_min, clockColor(view));
    return;
  }
  canvas.setFont(&fontClock);
  putText(canvas, "--:--", SCREEN_W / 2, top + height / 2, textdatum_t::middle_center, COLOR_WHITE);
  canvas.setFont(&fontVietnamese);
}

// The list sits on the bottom edge and takes only the rows it needs, so the clock gets the rest.
int taskRows(const ClockView &view) {
  if (!view.tasksKnown) return 1;
  int rows = view.tasks.size() + (view.moreTasks > 0 ? 1 : 0);
  if ((int)view.alarms.size() > rows) rows = view.alarms.size();
  return rows == 0 ? 1 : (rows > TASK_LINES ? TASK_LINES : rows);
}

void drawTaskLine(LGFX_Sprite &canvas, const TaskLine &task, int y, int right) {
  const uint16_t color = task.overdue ? COLOR_RED : COLOR_WHITE;
  canvas.fillCircle(BULLET_X, y + TEXT_H / 2, BULLET_R, color);
  putFitted(canvas, task.title.c_str(), TASK_TEXT_X, y, right - TASK_TEXT_X, textdatum_t::top_left, color);
}

void drawTasks(LGFX_Sprite &canvas, const ClockView &view, int tasksY, int right) {
  if (!view.tasksKnown) {
    putText(canvas, "Chưa lấy được việc", MARGIN, tasksY, textdatum_t::top_left, COLOR_MUTED);
    return;
  }
  const int count = view.tasks.size();
  const int extra = view.moreTasks > 0 ? view.moreTasks : 0;
  if (count == 0 && extra == 0) {
    putText(canvas, "Hôm nay không có việc nào", MARGIN, tasksY, textdatum_t::top_left, COLOR_MUTED);
    return;
  }
  const bool allFit = count + (extra > 0 ? 1 : 0) <= TASK_LINES;
  const int shown = allFit ? count : TASK_LINES - 1;
  int y = tasksY;
  for (int i = 0; i < shown; i++, y += LINE_H) drawTaskLine(canvas, view.tasks[i], y, right);
  const int hidden = extra + count - shown;
  if (hidden > 0) {
    char line[32];
    snprintf(line, sizeof(line), "và %d việc nữa", hidden);
    putText(canvas, line, TASK_TEXT_X, y, textdatum_t::top_left, COLOR_MUTED);
  }
}

// Right column: one alarm per row, in time order; the last row says how many did not fit.
void drawAlarms(LGFX_Sprite &canvas, const ClockView &view, int tasksY) {
  const int count = view.alarms.size();
  const int shown = count <= TASK_LINES ? count : TASK_LINES - 1;
  int y = tasksY;
  for (int i = 0; i < shown; i++, y += LINE_H) {
    const AlarmLine &alarm = view.alarms[i];
    putFitted(canvas, alarm.text.c_str(), ALARM_X, y, SCREEN_W - MARGIN - ALARM_X, textdatum_t::top_left,
              alarm.enabled ? COLOR_WHITE : COLOR_MUTED);
  }
  if (shown < count) {
    char line[24];
    snprintf(line, sizeof(line), "+%d báo thức", count - shown);
    putText(canvas, line, ALARM_X, y, textdatum_t::top_left, COLOR_MUTED);
  }
}

// ---------- Aquarium layout ----------

struct Rect {
  int x, y, w, h;
  bool contains(int px, int py) const { return px >= x && px < x + w && py >= y && py < y + h; }
};

const int TITLE_H = 26;
const int GAP = 3;
const int INFO_H = 78;
const int WATER_W = 150;
const int BUTTON_COLUMNS = 2;
const int MAX_BUTTONS = 4;
const int NOTICE_Y = 223;
const int BODY_BOTTOM = SCREEN_H - GAP;

const Rect DIALOG = {20, 55, 280, 130};
const int DIALOG_TEXT_Y = DIALOG.y + 16;
const int DIALOG_BUTTON_Y = DIALOG.y + 50, DIALOG_BUTTON_H = 70;
const int DIALOG_BUTTON_GAP = 10;
const int DIALOG_BUTTON_W = (DIALOG.w - 3 * DIALOG_BUTTON_GAP) / 2;
const Rect CONFIRM_BUTTON = {DIALOG.x + DIALOG_BUTTON_GAP, DIALOG_BUTTON_Y, DIALOG_BUTTON_W, DIALOG_BUTTON_H};
const Rect CANCEL_BUTTON = {CONFIRM_BUTTON.x + DIALOG_BUTTON_W + DIALOG_BUTTON_GAP, DIALOG_BUTTON_Y, DIALOG_BUTTON_W, DIALOG_BUTTON_H};

struct Cell {
  Rect rect;
  int deviceIndex;
};

struct AquariumLayout {
  Rect title;
  Rect body;
  Rect info;
  Cell buttons[MAX_BUTTONS];
  int buttonCount;
};

Rect gridCell(const Rect &area, int columns, int rows, int index) {
  const int width = (area.w - (columns - 1) * GAP) / columns;
  const int height = (area.h - (rows - 1) * GAP) / rows;
  return {area.x + (index % columns) * (width + GAP), area.y + (index / columns) * (height + GAP), width, height};
}

// Devices past the grid capacity are not placed: buttons would otherwise fall below a fingertip's size.
AquariumLayout aquariumLayout(const AquariumView &view) {
  AquariumLayout layout = {};
  layout.title = {0, 0, SCREEN_W, TITLE_H};
  const int bottom = view.notice.length() ? NOTICE_Y : BODY_BOTTOM;
  layout.body = {GAP, TITLE_H + GAP, SCREEN_W - 2 * GAP, bottom - TITLE_H - GAP};
  if (!view.known || view.showSystem) return layout;

  layout.info = {layout.body.x, layout.body.y, layout.body.w, INFO_H};
  for (int i = 0; i < (int)view.devices.size(); i++) {
    if (!view.devices[i].readonly && layout.buttonCount < MAX_BUTTONS) layout.buttons[layout.buttonCount++].deviceIndex = i;
  }
  if (layout.buttonCount > 0) {
    const Rect rest = {layout.body.x, layout.info.y + INFO_H + GAP, layout.body.w, layout.body.h - INFO_H - GAP};
    const int rows = (layout.buttonCount + BUTTON_COLUMNS - 1) / BUTTON_COLUMNS;
    for (int i = 0; i < layout.buttonCount; i++) layout.buttons[i].rect = gridCell(rest, BUTTON_COLUMNS, rows, i);
  }
  return layout;
}

// ---------- Aquarium drawing ----------

const uint16_t COLOR_AQUARIUM_BG = lgfx::color565(12, 16, 22);
const uint16_t COLOR_BAR = lgfx::color565(30, 36, 48);
const uint16_t COLOR_TILE = lgfx::color565(26, 31, 41);
const uint16_t COLOR_OFF = lgfx::color565(58, 62, 70);
const uint16_t COLOR_DIM = lgfx::color565(30, 32, 38);
const uint16_t COLOR_DIM_TEXT = lgfx::color565(100, 106, 118);
const uint16_t COLOR_DIALOG = lgfx::color565(36, 42, 54);
const uint16_t COLOR_CONFIRM = lgfx::color565(200, 45, 45);
const uint16_t COLOR_CANCEL = lgfx::color565(84, 90, 102);
const int CORNER = 8;
const char *const WAITING = "Waiting Update";

lgfx::U8g2font fontWater(u8g2_font_logisoso38_tn);

struct ButtonColors {
  uint16_t fill, text;
};

const ButtonColors BUTTON_PALETTE[MAX_BUTTONS] = {
    {lgfx::color565(245, 166, 35), COLOR_BLACK},  // amber: white text would not read on it
    {lgfx::color565(30, 110, 230), COLOR_WHITE},
    {lgfx::color565(20, 150, 80), COLOR_WHITE},
    {lgfx::color565(130, 70, 220), COLOR_WHITE},
};

void drawTitleBar(LGFX_Sprite &canvas, const Rect &bar, const AquariumView &view) {
  canvas.fillRect(bar.x, bar.y, bar.w, bar.h, COLOR_BAR);
  const int y = bar.y + (bar.h - TEXT_H) / 2;
  putText(canvas, view.showSystem ? "Hệ thống" : "Hồ cá", MARGIN, y, textdatum_t::top_left, COLOR_WHITE);
  if (view.linkWarning.length()) putText(canvas, view.linkWarning.c_str(), SCREEN_W / 2, y, textdatum_t::top_center, COLOR_RED);
  putText(canvas, view.showSystem ? "< Hồ cá" : "Hệ thống >", SCREEN_W - MARGIN, y, textdatum_t::top_right, COLOR_MUTED);
}

// Whole numbers lose the ".0"; a state that is not a number returns false.
bool formatRounded(const char *state, char *out, size_t outSize) {
  char *end;
  double value = strtod(state, &end);
  if (end == state || *end || !std::isfinite(value)) return false;
  value = round(value * 10) / 10;
  if (value == 0) value = 0;  // otherwise -0.04 prints as "-0"
  snprintf(out, outSize, "%.1f", value);
  const size_t length = strlen(out);
  if (length > 2 && !strcmp(out + length - 2, ".0")) out[length - 2] = '\0';
  return true;
}

const AquariumDevice *deviceWithRole(const AquariumView &view, const char *role) {
  for (const AquariumDevice &device : view.devices) {
    if (device.role == role) return &device;
  }
  return nullptr;
}

void drawWater(LGFX_Sprite &canvas, const Rect &info, const AquariumView &view) {
  const AquariumDevice *water = deviceWithRole(view, "water");
  char number[16];
  const int middleX = info.x + WATER_W / 2;
  if (!water || !formatRounded(water->state.c_str(), number, sizeof(number))) {
    putText(canvas, WAITING, middleX, info.y + info.h / 2, textdatum_t::middle_center, COLOR_MUTED);
    return;
  }
  const uint16_t color = view.waterAlert ? COLOR_RED : COLOR_WHITE;
  canvas.setFont(&fontWater);
  const int digits = canvas.textWidth(number);
  const int unitWidth = 24;
  const int left = middleX - (digits + unitWidth) / 2;
  putText(canvas, number, left, info.y + 50, textdatum_t::baseline_left, color);
  canvas.setFont(&fontVietnamese);
  putText(canvas, "°C", left + digits + 3, info.y + 12, textdatum_t::top_left, color);
  putText(canvas, "NƯỚC", middleX, info.y + 56, textdatum_t::top_center, COLOR_MUTED);
}

void drawInfoLine(LGFX_Sprite &canvas, const Rect &info, int row, const char *label, const char *value) {
  const int y = info.y + 6 + row * 23;
  const int x = info.x + WATER_W + 6;
  putText(canvas, label, x, y, textdatum_t::top_left, COLOR_MUTED);
  putFitted(canvas, value, info.x + info.w - 6, y, info.w - WATER_W - 56, textdatum_t::top_right, COLOR_WHITE);
}

void formatReading(const AquariumDevice *device, const char *unit, char *out, size_t outSize) {
  char number[16];
  if (device && formatRounded(device->state.c_str(), number, sizeof(number))) snprintf(out, outSize, "%s%s", number, unit);
  else snprintf(out, outSize, "--");
}

void drawInfoPanel(LGFX_Sprite &canvas, const Rect &info, const AquariumView &view) {
  canvas.fillRoundRect(info.x, info.y, info.w, info.h, CORNER, COLOR_TILE);
  drawWater(canvas, info, view);
  char value[32];
  formatReading(deviceWithRole(view, "room_temperature"), "°C", value, sizeof(value));
  drawInfoLine(canvas, info, 0, "Phòng", value);
  formatReading(deviceWithRole(view, "room_humidity"), "%", value, sizeof(value));
  drawInfoLine(canvas, info, 1, "Ẩm", value);
  if (std::isnan(view.levelDelta)) snprintf(value, sizeof(value), "%s", WAITING);
  else snprintf(value, sizeof(value), "%+.1f cm/ngày", view.levelDelta);
  drawInfoLine(canvas, info, 2, "Mực", value);
}

// On is the device's colour and off is grey, so the button needs no state written on it.
void drawDeviceButton(LGFX_Sprite &canvas, const Rect &rect, const AquariumDevice &device, int position, bool offline) {
  ButtonColors colors = {COLOR_DIM, COLOR_DIM_TEXT};
  if (!offline && device.state == "on") colors = BUTTON_PALETTE[position];
  else if (!offline && device.state == "off") colors = {COLOR_OFF, COLOR_WHITE};
  canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, colors.fill);
  if (device.pending) canvas.drawRoundRect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2, CORNER, COLOR_WHITE);
  putFitted(canvas, device.name.c_str(), rect.x + rect.w / 2, rect.y + rect.h / 2, rect.w - MARGIN, textdatum_t::middle_center, colors.text);
}

void drawSystemLines(LGFX_Sprite &canvas, const Rect &body, const std::vector<String> &lines) {
  int y = body.y + GAP;
  for (const String &line : lines) {
    if (y + TEXT_H > body.y + body.h) break;
    putFitted(canvas, line.c_str(), MARGIN, y, SCREEN_W - 2 * MARGIN, textdatum_t::top_left, COLOR_WHITE);
    y += LINE_H;
  }
}

void drawDialogButton(LGFX_Sprite &canvas, const Rect &rect, const char *label, uint16_t color) {
  canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, color);
  putText(canvas, label, rect.x + rect.w / 2, rect.y + (rect.h - TEXT_H) / 2, textdatum_t::top_center, COLOR_WHITE);
}

void drawConfirmDialog(LGFX_Sprite &canvas, const String &name) {
  canvas.fillRoundRect(DIALOG.x, DIALOG.y, DIALOG.w, DIALOG.h, CORNER, COLOR_DIALOG);
  canvas.drawRoundRect(DIALOG.x, DIALOG.y, DIALOG.w, DIALOG.h, CORNER, COLOR_MUTED);
  // The question mark must survive, so only the name is cut.
  char fitted[FIT_BYTES], question[FIT_BYTES + 16];
  fitText(canvas, name.c_str(), DIALOG.w - 2 * MARGIN - canvas.textWidth("Tắt ?"), fitted, sizeof(fitted));
  snprintf(question, sizeof(question), "Tắt %s?", fitted);
  putText(canvas, question, DIALOG.x + DIALOG.w / 2, DIALOG_TEXT_Y, textdatum_t::top_center, COLOR_WHITE);
  drawDialogButton(canvas, CONFIRM_BUTTON, "Xác nhận", COLOR_CONFIRM);
  drawDialogButton(canvas, CANCEL_BUTTON, "Hủy", COLOR_CANCEL);
}

}  // namespace

void drawClockScreen(LGFX_Sprite &canvas, const ClockView &view) {
  canvas.fillScreen(COLOR_BLACK);
  if (view.hasTime) drawDate(canvas, view.now);
  drawClimate(canvas, view);
  const int tasksY = TASKS_BOTTOM - taskRows(view) * LINE_H;
  const int dividerY = tasksY - DIVIDER_GAP;
  const int space = dividerY - CLOCK_TOP;
  const int digitsH = space < DIGITS_H ? space : DIGITS_H;
  drawClockDigits(canvas, view, CLOCK_TOP + (space - digitsH) / 2, digitsH);
  canvas.drawFastHLine(MARGIN, dividerY, SCREEN_W - 2 * MARGIN, COLOR_DIVIDER);
  if (view.alarms.empty()) {
    drawTasks(canvas, view, tasksY, SCREEN_W - MARGIN);
  } else {
    drawTasks(canvas, view, tasksY, ALARM_DIVIDER_X - 6);
    canvas.drawFastVLine(ALARM_DIVIDER_X, tasksY, TASKS_BOTTOM - tasksY, COLOR_DIVIDER);
    drawAlarms(canvas, view, tasksY);
  }
  if (view.linkWarning.length()) putText(canvas, view.linkWarning.c_str(), SCREEN_W - MARGIN, POPUP_Y + 2, textdatum_t::top_right, COLOR_RED);
  const int left = view.alert.length() ? drawPopup(canvas, view.alert.c_str(), COLOR_ALERT) + MARGIN : MARGIN;
  if (view.personSeen) canvas.fillSmoothCircle(left + PERSON_DOT_R, POPUP_Y + POPUP_H / 2, PERSON_DOT_R, COLOR_PERSON);
}

void drawAquariumScreen(LGFX_Sprite &canvas, const AquariumView &view) {
  const AquariumLayout layout = aquariumLayout(view);
  canvas.fillScreen(COLOR_AQUARIUM_BG);
  drawTitleBar(canvas, layout.title, view);
  if (view.showSystem) {
    drawSystemLines(canvas, layout.body, view.systemLines);
  } else if (!view.known) {
    putText(canvas, "Đang tải", layout.body.x + layout.body.w / 2, layout.body.y + layout.body.h / 2, textdatum_t::middle_center, COLOR_MUTED);
  } else {
    drawInfoPanel(canvas, layout.info, view);
    for (int i = 0; i < layout.buttonCount; i++) drawDeviceButton(canvas, layout.buttons[i].rect, view.devices[layout.buttons[i].deviceIndex], i, view.offline);
  }
  if (view.notice.length()) putFitted(canvas, view.notice.c_str(), MARGIN, NOTICE_Y, SCREEN_W - 2 * MARGIN, textdatum_t::top_left, COLOR_RED);
  if (view.confirmName.length()) drawConfirmDialog(canvas, view.confirmName);
}

AquariumHit aquariumHitTest(const AquariumView &view, int x, int y) {
  if (view.confirmName.length()) {
    if (CONFIRM_BUTTON.contains(x, y)) return {AquariumHitKind::Confirm, -1};
    if (CANCEL_BUTTON.contains(x, y)) return {AquariumHitKind::Cancel, -1};
    return {AquariumHitKind::None, -1};
  }
  const AquariumLayout layout = aquariumLayout(view);
  if (layout.title.contains(x, y)) return {AquariumHitKind::Title, -1};
  for (int i = 0; i < layout.buttonCount; i++) {
    if (layout.buttons[i].rect.contains(x, y)) return {AquariumHitKind::Device, layout.buttons[i].deviceIndex};
  }
  return {AquariumHitKind::None, -1};
}

void drawAlarmOverlay(LGFX_Sprite &canvas, const AlarmOverlay &view) {
  char line[FIT_BYTES + 32];
  if (view.snoozed) {
    const int h = 28, y = SCREEN_H - h - 4;
    canvas.fillRoundRect(MARGIN, y, SCREEN_W - 2 * MARGIN, h, h / 2, COLOR_DIVIDER);
    snprintf(line, sizeof(line), "Báo lại lúc %s · bấm nút để hủy", view.resumeAt.c_str());
    putText(canvas, line, SCREEN_W / 2, y + (h - TEXT_H) / 2, textdatum_t::top_center, COLOR_WHITE);
    return;
  }
  const int x = MARGIN, y = 36, w = SCREEN_W - 2 * MARGIN, h = 168;
  canvas.fillRoundRect(x, y, w, h, 12, COLOR_BLACK);
  canvas.drawRoundRect(x, y, w, h, 12, COLOR_RED);
  canvas.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, COLOR_RED);
  canvas.setTextSize(2);
  putText(canvas, "BÁO THỨC", SCREEN_W / 2, y + 18, textdatum_t::top_center, COLOR_RED);
  canvas.setTextSize(1);
  if (view.label.length()) {
    char fitted[FIT_BYTES];
    fitText(canvas, view.label.c_str(), w - 2 * MARGIN, fitted, sizeof(fitted));
    putText(canvas, fitted, SCREEN_W / 2, y + 70, textdatum_t::top_center, COLOR_WHITE);
  }
  putText(canvas, "Chạm màn hình hoặc bấm nút: tắt", SCREEN_W / 2, y + 108, textdatum_t::top_center, COLOR_MUTED);
  if (view.snoozesLeft > 0) {
    snprintf(line, sizeof(line), "Bấm đúp: báo lại sau 9 phút (còn %d lần)", view.snoozesLeft);
    putText(canvas, line, SCREEN_W / 2, y + 132, textdatum_t::top_center, COLOR_MUTED);
  }
}
