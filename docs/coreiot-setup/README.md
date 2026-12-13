# Đưa AquaNode lên CoreIOT: hướng dẫn từng bước

Hướng dẫn này đưa dữ liệu bể cá lên **CoreIOT** (`app.coreiot.io`, chạy trên ThingsBoard) qua
[coreiot-bridge](../../hub/coreiot-bridge/README.md). Bridge chạy trên Raspberry Pi, nằm cạnh Mosquitto và Home Assistant.
Không cần sửa firmware. Home Assistant, aquarium-web và Jarvis vẫn chạy như cũ.

```
AquaNode ─┐                                          
Jarvis  ──┼─MQTT─► Mosquitto (Pi :1883) ◄─► coreiot-bridge ─MQTT :1883─► app.coreiot.io (device gateway "myIOT")
HA, web ──┘                                  (Docker trên Pi)
```

Ảnh chụp ngày 2026-11-29 trên tài khoản CoreIOT của bạn. Trong ảnh và trong file này **không có access token**.

> **Tình trạng (2026-11-29 20:17):** đã triển khai xong. Container `coreiot-bridge-bridge-1` đang chạy trên Pi 4
> (Debian 13, Docker 29.9). Log có `connected to Mosquitto` và `connected to CoreIOT app.coreiot.io:1883`.
> Hai device `AquaNode tank_01` và `Jarvis room tank_01` đã được tạo tự động và đang Active.
> Pi kết nối ra `app.coreiot.io:1883` được, nhưng **cổng 8883 (TLS) bị chặn**.

---

## 0. Chọn đúng một cách: coreiot-bridge, không phải tb-gateway

Khi tạo gateway ở **Entities → Gateways**, CoreIOT cho tải về một file `docker-compose.yml` chạy
`thingsboard/tb-gateway`. **Đừng chạy file đó.**

- tb-gateway cần bạn tự viết cấu hình connector MQTT, khai báo từng topic, converter và RPC.
  `coreiot-bridge` trong repo đã làm sẵn tất cả, có unit test (11/11 OK), và có các RPC bơm/quạt/thay nước kèm mã lỗi.
- **Hai chương trình dùng chung một token sẽ tranh nhau phiên gateway và đá nhau ra liên tục.**
- File `docker-compose.yml` đó có **access token viết thẳng trong file**. Đừng bỏ nó vào repo và đừng gửi nó cho ai.
  Chỉ lấy giá trị `accessToken` trong đó để điền vào `.env` ở bước 3.

Cột "Enabled Connectors = 1" ở trang Gateways là cấu hình mặc định của tb-gateway. Bridge không dùng tới nó, nên kệ nó.

---

## 1. Trên CoreIOT: device gateway (đã xong)

### 1.1 Danh sách Devices

**Entities → Devices.** Device `myIOT` (tạo lúc 2026-11-29 19:56) là gateway. Hai device `IOT_DEVICE_1/2` là của bài tập cũ.

![Danh sách Devices](img/01-devices.jpg)

### 1.2 Danh sách Gateways

**Entities → Gateways.** `myIOT` sẽ hiện "Inactive" cho tới khi bridge kết nối lần đầu.

![Gateway list](img/02-gateways.jpg)

### 1.3 Lấy access token

Bấm vào `myIOT` trong Devices để mở **Device details**, rồi bấm **Copy access token**. Token được chép vào clipboard và không hiện ra màn hình.
Token này giống hệt giá trị `accessToken` trong file `docker-compose.yml` CoreIOT đã đưa cho bạn.

![Chi tiết device myIOT, nút Copy access token](img/03-gateway-device.jpg)

- **Manage credentials** chỉ dùng khi muốn **đổi token**, ví dụ khi token bị lộ. Đổi token thì phải sửa lại `.env` trên Pi.
- Kéo xuống dưới, mục **Is gateway** phải đang **bật**:

![Is gateway đang bật](img/04-is-gateway.jpg)

**Không** tạo trước các device `AquaNode tank_01` hay `Jarvis room tank_01`. Bridge tự tạo chúng (kèm device profile
`AquaNode` và `JarvisRoomSensor`) ở lần kết nối đầu tiên.

---

## 2. Trên Pi: user MQTT cho bridge

