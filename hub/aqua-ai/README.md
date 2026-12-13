# aqua-ai: dự đoán nhiệt độ nước và phát hiện bất thường trên gateway (Raspberry Pi)

Hạng mục T09 "AI trên gateway cục bộ". Mô hình **học ngay trên Raspberry Pi** từ lịch sử Home Assistant, dự đoán
nhiệt độ nước sau 30 và 60 phút, phát hiện bất thường, và gửi kết quả lên CoreIOT (thiết bị "AquaNode tank_01").
Thư mục `tinyml/` là mạng nơ-ron nhỏ chạy **trên chính ESP32-S3 của AquaNode** (firmware 1.4.2, T04/T05), học trên
Mac từ dữ liệu tải về từ Pi, rồi nạp xuống qua CoreIOT OTA.

```
hub/aqua-ai/
  aqua_ai/config.py    đọc .env (token CoreIOT lấy từ ../coreiot-bridge/.env, không chép bí mật)
  aqua_ai/data.py      đọc DB recorder của HA (chỉ đọc), gộp về lưới 1 phút, nhận biết máy lạnh, kho lưu trữ CSV
  aqua_ai/model.py     mô hình grey-box, mô phỏng Euler 1 phút, fit bằng scipy least_squares, dự báo nhiệt độ phòng
  train.py             huấn luyện mỗi 6 giờ -> data/model.json, data/dataset_1min.csv, data/archive/, test_prediction.png
  predict.py           mỗi 5 phút: dự đoán +30/+60 phút, bất thường, gửi CoreIOT
  backtest_anomaly.py  chạy lại bộ phát hiện bất thường trên dữ liệu cũ, có chèn lỗi giả
  web.py               trang tải dữ liệu chỉ đọc trong LAN (http://192.168.1.7:8090)
  deploy/              systemd: predict (5 phút), train (6 giờ), web + install_timers.sh — đang chạy
  docs/test_prediction.png   đo và dự đoán trên ngày test
  tinyml/              MLP int8 cho TFLite Micro: train_tinyml.py, model_data.h, train_and_ota.sh, coreiot_ota.py
```

## 1. Dữ liệu

Nguồn: database recorder của Home Assistant trên Pi (`home-assistant_v2.db`), mở **chỉ đọc** (`mode=ro`), nên cần
`sudo`. HA chỉ ghi khi giá trị đổi, nên mỗi tín hiệu được giữ (forward fill) một khoảng tối đa; trạng thái
`unavailable` luôn cắt việc giữ (node mất kết nối là khoảng trống, không phải giá trị cũ).

| Cột | Entity HA | Giữ tối đa |
|---|---|---|
| `T` nhiệt độ nước | `sensor.aquanode_water_temperature_3` (NodeMCU cũ) + `sensor.aquanode_water_temperature` (board mới, ưu tiên) | 60 phút |
| `Troom`, `rh` | `sensor.jarvis_room_temperature`, `sensor.jarvis_room_humidity` (DHT22 của Jarvis) | 180 phút |
| `u` duty quạt 0–1 | `sensor.aquanode_fan_3` + `sensor.aquanode_fan` | 24 giờ |
| `heater` | `switch.aquarium_socket_outlet_3` "Sưởi hồ" | đến lần đổi sau |
| `light` | `switch.aquarium_socket_outlet_2` "Đèn hồ" (17:00–00:00) | đến lần đổi sau |
| `ac` máy lạnh 0/1 | nhãn `input_boolean.may_lanh` nếu có, không thì suy ra (xem dưới) | — |

Làm sạch: bỏ giá trị ngoài 5–40 °C (mã lỗi DS18B20 −127/85), bỏ bước nhảy > 0,5 °C/phút. Khoảng trống ngắn do node
khởi động lại (OTA, mất Wi-Fi) được nối bằng nội suy tuyến tính: phòng tối đa 20 phút, nước tối đa 5 phút.

**Máy lạnh.** Home Assistant không có entity máy lạnh, nên `ac` được suy ra: `ac = 1` khi độ ẩm phòng < 53 % **hoặc**
nhiệt độ phòng giảm nhanh hơn 0,03 °C/phút (độ dốc bình phương tối thiểu trên 20 phút). Máy lạnh hút ẩm nên độ ẩm là
dấu hiệu rõ nhất: tối 12/12, bật máy lạnh khoảng 21:45 làm phòng 33,3 → 28,5 °C và độ ẩm 62 → 47 %. Muốn có nhãn
chính xác thì tạo helper `input_boolean.may_lanh` trong HA và bật/tắt cùng máy lạnh; khi helper có dữ liệu thì nó
thay cho cách suy ra (`AQUA_AI_AC_ENTITY`, ngưỡng `AQUA_AI_AC_RH_BELOW` trong `.env`).

