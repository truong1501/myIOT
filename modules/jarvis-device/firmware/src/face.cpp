#include "face.h"

#include <Arduino.h>
#include <math.h>
#include <string.h>

namespace {

// x and w are fractions of the area width, y and h of its height, radius of the eye's shorter side.
// A positive angle pulls the outer end of a lid down, so one table entry reads the same on both eyes.
struct Eye {
  float x, y, w, h, radius, upper, lower, angle, curve;
};

struct Pose {
  Eye left, right;
};

const float kLeftX = 0.28f;
const float kRightX = 0.72f;
const float kTwoPi = 6.283185f;
const int kScanStep = 4;
const int kHaloMargin = 3;
const uint32_t kWakeMs = 1500;
const uint32_t kWakeOpenMs = 600;
const uint32_t kBlinkCloseMs = 60;
const uint32_t kBlinkOpenMs = 120;
const float kBlendTauMs = 130.0f;  // within 95% of the target after about 400 ms, soft enough to read as motion
const uint16_t kBackground = 0x0000;

const Eye kCalm = {0, 0, 0.30f, 0.44f, 0.24f, 0.06f, 0, 0, 0};
const Eye kHappy = {0, -0.03f, 0.32f, 0.40f, 0.45f, 0, 0.68f, 0, 1};
const Eye kSad = {0, 0.07f, 0.29f, 0.36f, 0.22f, 0.34f, 0, 22, 0};
const Eye kSurprised = {0, -0.02f, 0.36f, 0.64f, 0.46f, 0, 0, 0, 0};
const Eye kExcited = {0, 0, 0.34f, 0.54f, 0.30f, 0, 0, 0, 0};
const Eye kSleepy = {0, 0.06f, 0.30f, 0.40f, 0.22f, 0.68f, 0.10f, 0, 0};
const Eye kThinking = {0.05f, -0.12f, 0.25f, 0.34f, 0.26f, 0.10f, 0, 0, 0};
const Eye kCaring = {0, 0.03f, 0.30f, 0.38f, 0.42f, 0.16f, 0.12f, 10, 0};
const Eye kCrying = {0, 0.02f, 0.28f, 0.34f, 0.25f, 0.30f, 0, 24, 0};
const Eye kAngry = {0, 0.03f, 0.30f, 0.40f, 0.16f, 0.38f, 0, -28, 0};
const Eye kShy = {0, 0.08f, 0.25f, 0.26f, 0.45f, 0.10f, 0.15f, 0, 0};
const Eye kProud = {0, -0.06f, 0.31f, 0.36f, 0.30f, 0.30f, 0, -8, 0};
const Eye kBored = {0.05f, 0.05f, 0.30f, 0.38f, 0.18f, 0.50f, 0, 0, 0};
const Eye kScared = {0, -0.02f, 0.24f, 0.58f, 0.35f, 0, 0, 8, 0};
const Eye kDizzy = {0, 0, 0.27f, 0.42f, 0.50f, 0, 0, 0, 0};

// Same order as enum class Expression.
const Pose kPoses[] = {
    {kCalm, kCalm},  // Wake: lids and gaze are overridden by the timeline
    {kCalm, kCalm},
    {{0.01f, -0.02f, 0.33f, 0.50f, 0.24f, 0, 0, 0, 0}, {0.01f, 0.02f, 0.33f, 0.50f, 0.24f, 0, 0, 0, 0}},
    {kThinking, kThinking},
    {kCalm, kCalm},
    {kHappy, kHappy},
    {kSad, kSad},
    {kSurprised, kSurprised},
    {kCalm, kCalm},  // Love: drawn as hearts, the eyes keep tracking so leaving it blends from calm
    {kExcited, kExcited},
    {{0, -0.03f, 0.30f, 0.46f, 0.24f, 0, 0, 0, 0}, {0, 0.05f, 0.19f, 0.22f, 0.26f, 0.25f, 0, -18, 0}},
    {kSleepy, kSleepy},
    {kHappy, {0, 0.02f, 0.28f, 0.028f, 0.5f, 0, 0, 0, 0}},
    {{0.02f, 0.02f, 0.30f, 0.36f, 0.24f, 0.32f, 0, -20, 0}, {0.02f, -0.03f, 0.32f, 0.52f, 0.26f, 0, 0, 0, 0}},
    {{-0.06f, 0.04f, 0.28f, 0.34f, 0.20f, 0.30f, 0, -24, 0}, {-0.06f, 0.04f, 0.28f, 0.34f, 0.20f, 0.30f, 0, -24, 0}},
    {{0.03f, -0.02f, 0.29f, 0.42f, 0.26f, 0.08f, 0, 0, 0}, {0.03f, -0.07f, 0.34f, 0.60f, 0.28f, 0, 0, 0, 0}},
    {kCaring, kCaring},
    {kCrying, kCrying},
    {kAngry, kAngry},
    {kShy, kShy},
    {kProud, kProud},
    {kBored, kBored},
    {kScared, kScared},
    {kDizzy, kDizzy},
    {kHappy, kHappy},
};

// Same order as enum class Expression. 0 means the colour the caller passes in.
const uint32_t kEyeColors[] = {
    0,         0,        0,        0xAA8CFF, 0,        0xFFD75A, 0x6496FF, 0xFFFFC8, 0xFF5A8C, 0xFFA03C,
    0xBEDC6E, 0x6478B4, 0x78F0DC, 0xFFAAE6, 0xFF785A, 0xFFC850, 0xFF96AA, 0x5AA0FF, 0xFF3C32, 0xFF8CBE,
    0xFFD23C, 0x8296AA, 0xBEA0FF, 0x8CE65A, 0xFFDC5A,
};

struct Colors {
  uint16_t main, dim, halfGlow, faintGlow;
};

struct State {
  Expression expression = Expression::Calm;
  bool started = false;
  bool wakePending = false;
  uint32_t wakeStart = 0;
  uint32_t lastMs = 0;
  Pose current = {kCalm, kCalm};
  float red = -1, green = 0, blue = 0;  // the blended eye colour; negative until the first draw

