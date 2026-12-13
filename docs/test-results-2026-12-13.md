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

## Đo lại khi hệ thống chạy ổn định (tối 13/12/2026)

AquaNode NodeMCU firmware 1.4.6, quạt chế độ giữ nhiệt độ đặt 27,5 °C, phòng khoảng 33 °C. Chỉ đọc: không bật
bơm, không đổi quạt, không gán OTA. Bảng đầy đủ (cách đo, số cũ, số mới, giải thích) là Bảng 4.3 của báo cáo.

| Chỉ số | Cách đo | Kết quả |
|---|---|---|
| Bridge xử lý 1 bản tin state | `hub/coreiot-bridge/tools/bench_bridge.py` (20 000 bản tin, 50 RPC) | PC 24 µs, Pi 86 µs; gửi 12,5 %; RPC overhead PC 1,3 ms, Pi 0,9 ms |
| Pi nhận → dashboard CoreIOT | `tools/capture_mqtt.py` trên Pi + WebSocket CoreIOT trong trình duyệt, ghép theo `uptime_s`, trừ lệch đồng hồ 354 ms, 150 bản tin | 2,78 s (p95 2,95; max 4,18); 2,45 s là bridge gộp bản tin, CoreIOT → trình duyệt 0,33 s |
| Chu kỳ state, mất bản tin | `tools/analyse_capture.py`, 25 phút | 10,00 s (max 10,19), 0 mất; CoreIOT 6 giờ không trống > 30 s |
| Nhiễu cảm biến | 150 mẫu, nước đứng yên | DS18B20 0,024 °C; HY-SRF05 thô 0,39 cm, sau trung vị 0,26 cm; đầu dò tràn khô 253 ± 31 mV |
| Mạng | ping 30 lần, GET 30 lần | Pi → board 70 ms (20–161); web board 80 ms; web Pi 4 ms; trang AI 31 ms |
| RPC đọc qua CoreIOT | `getState` từ trình duyệt, 30 lần | ≈ 710 ms, 30/30 |
| OTA 1.4.4 → 1.4.6 (NodeMCU) | `fw_state` trên CoreIOT | 32 s (tải 19 s) |
| Dự báo AI thật (200 lần) | so với nhiệt độ đo sau 30/60 phút | RMSE 60 phút 0,85 °C, persistence 0,41: mô hình coi duty quạt không đổi, bộ PI lại bật/tắt quạt |
| Bất thường (backtest 4 244 phút) | `hub/aqua-ai/backtest_anomaly.py` | báo nhầm 2,45 %; 3 lỗi giả lập đều phát hiện (trễ 0/0/4 phút) |
| Build 1.4.7 | PlatformIO | NodeMCU RAM 16,3 % flash 80,7 %; YOLO UNO RAM 17,4 % flash 31,2 % |

Chưa đo, cần chạy bơm hoặc quạt (chờ đồng ý, có người theo dõi bể): thời gian ngắt bơm vào khi tràn, lưu lượng bơm
vào/ra ở 40 %, thời gian một lần thay nước. Không thử duty 25 %: dưới 30 % quạt gần như không làm mát và kêu, giữ min duty 35 %.
Phép thử nhảy bậc duty quạt 40 → 60 % chạy tối 13/12, kết quả ở cuối file. Không đo lại (tốn phí API hoặc phải khởi động lại dịch vụ): độ trễ giọng nói, Jarvis kết nối lại. TinyML: YOLO
UNO đang tắt.

Tinh chỉnh PI của quạt: [hub/aqua-ai/tools/README-pi-tuning.md](../hub/aqua-ai/tools/README-pi-tuning.md)
(Mục 4.4 của báo cáo). Kết luận: giữ Kp 20, Ti 300 s, k_outer 3 (hoặc 2); giới hạn là công suất quạt và min duty.

### Phép thử nhảy bậc duty quạt (13/12, 21:40–22:37)

`hub/coreiot-bridge/tools/fan_step_test.py` (chạy trong container bridge): lưu cài đặt quạt, cố định 40 % trong
56 phút, rồi 60 %; tự dừng và khôi phục nếu nước ra ngoài 24–29,5 °C, cảm biến lỗi, tràn, bơm chạy, board im lặng.
Bước 60 % dừng sau 2,5 phút theo yêu cầu (bật máy lạnh, rút nguồn 12 V); cài đặt trả về setpoint 27,5 °C, Kp 20,
Ti 300 s, k_outer 3, min duty 35 %, đọc lại đúng. Phân tích: `hub/aqua-ai/tools/fan_step_ident.py`.

| | Quạt 100 % (1 giờ trước) | Quạt 40 % (56 phút) |
|---|---|---|
| Nước ấm lên | 0,25 °C/h | 0,29 °C/h |
| Phòng, độ ẩm | 33,2 °C, 63 % | ≈ 33,8 °C, 54 % |

Mô hình 7 ngày (a = 0,3) dự đoán nước ấm nhanh hơn khoảng 0,5 °C/h sau bước nhảy (RMSE 0,20 °C trong 2 giờ). Khớp lại
cho a ≈ 0–0,2: ở 40 % quạt làm mát 85–100 % so với 100 %, tức gần như chỉ bật/tắt. Giữ Kp/Ti; min duty 30–40 %.