**Kho lưu trữ.** HA chỉ giữ 7 ngày, nên mỗi lần train, lưới 1 phút được ghi thêm vào `data/archive/YYYY-MM.csv`
(một file mỗi tháng, trùng mốc thời gian thì lấy bản mới từ HA). `train.py` học trên kho lưu trữ + HA, nên dữ liệu
không mất khi HA xoá bản cũ. Lần đầu (13/12 00:31) kho có 6 156 phút.

Lượng dữ liệu (lúc train 13/12/2026 00:31): dữ liệu thật bắt đầu từ 08/12 18:53 (giờ VN). **3 665 phút dùng được
(61,1 giờ)**, trải trên 08–13/12, trong đó 1 158 phút có máy lạnh. File: `~/hub/aqua-ai/data/dataset_1min.csv`.

## 2. Mô hình grey-box

Cân bằng nhiệt của hồ, bước 1 phút:

```
dT/dt = (Troom − T)·(1/τ + k_ac·ac) − k_fan · u^a · (1 − RH) + q_heater · heater · s(T) + q_light · light + b   [°C/phút]
s(T)  = clip((T_h − T)/0,3 + 0,5, 0, 1)
```

- `(Troom − T)/τ`: trao đổi nhiệt với không khí phòng, τ là hằng số thời gian.
- `k_fan · u^a · (1 − RH)`: quạt làm bay hơi, mát hơn khi không khí khô.
- Sưởi có **thermostat riêng**: ổ cắm luôn bật, phần tử chỉ nóng khi nước dưới ngưỡng T_h. Đó là hình răng cưa
  quanh 27 °C mỗi đêm trong dữ liệu. `s(T)` là thermostat đó viết dưới dạng một dải tỉ lệ 0,3 °C, để hàm còn khả vi
  khi fit. Bản đầu tiên coi sưởi là hằng số nên sai rất nhiều (RMSE 60 phút trên ngày test 0,70 °C). Thêm thermostat
  thì còn 0,16 °C.
- `q_light`: nhiệt của đèn. `b`: nhiệt cố định (bơm, lọc, sủi CO2, sai lệch cảm biến phòng).
- `k_ac`: thử nghiệm, máy lạnh thổi gió làm hồ trao đổi nhiệt với phòng nhanh hơn. Hệ số này chỉ được giữ nếu kiểm
  định chéo tốt hơn khi có nó. Hiện tại fit cho `k_ac = 0` và kiểm định chéo không đổi (0,4301 so với 0,4299 °C), nên
  nó bị khoá ở 0. Nghĩa là: ảnh hưởng của máy lạnh lên nước đã được giải thích đủ bởi nhiệt độ phòng và độ ẩm (quạt
  bay hơi mạnh hơn khi không khí khô).

Fit: `scipy.optimize.least_squares` trên các cửa sổ 60 phút liên tục (bắt đầu mỗi 10 phút). Mỗi cửa sổ được mô phỏng
từ nhiệt độ đo ở đầu cửa sổ, dùng input đo thật, rồi so với nhiệt độ đo (sai số mô phỏng nhiều bước, không phải sai
số đạo hàm). Một tham số mà dữ liệu không xác định được thì bị cố định, và lý do được ghi vào `model.json`: quạt
không chạy thì khoá `k_fan` và `a`; sưởi luôn tắt thì khoá `q_heater` và `T_h`; đèn không đổi thì khoá `q_light`.
Tham số chạm biên cũng được ghi lại.

Một lần train trên Pi 4 mất khoảng 20 giây (gồm kiểm định chéo cho cả hai biến thể có và không có `k_ac`).

### Tham số học được (13/12/2026 00:31)

