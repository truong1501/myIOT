# Kết quả chạy lại toàn bộ test (13/12/2026, máy Windows)

Dùng để cập nhật Bảng 4.2 và Phụ lục A của báo cáo. Mọi test đều chạy trên máy tính, không cần board hay mạng.

| Nhóm | Lệnh | Kết quả |
|---|---|---|
| Firmware AquaNode: điều khiển quạt, bơm, thay nước, quy tắc đăng nhập web | `scripts\run_host_tests.ps1` (test_control) | Đạt |
| Firmware AquaNode: cảm biến khoảng cách (trung vị, timeout, lọc nhiễu) | test_distance | Đạt |
| Firmware AquaNode: bản tin MQTT, discovery HA, giới hạn buffer | test_mqtt | Đạt |
| Firmware AquaNode: quạt giữ nhiệt độ đặt, mô phỏng bể 24 h (11 kịch bản) | test_fan_pi | Đạt, ví dụ 0,5 °C/30 phút: tới 28,5 °C sau 2,0 h, thấp nhất 28,54 °C |
| Firmware AquaNode: OTA (guard, ảnh, chữ ký, quyết định khi khởi động) | test_ota | Đạt |
| Firmware Jarvis: báo thức | test_alarm | Đạt |
| Cầu nối CoreIOT (telemetry, RPC, ổ cắm, OTA, nạp file từ web Pi) | `python -m unittest discover -s tests` trong `hub/coreiot-bridge` | 40/40 đạt |
| Web Pi aquarium-web (đăng nhập, lịch, cài đặt Jarvis, token, khởi động lại dịch vụ, dữ liệu AI) | `python -m unittest test_lights test_settings` | 30/30 đạt (thêm nạp firmware) |
| Jarvis gateway (công cụ, Gemini Live, bộ nhớ, panel, MCP) | `python -m pytest tests` trong `hub/jarvis-gateway` | 250/250 đạt |
| Build firmware `nodemcu32` 1.4.4 | `pio run -e nodemcu32` | Thành công. Flash 80,7 %, RAM 16,3 % |
| Build firmware `yolo_uno` 1.4.4 (có TinyML) | `pio run -e yolo_uno` | Thành công. Flash 31,2 % (1 042 617 / 3 342 336 B), RAM 17,4 % |
| Ký gói OTA `aquanode-nodemcu32` 1.4.4 | `python tools/sign_fw.py nodemcu32` | Khoá khớp `ota_pubkey.h`, 1 064 296 B |
| Ký gói rollback demo `1.4.4-rbdemo` | `python tools/sign_fw.py nodemcu32_rollback_demo` | Khoá khớp, 1 064 072 B |

Bản 1.4.5 (cùng ngày, chỉ đổi điểm phát cài đặt AquaNode-XXXX thành luôn mở, trang web vẫn hỏi đăng nhập): host test
đạt; build nodemcu32 80,7 % flash, yolo_uno 31,2 %, nodemcu32_rollback_demo 80,7 %; gói đã ký `aquanode-nodemcu32`
1.4.5 (1 064 168 B), 1.4.5-rbdemo (1 063 944 B), `aquanode-yolo_uno` 1.4.5 (1 043 544 B), đã tải lên CoreIOT, chưa gán.

Bản 1.4.6 (sửa lỗi bơm tay không chạy): mốc "bắt đầu" do web/MQTT ghi bằng millis() đi trước `now` của vòng lặp vài ms, phép trừ không dấu tràn số nên bơm tay bị tắt ngay trong cùng vòng lặp (thay nước cũng dừng TIMEOUT, kiểm tra quạt hết giờ ngay). Sửa bằng `include/elapsed.h`; thêm test `test_stamp_ahead_of_now` (với code cũ test hỏng, với code mới đạt); toàn bộ host test đạt. Gói `aquanode-nodemcu32` 1.4.6 (SHA-256 1ce88b52…0210), 1.4.6-rbdemo, `aquanode-yolo_uno` 1.4.6 đã tải lên CoreIOT, checksum khớp. OTA cho AquaNode tank_01 (NodeMCU) lúc hai bơm tắt: gán 16:32:10, tải 16:32:10–16:32:29, VERIFIED 16:32:30, UPDATING 16:32:30, current_fw_version = 1.4.6 lúc 16:32:37, UPDATED 16:32:42 (32 s); sau cập nhật nước 26,6 °C, khoảng cách 9,2 cm, bơm 0, node online. Gói 1.4.7 và 1.4.7-rbdemo (không đổi code, để quay video OTA) đã build và ký trong `dist/`, chưa tải lên CoreIOT.

Thay đổi trong lần chạy này:
- Cầu nối CoreIOT: chỉ coi OTA là xong khi chính board báo UPDATED/FAILED. Trước đây bridge báo UPDATED ngay khi board
  khởi động bản mới, nên CoreIOT hiện UPDATED → UPDATING → UPDATED. Thêm test tự kiểm tra lỗi → rollback, và test
  mất bản tin UPDATED.
- Firmware 1.4.4: đăng nhập web mặc định admin / admin, đổi được tên và mật khẩu ở cuối trang; board gửi IP trong
  `nodes/<id>/fw`. Bơm vào/ra mặc định 40 % (bản cấu hình cũ cũng được đặt lại 40 %); bơm bật tay tự tắt sau 30 s
  (đổi được trên web, 5–600 s). Jarvis bật bơm 40 %, tối đa 30 s.
- aquarium-web: viết lại thành trang cài đặt gọn (xem `modules/aquarium/web/README.md`).

Không có test tự động: mô hình AI trên Pi (`hub/aqua-ai`, đánh giá bằng backtest, xem README của nó) và các phép
thử trên phần cứng (tràn, OTA thật, rollback), sẽ ghi lại bằng video.
