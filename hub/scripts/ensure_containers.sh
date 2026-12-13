#!/bin/sh
# Run by cron every 2 minutes: Docker once left the MQTT broker stopped after a power cut, despite its restart policy.
# Starting a running container does nothing. To stop one on purpose, comment out the cron line first.
# Add a container here when a module adds a hub service (see each module.yaml, hub_services).
LOG="$HOME/hub/jarvis-gateway/data/ensure_containers.log"
for name in mosquitto-mosquitto-1 homeassistant jarvis-gateway-1 aquarium-web-web-1 coreiot-bridge-bridge-1; do
  state=$(docker inspect --format '{{.State.Status}}' "$name" 2>/dev/null) || continue  # Docker is still starting
  case "$state" in
    running|restarting) ;;
    *)
      docker start "$name" >/dev/null 2>&1
      echo "$(date '+%F %T') $name was $state, started" >> "$LOG"
      ;;
  esac
done
