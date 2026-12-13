# Kế hoạch AI và OTA cho AquaNode

Dec 12, 2026 · @Nguyen Xuan Truong

## Kết luận

Không nên thay hẳn bộ điều khiển trên ESP32 bằng AI. Nên giữ bộ điều khiển tầng (cascade PI) chạy trên chip làm lớp an toàn, và đặt AI ở tầng trên, trên server, để học mô hình nhiệt của bể và tự chỉnh thông số cho PI. OTA thì nên làm, và nên làm trước phần AI.

- **AI làm gì:** học mô hình nhiệt của từng bể từ dữ liệu thật (system identification), tự tính Kp và thời gian tích phân, dự báo nhiệt độ theo nhiệt độ phòng, và phát hiện bất thường (quạt hỏng, cảm biến lệch, sưởi hỏng).
- **AI không làm gì:** không trực tiếp điều khiển duty quạt theo thời gian thực, vì khi mất mạng hoặc mô hình sai thì cá chịu hậu quả.
- **OTA:** khả thi ngay. Firmware hiện dùng khoảng 861 KB, vừa một phân vùng app 1,3 MB trong bố cục OTA mặc định của flash 4 MB trên NodeMCU. Cần thêm rollback và kiểm tra chữ ký trước khi dùng thật.
- **Thứ tự đề xuất:** thu dữ liệu → OTA → học mô hình → tự chỉnh PI → (tùy chọn) MPC hoặc phát hiện bất thường. Học tăng cường (RL) chỉ nên thử trên bể mô phỏng (digital twin), không trên bể có cá.

## AI so với PID: chỗ mạnh và chỗ yếu

Với bài toán này, PI đã gần tối ưu. Phần AI đáng làm là phần PI không tự làm được: biết bể này phản ứng ra sao và dự đoán trước.

**Vì sao không để AI điều khiển quạt trực tiếp**

1. **Hệ thống đơn giản và chậm.** Nhiệt độ bể gần như là hệ bậc nhất có trễ, hằng số thời gian 1–4 giờ. Với loại hệ này, PI chỉnh đúng đã cho kết quả rất sát tối ưu. Mô phỏng tuần trước giữ được ±0,05 °C, mà DS18B20 chỉ đo được bước 0,0625 °C, nên AI gần như không còn chỗ để cải thiện độ chính xác.
2. **Dữ liệu ít.** Telemetry khoảng 1 mẫu mỗi phút, tức khoảng 1.440 mẫu mỗi ngày, và phần lớn là lúc nhiệt độ đứng yên. Một mạng nơ-ron học trực tiếp "nhiệt độ → duty" sẽ dễ học thuộc (overfit) các ngày đã thấy và đoán sai khi thời tiết khác.
3. **Học tăng cường cần thử sai.** RL học bằng cách thử những hành động tệ để biết chúng tệ. Trên bể thật, "thử sai" là làm nước nóng lạnh đột ngột, đúng điều cá chịu kém nhất.
4. **Phụ thuộc mạng.** Nếu AI chạy trên server điều khiển trực tiếp, mất Wi-Fi hoặc server tắt là mất điều khiển. PI trên ESP32 thì chạy được cả khi offline.
5. **Khó kiểm chứng.** Với PI, ta chứng minh được độ ổn định và giới hạn tốc độ thay đổi. Với mô hình hộp đen thì không. Đây là vấn đề khi thiết bị ảnh hưởng tới sinh vật sống.

**AI giúp được gì thật sự**

| Việc | PI một mình | Có thêm AI |
| --- | --- | --- |
| Chọn Kp, thời gian tích phân | Dùng mặc định chung cho mọi bể | Tính riêng cho từng bể từ mô hình đã học |
| Phản ứng với phòng nóng lên | Chỉ phản ứng khi nước đã nóng | Biết trước nhờ cảm biến phòng Jarvis và dự báo thời tiết, bật quạt sớm và nhẹ hơn |
| Báo không đạt mức đặt | Sau 1 giờ quạt chạy hết sức | Dự đoán trước được dựa trên nhiệt độ phòng và độ ẩm |
| Phát hiện hỏng hóc | Chỉ khi cảm biến báo lỗi | Thấy quạt chạy mà nước không nguội như mô hình dự đoán: quạt kẹt, sưởi hỏng, cảm biến lệch |

