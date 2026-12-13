# Hình 2.1. Sơ đồ kiến trúc tổng thể hệ thống myIOT (bản 13/12/2026: firmware 1.4.6, NodeMCU-32S, aqua-ai, OTA).
from _ve import *

f, ax = canvas(160, 94)
zone(ax, 2, 15, 39, 70, 'LỚP THIẾT BỊ (EDGE) · Wi-Fi LAN')
zone(ax, 44, 15, 64, 70, 'IoT GATEWAY CỤC BỘ · Raspberry Pi 4 · Docker')
zone(ax, 111, 15, 47, 70, 'ĐÁM MÂY (INTERNET)')

box(ax, 62, 2, 32, 9, 'Người dùng', ['trình duyệt · điện thoại · giọng nói'], fc=F_GREY)

box(ax, 4.5, 20, 34, 36, 'AquaNode', [
    'ESP32 NodeMCU-32S (đang dùng)', 'YOLO UNO ESP32-S3: bản TinyML (T04)', 'DS18B20 · HY-SRF05 · đầu dò tràn (ADC)',
    '3× D4184 PWM 20 kHz + lọc LC', 'Khoá an toàn · thay nước tự động', 'Quạt giữ nhiệt độ đặt (PI tầng)',
    'Web :80 · AP + captive portal · NVS', 'OTA có chữ ký, lỗi thì quay về bản cũ', 'Chạy độc lập khi mất hub'],
    ec=ORG, fc=F_ORG, tag='T07', tagc=ORG, italic_last=True)
box(ax, 4.5, 61, 34, 21, 'Jarvis device', [
    'ESP32-S3 N16R8 · FreeRTOS', 'Mic INMP441 + loa I2S (PCM16 24 kHz)', 'LCD ILI9341 cảm ứng · nút · PIR',
    'DHT22 → nhiệt độ, độ ẩm phòng'], tag='N01·N02', tagc=INK)

box(ax, 47, 20, 26, 12, 'Mosquitto 2.0', ['MQTT :1883 · user + ACL', 'retained state · LWT'])
box(ax, 79, 20, 26, 19, 'coreiot-bridge', [
    'ThingsBoard Gateway API · RPC', 'gộp, giới hạn tần suất gửi', 'OTA: tải gói, phát HTTPS :8443',
    'ổ cắm HA → CoreIOT, 4 phút/lần'], ec=TEAL, fc=F_TEAL, tag='T08·T15', tagc=TEAL, size=9)
box(ax, 47, 38, 26, 15, 'aquarium-web', [
    'Flask :8080 · Basic auth', 'giám sát · điều khiển · lịch đèn', 'Dữ liệu và AI · Nạp firmware'],
    tag='T10', tagc=INK, size=9)
box(ax, 79, 43, 26, 10, 'Home Assistant', [':8123 · MQTT Discovery', 'ổ cắm Tuya · automation cảnh báo'], size=9)
box(ax, 79, 56, 26, 14.5, 'aqua-ai', [
    'mô hình xám τ, k_fan (học mỗi 6 giờ)', 'dự đoán 30/60 phút · bất thường', 'trang tải dữ liệu :8090 (LAN)'],
    ec=TEAL, fc=F_TEAL, tag='T09', tagc=TEAL, size=8.5)
box(ax, 47, 58, 26, 8, None, ['Watchdog cron */2 phút:', 'tự khởi động lại container dừng'], fc=F_GREY, size=9)
box(ax, 47, 72.5, 58, 11.5, 'jarvis-gateway', [
    'Python asyncio · WebSocket :8765 (Bearer token) · /panel',
    '~20 công cụ: điều khiển HA, thời tiết, ghi chú, báo thức · hồ sơ người dùng'],
    ec=ORG, fc=F_ORG, tag='N01·N02', tagc=ORG, size=9)

