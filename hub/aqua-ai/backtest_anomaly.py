#!/usr/bin/env python3
"""Replay the residual anomaly detector over the dataset CSV, clean and with injected faults.

    .venv/bin/python backtest_anomaly.py data/dataset_1min.csv data/model.json
Reports the false-alarm rate on real data and whether each injected fault is caught.
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from aqua_ai import model
from predict import MAD_FLOOR_C, RESIDUAL_MIN_C, WINDOW_MIN, Z_LIMIT, residuals


def flags(m, df) -> pd.Series:
    ok = df[["T", "Troom", "rh", "u"]].notna().all(axis=1)
    res = residuals(m, df, ok)
    med = res.rolling(f"{WINDOW_MIN}min", min_periods=20).median()
    mad = (res - med).abs().rolling(f"{WINDOW_MIN}min", min_periods=20).median() * 1.4826
    z = (res - med) / mad.clip(lower=MAD_FLOOR_C)
    return ((z.abs() > Z_LIMIT) & (res.abs() > RESIDUAL_MIN_C)), z


def main() -> int:
    df = pd.read_csv(sys.argv[1], index_col=0, parse_dates=True)
    df[["heater", "light"]] = df[["heater", "light"]].ffill().bfill().fillna(0)
    m = model.Model.load(__import__("pathlib").Path(sys.argv[2]))
    f, z = flags(m, df)
    out = {"minutes_checked": int(z.notna().sum()), "flagged_minutes_clean": int(f.sum()),
           "false_alarm_rate_clean": round(float(f.sum() / max(z.notna().sum(), 1)), 4)}
    ok = df[["T", "Troom", "rh", "u"]].notna().all(axis=1)
    t0 = ok[ok].index[len(ok[ok]) // 2]          # a usable minute in the middle of the data
    def add(minutes, delta):
        def inject(d):
            sl = (d.index >= t0) & (d.index <= t0 + pd.Timedelta(minutes=minutes))
            d.loc[sl, "T"] = d.loc[sl, "T"] + (delta(np.arange(sl.sum())) if callable(delta) else delta)
        return inject

    cases = {
        "offset +1.0C for 20 min (sensor fault / warm water added)": add(20, 1.0),
        "step -0.8C for 30 min (cold water / heater failure)": add(30, -0.8),
        "slow drift +0.05C/min for 30 min": add(30, lambda k: k * 0.05),
    }
    for name, inject in cases.items():
        d = df.copy()
        inject(d)
        fi, _ = flags(m, d)
        hit = fi.loc[t0:t0 + pd.Timedelta("45min")]
        out[name] = {"detected": bool(hit.any()),
                     "delay_min": int((hit.idxmax() - t0).total_seconds() // 60) if hit.any() else None}
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
