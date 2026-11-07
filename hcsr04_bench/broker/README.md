# Cài MQTT broker trên Raspberry Pi đã chạy Home Assistant Container

Thực hiện trong terminal SSH của **Raspberry Pi**, trừ bước chép file từ PC.
Project Compose này độc lập với Home Assistant/Tuya. Không chạy `compose down`
trong thư mục Home Assistant. Mosquitto image ghim `2.0.22`, hỗ trợ Pi ARM theo
[manifest Docker chính thức](https://github.com/docker-library/official-images/blob/master/library/eclipse-mosquitto).

## 1. Kiểm tra hiện trạng trên Pi

```bash
hostname -I
docker compose version
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'
sudo ss -ltnp 'sport = :1883'
```

Ghi IP LAN của Pi (ví dụ `192.168.1.10`) và danh sách container hiện có để đối
chiếu sau cài đặt. Nên đặt DHCP reservation cho Pi trên router. Nếu port 1883
đang dùng hoặc đã có broker thì dùng broker hiện tại, không chạy project này
chồng lên. Nếu báo permission Docker, dùng `sudo docker` trong các lệnh sau.
Nếu `docker compose version` không có, cần xác định Pi OS để cài Compose plugin
phù hợp trước khi tiếp tục. Bảo đảm có bản backup cấu hình HA hiện tại.

## 2. Chép thư mục broker từ PC sang Pi

Thay `PI_USER` và `PI_IP` bằng tài khoản SSH/IP thực tế. Chạy trên **PowerShell PC**:

```powershell
scp -r "C:\Users\nguye\OneDrive\myIOT\aquarium_node\broker" PI_USER@PI_IP:~/aquarium-mqtt
```

Đích `~/aquarium-mqtt` phải là thư mục mới; nếu đã tồn tại, kiểm tra nội dung
trước khi chép để không ghi đè cấu hình/mật khẩu cũ. Sau đó quay lại terminal Pi:

```bash
cd ~/aquarium-mqtt
cp -n .env.example .env
nano .env
```

Sửa `PI_LAN_IP=` thành IP LAN thật của Pi, lưu Ctrl+O → Enter, thoát Ctrl+X.
Chỉ port 1883 của project mới được publish trên IP đó.

## 3. Tạo hai tài khoản MQTT

Trong `~/aquarium-mqtt` trên Pi:

```bash
docker compose pull
mkdir -p data
touch config/passwords
docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd /mosquitto/config/passwords esp32_bench
docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd /mosquitto/config/passwords ha_01
sudo chown 1883:1883 data config/passwords
sudo chmod 700 data
sudo chmod 600 config/passwords
chmod 644 config/mosquitto.conf config/acl
```

Mỗi lệnh `mosquitto_passwd` hỏi nhập mật khẩu hai lần; ký tự có thể không hiện
khi gõ. Dùng hai mật khẩu riêng và lưu lại. File password lưu hash, không đặt
mật khẩu trong Compose hoặc shell history. Không dùng cờ `-c` vì nó có thể xóa
tài khoản đã tạo. Nếu file password đã tồn tại và `touch` bị Permission denied,
đó là cấu hình đã có: kiểm tra hiện trạng, không đổi quyền toàn bộ thư mục khác.

`esp32_bench` dành cho ESP32; `ha_01` dành cho Home Assistant. ACL mặc định cho
`tank_01`; nếu đổi TANK_ID trong firmware, sửa tương ứng trong `config/acl`.
UID/GID 1883 theo [image Mosquitto chính thức](https://github.com/eclipse-mosquitto/mosquitto/blob/master/docker/generic/README.md).

## 4. Khởi động và kiểm tra

```bash
docker compose config --quiet
docker compose up -d
docker compose ps
docker compose logs --tail=50 mosquitto
```

Mong đợi broker chạy, không có lỗi đọc passwords/acl hoặc permission data.
Kiểm tra client không có mật khẩu bị từ chối:

```bash
docker compose exec mosquitto mosquitto_sub -h 127.0.0.1 -p 1883 -t 'aquarium/v1/tank_01/#' -W 3
```

Mong đợi lỗi `not authorised`/`Connection Refused`, không phải kết nối thành công.
Đây là phép thử có chủ đích, exit code khác 0 là mong đợi. Đối chiếu `docker ps`
và thử điều khiển đèn/lọc Tuya trong HA để xác nhận dịch vụ cũ vẫn hoạt động.

## 5. Thêm integration trong Home Assistant

Mở **Settings → Devices & services → Add integration → MQTT**:

| Trường | Giá trị |
| --- | --- |
| Broker | IP LAN của Raspberry Pi |
| Port | `1883` |
| Username | `ha_01` |
| Password | Mật khẩu vừa đặt cho `ha_01` |

Không điền `localhost` vì nó có thể trỏ vào container HA; không dùng port 8123.
Nếu Pi có firewall hoặc HA chạy mạng Docker bridge và không kết nối được,
kiểm tra kết nối từ mạng container đến IP LAN Pi, không mở port ra Internet.
Không cần sửa YAML hoặc khởi động lại Home Assistant cho cách thêm integration qua UI.
Tham khảo [MQTT integration chính thức](https://www.home-assistant.io/integrations/mqtt/).

## 6. Điền cấu hình ESP32 trên PC

Mở `aquarium_node/include/secrets.h`:

- WIFI_SSID/WIFI_PASSWORD: mạng Wi-Fi 2,4 GHz mà ESP32 truy cập được Pi.
- MQTT_HOST: IP Pi, giống `.env`.
- MQTT_PORT: `1883`.
- MQTT_USER: `esp32_bench`.
- MQTT_PASSWORD: mật khẩu dành cho ESP32.
- TANK_ID: giữ `tank_01` để khớp ACL.

Sau đó build và nạp firmware. Serial cần hiện `MQTT connected`; MQTT Discovery
sẽ tạo thiết bị **HC-SR04 bench**, hai cảm biến **Distance raw** và **Distance median**.
Trong HA MQTT integration, thử Listen topic `aquarium/v1/tank_01/telemetry/distance/+`.
Xem thêm [MQTT.md](../MQTT.md) về payload và cách thử mất mạng/lỗi cảm biến.

Nếu connect báo `state=4/5`, kiểm tra tài khoản/mật khẩu/ACL; `-2` thường là TCP
không kết nối được, kiểm tra IP, port, firewall và trạng thái broker.

## Hoàn tác

Chỉ trong `~/aquarium-mqtt`, chạy `docker compose stop`. Không xóa thư mục data
hay passwords; giữ lại để khôi phục. Cách này không dừng Home Assistant.
TCP 1883 không mã hóa, chỉ dùng LAN tin cậy và không forward port trên router.

Trạng thái: `docker compose config --quiet` **PASS** với IP kiểm thử;
**chưa triển khai hoặc thử trên Pi thật**.
