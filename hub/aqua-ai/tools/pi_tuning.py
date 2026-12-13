"""PI tuning of the fan setpoint mode from the identified model (run tools/pi_ident.py first). Proposes only:
nothing is sent to the board.

1. Virtual step test on the identified grey-box: duty u0 -> u0 + 10 % at the typical hot-evening operating point.
   FOPDT fits (K, tau, theta, R^2) of (a) the water temperature and (b) the cooling rate as the firmware measures
   it (60 s EMA, 1-min history, 20-min least-squares slope, DS18B20 0.0625 °C steps).
2. Tuning rules on the inner loop (duty -> measured cooling rate): SIMC with tau_c = theta and 2*theta, IMC-PI
   (lambda = theta). k_outer is chosen so the temperature loop is 3x slower than the closed inner loop.
3. Closed-loop replay: the firmware's FanPi (fan_control.h, compiled from fan_pi_replay.cpp) drives the model
   with the logged room temperature, humidity, heater, lamp and AC of each day. Metrics per setting.

    python tools/pi_tuning.py --csv data/dataset_1min.csv --ident tools/pi_tuning_out/ident.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from pi_ident import LOCAL_TZ, load  # noqa: E402

FW_INCLUDE = HERE.parents[2] / "modules" / "aquarium" / "firmware" / "include"
CURRENT = {"kp": 20.0, "ti_s": 300, "k_outer": 3.0}   # default_fan_pi() in fan_control.h
MIN_DUTY = 35                                          # fan min_duty on the board


# ---------------------------------------------------------------- model pieces
def dTdt(p, T, u, Troom, rh, heater=1.0, light=1.0, ac=0.0):
    """°C per minute, same equation as aqua_ai/model.py."""
    heat = np.clip((p["T_h"] - T) / 0.3 + 0.5, 0, 1)
    return ((Troom - T) * (1 / p["tau"] + p.get("k_ac", 0) * ac) - p["k_fan"] * np.power(np.clip(u, 0, 1), p["a"])
            * (1 - rh) + p["q_heater"] * heater * heat + p["q_light"] * light + p["b"])


def firmware_rate(readings_1s: np.ndarray) -> np.ndarray:
    """Cooling rate (°C/h, + = cooling) the firmware computes, once per minute, from 1-s readings."""
    ema = np.empty_like(readings_1s)
    f = readings_1s[0]
    for i, x in enumerate(readings_1s):
        f += (x - f) * 1.0 / (60.0 + 1.0)
        ema[i] = f
    hist = ema[59::60]
    out = np.full(len(hist), np.nan)
    for k in range(len(hist)):
        n = min(k + 1, 21)
        if n < 8:
            continue
        y = hist[k - n + 1:k + 1]
        x = np.arange(n)
        out[k] = -np.polyfit(x, y, 1)[0] * 60.0
    return out


def step_test(p, op, du=0.10, minutes=300, pre=120, theta_min=0.0, quantize=False):
    """Duty u0 -> u0+du at t = 0 from steady state. Returns minutes, T (true, per minute), measured rate."""
    u0, rh, Troom = op["u0"], op["rh0"], op["Troom0"]
    # steady state at u0 (heater thermostat inactive above T_h)
    T = op["T0"]
    for _ in range(20000):
        T += dTdt(p, T, u0, Troom, rh)
    dt = 1 / 60
    total = (pre + minutes) * 60
    lag = int(round(theta_min * 60))
    Ts, rd = np.empty(total), np.empty(total)
    for i in range(total):
        u = u0 + (du if i - lag >= pre * 60 else 0.0)
        T += dTdt(p, T, u, Troom, rh) * dt
        Ts[i] = T
        rd[i] = np.round(T / 0.0625) * 0.0625 if quantize else T  # dynamics without the 0.0625 °C steps
    rate = firmware_rate(rd)
    t = np.arange(-pre, minutes) + 1
    return t, Ts[59::60], rate


def fit_fopdt(t, y, y0, du, window):
    """y - y0 ~ K*du*(1 - exp(-(t - theta)/tau)) for t > theta. Returns K, tau, theta, R^2."""
    m = (t >= 0) & (t <= window) & np.isfinite(y)
    tt, yy = t[m], y[m] - y0

    def model(v):
        K, tau, th = v
        return np.where(tt > th, K * du * (1 - np.exp(-(tt - th) / tau)), 0.0)

    K0 = yy[-1] / du if abs(yy[-1]) > 1e-9 else 1.0
    r = least_squares(lambda v: model(v) - yy, [K0, window / 4, 1.0],
                      bounds=([-np.inf, 0.1, 0.0], [np.inf, 5000.0, window / 2]))
    res = model(r.x) - yy
    r2 = 1 - np.sum(res ** 2) / np.sum((yy - yy.mean()) ** 2)
    return {"K": float(r.x[0]), "tau_min": float(r.x[1]), "theta_min": float(r.x[2]), "r2": float(r2)}


# ---------------------------------------------------------------- tuning rules
def simc(K, tau, theta, tau_c):
    kc = tau / (K * (tau_c + theta))
    ti = min(tau, 4 * (tau_c + theta))
    return kc, ti


def imc_pi(K, tau, theta, lam):
    kc = (tau + theta / 2) / (K * (lam + theta / 2))
    ti = tau + theta / 2
    return kc, ti


def equivalent_pid(kp, ti_s, k_outer):
    """The cascade (outer P on T, inner PI on the measured rate r = -dT/dt) written as one controller on T:
    duty = Kc*e + (Kc/Ti)*int(e) + Kc*Td*de/dt, with e = T - sp (hours)."""
    ti_h = ti_s / 3600
    kc = kp * (k_outer + 1 / ti_h)
    return {"Kc_pct_per_C": kc, "Ti_min": (ti_h + 1 / k_outer) * 60, "Td_min": 60 / (k_outer + 1 / ti_h)}


# ---------------------------------------------------------------- closed-loop replay
def build_replay(out: Path) -> Path:
    exe = out / ("fan_pi_replay.exe" if os.name == "nt" else "fan_pi_replay")
    src = HERE / "fan_pi_replay.cpp"
    if exe.exists() and exe.stat().st_mtime > max(src.stat().st_mtime, (FW_INCLUDE / "fan_control.h").stat().st_mtime):
        return exe
    if os.name == "nt":
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        vs = subprocess.run([str(vswhere), "-latest", "-products", "*", "-property", "installationPath"],
                            capture_output=True, text=True).stdout.strip()
        vcvars = Path(vs) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        cmd = (f'"{vcvars}" >nul && cl /nologo /std:c++17 /O2 /EHsc /utf-8 /I"{FW_INCLUDE}" '
               f'/Fe:"{exe}" /Fo:"{out}\\\\" "{src}"')
        subprocess.run(cmd, shell=True, check=True, stdout=subprocess.DEVNULL)
    else:
        subprocess.run(["g++", "-std=c++17", "-O2", f"-I{FW_INCLUDE}", "-o", str(exe), str(src)], check=True)
    return exe


def replay(exe, p, theta_min, day_df, T0, sp, kp, ti_s, k_outer, rate=0.5, tmp=Path("."), min_duty=MIN_DUTY):
    inp = tmp / "replay_in.csv"
    outp = tmp / "replay_out.csv"
    day_df[["Troom", "rh", "heater", "light", "ac"]].to_csv(inp, index=False, header=True, float_format="%.4f")
    args = [str(exe), str(inp), str(outp)] + [f"{p[k]:.8g}" for k in
                                              ("tau", "k_fan", "a", "k_ac", "q_heater", "T_h", "q_light", "b")]
    args += [f"{theta_min}", f"{T0}", f"{sp}", f"{rate}", f"{kp}", f"{int(ti_s)}", f"{k_outer}", str(min_duty), "0"]
    subprocess.run(args, check=True)
    r = pd.read_csv(outp)
    r.index = day_df.index
    return r


def metrics(r, sp, hyst=0.2):
    T, duty, st = r["T"], r["duty"], r["state"]
    on = st != 0
    starts = int(((st.shift(1) == 0) & (st != 0)).sum())
    above = (T - sp).clip(lower=0)
    first_on = np.flatnonzero(st.to_numpy() != 0)
    out = {"starts": starts, "overheat_Ch": float(above.sum() / 60),
           "minutes_above_sp_plus_0_3": int((T > sp + 0.3).sum()),
           "fan_on_minutes": int((st != 0).sum()), "mean_duty_when_on": float(duty[st != 0].mean()) if (st != 0).any() else 0.0,
           "duty_travel_pct": float(duty.diff().abs().sum()), "max_T": float(T.max())}
    if len(first_on):
        i0 = first_on[0]
        reach = np.flatnonzero((T.to_numpy()[i0:] <= sp + hyst))
        out["reach_min"] = int(reach[0]) if len(reach) else None
        if len(reach):
            after = T.iloc[i0 + reach[0]:]
            out["undershoot_C"] = float(max(0.0, sp - after.min()))
            out["overshoot_above_after_reach_C"] = float(max(0.0, after.max() - sp))
            fan_after = after[on.iloc[i0 + reach[0]:]]
            out["undershoot_fan_on_C"] = float(max(0.0, sp - fan_after.min())) if len(fan_after) else 0.0
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/dataset_1min.csv")
    ap.add_argument("--ident", default="tools/pi_tuning_out/ident.json")
    ap.add_argument("--out", default="tools/pi_tuning_out")
    ap.add_argument("--sp", type=float, nargs="+", default=[27.5, 28.5])
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ident = json.loads(Path(args.ident).read_text())
    p, op, th = ident["params"], ident["operating_point"], ident["theta_min"]

    # 1. virtual step tests: the nominal point and the high-gain corner (fan near min duty) for robustness
    steps = {}
    for name, u0 in (("u0", op["u0"]), ("min_duty", 0.40)):
        o = dict(op, u0=u0)
        t, T, rate = step_test(p, o, theta_min=th)
        base_T, base_r = T[t <= 0][-1], np.nanmean(rate[(t > -30) & (t <= 0)])
        fT = fit_fopdt(t, T, base_T, 10.0, 240)            # K in °C per % duty
        fr = fit_fopdt(t, rate, base_r, 10.0, 25)          # rise only: the rate then decays with tau
        steps[name] = {"u0": u0, "temperature": fT, "rate": fr, "t": t.tolist(), "T": T.tolist(),
                       "rate_meas": [None if not np.isfinite(x) else float(x) for x in rate]}
    hi = max((steps[k]["rate"] for k in steps), key=lambda f: abs(f["K"]))
    Kr = abs(hi["K"])                    # design on the highest plant gain of the two points: robust
    tau_r, th_r = hi["tau_min"], hi["theta_min"]

    # 2. tuning rules (inner loop in minutes; Kp in % per °C/h; k_outer in 1/h)
    rules = {"Hiện tại": dict(CURRENT)}
    for name, (kc, ti) in {"SIMC τc=θ": simc(Kr, tau_r, th_r, th_r), "SIMC τc=2θ": simc(Kr, tau_r, th_r, 2 * th_r),
                            "IMC λ=θ": imc_pi(Kr, tau_r, th_r, th_r)}.items():
        tc = 2 * th_r if "2θ" in name else th_r
        inner_cl_min = tc + th_r
        k_outer = 60 / (3 * inner_cl_min)    # temperature loop 3x slower than the closed inner loop
        rules[name] = {"kp_raw": kc, "kp": float(round(min(kc, 200.0), 1)), "ti_s": int(round(ti * 60)),
                       "k_outer": float(np.clip(round(k_outer, 1), 0.2, 20)), "inner_closed_loop_min": inner_cl_min}
    # Candidates checked in the replay (not tuning rules): a gentler outer loop, and a lower fan minimum
    rules["Đề xuất A: k_outer 2"] = {"kp": 20.0, "ti_s": 300, "k_outer": 2.0}
    rules["Đề xuất B: A + min duty 25 %"] = {"kp": 20.0, "ti_s": 300, "k_outer": 2.0, "min_duty": 25}
    for v in rules.values():
        v["equivalent_pid_on_T"] = equivalent_pid(v["kp"], v["ti_s"], v["k_outer"])
    # SIMC PI directly on duty -> T (single loop), for comparison with the cascade's equivalent PID
    fT = steps["min_duty"]["temperature"]
    th_T = max(fT["theta_min"], th) + 0.5        # + half the 60 s EMA (SIMC half rule)
    single = {k: simc(abs(fT["K"]), fT["tau_min"], th_T, tc_) for k, tc_ in (("τc=θ", th_T), ("τc=10 min", 10.0))}

    # model variants for robustness: the fan-curve exponent a is poorly identified (ident.json a_profile)
    variants = {"a=%.2g" % v["a"]: v["params"] for v in ident.get("a_profile", []) if v["a"] in (0.1, 0.3, 1.0)}
    variants = variants or {"ident": p}

    df, ok = load(args.csv)
    df["ac"] = df["ac"].fillna(0)
    exe = build_replay(out)
    results = []

    # 3a. standard scenario: hot room held constant, water starts 1 °C above the set point, 10 h
    n = 10 * 60
    idx = pd.date_range("2026-01-01", periods=n, freq="min", tz="UTC")
    for room in (31.0, 33.0):
        scen = pd.DataFrame({"Troom": room, "rh": op["rh0"], "heater": 1.0, "light": 1.0, "ac": 0.0}, index=idx)
        for vname, pv in variants.items():
            for sp in args.sp:
                for name, v in rules.items():
                    r = replay(exe, pv, th, scen, sp + 1.0, sp, v["kp"], v["ti_s"], v["k_outer"], tmp=out,
                               min_duty=v.get("min_duty", MIN_DUTY))
                    results.append({"case": f"phòng {room:.0f} °C", "model": vname, "sp": sp, "setting": name,
                                    **metrics(r, sp)})

    # 3b. real days 12:00-24:00: logged room, humidity, heater, lamp, AC
    local = df.index.tz_convert(LOCAL_TZ)
    used_days = []
    for day in sorted(set(local.normalize())):
        m = (local >= day + pd.Timedelta(hours=12)) & (local < day + pd.Timedelta(hours=24))
        d = df.loc[m, ["T", "Troom", "rh", "heater", "light", "ac"]]
        if len(d) < 11 * 60 or d["Troom"].notna().mean() < 0.9 or d["T"].notna().mean() < 0.9:
            continue
        used_days.append(str(day.date()))
        d = d.interpolate(limit_direction="both")
        for vname, pv in variants.items():
            for sp in args.sp:
                for name, v in rules.items():
                    r = replay(exe, pv, th, d, float(d["T"].iloc[0]), sp, v["kp"], v["ti_s"], v["k_outer"], tmp=out,
                               min_duty=v.get("min_duty", MIN_DUTY))
                    results.append({"case": "ngày " + str(day.date()), "model": vname, "sp": sp, "setting": name,
                                    **metrics(r, sp)})
    res = pd.DataFrame(results)
    res["kind"] = np.where(res["case"].str.startswith("ngày"), "ngày thật", res["case"])
    summary = res.groupby(["kind", "model", "sp", "setting"]).agg(
        cases=("case", "nunique"), starts=("starts", "mean"), overheat_Ch=("overheat_Ch", "mean"),
        reach_min=("reach_min", "mean"), undershoot_fan_on=("undershoot_fan_on_C", "mean"),
        overshoot_after=("overshoot_above_after_reach_C", "mean"), fan_on_min=("fan_on_minutes", "mean"),
        duty_on=("mean_duty_when_on", "mean"), travel=("duty_travel_pct", "mean")).round(3)
    res.to_csv(out / "replay_by_case.csv", index=False)
    summary.to_csv(out / "replay_summary.csv")
    (out / "tuning.json").write_text(json.dumps({
        "operating_point": op, "theta_fan_min": th, "real_days": used_days,
        "step_tests": {k: {kk: vv for kk, vv in v.items() if kk in ("u0", "temperature", "rate")} for k, v in steps.items()},
        "inner_plant_used": {"K_C_per_h_per_pct": Kr, "tau_min": tau_r, "theta_min": th_r},
        "rules": rules, "single_loop_simc_on_T": {k: {"Kc_pct_per_C": a, "Ti_min": b} for k, (a, b) in single.items()},
        "replay_summary": json.loads(summary.reset_index().to_json(orient="records"))}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    print(json.dumps({"steps": {k: {"temperature": v["temperature"], "rate": v["rate"]} for k, v in steps.items()},
                      "rules": rules, "single": single, "days": used_days}, indent=2, ensure_ascii=False))
    print(summary.to_string())

    # figures
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.4))
    for name, v in steps.items():
        t = np.array(v["t"])
        lab = f"u0 = {v['u0'] * 100:.0f} %"
        ax[0].plot(t, np.array(v["T"]) - v["T"][int(np.flatnonzero(t <= 0)[-1])], label=lab)
        r = np.array([np.nan if x is None else x for x in v["rate_meas"]], dtype=float)
        ax[1].plot(t, r - np.nanmean(r[(t > -30) & (t <= 0)]), label=lab)
        for a_, key, win in ((ax[0], "temperature", 240), (ax[1], "rate", 25)):
            f = v[key]
            tt = np.linspace(0, win, 200)
            a_.plot(tt, np.where(tt > f["theta_min"], f["K"] * 10 * (1 - np.exp(-(tt - f["theta_min"]) / f["tau_min"])), 0),
                    ls="--", lw=0.9, color="#555")
    ax[0].set_title("Nhiệt độ nước khi duty +10 %")
    ax[0].set_xlabel("phút")
    ax[0].set_ylabel("ΔT (°C)")
    ax[1].set_title("Tốc độ làm mát firmware đo được")
    ax[1].set_xlabel("phút")
    ax[1].set_ylabel("Δ tốc độ (°C/giờ)")
    ax[1].set_xlim(-10, 90)
    for a_ in ax:
        a_.grid(alpha=0.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "step_fopdt.png", dpi=200)
    plt.close(fig)

    # closed loop: standard scenario (room 31 °C, start 1 °C above sp 28.5), nominal model
    pv = variants.get("a=0.3", p)
    scen = pd.DataFrame({"Troom": 31.0, "rh": op["rh0"], "heater": 1.0, "light": 1.0, "ac": 0.0},
                        index=pd.date_range("2026-01-01", periods=8 * 60, freq="min", tz="UTC"))
    fig, ax = plt.subplots(2, 1, figsize=(9, 5), sharex=True)
    for name in ("Hiện tại", "SIMC τc=2θ", "IMC λ=θ", "Đề xuất B: A + min duty 25 %"):
        v = rules[name]
        r = replay(exe, pv, th, scen, 29.5, 28.5, v["kp"], v["ti_s"], v["k_outer"], tmp=out,
                   min_duty=v.get("min_duty", MIN_DUTY))
        h = np.arange(len(r)) / 60
        lab = f"{name} (Kp {v['kp']:g}, Ti {v['ti_s']} s, k_outer {v['k_outer']:g})"
        ax[0].plot(h, r["T"], lw=1.1, label=lab)
        ax[1].plot(h, r["duty"], lw=0.9)
    ax[0].axhline(28.5, color="#999", ls="--", lw=0.8)
    ax[0].set_ylabel("Nhiệt độ nước (°C)")
    ax[0].legend(fontsize=7)
    ax[1].set_ylabel("Duty quạt (%)")
    ax[1].set_xlabel("giờ (phòng 31 °C, điểm đặt 28,5 °C)")
    for a_ in ax:
        a_.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "closed_loop.png", dpi=200)
    plt.close(fig)
    return 0


if __name__ == "__main__":
    sys.exit(main())