  bool blinking = false;
  uint32_t blinkStart = 0;
  uint32_t nextBlink = 0;

  bool gazing = false;
  float gazeX = 0, gazeY = 0;
  uint32_t gazeEnd = 0;
  uint32_t nextGaze = 0;
};

State state;

bool reached(uint32_t now, uint32_t when) { return (int32_t)(now - when) >= 0; }

float clamp01(float v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }

float smooth(float t) {
  t = clamp01(t);
  return t * t * (3 - 2 * t);
}

float mix(float a, float b, float t) { return a + (b - a) * t; }

// Taking the modulus first keeps phases exact: a float of raw millis loses resolution after a few hours.
float wave(uint32_t now, uint32_t periodMs) { return sinf(kTwoPi * (float)(now % periodMs) / (float)periodMs); }

float randomRange(float low, float high) { return low + (high - low) * (float)random(0, 1001) / 1000.0f; }

uint32_t randomMs(uint32_t low, uint32_t high) { return (uint32_t)random((long)low, (long)high + 1); }

void offsetEyes(Pose &pose, float dx, float dy) {
  pose.left.x += dx;
  pose.right.x += dx;
  pose.left.y += dy;
  pose.right.y += dy;
}

void setClosure(Eye &eye, float closed) {
  eye.upper = mix(eye.upper, 0.5f, closed);
  eye.lower = mix(eye.lower, 0.5f, closed);
}

float wakeLook(uint32_t t) {
  if (t < kWakeOpenMs) return 0;
  if (t < 850) return -smooth((t - kWakeOpenMs) / 250.0f);
  if (t < 950) return -1;
  if (t < 1250) return mix(-1, 1, smooth((t - 950) / 300.0f));
  return 1 - smooth((t - 1250) / 250.0f);
}

Pose targetPose(float level, uint32_t now) {
  Pose pose = kPoses[(int)state.expression];
  switch (state.expression) {
    case Expression::Wake: {
      uint32_t t = now - state.wakeStart;
      if (t < kWakeMs) {
        float closed = 1 - smooth((float)t / kWakeOpenMs);
        setClosure(pose.left, closed);
        setClosure(pose.right, closed);
        offsetEyes(pose, wakeLook(t) * 0.07f, 0);
      }
      break;
    }
    case Expression::Thinking:
      offsetEyes(pose, wave(now, 4400) * 0.012f, wave(now, 6600) * 0.012f);
      break;
    case Expression::Talking:
      offsetEyes(pose, 0, -level * 0.035f);
      pose.left.h += level * 0.06f;
      pose.right.h += level * 0.06f;
      break;
    case Expression::Excited:
      offsetEyes(pose, 0, -fabsf(wave(now, 700)) * 0.025f);
      break;
    case Expression::Curious:
      offsetEyes(pose, wave(now, 2600) * 0.015f, wave(now, 1300) * 0.012f);
      break;
    case Expression::Angry:
      offsetEyes(pose, wave(now, 220) * 0.006f, 0);
      break;
    case Expression::Scared:
      offsetEyes(pose, wave(now, 130) * 0.010f, wave(now, 170) * 0.006f);
      break;
    case Expression::Laughing:
      offsetEyes(pose, 0, -fabsf(wave(now, 360)) * 0.05f);
      break;
    case Expression::Dizzy: {
      // The two eyes circle out of step, which is what reads as dizzy.
      const float a = kTwoPi * (float)(now % 1400) / 1400;
      pose.left.x += cosf(a) * 0.035f;
      pose.left.y += sinf(a) * 0.05f;
      pose.right.x -= cosf(a) * 0.035f;
      pose.right.y -= sinf(a) * 0.05f;
      break;
    }
    case Expression::Sleepy: {
      float droop = wave(now, 5600) * 0.06f;
      pose.left.upper += droop;
      pose.right.upper += droop;
      break;
    }
    default:
      break;
  }
  offsetEyes(pose, state.gazeX, state.gazeY);
  return pose;
}

void blendEye(Eye &current, const Eye &target, float k) {
  current.x += (target.x - current.x) * k;
  current.y += (target.y - current.y) * k;
  current.w += (target.w - current.w) * k;
  current.h += (target.h - current.h) * k;
  current.radius += (target.radius - current.radius) * k;
  current.upper += (target.upper - current.upper) * k;
  current.lower += (target.lower - current.lower) * k;
  current.angle += (target.angle - current.angle) * k;
  current.curve += (target.curve - current.curve) * k;
}

void updateGaze(uint32_t now) {
  bool idle = state.expression == Expression::Calm || state.expression == Expression::Listening;
  if (!idle) {
    state.gazing = false;
    state.gazeX = state.gazeY = 0;
    state.nextGaze = now + randomMs(2000, 6000);
  } else if (state.gazing) {
    if (reached(now, state.gazeEnd)) {
      state.gazing = false;
      state.gazeX = state.gazeY = 0;
      state.nextGaze = now + randomMs(3000, 8000);
    }
  } else if (reached(now, state.nextGaze)) {
    state.gazing = true;
    state.gazeX = randomRange(-0.05f, 0.05f);
    state.gazeY = randomRange(-0.04f, 0.04f);
    state.gazeEnd = now + randomMs(1000, 3000);
  }
}

float updateBlink(uint32_t now, uint32_t dt) {
  bool wakePlaying = state.expression == Expression::Wake && now - state.wakeStart < kWakeMs;
  if (wakePlaying) {
    state.blinking = false;
    state.nextBlink = now + randomMs(2500, 6000);
    return 0;
  }
  if (!state.blinking && reached(now, state.nextBlink)) {
    state.blinking = true;
    // At 8 frames a second a blink spans one or two frames. Starting it in the past makes the first of them
    // land on the closed moment, otherwise the blink can show as a barely visible twitch.
    state.blinkStart = now - (dt < kBlinkCloseMs ? dt : kBlinkCloseMs);
  }
  if (!state.blinking) return 0;
  uint32_t t = now - state.blinkStart;
  if (t < kBlinkCloseMs) return (float)t / kBlinkCloseMs;
  if (t < kBlinkCloseMs + kBlinkOpenMs) return 1 - (float)(t - kBlinkCloseMs) / kBlinkOpenMs;
  state.blinking = false;
  state.nextBlink = now + randomMs(2500, 6000);
  return 0;
}

void coverQuad(LGFX_Sprite &canvas, int x0, int y0, int x1, int y1, int edgeY) {
  canvas.fillTriangle(x0, y0, x1, y1, x1, edgeY, kBackground);
  canvas.fillTriangle(x0, y0, x1, edgeY, x0, edgeY, kBackground);
}

void scanlineEye(LGFX_Sprite &canvas, int x, int y, int w, int h, int r, uint16_t dim) {
  // Rows are aligned to the screen, not the eye, so the lines stay still while the eye moves.
  for (int row = (y + kScanStep - 1) & ~(kScanStep - 1); row < y + h; row += kScanStep) {
    int d = 0;
    if (row < y + r) d = y + r - row;
    else if (row > y + h - 1 - r) d = row - (y + h - 1 - r);
    int inset = 0;
    if (d > 0) {
      float rest = (float)(r * r - d * d);
      inset = r - (int)sqrtf(rest > 0 ? rest : 0);
    }
    if (w - 2 * inset > 0) canvas.drawFastHLine(x + inset, row, w - 2 * inset, dim);
  }
}

void drawEye(LGFX_Sprite &canvas, const Eye &eye, float baseX, int areaX, int areaY, int areaW, int areaH, bool isLeft,
             float blink, const Colors &colors) {
  float upper = clamp01(eye.upper);
  float lower = clamp01(eye.lower);
  if (upper + lower >= 0.985f) return;

  int w = (int)lroundf(eye.w * areaW);
  int h = (int)lroundf(eye.h * areaH * (1 - 0.95f * blink));
  if (w < 3) w = 3;
  if (h < 3) h = 3;
  int x = areaX + (int)lroundf((baseX + eye.x) * areaW) - w / 2;
  int y = areaY + (int)lroundf((0.5f + eye.y) * areaH) - h / 2;
  int shorter = w < h ? w : h;
  int r = (int)lroundf(clamp01(eye.radius) * shorter);
  if (r > shorter / 2) r = shorter / 2;

  canvas.drawRoundRect(x - 2, y - 2, w + 4, h + 4, r + 2, colors.faintGlow);
  canvas.drawRoundRect(x - 1, y - 1, w + 2, h + 2, r + 1, colors.halfGlow);
  canvas.fillRoundRect(x, y, w, h, r, colors.main);
  scanlineEye(canvas, x, y, w, h, r, colors.dim);

  int coverL = x - kHaloMargin;
  int coverR = x + w - 1 + kHaloMargin;
  float centerX = x + w * 0.5f;
  float halfCover = (coverR - coverL) * 0.5f;
  float slope = tanf(eye.angle * 0.0174533f) * (isLeft ? -1.0f : 1.0f);

  if (upper > 0.001f) {
    // The tilt fades in with the lid so a nearly open lid cannot slice a corner off the eye.
    float s = slope * clamp01(upper * 4) * halfCover;
    float lineY = y + upper * h;
    coverQuad(canvas, coverL, (int)lroundf(lineY - s), coverR, (int)lroundf(lineY + s), y - kHaloMargin);
  }

  if (lower > 0.001f) {
    float lineY = y + h - lower * h;
    int bottom = y + h - 1 + kHaloMargin;
    int ry = (int)lroundf(clamp01(eye.curve) * h * 0.6f);
    if (ry > 0) {
      int rx = (int)lroundf(w * 0.58f);
      int ellipseY = (int)lroundf(lineY) + ry;
      canvas.fillEllipse((int)lroundf(centerX), ellipseY, rx, ry, kBackground);
      if (ellipseY <= bottom) canvas.fillRect(coverL, ellipseY, coverR - coverL + 1, bottom - ellipseY + 1, kBackground);
    } else {
      float s = slope * clamp01(lower * 4) * halfCover;
      coverQuad(canvas, coverL, (int)lroundf(lineY - s), coverR, (int)lroundf(lineY + s), bottom);
    }
  }
}

// Heart geometry in multiples of the lobe radius, with the origin between the lobes.
const float kLobeX = 0.95f;
const float kLobeY = -0.4f;
const float kBaseX = 1.73f;
const float kBaseY = 0.22f;
const float kTipY = 2.1f;

void fillHeart(LGFX_Sprite &canvas, int cx, int cy, float r, uint16_t color) {
  int lobeX = (int)lroundf(kLobeX * r);
  int lobeY = cy + (int)lroundf(kLobeY * r);
  int baseX = (int)lroundf(kBaseX * r);
  int baseY = cy + (int)lroundf(kBaseY * r);
  int radius = (int)lroundf(r);
  canvas.fillCircle(cx - lobeX, lobeY, radius, color);
  canvas.fillCircle(cx + lobeX, lobeY, radius, color);
  canvas.fillRect(cx - lobeX, lobeY, lobeX * 2 + 1, baseY - lobeY + 1, color);
  canvas.fillTriangle(cx - baseX, baseY, cx + baseX, baseY, cx, cy + (int)lroundf(kTipY * r), color);
}

void scanlineHeart(LGFX_Sprite &canvas, int cx, int cy, float r, uint16_t dim) {
  int top = cy + (int)lroundf((kLobeY - 1) * r);
  int bottom = cy + (int)lroundf(kTipY * r);
  for (int row = (top + kScanStep - 1) & ~(kScanStep - 1); row <= bottom; row += kScanStep) {
    float rel = (row - cy) / r;
    float outer = 0, inner = 0;
    float dy = rel - kLobeY;
    if (fabsf(dy) < 1) {
      float dx = sqrtf(1 - dy * dy);
      outer = kLobeX + dx;
      inner = kLobeX - dx;
    }
    if (rel >= kLobeY) inner = 0;
    if (rel >= kBaseY) {
      float side = kBaseX * (kTipY - rel) / (kTipY - kBaseY);
      if (side > outer) outer = side;
    }
    int out = (int)(outer * r);
    int in = (int)(inner * r);
    if (out <= 0) continue;
    if (in > 0) {
      canvas.drawFastHLine(cx - out, row, out - in, dim);
      canvas.drawFastHLine(cx + in, row, out - in, dim);
    } else {
      canvas.drawFastHLine(cx - out, row, out * 2 + 1, dim);
    }
  }
}

void drawHeart(LGFX_Sprite &canvas, int cx, int cy, float r, const Colors &colors) {
  fillHeart(canvas, cx, cy, r + 2, colors.faintGlow);
  fillHeart(canvas, cx, cy, r, colors.main);
  scanlineHeart(canvas, cx, cy, r, colors.dim);
}

void drawStar(LGFX_Sprite &canvas, int x, int y, int size, uint16_t color) {
  canvas.drawFastHLine(x - size, y, size * 2 + 1, color);
  canvas.drawFastVLine(x, y - size, size * 2 + 1, color);
  int d = size / 2;
  canvas.drawLine(x - d, y - d, x + d, y + d, color);
  canvas.drawLine(x - d, y + d, x + d, y - d, color);
}

void drawZ(LGFX_Sprite &canvas, int x, int y, int size, uint16_t color) {
  canvas.drawFastHLine(x, y, size + 1, color);
  canvas.drawLine(x + size, y, x, y + size, color);
  canvas.drawFastHLine(x, y + size, size + 1, color);
}

void drawSleepyZs(LGFX_Sprite &canvas, int x, int y, int width, int height, const Colors &colors, uint32_t now) {
  const uint32_t period = 2400;
  int shorter = width < height ? width : height;
  for (int i = 0; i < 2; i++) {
    float t = (float)((now + i * period / 2) % period) / period;
    int size = (int)(shorter * (0.02f + 0.03f * t));
    int zx = x + (int)((kRightX + 0.10f + 0.05f * t) * width);
    int zy = y + (int)(mix(0.45f, 0.10f, t) * height);
    drawZ(canvas, zx, zy, size, t < 0.6f ? colors.main : colors.halfGlow);
  }
}

void drawSparkles(LGFX_Sprite &canvas, const Pose &pose, int x, int y, int width, int height, const Colors &colors,
                  uint32_t now) {
  int shorter = width < height ? width : height;
  float big = shorter * 0.035f;
  int leftSize = (int)(big * (0.65f + 0.35f * wave(now, 600)));
  int rightSize = (int)(big * (0.65f - 0.35f * wave(now, 600)));
  int leftX = x + (int)((kLeftX + pose.left.x - pose.left.w * 0.5f - 0.03f) * width);
  int rightX = x + (int)((kRightX + pose.right.x + pose.right.w * 0.5f + 0.03f) * width);
  int leftY = y + (int)((0.5f + pose.left.y - pose.left.h * 0.5f) * height);
  int rightY = y + (int)((0.5f + pose.right.y - pose.right.h * 0.5f) * height);
  drawStar(canvas, leftX, leftY, leftSize, colors.main);
  drawStar(canvas, rightX, rightY, rightSize, colors.main);
}

void drawTears(LGFX_Sprite &canvas, const Pose &pose, int x, int y, int width, int height, uint32_t now) {
  const uint16_t tear = lgfx::color565(130, 200, 255);
  const uint32_t period = 1100;
  const float eyeXs[] = {kLeftX + pose.left.x, kRightX + pose.right.x};
  for (int i = 0; i < 2; i++) {
    const float t = (float)((now + i * period / 2) % period) / period;
    const int tearX = x + (int)(eyeXs[i] * width);
    const int tearY = y + (int)(mix(0.70f, 0.98f, t) * height);
    canvas.fillCircle(tearX, tearY, 4, tear);
    canvas.fillTriangle(tearX - 4, tearY - 1, tearX + 4, tearY - 1, tearX, tearY - 9, tear);
  }
}

void drawBlush(LGFX_Sprite &canvas, const Pose &pose, int x, int y, int width, int height) {
  const uint16_t blush = lgfx::color565(170, 50, 90);
  const int cheekY = y + (int)((0.5f + pose.left.y + pose.left.h * 0.5f + 0.09f) * height);
  canvas.fillEllipse(x + (int)((kLeftX - 0.03f) * width), cheekY, width / 14, height / 22, blush);
  canvas.fillEllipse(x + (int)((kRightX + 0.03f) * width), cheekY, width / 14, height / 22, blush);
}

void drawDizzyStars(LGFX_Sprite &canvas, int x, int y, int width, int height, const Colors &colors, uint32_t now) {
  const float a = kTwoPi * (float)(now % 1800) / 1800;
  for (int i = 0; i < 3; i++) {
    const float at = a + i * kTwoPi / 3;
    const int starX = x + width / 2 + (int)(cosf(at) * width * 0.11f);
    const int starY = y + (int)(0.12f * height) + (int)(sinf(at) * height * 0.05f);
    drawStar(canvas, starX, starY, 4, colors.main);
  }
}

void updateColor(uint16_t fallback, float k) {
  const uint32_t wanted = kEyeColors[(int)state.expression];
  const float r = wanted ? (wanted >> 16) & 0xFF : ((fallback >> 11) & 0x1F) * 255.0f / 31;
  const float g = wanted ? (wanted >> 8) & 0xFF : ((fallback >> 5) & 0x3F) * 255.0f / 63;
  const float b = wanted ? wanted & 0xFF : (fallback & 0x1F) * 255.0f / 31;
  if (state.red < 0) {
    state.red = r;
    state.green = g;
    state.blue = b;
  }
  state.red += (r - state.red) * k;
  state.green += (g - state.green) * k;
  state.blue += (b - state.blue) * k;
}

}  // namespace

