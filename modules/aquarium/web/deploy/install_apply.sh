#!/bin/sh
# Installs the restart helper as a systemd --user unit (no sudo; the Pi user has lingering enabled, so it runs
# without a login). Run once on the Pi after copying the folder:  sh ~/hub/aquarium-web/deploy/install_apply.sh
#   sh deploy/install_apply.sh --remove   # stop + remove
set -eu
cd "$(dirname "$0")"
UNIT_DIR="$HOME/.config/systemd/user"
if [ "${1:-}" = "--remove" ]; then
  systemctl --user disable --now aquarium-web-apply.path || true
  rm -f "$UNIT_DIR/aquarium-web-apply.path" "$UNIT_DIR/aquarium-web-apply.service"
  systemctl --user daemon-reload
  exit 0
fi
mkdir -p "$UNIT_DIR" ../data/apply
cp aquarium-web-apply.path aquarium-web-apply.service "$UNIT_DIR/"
systemctl --user daemon-reload
systemctl --user enable --now aquarium-web-apply.path
systemctl --user status aquarium-web-apply.path --no-pager | head -5