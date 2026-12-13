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
const int BUTTON_COLUMNS = 2;          // aquarium page: a 2x2 grid under the readings
const int MAX_BUTTONS = 3;             // ...of devices, the fourth cell is "Xem thêm"
const int MAX_CONTROL_BUTTONS = 8;     // ...of devices, the last cell is "< Hồ cá"
const int MAX_ANY_BUTTONS = MAX_CONTROL_BUTTONS + 1;
const int NAV_CELL = -1;               // a Cell's deviceIndex for the page button
// "Xem thêm": on/off devices as a row of tiles, then each select and stepper as a full-width row with its name on the
// left. The title bar goes back to "Hồ cá".
const int TILE_COLUMNS = 2;
const int TILE_H = 36;
const int ROW_MAX_H = 44;
const int ROW_LABEL_W = 108;           // "Nhiệt độ đặt" is 96 px in the 8 px font
const int ROW_BUTTON_W = 46;           // "-" and "+" of a stepper row
const int ROW_INSET = 4;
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
  int deviceIndex;  // NAV_CELL: "Xem thêm" on the aquarium page
  bool row;         // drawn as a row (select or stepper on "Xem thêm"), not a tile
};

bool isRowDevice(const AquariumDevice &device) { return device.stepper || !device.options.empty(); }

// Parts of a row: the button of a select, the "-" and "+" of a stepper.
Rect rowControls(const Rect &row) {
  const int x = row.x + ROW_LABEL_W;
  return {x, row.y + ROW_INSET, row.x + row.w - ROW_INSET - x, row.h - 2 * ROW_INSET};
}

Rect rowMinus(const Rect &row) {
  const Rect area = rowControls(row);
  return {area.x, area.y, ROW_BUTTON_W, area.h};
}

Rect rowPlus(const Rect &row) {
  const Rect area = rowControls(row);
  return {area.x + area.w - ROW_BUTTON_W, area.y, ROW_BUTTON_W, area.h};
}

struct AquariumLayout {
  Rect title;
  Rect body;
  Rect info;
  Cell buttons[MAX_ANY_BUTTONS];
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
  if (!view.known || view.page == AquariumPage::System) return layout;

  if (view.page == AquariumPage::Control) {
    int tiles[MAX_CONTROL_BUTTONS], rows[MAX_CONTROL_BUTTONS], tileCount = 0, rowCount = 0;
    for (int i = 0; i < (int)view.devices.size() && tileCount + rowCount < MAX_CONTROL_BUTTONS; i++) {
      const AquariumDevice &device = view.devices[i];
      if (!device.control || device.readonly) continue;
      if (isRowDevice(device)) rows[rowCount++] = i;
      else tiles[tileCount++] = i;
    }
    const int tileRows = (tileCount + TILE_COLUMNS - 1) / TILE_COLUMNS;
    const Rect tileArea = {layout.body.x, layout.body.y, layout.body.w, tileRows * TILE_H + (tileRows ? (tileRows - 1) * GAP : 0)};
    for (int i = 0; i < tileCount; i++) {
      Cell &cell = layout.buttons[layout.buttonCount++];
      cell.deviceIndex = tiles[i];
      cell.rect = gridCell(tileArea, TILE_COLUMNS, tileRows, i);
    }
    const int top = tileArea.y + tileArea.h + (tileRows ? GAP : 0);
    const int rowH = rowCount ? min(ROW_MAX_H, (layout.body.y + layout.body.h - top - (rowCount - 1) * GAP) / rowCount) : 0;
    for (int i = 0; i < rowCount; i++) {
      Cell &cell = layout.buttons[layout.buttonCount++];
      cell.deviceIndex = rows[i];
      cell.row = true;
      cell.rect = {layout.body.x, top + i * (rowH + GAP), layout.body.w, rowH};
    }
    return layout;
  }