| Tham số | Giá trị | Ý nghĩa |
|---|---|---|
| τ | 84,4 phút | hằng số thời gian với không khí phòng |
| k_ac | 0 (khoá) | không cải thiện kiểm định chéo |
| k_fan | 0,134 °C/phút | làm mát của quạt ở 100 % duty với không khí khô |
| a | 0,30 (chạm biên dưới) | quạt gần như bật/tắt (thường chạy 45–60 %), dữ liệu chưa đủ để xác định đường cong |
| q_heater | 0,036 °C/phút | công suất sưởi khi phần tử đang nóng |
| T_h | 27,08 °C | ngưỡng thermostat của sưởi, khớp mức 27 °C nhìn thấy mỗi đêm |
| q_light | 0,0072 °C/phút | nhiệt của đèn |
| b | −0,016 °C/phút | |

### Đánh giá

Chỉ số là RMSE của dự đoán **trước 60 phút** (mô phỏng 60 bước từ nhiệt độ đo, dùng input thật), so với baseline
"persistence" (nhiệt độ giữ nguyên). Các cửa sổ test bắt đầu mỗi 5 phút.

| Tập | Mô hình 15′ | Baseline 15′ | Mô hình 30′ | Baseline 30′ | **Mô hình 60′** | **Baseline 60′** |
|---|---|---|---|---|---|---|
| Train (08, 09, 10, 12/12) | 0,081 | 0,185 | 0,116 | 0,336 | **0,168** | 0,612 |
| Test theo ngày (11/12) | 0,157 | 0,176 | 0,165 | 0,132 | **0,180** | 0,156 |
| Kiểm định chéo bỏ-một-ngày, gộp | 0,182 | 0,183 | 0,282 | 0,294 | **0,430** | 0,525 |
| ↳ bỏ 09/12 | 0,274 | 0,245 | 0,481 | 0,471 | 0,764 | 0,888 |
| ↳ bỏ 10/12 | 0,105 | 0,133 | 0,122 | 0,205 | **0,151** | 0,319 |
| ↳ bỏ 11/12 | 0,157 | 0,176 | 0,165 | 0,132 | 0,180 | 0,156 |
| Các đoạn có máy lạnh (kiểm định chéo, 127 cửa sổ) | — | — | 0,169 | — | **0,227** | 0,350 |

Nhận xét:
- Mục tiêu < 0,2 °C ở 60 phút **đạt** trên ngày test 11/12 (0,180) và ngày 10/12 (0,151). Ngày 11/12 khá yên, nên
  persistence cũng tốt ngang mô hình (0,156). Ngày 10/12 có quạt chạy, và ở đó mô hình tốt gấp đôi persistence.
  (Bản 12/12 23:44 cho 0,158 trên 11/12. Bản mới hơi kém hơn ở ngày yên, vì nay học thêm cả buổi tối có máy lạnh.)
- **Không đạt** ngày 09/12 (0,78): 19:40 hôm đó nước lên 32,2 °C, quạt chạy 90 %, rồi điều hoà phòng bật lúc 21:30
  (phòng 33 → 28 °C, độ ẩm 66 → 45 %) làm nước giảm 1 °C trong 40 phút. Khi bỏ ngày đó ra để test thì dữ liệu train
  gần như không có sự kiện nào như vậy. Tôi đã thử thêm một hệ số bay hơi tự nhiên `k_evap·(1−RH)`, nhưng kết quả
  kém đi (11/12 lên 0,51) nên đã bỏ.
- **Máy lạnh tối 12/12**, thử riêng: train trên mọi dữ liệu *trừ* từ 21:30 tối 12/12, rồi test trên 160 phút sau đó
  (30 cửa sổ). Mô phỏng với input thật: RMSE **0,26 °C ở 30 phút, 0,50 °C ở 60 phút**, persistence 0,88 / 1,69 °C
  (nước giảm 29,1 → 26,7 °C). Thêm `k_ac` không đổi gì (fit ra 0).
- Với dữ liệu mới có khoảng 2,5 ngày, mô hình chỉ đáng tin quanh các điều kiện đã gặp. Cần thêm: ≥ 2 tuần dữ liệu,
  một bài **test bậc thang quạt 0 → 50 → 100 %** (mỗi bậc 45 phút, lúc phòng ổn định) để xác định `k_fan` và `a`,
  và vài lần bật/tắt điều hoà có ghi lại.

Biểu đồ ngày test (đo, dự đoán trước 60 phút, persistence, nhiệt độ phòng, quạt, đèn): `docs/test_prediction.png`.

![test](docs/test_prediction.png)

