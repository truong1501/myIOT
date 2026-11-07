# Web hồ cá trên Raspberry Pi

Dashboard Flask chạy trong Docker trên Pi (cùng máy với Home Assistant và Mosquitto):

- Xem nhiệt độ, mực nước, trạng thái chống tràn, quạt, bơm.
- **Lịch đèn**: giờ bật/tắt cho đèn Tuya (entity `light.*` hoặc `switch.*` trong HA).
  Lịch chỉ bật/tắt ở **mốc giờ**, nên nếu bạn bật/tắt tay trong HA thì trạng thái đó
  được giữ tới mốc kế tiếp. Khi khởi động hoặc sửa lịch, trạng thái hiện tại được áp dụng ngay.
- **Thay nước** theo cm, điều khiển tay, cài đặt hồ (gửi tới ESP32 qua MQTT; ESP32 tự kiểm
  tra an toàn và trả lý do nếu từ chối).

## Cài đặt (SSH vào Pi)

1. Chép thư mục từ PC:
   ```powershell
   scp -r "C:\Users\nguye\OneDrive\myIOT\aquarium_node\pi_web" PI_USER@192.168.1.7:~/aquarium-web
   ```
2. Tạo tài khoản MQTT `web_01` và cập nhật ACL (xem [../MQTT.md](../MQTT.md)):
   ```bash
   cd ~/aquarium-mqtt
   docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd /mosquitto/config/passwords web_01
   nano config/acl        # thêm các dòng mới như broker/config/acl trên PC
   docker compose kill -s SIGHUP mosquitto
   ```
3. Tạo token Home Assistant: **Profile → Security → Long-lived access tokens → Create**.
4. Cấu hình và chạy:
   ```bash
   cd ~/aquarium-web
   cp -n .env.example .env && nano .env   # WEB_PASSWORD, MQTT_PASSWORD, HA_TOKEN, PI_LAN_IP
   mkdir -p data
   docker compose up -d --build
   docker compose logs --tail=30 web
   ```
   Mong đợi log `MQTT connected` và `serving on :8080`.
5. Mở `http://192.168.1.7:8080/`, đăng nhập `admin` / `WEB_PASSWORD`.

Container chạy với UID 1000; nếu user trên Pi khác UID 1000 thì `sudo chown 1000 data`.

## Dùng lần đầu

1. Đổ nước tới mức đầy mong muốn → **Cài đặt hồ → Mức hiện tại = mức đầy**.
2. Nhúng thử đầu dò tràn vào nước, xem giá trị mV, đặt **Ngưỡng tràn** khoảng giữa
   giá trị khô và ướt.
3. **Lịch đèn → Tải danh sách** → chọn đèn → **Thêm** → chỉnh giờ → **Lưu lịch**.
4. Thử **Chỉ bơm ra 1 cm** và quan sát trước khi thay nước thật.

## Test

```bash
python -m unittest test_lights   # logic lịch đèn
```

TCP 1883 và web 8080 không mã hoá: chỉ dùng trong LAN, không mở port ra Internet.