Các lệnh bên dưới chạy từ **Mac**, trong thư mục repo. Tailscale trên Mac đang tắt nên dùng IP LAN; `HostKeyAlias`
dùng để kiểm tra host key đã lưu dưới tên `myraspberry`.

```bash
PI="myraspberry@192.168.1.7"; SSH="ssh -o HostKeyAlias=myraspberry"; SCP="scp -o HostKeyAlias=myraspberry"
```

### 2.1 Cập nhật ACL

ACL trong repo đã có khối `coreiot_bridge`: đọc `aquarium/v1/tank_01/#`, ghi `aquarium/v1/tank_01/nodes/+/set/+`.
Thư mục `config` trên Pi thuộc uid 1883, quyền 700, nên phải chép qua `sudo`. Lệnh dưới sao lưu file cũ trước khi ghi đè:

```bash
$SCP hub/mosquitto/config/acl $PI:/tmp/acl.new
$SSH $PI 'cd ~/hub/mosquitto && sudo cp config/acl config/acl.bak-$(date +%F) && sudo cp /tmp/acl.new config/acl && sudo chown 1883:1883 config/acl && rm /tmp/acl.new'
```

### 2.2 Tạo mật khẩu cho `coreiot_bridge` (bạn tự gõ)

```bash
$SSH -t $PI 'cd ~/hub/mosquitto && docker run --rm -it --user 0:0 -v "$PWD/config:/mosquitto/config" eclipse-mosquitto:2.0.22 mosquitto_passwd /mosquitto/config/passwords coreiot_bridge && sudo chown 1883:1883 config/passwords && sudo chmod 600 config/passwords'
```

Nhớ mật khẩu này, bước 3 sẽ cần.

### 2.3 Nạp lại Mosquitto (các client đang kết nối không bị ngắt)

```bash
$SSH $PI 'cd ~/hub/mosquitto && docker compose kill -s SIGHUP mosquitto'
```

---

## 3. Trên Pi: chạy coreiot-bridge

### 3.1 Chép code lên Pi (không chép `.env`)

```bash
$SSH $PI 'mkdir -p ~/hub/coreiot-bridge'
$SCP -r hub/coreiot-bridge/bridge hub/coreiot-bridge/compose.yaml hub/coreiot-bridge/Dockerfile hub/coreiot-bridge/requirements.txt hub/coreiot-bridge/.env.example $PI:~/hub/coreiot-bridge/
$SSH $PI 'cd ~/hub/coreiot-bridge && chmod 755 bridge && chmod 644 bridge/*.py compose.yaml Dockerfile requirements.txt .env.example'
```

> **Bắt buộc chạy lệnh `chmod` ở dòng cuối.** File trong OneDrive trên Mac có quyền `600`, và `scp -r` giữ nguyên
> quyền đó khi chép. Container chạy bằng user `bridge` (uid 1000), không đọc được file `600` của user khác, nên sẽ
> khởi động lại liên tục với lỗi `PermissionError: [Errno 13] Permission denied: '/app/bridge/__init__.py'`.

### 3.2 Tạo `.env` (bạn tự điền)

```bash
$SSH -t $PI 'cd ~/hub/coreiot-bridge && cp -n .env.example .env && chmod 600 .env && nano .env'
```

Chỉ cần điền hai dòng:

| Biến | Giá trị |
| --- | --- |
| `MQTT_PASSWORD` | mật khẩu đặt ở bước 2.2 |
| `COREIOT_TOKEN` | access token của `myIOT` (bước 1.3) |

Giữ nguyên `COREIOT_HOST=app.coreiot.io`, `COREIOT_TLS=false`, cổng 1883, vì 8883 đang bị chặn. Giữ cả `MQTT_HOST=192.168.1.7`
và `TANK_ID=tank_01`.

### 3.3 Build, chạy và xem log

```bash
$SSH $PI 'cd ~/hub/coreiot-bridge && docker compose up -d --build && docker compose logs --tail 30 bridge'
```

Log đúng phải có hai dòng `connected to Mosquitto` và `connected to CoreIOT app.coreiot.io:1883`.

### 3.4 Thêm bridge vào watchdog

Bản `ensure_containers.sh` trong repo đã có `coreiot-bridge-bridge-1`:

```bash
$SCP hub/scripts/ensure_containers.sh $PI:~/hub/scripts/ensure_containers.sh
```

---

## 4. Kiểm tra trên CoreIOT

