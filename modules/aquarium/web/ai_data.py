"""Read-only view of the aqua-ai data on the Pi (mounted at /hub/aqua-ai/data): the files the old download page on
port 8090 offered, the current model and last prediction, and a date-range export / chart of the 1-minute dataset.

Nothing here writes to that folder. Only the files listed by files() can be downloaded (never .env or the HA DB).
Times in the CSVs are UTC; the page works in local dates (TZ, Asia/Ho_Chi_Minh by default).
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path

FIXED = ["dataset_1min.csv", "model.json", "last_prediction.json", "predictions.csv", "test_prediction.png",
         "train_last.log"]
TYPES = {".csv": "text/csv; charset=utf-8", ".json": "application/json", ".png": "image/png",
         ".log": "text/plain; charset=utf-8"}
MAX_DAYS = 62          # one export or chart covers at most this many days
CHART_POINTS = 720     # the chart gets at most this many points (averaged buckets)


class AiData:
    def __init__(self, data_dir: str, tz: tzinfo):
        self.dir, self.tz = Path(data_dir), tz

    # ------------------------------------------------------------------ files
    def files(self) -> list[Path]:
        if not self.dir.is_dir():
            return []
        out = [self.dir / n for n in FIXED if (self.dir / n).is_file()]
        out += sorted((self.dir / "archive").glob("*.csv"))
        return out

    def resolve(self, rel: str) -> Path | None:
        """The file for a download link, or None when it is not one of files()."""
        try:
            wanted = (self.dir / rel).resolve()
        except (OSError, ValueError):
            return None
        return wanted if wanted in {p.resolve() for p in self.files()} else None

    def listing(self) -> list[dict]:
        out = []
        for p in self.files():
            st = p.stat()
            out.append({"path": p.relative_to(self.dir).as_posix(), "size": st.st_size,
                        "modified": datetime.fromtimestamp(st.st_mtime, self.tz).strftime("%d/%m %H:%M"),
                        "info": self._csv_info(p) if p.suffix == ".csv" else ""})
        return out

    @staticmethod
    def _first_last(p: Path) -> tuple[str, str, int] | None:
        """First and last time stamp (first column) and the row count of a CSV with a header."""
        try:
            with p.open(encoding="utf-8", errors="ignore") as f:
                next(f)
                first = f.readline().split(",", 1)[0]
                n = 1 + sum(1 for _ in f)
            with p.open("rb") as f:
                f.seek(max(0, p.stat().st_size - 300))
                last = f.read().decode(errors="ignore").strip().splitlines()[-1].split(",", 1)[0]
            return (first, last, n) if first else None
        except (StopIteration, OSError, IndexError):
            return None

    def _csv_info(self, p: Path) -> str:
        fl = self._first_last(p)
        return f"{fl[2]} dòng, {self._local(fl[0])} → {self._local(fl[1])}" if fl else ""

    def _local(self, stamp: str) -> str:
        try:
            return datetime.fromisoformat(stamp).astimezone(self.tz).strftime("%d/%m/%Y %H:%M")
        except ValueError:
            return stamp[:16]

    # ------------------------------------------------------------ model state
    def summary(self) -> dict:
        model = last = None
        mp, lp = self.dir / "model.json", self.dir / "last_prediction.json"
        if mp.is_file():
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
                test = m.get("metrics", {}).get("test", {})
                model = {"trained_at": m.get("trained_at", ""), "train_samples": m.get("train_samples", 0),
                         "rmse_60m": test.get("rmse_60m"), "baseline_rmse_60m": test.get("baseline_rmse_60m"),
                         "params": {k: v for k, v in m.get("params", {}).items() if isinstance(v, (int, float))}}
            except (OSError, ValueError):
                model = None
        if lp.is_file():
            try:
                last = json.loads(lp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                last = None
        span = self.dataset_span()
        return {"available": self.dir.is_dir(), "model": model, "last": last,
                "plot": (self.dir / "test_prediction.png").is_file(), "files": self.listing(),
                "dataset": {"first": span[0].isoformat() if span else None,
                            "last": span[1].isoformat() if span else None}}

    # -------------------------------------------------------------- dataset
    def dataset_span(self) -> tuple[date, date] | None:
        """Local first and last day of dataset_1min.csv."""
        fl = self._first_last(self.dir / "dataset_1min.csv") if (self.dir / "dataset_1min.csv").is_file() else None
        try:
            return (datetime.fromisoformat(fl[0]).astimezone(self.tz).date(),
                    datetime.fromisoformat(fl[1]).astimezone(self.tz).date()) if fl else None
        except ValueError:
            return None

    def window(self, start: str, end: str) -> tuple[datetime, datetime]:
        """Local dates (YYYY-MM-DD, both included) -> UTC [from, to). Raises ValueError for bad input."""
        try:
            d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
        except (TypeError, ValueError):
            raise ValueError("Ngày phải có dạng YYYY-MM-DD") from None
        if d1 < d0:
            raise ValueError("Ngày kết thúc phải sau ngày bắt đầu")
        if (d1 - d0).days + 1 > MAX_DAYS:
            raise ValueError(f"Chọn tối đa {MAX_DAYS} ngày một lần")
        t0 = datetime(d0.year, d0.month, d0.day, tzinfo=self.tz).astimezone(timezone.utc)
        t1 = (datetime(d1.year, d1.month, d1.day, tzinfo=self.tz) + timedelta(days=1)).astimezone(timezone.utc)
        return t0, t1

    def rows(self, start: str, end: str):
        """(header, rows) of dataset_1min.csv inside the local-date window; the time column becomes local time."""
        t0, t1 = self.window(start, end)
        p = self.dir / "dataset_1min.csv"
        if not p.is_file():
            raise FileNotFoundError("Chưa có dataset_1min.csv (aqua-ai chưa huấn luyện lần nào)")
        with p.open(encoding="utf-8", newline="") as f:
            r = csv.reader(f)
            header = next(r)
            header[0] = "time_local"
            out = []
            for row in r:
                try:
                    t = datetime.fromisoformat(row[0])
                except (ValueError, IndexError):
                    continue
                if t0 <= t < t1:
                    out.append([t.astimezone(self.tz).strftime("%Y-%m-%d %H:%M")] + row[1:])
        return header, out

    def export_csv(self, start: str, end: str) -> str:
        header, rows = self.rows(start, end)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
        return buf.getvalue()

    def series(self, start: str, end: str) -> dict:
        """Water and room temperature for the chart, averaged into at most CHART_POINTS buckets."""
        header, rows = self.rows(start, end)
        iT, iR = header.index("T"), (header.index("Troom") if "Troom" in header else None)
        step = max(1, math.ceil(len(rows) / CHART_POINTS))
        pts = []
        for k in range(0, len(rows), step):
            chunk = rows[k:k + step]
            pts.append([chunk[0][0], _mean(r[iT] for r in chunk), _mean(r[iR] for r in chunk) if iR else None])
        return {"rows": len(rows), "step_min": step, "points": pts}


def _mean(values) -> float | None:
    xs = []
    for v in values:
        try:
            xs.append(float(v))
        except (TypeError, ValueError):
            pass
    return round(sum(xs) / len(xs), 3) if xs else None


def content_type(p: Path) -> str:
    return TYPES.get(p.suffix, "application/octet-stream")


def stamp() -> str:
    return time.strftime("%Y%m%d")
