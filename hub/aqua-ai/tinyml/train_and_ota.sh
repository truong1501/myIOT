#!/bin/bash
# One command on the Mac: Pi data -> train TinyML -> firmware -> sign -> CoreIOT OTA -> watch the update.
#   ./train_and_ota.sh             full run (asks the CoreIOT username/password at the upload step)
#   ./train_and_ota.sh --dry-run   everything up to the signed image, then puts the repo back as it was
#   ./train_and_ota.sh --force     continue even if the new model is clearly worse than the previous one
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
FW="$ROOT/modules/aquarium/firmware"
PI_URL="${PI_URL:-http://192.168.1.7:8090}"
PI_SSH="${PI_SSH:-myraspberry@myraspberry}"
export LOCALAPPDATA="${LOCALAPPDATA:-$HOME/Library/Caches}"
DRY=0; FORCE=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --force) FORCE=1 ;;
    *) echo "unknown option $a"; exit 1 ;;
  esac
done
step() { printf '\n== %s\n' "$*"; }

# Files this script changes; a dry run restores them at the end, whatever happens.
BACKUP="$(mktemp -d)"
TRACKED=("$FW/platformio.ini" "$FW/include/tinyml_model_data.h" "$HERE/model_data.h" "$HERE/aqua_temp_mlp_int8.tflite"
         "$HERE/normalization.json" "$HERE/report.json")
for f in "${TRACKED[@]}"; do [ -f "$f" ] && cp -p "$f" "$BACKUP/$(echo "$f" | tr / _)"; done
restore() {
  if [ "$DRY" = 1 ]; then
    for f in "${TRACKED[@]}"; do b="$BACKUP/$(echo "$f" | tr / _)"; [ -f "$b" ] && cp -p "$b" "$f"; done
    echo "(dry run: platformio.ini, model files and report restored; rebuilding the current firmware)"
    (cd "$FW" && pio run -e yolo_uno > /dev/null 2>&1) || true
  fi
  rm -rf "$BACKUP"
}
trap restore EXIT

step "1/7 Download the dataset from the Pi"
mkdir -p "$HERE/data"
if ! curl -fsS -m 60 -o "$HERE/data/dataset_1min.csv" "$PI_URL/files/dataset_1min.csv${AQUA_AI_WEB_TOKEN:+?token=$AQUA_AI_WEB_TOKEN}"; then
  echo "page $PI_URL not reachable, falling back to scp"
  scp -q "$PI_SSH:hub/aqua-ai/data/dataset_1min.csv" "$HERE/data/"
fi
curl -fsS -m 30 -o "$HERE/data/model.json" "$PI_URL/files/model.json${AQUA_AI_WEB_TOKEN:+?token=$AQUA_AI_WEB_TOKEN}" \
  || scp -q "$PI_SSH:hub/aqua-ai/data/model.json" "$HERE/data/"
echo "$(($(wc -l < "$HERE/data/dataset_1min.csv") - 1)) rows"

step "2/7 Train the TinyML model (TensorFlow, Mac)"
PREV=$(python3 -c "import json;print(json.load(open('$HERE/report.json'))['chosen_test_rmse_int8'][0])" 2>/dev/null || echo "")
"$HERE/.venv/bin/python" "$HERE/train_tinyml.py" > "$HERE/data/train_tinyml.log" 2>&1 || { tail -20 "$HERE/data/train_tinyml.log"; exit 1; }
read -r NEW BASE <<<"$(python3 -c "import json;r=json.load(open('$HERE/report.json'));print(r['chosen_test_rmse_int8'][0], r['persistence'][0])")"
echo "RMSE +30 min (int8, test day): new $NEW °C, previous ${PREV:-none}, persistence $BASE °C"
if [ -n "$PREV" ] && [ "$FORCE" = 0 ] && python3 -c "import sys;sys.exit(0 if $NEW > 1.25*$PREV else 1)"; then
  echo "new model is more than 25 % worse than the previous one: stopping (use --force to go on)"; exit 1
fi

step "3/7 Model into the firmware, bump the version"
cp "$HERE/model_data.h" "$FW/include/tinyml_model_data.h"
OLD_V=$(sed -n 's/^version = \([0-9.]*\)$/\1/p' "$FW/platformio.ini" | head -1)
NEW_V=$(python3 -c "v='$OLD_V'.split('.');v[-1]=str(int(v[-1])+1);print('.'.join(v))")
sed -i '' "s/^version = $OLD_V\$/version = $NEW_V/" "$FW/platformio.ini"
echo "firmware $OLD_V -> $NEW_V"

step "4/7 Build yolo_uno and run the host tests"
(cd "$FW" && pio run -e yolo_uno | grep -E "RAM:|Flash:|SUCCESS|FAILED|error")
JSON="$LOCALAPPDATA/myIOT/pio/aquarium/libdeps/yolo_uno/ArduinoJson/src"
OUT="$(mktemp -d)"
for t in test_control test_distance test_mqtt test_fan_pi test_ota test_tinyml; do
  c++ -std=c++17 -O1 -I"$FW/include" -I"$JSON" -o "$OUT/$t" "$FW/test/$t.cpp" && "$OUT/$t" > /dev/null || { echo "FAIL $t"; exit 1; }
done
rm -rf "$OUT"; echo "host tests passed"

step "5/7 Sign"
(cd "$ROOT" && python3 tools/sign_fw.py yolo_uno | tail -3)
BIN="$FW/dist/aquanode-yolo_uno-$NEW_V.signed.bin"

if [ "$DRY" = 1 ]; then
  step "dry run: stopping before the CoreIOT upload ($BIN was built, signed, and is now removed)"
  rm -f "$BIN"
  exit 0
fi

step "6/7 + 7/7 Upload to CoreIOT, assign to AquaNode tank_01, watch fw_state"
echo "Make sure no pump and no water change is running (the node refuses OTA then anyway)."
python3 "$HERE/coreiot_ota.py" --bin "$BIN" --title aquanode-yolo_uno --version "$NEW_V"