box(ax, 115, 20, 41, 44, 'CoreIOT (ThingsBoard)', ['app.coreiot.io'], ec=TEAL, fc=F_TEAL, lw=2)
ax.texts[-2].set_position((135.5, 24)); ax.texts[-1].set_position((135.5, 27))
box(ax, 118, 30, 35, 5, None, ['Gateway device "myIOT" (Is gateway)'])
box(ax, 118, 37, 17, 7, None, ['AquaNode', 'tank_01'], size=9)
box(ax, 136, 37, 17, 7, None, ['Jarvis room', 'tank_01'], size=9)
box(ax, 118, 46, 35, 7, None, ['Dashboard (T11) · OTA updates (T14)', 'kho gói firmware đã ký'], size=9)
box(ax, 118, 55, 35, 7, None, ['6 alarm + chuông thông báo (T13)', 'RuleChain "AquaNode safety" (T12)'], size=9)
box(ax, 115, 71, 41, 12, 'Mô hình giọng nói realtime', [
    'Gemini Live (mặc định) · OpenAI Realtime', 'LLM + công cụ (function calling)'], fc=F_GREY)

# MQTT nội bộ
path(ax, [(38.5, 26), (47, 26)], both=True); label(ax, 42.7, 24.5, 'MQTT', size=9)
path(ax, [(38.5, 66), (42.5, 66), (42.5, 30), (47, 30)], both=True, dashed=True)
ax.text(41.6, 50, 'MQTT', fontsize=9, weight='bold', color=INK, rotation=90, ha='center', va='center')
path(ax, [(73, 24), (79, 24)], both=True)
path(ax, [(60, 32), (60, 38)], both=True)
path(ax, [(73, 29), (76, 29), (76, 46), (79, 46)], both=True)
path(ax, [(92, 39), (92, 43)], both=True); label(ax, 93, 41, 'REST', ha='left', size=8.5)
path(ax, [(92, 53), (92, 56)]); label(ax, 93, 54.5, 'đọc lịch sử', ha='left', size=8.5)
path(ax, [(77.5, 72.5), (77.5, 50), (79, 50)]); label(ax, 76.8, 70.5, 'REST', ha='right', size=8.5)
# Đồng bộ CoreIOT
path(ax, [(105, 32.5), (118, 32.5)], color=TEAL, both=True)
label(ax, 111.3, 30.8, 'v1/gateway/*', color=TEAL, size=8.5); label(ax, 111.3, 34.3, 'telemetry ↑ RPC ↓', color=TEAL, size=8)
path(ax, [(105, 63.5), (110.5, 63.5), (110.5, 40.5), (118, 40.5)], color=TEAL)
ax.text(112.3, 52, 'HTTPS: dự đoán', fontsize=8.5, weight='bold', color=TEAL, rotation=90, ha='center', va='center')
# Giọng nói
path(ax, [(38.5, 78), (47, 78)], color=ORG, both=True); label(ax, 42.7, 76.5, 'WS', color=ORG, size=9)
path(ax, [(105, 78), (115, 78)], color=ORG, both=True); label(ax, 110, 76.5, 'WSS', color=ORG, size=9)
# Người dùng
path(ax, [(62, 5), (36, 5), (36, 20)], color=GREY, dashed=True); label(ax, 48, 3.6, 'HTTP :80 (LAN)', size=9)
path(ax, [(68, 11), (68, 13.5), (45.3, 13.5), (45.3, 45), (47, 45)], color=GREY, dashed=True)
label(ax, 56, 12.2, 'HTTP :8080', size=9)
path(ax, [(94, 5), (135.5, 5), (135.5, 20)], color=TEAL, lw=2); label(ax, 115, 3.6, 'Dashboard CoreIOT (HTTPS)', color=TEAL, size=9)

y = 90
legend_line(ax, 2, y, INK, 'MQTT nội bộ / REST')
legend_line(ax, 30, y, TEAL, 'Đồng bộ CoreIOT (Gateway API, RPC, OTA)')
legend_line(ax, 75, y, ORG, 'Luồng giọng nói (WebSocket PCM)')
legend_line(ax, 110, y, GREY, 'Truy cập web cục bộ', dashed=True)
ax.add_patch(FancyBboxPatch((136, y - 1.2), 4, 2.4, boxstyle='round,pad=0,rounding_size=0.3', fc=ORG, ec='none'))
ax.text(141, y, 'Mã yếu tố công nghệ', fontsize=10, color=INK, va='center')
save(f, 'hinh-2-1-kien-truc.png')
