# Modules and the hub

## The idea

A **module** is one kind of device. Its folder holds everything for that device:

- the firmware;
- any hub service it needs;
- its gateway plugin;
- its docs.

A module must **work without the hub**. Safety, its local web page and its basic function all run on the device. The **hub** (the Pi) is optional and adds:

- the MQTT broker;
- Home Assistant;
- the Jarvis voice gateway;
- history and dashboards.

```
modules/<name>/
  module.yaml        what the module needs from the hub (read by people today, by tooling later)
  README.md          build, flash, configure, deploy
  firmware/          PlatformIO project (standalone; Build/Upload in VS Code)
  web/ ...           optional hub service with its own compose.yaml
  gateway_plugin/    optional Jarvis tools (planned)
  docs/              how it works + diagrams
```

## `module.yaml`

The file is **descriptive this round**. Keep it accurate by hand: no script reads it yet.

| Key | Meaning |
| --- | --- |
| `name` | folder name, also the prefix for HA entity ids where possible |
| `standalone` | `true` if the device keeps working with no hub |
| `firmware` | `{dir, env, board}` for PlatformIO and `scripts/flash.cmd` |
| `mqtt.users` | broker users this module needs (must exist in `hub/mosquitto/config/acl` + passwords) |
| `mqtt.topics` | topic subtree the module owns |
| `hub_services` | compose files to deploy under `~/hub/<service>` (and add to the watchdog) |
| `gateway_plugin` | `none`, `planned`, or a path to a plugin |
| `ha_entities` | entity ids the module creates through discovery |

## Node MQTT contract

New nodes should follow AquaNode's pattern so that HA, aquarium-web and Jarvis can treat them the same way:

- `<base>/nodes/<id>/status`: `online`/`offline`, retained, set as the LWT.
- `<base>/nodes/<id>/state`: full JSON state, sent on change and on a timer. It includes `cmd {seq, name, error}`.
- `<base>/nodes/<id>/settings`: retained JSON. The device's NVS is the **single source of truth**.
- `<base>/nodes/<id>/set/<name>`: commands. Refusals come back in `state.cmd.error`.
- HA discovery entries with `unique_id` `<device_id>_<key>` and `default_entity_id` `<component>.<module>_<key>`.

## Adding a module

1. Copy the folder shape above.
2. For the firmware, start from `templates/yolouno-platformio` and point `boards_dir` at `shared/boards`.
3. Add the module's users to `hub/mosquitto/config/acl`, then create their passwords on the Pi.
4. Add any hub service to `~/hub/<name>` and to the container list in `hub/scripts/ensure_containers.sh`.
5. Add its entities to the Jarvis allowlist in `hub/jarvis-gateway/config/config.yaml` if voice control is wanted.

## Plugin roadmap (next rounds)

| Item | Today | Plan |
| --- | --- | --- |
| Gateway plugins | Aquarium logic is inside the core gateway: the `show_aquarium_screen` tool, `manage_notes kind=aquarium`, the aquarium journal in `morning_brief`, `DailyLevel` in `panel.py` | Add `plugins: [aquarium]` to `config.yaml`. Each plugin registers its tool schemas, handlers and panel fields, and lives in `modules/<name>/gateway_plugin/` |
| Hub discovery | `192.168.1.7` is hardcoded in the Jarvis firmware and in `pc_client` | mDNS: the gateway advertises `_jarvis._tcp` and the broker `_mqtt._tcp`; devices resolve `myraspberry.local` |
| Device config | Jarvis has Wi-Fi and gateway settings compiled into `secrets.h` | Shared `node_core` library: NVS config, AP and captive portal, web page, OTA ([design/web-config.md](design/web-config.md)) |
| ACL generation | `acl` is edited by hand | Script builds `acl` from every `module.yaml` and prints the `mosquitto_passwd` commands for missing users |
| Jarvis room sensor | Ad-hoc topics | Node contract: `nodes/jarvis_<mac>/{status,state,settings}` |
| Alarms | Done (Round 2): stored on the device, beep ring, `manage_alarm` tool | — ([design/alarm.md](design/alarm.md)) |
