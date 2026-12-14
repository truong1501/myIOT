# Hình 3.17. Trình tự cập nhật firmware OTA (fw = firmware) qua CoreIOT hoặc web Pi, gateway và AquaNode (YOLO UNO hoặc NodeMCU).
from _ve import *

f, ax = canvas(160, 92)
who = [('CoreIOT', '(OTA updates)', 14), ('aquarium-web', '(Pi :8080, Nạp firmware)', 45),
       ('coreiot-bridge', '(Raspberry Pi)', 77), ('Mosquitto', '(Pi, LAN)', 107), ('AquaNode', '(YOLO UNO / NodeMCU)', 140)]
X = {}
for name, sub, x in who:
    X[name] = x
    ax.add_patch(FancyBboxPatch((x - 13, 3), 26, 8.5, boxstyle='round,pad=0,rounding_size=0.6', fc=TEAL, ec='#05656f',
                                lw=1.4))
    ax.text(x, 6, name, fontsize=14, weight='bold', color='white', ha='center', va='center')
    ax.text(x, 9.2, sub, fontsize=11, weight='bold', color='white', ha='center', va='center')
    ax.plot([x, x], [11.5, 80], color='#80b3b8', lw=1.3, ls=(0, (4, 3)), zorder=0.5)


def msg(y, a, b, text, color=INK, via=None, dashed=False):
    xa, xb = X[a], X[b]
    s = 1 if xb > xa else -1
    if via:
        xv = X[via]
        path(ax, [(xa + s * 0.6, y), (xv - s * 0.6, y)], color=color, dashed=dashed)
        path(ax, [(xv + s * 0.6, y), (xb - s * 0.6, y)], color=color, dashed=dashed)
    else:
        path(ax, [(xa + s * 0.6, y), (xb - s * 0.6, y)], color=color, dashed=dashed)
    ax.text((xa + xb) / 2, y - 1.9, text, fontsize=13, color=color, ha='center', va='center',
            bbox=dict(boxstyle='square,pad=0.1', fc='white', ec='none'))


msg(19, 'CoreIOT', 'coreiot-bridge', '1. Gán gói: CoreIOT báo fw_title, fw_version, fw_checksum')
ax.text(45.5, 22.2, 'bridge còn tự hỏi lại gói đang gán mỗi 60 s (phòng khi CoreIOT không báo)', fontsize=11.5,
        color=GREY, ha='center', va='center', style='italic', bbox=dict(boxstyle='square,pad=0.1', fc='white', ec='none'))
msg(27, 'coreiot-bridge', 'CoreIOT', '2. Tải gói bằng token, kiểm SHA-256 · DOWNLOADING → DOWNLOADED')
msg(35, 'aquarium-web', 'coreiot-bridge', "1'. Hoặc nạp từ web Pi: kéo thả .signed.bin, kiểm chữ ký",
    color=ORG, dashed=True)
msg(44, 'coreiot-bridge', 'AquaNode', '3. set/ota {url https://Pi:8443, version, sha256}', via='Mosquitto')
ax.text(123.5, 46.3, 'bơm đang chạy / đang thay nước: bridge chờ, node cũng từ chối', fontsize=11.5, color=GREY, ha='center',
        va='center', style='italic', bbox=dict(boxstyle='square,pad=0.1', fc='white', ec='none'))
msg(54, 'AquaNode', 'coreiot-bridge', '4. Tải firmware qua HTTPS (CA riêng, chỉ trong LAN)')
msg(63, 'AquaNode', 'coreiot-bridge', '5. Tiến độ nodes/<id>/ota: VERIFIED, UPDATING, bản mới chạy', via='Mosquitto')
msg(72, 'coreiot-bridge', 'CoreIOT', '6. fw_state UPDATED (hoặc FAILED) · fw_error · current_fw_version')
box(ax, 117, 65.5, 42, 15, None, ['Kiểm SHA-256 + chữ ký ECDSA P-256', '→ khởi động lại bản mới',
                                  'Tự kiểm tra Wi-Fi, MQTT, cảm biến ≤ 120 s;', 'lỗi hoặc treo → quay về bản cũ'],
    ec='#b26b00', fc='#fff5e0', size=12.5, gap=3.2)
ax.text(2, 85, 'fw = firmware (phần mềm nhúng chạy trên ESP32).', fontsize=12.5, color=INK, va='center')
ax.text(2, 89, 'fw_state = trạng thái cập nhật firmware báo lên CoreIOT: DOWNLOADING → DOWNLOADED → VERIFIED → UPDATING → '
        'UPDATED, lỗi thì FAILED.', fontsize=12.5, color=INK, va='center')
save(f, 'hinh-3-17-trinh-tu-ota.png')
