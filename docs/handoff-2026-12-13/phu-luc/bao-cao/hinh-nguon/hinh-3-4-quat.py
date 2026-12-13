# Hình 3.4. Điều khiển quạt: (a) PI tầng giữ nhiệt độ đặt (chế độ Tự động, đang dùng);
# (b) đường cong theo nhiệt độ có trễ 0,3 °C (chỉ dùng khi đang OTA). Thông số lấy từ include/fan_control.h,
# include/control_logic.h, src/app_config.cpp (firmware 1.4.6).
from _ve import *
from matplotlib.patches import Circle

f, ax = canvas(108, 112)


def summer(x, y):
    ax.add_patch(Circle((x, y), 1.8, fc='white', ec=INK, lw=1.6))
    ax.text(x, y, 'Σ', fontsize=11, color=INK, ha='center', va='center')


ax.text(2, 4, '(a) Chế độ Tự động: giữ nhiệt độ đặt bằng điều khiển tầng PI (đang dùng)', fontsize=12, weight='bold',
        color=INK, va='center')
ax.text(2, 22, 'T đặt\n(sp)', fontsize=10, color=INK, va='center', ha='left', weight='bold')
summer(14, 22)
box(ax, 19, 14, 22, 16, 'Vòng ngoài', ['c* = k_outer·(T̄ − sp)', 'k_outer = 3, vùng chết 0,1 °C',
                                       'giới hạn ±2 × tốc độ chọn'], ec=TEAL, fc=F_TEAL, size=9)
summer(46, 22)
box(ax, 51, 14, 21, 16, 'Vòng trong PI', ['Kp = 20 %/(°C/h)', 'Ti = 300 s', 'chống bão hoà tích phân'],
    ec=TEAL, fc=F_TEAL, size=9)
box(ax, 77, 12, 26, 20, 'Giới hạn và trạng thái', ['duty 35…100 %, slew 2 %/phút', 'OFF → KICK 100 % 1,5 s → RUN',
                                                  'trễ ±0,2 °C · nghỉ ≥ 10 phút', 'tắt sau 10 phút không cần làm mát'],
    ec=ORG, fc=F_ORG, size=9)
box(ax, 77, 38, 26, 9, 'Quạt 12 V + bể cá', ['D4184, PWM 20 kHz + lọc LC'], fc=F_GREY, size=9)
box(ax, 51, 38, 21, 9, 'Lọc EMA 60 s', ['nhiệt độ DS18B20 mỗi 2 s'], size=9)
box(ax, 51, 50, 21, 9, 'Hồi quy 20 phút', ['tốc độ hạ nhiệt đo c (°C/h)'], size=9)

path(ax, [(8, 22), (12.2, 22)]); ax.text(11.5, 20, '−', fontsize=12, color=INK, ha='center', va='center')
path(ax, [(15.8, 22), (19, 22)])
path(ax, [(41, 22), (44.2, 22)]); label(ax, 42.6, 20.4, 'c*', size=9.5)
path(ax, [(47.8, 22), (51, 22)])
path(ax, [(72, 22), (77, 22)]); label(ax, 74.5, 20.4, 'duty', size=8.5)
path(ax, [(90, 32), (90, 38)]); label(ax, 91, 35, 'PWM', ha='left', size=8.5)
path(ax, [(77, 42.5), (72, 42.5)]); label(ax, 74.5, 41, 'T', size=9.5)
path(ax, [(51, 42.5), (14, 42.5), (14, 23.8)]); label(ax, 30, 41, 'T̄ (nhiệt độ đã lọc)', size=9)
ax.text(15.6, 25.5, '+', fontsize=12, color=INK, ha='center', va='center')
path(ax, [(61.5, 47), (61.5, 50)])
path(ax, [(51, 54.5), (46, 54.5), (46, 23.8)]); label(ax, 48.5, 53, 'c', size=9.5)
ax.text(47.6, 25.5, '−', fontsize=12, color=INK, ha='center', va='center')
ax.text(44.4, 20, '+', fontsize=12, color=INK, ha='center', va='center')
ax.text(2, 64, 'Mất cảm biến nhiệt độ: duty tăng dần lên 100 % (5 %/phút). Trạng thái báo qua fan_status:',
        fontsize=9.5, color=INK, va='center')
ax.text(2, 67, 'approaching · holding · cannot_reach · sensor_fail · idle.', fontsize=9.5, color=INK, va='center')

ax.plot([2, 106], [71, 71], color='#cfd8dc', lw=1)
ax.text(2, 75, '(b) Đường cong theo nhiệt độ: chỉ dùng khi đang OTA', fontsize=12, weight='bold', color=INK,
        va='center')
g = f.add_axes([0.1, 0.06, 0.86, 0.24])
g.plot([24, 27, 27, 30, 32], [0, 0, 35, 100, 100], color=ORG, lw=2.2, label='nước đang nóng lên')
g.plot([26.7, 26.7, 27], [0, 35, 35], color=INK, lw=1.4, ls=(0, (4, 2.5)), label='quạt đang chạy, nước nguội đi')
g.axvspan(26.7, 27, color='#e0e0e0', label='vùng trễ 0,3 °C')
g.plot([27, 30], [35, 100], 'o', color=ORG, ms=5)
g.annotate('27 °C · 35 %', (27, 35), (27.3, 28), fontsize=9, color=INK)
g.annotate('30 °C · 100 %', (30, 100), (30.2, 90), fontsize=9, color=INK)
g.text(24.2, 80, 'Mất cảm biến > 10 s:\nquạt 100 %', fontsize=9, color=INK, style='italic')
g.set_xlim(24, 32); g.set_ylim(-3, 105)
g.set_xlabel('Nhiệt độ nước (°C)', fontsize=10, color=INK); g.set_ylabel('Duty quạt (%)', fontsize=10, color=INK)
g.tick_params(labelsize=9, colors=INK)
g.grid(alpha=0.3)
for s in ('top', 'right'):
    g.spines[s].set_visible(False)
g.legend(fontsize=8.5, loc='center right', frameon=False)
save(f, 'hinh-3-4-dieu-khien-quat.png')
