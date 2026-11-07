#!/bin/sh
# Run by cron every 2 minutes: Docker once left the MQTT broker stopped after a power cut, despite its restart policy.
# Starting a running container does nothing. To stop one on purpose, comment out the cron line first.
LOG="$HOME/ai_api/data/ensure_containers.log"
for name in aquarium-mqtt-mosquitto-1 homeassistant ai_api-gateway-1; do
  state=$(docker inspect --format '{{.State.Status}}' "$name" 2>/dev/null) || continue  # Docker is still starting
  case "$state" in
    running|restarting) ;;
    *)
      docker start "$name" >/dev/null 2>&1
      echo "$(date '+%F %T') $name was $state, started" >> "$LOG"
      ;;
  esac
done
