"""Fan -> water temperature: identify K, tau and dead time theta from logged data (read-only, no fan command).

Uses the aqua-ai grey-box (aqua_ai/model.py) refitted with the fan duty delayed by theta minutes, for
theta = 0..15, and keeps the theta with the lowest 60-minute simulation RMSE. The fan shape exponent `a` is fitted
free and also fixed at 1 (linear fan), because the production model sits at its lower bound a = 0.3.
Then a leave-one-day-out refit gives the spread of tau and k_fan (confidence of the identification).

    python tools/pi_ident.py --csv data/dataset_1min.csv --out tools/pi_tuning_out
Writes ident.json (used by pi_tuning.py) and ident_theta.png.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aqua_ai import data, model  # noqa: E402

LOCAL_TZ = "Asia/Ho_Chi_Minh"


def load(csv: str) -> tuple[pd.DataFrame, pd.Series]:
    df = pd.read_csv(csv, index_col=0, parse_dates=True)
    df[["heater", "light"]] = df[["heater", "light"]].ffill().bfill().fillna(0)
    data.fill_short_gaps(df)
    data.add_ac(df, SimpleNamespace(ac_rh_below=data.AC_RH_BELOW, ac_entity=""))  # same heuristic as train.py
    return df, data.usable(df)


def fit_delayed(df, ok, theta_min: int, linear_fan: bool = False, a_fixed: float | None = None):
    """Refit the grey-box with the fan duty delayed by theta_min minutes; a_fixed pins the fan exponent."""
    d = df.copy()
    d["u"] = d["u"].shift(theta_min)
    okd = ok & d["u"].notna()
    if linear_fan:
        a_fixed = 1.0
    saved = model.LOWER["a"], model.UPPER["a"], model.INITIAL["a"]
    if a_fixed is not None:  # shortcut: pins a by narrowing its bounds instead of adding a "frozen" option to model.fit
        model.LOWER["a"], model.UPPER["a"], model.INITIAL["a"] = a_fixed - 1e-4, a_fixed + 1e-4, a_fixed
    try:
        m = model.fit(d, okd)
    finally:
        model.LOWER["a"], model.UPPER["a"], model.INITIAL["a"] = saved
    ev = model.evaluate(m, d, okd, horizons=(15, 30, 60), stride=5)
    return m, ev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/dataset_1min.csv")
    ap.add_argument("--out", default="tools/pi_tuning_out")
    ap.add_argument("--max-theta", type=int, default=15)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df, ok = load(args.csv)
    fan_minutes = int((ok & (df["u"] > 0.05)).sum())
    print(f"usable minutes {int(ok.sum())}, with fan running {fan_minutes}")

    scan = {}
    for linear in (False, True):
        rows = []
        for th in range(0, args.max_theta + 1):
            m, ev = fit_delayed(df, ok, th, linear)
            rows.append({"theta_min": th, **{k: m.params[k] for k in ("tau", "k_fan", "a", "k_ac")},
                         "rmse_15m": ev["rmse_15m"], "rmse_60m": ev["rmse_60m"], "windows": ev["windows"]})
            print(("lin " if linear else "free"), th, f"rmse60 {ev['rmse_60m']:.4f}",
                  f"tau {m.params['tau']:.1f} k_fan {m.params['k_fan']:.4f} a {m.params['a']:.2f}", flush=True)
        scan["linear" if linear else "free"] = rows

    # profile of the fan-curve exponent at the best theta of the free fit (is the fan curve identifiable?)
    th_free = min(scan["free"], key=lambda x: x["rmse_60m"])["theta_min"]
    a_profile = []
    for a in (0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 1.0):
        m, ev = fit_delayed(df, ok, th_free, a_fixed=a)
        g = m.params["k_fan"] * 60 * (1 - 0.62)
        a_profile.append({"a": a, "rmse_60m": ev["rmse_60m"], "tau": m.params["tau"], "k_fan": m.params["k_fan"],
                          "cool_100_C_per_h": g, "cool_35_C_per_h": g * 0.35 ** a, "params": m.params})
        print(f"a={a:.2f} rmse60 {ev['rmse_60m']:.4f} cool100 {g:.2f} cool35 {g * 0.35 ** a:.2f} °C/h", flush=True)

    best = {}
    for name, rows in scan.items():
        r = min(rows, key=lambda x: x["rmse_60m"])
        best[name] = r
    # The variant used for tuning: the lower RMSE, unless the free one only wins by sitting on the a bound
    choice = "free" if best["free"]["rmse_60m"] < best["linear"]["rmse_60m"] * 0.97 else "linear"
    th = best[choice]["theta_min"]

    # leave-one-day-out spread at the chosen theta
    local_day = pd.Series(df.index.tz_convert(LOCAL_TZ).normalize(), index=df.index)
    counts = (ok & (df["u"] > 0.05)).groupby(local_day).sum()
    folds = []
    for day in counts[counts >= 60].index:
        keep = ok & (local_day != day)
        try:
            m, ev = fit_delayed(df, keep, th, choice == "linear")
        except SystemExit:
            continue
        folds.append({"left_out": str(day.date()), "tau": m.params["tau"], "k_fan": m.params["k_fan"],
                      "a": m.params["a"]})
        print("fold", day.date(), f"tau {m.params['tau']:.1f} k_fan {m.params['k_fan']:.4f}", flush=True)
    m_best, ev_best = fit_delayed(df, ok, th, choice == "linear")
    spread = {k: {"mean": float(np.mean([f[k] for f in folds])), "std": float(np.std([f[k] for f in folds])),
                  "min": float(np.min([f[k] for f in folds])), "max": float(np.max([f[k] for f in folds]))}
              for k in ("tau", "k_fan", "a")} if folds else {}

    # typical operating point while the fan runs (for the linearisation in pi_tuning.py)
    run = ok & (df["u"] > 0.3)
    op = {"u0": float(df.loc[run, "u"].median()), "rh0": float(df.loc[run, "rh"].median()),
          "Troom0": float(df.loc[run, "Troom"].median()), "T0": float(df.loc[run, "T"].median())}
    res = {"data": {"csv": args.csv, "first": str(df.index[0]), "last": str(df.index[-1]),
                    "usable_minutes": int(ok.sum()), "fan_minutes": fan_minutes},
           "variant": choice, "theta_min": th, "params": m_best.params, "fit": ev_best,
           "best": best, "scan": scan, "a_profile": a_profile, "lodo": folds, "spread": spread, "operating_point": op}
    (out / "ident.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(10, 3.4))
    for name, rows in scan.items():
        ax.plot([r["theta_min"] for r in rows], [r["rmse_60m"] for r in rows], marker="o", ms=3,
                label="g(u) = u (tuyến tính)" if name == "linear" else "g(u) = u^a (a tự do)")
    ax.axvline(th, color="#999", ls="--", lw=0.8)
    ax.set_xlabel("Trễ θ của duty quạt (phút)")
    ax.set_ylabel("RMSE mô phỏng 60 phút (°C)")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    ax2.plot([r["a"] for r in a_profile], [r["rmse_60m"] for r in a_profile], marker="o", ms=3, color="#d9692e")
    ax3 = ax2.twinx()
    ax3.plot([r["a"] for r in a_profile], [r["cool_35_C_per_h"] / r["cool_100_C_per_h"] * 100 for r in a_profile],
             marker="s", ms=3, color="#08808f")
    ax2.set_xlabel("Số mũ a của đường cong quạt g(u) = u^a")
    ax2.set_ylabel("RMSE 60 phút (°C)", color="#d9692e")
    ax3.set_ylabel("Làm mát ở 35 % so với 100 % (%)", color="#08808f")
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "ident_theta.png", dpi=200)
    print(json.dumps({k: res[k] for k in ("variant", "theta_min", "params", "fit", "spread", "operating_point")},
                     indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
