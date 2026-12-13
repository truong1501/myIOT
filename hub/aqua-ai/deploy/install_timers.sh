#!/bin/sh
# Installs and starts the aqua-ai timers and the download page (aqua-ai-web, port 8090, LAN) on the Pi. NOT run automatically: run it by hand once
# AQUANODE_ACCESS_TOKEN is in .env (predict.py publishes over the CoreIOT HTTP device API).
#   sh deploy/install_timers.sh            # install + enable
#   sh deploy/install_timers.sh --remove   # stop + remove
set -eu
cd "$(dirname "$0")"
if [ "${1:-}" = "--remove" ]; then
  sudo systemctl disable --now aqua-ai-predict.timer aqua-ai-train.timer aqua-ai-web.service || true
  sudo rm -f /etc/systemd/system/aqua-ai-predict.* /etc/systemd/system/aqua-ai-train.* /etc/systemd/system/aqua-ai-web.service
  sudo systemctl daemon-reload
  exit 0
fi
sudo cp aqua-ai-predict.service aqua-ai-predict.timer aqua-ai-train.service aqua-ai-train.timer aqua-ai-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now aqua-ai-predict.timer aqua-ai-train.timer aqua-ai-web.service
systemctl list-timers 'aqua-ai-*'