## 3. Dự đoán (predict.py)

Lấy 5 giờ gần nhất, nhiệt độ nước mới nhất (phải mới hơn 15 phút), giữ quạt, độ ẩm, sưởi, đèn và máy lạnh ở giá trị
hiện tại, còn **nhiệt độ phòng thì được dự báo**: lấy độ dốc 20 phút gần nhất, giới hạn ±0,15 °C/phút, cho tắt dần với
hằng số 20 phút (`model.room_path`). Lý do: khi bật máy lạnh, phòng đổi nhanh hơn nước nhiều, giữ nguyên nhiệt độ
phòng sẽ dự đoán nước giảm quá chậm. Ví dụ lần chạy 13/12 00:36 (máy lạnh đang bật): nước 26,69 °C → **27,22 °C sau
30 và 60 phút** (sưởi bật lại khi nước dưới 27,08 °C), phòng dự báo 27,8 °C.

Đánh giá dự đoán thật sự (chỉ biết input tới lúc dự đoán), RMSE 60 phút:

| | Giữ phòng không đổi | Dự báo phòng (tắt dần) | Persistence |
|---|---|---|---|
| Máy lạnh tối 12/12 (không có trong train) | 1,20 | **1,07** | 1,69 |
| Kiểm định chéo gộp | 0,554 | **0,537** | 0,525 |
| Test 11/12 (buổi sáng phòng nóng dần) | **0,354** | 0,376 | 0,156 |

Dự báo phòng giúp khi có máy lạnh, nhưng sai số vẫn lớn: phần lớn sai số nằm ở chỗ không biết trước quạt sẽ chạy bao
nhiêu và khi nào thermostat sưởi bật. Các key mới gửi lên CoreIOT: `ai_room_pred_60m`, `ai_ac_on`, `ai_ac_source`
(`heuristic` hoặc `label`).

## 4. Phát hiện bất thường

| Cờ | Điều kiện |
|---|---|
| `residual(...)` | sai số giữa nhiệt độ đo và dự đoán trước 15 phút có robust z-score > 4 (median/MAD trên 3 giờ gần nhất, MAD tối thiểu 0,03 °C) **và** lớn hơn 0,2 °C |
| `sensor_stuck` | 120 phút liền cùng một giá trị |
| `sensor_spike` / `sensor_error_value` | hai lần đọc thô liền nhau lệch > 0,5 °C, hoặc giá trị −127/85 |
| `fan_not_cooling` | quạt chạy trung bình > 40 % trong 30 phút, nước cao hơn T_h + 0,5 °C, mà nước giảm ít hơn mô hình dự đoán quá 0,15 °C |
| `no_water_temperature` | không có số đo nào trong 15 phút gần nhất |

Kết quả: `ai_anomaly` (bool), `ai_anomaly_score` (|z|, hoặc 5 khi một cờ luật bật), `ai_anomaly_reason` (chuỗi lý do).

Sai số dùng nhiệt độ phòng **đo được**, nên khi nước giảm vì máy lạnh làm phòng lạnh đi, mô hình cũng dự đoán giảm và
không báo bất thường. Tối 12/12 từ lúc bật timer (23:45) đến 00:36 không có cờ nào, dù nước giảm 0,6 °C.

Backtest (`backtest_anomaly.py`, mô hình 13/12): 13 phút bị cờ trên dữ liệu thật, **tỉ lệ báo nhầm 0,38 %**. Lỗi
chèn giả đều bị phát hiện: lệch +1 °C (ngay), bậc −0,8 °C (ngay), trôi +0,05 °C/phút (sau 3 phút).

## 5. Gửi lên CoreIOT

Telemetry gửi vào thiết bị **"AquaNode tank_01"**, gồm các key: `ai_pred_temp_30m`, `ai_pred_temp_60m`, `ai_temp_now`,
`ai_tau_min`, `ai_k_fan`, `ai_q_heater`, `ai_heater_setpoint_c`, `ai_rmse_1h`, `ai_baseline_rmse_1h`, `ai_anomaly`,
`ai_anomaly_score`, `ai_anomaly_reason`, `ai_residual_15m`, `ai_residual_z`, `ai_model_trained_at`,
`ai_train_samples`, `ai_predicted_at`, `ai_room_pred_60m`, `ai_ac_on`, `ai_ac_source`. Firmware 1.4.2 còn tự gửi
`tinyml_status`, `tinyml_pred_temp_30m`, `tinyml_pred_temp_60m`, `tinyml_infer_us` qua state của node (mục 8).