Nói gọn: AI làm "bộ não chiến lược" trên server, PI làm "phản xạ" trên chip. Đây cũng là cách các hệ thống công nghiệp hiện nay (HVAC thông minh, điều khiển quá trình) kết hợp ML với điều khiển kinh điển.

## Kiến trúc đề xuất

Ba tầng, mỗi tầng một việc: ESP32 điều khiển theo thời gian thực, Pi gom dữ liệu và phát firmware, server học mô hình theo lô.

&#91;embedded content: kiến trúc 3 tầng · ESP32, Pi, server\]

Dữ liệu đi sang phải, tham số và firmware đi sang trái. ESP32 luôn chặn tham số trong khoảng an toàn, nên khi server hỏng hoặc mất mạng, PI vẫn chạy với thông số đã lưu trong NVS.

## Các phương án AI

Phương án đề xuất là A: học mô hình xám (grey-box) rồi tự chỉnh PI. Phương án này cần ít dữ liệu nhất, an toàn nhất, và đánh giá được bằng số liệu rõ ràng.

| Phương án | AI học gì | Chạy ở đâu | Dữ liệu cần | Rủi ro cho cá | Độ khó |
| --- | --- | --- | --- | --- | --- |
| **A. Mô hình xám + tự chỉnh PI** (đề xuất) | Vài tham số vật lý của bể | Train trên server, PI trên ESP32 | 1–2 tuần | Thấp: chỉ gửi Kp, Ti, firmware chặn trong khoảng an toàn | Trung bình |
| B. MPC dùng mô hình đã học | Như A, thêm dự báo nhiệt độ phòng | MPC trên Pi, ESP32 tự quay về PI nếu mất lệnh | Như A + dữ liệu phòng | Thấp nếu có fallback | Khá khó |
| C. Phát hiện bất thường | Sai lệch giữa thực tế và mô hình | Server hoặc Pi | Dùng lại mô hình của A | Không: chỉ cảnh báo | Dễ khi đã có A |
| D. Mạng nơ-ron điều khiển trực tiếp | Ánh xạ nhiệt độ → duty | Server | Hàng tháng | Cao: sai khi gặp thời tiết lạ | Trung bình |
| E. Học tăng cường (RL) | Chính sách điều khiển | Chỉ trên digital twin | Không dùng bể thật | Cao nếu chạy trên bể thật | Khó |

**Mô hình xám của phương án A.** "Xám" nghĩa là cấu trúc lấy từ vật lý, còn tham số thì học từ dữ liệu:

```latex
\frac{dT}{dt} = \frac{T_{room} - T}{\tau} - k_{fan} \cdot g(u) \cdot (1 - RH) + q_{heater}
```

Trong đó T là nhiệt độ nước, u là duty quạt, RH là độ ẩm phòng (không khí khô thì bốc hơi mạnh hơn), g(u) là đường cong hiệu quả quạt, q\_heater là nhiệt của sưởi. Chỉ có 3–5 tham số (τ, k\_fan, hình dạng g, q\_heater) nên học được từ 1–2 tuần dữ liệu bằng bình phương tối thiểu hoặc tối ưu Bayes. Từ τ và k\_fan, Kp và Ti tính bằng quy tắc SIMC hoặc IMC. Phần "AI" nằm ở bước học tham số và dự báo, có thể mở rộng bằng Gaussian Process hoặc mạng nơ-ron nhỏ để học phần sai số mà vật lý không giải thích được (physics-informed ML).

Phương án E phù hợp nếu bạn muốn có phần nghiên cứu cho luận văn: train RL trên digital twin từ phương án A, rồi so với PI bằng cùng bộ tiêu chí.

## OTA trên ESP32

Nên dùng OTA kiểu "pull" qua HTTPS: board tự hỏi server có bản mới không, tải về, kiểm tra, rồi khởi động lại. Nếu bản mới không chạy được thì board tự quay về bản cũ.

