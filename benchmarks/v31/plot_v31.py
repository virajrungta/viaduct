"""Before/after routing charts for the release notes:
  python3 plot_v31.py [old new]   (default v3.0.1 v3.1)  ->  ../<new>-routing.png (v3.1: ../v31-routing.png)
Reads out/{old,new}-r{1,2,3}/results.json (release_bench.sh)."""
import sys
import glob, json, os, statistics as st
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

S = os.path.dirname(os.path.abspath(__file__))
OLD, NEW = "#8f8e88", "#2a78d6"; INK, INK2, GRID, BG = "#0b0b0b", "#52514e", "#e6e5e0", "#fcfcfb"
NAMES = {"esp32_car": "ESP32-S3 robot (50 parts)", "rp2040_logger": "RP2040 logger (43)", "stm32_usb": "STM32 USB (33)",
         "c3_buck": "ESP32-C3 + buck (26)", "c3_blocks": "ESP32-C3 blocks (21)", "c3_sensor": "ESP32-C3 sensor (20)",
         "usb_blinker": "USB blinker (10)"}


def runs(v):
    out = {}
    for f in sorted(glob.glob(os.path.join(S, "out", v + "-[rs]*", "results.json"))):
        for r in json.load(open(f)):
            out.setdefault(r["board"], []).append(r)
    return out


A, B = (sys.argv[1:3] if len(sys.argv) > 2 else ("v3.0.1", "v3.1"))
LA, LB = A.upper(), B.upper()
old, new = runs(A), runs(B)
boards = [b for b in NAMES if b in old and b in new]
plt.rcParams.update({"font.family": "Helvetica Neue", "font.size": 11, "text.color": INK, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": GRID, "figure.facecolor": BG, "axes.facecolor": BG})
fig, axs = plt.subplots(2, 1, figsize=(11, 8.2), gridspec_kw={"height_ratios": [1.1, 3]})
fig.subplots_adjust(hspace=0.62, top=0.84, bottom=0.06, left=0.27, right=0.95)
fig.text(0.04, 0.95, "Viaduct %s vs %s" % (LA, LB), fontsize=20, fontweight="bold")
fig.text(0.04, 0.925, "7 boards built and routed from scratch on the same Mac, one at a time. " + (
         "Every board ran 3 times." if all(len(old[b]) == 3 and len(new[b]) == 3 for b in boards) else "The two largest boards ran 3 times each."),
         fontsize=10.5, color=INK2)
fig.legend(handles=[Patch(color=OLD, label=LA), Patch(color=NEW, label=LB)], loc="upper right",
           bbox_to_anchor=(0.96, 0.995), ncol=2, frameon=False, fontsize=11.5)


def panel(ax, title, sub, o, n, unit="", fmt="%g", rows=None, xmax=None):
    rows = rows or boards
    ax.set_title(title, loc="left", fontsize=13.5, fontweight="bold", pad=24, x=-0.33)
    ax.text(-0.33, 1.04, sub, transform=ax.transAxes, fontsize=9.5, color=INK2)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color=GRID, lw=0.8); ax.set_axisbelow(True); ax.tick_params(length=0)
    y = np.arange(len(rows)); h = 0.36
    b1 = ax.barh(y - h / 2 - 0.015, o, h, color=OLD); b2 = ax.barh(y + h / 2 + 0.015, n, h, color=NEW)
    m = max(o + n) or 1
    for bs, vals in ((b1, o), (b2, n)):
        for b, v in zip(bs, vals):
            ax.text(b.get_width() + m * 0.012, b.get_y() + b.get_height() / 2, (fmt % v) + unit, va="center", fontsize=10)
    ax.set_yticks(y, [NAMES[b] for b in rows]); ax.invert_yaxis(); ax.set_xlim(0, xmax or m * 1.15)


hard = [b for b in boards if len(old[b]) > 1]
full = lambda d, b: sum(1 for r in d[b] if not r.get("unrouted"))
panel(axs[0], "Runs that came out fully routed", "The two hardest boards, 3 runs each. The other 5 boards routed fully every time in both versions.",
      [full(old, b) for b in hard], [full(new, b) for b in hard], " of 3", rows=hard, xmax=3.6)
axs[0].set_xticks([0, 1, 2, 3])
med = lambda d, b: round(st.median(r["wall"] for r in d[b]))
panel(axs[1], "Time to a routed board", "Median wall time per board: build, checks and routing.",
      [med(old, b) for b in boards], [med(new, b) for b in boards], " s")
out = os.path.join(S, "..", "v31-routing.png" if B == "v3.1" else B.replace(".", "") + "-routing.png"); fig.savefig(out, dpi=150); print(os.path.abspath(out))
for b in boards:
    print("%-16s unrouted %s -> %s   wall %s -> %s   drc errors %s -> %s" % (
        b, [r.get("unrouted") for r in old[b]], [r.get("unrouted") for r in new[b]],
        [r["wall"] for r in old[b]], [r["wall"] for r in new[b]],
        [r.get("drc_errors") for r in old[b]], [r.get("drc_errors") for r in new[b]]))