Các đường đã xét:
1. **Qua bridge** (Mosquitto → coreiot-bridge): bridge chỉ chuyển state của node AquaNode và cảm biến phòng, không có
   topic nào chuyển tiếp JSON tuỳ ý. Muốn dùng đường này thì phải sửa bridge và ACL, nên tôi chưa làm.
2. **Gateway MQTT API** (`v1/gateway/telemetry`, cùng token gateway, client id riêng `myiot-aqua-ai-tank_01`): đã
   chạy thử một lần lúc 12/12 23:45 và CoreIOT nhận (có PUBACK). Nhưng **CoreIOT ngắt phiên của bridge** khi có
   kết nối thứ hai dùng cùng token; bridge tự nối lại sau 1,5 giây. Vì vậy đường này chỉ để thử tay
   (`--via-gateway`), không bao giờ chạy theo timer.
3. **HTTP device API** (mặc định): `POST https://app.coreiot.io/api/v1/<AQUANODE_ACCESS_TOKEN>/telemetry`. Đường này
   không giữ phiên nên không đụng tới bridge. Cần access token của thiết bị: vào CoreIOT → Devices → AquaNode
   tank_01 → *Copy access token*, rồi dán vào `~/hub/aqua-ai/.env` (`AQUANODE_ACCESS_TOKEN=...`). Nếu bridge đã có
   token này trong `.env` của nó (dùng cho OTA) thì aqua-ai tự đọc được.

## 6. Cài đặt và chạy (trên Pi)

```bash
cd ~/hub/aqua-ai
python3 -m venv .venv && .venv/bin/pip install numpy scipy pandas paho-mqtt matplotlib   # wheel có sẵn cho aarch64
cp .env.example .env            # điền AQUANODE_ACCESS_TOKEN
sudo .venv/bin/python train.py                  # ~20 s, ghi thêm data/archive/
sudo .venv/bin/python predict.py --dry-run      # in kết quả, không gửi
sudo .venv/bin/python predict.py                # gửi lên CoreIOT
.venv/bin/python backtest_anomaly.py data/dataset_1min.csv data/model.json
```

Chạy định kỳ (**đang bật** từ 13/12): predict mỗi 5 phút, train mỗi 6 giờ (03:30, 09:30, 15:30, 21:30) trong giai đoạn
còn ít dữ liệu, và trang tải dữ liệu `aqua-ai-web`. Bật bằng `sh deploy/install_timers.sh`, gỡ bằng
`sh deploy/install_timers.sh --remove`. Vì sao 5 phút / 6 giờ: nhiệt độ nước đổi chậm (τ ≈ 85 phút) nên dự đoán mỗi
5 phút là đủ và rẻ (~3 s); train lại thường xuyên giúp mô hình theo kịp dữ liệu mới khi mới có vài ngày. Khi có ≥ 2 tuần
dữ liệu thì chuyển về 1 lần/đêm (sửa `OnCalendar` trong `deploy/aqua-ai-train.timer`).

Triển khai từ Mac:
`rsync -a --exclude data --exclude .venv --exclude tinyml/.venv --exclude tinyml/data --exclude __pycache__ --exclude .env ./ myraspberry@myraspberry:hub/aqua-ai/`

## 7. Trang tải dữ liệu (web.py)

`http://192.168.1.7:8090/` — chỉ trong mạng LAN (service lắng nghe trên địa chỉ LAN của Pi, không mở ra Internet;
đừng forward cổng này trên router). Chỉ đọc, dùng thư viện chuẩn `http.server`, chạy bằng user thường.

- Bảng file: `data/archive/YYYY-MM.csv`, `dataset_1min.csv`, `model.json`, `predictions.csv`, `last_prediction.json`,
  `train_last.log`, với kích thước, số dòng và khoảng thời gian. Chỉ các file trong danh sách này được phục vụ
  (thử `/files/../.env` trả 404).
- Tham số mô hình hiện tại, RMSE trên ngày test, dự đoán gần nhất và biểu đồ ngày test.
- Tuỳ chọn: đặt `AQUA_AI_WEB_TOKEN=...` trong `.env` thì mọi request phải có `?token=...`.

## 8. TinyML trên ESP32-S3 (tinyml/)

