# myIOT – Bàn giao và kế hoạch tiếp theo (cập nhật 13/12/2026)

Repo nằm trong OneDrive: trên Mac `~/Library/CloudStorage/OneDrive-Personal/myIOT`, trên PC Windows `C:\Users\nguye\OneDrive\myIOT`.
**Mọi thay đổi trong repo vẫn CHƯA commit.** Chỉ commit khi Truong yêu cầu và OneDrive không đang đồng bộ.

## 1. Hệ thống hiện tại

| Thành phần | Trạng thái |
|---|---|
| AquaNode | YOLO UNO (board mượn, nóng ~60 °C) chỉ dùng demo OTA + TinyML (fw 1.4.0–1.4.2). Node đang chạy (13/12 chiều) là **NodeMCU `aquanode_a02b18ebd724`, IP 192.168.101.58, fw 1.4.4** (OTA từ CoreIOT 12:22). NodeMCU `aquanode_4882c0bd9e7c` (IP .27, fw 1.4.3, TinyML tắt) đang offline, **Tank ID `tank_01`**, HA giữ entity cũ. HY-SRF05 đã lắp lại, đo ổn định (8,3 cm, `distance_valid = true`, 12:11 ngày 13/12). Sáng 13/12 board `a02b18ebd724` từng tự reset mỗi 80–90 s (nghi sụt áp khi quạt 100 % lúc khởi động); chiều 13/12 đã chạy liên tục hơn 57 phút trước khi OTA, không reset. Chu kỳ: khoảng cách 0,5 s, gửi MQTT 10 s, AI Pi dự đoán 5 phút, train lại 6 giờ. |
| Quạt | 2 chế độ: **Tự động** (giữ nhiệt độ đặt, PI tầng) và **Cố định**. |
| Pi (192.168.1.7) | Mosquitto, Home Assistant, Jarvis gateway, **coreiot-bridge** (có OTA HTTPS cổng 8443 chỉ trong LAN, có ổ cắm Tuya), **aqua-ai** (systemd timer). |
| CoreIOT | Gateway "myIOT gateway"; thiết bị "AquaNode tank_01", "Jarvis room tank_01", "Aquarium sockets tank_01". Dashboard **myIOT_Dashboard** có hàng widget điều khiển (bản sao lưu "myIOT_Dashboard (backup 2026-12-12)"). |
| Ổ cắm Tuya | SC1 lọc nước, SC2 đèn hồ, SC3 sưởi, SC4 sủi CO2, SC5 nguồn thiết bị IoT (**không bao giờ tắt**). |
| Jarvis | Đã nạp giao diện hồ cá 2 trang (trang 1: cảm biến + đèn, CO2, tắt bơm, Xem thêm; trang 2: lưới ô điều khiển). |

## 2. Đã xong ngày 12–13/12