  layout.info = {layout.body.x, layout.body.y, layout.body.w, INFO_H};
  for (int i = 0; i < (int)view.devices.size(); i++) {
    const AquariumDevice &device = view.devices[i];
    if (device.panel && !device.readonly && layout.buttonCount < MAX_BUTTONS) layout.buttons[layout.buttonCount++].deviceIndex = i;
  }
  // "Xem thêm" always takes the fourth cell, the bottom right, wherever the devices end.
  const Rect rest = {layout.body.x, layout.info.y + INFO_H + GAP, layout.body.w, layout.body.h - INFO_H - GAP};
  for (int i = 0; i < layout.buttonCount; i++) layout.buttons[i].rect = gridCell(rest, BUTTON_COLUMNS, 2, i);
  layout.buttons[layout.buttonCount].deviceIndex = NAV_CELL;
  layout.buttons[layout.buttonCount++].rect = gridCell(rest, BUTTON_COLUMNS, 2, MAX_BUTTONS);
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

const ButtonColors BUTTON_PALETTE[MAX_ANY_BUTTONS] = {
    {lgfx::color565(245, 166, 35), COLOR_BLACK},  // amber: white text would not read on it
    {lgfx::color565(30, 110, 230), COLOR_WHITE},
    {lgfx::color565(20, 150, 80), COLOR_WHITE},
    {lgfx::color565(130, 70, 220), COLOR_WHITE},
    {lgfx::color565(0, 150, 170), COLOR_WHITE},
    {lgfx::color565(200, 60, 120), COLOR_WHITE},
    {lgfx::color565(210, 120, 30), COLOR_WHITE},
    {lgfx::color565(70, 130, 180), COLOR_WHITE},
    {lgfx::color565(160, 160, 40), COLOR_WHITE},
};

const char *pageTitle(AquariumPage page) {
  switch (page) {
    case AquariumPage::Control: return "Xem thêm";
    case AquariumPage::System: return "Hệ thống";
    default: return "Hồ cá";
  }
}

// The right side names the page a touch on the bar opens.
const char *nextPageHint(AquariumPage page) {
  return page == AquariumPage::Main ? "Hệ thống >" : "< Hồ cá";
}

// The house at the left of the title bar leaves the aquarium screens for the clock.
const Rect HOME_BUTTON = {0, 0, 40, TITLE_H};

void drawHomeIcon(LGFX_Sprite &canvas, const Rect &r, uint16_t color) {
  const int cx = r.x + r.w / 2, top = r.y + 5, roofBottom = top + 7, base = r.y + r.h - 5;
  canvas.fillTriangle(cx, top, cx - 10, roofBottom, cx + 10, roofBottom, color);
  canvas.fillRect(cx - 7, roofBottom, 14, base - roofBottom, color);
  canvas.fillRect(cx - 2, base - 6, 4, 6, COLOR_BAR);  // the door
}

void drawTitleBar(LGFX_Sprite &canvas, const Rect &bar, const AquariumView &view) {
  canvas.fillRect(bar.x, bar.y, bar.w, bar.h, COLOR_BAR);
  const int y = bar.y + (bar.h - TEXT_H) / 2;
  drawHomeIcon(canvas, HOME_BUTTON, COLOR_WHITE);
  canvas.drawFastVLine(HOME_BUTTON.x + HOME_BUTTON.w, bar.y + 4, bar.h - 8, COLOR_MUTED);
  putText(canvas, pageTitle(view.page), HOME_BUTTON.x + HOME_BUTTON.w + MARGIN, y, textdatum_t::top_left, COLOR_WHITE);
  if (view.linkWarning.length()) putText(canvas, view.linkWarning.c_str(), SCREEN_W / 2, y, textdatum_t::top_center, COLOR_RED);
  putText(canvas, nextPageHint(view.page), SCREEN_W - MARGIN, y, textdatum_t::top_right, COLOR_MUTED);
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

// Lit (the device's colour) is on, grey is off: no "Bật"/"Tắt" written. A device Home Assistant does not know, or any
// device while the gateway is lost, is dimmed with a small "?" in its corner.
const ButtonColors OFF_COLORS = {COLOR_OFF, COLOR_WHITE};
const ButtonColors DIM_COLORS = {COLOR_DIM, COLOR_DIM_TEXT};

void drawButtonFrame(LGFX_Sprite &canvas, const Rect &rect, const AquariumDevice &device, ButtonColors colors, bool unknown) {
  canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, colors.fill);
  if (device.pending) canvas.drawRoundRect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2, CORNER, COLOR_WHITE);
  if (unknown) putText(canvas, "?", rect.x + rect.w - 6, rect.y + 3, textdatum_t::top_right, COLOR_DIM_TEXT);
}

