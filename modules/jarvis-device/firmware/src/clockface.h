// Big rounded clock digits in the style of the iPhone's StandBy screen, drawn from strokes rather than a font.
#pragma once
#include <LovyanGFX.hpp>

// Draws HH:MM centred on x, with its top edge at y. Costly, so the picture is kept until the time or colour changes.
void drawRoundClock(LGFX_Sprite &canvas, int centerX, int y, int height, int hour, int minute, uint16_t color);

// The width the clock takes at this height.
int roundClockWidth(int height);
