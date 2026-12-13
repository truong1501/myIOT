# Chỉnh bộ PI của quạt từ dữ liệu thật

Hai script, chạy trên PC hoặc trên Pi, chỉ đọc dữ liệu. Không gửi lệnh nào xuống board: kết quả là **đề xuất**, đổi
thông số là việc của người dùng (trang web board, mục Nâng cao: `fan_kp`, `fan_ti_s`, `fan_k_outer`).

```powershell
# dữ liệu: data/dataset_1min.csv do train.py ghi (hoặc dựng lại từ HA, xem dưới)
python tools/pi_ident.py  --csv data/dataset_1min.csv --out tools/pi_tuning_out
python tools/pi_tuning.py --csv data/dataset_1min.csv --ident tools/pi_tuning_out/ident.json --out tools/pi_tuning_out
```

`pi_tuning.py` biên dịch `fan_pi_replay.cpp` (g++ hoặc MSVC). Chương trình này dùng **chính lớp `FanPi` của firmware**
(`modules/aquarium/firmware/include/fan_control.h`), nên mô phỏng chạy đúng logic trên board: lọc EMA 60 s, hồi quy
20 phút, giới hạn tốc độ ±2 × rate, slew 2 %/phút, min duty, kick 100 %, trễ bật/tắt.

## Phương pháp

1. **Nhận dạng (pi_ident.py).** Lấy mô hình xám của aqua-ai, dời duty quạt θ = 0…15 phút rồi fit lại, chọn θ có RMSE
   mô phỏng 60 phút nhỏ nhất. Fit hai biến thể đường cong quạt: `g(u) = u^a` (a tự do) và tuyến tính (a = 1). Quét
   thêm a cố định để xem a có xác định được không. Bỏ lần lượt từng ngày (leave-one-day-out) để có độ dao động của
   τ và k_fan.
2. **Thí nghiệm bước ảo (pi_tuning.py).** Trên mô hình đã nhận dạng, tăng duty +10 % ở hai điểm làm việc
   (u0 = 60 % và 40 %, phòng 32,9 °C, RH 62 %). Fit FOPDT cho (a) nhiệt độ nước và (b) tốc độ làm mát mà firmware đo
   được. Thí nghiệm bước thật cần bật quạt nên chưa làm (xem danh sách chờ duyệt trong báo cáo).
3. **Quy tắc chỉnh.** Vòng trong (duty → tốc độ làm mát đo được) theo SIMC với τc = θ và τc = 2θ, IMC-PI với λ = θ;
   thiết kế trên điểm có hệ số khuếch đại lớn nhất (u0 = 40 %) cho an toàn. k_outer chọn để vòng nhiệt độ chậm hơn
   vòng trong đã đóng 3 lần. Bộ tầng (P ngoài + PI trong) viết lại thành một PID tương đương trên nhiệt độ:
   `Kc = Kp·(k_outer + 1/Ti)`, `Ti_tđ = Ti + 1/k_outer`, `Td_tđ = 1/(k_outer + 1/Ti)` (giờ).
4. **Mô phỏng vòng kín.** Mỗi bộ thông số chạy trên: phòng giữ 31 °C và 33 °C (nước bắt đầu cao hơn điểm đặt 1 °C,
   10 giờ) và các ngày thật có đủ nhiệt độ phòng (12:00–24:00), với điểm đặt 27,5 và 28,5 °C, cho ba biến thể mô hình
   a = 0,1 / 0,3 / 1,0. Chỉ số: số lần bật quạt, °C·giờ trên điểm đặt, thời gian tới điểm đặt, độ hụt dưới điểm đặt
   khi quạt còn chạy, tổng biến thiên duty.

## Kết quả (dữ liệu HA 06–13/12/2026, 4 807 phút dùng được, 1 756 phút quạt chạy)

| Đại lượng | Giá trị | Ghi chú |
| --- | --- | --- |
| τ (hằng số thời gian nước–phòng) | 128 phút (LODO 87–137, TB 123 ± 17) | |
| k_fan | 0,089 °C/phút ở 100 %, không khí khô (LODO 0,061–0,129) | làm mát tối đa ≈ 2,0 °C/giờ ở RH 62 % |
| a (hình dạng đường cong quạt) | chạm biên dưới 0,3; RMSE gần như phẳng với a = 0,05…0,3, tệ hơn rõ khi a = 1 (0,313 so với 0,249 °C) | quạt gần như **bật/tắt**: 35 % duty đã cho 73–95 % mức làm mát của 100 % |
| θ (trễ duty → nước) | 2 phút, RMSE gần như không đổi với 0–5 phút | trễ thật nằm ở khâu đo tốc độ |
| Mô hình FOPDT duty → T (u0 = 40 %) | K = −0,023 °C/%, τ = 128 phút, θ = 2 phút (R² = 1,00) | |
| Mô hình FOPDT duty → tốc độ đo (u0 = 40 %) | K = 0,0151 (°C/giờ)/%, τ = 16,2 phút, θ = 5,8 phút (R² = 0,99) | phần lớn là trễ của hồi quy 20 phút |

