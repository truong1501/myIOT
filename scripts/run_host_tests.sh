#!/usr/bin/env bash
# Mac/Linux twin of run_host_tests.ps1: firmware pure-logic tests on the PC (no board needed).
# ArduinoJson comes from the PlatformIO libdeps (build the aquarium firmware once first).
# test_ota uses OpenSSL for real ECDSA when it finds one (Homebrew openssl@3), else a stand-in verifier.
#
#   scripts/run_host_tests.sh
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FW="$ROOT/modules/aquarium/firmware"
JARVIS="$ROOT/modules/jarvis-device/firmware"
CACHE="${LOCALAPPDATA:-$HOME/Library/Caches}"
OUT="$CACHE/myIOT/host-tests"
JSON=""
for env in yolo_uno nodemcu32; do
  [ -d "$CACHE/myIOT/pio/aquarium/libdeps/$env/ArduinoJson/src" ] && JSON="$CACHE/myIOT/pio/aquarium/libdeps/$env/ArduinoJson/src" && break
done
[ -n "$JSON" ] || { echo "ArduinoJson not found: run 'pio run -e nodemcu32' in $FW first"; exit 1; }
mkdir -p "$OUT"
SSL=""
for p in /opt/homebrew/opt/openssl@3 /usr/local/opt/openssl@3; do [ -f "$p/include/openssl/ec.h" ] && SSL="$p" && break; done

failed=0
run() {  # dir name [extra flags...]
  local dir="$1" name="$2"; shift 2
  if ! c++ -std=c++17 -O1 -I "$dir/include" -I "$JSON" -o "$OUT/$name" "$dir/test/$name.cpp" "$@"; then
    echo "BUILD FAIL: $name"; failed=$((failed + 1)); return
  fi
  "$OUT/$name" || { echo "FAIL: $name"; failed=$((failed + 1)); }
}
for t in test_control test_level_hold test_distance test_mqtt test_fan_pi; do run "$FW" "$t"; done
if [ -n "$SSL" ]; then
  run "$FW" test_ota -DOTA_TEST_OPENSSL -I "$SSL/include" -L "$SSL/lib" -lcrypto
else
  run "$FW" test_ota
fi
run "$JARVIS" test_alarm
[ "$failed" -eq 0 ] && echo "All host tests passed." || { echo "$failed test(s) failed"; exit 1; }
