# Hình 3.3. Kiến trúc khối AquaNode (ESP32 NodeMCU-32S, firmware 1.4.6) và các dịch vụ trên hub.
# Chân GPIO theo include/board_pins.h (env nodemcu32); bản YOLO UNO xem Bảng 3.1.
from _ve import *

f, ax = canvas(160, 78)
zone(ax, 2, 14, 77, 50, 'BỂ CÁ · AquaNode · ESP32 NodeMCU-32S')
zone(ax, 83, 14, 75, 50, 'HUB · Raspberry Pi · 192.168.1.7')

box(ax, 100, 2, 30, 8, 'Người dùng', ['trình duyệt · điện thoại'], fc=F_GREY, size=9)
box(ax, 5, 22, 24, 17, 'Cảm biến', ['DS18B20 · GPIO4 (1-Wire)', 'HY-SRF05 · GPIO18/19', 'Đầu dò tràn · GPIO34 (ADC1)'],
    fc=F_GREY, size=9)
box(ax, 36, 20, 40, 21, 'AquaNode (firmware 1.4.6)', ['khoá an toàn · máy trạng thái thay nước',
                                                     'quạt giữ nhiệt độ đặt (PI tầng)', 'web :80 · AP + captive portal',
                                                     'NVS cấu hình · OTA có chữ ký, tự quay về'],
    ec=ORG, fc=F_ORG, size=9)
box(ax, 36, 48, 40, 13, '3× D4184 + lọc LC (300 µH, 220 µF)', ['bơm vào GPIO25 · bơm ra GPIO26',
                                                              'quạt 12 V GPIO27'], fc=F_GREY, size=9, tsize=10.5)
ax.text(5, 51, 'Khoá an toàn chạy ngay trên ESP32:\nvẫn đúng khi mất Wi-Fi hoặc hub.', fontsize=9.5, color=INK,
        style='italic', va='center', linespacing=1.5)

box(ax, 86, 22, 26, 12, 'Mosquitto', ['TCP :1883 · user + ACL', 'LWT online / offline'], size=9)
box(ax, 120, 20, 35, 15, 'aquarium-web', ['Flask :8080 · Docker', 'lịch đèn · thay nước · cài đặt',
                                          'Dữ liệu và AI · Nạp firmware'], size=9)
box(ax, 86, 44, 26, 14, 'coreiot-bridge', ['Gateway API · RPC', 'OTA HTTPS :8443'], ec=TEAL, fc=F_TEAL, size=9)
box(ax, 120, 44, 35, 14, 'Home Assistant', [':8123 · MQTT Discovery', 'Tuya · automation cảnh báo'], size=9)
box(ax, 86, 68, 26, 8, 'CoreIOT', ['dashboard · alarm · OTA'], ec=TEAL, fc=F_TEAL, size=9)
box(ax, 120, 68, 35, 8, 'Ổ cắm Tuya', ['lọc · đèn · sưởi · sủi CO2'], fc=F_GREY, size=9)

path(ax, [(29, 30.5), (36, 30.5)]); label(ax, 32.5, 29, 'đọc', size=8.5)
path(ax, [(56, 41), (56, 48)]); label(ax, 57, 44.5, 'PWM 20 kHz', ha='left', size=8.5)
path(ax, [(76, 28), (86, 28)], both=True); label(ax, 81, 26.5, 'state / set', size=8.5)
path(ax, [(112, 28), (120, 28)], both=True)
path(ax, [(99, 34), (99, 44)], both=True)
path(ax, [(112, 31.5), (116, 31.5), (116, 50), (120, 50)], both=True)
path(ax, [(99, 58), (99, 68)], color=TEAL, both=True); label(ax, 100, 63, 'MQTT v1/gateway/*', color=TEAL, ha='left', size=8.5)
path(ax, [(137.5, 58), (137.5, 68)]); label(ax, 138.5, 63, 'bật / tắt', ha='left', size=8.5)
path(ax, [(100, 6), (56, 6), (56, 20)], color=GREY, dashed=True); label(ax, 74, 4.6, 'HTTP :80 · AP lần đầu', size=8.5)
path(ax, [(130, 6), (137.5, 6), (137.5, 20)], color=GREY, dashed=True); label(ax, 145, 4.6, 'HTTP :8080', size=8.5)
save(f, 'hinh-3-3-khoi-aquanode.png')