Grey-box học trên Pi, còn mạng nơ-ron học **trên Mac** (TensorFlow quá nặng cho Pi), rồi nạp xuống AquaNode qua
CoreIOT OTA. Đang chạy trên board từ firmware **1.4.2** (13/12/2026 00:23).

- Mạng: MLP 13 → 16 → 16 → 2 (ReLU, L2), 530 tham số. Output là độ thay đổi nhiệt độ sau +30 và +60 phút.
- 13 input: `T`, 6 độ lệch `T(t−5k) − T(t)` với k = 1..6 (30 phút lịch sử), `Troom − T`, `RH`, `u`, `u` trung bình
  30 phút, `heater`, `light`. Chuẩn hoá theo `normalization.json` (cũng có trong `model_data.h`).
- Dữ liệu: 3 015 mẫu thật (cần đủ 30 phút trước và 60 phút sau). Test trên ngày 11/12, chọn mô hình theo ngày
  validation 10/12, không chọn theo ngày test. Bản tăng cường dùng grey-box làm *digital twin*: mô phỏng phòng, quạt,
  đèn và điều hoà ngẫu nhiên, thêm nhiễu và lượng tử hoá 0,0625 °C của DS18B20.

| Mô hình (RMSE °C, +30 / +60 phút) | Validation 10/12 | Test 11/12 |
|---|---|---|
| Persistence | 0,205 / 0,317 | **0,133 / 0,157** |
| Grey-box, input giữ nguyên | — | 0,232 / 0,319 |
| MLP chỉ dữ liệu thật (980 mẫu) | 0,301 / 0,384 | 0,468 / 0,387 |
| MLP + 8 100 mẫu twin | 0,306 / 0,574 | 0,607 / 1,26 |
| MLP + 81 000 mẫu twin (được chọn) | 0,223 / 0,418 | 0,327 / 0,786 |
| ↳ sau lượng tử hoá int8 | — | 0,303 / 0,721 |

**Kết luận thẳng thắn:** với 2,5 ngày dữ liệu, chưa mạng nào thắng persistence. Dữ liệu twin chỉ giúp ở +30 phút trên
ngày validation. Ở +60 phút, twin còn làm kém đi vì grey-box chưa đúng ở chỗ quạt và điều hoà. Pipeline xuất int8
đã chạy được và đã kiểm tra: `aqua_temp_mlp_int8.tflite` nặng **2 920 byte** (lượng tử hoá per-tensor, vì
TensorFlowLite_ESP32 1.0.0 chưa hỗ trợ FullyConnected per-channel), `model_data.h` biên dịch được. Chỉ nên dùng
mô hình để hiển thị và so sánh, không dùng để điều khiển, cho đến khi train lại với ≥ 2 tuần dữ liệu
(`.venv/bin/python train_tinyml.py`, khoảng 30 giây trên Mac).

### Chạy trên AquaNode (firmware 1.4.2)

- Thư viện `tanakamasayuki/TensorFlowLite_ESP32@1.0.0` (TFLite Micro), `MicroMutableOpResolver<1>` chỉ có
  FullyConnected, tensor arena 4 KB. Chỉ bật cho board YOLO UNO (`-D AQUANODE_TINYML`).
- Mỗi phút: đẩy một mẫu DS18B20 vào vòng đệm 31 giá trị, dựng 13 input, chạy mạng. 30 phút đầu sau khi khởi động là
  `warmup`; phút kế tiếp có thể báo `no_water_temp` vì mẫu đầu tiên lấy lúc DS18B20 chưa đọc xong. heater = 1; đèn dùng giá trị trung bình lúc train. Nhiệt độ/độ ẩm phòng lấy từ topic
  `aquarium/v1/tank_01/telemetry/room_environment` của Jarvis; nếu chưa nhận được (hoặc cũ hơn 10 phút) thì dùng giá
  trị trung bình và trạng thái là `ok_no_room`. Để node đọc được topic này cần dòng ACL
  `topic read aquarium/v1/tank_01/telemetry/room_environment` cho `aquanode_01` (đã có trong `hub/mosquitto/config/acl`).
- Lúc khởi động, board chạy một vector "golden" do script train sinh ra và so output int8 với kết quả trên Mac. Khác
  nhau thì không gửi dự đoán (`tinyml_status` = `mismatch`).
