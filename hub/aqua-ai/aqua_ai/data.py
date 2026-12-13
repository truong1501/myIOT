"""Read Home Assistant recorder history (SQLite, read-only) into a 1-minute dataset.

Columns: T (water °C), Troom (°C), rh (0-1), u (fan duty 0-1), heater (0/1), light (0/1).
"""
from __future__ import annotations

import sqlite3
import time

import numpy as np
import pandas as pd

from .config import Config

WATER_RANGE = (5.0, 40.0)     # DS18B20 error values (-127, 85) fall outside
MAX_STEP_C_PER_MIN = 0.5      # a bigger 1-minute change is a sensor glitch, not physics
# HA records a state only when it changes, so a steady value must be held. Minutes a value is held at most;
# an "unavailable" state always ends the hold (the node went offline).
HOLD_WATER = 60     # DS18B20 jitters by 0.0625 °C, so a real reading changes well within an hour
HOLD_ROOM = 180     # room air changes slowly; Jarvis's DHT22 can stay on one value for hours
HOLD_FAN = 24 * 60  # a fixed fan duty (often 0 %) produces no new state at all


def connect(path: str) -> sqlite3.Connection:
    # mode=ro never writes the database; WAL readers still need the -shm file, so run as root (sudo).
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        con.execute("select 1 from states_meta limit 1")
        return con
    except sqlite3.OperationalError as exc:
        raise SystemExit(f"cannot read HA database {path}: {exc} (run with sudo, see README)") from None


def read_states(con: sqlite3.Connection, entity: str, since_ts: float) -> pd.Series:
    """Raw state changes of one entity as a float Series indexed by UTC time. unavailable/unknown -> NaN."""
    rows = con.execute(
        "select s.last_updated_ts, s.state from states s join states_meta m on s.metadata_id = m.metadata_id "
        "where m.entity_id = ? and s.last_updated_ts >= ? order by s.last_updated_ts", (entity, since_ts)).fetchall()
    if not rows:
        return pd.Series(dtype=float)
    ts = pd.to_datetime([r[0] for r in rows], unit="s", utc=True)
    vals = []
    for _, state in rows:
        if state == "on":
            vals.append(1.0)
        elif state == "off":
            vals.append(0.0)
        else:
            try:
                vals.append(float(state))
            except (TypeError, ValueError):
                vals.append(np.nan)
    return pd.Series(vals, index=ts).groupby(level=0).last()


def to_minutes(raw: pd.Series, index: pd.DatetimeIndex, hold_min: int | None) -> pd.Series:
    """Last value in each minute, held (forward filled) for at most hold_min minutes (None: until the next state).
    For sensors (hold_min set) an unavailable state stops the hold, so offline periods stay empty.
    For switches (hold_min None) unavailable is skipped and the last known state is kept."""
    if raw.empty:
        return pd.Series(np.nan, index=index)
    if hold_min is None:
        raw = raw.dropna()
    sentinel = -1.0e9
    per_min = raw.fillna(sentinel).resample("1min").last()
    per_min = per_min.reindex(per_min.index.union(index)).ffill(limit=hold_min)
    per_min[per_min == sentinel] = np.nan
    return per_min.reindex(index)


def combine(cfg_entities: list[str], con, since_ts, index, hold_min, valid=None) -> pd.Series:
    """Several entity ids for one quantity (old board *_3 and new board): the later id wins where both exist."""
    out = pd.Series(np.nan, index=index)
    for entity in cfg_entities:
        raw = read_states(con, entity, since_ts)
        if valid is not None and not raw.empty:
            raw = raw.where((raw >= valid[0]) & (raw <= valid[1]))
        series = to_minutes(raw, index, hold_min)
        out = series.combine_first(out)
    return out


def load_dataset(cfg: Config, days: float | None = None, con: sqlite3.Connection | None = None) -> pd.DataFrame:
    days = cfg.history_days if days is None else days
    con = con or connect(cfg.ha_db)
    since = time.time() - days * 86400
    end = pd.Timestamp.now(tz="UTC").floor("1min")
    index = pd.date_range(pd.Timestamp(since, unit="s", tz="UTC").ceil("1min"), end, freq="1min")
    df = pd.DataFrame(index=index)
    df["T"] = combine(cfg.water_entities, con, since, index, HOLD_WATER, WATER_RANGE)
    df["Troom"] = combine(cfg.room_temp_entities, con, since, index, HOLD_ROOM, (0, 50))
    df["rh"] = combine(cfg.room_rh_entities, con, since, index, HOLD_ROOM, (1, 100)) / 100.0
    df["u"] = combine(cfg.fan_entities, con, since, index, HOLD_FAN, (0, 100)) / 100.0
    df["heater"] = combine(cfg.heater_entities, con, since, index, None)
    df["light"] = combine(cfg.light_entities, con, since, index, None)
    # glitches: a jump bigger than physics allows is removed (both neighbours of a spike)
    step = df["T"].diff().abs()
    df.loc[step > MAX_STEP_C_PER_MIN, "T"] = np.nan
    return df


