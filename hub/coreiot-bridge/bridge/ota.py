"""OTA through CoreIOT for the AquaNode (docs/ota.md). Pure job logic here; HTTP fetch and the HTTPS file server
are small functions at the bottom that main.py wires in (tests pass fakes).

  CoreIOT assigns an OTA package to "AquaNode tank_01"
    -> shared attributes fw_title, fw_version, fw_size, fw_checksum, fw_checksum_algorithm  (v1/gateway/attributes)
  bridge: GET https://<coreiot>/api/v1/<AquaNode device token>/firmware?title=..&version=..
          checks size + checksum, stores <cache>/<title>-<version>.bin                     fw_state DOWNLOADING/DOWNLOADED
  bridge -> aquarium/v1/<tank>/nodes/<id>/set/ota {"title","version","url","size","sha256"}
  node   -> nodes/<id>/ota {"fw_state", "fw_error", "fw_progress", ...}  -> telemetry fw_state, fw_error, fw_progress
  node   -> nodes/<id>/fw  {"current_fw_title", "current_fw_version"}    -> telemetry current_fw_title/version
  Only the node's UPDATED or FAILED ends a job (its new version on /fw comes at boot, before the self-test).
  No final state within timeout_s -> FAILED / TIMEOUT, or UPDATED if the node runs that version by then.
The RPC startOta {"title", "version"} runs the same job without a package assignment (fallback).

Local flash from the Pi page (aquarium-web, "Nạp firmware"): it checks the signed file, drops it with request.json
into <cache>/local/ (shared folder), and the bridge runs the same job from that file instead of CoreIOT: one OTA at a
time, same HTTPS server, same set/ota command, same fw_state telemetry. The outcome of the hand-off goes to
local/status.json. The CoreIOT assignment in place at that moment is then skipped (skip_assignment.json), so the
bridge does not flash it back over the local image; a new assignment on CoreIOT runs as usual.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

log = logging.getLogger("coreiot-bridge.ota")

FW_KEYS = ("fw_title", "fw_version", "fw_size", "fw_checksum", "fw_checksum_algorithm")
FINAL_STATES = ("UPDATED", "FAILED")
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,80}$")
MAX_FILE = 4 * 1024 * 1024  # an ESP32 app slot is at most 3.2 MB here

Fetch = Callable[[str, str], bytes]           # (title, version) -> file bytes; raises on any failure
Report = Callable[[dict], None]               # telemetry for the AquaNode device
SendCommand = Callable[[str], str | None]     # set/ota payload -> None when published, else an error code
Spawn = Callable[[Callable[[], None]], None]  # run a function in the background
Poll = Callable[[], dict]                     # () -> fw_* shared attributes now assigned on CoreIOT
NodeBusy = Callable[[], str | None]           # () -> why the node would refuse an OTA now (pumps), else None


@dataclass
class OtaConfig:
    public_url: str = ""          # https://<pi-ip>:8443 as the node reaches it
    cache_dir: Path = field(default_factory=lambda: Path("/data/ota"))
    timeout_s: float = 600.0      # assignment -> UPDATED/FAILED
    title_prefix: str = "aquanode-"
    local_dir: Path | None = None # shared with aquarium-web (None: local flash off)
    poll_s: float = 60.0          # re-read the assignment over HTTP (0: off)


@dataclass
class Job:
    title: str
    version: str
    size: int | None
    checksum: str | None
    algorithm: str | None
    started: float
    phase: str = "downloading"    # downloading -> sent -> done
    source: str = "coreiot"       # or "local" (file from the Pi page)


class OtaError(Exception):
    """A job failure; the message is the fw_error code CoreIOT shows."""


def _hash(algorithm: str, data: bytes) -> str:
    algo = algorithm.upper().replace("-", "")
    if algo in ("SHA256", "SHA384", "SHA512", "MD5"):
        return hashlib.new(algo.lower(), data).hexdigest()
    if algo == "CRC32":
        return format(zlib.crc32(data) & 0xFFFFFFFF, "08x")
    raise OtaError("UNSUPPORTED_CHECKSUM")


def file_name(title: str, version: str) -> str:
    name = f"{title}-{version}.bin"
    if not SAFE_NAME.match(name):
        raise OtaError("BAD_TITLE_OR_VERSION")
    return name


class OtaManager:
    def __init__(self, cfg: OtaConfig, fetch: Fetch, report: Report, send_command: SendCommand,
                 clock: Callable[[], float] = time.time, spawn: Spawn | None = None,
                 poll: Poll | None = None, node_busy: NodeBusy | None = None):
        self.cfg = cfg
        self.fetch = fetch
        self.report = report
        self.send_command = send_command
        self.clock = clock
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, name="ota-download", daemon=True).start())
        self.lock = threading.RLock()
        self.attrs: dict = {}                 # last fw_* shared attributes from CoreIOT
        self.current: tuple[str, str] | None = None  # (title, version) the node runs
        self.job: Job | None = None
        self.handled: set[tuple[str, str]] = set()   # assignments already tried (no retry loop after FAILED)
        self.request_ids: dict[int, str] = {}
        self.next_id = 1
        self.skip: tuple[str, str] | None = self._load_skip()  # assignment overridden by a local flash
        # CoreIOT can stop pushing attribute updates for the gateway's sub-device (2026-12-13: after quick
        # disconnect/connect pairs around OTA reboots, telemetry and RPC still worked): poll as a fallback.
        self.poll = poll
        self.node_busy = node_busy or (lambda: None)
        self.last_poll = float("-inf")
        self.polling = False
        self.last_skip_log: tuple | None = None  # log each skip reason once, not every poll
        self.confirmed: tuple[str, str] | None = None  # assignment the node already runs, told to CoreIOT
        self.confirm_now = False

    # ------------------------------------------------------------ CoreIOT side
    def attribute_requests(self) -> list[dict]:
        """One v1/gateway/attributes/request per key: works with the single-key form of every ThingsBoard version."""
        out = []
        with self.lock:
            for key in FW_KEYS:
                rid = self.next_id
                self.next_id += 1
                self.request_ids[rid] = key
                out.append({"id": rid, "client": False, "key": key})
        return out

    def on_attribute_response(self, data: dict) -> None:
        with self.lock:
            if "values" in data and isinstance(data["values"], dict):
                values = data["values"]
            else:
                key = self.request_ids.pop(data.get("id"), None)
                if key is None or "value" not in data:
                    return
                values = {key: data["value"]}
        self.on_attributes(values)

    def on_attributes(self, data: dict) -> None:
        """Shared attribute update for the AquaNode device (may hold only the changed keys)."""
        fw = {k: v for k, v in data.items() if k in FW_KEYS}
        if not fw:
            return
        with self.lock:
            self.attrs.update(fw)
            log.info("CoreIOT firmware assignment: %s %s", self.attrs.get("fw_title"), self.attrs.get("fw_version"))
        self.maybe_start()

    def start_rpc(self, params) -> dict:
        """RPC startOta {"title": .., "version": ..}: same flow, also when the package is not assigned."""
        if not isinstance(params, dict) or not params.get("title") or not params.get("version"):
            return {"ok": False, "error": "BAD_VALUE"}
        title, version = str(params["title"]), str(params["version"])
        with self.lock:
            if self.job and self.job.phase != "done":
                return {"ok": False, "error": "OTA_BUSY"}
            if not title.startswith(self.cfg.title_prefix):
                return {"ok": False, "error": "WRONG_TITLE"}
            a = self.attrs
            known = a.get("fw_title") == title and str(a.get("fw_version")) == version
            job = self._new_job(title, version, a.get("fw_size") if known else None,
                                a.get("fw_checksum") if known else None,
                                a.get("fw_checksum_algorithm") if known else None)
        self._launch(job)
        return {"ok": True, "fw_state": "DOWNLOADING"}

    # ------------------------------------------------------------ node side
    def on_node_fw(self, data: dict) -> dict:
        """nodes/<id>/fw -> telemetry. Does not end a job: a new image publishes its version at boot, before its
        self-test (fw_state UPDATING, up to 120 s), so only the node's own UPDATED/FAILED is final."""
        title, version = data.get("current_fw_title"), data.get("current_fw_version")
        if not title or not version:
            return {}
        with self.lock:
            self.current = (str(title), str(version))
        self.maybe_start()
        return {"current_fw_title": title, "current_fw_version": version}

    def on_node_ota(self, data: dict) -> dict:
        """nodes/<id>/ota -> telemetry fw_state/fw_error/fw_progress; UPDATED or FAILED ends the job."""
        state = data.get("fw_state")
        if not state or state == "IDLE":
            return {}
        with self.lock:
            job = self.job
            if job and job.phase == "sent" and state in FINAL_STATES and data.get("fw_version") == job.version:
                job.phase = "done"
        out = {"fw_state": state, "fw_error": data.get("fw_error") or ""}
        if data.get("fw_progress") is not None:
            out["fw_progress"] = data["fw_progress"]
        return out

    def tick(self) -> None:
        self.check_local()
        self._maybe_poll()
        with self.lock:
            job = self.job
            expired = bool(job and job.phase != "done" and self.clock() - job.started > self.cfg.timeout_s)
            if expired:
                job.phase = "done"
                # The node runs the new version long after its self-test window (else it would have rolled back),
                # but its UPDATED message was lost: the update did happen.
                running = self.current == (job.title, job.version)
        if expired:
            if running:
                log.warning("OTA %s %s: no UPDATED from the node, but it runs that version", job.title, job.version)
                self.report({"fw_state": "UPDATED", "fw_error": ""})
            else:
                log.warning("OTA %s %s timed out", job.title, job.version)
                self.report({"fw_state": "FAILED", "fw_error": "TIMEOUT"})

    # ------------------------------------------------------------ job
    # Lock order: the Bridge calls in here holding its own lock, and report() takes that lock. So report() and
    # spawn() are only ever called after self.lock is released.
    def maybe_start(self) -> None:
        job = self._pick()
        with self.lock:
            confirm, self.confirm_now = self.confirm_now, False
        if confirm:  # else CoreIOT shows INITIATED forever for a package that needs no update
            self.report({"fw_state": "UPDATED", "fw_error": ""})
        if job:
            self._launch(job)

    def _pick(self) -> Job | None:
        with self.lock:
            a = self.attrs
            title, version = a.get("fw_title"), a.get("fw_version")
            if not title or not version or self.current is None:
                return None  # wait until the node told us what it runs (nodes/<id>/fw)
            target = (str(title), str(version))
            if target == self.current:
                if self.confirmed != target and not (self.job and self.job.phase != "done"):
                    self.confirmed, self.confirm_now = target, True
                return self._skip_log(target, "the node already runs it")
            if target == self.skip:
                return self._skip_log(target, "overridden by a flash from the Pi page (assign another package to run it)")
            if target in self.handled:
                return self._skip_log(target, "already tried since the bridge started (restart the bridge to retry)")
            if self.job and self.job.phase != "done":
                return self._skip_log(target, f"waiting for {self.job.title} {self.job.version}")
            if not target[0].startswith(self.cfg.title_prefix):
                return self._skip_log(target, "a package for another device type")
            busy = self.node_busy()
            if busy:
                return self._skip_log(target, f"waiting: {busy}")  # not handled: retried at the next poll
            self.last_skip_log = None
            return self._new_job(target[0], target[1], a.get("fw_size"), a.get("fw_checksum"),
                                 a.get("fw_checksum_algorithm"))

    def _skip_log(self, target: tuple[str, str], reason: str) -> None:  # holding self.lock
        if self.last_skip_log != (target, reason):
            self.last_skip_log = (target, reason)
            log.info("CoreIOT assignment %s %s not started: %s", target[0], target[1], reason)
        return None

    # ------------------------------------------------------------ poll (fallback for lost pushes)
    def _maybe_poll(self) -> None:
        with self.lock:
            if not self.poll or self.cfg.poll_s <= 0 or self.polling or self.clock() - self.last_poll < self.cfg.poll_s:
                return
            self.polling, self.last_poll = True, self.clock()
        self.spawn(self._poll_once)

    def _poll_once(self) -> None:
        try:
            values = {k: v for k, v in (self.poll() or {}).items() if k in FW_KEYS}
        except Exception as err:  # noqa: BLE001 - network: try again at the next poll
            log.warning("CoreIOT assignment poll failed: %s", type(err).__name__)
            values = None
        finally:
            with self.lock:
                self.polling = False
        if not values:
            return
        with self.lock:
            changed = any(self.attrs.get(k) != v for k, v in values.items())
        if changed:
            log.info("CoreIOT assignment read by poll (the push was missed or not sent yet)")
            self.on_attributes(values)
        else:
            self.maybe_start()  # e.g. the pumps were running at the last try

    def _new_job(self, title, version, size, checksum, algorithm) -> Job:  # holding self.lock
        self.handled.add((title, version))
        try:
            size = int(size) if size not in (None, "") else None
        except (TypeError, ValueError):
            size = None
        self.job = Job(title, version, size, checksum or None, algorithm or None, self.clock())
        return self.job

    def _launch(self, job: Job) -> None:
        log.info("OTA %s %s: downloading from CoreIOT", job.title, job.version)
        self.report({"fw_state": "DOWNLOADING", "fw_error": ""})
        self.spawn(lambda: self._run(job))

    def _run(self, job: Job) -> None:
        try:
            self._download_and_send(job)
        except OtaError as err:
            self._fail(job, str(err))
        except Exception:  # noqa: BLE001 - any network/disk error ends the job, never the bridge
            log.exception("OTA %s %s failed", job.title, job.version)
            self._fail(job, "BRIDGE_ERROR")

    def _fail(self, job: Job, code: str) -> None:
        with self.lock:
            if job.phase == "done":
                return
            job.phase = "done"
        log.warning("OTA %s %s: FAILED %s", job.title, job.version, code)
        self.report({"fw_state": "FAILED", "fw_error": code})

    def _download_and_send(self, job: Job) -> None:
        file_name(job.title, job.version)  # refuses unsafe names before downloading
        try:
            data = self.fetch(job.title, job.version)
        except urllib.error.HTTPError as err:
            raise OtaError(f"DOWNLOAD_HTTP_{err.code}") from None
        except (urllib.error.URLError, OSError, TimeoutError):
            raise OtaError("DOWNLOAD_FAILED") from None
        if not data or len(data) > MAX_FILE:
            raise OtaError("BAD_SIZE")
        if job.size is not None and len(data) != job.size:
            raise OtaError("SIZE_MISMATCH")
        if job.checksum:
            if _hash(job.algorithm or "SHA256", data).lower() != str(job.checksum).lower():
                raise OtaError("CHECKSUM_MISMATCH")
        self._deliver(job, data)

    def _deliver(self, job: Job, data: bytes) -> None:
        """Checked file -> cache -> set/ota to the node (raises OtaError)."""
        name = file_name(job.title, job.version)
        sha256 = hashlib.sha256(data).hexdigest()
        self.cfg.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cfg.cache_dir / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(self.cfg.cache_dir / name)
        with self.lock:
            if job.phase == "done":
                return  # timed out meanwhile
        self.report({"fw_state": "DOWNLOADED", "fw_error": ""})
        command = json.dumps({"title": job.title, "version": job.version,
                              "url": f"{self.cfg.public_url.rstrip('/')}/fw/{name}",
                              "size": len(data), "sha256": sha256}, separators=(",", ":"))
        error = self.send_command(command)
        if error:
            raise OtaError(error)
        with self.lock:
            if job.phase != "done":
                job.phase = "sent"
        log.info("OTA %s %s: sent to the node (%d bytes, from %s)", job.title, job.version, len(data), job.source)

    # ------------------------------------------------------------ local flash (Pi page)
    def check_local(self) -> None:
        """Picks up <local_dir>/request.json {"title", "version", "sha256"} written by aquarium-web."""
        d = self.cfg.local_dir
        if d is None:
            return
        req = d / "request.json"
        try:
            raw = req.read_text(encoding="utf-8")
        except OSError:
            return
        try:
            req.unlink()
        except OSError:
            pass
        try:
            r = json.loads(raw)
            title, version, sha = str(r["title"]), str(r["version"]), str(r["sha256"]).lower()
        except (ValueError, KeyError, TypeError):
            return self._local_status({"state": "FAILED", "error": "BAD_REQUEST"})
        base = {"title": title, "version": version, "request_id": r.get("request_id")}
        if not title.startswith(self.cfg.title_prefix):
            return self._local_status({**base, "state": "FAILED", "error": "WRONG_TITLE"})
        try:
            path = d / file_name(title, version)
            data = path.read_bytes()
        except (OtaError, OSError):
            return self._local_status({**base, "state": "FAILED", "error": "NO_FILE"})
        if not data or len(data) > MAX_FILE:
            return self._local_status({**base, "state": "FAILED", "error": "BAD_SIZE"})
        if hashlib.sha256(data).hexdigest() != sha:
            return self._local_status({**base, "state": "FAILED", "error": "CHECKSUM_MISMATCH"})
        with self.lock:
            if self.job and self.job.phase != "done":
                busy = f"{self.job.title} {self.job.version}"
                job = None
            else:
                job = self._new_job(title, version, len(data), sha, "SHA256")
                job.source = "local"
                a = self.attrs
                assigned = (str(a.get("fw_title")), str(a.get("fw_version"))) if a.get("fw_title") else None
                if assigned and assigned != (title, version):
                    self.skip = assigned
                    self.handled.add(assigned)
        if job is None:
            return self._local_status({**base, "state": "FAILED", "error": "OTA_BUSY", "detail": busy})
        if self.skip:
            self._save_skip()
        log.info("OTA %s %s: local flash requested from the Pi page", title, version)
        try:
            self._deliver(job, data)
        except OtaError as err:
            self._fail(job, str(err))
            return self._local_status({**base, "state": "FAILED", "error": str(err)})
        self._local_status({**base, "state": "SENT", "error": ""})

    def _local_status(self, status: dict) -> None:
        d = self.cfg.local_dir
        status = {**status, "at": int(self.clock())}
        try:
            tmp = d / "status.json.part"
            tmp.write_text(json.dumps(status), encoding="utf-8")
            tmp.replace(d / "status.json")
        except OSError:
            log.exception("cannot write the local OTA status")

    def _load_skip(self) -> tuple[str, str] | None:
        try:
            t = json.loads((self.cfg.cache_dir / "skip_assignment.json").read_text(encoding="utf-8"))
            return str(t[0]), str(t[1])
        except (OSError, ValueError, IndexError, TypeError):
            return None

    def _save_skip(self) -> None:
        try:
            self.cfg.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cfg.cache_dir / "skip_assignment.json").write_text(json.dumps(list(self.skip)), encoding="utf-8")
        except OSError:
            log.exception("cannot save skip_assignment.json")


