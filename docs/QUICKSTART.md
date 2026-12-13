# Hướng dẫn nhanh: dựng lại myIOT từ đầu

Trang này đi theo thứ tự, từ phần cứng tới CoreIOT. Mỗi bước có một dòng **Kiểm tra** để biết bước đó đã chạy đúng
chưa. Chi tiết của từng bước nằm trong README của thư mục tương ứng (có link).

## Hệ thống trong một phút

```
 cảm biến + bơm + quạt          Raspberry Pi 4 (Docker)                         Internet
┌──────────────────────┐ MQTT  ┌───────────────────────────────────┐ MQTT    ┌─────────────┐
│ AquaNode (ESP32)     │──────►│ Mosquitto :1883                   │────────►│ CoreIOT     │
│ web trên board, AP   │◄──────│ coreiot-bridge (gateway, RPC, OTA)│◄────────│ dashboard,  │
└──────────────────────┘       │ aquarium-web :8080, aqua-ai :8090 │  RPC/OTA│ rule, alarm │
┌──────────────────────┐  WS   │ jarvis-gateway :8765              │         └─────────────┘
│ Jarvis (ESP32-S3)    │──────►│ Home Assistant :8123 (ổ cắm Tuya) │──► Gemini / OpenAI
└──────────────────────┘       └───────────────────────────────────┘
```

- **AquaNode** tự giữ an toàn cho bể (khoá tràn, fail-safe quạt, giới hạn thời gian bơm) ngay trên chip, kể cả
  khi mất mạng.
- **Pi** là gateway: broker MQTT, cầu nối CoreIOT, trang web cục bộ, AI dự đoán nhiệt độ, gateway giọng nói.
- **CoreIOT** chỉ thấy một thiết bị gateway `myIOT`; các thiết bị con `AquaNode tank_01`, `Jarvis room tank_01`,
  `Aquarium sockets tank_01` do bridge tự tạo.

| Thành phần | Ở đâu | Địa chỉ | Kiểm tra nhanh |
| --- | --- | --- | --- |
| AquaNode | ESP32 NodeMCU-32S (hoặc YOLO UNO) | `http://<IP board>/`, AP `AquaNode-XXXX` | serial: `mqtt=connected` |
| Mosquitto | Pi `~/hub/mosquitto` | `192.168.1.7:1883` | `docker ps` có `mosquitto-mosquitto-1` |
| coreiot-bridge | Pi `~/hub/coreiot-bridge` | OTA `https://<Pi>:8443` | log: `connected to CoreIOT` |
| aquarium-web | Pi `~/hub/aquarium-web` | `http://192.168.1.7:8080` | trang hiện nhiệt độ nước |
| aqua-ai | Pi `~/hub/aqua-ai` (systemd timer) | `http://192.168.1.7:8090` | CoreIOT có `ai_pred_temp_30m` |
| jarvis-gateway | Pi `~/hub/jarvis-gateway` | `ws://<Pi>:8765` | thiết bị Jarvis nói được |
| Home Assistant | Pi `~/docker/homeassistant` | `http://192.168.1.7:8123` | thấy entity `sensor.aquanode_*` |

## Bước 1. Phần cứng AquaNode

