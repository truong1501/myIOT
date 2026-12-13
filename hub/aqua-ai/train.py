#!/usr/bin/env python3
"""Daily retrain on the Pi: HA history -> 1-min dataset CSV -> grey-box fit -> model.json + test plot.

    sudo .venv/bin/python train.py            # sudo: read-only access to the HA recorder database
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from aqua_ai import config, data, model

LOCAL_TZ = "Asia/Ho_Chi_Minh"


def split(df: pd.DataFrame, ok: pd.Series):
    """Last full local day with data is the test set when there are >= 3 days; otherwise the last 20 %."""
    local_day = df.index.tz_convert(LOCAL_TZ).normalize()
    days = pd.Series(ok.to_numpy(), index=local_day).groupby(level=0).sum()
    days = days[days >= 6 * 60]                       # a day counts when it has >= 6 h of usable minutes
    if len(days) >= 3:
        test_day = days.index[-1]
        if days.index[-1] == pd.Timestamp.now(tz=LOCAL_TZ).normalize() and days.iloc[-1] < 20 * 60:
            test_day = days.index[-2]                 # today is still short: test on yesterday
        is_test = local_day == test_day
        return ~is_test, is_test, f"theo ngày: test = {test_day.date()}, train = các ngày còn lại"
    usable_idx = np.nonzero(ok.to_numpy())[0]
    cut = usable_idx[int(len(usable_idx) * 0.8)]
    is_test = np.arange(len(df)) >= cut
    return ~is_test, is_test, "20 % cuối (ít hơn 3 ngày dữ liệu)"


def _pool(days: list[dict]) -> dict:
    days = [d for d in days if d.get("windows")]
    if not days:
        return {"windows": 0}
    w = np.array([d["windows"] for d in days], dtype=float)
    out = {"windows": int(w.sum())}
    for key in days[0]:
        if key.startswith(("rmse_", "baseline_rmse_")):
            vals = np.array([d[key] for d in days])
            out[key] = round(float(np.sqrt(np.sum(w * vals ** 2) / w.sum())), 4)
    return out


def _round(d: dict) -> dict:
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in d.items()}


def cross_validate(df: pd.DataFrame, ok: pd.Series, use_ac: bool = True) -> dict:
    """Leave-one-day-out: each local day with >= 6 h of data is the test set once, trained on the others.
    Per day: "sim" = 60-min simulation with the measured inputs (model quality), "online_held" / "online_forecast"
    = what predict.py can do at the start of the window (room held vs room forecast), "ac" = sim on AC minutes."""
    local_day = pd.Series(df.index.tz_convert(LOCAL_TZ).normalize(), index=df.index)
    counts = ok.groupby(local_day).sum()
    ac = df["ac"] > 0.5
    days: dict = {}
    for day in counts[counts >= 6 * 60].index:
        is_day = pd.Series((local_day == day).to_numpy(), index=df.index)
        try:
            m = model.fit(df, ok & ~is_day, use_ac=use_ac)
        except SystemExit:
            continue
        te = ok & is_day
        days[str(day.date())] = {
            "sim": _round(model.evaluate(m, df, te)),
            "online_held": _round(model.evaluate_online(m, df, te, room="held")),
            "online_forecast": _round(model.evaluate_online(m, df, te, room="forecast")),
            "ac": _round(model.evaluate(m, df, te & ac, horizons=(30, 60))),
        }
    pooled = {kind: _pool([d[kind] for d in days.values()]) for kind in ("sim", "online_held", "online_forecast", "ac")}
    return {"days": days, "pooled": pooled}


def plot(m: model.Model, df: pd.DataFrame, ok: pd.Series, mask, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sub_ok = ok & pd.Series(mask, index=df.index)
    starts, Tm, X = model.windows(df, sub_ok, 60, 1)
    if len(Tm) == 0:
        return False
    sim = model.simulate(m.params, Tm[:, 0], X)
    t_target = (starts + pd.Timedelta(minutes=60)).tz_convert(LOCAL_TZ)
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    meas = df.loc[mask, "T"].copy()
    meas.index = meas.index.tz_convert(LOCAL_TZ)
    ax.plot(meas.index, meas.values, color="#1f4e79", lw=1.4, label="Đo (DS18B20)")
    ax.plot(t_target, sim[:, 60], color="#d9822b", lw=1.1, label="Dự đoán trước 60 phút (grey-box)")
    ax.plot(t_target, Tm[:, 0], color="#999999", lw=0.9, ls="--", label="Baseline: giữ nguyên (persistence)")
    room = df.loc[mask, "Troom"].copy()
    room.index = room.index.tz_convert(LOCAL_TZ)
    ax.plot(room.index, room.values, color="#5a9e6f", lw=0.8, alpha=0.7, label="Nhiệt độ phòng")
    met = m.metrics.get("test", {})
    ax.set_title(f"Nhiệt độ nước, tập test — RMSE 60 phút: mô hình {met.get('rmse_60m', float('nan')):.3f} °C, "
                 f"baseline {met.get('baseline_rmse_60m', float('nan')):.3f} °C")
    ax.set_ylabel("°C")
    ax.grid(alpha=0.3)
    ax.legend(loc="best", fontsize=8)
    u = df.loc[mask, "u"].copy() * 100
    u.index = u.index.tz_convert(LOCAL_TZ)
    ax2.plot(u.index, u.values, color="#7a5195", lw=0.9, label="Quạt (%)")
    li = df.loc[mask, "light"].copy() * 100
    li.index = li.index.tz_convert(LOCAL_TZ)
    ax2.fill_between(li.index, 0, li.values, color="#ffd166", alpha=0.35, step="post", label="Đèn bật")
    ax2.set_ylabel("%")
    ax2.set_ylim(0, 105)
    ax2.grid(alpha=0.3)
    ax2.legend(loc="upper left", fontsize=8)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=None, help="history to read (default AQUA_AI_HISTORY_DAYS)")
    ap.add_argument("--csv", help="train from an existing dataset CSV instead of the HA database")
    ap.add_argument("--no-cv", action="store_true", help="skip the leave-one-day-out cross-validation")
    args = ap.parse_args()
    cfg = config.load()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)

    if args.csv:
        df = pd.read_csv(args.csv, index_col=0, parse_dates=True)
        con = None
    else:
        con = data.connect(cfg.ha_db)
        df_ha = data.load_dataset(cfg, args.days, con=con)
        archived = data.update_archive(df_ha, cfg.archive_dir)       # keep what HA will purge after 7 days
        df = data.merge_with_archive(df_ha, data.load_archive(cfg.archive_dir))
        print(f"archive: {archived} rows in {cfg.archive_dir}")
    df[["heater", "light"]] = df[["heater", "light"]].ffill().bfill().fillna(0)
    data.fill_short_gaps(df)
    ac_source = data.add_ac(df, cfg, con)
    if not args.csv:
        df.to_csv(cfg.dataset_path, float_format="%.4f")
    ok = data.usable(df)
    span = df.index[ok]
    print(f"dataset: {len(df)} minutes, {int(ok.sum())} usable "
          f"({ok.sum() / 60:.1f} h) from {span.min() if len(span) else '-'} to {span.max() if len(span) else '-'}")
    if ok.sum() < 6 * 60:
        print("WARNING: less than 6 h of usable data, the model will be weak")

    train_mask, test_mask, how = split(df, ok)
    ok_train = ok & pd.Series(train_mask, index=df.index)
    ok_test = ok & pd.Series(test_mask, index=df.index)
    # The AC coupling term is kept only if it lowers the pooled cross-validated 60-min error.
    use_ac, cv = True, {}
    if not args.no_cv:
        cv = {True: cross_validate(df, ok, True), False: cross_validate(df, ok, False)}
        e = {k: v["pooled"]["sim"].get("rmse_60m", np.inf) for k, v in cv.items()}
        use_ac = e[True] < e[False]
    m = model.fit(df, ok_train, use_ac=use_ac)
    ac_test = ok_test & (df["ac"] > 0.5)
    m.metrics = {"split": how, "train": model.evaluate(m, df, ok_train), "test": model.evaluate(m, df, ok_test),
                 "test_online_held": model.evaluate_online(m, df, ok_test, room="held"),
                 "test_online_forecast": model.evaluate_online(m, df, ok_test, room="forecast"),
                 "test_ac": model.evaluate(m, df, ac_test, horizons=(30, 60)),
                 "usable_minutes": int(ok.sum()), "test_minutes": int(ok_test.sum()),
                 "ac_minutes": int((ok & (df["ac"] > 0.5)).sum()), "ac_source": ac_source}
    if cv:
        m.metrics["cv_by_day"] = cv[use_ac]
        m.metrics["cv_pooled_without_ac_term" if use_ac else "cv_pooled_with_ac_term"] = cv[not use_ac]["pooled"]
    m.save(cfg.model_path)
    png = cfg.data_dir / "test_prediction.png"
    plot(m, df, ok, test_mask, png)
    if os.geteuid() == 0 and os.environ.get("SUDO_UID"):   # files stay owned by the user, not root
        for p in [*cfg.data_dir.iterdir(), *cfg.archive_dir.glob("*")]:
            os.chown(p, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
    print(json.dumps({"params": m.params, "frozen": m.frozen, "notes": m.notes, "metrics": m.metrics},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