- **T11 Dashboard điều khiển:** công tắc đèn hồ, sủi CO2; lọc nước và sưởi chỉ xem; chế độ quạt Tự động/Cố định; tốc độ quạt; nhiệt độ đặt (bước 0,5 °C). Ảnh: `coreiot/dashboard-dieu-khien.jpg`.
- **T12 RuleChain "AquaNode safety":** gán cho profile AquaNode, không sửa Root. Tràn → alarm "Overflow auto-stop" + RPC `setPumpIn 0` một lần; > 31 °C liên tục 10 phút → "Water too hot (10 min)". Alarm của rule chain phải khác tên alarm của profile.
- **T13 Alarm + notification:** 6 alarm rule (tab "Cũ") trên profile AquaNode: Overflow (Critical), High/Low water temperature, Temperature sensor lost, Node offline, Cannot reach setpoint (Warning). Thông báo qua rule mặc định "New alarm" → chuông web/app. Ảnh: `coreiot-t12-t13/aquanode-alarm-rules.jpg`.
- **T14 OTA qua CoreIOT:** 1.4.0 → 1.4.1 trong 24 s (00:10:12 → 00:10:36, 13/12), SHA-256 + chữ ký ECDSA P-256, tự kiểm tra 120 s rồi mới giữ bản mới (rollback nếu lỗi). Hướng dẫn: `docs/ota.md`. Khoá ký ở `~/.aquanode-keys/` trên Mac, **cần sao lưu**.
- **T09 AI trên Pi:** mô hình xám (τ ≈ 87 phút, thermostat sưởi ≈ 27,06 °C, có đèn và nhận biết máy lạnh), train trên Pi ~10 s mỗi 6 giờ, dự đoán mỗi 5 phút. RMSE 60 phút: 0,147 (10/12, persistence 0,320), 0,180 (11/12, 0,156), kiểm định chéo 0,430 (0,525), tối 12/12 bật máy lạnh 0,50 (1,69). Phát hiện bất thường robust z-score, báo nhầm 0,38 %, bắt 3/3 lỗi giả lập. Gửi `ai_*` lên CoreIOT qua HTTP device API (token thiết bị AquaNode, **không dùng token gateway**). Trang tải dữ liệu LAN `http://192.168.1.7:8090`. Tắt timer: `sh ~/hub/aqua-ai/deploy/install_timers.sh --remove`.
- **T04/T05 TinyML:** MLP 530 tham số, int8 TFLite 2.920 B, TFLite Micro trên YOLO UNO, suy luận 134–172 µs, flash +40 KB, RAM +4,8 KB. Phát hành bằng OTA 1.4.2 (13/12). RMSE 30 phút 0,37 (persistence 0,13) nên chỉ hiển thị; train lại sau ~2 tuần bằng `hub/aqua-ai/tinyml/train_and_ota.sh` trên Mac.
- **Chiều 13/12 (trên PC Windows; đã deploy và nạp lúc 12:17–12:22):**
  - **Đã deploy lên Pi** (sao lưu ở `~/hub-backup-20261213/`): coreiot-bridge bản sửa OTA, aquarium-web mới + unit `aquarium-web-apply.path` (systemd --user), Jarvis `config.yaml` (bơm 40 %/30 s).
  - **NodeMCU `aquanode_a02b18ebd724` (IP 192.168.101.58) lên 1.4.4 bằng OTA CoreIOT:** gán gói 12:21:08 → tải xong + chữ ký VERIFIED 12:21:28 → khởi động lại → UPDATING 12:21:36 → UPDATED 12:22:01 (53 s, không còn nhảy UPDATED → UPDATING). Sau cập nhật: nước 27,75 °C, khoảng cách 9,2 cm hợp lệ, bơm 0 %, fill/drain 40 %, bơm tay tối đa 30 s.
  - **Firmware 1.4.4:** đăng nhập web mặc định **admin / admin**, đổi tên và mật khẩu ở cuối trang (`POST /api/account`, không cần khởi động lại); AP cài đặt chỉ có mật khẩu khi mật khẩu web ≥ 8 ký tự (1.4.5: AP luôn mở, trang web vẫn hỏi đăng nhập); bơm mặc định **40 %**, bơm tay **tự tắt sau 30 s** (đổi được trên web, 5–600 s); board gửi IP trong `nodes/<id>/fw`. Cấu hình NVS lên v4, tự chuyển từ v3. Jarvis config: bơm bật 40 %, tối đa 30 s.
  - **Sửa lỗi OTA của bridge:** chỉ coi OTA là xong khi board báo UPDATED/FAILED (hết cảnh UPDATED → UPDATING → UPDATED). Test 35/35.
  - **aquarium-web (Pi) viết lại** theo Mục 3.1: tổng quan, ổ cắm, lịch, cài đặt Jarvis, khoá/token (che, thay trực tiếp), áp dụng thay đổi (khởi động lại container qua systemd --user), tài khoản admin/admin. Test 23/23.
  - **CoreIOT:** kiểm tra lại T12/T13, đủ, không trùng. Đã tải gói `aquanode-nodemcu32` **1.4.4** và **1.4.4-rbdemo** (bản lỗi cố ý để quay rollback), **chưa gán**.
  - **Báo cáo:** chèn Hình 3.11, 3.15 (rule chain + chuông), 3.17 (gói OTA + fw_state); cập nhật Bảng 4.2, Phụ lục A (test 13/12), đoạn lỗi OTA, HY-SRF05. Bản trước khi sửa: `phu-luc/bao-cao/backup/BaoCao_BTL_IoT_myIOT_truoc-chen-anh-13-12.docx`. Ảnh gốc ở `phu-luc/bao-cao/`.
- **Báo cáo:** `BaoCao_BTL_IoT_myIOT.docx` đã cập nhật (bản cũ ở `bao-cao/backup/`). Điểm tự đánh giá: **công nghệ 8,0/8**, nâng cao 1,0/1.

## 3. Việc còn lại