void faceSetExpression(Expression expression) {
  if (expression == state.expression) return;
  state.expression = expression;
  // No clock here: Wake's timeline starts on the first draw that sees it.
  state.wakePending = expression == Expression::Wake;
}

void faceDraw(LGFX_Sprite &canvas, int x, int y, int width, int height, uint16_t color, float level, uint32_t nowMs) {
  if (width <= 0 || height <= 0) return;
  level = clamp01(level);

  uint32_t dt = state.started ? nowMs - state.lastMs : 0;
  state.lastMs = nowMs;

  if (!state.started) {
    state.started = true;
    state.current = targetPose(level, nowMs);
    state.nextBlink = nowMs + randomMs(2500, 6000);
    state.nextGaze = nowMs + randomMs(3000, 8000);
  }

  if (state.wakePending) {
    // Snap rather than blend: Wake must begin with the eyes shut, whatever was on screen.
    state.wakePending = false;
    state.wakeStart = nowMs;
    state.gazing = false;
    state.gazeX = state.gazeY = 0;
    state.current = targetPose(level, nowMs);
  }

  updateGaze(nowMs);
  float blink = updateBlink(nowMs, dt);

  Pose target = targetPose(level, nowMs);
  float k = 1 - expf(-(float)dt / kBlendTauMs);
  blendEye(state.current.left, target.left, k);
  blendEye(state.current.right, target.right, k);

  updateColor(color, k);
  const uint16_t eyeColor = lgfx::color565((uint8_t)state.red, (uint8_t)state.green, (uint8_t)state.blue);
  Colors colors;
  colors.main = eyeColor;
  colors.dim = ((eyeColor >> 1) & 0x7BEF) + ((eyeColor >> 2) & 0x39E7);
  colors.halfGlow = (eyeColor >> 1) & 0x7BEF;
  colors.faintGlow = (eyeColor >> 2) & 0x39E7;

  // Lid covers overhang the eyes; the clip keeps them off whatever the caller drew around this area.
  int32_t clipX, clipY, clipW, clipH;
  canvas.getClipRect(&clipX, &clipY, &clipW, &clipH);
  canvas.setClipRect(x, y, width, height);

  if (state.expression == Expression::Love) {
    float limitW = width * 0.097f;
    float limitH = height * 0.13f;
    float r = (limitW < limitH ? limitW : limitH) * (1 + 0.07f * wave(nowMs, 1100));
    int cy = y + height / 2 - (int)(0.35f * r);
    drawHeart(canvas, x + (int)(kLeftX * width), cy, r, colors);
    drawHeart(canvas, x + (int)(kRightX * width), cy, r, colors);
  } else {
    drawEye(canvas, state.current.left, kLeftX, x, y, width, height, true, blink, colors);
    drawEye(canvas, state.current.right, kRightX, x, y, width, height, false, blink, colors);
    if (state.expression == Expression::Excited) drawSparkles(canvas, state.current, x, y, width, height, colors, nowMs);
    if (state.expression == Expression::Sleepy) drawSleepyZs(canvas, x, y, width, height, colors, nowMs);
    if (state.expression == Expression::Crying) drawTears(canvas, state.current, x, y, width, height, nowMs);
    if (state.expression == Expression::Shy) drawBlush(canvas, state.current, x, y, width, height);
    if (state.expression == Expression::Dizzy) drawDizzyStars(canvas, x, y, width, height, colors, nowMs);
  }

  canvas.setClipRect(clipX, clipY, clipW, clipH);
}