# ---------------------------------------------------------------- network helpers (not unit tested)
def coreiot_fetch(http_url: str, device_token: str, timeout_s: float = 60.0) -> Fetch:
    """ThingsBoard device API: GET /api/v1/<device token>/firmware?title=..&version=.. (the token is in the path:
    never log the URL)."""
    ctx = ssl.create_default_context()

    def fetch(title: str, version: str) -> bytes:
        query = urllib.parse.urlencode({"title": title, "version": version})
        url = f"{http_url.rstrip('/')}/api/v1/{urllib.parse.quote(device_token, safe='')}/firmware?{query}"
        with urllib.request.urlopen(url, timeout=timeout_s, context=ctx) as resp:  # noqa: S310 - https only
            data = resp.read(MAX_FILE + 1)
        return data

    return fetch


def coreiot_assignment(http_url: str, device_token: str, timeout_s: float = 15.0) -> Poll:
    """ThingsBoard device API: GET /api/v1/<device token>/attributes?sharedKeys=fw_... (token in the path: never log
    the URL). Independent of the gateway MQTT session, so it works when attribute pushes stop arriving."""
    ctx = ssl.create_default_context()
    url = (f"{http_url.rstrip('/')}/api/v1/{urllib.parse.quote(device_token, safe='')}/attributes?"
           + urllib.parse.urlencode({"sharedKeys": ",".join(FW_KEYS)}))

    def poll() -> dict:
        with urllib.request.urlopen(url, timeout=timeout_s, context=ctx) as resp:  # noqa: S310 - https only
            body = json.loads(resp.read(65536))
        return body.get("shared") or {}

    return poll


def serve_firmware(cache_dir: Path, cert: str, key: str, port: int = 8443, bind: str = "0.0.0.0") -> ThreadingHTTPServer:
    """HTTPS GET /fw/<title>-<version>.bin from cache_dir, nothing else. LAN only (compose publishes it on the Pi)."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "aquanode-ota"

        def do_GET(self):  # noqa: N802 - http.server API
            parts = self.path.split("?", 1)[0].split("/")
            if len(parts) != 3 or parts[1] != "fw" or not SAFE_NAME.match(parts[2]) or not parts[2].endswith(".bin"):
                self.send_error(404)
                return
            path = cache_dir / parts[2]
            try:
                data = path.read_bytes()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            log.info("HTTPS %s %s", self.address_string(), fmt % args)

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    httpd = ThreadingHTTPServer((bind, port), Handler)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, name="ota-https", daemon=True).start()
    log.info("OTA file server on https://%s:%d/fw/", bind, port)
    return httpd