// A stepper: the name on top, then "-", the value and "+" across the bottom. Lit above zero, grey at zero.
void drawStepperButton(LGFX_Sprite &canvas, const Rect &rect, const AquariumDevice &device, int position, bool offline) {
  char *end;
  const double value = strtod(device.state.c_str(), &end);
  const bool known = !offline && end != device.state.c_str() && *end == '\0';
  const ButtonColors colors = !known ? DIM_COLORS : value > 0 ? BUTTON_PALETTE[position] : OFF_COLORS;
  drawButtonFrame(canvas, rect, device, colors, !known);
  const int middle = rect.y + rect.h / 2, third = rect.w / 3;
  putFitted(canvas, device.name.c_str(), rect.x + rect.w / 2, middle - 11, rect.w - 2 * MARGIN, textdatum_t::middle_center, colors.text);
  canvas.setTextSize(2);
  putText(canvas, "-", rect.x + third / 3 + 4, middle + 11, textdatum_t::middle_center, colors.text);
  putText(canvas, "+", rect.x + rect.w - third / 3 - 4, middle + 11, textdatum_t::middle_center, colors.text);
  canvas.setTextSize(1);
  if (!known) return;
  char text[24];
  snprintf(text, sizeof(text), "%s%s", device.state.c_str(), device.unit.c_str());
  // The value gets everything between "-" and "+" (they are about 24 px from each edge); "°C" is dropped to "°" if
  // "28.5°C" does not fit a three-column button.
  const int valueWidth = rect.w - 2 * 26;
  if (canvas.textWidth(text) > valueWidth && device.unit == "°C") snprintf(text, sizeof(text), "%s°", device.state.c_str());
  putFitted(canvas, text, rect.x + rect.w / 2, middle + 12, valueWidth, textdatum_t::middle_center, colors.text);
}

void drawDeviceButton(LGFX_Sprite &canvas, const Rect &rect, const AquariumDevice &device, int position, bool offline) {
  if (device.stepper) {
    drawStepperButton(canvas, rect, device, position, offline);
    return;
  }
  const DeviceOption *option = nullptr;
  for (const DeviceOption &candidate : device.options) {
    if (candidate.value == device.state) option = &candidate;
  }
  bool unknown = offline;
  ButtonColors colors = DIM_COLORS;
  if (offline) {
  } else if (option || (device.options.empty() && device.state == "on")) {
    colors = BUTTON_PALETTE[position];  // a select has no "off": any known option is lit
  } else if (device.options.empty() && device.state == "off") {
    colors = OFF_COLORS;
  } else {
    unknown = true;  // "unavailable", or a value that is neither on/off nor an option
  }
  drawButtonFrame(canvas, rect, device, colors, unknown);
  const int middle = rect.y + rect.h / 2;
  if (option) {  // a select also shows its current option under the name
    putFitted(canvas, device.name.c_str(), rect.x + rect.w / 2, middle - 10, rect.w - 2 * MARGIN, textdatum_t::middle_center, colors.text);
    putFitted(canvas, option->name.c_str(), rect.x + rect.w / 2, middle + 12, rect.w - 2 * MARGIN, textdatum_t::middle_center, colors.text);
  } else {
    putFitted(canvas, device.name.c_str(), rect.x + rect.w / 2, middle, rect.w - 2 * MARGIN, textdatum_t::middle_center, colors.text);
  }
}