bool faceExpressionFromName(const char *name, Expression &expression) {
  static const struct {
    const char *name;
    Expression value;
  } kNames[] = {
      {"wake", Expression::Wake},           {"calm", Expression::Calm},
      {"listening", Expression::Listening}, {"thinking", Expression::Thinking},
      {"talking", Expression::Talking},     {"happy", Expression::Happy},
      {"sad", Expression::Sad},             {"surprised", Expression::Surprised},
      {"love", Expression::Love},           {"excited", Expression::Excited},
      {"confused", Expression::Confused},   {"sleepy", Expression::Sleepy},
      {"wink", Expression::Wink},           {"playful", Expression::Playful},
      {"pout", Expression::Pout},           {"curious", Expression::Curious},
      {"caring", Expression::Caring},       {"crying", Expression::Crying},
      {"angry", Expression::Angry},         {"shy", Expression::Shy},
      {"proud", Expression::Proud},         {"bored", Expression::Bored},
      {"scared", Expression::Scared},       {"dizzy", Expression::Dizzy},
      {"laughing", Expression::Laughing},
  };
  if (name == nullptr) return false;
  for (const auto &entry : kNames) {
    if (strcmp(name, entry.name) == 0) {
      expression = entry.value;
      return true;
    }
  }
  return false;
}