| Việc | Ghi chú |
|---|---|
| Bản 1.4.5 (AP luôn mở) | Gói `aquanode-nodemcu32` 1.4.5, 1.4.5-rbdemo và `aquanode-yolo_uno` 1.4.5 đã tải lên CoreIOT, **chưa gán**; board vẫn chạy 1.4.4. Gán 1.4.5 khi Truong đồng ý; demo rollback dùng 1.4.5-rbdemo sau khi board lên 1.4.5. |
| Sau khi nạp 1.4.4 | Đặt **mức đầy** (`full_distance_cm` đang = 0 nên thay nước tự động bị từ chối) và ngưỡng tràn trên web AquaNode http://192.168.101.58/. Đổi mật khẩu web của AquaNode và của aquarium-web (đang là admin/admin). Thêm 47 kΩ từ GPIO34 xuống GND, 10 kΩ kéo xuống cho chân PWM bơm. Demo rollback: gán gói 1.4.4-rbdemo, tự kiểm tra lỗi → quay về 1.4.4. |
| Quay video minh chứng | T11 (bật đèn/đổi nhiệt độ đặt từ dashboard), T12/T13 (nhúng đầu dò tràn → alarm + chuông + RPC `setPumpIn 0` trong log), T14 (OTA + bản lỗi cố ý để thấy rollback, dùng version > 1.4.2). |
| Ảnh còn thiếu trong báo cáo | Ảnh mạch thực tế + bể, ảnh web AquaNode trên điện thoại (Hình 3.5), ảnh telemetry tinyml_*, ảnh Jarvis bản mới (Hình 3.19). Hình 3.11, 3.15, 3.17 đã chèn. Các chỗ còn thiếu được tô vàng trong báo cáo. |
| Mở Word → cập nhật mục lục | Word sẽ hỏi cập nhật field khi mở; chọn Yes để mục lục có Mục 3.5.4 và số trang mới. |
| Commit + đẩy GitHub | Điền link repo, video, ngày nộp ở trang "Thông tin nộp bài". |

### 3.1. Đơn giản hoá web và mật khẩu (yêu cầu của Truong, 13/12; đã làm xong trong code, chưa deploy/nạp)

**Nguyên tắc thiết kế:** người dùng cuối không biết flash firmware hay cấu hình phần mềm trên Pi. Mọi cài đặt họ cần phải làm được ngay trên trang web, có giải thích bằng lời dễ hiểu.

**Tài khoản mặc định admin / admin**
- Web trên AquaNode (ESP32, `http://<IP board>/`) và web trên Pi (aquarium-web, cổng 8080) đều dùng **tên đăng nhập `admin` và mật khẩu `admin`**.
- Đã nới quy tắc mật khẩu (tối thiểu 4 ký tự). Từ 1.4.5, điểm phát cài đặt AquaNode-XXXX luôn mở, không có mật khẩu WiFi (Truong chốt 13/12).
- **Không bắt đổi** ở lần đăng nhập đầu. Người dùng tự đổi cả tên đăng nhập và mật khẩu ở phần cài đặt cuối trang (web AquaNode đã có chỗ này, kiểm tra lại cho đổi được cả tên đăng nhập; web Pi thêm phần tương tự). Giữ nút BOOT 5 s trên board thì quay về admin / admin.

**Web trên Pi chỉ giữ phần cơ bản** (chi tiết của bể đã có trên web AquaNode). Truong quyết định: **gộp tất cả vào aquarium-web cổng 8080**, không làm trang riêng.
- Bỏ các phần trùng: bảng trạng thái chi tiết, điều khiển bơm/quạt, thay nước. Chỉ giữ thông tin cơ bản: nhiệt độ nước, node online/offline, trạng thái ổ cắm, phiên bản firmware, và link sang web AquaNode.
- **Lịch automation:** đặt lịch bật/tắt đèn, CO2 và các ổ cắm được phép, mở rộng từ lịch đèn hiện có (`data/lights.json`).
- **Cài đặt trợ lý AI (Jarvis):** sửa system prompt, chọn model (Gemini Live hoặc OpenAI Realtime, giọng đọc), xem và sửa bộ nhớ, hồ sơ học được (`data/memory.json`, `learned_profile.md`). Các file này đang nằm trên Pi trong jarvis-gateway.
- **Token và khoá:** khoá API Gemini/OpenAI, token Home Assistant, token CoreIOT, token thiết bị AquaNode cho aqua-ai. Mỗi trường có một dòng giải thích ngắn (dùng để làm gì, lấy ở đâu). Token chỉ hiện dạng che `••••` cộng 4 ký tự cuối, có nút "Thay" để **sửa trực tiếp trên trang** thay vì hiện nguyên token.
- Lưu xong thì tự khởi động lại đúng container liên quan và báo kết quả trên trang.

## 4. Nguyên tắc khi làm tiếp

- Không gửi lệnh bơm hay quạt, không tắt ổ SC5, khi chưa được Truong đồng ý.
- Không in mật khẩu hay token. **Đừng commit `docker-compose.yml` ở thư mục gốc** (có token CoreIOT); nên tạo lại token.
- Không commit khi chưa được yêu cầu.
- Ngưỡng tràn và mức đầy phải đặt lại trên web khi đổi board.
