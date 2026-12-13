"""Flash the AquaNode from the Pi page ("Nạp firmware"): check a signed file, then hand it to coreiot-bridge.

The page never talks to the node itself. It checks the file the same way the node will (tools/aqfw.py and
firmware include/ota_image.h): AQSG trailer, ECDSA P-256 signature with the public key the firmware carries,
AQUANODE-FW id (title + version), chip id of the image against the board, size. A good file is kept in
DATA_DIR/firmware/. On "Nạp", it is copied with request.json into the folder shared with coreiot-bridge
(coreiot-bridge/data/ota/local); the bridge runs its normal OTA job from it (HTTPS file server, set/ota, one job at a
time, fw_state on CoreIOT) and answers in status.json. The node checks everything again, refuses while a pump runs,
self-tests the new image and rolls back on failure.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import struct
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

# Same bytes as modules/aquarium/firmware/include/ota_pubkey.h (test_settings checks they match).
PUBLIC_KEY_HEX = ("04d538b8ea899f0e3f4c885300bbc063c2defbb0e521a82020ca6b8beb6a002e6e11b196b47ea5e4b4127f1910eee2585a"
                  "a13aab0248243f208ea459ce06b976b7")
MAGIC = b"AQSG"
TRAILER_LEN = 4 + 4 + 64
MAX_FILE = 4 * 1024 * 1024
FW_ID = re.compile(rb"AQUANODE-FW\|([A-Za-z0-9_.\-]+)\|([A-Za-z0-9_.+\-]+)\|")
CHIP = {"aquanode-nodemcu32": 0x0000, "aquanode-yolo_uno": 0x0009}
BOARD = {"aquanode-nodemcu32": "ESP32 NodeMCU-32S", "aquanode-yolo_uno": "YOLO UNO (ESP32-S3)"}
SAFE = re.compile(r"^[A-Za-z0-9_.\-]{1,80}$")
STALE_REQUEST_S = 30   # the bridge picks a request up within a second or two


class FirmwareError(ValueError):
    """A refused file; the message is shown on the page."""


def check(data: bytes, key_hex: str | None = None) -> dict:
    """-> {"title", "version", "board", "size", "sha256"} for a signed AquaNode image, else FirmwareError."""
    if len(data) > MAX_FILE:
        raise FirmwareError("File quá lớn (tối đa 4 MB).")
    if len(data) < TRAILER_LEN + 24:
        raise FirmwareError("File quá nhỏ, không phải firmware AquaNode.")
    trailer = data[-TRAILER_LEN:]
    if trailer[:4] != MAGIC:
        raise FirmwareError("File chưa được ký (thiếu phần chữ ký AQSG). Chọn file .signed.bin do tools/sign_fw.py tạo.")
    (length,) = struct.unpack("<I", trailer[4:8])
    if length != len(data) - TRAILER_LEN:
        raise FirmwareError("Phần chữ ký không khớp độ dài file (file hỏng hoặc bị cắt).")
    image, sig = data[:length], trailer[8:]
    if image[0] != 0xE9:
        raise FirmwareError("Không phải ảnh firmware ESP32.")
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(key_hex or PUBLIC_KEY_HEX))
    der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    try:
        pub.verify(der, image, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise FirmwareError("Chữ ký không hợp lệ: file không được ký bằng khoá của AquaNode.") from None
    m = FW_ID.search(image)
    if not m:
        raise FirmwareError("Không tìm thấy tên và phiên bản firmware trong file.")
    title, version = m.group(1).decode(), m.group(2).decode()
    if title not in CHIP:
        raise FirmwareError(f"Firmware {title} không dành cho AquaNode.")
    if (image[12] | image[13] << 8) != CHIP[title]:
        raise FirmwareError(f"Loại chip trong file không khớp với {title}.")
    if not SAFE.match(f"{title}-{version}.bin"):
        raise FirmwareError("Tên phiên bản có ký tự lạ.")
    return {"title": title, "version": version, "board": BOARD[title], "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


class Flasher:
    def __init__(self, data_dir: str, local_dir: str):
        self.staged_dir = Path(data_dir) / "firmware"
        self.local_dir = Path(local_dir)

    # ------------------------------------------------------------- staged file
    def stage(self, data: bytes) -> dict:
        info = check(data)
        self.staged_dir.mkdir(parents=True, exist_ok=True)
        for old in self.staged_dir.glob("*"):
            old.unlink()
        (self.staged_dir / "staged.bin").write_bytes(data)
        (self.staged_dir / "staged.json").write_text(json.dumps({**info, "uploaded_at": int(time.time())}))
        return info

    def staged(self) -> dict | None:
        try:
            info = json.loads((self.staged_dir / "staged.json").read_text())
        except (OSError, ValueError):
            return None
        return info if (self.staged_dir / "staged.bin").is_file() else None

    def discard(self) -> None:
        for old in self.staged_dir.glob("*") if self.staged_dir.is_dir() else []:
            old.unlink()

    # ------------------------------------------------------------- hand-off
    def flash(self, sha256: str, node: dict | None) -> dict:
        """Hands the staged file to coreiot-bridge. `node` is the page's node summary (title, version, online)."""
        info = self.staged()
        if not info or info["sha256"] != sha256:
            raise FirmwareError("Chưa có file đã kiểm tra, hoặc file đã đổi. Tải file lên lại.")
        data = (self.staged_dir / "staged.bin").read_bytes()
        check(data)  # again: the file on disk is what goes out
        if not node or not node.get("online"):
            raise FirmwareError("AquaNode đang mất kết nối, không nạp được.")
        if node.get("fw_title") and node["fw_title"] != info["title"]:
            raise FirmwareError(f"Board đang chạy {node['fw_title']}, file là {info['title']}: sai loại board.")
        if node.get("fw_version") == info["version"]:
            raise FirmwareError(f"Board đã chạy phiên bản {info['version']}.")
        if node.get("pumps_running"):
            raise FirmwareError("Đang có bơm chạy. Tắt bơm rồi nạp lại (board cũng sẽ từ chối).")
        if not self.local_dir.is_dir():
            raise FirmwareError("Không thấy thư mục chung với coreiot-bridge (OTA_LOCAL_DIR).")
        req = self.local_dir / "request.json"
        if req.exists() and time.time() - req.stat().st_mtime < STALE_REQUEST_S:
            raise FirmwareError("Đang có một yêu cầu nạp chờ cầu nối CoreIOT xử lý.")
        name = f"{info['title']}-{info['version']}.bin"
        tmp = self.local_dir / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(self.local_dir / name)
        request_id = secrets.token_hex(6)
        tmp = self.local_dir / "request.json.part"
        tmp.write_text(json.dumps({"title": info["title"], "version": info["version"], "sha256": info["sha256"],
                                   "request_id": request_id}))
        tmp.replace(req)
        return {"request_id": request_id, **info}

    def bridge_status(self) -> dict | None:
        """The bridge's answer to the last request (status.json), and whether a request is still waiting."""
        try:
            st = json.loads((self.local_dir / "status.json").read_text())
        except (OSError, ValueError):
            st = None
        waiting = (self.local_dir / "request.json").exists()
        return {"last": st, "waiting": waiting}
