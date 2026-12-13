"""Identify the fan -> water temperature response from a real duty step test (hub/coreiot-bridge/tools/fan_step_test.py)
and compare it with the 7-day grey-box identification (pi_ident.py).

    python tools/fan_step_ident.py --csv ds_now.csv --log fanstep.jsonl --ident pi_tuning_out/ident.json --out out/

ds_now.csv: HA dataset to after the test (room, humidity, lights, heater; see README-pi-tuning.md).
fanstep.jsonl: the test log (water temperature and duty every 10 s, step times).
1. Open-loop simulation of the 7-day model over the test, with the measured inputs: does it predict the steps?
2. Local refit on the test window (fan exponent a and offset b free, the rest from the 7-day model), theta scanned.
3. FOPDT gain of the water temperature per % duty at 40 % and 60 % from both models.
Writes step_ident.json and step_test.png.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aqua_ai import model  # noqa: E402
from pi_ident import load  # noqa: E402

# One step (100 -> 40 %) identifies only how much cooling is lost: the fan curve exponent a. tau and k_fan (cooling at
# 100 %) come from the 7-day fit; b absorbs the offset of the room sensor that evening.
FREE = ["a", "b"]


def read_log(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    events = [r for r in rows if "kind" in r]
    states = [(r["t"], r["body"]) for r in rows if r.get("topic", "").endswith("/state") and not r["retain"]
              and isinstance(r.get("body"), dict)]
    s = pd.DataFrame({"T": [b.get("water_temperature_c") for _, b in states],
                      "u": [b.get("fan") for _, b in states]},
                     index=pd.to_datetime([t for t, _ in states], unit="s", utc=True))
    steps = [(pd.to_datetime(e["t"], unit="s", utc=True), e["duty"]) for e in events if e["kind"] == "step"]
    stop = next((pd.to_datetime(e["t"], unit="s", utc=True) for e in events if e["kind"] == "stop"), s.index[-1])
    why = next((e["why"] for e in events if e["kind"] == "stop"), "running")
    if len(steps) > 1 and stop - steps[-1][0] < pd.Timedelta(minutes=5):  # last step cut short: analyse up to it
        stop, why = steps[-1][0], f"{why}; {steps[-1][1]} % step stopped after {(stop - steps[-1][0]).seconds} s"
        steps = steps[:-1]
    return s, steps, stop, why


def sim(params, T0, X):
    return model.simulate(params, np.array([T0]), X[None])[0]


def k_per_pct(p, u, rh, ac):
    """Steady-state dT/du (°C per % duty) of the grey-box at duty u (0..1)."""
    tau_eff = 1.0 / (1.0 / p["tau"] + p.get("k_ac", 0.0) * ac)
    return -tau_eff * p["k_fan"] * (1 - rh) * p["a"] * u ** (p["a"] - 1) / 100


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--ident", required=True)
    ap.add_argument("--out", default="tools/pi_tuning_out")
    ap.add_argument("--before-min", type=int, default=60)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    df, _ = load(args.csv)
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    s, steps, stop, why = read_log(args.log)
    assert steps, "no step in the log"
    t0 = steps[0][0].floor("min") - pd.Timedelta(minutes=args.before_min)
    t1 = stop.ceil("min")
    w = df.loc[t0:t1].copy()
    m1 = s.resample("1min").mean()
    w["T"] = m1["T"].reindex(w.index).combine_first(w["T"])          # 10 s board readings where the test logged them
    w["u"] = (m1["u"].reindex(w.index) / 100).combine_first(w["u"])
    w[model.INPUTS] = w[model.INPUTS].ffill().bfill()
    assert w[model.INPUTS + ["T"]].notna().all().all(), "gaps in the window"
    X, Tm = w[model.INPUTS].to_numpy(), w["T"].to_numpy()

    ident = json.load(open(args.ident, encoding="utf-8"))
    p7, th7 = dict(ident["params"]), ident["theta_min"]

    def X_delayed(theta):
        Xd = X.copy()
        Xd[:, 2] = np.concatenate([np.full(theta, X[0, 2]), X[: len(X) - theta, 2]])
        return Xd

    pred7 = sim(p7, Tm[0], X_delayed(th7)[:-1])[1:]
    rmse7 = float(np.sqrt(np.mean((pred7 - Tm[1:]) ** 2)))

    best = None
    for theta in range(0, 11):
        Xd = X_delayed(theta)

        def resid(v):
            p = {**p7, **dict(zip(FREE, v))}
            return sim(p, Tm[0], Xd[:-1])[1:] - Tm[1:]

        lo = [0.01, -0.2]
        hi = [3.0, 0.2]
        x0 = np.clip([p7[n] for n in FREE], lo, hi)
        r = least_squares(resid, x0, bounds=(lo, hi))
        rmse = float(np.sqrt(np.mean(r.fun ** 2)))
        if best is None or rmse < best["rmse"]:
            best = {"theta_min": theta, "rmse": rmse, "params": {**p7, **dict(zip(FREE, map(float, r.x)))}}
    pl, thl = best["params"], best["theta_min"]
    predl = sim(pl, Tm[0], X_delayed(thl)[:-1])[1:]

    rh, ac = float(w["rh"].mean()), float(w["ac"].mean())
    gains = {f"{name}_K_{u}pct": k_per_pct(p, u / 100, rh, ac) for name, p in (("7day", p7), ("step", pl))
             for u in (40, 60)}
    ratio = {name: (0.6 / 0.4) ** p["a"] for name, p in (("7day", p7), ("step", pl))}
    res = {"window_utc": [str(t0), str(t1)], "stop": why, "steps": [[str(t), d] for t, d in steps],
           "room_mean_c": float(w["Troom"].mean()), "rh_mean": rh, "ac_share": ac,
           "water_start_end": [float(Tm[0]), float(Tm[-1])],
           "model_7day": {"theta_min": th7, "rmse_open_loop": rmse7, "max_err": float(np.abs(pred7 - Tm[1:]).max()),
                          **{k: p7[k] for k in FREE}},
           "model_step": {"theta_min": thl, "rmse_open_loop": best["rmse"], **{k: pl[k] for k in FREE}},
           "gain_C_per_pct": gains, "cooling_ratio_60_over_40": ratio}
    (out / "step_ident.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tz = "Asia/Ho_Chi_Minh"
    idx = w.index.tz_convert(tz)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True, height_ratios=[3, 1.3])
    a1.plot(idx, Tm, color="#222", lw=1.6, label="Đo (DS18B20)")
    a1.plot(idx[1:], pred7, "--", color="#d9692e", label=f"Mô hình 7 ngày (RMSE {rmse7:.2f} °C)")
    a1.plot(idx[1:], predl, color="#08808f", label=f"Khớp lại trên phép thử (RMSE {best['rmse']:.2f} °C)")
    a1.set_ylabel("Nhiệt độ nước (°C)")
    a1.grid(alpha=0.3)
    a1.legend(fontsize=8)
    a3 = a1.twinx()
    a3.plot(idx, w["Troom"], color="#999", lw=0.8)
    a3.set_ylabel("Phòng (°C)", color="#999")
    a2.step(idx, w["u"] * 100, where="post", color="#333")
    a2.set_ylabel("Duty quạt (%)")
    a2.grid(alpha=0.3)
    a2.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%H:%M", tz=tz))
    fig.tight_layout()
    fig.savefig(out / "step_test.png", dpi=200)
    return 0


if __name__ == "__main__":
    sys.exit(main())