**Cách OTA hoạt động trên ESP32.** Flash có hai phân vùng app là `ota_0` và `ota_1`. Board chạy từ một phân vùng và ghi bản mới vào phân vùng còn lại. Ghi xong, phân vùng `otadata` được đổi sang bản mới, rồi board khởi động lại. Nhờ vậy, mất điện giữa chừng cũng không làm hỏng bản đang chạy.

| Cách | Phù hợp | Nhận xét |
| --- | --- | --- |
| ArduinoOTA (đẩy từ PlatformIO trong LAN) | Lúc phát triển | Nhanh nhất để làm, nhưng phải cùng mạng LAN và cần mật khẩu riêng |
| **HTTPS pull từ server (esp\_https\_ota)** (đề xuất) | Dùng thật | Board tự hỏi phiên bản, có TLS, server có thể là Pi hoặc cloud |
| OTA của CoreIOT (ThingsBoard) | Khi firmware nói chuyện trực tiếp với CoreIOT | Có sẵn quản lý phiên bản theo device profile, nhưng hiện board đi qua bridge nên cần giai đoạn 2 của CoreIOT trước |

**Phân vùng flash.** NodeMCU có flash 4 MB, bố cục mặc định của Arduino-ESP32 có hai phân vùng app 1,3 MB. Firmware hiện khoảng 861 KB, tức 66 %, vẫn còn chỗ. Nếu sau này vượt 1,3 MB thì dùng bảng phân vùng `min_spiffs` (2 × 1,9 MB). YOLO UNO (ESP32-S3) có flash lớn hơn nên dư dả.

**Các bước an toàn cần có:**

1. **Không cập nhật khi đang làm việc quan trọng:** từ chối khi đang thay nước hoặc bơm đang chạy. Trước khi ghi flash, tắt bơm và để quạt ở mức an toàn.
2. **Kiểm tra bản tải về:** so phiên bản, SHA-256, và chữ ký số. Chữ ký do khóa riêng của bạn tạo (Secure Boot v2 là mức cao hơn, tùy chọn).
3. **Rollback tự động:** bật `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`. Bản mới chỉ được đánh dấu "tốt" sau khi tự kiểm tra: Wi-Fi, MQTT, đọc được cảm biến, PWM đặt đúng. Nếu chưa được đánh dấu mà board khởi động lại, bootloader tự chạy lại bản cũ.
4. **Báo cáo:** board gửi phiên bản đang chạy và trạng thái cập nhật lên MQTT, bridge chuyển lên CoreIOT để dashboard hiển thị.
5. **Lệnh cập nhật chỉ đến từ người có quyền:** ACL Mosquitto chỉ cho một user được ghi topic `set/ota`, không để Home Assistant hay Jarvis kích hoạt.

## Kế hoạch theo giai đoạn

Năm giai đoạn, mỗi giai đoạn có điều kiện hoàn thành rõ ràng trước khi sang giai đoạn sau. Giai đoạn 0 và 1 có ích ngay cả khi không làm AI.

1. **Giai đoạn 0: ổn định và thu dữ liệu** (khoảng 1–2 tuần)
   - Commit code hiện tại (loại `docker-compose.yml` có token), nạp chế độ "Giữ nhiệt độ" vào NodeMCU.
   - Ghi dữ liệu mỗi phút: nhiệt độ nước, duty quạt, nhiệt độ và độ ẩm phòng (Jarvis), trạng thái quạt, trạng thái sưởi nếu đo được. Dữ liệu đã có trên CoreIOT, lấy ra qua REST API, hoặc ghi thêm vào SQLite trên Pi.
   - Chạy 2–3 bài thử bước (step test): quạt 0 % → 50 % → 100 %, mỗi mức 2–3 giờ. Dữ liệu này dạy mô hình nhiều hơn cả tuần nhiệt độ đứng yên.
   - Xong khi: có ít nhất 7 ngày dữ liệu liên tục và các bài thử bước.
2. **Giai đoạn 1: OTA** (khoảng 1 tuần)
   - HTTPS pull từ một server nhỏ trên Pi, có kiểm tra SHA-256 và chữ ký, rollback tự động, báo phiên bản lên CoreIOT.
   - Xong khi: cập nhật thành công 5 lần liên tiếp, và cố ý nạp một bản lỗi thì board tự quay về bản cũ.
