#!/usr/bin/env python3
"""Small read-only download page for the aqua-ai data (LAN only): archive CSVs, dataset, model, test plot.

    .venv/bin/python web.py                       # binds AQUA_AI_WEB_BIND (default 127.0.0.1):AQUA_AI_WEB_PORT (8090)
The Mac script tinyml/train_and_ota.sh downloads dataset_1min.csv from here.
Optional AQUA_AI_WEB_TOKEN in .env: then every request needs ?token=... (or header X-Token).
"""
from __future__ import annotations

import html
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from aqua_ai import config

CFG = config.load()
DATA = CFG.data_dir.resolve()
ENV = {**config._load_env_file(config.ROOT / ".env"),
       **{k: v for k, v in os.environ.items() if k.startswith("AQUA_AI_WEB_")}}
TOKEN = ENV.get("AQUA_AI_WEB_TOKEN", "")
BIND = ENV.get("AQUA_AI_WEB_BIND", "127.0.0.1")
PORT = int(ENV.get("AQUA_AI_WEB_PORT", "8090"))
TYPES = {".csv": "text/csv; charset=utf-8", ".json": "application/json", ".png": "image/png", ".log": "text/plain; charset=utf-8"}
# Only these files are served; nothing else in data/ (and never the HA database or .env).
FIXED = ["dataset_1min.csv", "model.json", "last_prediction.json", "predictions.csv", "test_prediction.png", "train_last.log"]


def files() -> list[Path]:
    out = [DATA / name for name in FIXED if (DATA / name).is_file()]
    out += sorted((DATA / "archive").glob("*.csv"))
    return out


def csv_summary(path: Path) -> str:
    try:
        with path.open() as f:
            next(f)
            first = f.readline().split(",", 1)[0]
            n = 1 + sum(1 for _ in f)
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 200))
            last = f.read().decode(errors="ignore").strip().splitlines()[-1].split(",", 1)[0]
        return f"{n} dòng, {first[:16]} → {last[:16]} (UTC)"
    except (StopIteration, OSError, IndexError):
        return ""


def page() -> str:
    rows = []
    tok = f"?token={quote(TOKEN)}" if TOKEN else ""
    for p in files():
        rel = p.relative_to(DATA).as_posix()
        size = p.stat().st_size
        info = csv_summary(p) if p.suffix == ".csv" else ""
        mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))
        rows.append(f"<tr><td><a href='/files/{quote(rel)}{tok}'>{html.escape(rel)}</a></td>"
                    f"<td>{size / 1024:.1f} KB</td><td>{mtime}</td><td>{html.escape(info)}</td></tr>")
    model_html = "<p>Chưa có mô hình.</p>"
    if CFG.model_path.is_file():
        m = json.loads(CFG.model_path.read_text())
        params = "".join(f"<tr><td>{html.escape(k)}</td><td>{v:.4g}</td></tr>" for k, v in m["params"].items())
        t = m.get("metrics", {}).get("test", {})
        model_html = (f"<p>Huấn luyện lúc {html.escape(m.get('trained_at', ''))}, {m.get('train_samples', 0)} phút dữ liệu."
                      f" RMSE dự đoán 60 phút trên ngày test: <b>{t.get('rmse_60m', float('nan')):.3f} °C</b>"
                      f" (giữ nguyên: {t.get('baseline_rmse_60m', float('nan')):.3f} °C).</p>"
                      f"<table>{params}</table>")
    last = ""
    lp = DATA / "last_prediction.json"
    if lp.is_file():
        j = json.loads(lp.read_text())
        last = (f"<p>Dự đoán gần nhất ({html.escape(str(j.get('ai_predicted_at', '')))}): nước {j.get('ai_temp_now')} °C → "
                f"{j.get('ai_pred_temp_30m')} °C sau 30 phút, {j.get('ai_pred_temp_60m')} °C sau 60 phút."
                f" Bất thường: {'CÓ — ' + html.escape(j.get('ai_anomaly_reason', '')) if j.get('ai_anomaly') else 'không'}.</p>")
    img = f"<img src='/files/test_prediction.png{tok}' alt='test' style='max-width:100%'>" if (DATA / "test_prediction.png").is_file() else ""
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>aqua-ai: dữ liệu</title>
<style>body{{font-family:system-ui,sans-serif;max-width:960px;margin:2em auto;padding:0 1em;color:#1d2a33}}
table{{border-collapse:collapse;margin:.5em 0}}td{{padding:.25em .8em;border-bottom:1px solid #e3e8ec}}a{{color:#1f6fb2}}</style>
<h1>aqua-ai — dữ liệu nhiệt độ nước</h1>
<p>Trang chỉ đọc, trong mạng LAN. Dữ liệu lưu trữ 1 phút/dòng (UTC), cột: T (nước °C), Troom (phòng °C), rh (0–1),
u (quạt 0–1), heater, light, ac (máy lạnh 0/1, có trong dataset).</p>
<h2>File</h2><table>{''.join(rows)}</table>
<h2>Mô hình hiện tại</h2>{model_html}{last}{img}
</html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "aqua-ai"

    def _authorized(self, query: dict) -> bool:
        return not TOKEN or query.get("token", [""])[0] == TOKEN or self.headers.get("X-Token") == TOKEN

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        if not self._authorized(parse_qs(url.query)):
            return self._send(403, b"forbidden", "text/plain")
        if url.path in ("/", "/index.html"):
            return self._send(200, page().encode(), "text/html; charset=utf-8")
        if url.path.startswith("/files/"):
            wanted = (DATA / url.path[len("/files/"):]).resolve()
            if wanted in [p.resolve() for p in files()]:
                return self._send(200, wanted.read_bytes(), TYPES.get(wanted.suffix, "application/octet-stream"),
                                  wanted.name)
        return self._send(404, b"not found", "text/plain")

    def _send(self, code: int, body: bytes, ctype: str, filename: str | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if filename and not ctype.startswith("image/"):
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)


if __name__ == "__main__":
    print(f"aqua-ai web on http://{BIND}:{PORT}/ (data {DATA})", flush=True)
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
