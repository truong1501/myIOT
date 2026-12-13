// TinyML forecast inputs (include/tinyml_features.h): history, feature order, fallbacks, int8 quantisation.
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "tinyml_features.h"
#include "tinyml_model_data.h"

using namespace tinyml;

static bool near(float a, float b, float eps = 1e-4f) { return fabsf(a - b) < eps; }

int main() {
    float f[kFeatures];
    History h;
    // warm-up: fewer than 31 samples
    for (int i = 0; i < kHistory - 1; ++i) h.push(27.0f + 0.01f * i, 0.5f);
    assert(build_features(h, true, 30.0f, 60.0f, 1.0f, 0.0f, kAquaNnMean, f) == Status::Warmup);
    h.push(27.0f + 0.01f * (kHistory - 1), 1.0f);   // newest: 27.30, fan 100 %
    assert(build_features(h, true, 30.0f, 60.0f, 1.0f, 0.0f, kAquaNnMean, f) == Status::Ok);
    assert(near(f[0], 27.30f));
    for (int i = 0; i < 6; ++i) assert(near(f[1 + i], -0.01f * kLags[i]));   // older = cooler
    assert(near(f[7], 30.0f - 27.30f));
    assert(near(f[8], 0.60f));
    assert(near(f[9], 1.0f));
    assert(near(f[10], (0.5f * 30 + 1.0f) / 31));
    assert(near(f[11], 1.0f) && near(f[12], 0.0f));
    // ring buffer wraps: one more sample shifts every lag
    h.push(27.40f, 0.0f);
    assert(near(h.water(0), 27.40f) && near(h.water(1), 27.30f) && near(h.water(30), 27.01f));
    // no room data or unknown light -> training mean
    assert(build_features(h, false, NAN, NAN, 1.0f, NAN, kAquaNnMean, f) == Status::OkNoRoom);
    assert(near(f[7], kAquaNnMean[7]) && near(f[8], kAquaNnMean[8]) && near(f[12], kAquaNnMean[12]));
    // a missing water reading at a lag blocks the forecast
    History g;
    for (int i = 0; i < kHistory; ++i) g.push(i == 10 ? NAN : 27.0f, 0.0f);
    assert(build_features(g, true, 30.0f, 60.0f, 1.0f, 0.0f, kAquaNnMean, f) == Status::NoWater);
    // quantisation round trip and clamping
    assert(quantize(kAquaNnMean[0], kAquaNnMean[0], kAquaNnStd[0], kAquaNnInScale, kAquaNnInZero) == kAquaNnInZero);
    assert(quantize(1e6f, 0, 1, kAquaNnInScale, kAquaNnInZero) == 127);
    assert(quantize(-1e6f, 0, 1, kAquaNnInScale, kAquaNnInZero) == -128);
    assert(near(dequantize(static_cast<int8_t>(kAquaNnOutZero + 10), kAquaNnOutScale, kAquaNnOutZero), 10 * kAquaNnOutScale));
    // generated header is consistent
    assert(kAquaNnInputs == kFeatures && kAquaNnOutputs == 2 && kAquaNnModelLen > 1000);
    for (int i = 0; i < kFeatures; ++i) assert(kAquaNnStd[i] > 0);
    printf("test_tinyml: all passed\n");
    return 0;
}