def usable(df: pd.DataFrame) -> pd.Series:
    """Rows where every model input is present. Switches with no history are assumed off (column of 0)."""
    req = ["T", "Troom", "rh", "u"]
    return df[req].notna().all(axis=1)


# --- air conditioner ------------------------------------------------------------------------------------------
# The room AC is not in Home Assistant. It is recognised from its signature in the Jarvis DHT22 readings:
# it dries the air (RH falls from ~0.62-0.68 to ~0.45-0.50) and the room cools fast when it starts.
# If an input_boolean (default input_boolean.may_lanh) exists, ticking it by hand overrides the guess.
AC_RH_BELOW = 0.53            # relative humidity (0-1) under which the AC is assumed on
AC_ROOM_SLOPE = -0.03         # °C/min over 20 min: the room cooling this fast = AC just started


def room_slope(room: pd.Series, window: int = 20) -> pd.Series:
    """Least-squares slope (°C/min) of the room temperature over the last `window` minutes, vectorised."""
    x = pd.Series(np.arange(len(room), dtype=float), index=room.index).where(room.notna())
    r = lambda s: s.rolling(window, min_periods=window // 2).mean()
    var = r(x * x) - r(x) ** 2
    return (r(x * room) - r(x) * r(room)) / var.where(var > 0)


def add_ac(df: pd.DataFrame, cfg: Config, con: sqlite3.Connection | None = None) -> str:
    """Adds df["ac"] (0/1). Returns the source: "label" (input_boolean) or "heuristic"."""
    slope = room_slope(df["Troom"])
    guess = ((df["rh"] < cfg.ac_rh_below) | (slope < AC_ROOM_SLOPE)).astype(float)
    df["ac"] = guess
    if con is not None and cfg.ac_entity:
        since = df.index[0].timestamp()
        raw = read_states(con, cfg.ac_entity, since - 7 * 86400)
        if not raw.dropna().empty:
            label = to_minutes(raw, df.index, None)
            df["ac"] = label.combine_first(guess)
            return "label"
    return "heuristic"


# --- own archive (HA keeps only 7 days) -----------------------------------------------------------------------
ARCHIVE_COLUMNS = ["T", "Troom", "rh", "u", "heater", "light"]


def update_archive(df: pd.DataFrame, folder) -> int:
    """Writes the 1-minute rows into data/archive/YYYY-MM.csv (UTC timestamps). Values read from HA now win over
    what the archive had for the same minute; minutes HA has already purged are kept. Returns rows written."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = 0
    new = df[ARCHIVE_COLUMNS].dropna(how="all", subset=["T", "Troom", "rh", "u"])
    for month, part in new.groupby(new.index.strftime("%Y-%m")):
        path = folder / f"{month}.csv"
        if path.exists():
            old = pd.read_csv(path, index_col=0, parse_dates=True)
            part = part.combine_first(old)
        part = part[~part.index.duplicated(keep="last")].sort_index()
        part.to_csv(path, float_format="%.4f")
        rows += len(part)
    return rows


def load_archive(folder, since: pd.Timestamp | None = None) -> pd.DataFrame:
    parts = [pd.read_csv(p, index_col=0, parse_dates=True) for p in sorted(folder.glob("*.csv"))]
    if not parts:
        return pd.DataFrame(columns=ARCHIVE_COLUMNS)
    out = pd.concat(parts).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    return out[out.index >= since] if since is not None else out


def merge_with_archive(df_ha: pd.DataFrame, archive: pd.DataFrame) -> pd.DataFrame:
    """HA history (fresh) on top of the archive (older than HA's 7 days), on one continuous 1-minute index."""
    if archive.empty:
        return df_ha
    merged = df_ha[ARCHIVE_COLUMNS].combine_first(archive[ARCHIVE_COLUMNS])
    index = pd.date_range(merged.index.min(), merged.index.max(), freq="1min")
    return merged.reindex(index)


def fill_short_gaps(df: pd.DataFrame) -> pd.DataFrame:
    """Bridges the short holes a node reboot (OTA, Wi-Fi) leaves, by linear interpolation between readings:
    room air up to 20 min (it moves slowly), water up to 5 min. Longer gaps stay empty."""
    df["Troom"] = df["Troom"].interpolate(limit=20, limit_area="inside")
    df["rh"] = df["rh"].interpolate(limit=20, limit_area="inside")
    df["T"] = df["T"].interpolate(limit=5, limit_area="inside")
    return df
