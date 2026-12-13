# Ghi chú làm việc của Claude (xuất từ bộ nhớ project, 13/12/2026)

Ghi chú tiếng Anh do các phiên Claude trước viết. Là ghi chú làm việc, cần kiểm tra lại nếu có thể đã thay đổi.

## Chung
- Thứ tự đã làm: T12/T13 → T11 → T14 OTA → T09 AI. Người dùng viết tiếng Việt.
- Quyết định OTA: được sửa code repo myIOT, chỉ commit khi người dùng bảo; version bắt đầu 1.4.0; bridge mở cổng 8443 trên Pi, chỉ LAN.
- Báo cáo: sửa docx qua unpack + lxml, giữ style mẫu (body firstLine 360, bullet numId 40, header bảng fill 038192, sz 21).
  Hình ch.3: 3.11 AI chart (placeholder), 3.12 dashboard, 3.13 control widgets, 3.14 alarm rules, 3.15 rule chain (placeholder),
  3.16 OTA diagram, 3.17 OTA screenshot (placeholder), 3.18 Jarvis sequence, 3.19 Jarvis photo. Bảng 3.6 AI RMSE, 3.7 alarm, 3.8 OTA timeline, 3.9 Jarvis tools.
  Tự chấm: công nghệ 8,0/8, nâng cao 1/1.

## T09 AI + TinyML
- Grey-box train trên Pi; neural net train trên Mac từ dữ liệu Pi/HA; .tflite đưa xuống ESP32 qua OTA.
- Code: repo hub/aqua-ai/ (deploy ~/hub/aqua-ai trên Pi), tinyml/. Telemetry ai_* trên device "AquaNode tank_01".
- τ=87 phút; RMSE 1h 0.158 (test 11/12) vs persistence 0.153; 10/12 0.147 vs 0.320; 09/12 0.78 (điều hoà). Anomaly FP 0.42%.
  TinyML 530 params, 3.6 KB int8, kém persistence → chỉ hiển thị. Sưởi có thermostat riêng ~27.06 °C.
- fw 1.4.2 OTA OK, TinyML 134–172 µs, tinyml_status=ok sau khi sửa ACL (backup acl.bak-20261213-tinyml).
- Retrain 6 h, archive data/archive/. Mac: train_and_ota.sh (dry-run OK; 1.4.3 chưa ship). Cần device token AquaNode trong ~/hub/aqua-ai/.env.
- KHÔNG publish bằng CoreIOT gateway token từ client thứ hai (đá phiên coreiot-bridge).

## T12/T13 CoreIOT alarms
- Device "AquaNode tank_01" (profile AquaNode) qua gateway "myIOT gateway". Keys: water_temperature_c, overflow, temperature_ok/distance_ok, fan_status (approaching|holding|cannot_reach|sensor_fail|idle). node_status là client attribute.
- Rule chain "AquaNode safety" (repo docs/coreiot-setup/rulechains/aquanode_safety.json) là default chain của profile; alarm đổi tên "Overflow auto-stop" để không trùng type với profile rule. 6 legacy alarm rules trong profile. Low temp clear ở ≥22.5. Bản cũ lỗi 89fafdf0-… vẫn còn.
- Còn: video test overflow → alarm + chuông + RPC log.

## T11 Dashboard
- Value stepper 22–31 °C bước 0.5 + 3 nút, RPC setSettings tới "AquaNode tank_01" (fan_mode setpoint).
- Keys setSettings: fan_mode auto|fixed|setpoint; fan_sp_c; fan_cool_rate_c_per_30min. Key sai bị bỏ qua im lặng.
- Telemetry: fan_setpoint_c, cool_rate_c_per_h. Có backup dashboard "myIOT_Dashboard (backup 2026-12-12)".

## T14 OTA
- CoreIOT OTA package → coreiot-bridge nhận fw_* → tải bằng device token, kiểm SHA-256, HTTPS :8443 → MQTT set/ota → ESP32 kéo về, kiểm chữ ký ECDSA P-256, self-test 120 s (rollback).
- Code: firmware src/ota.cpp, include/ota_*.h, tools/ (gen_ota_keys, sign_fw, make_ota_ca.sh), bridge/ota.py, docs/ota.md. Env nodemcu32_rollback_demo cho video rollback.
- Topics aquarium/v1/tank_01/nodes/<id>/set/ota, .../ota, .../fw. Trạng thái: fw_state/fw_error/current_fw_version.
- Upload gói OTA lên CoreIOT làm tay (Chrome không fetch localhost được). Lỗi nhỏ: bridge báo UPDATED trước node.
- Cảm biến cần 5V, không thì self-test fail → rollback.

## Ổ cắm Tuya / Jarvis
- Mapping cuối: outlet_1 lọc, outlet_2 đèn hồ, outlet_3 sưởi, outlet_4 CO2, switch.work_desk_aquarium_socket_outlet_5 IoT (không tắt).
- coreiot-bridge bridge/sockets.py: device "Aquarium sockets tank_01", RPC set<Name>/get<Name>/setSwitch/getSwitches; READONLY iotpower; CONFIRM_OFF filter,heater.
- Quạt: 2 chế độ "Tự động"=setpoint (mặc định 28.5), "Cố định"=fixed.
- Jarvis firmware: modules/jarvis-device/firmware (PlatformIO, ESP32-S3, LovyanGFX), cổng /dev/cu.usbmodem5B910057261. Build trên Mac cần LOCALAPPDATA=$HOME/.cache, ~/.jarvis.env.
- Gateway hub/jarvis-gateway: deploy = copy gateway/*.py + config/config.yaml, docker compose up -d --build. Backup trên Pi tới backup-20261212-f/.
- AquaNode YOLO UNO: /dev/cu.usbmodem101, node aquanode_541b45bdf5f0. HA entity không có hậu tố _3 (select.aquanode_fan_mode, number.aquanode_fan_speed/fan_setpoint/fill_duty/drain_duty, sensor.aquanode_water_temperature). unique_id theo tank (aquanode_tank_01_*). Bể thứ 2 cần MQTT user/ACL riêng.
- Còn mở: giới hạn bơm 60 s/100% chưa được người dùng xác nhận; đèn hồ chưa có entity HA riêng (placeholder) – kiểm tra lại.

## Tài liệu Claude Docs (account cũ, có thể không mở được từ account mới)
- Hướng dẫn T11: https://claude.ai/artifact/YYJJMdz1WVUykt2wPvKes3
- Kế hoạch T14 OTA: https://claude.ai/artifact/XfUrfkfPGnM2aRD277odwV
