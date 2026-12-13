#!/bin/sh
# Run on the Pi (not in the container) by the systemd --user unit aquarium-web-apply.service, which the path unit
# starts as soon as the aquarium web page drops data/apply/<service>.request after a settings change.
# Only these services can be named; the request file's content is ignored. Each one is recreated so that a changed
# .env is read again, then data/apply/<service>.result tells the page how it went.
set -u
HUB="$HOME/hub"
DIR="$HUB/aquarium-web/data/apply"
for req in "$DIR"/*.request; do
  [ -e "$req" ] || continue
  name=$(basename "$req" .request)
  rm -f "$req"
  case "$name" in
    jarvis)  out=$(cd "$HUB/jarvis-gateway" && docker compose --profile xiaozhi up -d --force-recreate 2>&1) ;;
    coreiot) out=$(cd "$HUB/coreiot-bridge" && docker compose up -d --force-recreate 2>&1) ;;
    web)     out=$(cd "$HUB/aquarium-web" && docker compose up -d --force-recreate 2>&1) ;;
    *) continue ;;
  esac
  if [ $? -eq 0 ]; then ok=true; else ok=false; fi
  msg=$(printf '%s' "$out" | tail -n 3 | tr '\n\t"\\' '    ' | cut -c1-280)
  printf '{"ok": %s, "time": "%s", "message": "%s"}\n' "$ok" "$(date '+%d/%m %H:%M:%S')" "$msg" > "$DIR/$name.result.tmp"
  mv "$DIR/$name.result.tmp" "$DIR/$name.result"
  echo "$(date '+%F %T') $name ok=$ok"
done