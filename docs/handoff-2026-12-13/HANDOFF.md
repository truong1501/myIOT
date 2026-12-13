# HANDOFF – myIOT / AquaNode (13/12/2026)

Tài liệu bàn giao cho một phiên Claude mới (account mới). Đọc file này trước, sau đó
đọc `KE-HOACH-TIEP-THEO.md` (kế hoạch cập nhật) và `ghi-chu-claude.md` (ghi chú chi tiết theo từng mảng).

## Trạng thái hệ thống
- **AquaNode**: board YOLO UNO (ESP32-S3), firmware **1.4.2**, Tank ID cố định `tank_01`
  (không dùng MAC), web trên node: http://192.168.101.254. Sơ đồ chân: `aquanode/so-do-chan-yolo-uno.md`.
- **OTA qua CoreIOT**: chạy được (1.4.0 → 1.4.1 → 1.4.2). Bridge trên Pi tải gói, kiểm SHA-256,
  phục vụ HTTPS cổng 8443 (chỉ LAN); ESP32 kiểm chữ ký ECDSA P-256, self-test 120 s rồi mới đánh dấu valid.
  **Khoá ký + CA nằm ở `~/.aquanode-keys` trên Mac: hãy sao lưu riêng (không đưa lên git/OneDrive công khai).**
  Hướng dẫn: `docs/ota.md` trong repo.
- **Raspberry Pi** 192.168.1.7 (ssh `myraspberry@myraspberry`):
  Home Assistant :8123, aquarium-web :8080, AI data/download :8090, OTA :8443.
  Docker: homeassistant, mosquitto, jarvis-gateway, jarvis-xiaozhi-bridge, aquarium-web, coreiot-bridge.
- **AI (T09)**: mô hình grey-box nhiệt độ nước chạy trên Pi (`~/hub/aqua-ai`), dự đoán 5 phút/lần,
  huấn luyện lại mỗi 6 h, tự lưu archive. Tắt: `sh ~/hub/aqua-ai/deploy/install_timers.sh --remove`.
- **TinyML (T04/T05)**: mô hình 3,6 KB int8 chạy trên ESP32 (chỉ hiển thị, keys `tinyml_*`).
- **CoreIOT**: alarm rules (T12/T13) và dashboard điều khiển (T11) đã xong.
  Lưu ý: KHÔNG publish bằng gateway token từ client thứ hai (sẽ đá phiên coreiot-bridge) – dùng HTTP device API với token AquaNode.
- **Ổ cắm Tuya (qua HA)**: SC1 lọc nước, SC2 đèn hồ, SC3 sưởi, SC4 sủi CO2,
  SC5 nguồn thiết bị IoT (**không bao giờ tắt**).
- **Jarvis** (ESP32-S3) đã flash UI hồ cá 2 trang.

## Code
- Repo nằm ở thư mục này (OneDrive `myIOT`). **Toàn bộ thay đổi đang chưa commit** – chỉ commit khi người dùng yêu cầu.
- Không có token/khoá trong thư mục handoff này. Token thật nằm trong `.env` trên Pi, `~/.jarvis.env`, `~/.aquanode-keys` trên Mac.

## Việc còn lại
1. Quay video minh chứng (overflow → alarm + RPC, OTA, rollback…) và chụp ảnh thay các placeholder vàng trong báo cáo.
2. Báo cáo Word: cập nhật mục lục (References → Update Table), thêm hình 3.11 (biểu đồ AI); còn placeholder 3.15, 3.17.
3. Commit code khi người dùng bảo.
4. Kế hoạch tiếp (KE-HOACH §3.1): đăng nhập mặc định admin/admin cho web AquaNode và web Pi (đổi được ở cuối trang, không bắt đổi lần đầu);
   gộp toàn bộ cài đặt Pi vào aquarium-web :8080; web Pi gọn: trạng thái cơ bản, lịch tự động, cài đặt prompt/model Jarvis, ô nhập token có giải thích.

## Nội dung thư mục này
- `BaoCao_BTL_IoT_myIOT.docx` – báo cáo mới nhất.
- `KE-HOACH-TIEP-THEO.md` – kế hoạch cập nhật; `ke-hoach-ai-ota.md` – kế hoạch AI và OTA cho AquaNode.
- `aquanode/so-do-chan-yolo-uno.md` – sơ đồ chân YOLO UNO.
- `ghi-chu-claude.md` – ghi chú kỹ thuật chi tiết theo từng mảng (quyết định của người dùng, lưu ý).
- `phu-luc/` – không bắt buộc: mẫu báo cáo, bản backup báo cáo trước 12/12, hình 3.16 OTA, ảnh dashboard và alarm rules CoreIOT.