### 4.1 Device tự tạo

**Entities → Devices** có thêm `AquaNode tank_01` (profile `AquaNode`) và `Jarvis room tank_01`
(profile `JarvisRoomSensor`). Gateway `myIOT` chuyển sang **Active**.

![Device tự tạo](img/08-devices-created.jpg)

### 4.2 Latest telemetry và Attributes

Mở `AquaNode tank_01`:
- **Latest telemetry** phải có `water_temperature_c`, `distance_cm`, `level_mv`, `overflow`, `pump_in`, `pump_out`, `fan` và `wc_phase`.
- **Attributes → Client attributes** phải có các thông số bể (`fan_on_c`, `overflow_mv`, `full_distance_cm`…)
  và `node_status` = `online`.

Khi chụp ảnh có 21 key telemetry, ví dụ `water_temperature_c` = 30,81, `distance_cm` = 7,43, `level_mv` = 53,
`overflow` = false, `fan` = 100, `wc_phase` = idle. Có 14 client attribute, trong đó `node_id` = `aquanode_541b45bdf5f0`.

![Latest telemetry](img/09-latest-telemetry.jpg)

![Client attributes](img/10-client-attributes.jpg)

> **Đã sửa (20:39):** trước đây `node_status` có thể hiện `offline` dù board vẫn gửi dữ liệu. Nguyên nhân là
> message *retained* `offline` của board cũ `aquanode_2064a4da3bd8` ghi đè lên board mới, vì bridge gộp mọi AquaNode
> của tank_01 vào cùng một device. Giờ bridge chỉ đi theo AquaNode nào gửi message *live*. Các message retained của
> board khác bị bỏ qua, log ghi `ignoring retained status from aquanode_2064a4da3bd8 (not the live AquaNode)`.
> Sau khi deploy bản sửa, `node_status` = `online`:

![node_status online sau khi sửa bridge](img/11-node-status-online.jpg)

Thông số bể nằm ở NVS của board. Muốn đổi thì dùng RPC `setSettings` (hoặc trang web của board), **đừng sửa trực tiếp attribute**.

---

## 5. Alarm rules

Trang **Profiles → Device profiles** hiện chỉ có profile `default`. Profile `AquaNode` chỉ xuất hiện sau bước 4.1.

![Device profiles](img/05-device-profiles.jpg)

Mở profile, vào tab **Alarm rules**, bấm biểu tượng bút chì rồi chọn **Add alarm rule**. Hiện profile `default` chưa có rule nào:

![Tab Alarm rules](img/06-alarm-rules.jpg)

Các rule đang cấu hình trên profile **`AquaNode`** (alarm rules kiểu cũ, tab "Cũ"):

| Alarm type | Mức | Điều kiện tạo | Điều kiện xoá |
| --- | --- | --- | --- |
| `Overflow` | Critical | `overflow` = true | `overflow` = false |
| `High water temperature` | Major | `water_temperature_c` > 31 | `water_temperature_c` < 30,5 |
| `Low water temperature` | Major | `water_temperature_c` < 22 | `water_temperature_c` ≥ 22,5 |
| `Temperature sensor lost` | Major | `temperature_ok` = false | `temperature_ok` = true |
| `Node offline` | Major | attribute `node_status` = `offline` | `node_status` = `online` |
| `Cannot reach setpoint` | Warning | `fan_status` = `cannot_reach` | `fan_status` ≠ `cannot_reach` |

> Rule chain **AquaNode safety** tạo alarm riêng tên `Overflow auto-stop` (kèm RPC `setPumpIn 0` một lần) và
> `Water too hot (10 min)`; tên được đặt khác với alarm của profile để không bị trùng (nếu trùng tên, rule chain
> chỉ thấy alarm "Updated" và không gửi RPC). Notification dùng rule mặc định **New alarm** → Tenant administrators.

Ngoài ra nên đặt server attribute `inactivityTimeout` = `60000` (ms) cho device `AquaNode tank_01`, để khi cả Pi
bị sập thì CoreIOT vẫn biết device đã mất kết nối.

> _Ảnh: img/12-aquanode-alarm-rules.jpg (chưa có)_

---

## 6. Dashboard

**Dashboards** hiện có `MQTT_Test` (dashboard cũ). Bạn tạo thêm một dashboard mới, ví dụ "Bể cá":

