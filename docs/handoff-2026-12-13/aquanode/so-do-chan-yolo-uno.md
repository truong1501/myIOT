# Sơ đồ chân AquaNode trên YOLO UNO (ESP32-S3)

Nguồn: modules/aquarium/firmware/include/board_pins.h và firmware/README.md (12/12/2026). Firmware bản `yolo_uno` đã build thành công.

| Thiết bị | ESP32 NodeMCU cũ (GPIO) | YOLO UNO: chân in | YOLO UNO: GPIO | Ghi chú |
|---|---|---|---|---|
| D4184 bơm cấp (PWM) | **25** | **A0** | 1 | |
| D4184 bơm xả (PWM) | **26** | **A1** | 2 | |
| D4184 quạt 12V (PWM) | **27** | **A3** | 4 | Bỏ qua A2 (strapping) |
| DS18B20 DATA | **4** | **D2** | 5 | Kéo lên 4.7 kΩ lên 3V3 |
| HY-SRF05 TRIG | **18** | **D3** | 6 | |
| HY-SRF05 ECHO (sau cầu chia áp) | **19** | **D4** | 7 | ECHO → 1 kΩ → chân, 2 kΩ xuống GND |
| Cảm biến tràn (OUT/S) | **34** | **D5** | 8 | Cấp 3.3 V, 47 kΩ xuống GND |
| Nút BOOT | 0 | – | 0 | Giữ 5 s = xoá cấu hình |
| Nguồn 5 V từ buck | **VIN** | **5V** | – | Không cấp 5 V vào bo khi đang cắm USB máy tính |
| GND | GND | GND | – | GND chung cho tất cả |

## Nguồn và mức điện áp
- **GND chung** cho tất cả: YOLO UNO, buck, 3 module D4184, nguồn 12 V bơm/quạt, mọi cảm biến.
- **HY-SRF05** cấp 5 V. ECHO → điện trở 1 kΩ → D4 (GPIO7), và từ D4 điện trở 2 kΩ xuống GND.
- **DS18B20** cấp 3V3, điện trở 4.7 kΩ giữa DATA và 3V3.
- **Cảm biến tràn** cấp **3.3 V** (GPIO8 không chịu 5 V; nếu cấp 5 V phải có cầu chia áp). Nên thêm ~47 kΩ từ S xuống GND.
- **D4184**: nên thêm 10 kΩ kéo xuống GND ở mỗi chân PWM (A0, A1, A3) để bơm không tự chạy khi khởi động/nạp firmware.
- **Không cắm** vào GPIO19/20 (USB D+/D-), GPIO26–37 (flash/PSRAM), GPIO0/3/45/46 (strapping).

## Sau khi cắm xong
1. Cắm YOLO UNO vào Mac bằng cáp USB-C (hiện dạng `/dev/cu.usbmodem…`).
2. Nạp: `pio run -e yolo_uno -t upload --upload-port /dev/cu.usbmodemXXXX`
3. Bo mới phát WiFi riêng (AP): vào trang web của bo nhập WiFi, tài khoản MQTT `aquanode_01`, ngưỡng tràn, mức đầy.
4. Entity trong HA có thể đổi đuôi → sửa lại config Jarvis cho khớp.
