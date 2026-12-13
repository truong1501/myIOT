#!/usr/bin/env python3
"""Every 5 minutes on the Pi: predict the water temperature at +30/+60 min, detect anomalies, send to CoreIOT.

    sudo .venv/bin/python predict.py              # publish
    sudo .venv/bin/python predict.py --dry-run    # print only
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd

from aqua_ai import config, data, model

RECENT_MIN = 15          # the latest water reading must be at most this old
WINDOW_MIN = 180         # residual statistics over the last 3 h
AHEAD_MIN = 15           # residual = measured - prediction made 15 min earlier
Z_LIMIT = 4.0            # robust z-score that counts as an anomaly
RESIDUAL_MIN_C = 0.2     # ... and only when the error is also physically noticeable
MAD_FLOOR_C = 0.03       # DS18B20 resolution is 0.0625 °C: never trust a smaller spread
STUCK_MIN = 120          # identical readings for this long = sensor stuck
SPIKE_C = 0.5            # change between two raw readings that physics cannot do in a minute
FAN_ON = 0.4             # mean duty that counts as "fan running"
FAN_SHORTFALL_C = 0.15   # measured 30-min cooling smaller than the model's by this much


def residuals(m: model.Model, df: pd.DataFrame, ok: pd.Series) -> pd.Series:
    starts, Tm, X = model.windows(df, ok, AHEAD_MIN, 1)
    if len(Tm) == 0:
        return pd.Series(dtype=float)
    sim = model.simulate(m.params, Tm[:, 0], X)
    return pd.Series(Tm[:, -1] - sim[:, -1], index=starts + pd.Timedelta(minutes=AHEAD_MIN))


def raw_checks(cfg, con, now_ts: float) -> list[str]:
    """Spikes and error codes in the raw readings (the dataset already removed them)."""
    reasons = []
    for entity in cfg.water_entities:
        raw = data.read_states(con, entity, now_ts - 30 * 60).dropna()
        if raw.empty:
            continue
        if ((raw < data.WATER_RANGE[0]) | (raw > data.WATER_RANGE[1])).any():
            reasons.append(f"sensor_error_value({raw[(raw < 5) | (raw > 40)].iloc[-1]:g})")
        ok = raw[(raw >= data.WATER_RANGE[0]) & (raw <= data.WATER_RANGE[1])]
        dt_min = ok.index.to_series().diff().dt.total_seconds() / 60
        jumps = ok.diff().abs()[(dt_min <= 2)]
        if (jumps > SPIKE_C).any():
            reasons.append(f"sensor_spike({jumps.max():.2f}C)")
    return reasons


def run(cfg, m: model.Model) -> dict:
    con = data.connect(cfg.ha_db)
    now = time.time()
    df = data.load_dataset(cfg, days=(WINDOW_MIN + 120) / 1440, con=con)
    df[["heater", "light"]] = df[["heater", "light"]].ffill().bfill().fillna(0)
    data.fill_short_gaps(df)
    ac_source = data.add_ac(df, cfg, con)
    ok = data.usable(df)
    out: dict = {"ai_model_trained_at": m.trained_at, "ai_train_samples": m.train_samples,
                 "ai_tau_min": round(m.params["tau"], 1), "ai_k_fan": round(m.params["k_fan"], 5),
                 "ai_q_heater": round(m.params["q_heater"], 5), "ai_heater_setpoint_c": round(m.params["T_h"], 2),
                 "ai_rmse_1h": round(m.metrics.get("test", {}).get("rmse_60m", float("nan")), 3),
                 "ai_baseline_rmse_1h": round(m.metrics.get("test", {}).get("baseline_rmse_60m", float("nan")), 3)}
    reasons: list[str] = []
    score = 0.0

    T = df["T"].dropna()
    fresh = not T.empty and (pd.Timestamp.now(tz="UTC") - T.index[-1]).total_seconds() <= RECENT_MIN * 60
    if not fresh:
        reasons.append("no_water_temperature" + (f"(last {T.index[-1].tz_convert('Asia/Ho_Chi_Minh'):%H:%M})"
                                                  if not T.empty else ""))
    else:
        last = df.loc[T.index[-1]]
        inputs = {c: last[c] if pd.notna(last[c]) else df[c].dropna().iloc[-1] if df[c].notna().any() else np.nan
                  for c in model.INPUTS}
        if any(pd.isna(v) for v in inputs.values()):
            reasons.append("missing_inputs(" + ",".join(c for c, v in inputs.items() if pd.isna(v)) + ")")
        else:
            # room temperature: damped trend of the last 20 min (the AC makes it move faster than the water)
            room = model.room_path(df["Troom"].iloc[-20:].to_numpy(), 60)
            path = model.predict_ahead(m, float(T.iloc[-1]), inputs, 60, room_forecast=room)
            out.update({"ai_room_pred_60m": round(float(room[-1]), 2) if np.isfinite(room[-1]) else None,
                        "ai_ac_on": bool(inputs["ac"] > 0.5), "ai_ac_source": ac_source})
            out.update({"ai_temp_now": round(float(T.iloc[-1]), 3),
                        "ai_pred_temp_30m": round(float(path[30]), 2), "ai_pred_temp_60m": round(float(path[60]), 2)})

        # residual anomaly: robust z-score of the latest 15-min-ahead error against the last 3 h
        res = residuals(m, df, ok)
        res = res[res.index >= res.index.max() - pd.Timedelta(minutes=WINDOW_MIN)] if len(res) else res
        if len(res) >= 20:
            med = float(res.median())
            mad = max(1.4826 * float((res - med).abs().median()), MAD_FLOOR_C)
            r = float(res.iloc[-1])
            z = (r - med) / mad
            score = abs(z)
            out.update({"ai_residual_15m": round(r, 3), "ai_residual_z": round(z, 2)})
            if abs(z) > Z_LIMIT and abs(r) > RESIDUAL_MIN_C:
                reasons.append(f"residual({r:+.2f}C,z={z:.1f})")

        # stuck sensor: the same value for STUCK_MIN minutes in a row
        tail = df["T"].iloc[-STUCK_MIN:]
        if tail.notna().all() and tail.max() - tail.min() < 1e-6:
            reasons.append(f"sensor_stuck({STUCK_MIN}min)")
            score = max(score, Z_LIMIT + 1)

        # fan running but the water does not cool as the model expects
        last30 = df.iloc[-31:]
        if (last30[["T", "Troom", "rh", "u"]].notna().all().all() and last30["u"].mean() > FAN_ON
                and last30["T"].iloc[0] > m.params["T_h"] + 0.5):
            X = last30[model.INPUTS].to_numpy()[None, :-1, :]
            sim = model.simulate(m.params, np.array([last30["T"].iloc[0]]), X)[0]
            measured, expected = last30["T"].iloc[-1] - last30["T"].iloc[0], sim[-1] - sim[0]
            out["ai_fan_cooling_30m"] = round(float(measured), 3)
            out["ai_fan_cooling_expected_30m"] = round(float(expected), 3)
            if measured > expected + FAN_SHORTFALL_C:
                reasons.append(f"fan_not_cooling(measured {measured:+.2f}C vs model {expected:+.2f}C)")
                score = max(score, Z_LIMIT + 1)

    reasons += raw_checks(cfg, con, now)
    out["ai_anomaly"] = bool(reasons)
    out["ai_anomaly_score"] = round(float(score), 2)
    out["ai_anomaly_reason"] = "; ".join(reasons)
    out["ai_predicted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return out


def publish_http(cfg, values: dict) -> None:
    """CoreIOT (ThingsBoard) HTTP device API with the access token of "AquaNode tank_01".
    Stateless: it does not touch the bridge's gateway MQTT session."""
    import urllib.request

    if not cfg.device_token:
        raise SystemExit("no AQUANODE_ACCESS_TOKEN: copy the device's access token from CoreIOT into .env (README)")
    scheme = "https" if cfg.coreiot_tls or cfg.coreiot_http_tls else "http"
    url = f"{scheme}://{cfg.coreiot_host}/api/v1/{cfg.device_token}/telemetry"
    body = json.dumps({"ts": int(time.time() * 1000), "values": values}, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status != 200:
            raise SystemExit(f"CoreIOT HTTP {resp.status}")
    print(f"published {len(values)} keys to CoreIOT device '{cfg.device_name}' over HTTP (200 OK)")


def publish_gateway(cfg, values: dict) -> None:
    """ThingsBoard gateway MQTT API with the bridge's gateway token. WARNING: CoreIOT closes the bridge's
    own session when a second connection uses the same token (seen 2026-12-12: the bridge reconnected after
    1.5 s). Only for a manual test with --via-gateway, never on a timer."""
    import paho.mqtt.client as mqtt

    if not cfg.coreiot_token:
        raise SystemExit("no COREIOT_TOKEN (read from the bridge .env, see BRIDGE_ENV_FILE)")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="myiot-aqua-ai-tank_01")
    client.username_pw_set(cfg.coreiot_token)
    if cfg.coreiot_tls:
        import ssl
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.connect(cfg.coreiot_host, cfg.coreiot_port, keepalive=30)
    client.loop_start()
    payload = json.dumps({cfg.device_name: [{"ts": int(time.time() * 1000), "values": values}]},
                         separators=(",", ":"), ensure_ascii=False)
    info = client.publish("v1/gateway/telemetry", payload, qos=1)
    info.wait_for_publish(timeout=15)
    ok = info.is_published()
    client.disconnect()
    client.loop_stop()
    if not ok:
        raise SystemExit("CoreIOT did not acknowledge the telemetry (PUBACK)")
    print(f"published {len(values)} keys to CoreIOT device '{cfg.device_name}' via gateway MQTT (PUBACK)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--via-gateway", action="store_true",
                    help="manual test only: publish with the gateway token (kicks the bridge's session)")
    args = ap.parse_args()
    cfg = config.load()
    if not cfg.model_path.is_file():
        raise SystemExit(f"no model at {cfg.model_path}: run train.py first")
    m = model.Model.load(cfg.model_path)
    values = run(cfg, m)
    print(json.dumps(values, indent=2, ensure_ascii=False))
    (cfg.data_dir / "last_prediction.json").write_text(json.dumps(values, indent=2, ensure_ascii=False))
    log = cfg.data_dir / "predictions.csv"
    row = pd.DataFrame([values])
    if log.exists():
        old_cols = list(pd.read_csv(log, nrows=0).columns)
        if old_cols != list(row.columns):           # keys changed (new model version): start a new file
            log.rename(log.with_name(f"predictions_until_{time.strftime('%Y%m%d_%H%M')}.csv"))
    row.to_csv(log, mode="a", header=not log.exists(), index=False)
    if os.geteuid() == 0 and os.environ.get("SUDO_UID"):
        for p in (log, cfg.data_dir / "last_prediction.json"):
            os.chown(p, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
    if cfg.publish and not args.dry_run:
        (publish_gateway if args.via_gateway else publish_http)(cfg, values)
    return 0


if __name__ == "__main__":
    sys.exit(main())
