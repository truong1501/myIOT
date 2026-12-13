"""Shared helpers for the AquaNode signed OTA image (format: modules/aquarium/firmware/include/ota_image.h).

signed file = firmware.bin + b"AQSG" + uint32 LE len(firmware.bin) + r||s (ECDSA P-256 over SHA-256(firmware.bin))
Needs the `cryptography` package (pip install cryptography).
"""
from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (decode_dss_signature, encode_dss_signature)

MAGIC = b"AQSG"
TRAILER_LEN = 4 + 4 + 64
REPO = Path(__file__).resolve().parent.parent
FIRMWARE = REPO / "modules" / "aquarium" / "firmware"
PUBKEY_HEADER = FIRMWARE / "include" / "ota_pubkey.h"
CA_HEADER = FIRMWARE / "include" / "ota_ca_cert.h"
KEY_DIR = Path.home() / ".aquanode-keys"
DEFAULT_KEY = KEY_DIR / "ota_signing_key.pem"
FW_ID = re.compile(rb"AQUANODE-FW\|([A-Za-z0-9_.\-]+)\|([A-Za-z0-9_.+\-]+)\|")


def sign_image(image: bytes, key: ec.EllipticCurvePrivateKey) -> bytes:
    der = key.sign(image, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return image + MAGIC + struct.pack("<I", len(image)) + r.to_bytes(32, "big") + s.to_bytes(32, "big")


def split(signed: bytes) -> tuple[bytes, bytes]:
    """-> (image, raw 64-byte signature). Raises ValueError on a missing or inconsistent trailer."""
    if len(signed) < TRAILER_LEN + 24:
        raise ValueError("file too small")
    trailer = signed[-TRAILER_LEN:]
    if trailer[:4] != MAGIC:
        raise ValueError("no AQSG trailer (not signed)")
    (length,) = struct.unpack("<I", trailer[4:8])
    if length != len(signed) - TRAILER_LEN:
        raise ValueError("trailer length does not match the file")
    return signed[:length], trailer[8:]


def verify(signed: bytes, pub: ec.EllipticCurvePublicKey) -> bytes:
    """-> image if the signature is valid, else raises ValueError."""
    image, sig = split(signed)
    der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    try:
        pub.verify(der, image, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise ValueError("BAD SIGNATURE") from None
    return image


def fw_id(image: bytes) -> tuple[str, str]:
    """(title, version) from the kAquaFwId string the firmware keeps in its binary (src/ota.cpp)."""
    m = FW_ID.search(image)
    if not m:
        raise ValueError("no AQUANODE-FW id string in the image (built before OTA support?)")
    return m.group(1).decode(), m.group(2).decode()


def chip_id(image: bytes) -> int:
    if image[0] != 0xE9:
        raise ValueError("not an ESP image (magic 0xE9 missing)")
    return image[12] | image[13] << 8


def pub_point(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def c_array(data: bytes, indent: str = "    ") -> str:
    rows = [", ".join(f"0x{b:02x}" for b in data[i:i + 12]) for i in range(0, len(data), 12)]
    return ",\n".join(indent + r for r in rows)


def pubkey_from_header(path: Path = PUBKEY_HEADER) -> ec.EllipticCurvePublicKey:
    data = bytes(int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{2})", path.read_text().split("=", 1)[1]))
    if len(data) != 65 or not any(data[1:]):
        raise ValueError(f"{path} holds the placeholder key: run tools/gen_ota_keys.py first")
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)


def load_private_key(path: Path) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError("signing key must be ECDSA P-256")
    return key


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