- Gửi trong state JSON của node, bridge chuyển nguyên lên CoreIOT: `tinyml_status`, `tinyml_pred_temp_30m`,
  `tinyml_pred_temp_60m`, `tinyml_infer_us`. Đã thấy trên CoreIOT (AquaNode tank_01, 00:39). Chỉ để hiển thị, không
  dùng để điều khiển quạt.

| Đo trên board / bản build | Giá trị |
|---|---|
| Thời gian suy luận (đo bằng `micros()` trên ESP32-S3) | **134 µs** lúc tự kiểm tra, **169–172 µs** mỗi phút khi chạy |
| Flash (yolo_uno) | 998 281 → 1 038 269 byte (+40 KB, 31,1 %) |
| RAM tĩnh | 52 196 → 57 000 byte (+4,8 KB, 17,4 %) |
| Mô hình | 2 920 byte |
| OTA 1.4.2 qua CoreIOT | gán 00:22:56, tải 1 MB trong 8 s, UPDATED 00:23:24 |
| Dự đoán đầu tiên | 00:54:05 (31 phút sau khi khởi động): nước 26,69 °C → **27,08 °C sau 30 phút, 27,18 °C sau 60 phút**, trạng thái `ok_no_room` (lúc đó chưa có ACL). Thêm ACL lúc 00:57 (reload Mosquitto, không restart) thì từ 01:00 là `ok`: 27,09 / 27,19 °C. Grey-box trên Pi lúc 00:50: 27,23 / 27,27 °C |

Bằng chứng chạy thật: `docs/tinyml_evidence.csv` (telemetry CoreIOT từng phút, 00:20–01:26 ngày 13/12). Dự đoán +30
phút so với thực tế: TinyML lúc 00:54 dự đoán 27,08 °C, grey-box lúc 00:55 dự đoán 27,27 °C; lúc 01:24–01:25 nước đo
được 26,81 °C (sai số +0,27 và +0,46 °C; giữ nguyên nhiệt độ sai −0,12 °C). Cả hai đều đoán sưởi sẽ kéo nước lên
nhanh hơn thực tế khi máy lạnh đang bật.

Từ 1.4.3, TinyML **tắt mặc định** và bật/tắt được bằng RPC `setSettings` `{"tinyml_enabled": true}` mà không cần OTA.
Board YOLO UNO là của giảng viên, chỉ dùng để demo; thu dữ liệu lâu dài dùng lại board NodeMCU ESP32 (không có TinyML).

### Train lại trên Mac và nạp xuống bằng một lệnh

```
 Pi (mỗi 6 giờ)                    Mac                                              CoreIOT          AquaNode
 train.py -> data/archive, ─HTTP─> train_and_ota.sh
 dataset_1min.csv           :8090   1 tải dataset_1min.csv + model.json (lỗi thì scp)
                                    2 train_tinyml.py (TensorFlow)
                                      mới kém hơn cũ > 25 % thì dừng (trừ --force)
                                    3 chép model_data.h vào firmware, tăng version
                                    4 pio build yolo_uno + 6 bộ test host
                                    5 ký (khoá ở ~/.aquanode-keys)
                                    6 coreiot_ota.py: đăng nhập (hỏi user/mật  ──REST──> gói OTA
                                      khẩu, không lưu), tạo gói, upload, gán            gán thiết bị ─> bridge ─> tải, kiểm chữ ký,
                                    7 theo dõi fw_state đến UPDATED                <────────────────────────────── self-test, UPDATED
```

```bash
cd hub/aqua-ai/tinyml
./train_and_ota.sh --dry-run    # làm hết bước 1–5 rồi trả repo về như cũ, không upload
./train_and_ota.sh              # chạy thật; hỏi tài khoản CoreIOT ở bước 6
```

Chạy thử `--dry-run` ngày 13/12: tải 20 160 dòng từ trang 8090, train xong, RMSE +30 phút (int8) 0,372 °C so với
0,304 của bản đang chạy (kém hơn 22 %, chưa tới ngưỡng dừng 25 %), build 1.4.3 thành công, 6/6 test host đạt, ký xong,
rồi trả `platformio.ini` và các file mô hình về như cũ. Hết khoảng 60 giây. Vì mạng mới chưa thắng persistence, tôi chưa
nạp bản 1.4.3; nên chờ thêm dữ liệu rồi mới chạy thật.