![Dashboards](img/07-dashboards.jpg)

Các widget nên có:
- **Biểu đồ theo thời gian:** `water_temperature_c` (AquaNode) và `room_temperature_c` (Jarvis room).
- **Gauge:** `distance_cm` hoặc `below_full_cm`. **Đèn LED:** `overflow`. **Thẻ:** `wc_phase`, `cmd_error`.
- **Điều khiển (RPC):** thanh trượt Pump in / Pump out (`setPumpIn`/`getPumpIn`, `setPumpOut`/`getPumpOut`), quạt
  (`setFan`/`getFan`), công tắc "Tự động" quạt (`setFanMode`/`getFanMode`: bật = setpoint, giữ nước ở `fan_sp_c`; tắt = cố định), các nút thay nước gửi `waterChange`
  (ví dụ `{"action":"change","drain_cm":3,"fill_cm":3}`, `{"action":"stop"}`).
- **Bảng Alarm.**

Các khoá an toàn vẫn nằm trên chip. Ví dụ khi đang tràn mà gửi `setPumpIn` thì sẽ nhận lỗi `OVERFLOW`.

Dashboard `myIOT_Dashboard` (dựng ngày 2026-11-29, layout 12 cột): biểu đồ nhiệt độ nước 1 giờ, bảng "Trạng thái bể cá" (nhiệt độ, khoảng cách, mV đầu dò, tràn, quạt, bơm vào/ra, thay nước), bảng Alarm của AquaNode, biểu đồ nhiệt độ phòng (Jarvis, 5 giờ). Chưa có widget điều khiển (RPC).

![myIOT_Dashboard](img/13-dashboard.jpg)

---

## 7. Xử lý sự cố

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
| --- | --- | --- |
| Log `Mosquitto refused the bridge: … (check user/password/ACL)` | Chưa tạo mật khẩu hoặc chưa SIGHUP, hoặc `MQTT_PASSWORD` sai | Làm lại bước 2.2 và 2.3, sửa `.env`, rồi `docker compose restart bridge` |
| Log `CoreIOT refused the gateway: … (check COREIOT_TOKEN …)` | Token sai, hoặc token đã bị đổi | Copy lại token (1.3), sửa `COREIOT_TOKEN`, rồi restart |
| Log lặp lại `CoreIOT disconnected`, gateway liên tục connect và disconnect | Đang có tb-gateway hoặc một chương trình khác dùng **cùng token** | Tắt cái còn lại (xem mục 0) |
| Không kết nối được tới `app.coreiot.io` | Bật `COREIOT_TLS=true` (8883 đang bị chặn), hoặc Pi mất Internet | Để `COREIOT_TLS=false`, rồi thử `timeout 5 bash -c '</dev/tcp/app.coreiot.io/1883'` |
| RPC trả `NODE_OFFLINE` hoặc `NO_REPLY` | AquaNode mất Wi-Fi hoặc MQTT | Xem serial hoặc trang web của board |
| Bridge khởi động lại liên tục, log `PermissionError … /app/bridge/__init__.py` | File chép từ OneDrive giữ quyền `600` | Chạy lệnh `chmod` ở bước 3.1, rồi `docker compose up -d --build` |
| `node_status` = `offline` dù vẫn có telemetry | Bridge bản cũ, còn bị retained `nodes/<board cũ>/status` ghi đè | Deploy bridge bản mới (chỉ theo AquaNode gửi message live). Muốn dọn broker cho sạch thì xoá retained của board cũ (`mosquitto_pub -r -n …`) |
| Đổi board AquaNode (ví dụ YOLO UNO → ESP32 NodeMCU, 2026-11-29) | Board mới có node id mới (`aquanode_a02b18ebd724`) | Không cần làm gì trên CoreIOT: bridge ghi log `AquaNode changed: <cũ> -> <mới>`, device `AquaNode tank_01`, lịch sử dữ liệu và dashboard giữ nguyên, `node_id` đổi sang board mới. Chỉ cần đặt lại ngưỡng tràn và mức đầy trên web của board |
| Device AquaNode mới (ID khác) xuất hiện trên HA | Đã thay board (ID mới `aquanode_541b45bdf5f0`) | Dọn device cũ trên HA. CoreIOT đặt tên theo tank nên không bị ảnh hưởng |
