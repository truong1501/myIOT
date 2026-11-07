# AquaNode: YOLO UNO ESP32-S3 điều khiển hồ cá

Firmware PlatformIO + Arduino (environment `yolo-uno`), chạy liên tục (không deep sleep):

- Đo nhiệt độ nước (DS18B20), khoảng cách tới mặt nước (HY-SRF05, trung vị 5 mẫu),
  đầu dò chống tràn analog.
- Quạt 12 V tự chỉnh tốc độ theo nhiệt độ nước.
- Thay nước: bơm ra / bơm vào theo **cm mực nước**, tự dừng theo cảm biến siêu âm.
- Web cấu hình ngay trên board (WiFi, MQTT, cài đặt hồ), có AP + captive portal khi mất WiFi.
- MQTT liên tục tới Mosquitto trên Raspberry Pi, Home Assistant Discovery.
- Web dashboard trên Pi (`pi_web/`): lịch bật/tắt đèn Tuya qua Home Assistant, thay nước, cài đặt.

## Tài liệu sơ đồ (mở bằng trình duyệt)

| Sơ đồ | Nội dung |
| --- | --- |
| [Kiến trúc](docs/architecture.html) | Cảm biến → ESP32 → Mosquitto → Web Pi / Home Assistant → đèn Tuya |
| [Máy trạng thái thay nước](docs/water-change-state.html) | Nghỉ → Bơm ra → Bơm vào, các kết quả DONE / OVERFLOW / TIMEOUT |
| [Đường cong quạt](docs/fan-curve.html) | Công suất quạt theo nhiệt độ, vùng trễ, failsafe |
| [Luồng lệnh MQTT](docs/mqtt-command-sequence.html) | Web Pi gửi lệnh, ESP32 kiểm tra an toàn, trả kết quả qua `state.cmd` |

## Chân tín hiệu

| Thiết bị | Header | GPIO | Vai trò |
| --- | --- | --- | --- |
| D4184 bơm 1 | A0 | 1 | **Bơm vào** (cấp nước) |
| D4184 bơm 2 | A1 | 2 | **Bơm ra** (hút nước) |
| D4184 quạt 12 V | A3 | 4 | Quạt làm mát |
| DS18B20 DATA | D2 | 5 | Nhiệt độ nước |
| HY-SRF05 TRIG | D3 | 6 | |
| HY-SRF05 ECHO (sau chia áp) | D4 | 7 | |
| Đầu dò mực nước OUT | D5 | 8 | ADC1_CH7, **chống tràn** |
| Nút BOOT | – | 0 | Giữ 5 s khi đang chạy = xoá cấu hình |

Chân tập trung trong `include/board_pins.h`. PWM D4184: 1 kHz, 10 bit (LEDC kênh 0–2).

Lưu ý phần cứng:

- **Đầu dò mực nước phải cấp 3,3 V** (hoặc chia áp): ADC chỉ đo tới ~3,1 V và chân
  GPIO8 không chịu 5 V. Ngưỡng tràn mặc định 1500 mV, chỉnh trên web.
- D4184 lái gate bằng 3,3 V: đủ cho bơm/quạt nhỏ; tải lớn cần kiểm tra nhiệt MOSFET.
  Dùng pull-down ngoài ở chân PWM để bơm OFF trong lúc reset/nạp code.
- ECHO -> 1 kΩ -> GPIO7 -> 2 kΩ -> GND. DS18B20 DATA kéo lên 3V3 bằng 4,7 kΩ.

## An toàn (chạy trên ESP32, không phụ thuộc mạng)

1. **Chống tràn**: đầu dò ≥ ngưỡng thì bơm vào bị ngắt ngay, mọi lệnh bơm vào bị từ chối.
2. **Mức đầy**: người dùng đặt khoảng cách cảm biến → mặt nước khi hồ đầy. Bơm vào không
   bao giờ vượt mức này; chưa đặt mức đầy thì không cho bơm vào tự động.
3. **Giới hạn thời gian** mỗi pha bơm (mặc định 600 s) và dừng nếu mất tín hiệu siêu âm > 5 s.
4. **Quạt failsafe**: mất cảm biến nhiệt độ > 10 s thì quạt chạy 100%.
5. Khởi động lại: mọi bơm OFF, quạt về chế độ tự động.

## Thay nước

Siêu âm nhìn xuống mặt nước: bơm ra làm khoảng cách **tăng**, bơm vào làm khoảng cách **giảm**.

- *Thay nước*: bơm ra `drain_cm`, sau đó bơm vào `fill_cm` (không vượt mức đầy).
- *Chỉ bơm ra* / *Chỉ bơm vào*: một pha.
- *Dừng*: tắt mọi bơm. Chỉnh bơm tay trong lúc chạy cũng huỷ chương trình.

## Web trên board

Mở `http://<IP board>/` (IP in ra Serial), đăng nhập `admin` / `ADMIN_PASSWORD` trong
`include/secrets.h` (đổi được trên web). Nếu không vào được WiFi trong 20 s, board phát
WiFi `AquaNode-XXXX` (mật khẩu = mật khẩu admin), mở `http://192.168.4.1/` để cấu hình.

Cấu hình lưu trong NVS. Lần đầu (hoặc sau khi giữ BOOT 5 s) lấy giá trị từ `secrets.h`.

## Build / nạp / test

```powershell
pio run -e yolo-uno -t upload --upload-port COMx
pio device monitor -e yolo-uno --port COMx --baud 115200
```

Nếu board kẹt `waiting for download` (không in gì), chip đang ở chế độ nạp: rút/cắm lại USB
hoặc đổi cổng USB, không giữ BOOT. Test logic trên PC (MSVC hoặc g++, cần ArduinoJson từ
`.pio/libdeps`): `tests/test_distance.cpp`, `tests/test_mqtt.cpp`, `tests/test_control.cpp`.

Serial in một dòng trạng thái mỗi 5 s, ví dụ:

```text
T=28.50C dist=15.3cm level=420mV | in=0% out=0% fan=68%(auto) wc=idle | wifi=192.168.101.12 mqtt=connected
```

Xem thêm: [MQTT.md](MQTT.md), [broker/README.md](broker/README.md), [pi_web/README.md](pi_web/README.md).
