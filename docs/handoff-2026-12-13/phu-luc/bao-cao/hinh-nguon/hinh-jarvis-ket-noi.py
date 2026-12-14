# Sơ đồ kết nối thiết bị Jarvis: ESP32-S3 DevKitC N16R8 với mic INMP441, ampli I2S MAX98357 + loa 4 Ω 3 W,
# màn hình 3,2" ILI9341 + cảm ứng điện trở (XPT2046), nút, DHT22, PIR HC-SR501.
# Chân GPIO theo modules/jarvis-device/firmware/src/main.cpp (MIC_*, AMP_*, LCD_*, TOUCH_*, BUTTON, DHT_DATA, PIR_OUT).
from _ve import *

MIC, AMP, LCD, TOUCH, IO, PWR = '#1e6fd9', '#8e44ad', TEAL, ORG, '#2e7d32', '#c62828'
f, ax = canvas(172, 124)


def wire(y, x0, x1, name, gpio, color):
    ax.plot([x0, x1], [y, y], color=color, lw=1.8, solid_capstyle='butt')
    for x in (x0, x1):
        ax.plot(x, y, 'o', ms=3.2, color=color)
    label(ax, (x0 + x1) / 2, y - 1.5, f'{name} · GPIO{gpio}', color=color, size=9.5, bg='white')


def module(x, y, w, h, title, lines, color, fill):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0,rounding_size=0.8', fc=fill, ec=color, lw=1.8))
    ax.text(x + w / 2, y + 3.4, title, fontsize=12, weight='bold', color=INK, ha='center', va='center')
    for i, s in enumerate(lines):
        ax.text(x + w / 2, y + 7.6 + i * 3.6, s, fontsize=9.5, color=INK, ha='center', va='center')


# ESP32-S3 in the middle
ax.add_patch(FancyBboxPatch((66, 8), 38, 86, boxstyle='round,pad=0,rounding_size=1', fc='#263238', ec='#11181c', lw=2))
ax.text(85, 46, 'ESP32-S3\nDevKitC N16R8', fontsize=15, weight='bold', color='white', ha='center', va='center',
        linespacing=1.4)
ax.text(85, 56, '16 MB flash · 8 MB PSRAM\nWi-Fi · 2 bộ I2S · 2 bộ SPI', fontsize=9.5, color='#cfd8dc', ha='center',
        va='center', linespacing=1.5)
ax.text(85, 88, 'nguồn qua cổng USB 5 V', fontsize=9.5, color='#cfd8dc', ha='center', va='center')

# left: mic, amplifier, speaker
module(4, 8, 32, 26, 'Mic INMP441', ['I2S, số hoá sẵn', 'VDD 3,3 V · GND', 'L/R nối GND (kênh trái)'], MIC, '#e8f0fc')
for y, n, g in ((14, 'WS', 4), (20, 'SCK', 5), (26, 'SD', 6)):
    wire(y, 36, 66, n, g, MIC)
module(4, 42, 32, 26, 'Ampli I2S MAX98357', ['nhận âm thanh số,', 'đẩy ra loa', 'VIN 5 V · GND'], AMP, '#f4ecf8')
for y, n, g in ((48, 'DIN', 7), (54, 'BCLK', 15), (60, 'LRC', 16)):
    wire(y, 36, 66, n, g, AMP)
module(4, 80, 32, 14, 'Loa 4 Ω 3 W', ['35 × 25 mm'], AMP, '#f4ecf8')
for x, s in ((14, '+'), (26, '−')):
    ax.plot([x, x], [68, 80], color=AMP, lw=1.8)
    label(ax, x + 2, 74, s, color=AMP, size=11)

# right: display + touch
ax.add_patch(FancyBboxPatch((134, 8), 34, 86, boxstyle='round,pad=0,rounding_size=0.8', fc='#e8f4f6', ec=LCD, lw=1.8))
ax.plot([134, 168], [50, 50], color='#b0bec5', lw=1, ls=(0, (3, 2)))
ax.text(151, 12, 'Màn hình 3,2"', fontsize=12, weight='bold', color=INK, ha='center', va='center')
ax.text(151, 16, 'TFT ILI9341 320 × 240', fontsize=9.5, color=INK, ha='center', va='center')
ax.text(151, 46, 'VCC 3,3 V · GND', fontsize=9.5, color=INK, ha='center', va='center')
ax.text(151, 55, 'Cảm ứng điện trở', fontsize=12, weight='bold', color=INK, ha='center', va='center')
ax.text(151, 59, 'chip XPT2046, SPI riêng', fontsize=9.5, color=INK, ha='center', va='center')
for y, n, g in ((20, 'CS', 41), (24, 'RESET', 39), (28, 'DC', 40), (32, 'SDI (MOSI)', 47), (36, 'SCK', 21),
                (40, 'SDO (MISO)', 14), (44, 'LED (đèn nền)', 42)):
    wire(y, 104, 134, n, g, LCD)
for y, n, g in ((64, 'T_CLK', 9), (68, 'T_CS', 10), (72, 'T_DIN', 8), (76, 'T_DO', 12), (80, 'T_IRQ', 11)):
    wire(y, 104, 134, n, g, TOUCH)

# bottom: button, DHT22, PIR
for xe, xm, title, sub, g in ((74, 52, 'Nút bấm', 'nối GND, kéo lên trong chip', 17),
                              (85, 85, 'DHT22', 'nhiệt độ, độ ẩm phòng · 3,3 V', 18),
                              (96, 118, 'PIR HC-SR501', 'phát hiện người · 5 V', 13)):
    pts = [(xe, 94), (xe, 99), (xm, 99), (xm, 103)] if xe != xm else [(xe, 94), (xe, 103)]
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=IO, lw=1.8)
    label(ax, xm + (4 if xe == xm else 0), 98.5 if xe == xm else 97.5, f'GPIO{g}', color=IO, size=9.5, bg='white')
    module(xm - 15, 103, 30, 11, title, [sub], IO, '#edf6ee')

# legend + power note
for i, (c, t) in enumerate(((MIC, 'I2S mic'), (AMP, 'I2S loa'), (LCD, 'SPI màn hình'), (TOUCH, 'SPI cảm ứng'),
                            (IO, 'GPIO'))):
    legend_line(ax, 4 + i * 30, 119, c, t)
ax.text(4, 100, 'Nguồn: USB 5 V vào board;\n3,3 V từ board cho mic, màn hình,\nDHT22; 5 V cho mạch khuếch đại\n'
        'và PIR. Mọi GND nối chung.', fontsize=9.5, color=PWR, va='top', linespacing=1.45)
save(f, 'hinh-jarvis-ket-noi.png')
