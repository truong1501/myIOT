// Robot face in the style of Anki's Vector: two glowing rounded eyes, no mouth, shapes blending into each other.
#pragma once
#include <LovyanGFX.hpp>

enum class Expression {
  Wake,  // opens from closed and looks around; plays once when it becomes current
  Calm,
  Listening,
  Thinking,
  Talking,  // `level` makes the eyes bounce with the voice
  Happy,
  Sad,
  Surprised,
  Love,
  Excited,
  Confused,
  Sleepy,
  Wink,
  Playful,  // one eye narrowed under a tilted lid, the other wide: a cheeky look
  Pout,     // narrowed eyes with lids slanting to the middle, looking away: sulking for fun
  Curious,  // one eye raised and bigger, head bobbing
  Caring,   // soft, slightly closed eyes in a warm colour
  Crying,   // sad eyes with falling tears
  Angry,    // lids slanting hard to the middle, trembling
  Shy,      // small eyes looking down, blushing cheeks
  Proud,    // eyes lifted under level lids
  Bored,    // half closed, looking aside
  Scared,   // tall narrow eyes, shaking
  Dizzy,    // eyes circling, stars around them
  Laughing, // happy curves bouncing fast
};

// Blends from the current shape to this one. Calling it again with the same value changes nothing.
void faceSetExpression(Expression expression);

// Draws into the area of `canvas` without clearing it. `level` is the speaker loudness from 0 to 1.
// Each expression has its own eye colour, blended like the shape; `color` is for those without one.
void faceDraw(LGFX_Sprite &canvas, int x, int y, int width, int height, uint16_t color, float level, uint32_t nowMs);

// The lowercase names used by the gateway's emotion event and the serial "face" command. False if unknown.
bool faceExpressionFromName(const char *name, Expression &expression);
