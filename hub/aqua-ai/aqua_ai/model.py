"""Grey-box heat balance of the tank, simulated with 1-minute Euler steps.

    dT/dt = (Troom - T)/tau + k_ac * ac * (Troom - T) - k_fan * u^a * (1 - rh)
            + q_heater * heater * s(T) + q_light * light + b                                          [°C/min]
    s(T)  = clip((T_h - T)/BAND + 1/2, 0, 1)

The heater has its own thermostat: its socket stays on, and the element heats only below its set point T_h
(the sawtooth around 27 °C at night). s(T) is that thermostat as a smooth proportional band of BAND °C,
which keeps the fit differentiable; the on/off cycles themselves (period ~40 min) are not modelled.
tau: thermal time constant to the room air (min); k_fan: evaporative cooling of the fan at full duty in dry air;
a: shape of the fan curve; q_heater: heater power when on; q_light: lamp heat; b: constant heat
(pumps, filter, CO2 pump, bias of the room sensor). ac (0/1, from data.add_ac): the room air conditioner runs;
its airflow couples the water faster to the room air, k_ac on top of 1/tau. train.py keeps k_ac only when it
improves the cross-validation. Parameters the data cannot identify are frozen.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

INPUTS = ["Troom", "rh", "u", "heater", "light", "ac"]
NAMES = ["tau", "k_ac", "k_fan", "a", "q_heater", "T_h", "q_light", "b"]
BAND = 0.3
INITIAL = {"tau": 300.0, "k_ac": 0.005, "k_fan": 0.01, "a": 1.0, "q_heater": 0.02, "T_h": 27.0, "q_light": 0.001, "b": 0.0}
LOWER = {"tau": 10.0, "k_ac": 0.0, "k_fan": 0.0, "a": 0.3, "q_heater": 0.0, "T_h": 18.0, "q_light": 0.0, "b": -0.2}
UPPER = {"tau": 5000.0, "k_ac": 0.2, "k_fan": 0.5, "a": 3.0, "q_heater": 0.5, "T_h": 32.0, "q_light": 0.2, "b": 0.2}


@dataclass
class Model:
    params: dict
    frozen: dict = field(default_factory=dict)   # name -> reason
    metrics: dict = field(default_factory=dict)
    trained_at: str = ""
    train_samples: int = 0
    notes: list = field(default_factory=list)

    def save(self, path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path) -> "Model":
        m = cls(**json.loads(path.read_text()))
        m.params.setdefault("k_ac", 0.0)   # models trained before the AC term
        return m


def simulate(theta: dict, T0: np.ndarray, X: np.ndarray) -> np.ndarray:
    """T0: (N,) start temperatures. X: (N, H, 6) inputs per minute (columns of INPUTS).
    Returns (N, H+1) simulated water temperature, column 0 = T0."""
    N, H, _ = X.shape
    out = np.empty((N, H + 1))
    out[:, 0] = T0
    T = T0.astype(float).copy()
    for h in range(H):
        Troom, rh, u, heater, light, ac = (X[:, h, i] for i in range(6))
        dT = ((Troom - T) * (1.0 / theta["tau"] + theta.get("k_ac", 0.0) * ac)
              - theta["k_fan"] * np.power(np.clip(u, 0, 1), theta["a"]) * (1 - rh)
              + theta["q_heater"] * heater * np.clip((theta["T_h"] - T) / BAND + 0.5, 0.0, 1.0)
              + theta["q_light"] * light + theta["b"])
        T = T + dT
        out[:, h + 1] = T
    return out


def windows(df: pd.DataFrame, ok: pd.Series, horizon: int, stride: int):
    """All runs of horizon+1 consecutive usable minutes, starting every `stride` minutes.
    Returns (starts index, T measured (N, H+1), X (N, H, 5))."""
    okv = ok.to_numpy()
    run = np.zeros(len(okv), dtype=int)       # length of usable run ending at i
    c = 0
    for i, v in enumerate(okv):
        c = c + 1 if v else 0
        run[i] = c
    ends = np.nonzero(run >= horizon + 1)[0]
    starts = ends - horizon
    starts = starts[(starts % stride) == 0]
    T = df["T"].to_numpy()
    X = df[INPUTS].to_numpy()
    idx = starts[:, None] + np.arange(horizon + 1)[None, :]
    return df.index[starts], T[idx], X[idx[:, :-1]]


def fit(train: pd.DataFrame, ok: pd.Series, horizon: int = 60, stride: int = 10, use_ac: bool = True) -> Model:
    frozen: dict = {}
    notes: list = []
    tr = train[ok]
    if not use_ac:
        frozen["k_ac"] = "biến thể không có hệ số máy lạnh (không cải thiện kiểm định chéo)"
    elif tr["ac"].mean() < 0.02:
        frozen["k_ac"] = "máy lạnh gần như không bật trong dữ liệu train"
    u = tr["u"]
    if (u > 0.05).mean() < 0.05 or u.max() - u.min() < 0.2:
        frozen["k_fan"] = "quạt gần như không chạy trong dữ liệu train"
        frozen["a"] = "quạt gần như không chạy"
    elif u.round(1).nunique() < 3:
        frozen["a"] = "quạt chỉ có < 3 mức duty, dùng g(u) tuyến tính"
    if tr["heater"].max() < 0.5:
        frozen["q_heater"] = "ổ cắm sưởi luôn tắt trong dữ liệu train"
        frozen["T_h"] = "ổ cắm sưởi luôn tắt"
    elif tr["heater"].min() > 0.5:
        notes.append("ổ cắm sưởi luôn bật: công suất và ngưỡng T_h học từ chu kỳ thermostat của sưởi")
    if tr["light"].std() < 0.05:
        frozen["q_light"] = "đèn luôn " + ("bật" if tr["light"].mean() > 0.5 else "tắt") + " trong dữ liệu train, gộp vào b"
    theta0 = dict(INITIAL)
    for name in frozen:
        theta0[name] = {"a": 1.0, "T_h": 0.0}.get(name, 0.0)
    free = [n for n in NAMES if n not in frozen]

    _, Tm, X = windows(train, ok, horizon, stride)
    if len(Tm) < 10:
        raise SystemExit(f"too little data: {len(Tm)} windows of {horizon + 1} usable minutes")

    def residual(v):
        theta = dict(theta0)
        theta.update(zip(free, v))
        return (simulate(theta, Tm[:, 0], X)[:, 1:] - Tm[:, 1:]).ravel()

    res = least_squares(residual, [theta0[n] for n in free],
                        bounds=([LOWER[n] for n in free], [UPPER[n] for n in free]),
                        x_scale=[{"tau": 100.0, "T_h": 1.0}.get(n, max(abs(theta0[n]), 0.01)) for n in free])
    theta = dict(theta0)
    theta.update(zip(free, map(float, res.x)))
    # parameters stuck at a bound are reported: the data pushes them outside the physical range
    for n in free:
        if np.isclose(theta[n], LOWER[n]) or np.isclose(theta[n], UPPER[n]):
            notes.append(f"{n} chạm biên ({theta[n]:.4g}), dữ liệu chưa đủ để xác định")
    return Model(params=theta, frozen=frozen, trained_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                 train_samples=int(ok.sum()), notes=notes)


def evaluate(model: Model, df: pd.DataFrame, ok: pd.Series, horizons=(15, 30, 60), stride: int = 5) -> dict:
    out = {}
    H = max(horizons)
    starts, Tm, X = windows(df, ok, H, stride)
    if len(Tm) == 0:
        return {"windows": 0}
    sim = simulate(model.params, Tm[:, 0], X)
    for h in horizons:
        out[f"rmse_{h}m"] = float(np.sqrt(np.mean((sim[:, h] - Tm[:, h]) ** 2)))
        out[f"baseline_rmse_{h}m"] = float(np.sqrt(np.mean((Tm[:, 0] - Tm[:, h]) ** 2)))
    out["windows"] = int(len(Tm))
    return out


def predict_ahead(model: Model, T_now: float, inputs_now: dict, minutes: int = 60,
                  room_forecast: np.ndarray | None = None) -> np.ndarray:
    X = np.tile(np.array([inputs_now[c] for c in INPUTS], dtype=float), (1, minutes, 1))
    if room_forecast is not None and np.all(np.isfinite(room_forecast)):
        X[0, :, 0] = room_forecast[:minutes]
    return simulate(model.params, np.array([T_now]), X)[0]


ROOM_TAU_MIN = 20.0       # the room trend fades out with this time constant
ROOM_MAX_SLOPE = 0.15     # °C/min: steeper than any air conditioner seen; a sensor glitch otherwise


def room_path(recent: np.ndarray, minutes: int) -> np.ndarray:
    """Forecast of the room temperature for the next `minutes` from the last ~20 one-minute readings:
    the current linear trend, damped:  Troom(t+h) = Troom(t) + s * tau_r * (1 - exp(-h / tau_r)).
    With the air conditioner just switched on the room keeps falling for a while and then levels off."""
    recent = np.asarray(recent, dtype=float)
    recent = recent[np.isfinite(recent)]
    if len(recent) == 0:
        return np.full(minutes, np.nan)
    now = recent[-1]
    if len(recent) < 10:
        return np.full(minutes, now)
    x = np.arange(len(recent))
    slope = float(np.clip(np.polyfit(x, recent, 1)[0], -ROOM_MAX_SLOPE, ROOM_MAX_SLOPE))
    h = np.arange(1, minutes + 1)
    return now + slope * ROOM_TAU_MIN * (1 - np.exp(-h / ROOM_TAU_MIN))


def evaluate_online(model: Model, df: pd.DataFrame, ok: pd.Series, horizons=(30, 60), stride: int = 5,
                    room: str = "forecast") -> dict:
    """What predict.py can really do: inputs known only up to the start. Fan, RH, sockets, ac held;
    the room temperature either held ("held") or forecast with room_path ("forecast")."""
    H = max(horizons)
    starts, Tm, X = windows(df, ok, H, stride)
    if len(Tm) == 0:
        return {"windows": 0}
    pos = df.index.get_indexer(starts)
    troom = df["Troom"].to_numpy()
    Xh = np.repeat(X[:, :1, :], H, axis=1)
    if room == "forecast":
        for k, p in enumerate(pos):
            Xh[k, :, 0] = room_path(troom[max(0, p - 19):p + 1], H)
    sim = simulate(model.params, Tm[:, 0], Xh)
    out = {}
    for h in horizons:
        out[f"rmse_{h}m"] = float(np.sqrt(np.mean((sim[:, h] - Tm[:, h]) ** 2)))
        out[f"baseline_rmse_{h}m"] = float(np.sqrt(np.mean((Tm[:, 0] - Tm[:, h]) ** 2)))
    out["windows"] = int(len(Tm))
    return out
