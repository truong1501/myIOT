# Helper chung cho các hình vẽ bằng code của báo cáo (cùng phong cách Hình 2.1 cũ).
# Toạ độ: 10 đơn vị = 1 inch, trục y hướng xuống. Chạy: python hinh-*.py -> PNG 300 dpi cạnh file nguồn.
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

plt.rcParams['font.family'] = 'DejaVu Sans'
INK, TEAL, ORG, GREY = '#37474f', '#08808f', '#d9692e', '#78909c'
F_ORG, F_TEAL, F_GREY, F_ZONE = '#fdf0ea', '#e8f4f6', '#eceff1', '#f3f6f7'
HERE = os.path.dirname(os.path.abspath(__file__))


def canvas(w, h):
    f = plt.figure(figsize=(w / 10, h / 10))
    ax = f.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.axis('off')
    return f, ax


def save(f, name):
    out = os.path.join(HERE, '..', name)
    f.savefig(out, dpi=300, facecolor='white')
    print('saved', os.path.normpath(out))


def zone(ax, x, y, w, h, label):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0,rounding_size=1', fc=F_ZONE, ec='#b0bec5',
                                lw=1, ls=(0, (4, 3))))
    ax.text(x + 2, y + 2.2, label, fontsize=11.5, weight='bold', color=INK, va='center')


def box(ax, x, y, w, h, title=None, lines=(), ec=INK, fc='white', tag=None, tagc=None, size=9.5, tsize=12,
        italic_last=False, lw=1.6, gap=2.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0,rounding_size=0.8', fc=fc, ec=ec, lw=lw))
    n = len(lines) + (1 if title else 0)
    top = y + (3.2 if tag else 0)  # tagged boxes: centre the text below the tag
    ty = (top + y + h) / 2 - ((n - 1) * gap + (0.6 if title and lines else 0)) / 2
    if tag:
        tw = 0.75 * len(tag) + 1.4
        ax.add_patch(FancyBboxPatch((x + 1, y + 1), tw, 2.4, boxstyle='round,pad=0,rounding_size=0.3',
                                    fc=tagc or ec, ec='none'))
        ax.text(x + 1 + tw / 2, y + 2.2, tag, fontsize=9, weight='bold', color='white', ha='center', va='center')
    if title:
        ax.text(x + w / 2, ty, title, fontsize=tsize, weight='bold', color=INK, ha='center', va='center')
        ty += gap + 0.6
    for i, s in enumerate(lines):
        it = italic_last and i == len(lines) - 1
        ax.text(x + w / 2, ty, s, fontsize=size, color=INK, ha='center', va='center', style='italic' if it else 'normal')
        ty += gap


def path(ax, pts, color=INK, both=False, dashed=False, lw=1.6, head=True):
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=color, lw=lw, ls=(0, (4, 2.5)) if dashed else '-', solid_capstyle='butt')
    ap = dict(arrowstyle='-|>', color=color, lw=0, mutation_scale=16, shrinkA=0, shrinkB=0)
    if head:
        ax.annotate('', xy=pts[-1], xytext=pts[-2], arrowprops=ap)
    if both:
        ax.annotate('', xy=pts[0], xytext=pts[1], arrowprops=ap)


def label(ax, x, y, s, color=INK, size=10, ha='center', weight='bold', bg=None):
    kw = dict(boxstyle='square,pad=0.15', fc=bg, ec='none') if bg else None
    ax.text(x, y, s, fontsize=size, color=color, ha=ha, va='center', weight=weight, bbox=kw)


def legend_line(ax, x, y, color, text, dashed=False):
    ax.plot([x, x + 4], [y, y], color=color, lw=2, ls=(0, (4, 2.5)) if dashed else '-')
    ax.text(x + 5, y, text, fontsize=10, color=INK, va='center')