| Bộ thông số | Kp (%/(°C/giờ)) | Ti (s) | k_outer (1/giờ) | PID tương đương trên T |
| --- | --- | --- | --- | --- |
| Hiện tại (firmware) | 20 | 300 | 3,0 | Kc 300 %/°C, Ti 25 phút |
| SIMC τc = θ | 93 | 975 | 1,7 | Kc 502 %/°C, Ti 52 phút |
| SIMC τc = 2θ | 62 | 975 | 1,2 | Kc 304 %/°C, Ti 66 phút |
| IMC λ = θ | 146 | 1 147 | 1,7 | Kc 707 %/°C, Ti 54 phút |

Hệ số tích phân Kp/Ti của bộ hiện tại (0,067) gần bằng SIMC τc = 2θ (0,064): vòng trong đang chỉnh hợp lý. Trong mô
phỏng, các bộ SIMC/IMC **không tốt hơn** bộ hiện tại: số lần bật quạt như nhau, °C·giờ trên điểm đặt và thời gian tới
điểm đặt bằng hoặc kém hơn một chút, duty thay đổi nhiều hơn. Lý do: quạt gần như bật/tắt (a nhỏ), slew 2 %/phút
và giới hạn ±2 × rate chi phối, nên Kp/Ti ít tác dụng. Giới hạn thật là công suất quạt: phòng 33 °C thì nước không
xuống được 27,5 °C (trùng với trạng thái `cannot_reach` đo được tối 13/12), và min duty 35 % làm mát quá mạnh nên
quạt bật/tắt theo chu kỳ khoảng 1,5 giờ quanh điểm đặt (±0,3 °C).

**Đề xuất:** giữ Kp = 20, Ti = 300 s; k_outer có thể để 3 hoặc giảm còn 2 (kết quả gần như nhau, duty mượt hơn một
chút). Giữ min duty 35 %: mô phỏng hạ xuống 25 % chỉ giảm duty trung bình (44 → 32 %), số lần bật gần như không đổi,
và trên quạt thật duty dưới 30 % gần như không làm mát mà lại kêu (nhận xét của Truong, 13/12), nên khoảng hợp lý là
30–40 %. Hàng "Đề xuất B" trong kết quả chỉ để so sánh.

## Kiểm chứng bằng phép thử nhảy bậc (13/12)

```bash
# trên Pi: quạt 40 % rồi 60 % (phút), tự khôi phục; xem docstring của script về điều kiện dừng
docker cp hub/coreiot-bridge/tools/fan_step_test.py coreiot-bridge-bridge-1:/tmp/
docker exec -d coreiot-bridge-bridge-1 sh -c "python /tmp/fan_step_test.py 40:55 60:55 > /tmp/fanstep.log 2>&1"
# phân tích (dataset HA tới sau phép thử)
python tools/fan_step_ident.py --csv ds_now.csv --log fanstep.jsonl --ident tools/pi_tuning_out/ident.json
```

Kết quả tối 13/12 (bước 100 → 40 %, bước 60 % dừng sớm): nước ấm 0,25 °C/h trước và 0,29 °C/h sau, mô hình 7 ngày
dự đoán nhanh hơn khoảng 0,5 °C/h. Khớp lại a ≈ 0–0,2: ở 40 % quạt làm mát 85–100 % so với 100 %. Không đổi đề xuất
Kp/Ti; hình `step_test.png`, số liệu `step_ident.json` trong `docs/handoff-2026-12-13/phu-luc/bao-cao/pi-tuning/`.

## Dựng lại dữ liệu đến hiện tại từ HA (trên Pi, chỉ đọc)

```bash
cd ~/hub/aqua-ai && sudo .venv/bin/python - <<'EOF'
from pathlib import Path
from aqua_ai import config, data
cfg = config.load(); con = data.connect(cfg.ha_db)
df = data.merge_with_archive(data.load_dataset(cfg, 7, con=con), data.load_archive(Path("data/archive")))
df.to_csv("/tmp/ds_now.csv")
EOF
```
