#!/usr/bin/env python3
"""TinyML for the AquaNode (ESP32-S3): a small MLP that predicts the water temperature +30/+60 min ahead.
Trained on the Mac (TensorFlow is too heavy for the Pi), exported as int8 TFLite + C header for TFLite Micro.

Inputs come from the Pi:
    scp myraspberry@myraspberry:hub/aqua-ai/data/dataset_1min.csv data/
    scp myraspberry@myraspberry:hub/aqua-ai/data/model.json data/
Run:
    .venv/bin/python train_tinyml.py            # real data + grey-box digital-twin augmentation
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from aqua_ai import model as greybox  # noqa: E402  (same simulator as the Pi)

LOCAL_TZ = "Asia/Ho_Chi_Minh"
LAGS = [5, 10, 15, 20, 25, 30]          # minutes back for the water-temperature history
HORIZONS = [30, 60]
FEATURES = ["T"] + [f"dT_{k}" for k in LAGS] + ["room_minus_T", "rh", "u", "u_mean30", "heater", "light"]
SEED = 7
L2 = float(__import__("os").environ.get("L2", "1e-3"))


def make_samples(T, Troom, rh, u, heater, light, ok):
    """Arrays per minute -> (X, Y, index of t). A sample needs every minute from t-30 to t+60 usable."""
    n = len(T)
    run = np.zeros(n, dtype=int)
    c = 0
    for i, v in enumerate(ok):
        c = c + 1 if v else 0
        run[i] = c
    back, ahead = max(LAGS), max(HORIZONS)
    t = np.arange(back, n - ahead)
    t = t[run[t + ahead] >= back + ahead + 1]
    X = np.column_stack(
        [T[t]] + [T[t - k] - T[t] for k in LAGS]
        + [Troom[t] - T[t], rh[t], u[t], np.array([u[i - 30:i + 1].mean() for i in t]), heater[t], light[t]])
    Y = np.column_stack([T[t + h] - T[t] for h in HORIZONS])
    return X.astype(np.float32), Y.astype(np.float32), t


def real_samples(csv: Path):
    df = pd.read_csv(csv, index_col=0, parse_dates=True)
    df[["heater", "light"]] = df[["heater", "light"]].ffill().bfill().fillna(0)
    ok = df[["T", "Troom", "rh", "u"]].notna().all(axis=1).to_numpy()
    cols = [df[c].to_numpy(dtype=float) for c in ["T", "Troom", "rh", "u", "heater", "light"]]
    X, Y, t = make_samples(*cols, ok)
    day = df.index[t].tz_convert(LOCAL_TZ).normalize()
    return X, Y, day, df.iloc[t]


def synthetic_samples(params: dict, n_runs: int, rng: np.random.Generator, minutes: int = 6 * 60):
    """Digital twin: random but plausible room weather, fan and lamp schedules through the fitted grey-box."""
    Xs, Ys = [], []
    for _ in range(n_runs):
        H = minutes
        room = np.clip(rng.uniform(24, 33) + np.cumsum(rng.normal(0, 0.03, H)), 22, 35)
        ac = np.zeros(H)
        if rng.random() < 0.3:                        # air conditioner switching on: fast room drop
            k = rng.integers(0, H)
            room[k:] -= np.minimum(np.arange(H - k) * 0.08, rng.uniform(3, 6))
            ac[k:] = 1.0
        rh = np.clip(rng.uniform(0.45, 0.7) + np.cumsum(rng.normal(0, 0.002, H)), 0.3, 0.9)
        u = np.zeros(H)
        k = 0
        while k < H:                                  # fan holds a level for 10-90 min
            d = rng.integers(10, 90)
            u[k:k + d] = 0.0 if rng.random() < 0.4 else rng.uniform(0.45, 1.0)
            k += d
        light = np.zeros(H)
        if rng.random() < 0.5:
            a = rng.integers(0, H)
            light[a:a + rng.integers(60, 400)] = 1.0
        heater = np.ones(H) if rng.random() < 0.9 else np.zeros(H)
        # grey-box inputs in model.INPUTS order (Troom, rh, u, heater, light, ac) plus one spare step
        X = np.stack([room, rh, u, heater, light, ac], axis=1)[None]
        T = greybox.simulate(params, np.array([rng.uniform(24, 32)]), X[:, :-1])[0]
        T = T[:H]
        T = np.round((T + rng.normal(0, 0.02, H)) / 0.0625) * 0.0625   # DS18B20 noise + 12-bit steps
        x, y, _ = make_samples(T, room, rh, u, heater, light, np.ones(H, dtype=bool))
        Xs.append(x)
        Ys.append(y)
    return np.concatenate(Xs), np.concatenate(Ys)


def build(n_in: int, n_out: int):
    import tensorflow as tf
    return tf.keras.Sequential([
        tf.keras.Input((n_in,)),
        tf.keras.layers.Dense(16, activation="relu", kernel_regularizer=tf.keras.regularizers.l2(L2)),
        tf.keras.layers.Dense(16, activation="relu", kernel_regularizer=tf.keras.regularizers.l2(L2)),
        tf.keras.layers.Dense(n_out),
    ])


def rmse(a, b):
    return [float(np.sqrt(np.mean((a[:, i] - b[:, i]) ** 2))) for i in range(a.shape[1])]


def fit(Xtr, Ytr, mu, sd, epochs=150):
    import tensorflow as tf
    tf.keras.utils.set_random_seed(SEED)
    m = build(Xtr.shape[1], Ytr.shape[1])
    m.compile(optimizer=tf.keras.optimizers.Adam(2e-3), loss="mse")
    m.fit((Xtr - mu) / sd, Ytr, epochs=epochs, batch_size=128, verbose=0, validation_split=0.1,
          callbacks=[tf.keras.callbacks.EarlyStopping(patience=15, restore_best_weights=True)])
    return m


def to_int8(m, rep: np.ndarray) -> bytes:
    import tensorflow as tf
    conv = tf.lite.TFLiteConverter.from_keras_model(m)
    conv.optimizations = [tf.lite.Optimize.DEFAULT]
    conv.representative_dataset = lambda: ([r[None].astype(np.float32)] for r in rep[:1000])
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    conv.inference_input_type = tf.int8
    conv.inference_output_type = tf.int8
    # One scale per weight tensor: the TFLite Micro port for Arduino-ESP32 (TensorFlowLite_ESP32 1.0.0, 2022)
    # predates per-channel FullyConnected and would silently use only the first channel's scale.
    conv._experimental_disable_per_channel_quantization_for_dense_layers = True
    return conv.convert()


def run_tflite(blob: bytes, Xn: np.ndarray) -> np.ndarray:
    import tensorflow as tf
    it = tf.lite.Interpreter(model_content=blob)
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    si, zi = i["quantization"]
    so, zo = o["quantization"]
    out = np.empty((len(Xn), o["shape"][1]), dtype=np.float32)
    for k, x in enumerate(Xn):
        q = np.clip(np.round(x / si + zi), -128, 127).astype(np.int8)
        it.set_tensor(i["index"], q[None])
        it.invoke()
        out[k] = (it.get_tensor(o["index"])[0].astype(np.float32) - zo) * so
    return out, (si, zi, so, zo)


def cf(v: float) -> str:
    """A valid C float literal: 1 -> 1.0f, 1e-06 -> 1e-06f."""
    t = f"{float(v):.8g}"
    return (t if any(ch in t for ch in ".en") else t + ".0") + "f"


def golden(blob: bytes, xn: np.ndarray):
    """One real input and the int8 output TFLite gives for it: the firmware checks it at boot."""
    import tensorflow as tf
    it = tf.lite.Interpreter(model_content=blob)
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    si, zi = i["quantization"]
    q = np.clip(np.round(xn / si + zi), -128, 127).astype(np.int8)
    it.set_tensor(i["index"], q[None])
    it.invoke()
    return q, it.get_tensor(o["index"])[0]


def c_header(blob: bytes, mu, sd, quant, path: Path, gold=None):
    si, zi, so, zo = quant
    gi, go = gold
    items = [f"0x{b:02x}" for b in blob]
    lines = ["  " + ",".join(items[i:i + 16]) for i in range(0, len(items), 16)]
    path.write_text(
        "// Generated by hub/aqua-ai/tinyml/train_tinyml.py: do not edit.\n"
        "// MLP %d-16-16-%d, int8 (TFLite Micro). Output: water temperature change at +30 and +60 min (degC).\n"
        "#pragma once\n#include <stdint.h>\n\n"
        "static const int kAquaNnInputs = %d;\nstatic const int kAquaNnOutputs = %d;\n"
        "// Feature order: %s\n"
        "static const float kAquaNnMean[%d] = {%s};\nstatic const float kAquaNnStd[%d] = {%s};\n"
        "static const float kAquaNnInScale = %.9gf;\nstatic const int kAquaNnInZero = %d;\n"
        "static const float kAquaNnOutScale = %.9gf;\nstatic const int kAquaNnOutZero = %d;\n\n"
        "alignas(16) static const unsigned char kAquaNnModel[] = {\n%s\n};\n"
        "static const unsigned int kAquaNnModelLen = %d;\n\n"
        "// Boot self-check: this int8 input must give exactly this int8 output (TFLite on the PC).\n"
        "static const int8_t kAquaNnGoldenIn[%d] = {%s};\nstatic const int8_t kAquaNnGoldenOut[%d] = {%s};\n"
        % (len(mu), len(HORIZONS), len(mu), len(HORIZONS), ", ".join(FEATURES),
           len(mu), ", ".join(cf(v) for v in mu), len(sd), ", ".join(cf(v) for v in sd),
           si, zi, so, zo, ",\n".join(lines), len(blob),
           len(gi), ", ".join(str(int(v)) for v in gi), len(go), ", ".join(str(int(v)) for v in go)))


def main() -> int:
    data = HERE / "data"
    params = json.loads((data / "model.json").read_text())["params"]
    X, Y, day, rows = real_samples(data / "dataset_1min.csv")
    days = sorted(set(day))
    test_day = pd.Timestamp("2026-12-11", tz=LOCAL_TZ) if pd.Timestamp("2026-12-11", tz=LOCAL_TZ) in days else days[-1]
    te = (day == test_day)
    Xtr, Ytr, Xte, Yte = X[~te], Y[~te], X[te], Y[te]
    print(f"real samples: {len(X)} (train {len(Xtr)}, test {len(Xte)} on {test_day.date()})")

    report = {"real_samples": int(len(X)), "train_real": int(len(Xtr)), "test_real": int(len(Xte)),
              "test_day": str(test_day.date()), "features": FEATURES, "horizons_min": HORIZONS}
    report["persistence"] = rmse(np.zeros_like(Yte), Yte)
    # grey-box with inputs held at their value at t (what the Pi's predict.py does)
    held = np.stack([rows[c].to_numpy()[te] for c in greybox.INPUTS], axis=1)
    sim = greybox.simulate(params, rows["T"].to_numpy()[te], np.repeat(held[:, None, :], 60, axis=1))
    report["greybox_held_inputs"] = rmse(np.column_stack([sim[:, 30], sim[:, 60]]) - rows["T"].to_numpy()[te, None], Yte)

    # model selection on a validation day taken out of the real training data (never on the test day)
    tr_days = sorted(set(day[~te]))
    val_day = max(tr_days, key=lambda d: int(((day == d) & ~te).sum()))
    va = (day == val_day) & ~te
    fit_mask = ~te & ~va
    report["validation_day"] = str(val_day.date())

    rng = np.random.default_rng(SEED)
    variants = {"real_only": 0, "augmented_small": 30, "augmented_large": 300}
    results = {}
    for name, runs in variants.items():
        A, B = X[fit_mask], Y[fit_mask]
        if runs:
            Xs, Ys = synthetic_samples(params, runs, rng)
            A, B = np.concatenate([A, Xs]), np.concatenate([B, Ys])
        mu, sd = X[fit_mask].mean(0), X[fit_mask].std(0)              # normalise on real data only
        sd = np.where(sd < 1e-3, 1.0, sd)        # a constant input (heater always on) must not blow up
        m = fit(A, B, mu, sd)
        val = rmse(m.predict((X[va] - mu) / sd, verbose=0), Y[va])
        results[name] = {"model": m, "mu": mu, "sd": sd, "val": val, "train_n": int(len(A)), "synthetic": int(len(A) - fit_mask.sum())}
        report[f"nn_{name}"] = {"train_samples": int(len(A)), "synthetic_samples": results[name]["synthetic"],
                                "val_rmse": val, "test_rmse_float": rmse(m.predict((Xte - mu) / sd, verbose=0), Yte)}
        print(name, report[f"nn_{name}"])
    report["persistence_val"] = rmse(np.zeros_like(Y[va]), Y[va])

    best = min(results, key=lambda k: results[k]["val"][0])
    r = results[best]
    rep = ((X[fit_mask] - r["mu"]) / r["sd"]).astype(np.float32)   # representative set: real inputs only
    blob = to_int8(r["model"], np.random.default_rng(SEED).permutation(rep))
    q_pred, quant = run_tflite(blob, ((Xte - r["mu"]) / r["sd"]).astype(np.float32))
    report["chosen"] = best
    report["chosen_test_rmse_int8"] = rmse(q_pred, Yte)
    report["tflite_bytes"] = len(blob)
    report["params_count"] = int(r["model"].count_params())
    (HERE / "aqua_temp_mlp_int8.tflite").write_bytes(blob)
    xn_te = ((Xte - r["mu"]) / r["sd"]).astype(np.float32)
    c_header(blob, r["mu"], r["sd"], quant, HERE / "model_data.h", golden(blob, xn_te[len(xn_te) // 2]))
    (HERE / "normalization.json").write_text(json.dumps(
        {"features": FEATURES, "mean": r["mu"].tolist(), "std": r["sd"].tolist(), "input_scale": quant[0],
         "input_zero_point": int(quant[1]), "output_scale": quant[2], "output_zero_point": int(quant[3]),
         "outputs": ["dT_30m", "dT_60m"]}, indent=2))
    (HERE / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
