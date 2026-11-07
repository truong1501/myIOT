# MQTT

Node giữ kết nối liên tục tới Mosquitto trên Pi (TCP 1883, chỉ LAN), thử lại mỗi 5 s.
`device_id` = `hcsr04_<MAC>` (giữ tên cũ để không đổi entity trong HA).
LWT: `nodes/<id>/status` = `offline` (retain), `online` khi kết nối.

## Topics (`<base>` = `aquarium/v1/tank_01`)

| Topic | Hướng | Retain | Nội dung |
| --- | --- | --- | --- |
| `<base>/telemetry/distance/<id>` | node → | Không | raw_cm, median_cm (schema_version 1, như cũ) |
| `<base>/telemetry/water_temperature/<id>` | node → | Không | water_temperature_c (như cũ) |
| `<base>/nodes/<id>/status` | node → | Có | online / offline |
| `<base>/nodes/<id>/state` | node → | Không | Trạng thái đầy đủ, mỗi chu kỳ và khi có thay đổi |
| `<base>/nodes/<id>/settings` | node → | Có | Cài đặt hồ hiện tại |
| `<base>/nodes/<id>/set/<name>` | → node | Không | Lệnh, xem dưới |
| `homeassistant/{sensor,binary_sensor,number}/<id>/<key>/config` | node → | Có | Discovery |

Chu kỳ gửi mặc định 10 s (`publish_period_s`).

### state

```json
{"uptime_s":44,"water_temperature_c":28.5,"temperature_error":null,
 "distance_cm":15.3,"distance_raw_cm":15.7,"below_full_cm":0.3,
 "level_mv":420,"overflow":false,"pump_in":0,"pump_out":0,"fan":68,"fan_mode":"auto",
 "wc":{"phase":"idle","target_cm":null,"result":"DONE"},
 "cmd":{"seq":3,"name":"water_change","error":null}}
```

`cmd` là kết quả lệnh MQTT gần nhất. `error` khác null nghĩa là node từ chối lệnh,
ví dụ `OVERFLOW`, `FULL_LEVEL_NOT_SET`, `DISTANCE_INVALID`, `BUSY`, `INVALID_SETTINGS`.

### Lệnh `set/<name>`

| name | payload |
| --- | --- |
| `pump_in`, `pump_out` | `0`..`100` (%; huỷ chương trình thay nước đang chạy) |
| `fan` | `0`..`100` (cố định, **được lưu**) hoặc `auto`; tương đương settings `fan_mode` + `fan_fixed_duty` |
| `water_change` | `{"action":"change","drain_cm":3,"fill_cm":3}` · `{"action":"drain","cm":3}` · `{"action":"fill","cm":3}` · `{"action":"stop"}` |
| `settings` | JSON một phần: `fan_on_c`, `fan_full_c`, `fan_min_duty`, `full_distance_cm` (số hoặc `"current"`), `overflow_mv`, `max_phase_s`, `fill_duty`, `drain_duty`, `publish_period_s`, `fan_mode` (`"auto"`/`"fixed"`), `fan_fixed_duty` |

## Home Assistant

Device **Aquarium node**: Distance raw/median, Water temperature, Overflow probe (mV),
Overflow (binary), Fan duty, Water change (phase), Pump in / Pump out (number 0–100).
Unique ID cũ của 3 cảm biến được giữ nguyên.

## ACL trên Pi

File mẫu: [broker/config/acl](broker/config/acl). Cần thêm trên Pi (`~/aquarium-mqtt/config/acl`):

- `esp32_bench`: write `nodes/+/state`, `nodes/+/settings`, read `nodes/+/set/+`,
  write `homeassistant/binary_sensor/+/+/config`, `homeassistant/number/+/+/config`.
- `ha_01`: write `aquarium/v1/tank_01/nodes/+/set/+` (để chỉnh bơm từ HA).
- Tài khoản mới `web_01` cho web Pi: read `aquarium/v1/tank_01/#`, write `nodes/+/set/+`.

Khi chưa cập nhật ACL, telemetry cũ vẫn chạy, nhưng state/lệnh bị broker bỏ qua.
Sau khi sửa: `docker compose kill -s SIGHUP mosquitto` (tạo user mới bằng
`mosquitto_passwd` như [broker/README.md](broker/README.md) bước 3).