// A select or stepper as a row: name on the left; a select's options as segments (the current one lit, touching one
// picks it); a stepper's "-", value and "+". Unknown: dimmed, with "?" after the name.
void drawDeviceRow(LGFX_Sprite &canvas, const Rect &rect, const AquariumDevice &device, int position, bool offline) {
  char *end;
  const double value = strtod(device.state.c_str(), &end);
  const DeviceOption *current = nullptr;
  for (const DeviceOption &option : device.options) {
    if (option.value == device.state) current = &option;
  }
  const bool known = !offline && (device.stepper ? end != device.state.c_str() && *end == '\0' : current != nullptr);
  canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, known ? COLOR_TILE : COLOR_DIM);
  if (device.pending) canvas.drawRoundRect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2, CORNER, COLOR_WHITE);
  const uint16_t text = known ? COLOR_WHITE : COLOR_DIM_TEXT;
  const int middle = rect.y + rect.h / 2;
  putFitted(canvas, device.name.c_str(), rect.x + MARGIN, middle, ROW_LABEL_W - MARGIN - 4, textdatum_t::middle_left, text);
  const ButtonColors lit = BUTTON_PALETTE[position % MAX_ANY_BUTTONS];
  if (!device.stepper) {
    // One button showing the current option; each touch moves to the next one.
    const Rect button = rowControls(rect);
    canvas.fillRoundRect(button.x, button.y, button.w, button.h, CORNER - 2, known ? lit.fill : COLOR_DIM);
    putFitted(canvas, known ? current->name.c_str() : "?", button.x + button.w / 2, button.y + button.h / 2, button.w - 8,
              textdatum_t::middle_center, known ? lit.text : text);
    return;
  }
  const Rect minus = rowMinus(rect), plus = rowPlus(rect);
  const uint16_t buttonFill = known ? COLOR_OFF : COLOR_DIM;
  canvas.fillRoundRect(minus.x, minus.y, minus.w, minus.h, CORNER - 2, buttonFill);
  canvas.fillRoundRect(plus.x, plus.y, plus.w, plus.h, CORNER - 2, buttonFill);
  canvas.setTextSize(2);
  putText(canvas, "-", minus.x + minus.w / 2, minus.y + minus.h / 2, textdatum_t::middle_center, text);
  putText(canvas, "+", plus.x + plus.w / 2, plus.y + plus.h / 2, textdatum_t::middle_center, text);
  canvas.setTextSize(1);
  char shown[24];
  if (known) snprintf(shown, sizeof(shown), "%s%s", device.state.c_str(), device.unit.c_str());
  else snprintf(shown, sizeof(shown), "?");
  const int left = minus.x + minus.w, right = plus.x;
  putFitted(canvas, shown, (left + right) / 2, middle, right - left - 4, textdatum_t::middle_center, known && value > 0 ? lit.fill : text);
}

void drawNavButton(LGFX_Sprite &canvas, const Rect &rect, const char *label) {
  canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, COLOR_BAR);
  canvas.drawRoundRect(rect.x, rect.y, rect.w, rect.h, CORNER, COLOR_MUTED);
  putFitted(canvas, label, rect.x + rect.w / 2, rect.y + rect.h / 2, rect.w - 2 * MARGIN, textdatum_t::middle_center, COLOR_WHITE);
}

