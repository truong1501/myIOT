#!/usr/bin/env python3
"""Create a CoreIOT (ThingsBoard) OTA package, upload the signed image, assign it to a device, watch fw_state.

    python3 coreiot_ota.py --bin dist/aquanode-yolo_uno-1.4.3.signed.bin --title aquanode-yolo_uno --version 1.4.3
The CoreIOT username and password are asked at run time (getpass): never stored, never printed, never passed on
the command line. Only the standard library is used.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token = ""

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, ctype: str | None = None):
        data, headers = None, {"Accept": "application/json"}
        if self.token:
            headers["X-Authorization"] = f"Bearer {self.token}"
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif raw is not None:
            data, headers["Content-Type"] = raw, ctype
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                text = resp.read().decode()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as exc:
            msg = exc.read().decode(errors="ignore")[:300]
            raise SystemExit(f"CoreIOT {method} {path.split('?')[0]}: HTTP {exc.code} {msg}") from None

    def login(self, user: str, password: str) -> None:
        self.token = self.call("POST", "/api/auth/login", {"username": user, "password": password})["token"]


def multipart(field: str, path: Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{path.name}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    return head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", type=Path, required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--profile", default="AquaNode")
    ap.add_argument("--device", default="AquaNode tank_01")
    ap.add_argument("--host", default="https://app.coreiot.io")
    ap.add_argument("--timeout-min", type=float, default=10)
    args = ap.parse_args()

    sha = hashlib.sha256(args.bin.read_bytes()).hexdigest()
    api = Api(args.host)
    user = input("CoreIOT username (email): ").strip()
    api.login(user, getpass.getpass("CoreIOT password (not shown, not stored): "))
    print("logged in")

    q = urllib.parse.quote
    profiles = api.call("GET", f"/api/deviceProfileInfos?pageSize=50&page=0&textSearch={q(args.profile)}")["data"]
    profile = next((p for p in profiles if p["name"] == args.profile), None)
    if not profile:
        raise SystemExit(f"device profile {args.profile!r} not found")
    device = api.call("GET", f"/api/tenant/devices?deviceName={q(args.device)}")

    pkg = api.call("POST", "/api/otaPackage", {
        "title": args.title, "version": args.version, "tag": f"{args.title} {args.version}", "type": "FIRMWARE",
        "deviceProfileId": profile["id"]})
    body, ctype = multipart("file", args.bin)
    pkg = api.call("POST", f"/api/otaPackage/{pkg['id']['id']}?checksumAlgorithm=SHA256&checksum={sha}", raw=body, ctype=ctype)
    print(f"package {args.title} {args.version} uploaded, SHA256 {sha}")

    device["firmwareId"] = pkg["id"]
    api.call("POST", "/api/device", device)
    print(f"assigned to {args.device}; watching fw_state (Ctrl+C stops watching, not the update)")

    dev_id = device["id"]["id"]
    deadline, last = time.time() + args.timeout_min * 60, None
    while time.time() < deadline:
        ts = api.call("GET", f"/api/plugins/telemetry/DEVICE/{dev_id}/values/timeseries?keys=fw_state,current_fw_version,fw_error")
        state = (ts.get("fw_state") or [{}])[0].get("value")
        cur = (ts.get("current_fw_version") or [{}])[0].get("value")
        if (state, cur) != last:
            print(time.strftime("%H:%M:%S"), f"fw_state={state} current={cur}")
            last = (state, cur)
        if state == "UPDATED" and cur == args.version:
            print("UPDATED")
            return 0
        if state == "FAILED":
            print("FAILED:", (ts.get("fw_error") or [{}])[0].get("value"))
            return 2
        time.sleep(5)
    print("timeout: check fw_state in CoreIOT")
    return 3


if __name__ == "__main__":
    sys.exit(main())