3. **Giai đoạn 2: học mô hình bể (digital twin)** (khoảng 1–2 tuần)
   - Python trên server: fit mô hình xám ở mục trên bằng scipy, chia dữ liệu theo ngày để train và kiểm tra.
   - Thay mô hình mô phỏng cố định trong test firmware bằng digital twin vừa học.
   - Xong khi: dự đoán trước 1 giờ trên ngày chưa thấy có sai số RMSE dưới 0,2 °C.
4. **Giai đoạn 3: tự chỉnh PI** (khoảng 1 tuần)
   - Tính Kp, Ti, k\_outer và duty tối thiểu từ mô hình, kiểm tra trên digital twin, rồi gửi xuống board qua `setSettings`. Firmware chặn mọi giá trị trong khoảng an toàn.
   - So sánh A/B: vài ngày thông số mặc định, vài ngày thông số đã chỉnh, theo các tiêu chí dưới đây.
   - Xong khi: thông số đã chỉnh tốt hơn hoặc bằng mặc định ở mọi tiêu chí.
5. **Giai đoạn 4 (tùy chọn): MPC, phát hiện bất thường, hoặc RL trên digital twin**
   - Chọn một hướng theo mục tiêu của bạn. Phát hiện bất thường dễ nhất và có ích thực tế nhất. MPC và RL phù hợp cho phần nghiên cứu.

**Tiêu chí đánh giá**, dùng chung cho mọi phương án, để so sánh công bằng:

| Tiêu chí | Đo bằng | Mục tiêu |
| --- | --- | --- |
| Độ lệch nhiệt độ | IAE: tích phân trị tuyệt đối sai số mỗi ngày (°C·giờ) | Càng nhỏ càng tốt |
| Lệch lớn nhất | max \|T − T\_đặt\| sau khi đã ổn định | Dưới 0,3 °C |
| Tốc độ nguội | max \|dT/dt\| trên cửa sổ 15 phút | Không vượt mức người dùng chọn |
| Bật tắt quạt | Số lần bật mỗi ngày | Tối đa 1 lần mỗi giờ |
| Năng lượng | Tổng duty × giờ mỗi ngày | Càng nhỏ càng tốt |

## Rủi ro và an toàn

Nguyên tắc chung: mọi thứ đến từ server chỉ là "gợi ý". ESP32 luôn có quyền từ chối và tự chạy một mình.

| Rủi ro | Cách chặn |
| --- | --- |
| Mô hình học sai, gửi thông số xấu | Firmware chặn Kp, Ti, duty trong khoảng an toàn; giới hạn 2 %/phút và tốc độ nguội vẫn chạy trên chip |
| Mất mạng hoặc server tắt | ESP32 giữ thông số cuối đã lưu NVS và tự chạy PI; MPC (nếu có) hết lệnh sau vài phút thì quay về PI |
| Bản OTA lỗi | Rollback tự động sau khi tự kiểm tra thất bại; bơm tắt trong lúc cập nhật |
| Người lạ đẩy firmware | Chữ ký số, HTTPS, ACL riêng cho topic OTA |
| Dữ liệu bẩn (cảm biến rớt, Wi-Fi mất) | Lọc các đoạn thiếu hoặc nhảy bất thường trước khi train |
| Token CoreIOT bị lộ | Token đã lộ trong chat trước đây nên nên tạo lại; server train dùng tài khoản chỉ đọc |

**Câu hỏi cần chốt trước khi viết code**

- Mục tiêu chính là gì: đề tài học phần (cần phần AI để trình bày), hay sản phẩm dùng lâu dài?
- Server train đặt ở đâu: Pi (đủ cho mô hình xám), laptop, hay cloud?
- Có hạn nộp bài không? Nếu có, có thể làm giai đoạn 0–3 và phát hiện bất thường, bỏ MPC và RL.
- Sưởi có đo được trạng thái bật/tắt không (ví dụ qua ổ cắm thông minh)? Có thì mô hình chính xác hơn nhiều.