void drawButtons(LGFX_Sprite &canvas, const AquariumLayout &layout, const AquariumView &view) {
  for (int i = 0; i < layout.buttonCount; i++) {
    const Cell &cell = layout.buttons[i];
    if (cell.deviceIndex == NAV_CELL) drawNavButton(canvas, cell.rect, "Xem thêm >");
    else if (cell.row) drawDeviceRow(canvas, cell.rect, view.devices[cell.deviceIndex], i, view.offline);
    else drawDeviceButton(canvas, cell.rect, view.devices[cell.deviceIndex], i, view.offline);
  }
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

void drawConfirmDialog(LGFX_Sprite &canvas, const String &name, bool turnOn) {
  canvas.fillRoundRect(DIALOG.x, DIALOG.y, DIALOG.w, DIALOG.h, CORNER, COLOR_DIALOG);
  canvas.drawRoundRect(DIALOG.x, DIALOG.y, DIALOG.w, DIALOG.h, CORNER, COLOR_MUTED);
  // The question mark must survive, so only the name is cut.
  char fitted[FIT_BYTES], question[FIT_BYTES + 16];
  const char *verb = turnOn ? "Bật" : "Tắt";
  fitText(canvas, name.c_str(), DIALOG.w - 2 * MARGIN - canvas.textWidth("Tắt ?"), fitted, sizeof(fitted));
  snprintf(question, sizeof(question), "%s %s?", verb, fitted);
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
  if (view.page == AquariumPage::System) {
    drawSystemLines(canvas, layout.body, view.systemLines);
  } else if (!view.known) {
    putText(canvas, "Đang tải", layout.body.x + layout.body.w / 2, layout.body.y + layout.body.h / 2, textdatum_t::middle_center, COLOR_MUTED);
  } else if (view.page == AquariumPage::Control) {
    drawButtons(canvas, layout, view);
  } else {
    drawInfoPanel(canvas, layout.info, view);
    drawButtons(canvas, layout, view);
  }
  if (view.notice.length()) putFitted(canvas, view.notice.c_str(), MARGIN, NOTICE_Y, SCREEN_W - 2 * MARGIN, textdatum_t::top_left, COLOR_RED);
  if (view.confirmName.length()) drawConfirmDialog(canvas, view.confirmName, view.confirmTurnOn);
}

AquariumHit aquariumHitTest(const AquariumView &view, int x, int y) {
  if (view.confirmName.length()) {
    if (CONFIRM_BUTTON.contains(x, y)) return {AquariumHitKind::Confirm, -1, 0, 0};
    if (CANCEL_BUTTON.contains(x, y)) return {AquariumHitKind::Cancel, -1, 0, 0};
    return {AquariumHitKind::None, -1, 0, 0};
  }
  const AquariumLayout layout = aquariumLayout(view);
  if (HOME_BUTTON.contains(x, y)) return {AquariumHitKind::Home, -1, 0, 0};
  if (layout.title.contains(x, y)) return {AquariumHitKind::Title, -1, 0, 0};
  for (int i = 0; i < layout.buttonCount; i++) {
    const Rect &rect = layout.buttons[i].rect;
    if (!rect.contains(x, y)) continue;
    const int index = layout.buttons[i].deviceIndex;
    if (index == NAV_CELL) return {AquariumHitKind::More, -1, 0, 0};
    const AquariumDevice &device = view.devices[index];
    if (layout.buttons[i].row) {
      if (device.stepper) {
        const int step = rowMinus(rect).contains(x, y) ? -1 : rowPlus(rect).contains(x, y) ? 1 : 0;
        return {AquariumHitKind::Device, index, step, 0};
      }
      if (rowControls(rect).contains(x, y)) return {AquariumHitKind::Device, index, 0, 0};  // next option
      return {AquariumHitKind::None, -1, 0, 0};  // the name: nothing
    }
    int step = 0;
    if (device.stepper) step = x < rect.x + rect.w / 3 ? -1 : x >= rect.x + rect.w - rect.w / 3 ? 1 : 0;
    return {AquariumHitKind::Device, index, step, 0};
  }
  return {AquariumHitKind::None, -1, 0, 0};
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
