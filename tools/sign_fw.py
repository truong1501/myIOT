#!/usr/bin/env python3
"""Sign a built AquaNode firmware for OTA through CoreIOT.

  LOCALAPPDATA=$HOME/Library/Caches pio run -e nodemcu32        (in modules/aquarium/firmware)
  python3 tools/sign_fw.py nodemcu32                            -> dist/aquanode-nodemcu32-1.4.0.signed.bin

Checks before signing: the binary carries the AQUANODE-FW id (title must be aquanode-<env>), the chip id fits the
env, the key matches ota_pubkey.h (else every board would refuse the image), the file is not signed twice.
Prints what to type into CoreIOT: Title, Version, checksum algorithm SHA256 and the checksum.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import aqfw

CHIP = {"nodemcu32": 0x0000, "nodemcu32_rollback_demo": 0x0000, "yolo_uno": 0x0009, "yolo_uno_rollback_demo": 0x0009}


def build_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "Library" / "Caches")
    return Path(base) / "myIOT" / "pio" / "aquarium" / "build"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("env", choices=sorted(CHIP), help="PlatformIO env that was built")
    ap.add_argument("--bin", type=Path, help="firmware.bin (default: PlatformIO build dir of the env)")
    ap.add_argument("--key", type=Path, default=aqfw.DEFAULT_KEY)
    ap.add_argument("--out-dir", type=Path, default=aqfw.FIRMWARE / "dist")
    args = ap.parse_args()

    src = args.bin or build_dir() / args.env / "firmware.bin"
    image = src.read_bytes()
    if image[-aqfw.TRAILER_LEN:][:4] == aqfw.MAGIC:
        sys.exit(f"{src} is already signed")
    title, version = aqfw.fw_id(image)
    expected = "aquanode-" + args.env.replace("_rollback_demo", "")
    if title != expected:
        sys.exit(f"image title {title!r} but env {args.env} expects {expected!r}")
    if aqfw.chip_id(image) != CHIP[args.env]:
        sys.exit(f"chip id {aqfw.chip_id(image)} does not fit env {args.env}")

    key = aqfw.load_private_key(args.key.expanduser())
    try:
        compiled = aqfw.pubkey_from_header()
    except ValueError as err:
        sys.exit(str(err))
    if aqfw.pub_point(compiled) != aqfw.pub_point(key.public_key()):
        sys.exit("signing key does not match include/ota_pubkey.h: the board would refuse the image")

    signed = aqfw.sign_image(image, key)
    aqfw.verify(signed, compiled)  # self-check with the key the firmware carries
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"{title}-{version}.signed.bin"
    out.write_bytes(signed)
    print(f"signed : {out}")
    print("CoreIOT -> Advanced features -> OTA updates -> + :")
    print(f"  Title              {title}")
    print(f"  Version            {version}")
    print(f"  Device profile     AquaNode")
    print(f"  Checksum algorithm SHA256")
    print(f"  Checksum           {aqfw.sha256_hex(signed)}")
    print(f"  Size               {len(signed)} bytes (image {len(image)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
