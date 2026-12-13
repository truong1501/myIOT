# Hình 2.2. Sơ đồ phân rã chức năng (F01–F14, bảy nhóm; bản 13/12/2026).
from _ve import *
import textwrap

groups = [
    ('1. Thu thập dữ liệu', [
        ('F01', 'Nhiệt độ nước DS18B20 (2 s)'), ('F01', 'Khoảng cách mặt nước HY-SRF05 (500 ms, trung vị 5 mẫu)'),
        ('F01', 'Đầu dò tràn ADC (1 s, trung bình 16 mẫu)'), ('F11', 'Nhiệt độ, độ ẩm phòng DHT22 (60 s)')]),
    ('2. Xử lý và điều khiển tại biên', [
        ('F02', 'Khoá an toàn: tràn → ngắt bơm vào'), ('F02', 'Mất nhiệt độ > 10 s → quạt 100 %'),
        ('F03', 'Quạt giữ nhiệt độ đặt (PI tầng, trễ ±0,2 °C)'), ('F04', 'Máy trạng thái thay nước'),
        ('F02', 'Bơm tay tự tắt sau 30 s, mỗi pha ≤ 600 s')]),
    ('3. Truyền thông', [
        ('', 'MQTT nội bộ: state / settings / status (LWT) / set'), ('F07', 'Gateway API CoreIOT: telemetry, attributes'),
        ('F07', 'RPC → set/<name>, chờ cmd.seq'), ('F10', 'WebSocket PCM16 24 kHz')]),
    ('4. Lưu trữ và hiển thị', [
        ('F05', 'Web trên thiết bị :80 + AP'), ('F06', 'aquarium-web :8080 (Dữ liệu và AI)'),
        ('F08', 'Time-series + dashboard CoreIOT'), ('', 'Cấu hình bể lưu NVS (nguồn sự thật duy nhất)')]),
    ('5. Điều khiển từ xa và cảnh báo', [
        ('F06', 'Bơm, quạt, thay nước từ web / HA'), ('F08', 'Widget RPC trên dashboard'),
        ('F14', 'Ổ cắm Tuya: lọc, đèn, sưởi, CO2'), ('F09', '6 alarm + chuông, RuleChain AquaNode safety'),
        ('F09', 'Automation HA cảnh báo dự phòng')]),
    ('6. Tương tác giọng nói', [
        ('F10', 'Hỏi đáp tiếng Việt (Gemini Live)'), ('F10', 'Điều khiển thiết bị trong allowlist'),
        ('F10', 'Màn hình hồ cá, báo thức, ghi chú')]),
    ('7. Cập nhật và AI', [
        ('F12', 'OTA từ CoreIOT: chữ ký ECDSA, lỗi thì quay về bản cũ'), ('F12', 'Nạp firmware từ web Pi (OTA nội bộ)'),
        ('F13', 'Dự đoán nhiệt độ 30/60 phút trên Pi (aqua-ai)'), ('F13', 'TinyML trên ESP32-S3 (so sánh)')]),
]

W, cw, gap = 200, 26.5, 1.6
f, ax = canvas(W, 74)
ax.add_patch(FancyBboxPatch((45, 3), 110, 8, boxstyle='round,pad=0,rounding_size=1.2', fc=TEAL, ec='none'))
ax.text(100, 7, 'Hệ thống myIOT · Giám sát và điều khiển hồ cá thông minh', fontsize=15, weight='bold', color='white',
        ha='center', va='center')
x0 = (W - len(groups) * cw - (len(groups) - 1) * gap) / 2
cx = [x0 + i * (cw + gap) + cw / 2 for i in range(len(groups))]
ax.plot([100, 100], [11, 14.5], color=INK, lw=1.8)
ax.plot([cx[0], cx[-1]], [14.5, 14.5], color=INK, lw=1.8)
for (title, items), c in zip(groups, cx):
    x = c - cw / 2
    ax.plot([c, c], [14.5, 18], color=INK, lw=1.8)
    ax.add_patch(FancyBboxPatch((x, 18), cw, 8, boxstyle='round,pad=0,rounding_size=0.8', fc=F_TEAL, ec=TEAL, lw=1.8))
    ax.text(c, 22, '\n'.join(textwrap.wrap(title, 20)), fontsize=11, weight='bold', color=INK, ha='center', va='center',
            linespacing=1.2)
    y = 28.5
    for code, text in items:
        first = textwrap.wrap(text, 21 if code else 28)[0]  # first line sits right of the code badge
        body = [first] + textwrap.wrap(text[len(first):].strip(), 28)
        h = 2.0 + 2.3 * len(body)
        ax.add_patch(FancyBboxPatch((x + 2, y), cw - 2, h, boxstyle='round,pad=0,rounding_size=0.6', fc='white',
                                    ec='#b0bec5', lw=1.2))
        if code:
            ax.add_patch(FancyBboxPatch((x + 2.8, y + 1.0), 4.4, 2.2, boxstyle='round,pad=0,rounding_size=0.3',
                                        fc=ORG, ec='none'))
            ax.text(x + 5.0, y + 2.1, code, fontsize=8.5, weight='bold', color='white', ha='center', va='center')
        for k, line in enumerate(body):
            ax.text(x + (8.0 if code and k == 0 else 2.9), y + 2.2 + 2.3 * k, line, fontsize=9, color=INK, va='center')
        y += h + 1.4
    ax.plot([x + 0.7, x + 0.7], [27.5, y - 1.4], color='#b0bec5', lw=2.2)
save(f, 'hinh-2-2-phan-ra.png')