Nối theo bảng chân trong [modules/aquarium/firmware/README.md](../modules/aquarium/firmware/README.md#pins) và Mục
3.1 của báo cáo (NodeMCU: DS18B20 GPIO 4, HY-SRF05 TRIG/ECHO 18/19, đầu dò tràn GPIO 34 có điện trở 47 kΩ xuống
GND, MOSFET D4184 cho bơm vào/bơm ra/quạt ở GPIO 25/26/27, PWM 20 kHz + lọc LC). Nguồn 12 V cho bơm và quạt,
buck 5 V cho board; nối chung GND.

**Kiểm tra:** cấp nguồn khi chưa cắm bơm; đo VIN ≥ 4,8 V khi quạt chạy 100 % (sụt áp làm ESP32 reset).

## Bước 2. Nạp firmware AquaNode (lần đầu bằng USB)

```powershell
copy modules\aquarium\firmware\include\secrets.example.h modules\aquarium\firmware\include\secrets.h
# điền Wi-Fi, IP broker, user/mật khẩu MQTT aquanode_01 vào secrets.h (file này không vào git)
cd modules\aquarium\firmware
python -m platformio run -e nodemcu32 -t upload
python -m platformio device monitor -e nodemcu32 -b 115200
```

Trên PC này `pio.exe` bị Smart App Control chặn nên dùng `python -m platformio`. Trước khi nạp bản mới, build cả
`nodemcu32` và `yolo_uno` rồi chạy `scripts\run_host_tests.cmd`.

**Kiểm tra:** serial in nhiệt độ, khoảng cách và `mqtt=connected`. Nếu chưa có Wi-Fi, board phát AP
`AquaNode-XXXX` sau 20 s; vào `http://192.168.4.1/`, đăng nhập `admin / admin`, nhập Wi-Fi và MQTT rồi đổi mật khẩu.
Đặt **mức đầy** trên trang web của board trước khi dùng thay nước tự động.

## Bước 3. Pi: Docker và Mosquitto

Pi 4 chạy Raspberry Pi OS 64-bit, có Docker + Compose, truy cập bằng `ssh myraspberry@myraspberry` (Tailscale) hoặc
`192.168.1.7` trong LAN. Pi không có bản git: chép thư mục từ PC lên, không bao giờ chép đè `.env`, `data/`,
`config/passwords` ([hub/README.md](../hub/README.md)).

```powershell
scp -r hub\mosquitto hub\scripts myraspberry@myraspberry:~/hub/
ssh myraspberry@myraspberry "cd ~/hub/mosquitto && docker compose up -d"
```

Tạo mật khẩu cho từng user trong ACL (bạn tự gõ, không lưu vào repo): xem
[hub/mosquitto/README.md](../hub/mosquitto/README.md#users). Thêm watchdog vào cron
(`*/2 * * * * $HOME/hub/scripts/ensure_containers.sh`).

**Kiểm tra:** client ẩn danh bị từ chối; AquaNode kết nối được (serial `mqtt=connected`).

## Bước 4. Home Assistant

HA chạy sẵn ở `~/docker/homeassistant`. Thêm tích hợp MQTT (user `ha_01`) và Tuya cho 5 ổ cắm. AquaNode tự khai báo
14 entity qua MQTT discovery. aqua-ai đọc lịch sử HA (chỉ đọc), jarvis-gateway và coreiot-bridge gọi REST của HA bằng
long-lived token đặt trong `.env`.

**Kiểm tra:** HA có `sensor.aquanode_water_temperature`, `sensor.aquanode_fan`, các `switch.aquarium_socket_*`.

## Bước 5. aquarium-web (trang cục bộ, T10)

Theo [modules/aquarium/web/README.md](../modules/aquarium/web/README.md#deploy-from-the-pc-the-pi-is-myraspberrymyraspberry):
chép thư mục, tạo `.env` từ `.env.example`, `docker compose up -d --build`, chạy một lần
`sh ~/hub/aquarium-web/deploy/install_apply.sh`.

**Kiểm tra:** `http://192.168.1.7:8080`, đăng nhập `admin / admin` (đổi ở cuối trang), số liệu cập nhật mỗi 2 s.

## Bước 6. CoreIOT và coreiot-bridge (T08, T11–T15)

Làm đúng [docs/coreiot-setup/README.md](coreiot-setup/README.md): tạo device `myIOT` bật **Is gateway**, lấy access
token, tạo user MQTT `coreiot_bridge`, chạy bridge với `.env` của bạn. Không chạy file `docker-compose.yml`
tb-gateway mà CoreIOT gợi ý (hai chương trình cùng token sẽ đá phiên nhau). Sau đó tạo alarm rule, rule chain
(`docs/coreiot-setup/rulechains/aquanode_safety.template.json`) và dashboard.

**Kiểm tra:** gateway `myIOT` Active, `AquaNode tank_01` có Latest telemetry và `node_status = online`; RPC
`getState` trên dashboard trả về trong < 1 s.

## Bước 7. OTA có chữ ký (T14, một lần)

Tạo khoá ký và CA theo [docs/ota.md](ota.md#one-time-setup-by-hand) (`tools/gen_ota_keys.py`,
`tools/make_ota_ca.sh`); khoá riêng chỉ nằm ở `~/.aquanode-keys`, không vào repo. Mỗi lần phát hành: tăng
version trong `platformio.ini`, build, `python tools/sign_fw.py nodemcu32`, tạo gói OTA trên CoreIOT (title
`aquanode-nodemcu32`) và gán cho `AquaNode tank_01`. Không gán OTA khi bơm đang chạy (node sẽ từ chối).

**Kiểm tra:** `fw_state` đi DOWNLOADING → … → UPDATED trong khoảng 30–60 s, `current_fw_version` đổi.

## Bước 8. aqua-ai (AI trên gateway, T09)

Theo [hub/aqua-ai/README.md](../hub/aqua-ai/README.md#6-cài-đặt-và-chạy-trên-pi): chép thư mục, tạo `.venv`, điền
access token thiết bị AquaNode vào `~/hub/aqua-ai/.env`, chạy `sh ~/hub/aqua-ai/deploy/install_timers.sh`.
Train mỗi 6 giờ, dự đoán mỗi 5 phút.

**Kiểm tra:** `systemctl list-timers | grep aqua`; CoreIOT có `ai_pred_temp_30m`, `ai_pred_temp_60m`; trang
`http://192.168.1.7:8090` tải được CSV.

## Bước 9. Jarvis

Gateway: [hub/jarvis-gateway/README.md](../hub/jarvis-gateway/README.md#deploy) (khoá Gemini/OpenAI trong `.env`).
Thiết bị: [modules/jarvis-device/README.md](../modules/jarvis-device/README.md) (`secrets.h`, nạp bằng USB).
PC agent/client tuỳ chọn.

**Kiểm tra:** bấm nút trên Jarvis, hỏi "nhiệt độ hồ cá bao nhiêu", có tiếng trả lời trong khoảng 1–2 s.

## Bước 10. Kiểm thử toàn bộ

```powershell
scripts\run_host_tests.cmd                                   # firmware AquaNode (logic, g++/MSVC)
cd hub\coreiot-bridge; python -m unittest discover -s tests
cd hub\jarvis-gateway; python -m pytest tests
cd modules\aquarium\web; python -m unittest test_lights test_settings
```

Số đo vận hành và cách đo lại: [docs/test-results-2026-12-13.md](test-results-2026-12-13.md). Chỉnh bộ PI của
quạt từ dữ liệu: [hub/aqua-ai/tools/README-pi-tuning.md](../hub/aqua-ai/tools/README-pi-tuning.md).
