#!/usr/bin/env python3
"""Check a signed AquaNode image the way the node will: trailer, chip id, ECDSA P-256 signature.

  python3 tools/verify_fw.py modules/aquarium/firmware/dist/aquanode-nodemcu32-1.4.0.signed.bin
Uses the public key compiled into the firmware (include/ota_pubkey.h) unless --pem is given.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization

import aqfw


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--pem", type=Path, help="public key PEM instead of include/ota_pubkey.h")
    args = ap.parse_args()
    signed = args.file.read_bytes()
    pub = serialization.load_pem_public_key(args.pem.read_bytes()) if args.pem else aqfw.pubkey_from_header()
    try:
        image = aqfw.verify(signed, pub)
        title, version = aqfw.fw_id(image)
    except ValueError as err:
        print(f"FAIL: {err}")
        return 1
    print(f"OK  title={title} version={version} chip={aqfw.chip_id(image)} image={len(image)} file={len(signed)}")
    print(f"    sha256(file)={aqfw.sha256_hex(signed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
