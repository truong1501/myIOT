# Hướng dẫn quay video demo (BTL IoT, myIOT)

Mỗi cảnh ứng với một mục trong bảng tự đánh giá của báo cáo. Quay xong, ghi mốc mm:ss vào cột "Minh chứng" của mục đó (hoặc liệt kê các mốc dưới link video ở trang "Thông tin nộp bài").

## Chuẩn bị chung
- Quay màn hình bằng OBS ở 1080p, có đồng hồ hệ thống trên khung hình. Board và bể cá quay bằng điện thoại (đặt cạnh, hoặc ghép vào OBS).
- Mở sẵn các tab: CoreIOT (dashboard, thiết bị AquaNode tank_01, OTA updates, chuông thông báo), web AquaNode http://192.168.101.254/ (board demo là YOLO UNO, aquanode_541b45bdf5f0; IP do DHCP cấp, xem nodes/<id>/fw hoặc router nếu đổi), web Pi http://192.168.1.7:8080.
- An toàn: không chạy bơm khi đầu bơm không ngập nước. Tắt nguồn 12 V trước khi cắm USB vào board. Không tắt ổ SC5 (nguồn thiết bị IoT).
- Trước khi quay: đặt **mức đầy** và **ngưỡng tràn** trên web AquaNode (mức đầy đang là 0, nên thay nước tự động sẽ bị từ chối).
- Upload YouTube ở chế độ "Không công khai", rồi dán link vào trang "Thông tin nộp bài".

## Các cảnh

| # | Mục chấm | Thao tác | Cần thấy trên màn hình | Thời lượng |
|---|---|---|---|---|
| 1 | T07 web trên board | Mở http://192.168.101.254/, đăng nhập admin/admin. Xem nhiệt độ, khoảng cách, tràn. Bật bơm vào 40 % (đầu bơm ngập nước). | Bơm chạy rồi tự tắt sau 30 s, trang tự cập nhật mỗi 2 s. | 1 phút |
| 2 | T08, T15 gateway | CoreIOT → thiết bị myIOT (Is gateway) → AquaNode tank_01 → Telemetry mới nhất. Thay đổi nhiệt độ (ví dụ cầm đầu dò DS18B20). | Giá trị trên CoreIOT đổi theo trong vài giây. | 1 phút |
| 3 | T10 web Pi | Mở http://192.168.1.7:8080. Xem tổng quan và ổ cắm. Tạo lịch đèn hồ, bấm "Bật" ngay. Kéo xuống phần "Dữ liệu và AI": chọn khoảng ngày, bấm "Xem biểu đồ", rồi "Tải CSV". | Đèn hồ bật; dòng "Lần bật/tắt gần đây" ghi lại; biểu đồ nhiệt độ nước/phòng; file CSV tải về. | 1–2 phút |
| 4 | T09 AI trên Pi | CoreIOT → Telemetry mới nhất, lọc "ai_". | ai_pred_temp_30m/60m, ai_anomaly cập nhật mỗi 5 phút (so mốc thời gian). | 30 s |
| 5 | T11 dashboard | Trên myIOT_Dashboard: bật/tắt đèn hồ, đổi nhiệt độ đặt của quạt. | Ổ cắm/quạt đổi trạng thái thật; widget cập nhật. | 1 phút |
| 6 | T12, T13 tràn | Nhúng đầu dò tràn vào nước (hoặc chạm hai cực bằng tay ướt) khi bơm vào đang chạy. | Bơm vào tắt ngay; CoreIOT có alarm Overflow và "Overflow auto-stop"; chuông thông báo; log RPC setPumpIn 0. Rút đầu dò ra: alarm tự xoá. | 1–2 phút |
| 7 | T14 OTA | Nhắn Claude "tải và gán 1.4.8" (hoặc tự tải gói aquanode-yolo_uno 1.4.8 (dist/aquanode-yolo_uno-1.4.8.signed.bin) lên OTA updates rồi gán cho AquaNode tank_01 trên CoreIOT). Board đang chạy bản cũ hơn (1.4.6 hoặc 1.4.8). | fw_state: QUEUED → DOWNLOADING (0→100 %) → VERIFIED → UPDATING → UPDATED, current_fw_version = 1.4.8, khoảng 1 phút. | 2 phút |
| 7b | T14 nạp từ web Pi | Trên http://192.168.1.7:8080, mục "Nạp firmware": kéo thả file dist/aquanode-yolo_uno-1.4.8-rbdemo.signed.bin (bản lỗi cố ý, nên cảnh này cũng là cảnh rollback), xem bảng kiểm tra, bấm "Nạp vào AquaNode", xác nhận. Bơm phải tắt. | Bảng thông tin gói (chữ ký hợp lệ), thanh tiến độ, trạng thái OTA đổi tới Cập nhật xong / Thất bại. | 2 phút |
| 8 | T14 rollback | Nếu chưa làm ở cảnh 7b: sau cảnh 7, tải và gán gói aquanode-yolo_uno 1.4.8-rbdemo trên CoreIOT. | Board tải, khởi động bản lỗi, tự kiểm tra thất bại, fw_state = FAILED, current_fw_version quay về 1.4.8. | 3 phút |
| 9 | T04, T05 TinyML | Chỉ chạy trên YOLO UNO (board demo). TinyML mặc định tắt từ 1.4.3: bật trước khi quay bằng setSettings {"tinyml_enabled": true} (web board hoặc RPC), đợi khoảng 30 phút (khởi động lại lịch sử) mới có dự báo. Mở Telemetry, lọc "tinyml_". Nếu không còn YOLO UNO: chiếu file hub/aqua-ai/docs/tinyml_evidence.csv và lệnh train_and_ota.sh. | tinyml_pred_temp_30m/60m, tinyml_infer_us (khoảng 134–172 µs). | 1–2 phút |
| 10 | N01, N02 Jarvis | Bấm nút trên Jarvis, nói "bật đèn hồ cá", rồi "nhiệt độ nước bao nhiêu". | Jarvis trả lời bằng giọng nói; đèn hồ bật thật. | 1 phút |

Ghi mốc mm:ss của từng cảnh vào báo cáo như ở đầu file.
