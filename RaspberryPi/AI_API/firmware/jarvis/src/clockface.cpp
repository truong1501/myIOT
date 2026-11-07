#include "clockface.h"

#include <Arduino.h>
#include <math.h>
#include <string.h>

namespace {

// Stroke centres in a box 70 wide and 100 tall. kind 0 is a line (a,b)-(c,d); kind 1 is an arc, centre (a,b),
// radii (c,d), from angle e to f in degrees.
struct Stroke {
  uint8_t digit;
  uint8_t kind;
  int16_t a, b, c, d, e, f;
};

const Stroke STROKES[] = {
    {0, 1, 35, 50, 25, 40, 0, 360},
    {1, 0, 44, 10, 44, 90}, {1, 0, 44, 10, 22, 27},
    {2, 1, 35, 33, 24, 23, 185, 395}, {2, 0, 55, 46, 12, 90}, {2, 0, 12, 90, 58, 90},
    {3, 1, 33, 30, 23, 20, 205, 450}, {3, 1, 33, 68, 25, 22, 270, 520},
    {4, 0, 48, 10, 12, 64}, {4, 0, 12, 64, 60, 64}, {4, 0, 48, 10, 48, 90},
    {5, 0, 55, 10, 21, 10}, {5, 0, 21, 10, 17, 46}, {5, 1, 33, 64, 25, 26, 232, 505},
    {6, 1, 35, 66, 24, 24, 0, 360}, {6, 0, 48, 10, 15, 58},
    {7, 0, 12, 10, 58, 10}, {7, 0, 58, 10, 26, 90},
    {8, 1, 35, 29, 20, 19, 0, 360}, {8, 1, 35, 68, 24, 22, 0, 360},
    {9, 1, 35, 34, 24, 24, 0, 360}, {9, 0, 55, 47, 22, 90},
};

const float STROKE_RADIUS = 9.5f;
const float COLON_RADIUS = 7;
const float DIGIT_W = 0.70f;  // of the height
const float STEP_NEAR = 1.04f, STEP_MIDDLE = 1.26f;  // of a digit's width; the middle gap holds the colon
const int SUPERSAMPLE = 2;  // for smooth edges
const int MAX_HEIGHT = 130, MAX_WIDTH = 320;

// Shared while drawing a picture, so the pixel loops need no long parameter lists.
uint8_t *bits = nullptr;
int bufferW = 0, bufferH = 0;

void stamp(float px, float py, float radius) {
  const int top = max(0, (int)(py - radius)), bottom = min(bufferH - 1, (int)(py + radius));
  for (int y = top; y <= bottom; y++) {
    const float rest = radius * radius - (y - py) * (y - py);
    if (rest < 0) continue;
    const float half = sqrtf(rest);
    const int left = max(0, (int)(px - half)), right = min(bufferW - 1, (int)(px + half));
    if (right >= left) memset(bits + y * bufferW + left, 1, right - left + 1);
  }
}

void drawStroke(const Stroke &s, float left, float scale) {
  const float radius = STROKE_RADIUS * scale;
  // One stamp per device pixel of travel is smooth enough for a shape this thick.
  if (s.kind == 0) {
    const float length = hypotf(s.c - s.a, s.d - s.b);
    const int steps = max(2, (int)(length * scale / SUPERSAMPLE));
    for (int i = 0; i <= steps; i++) {
      const float t = (float)i / steps;
      stamp(left + (s.a + (s.c - s.a) * t) * scale, (s.b + (s.d - s.b) * t) * scale, radius);
    }
  } else {
    const int steps = max(8, (int)(fabsf(s.f - s.e) * 0.0175f * max(s.c, s.d) * scale / SUPERSAMPLE));
    for (int i = 0; i <= steps; i++) {
      const float angle = (s.e + (s.f - s.e) * (float)i / steps) * 0.0174533f;
      stamp(left + (s.a + s.c * cosf(angle)) * scale, (s.b + s.d * sinf(angle)) * scale, radius);
    }
  }
}

LGFX_Sprite cache;
int cachedHeight = 0, cachedHour = -1, cachedMinute = -1;
uint16_t cachedColor = 0;

void renderPicture(int height, int hour, int minute, uint16_t color) {
  const int width = roundClockWidth(height);
  if (!bits) bits = (uint8_t *)ps_malloc(MAX_WIDTH * SUPERSAMPLE * MAX_HEIGHT * SUPERSAMPLE);
  if (!bits) return;
  bufferW = width * SUPERSAMPLE;
  bufferH = height * SUPERSAMPLE;
  memset(bits, 0, bufferW * bufferH);

  const float scale = height * SUPERSAMPLE / 100.0f;
  const float digitW = height * DIGIT_W * SUPERSAMPLE;
  const float lefts[] = {0, STEP_NEAR * digitW, (STEP_NEAR + STEP_MIDDLE) * digitW, (2 * STEP_NEAR + STEP_MIDDLE) * digitW};
  const int digits[] = {hour / 10, hour % 10, minute / 10, minute % 10};
  for (int i = 0; i < 4; i++) {
    for (const Stroke &s : STROKES) {
      if (s.digit == digits[i]) drawStroke(s, lefts[i], scale);
    }
  }
  const float colonX = (lefts[1] + digitW + lefts[2]) / 2;
  stamp(colonX, 35 * scale, COLON_RADIUS * scale);
  stamp(colonX, 65 * scale, COLON_RADIUS * scale);

  const int red = ((color >> 11) & 0x1F) * 255 / 31, green = ((color >> 5) & 0x3F) * 255 / 63, blue = (color & 0x1F) * 255 / 31;
  if (cache.width() != width || cache.height() != height) {
    cache.deleteSprite();
    cache.setPsram(true);
    cache.setColorDepth(16);
    if (!cache.createSprite(width, height)) return;
  }
  for (int y = 0; y < height; y++) {
    for (int x = 0; x < width; x++) {
      int covered = 0;
      for (int j = 0; j < SUPERSAMPLE; j++) {
        const uint8_t *row = bits + (y * SUPERSAMPLE + j) * bufferW + x * SUPERSAMPLE;
        for (int i = 0; i < SUPERSAMPLE; i++) covered += row[i];
      }
      const int samples = SUPERSAMPLE * SUPERSAMPLE;
      cache.drawPixel(x, y, lgfx::color565(red * covered / samples, green * covered / samples, blue * covered / samples));
    }
  }
  cachedHeight = height;
  cachedHour = hour;
  cachedMinute = minute;
  cachedColor = color;
}

}  // namespace

int roundClockWidth(int height) { return (int)(height * DIGIT_W * (2 * STEP_NEAR + STEP_MIDDLE + 1)) + 2; }

void drawRoundClock(LGFX_Sprite &canvas, int centerX, int y, int height, int hour, int minute, uint16_t color) {
  height = min(height, MAX_HEIGHT);
  if (height != cachedHeight || hour != cachedHour || minute != cachedMinute || color != cachedColor) {
    renderPicture(height, hour, minute, color);
  }
  if (cache.width()) cache.pushSprite(&canvas, centerX - cache.width() / 2, y);
}
