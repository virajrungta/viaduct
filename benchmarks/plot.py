"""Plot V2.16 vs V3.0 from the benchmark results: python3 plot.py RESULTS_DIR"""
import json, os, statistics as st, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from matplotlib.patches import Patch
D = sys.argv[1]
R = json.load(open(os.path.join(D, "results.json"))); RF = json.load(open(os.path.join(D, "results_robot.json")))
OLD, NEW = "#8f8e88", "#2a78d6"; INK, INK2, GRID, BG = "#0b0b0b", "#52514e", "#e6e5e0", "#fcfcfb"
plt.rcParams.update({"font.family": "Helvetica Neue", "font.size": 11, "text.color": INK, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": GRID, "figure.facecolor": BG, "axes.facecolor": BG})
fig, axs = plt.subplots(4, 1, figsize=(11, 15.5), gridspec_kw={"height_ratios": [3, 4, 3, 4]})
fig.subplots_adjust(hspace=0.62, top=0.9, bottom=0.04, left=0.3, right=0.95)
fig.text(0.04, 0.965, "Viaduct V2.16 vs V3.0", fontsize=20, fontweight="bold")
fig.text(0.04, 0.945, "Same specs on the same Mac, run back to back. Robot: 42-part ESP32-S3 controller. C3: 20-part sensor. Blinker: 10 parts.",
         fontsize=10.5, color=INK2)
fig.legend(handles=[Patch(color=OLD, label="V2.16"), Patch(color=NEW, label="V3.0")], loc="upper right",
           bbox_to_anchor=(0.96, 0.985), ncol=2, frameon=False, fontsize=11.5)
def panel(ax, title, sub, labels, old, new, unit=""):
    ax.set_title(title, loc="left", fontsize=13.5, fontweight="bold", pad=24, x=-0.36)
    ax.text(-0.36, 1.04, sub, transform=ax.transAxes, fontsize=9.5, color=INK2)
    for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
    ax.grid(axis="x", color=GRID, lw=0.8); ax.set_axisbelow(True); ax.tick_params(length=0)
    y = np.arange(len(labels)); h = 0.36
    b1 = ax.barh(y - h/2 - 0.015, old, h, color=OLD); b2 = ax.barh(y + h/2 + 0.015, new, h, color=NEW)
    m = max(old + new) or 1
    for bs, vals in ((b1, old), (b2, new)):
        for b, v in zip(bs, vals):
            ax.text(b.get_width() + m * 0.012, b.get_y() + b.get_height()/2, ("%g" % v) + unit, va="center", fontsize=10)
    ax.set_yticks(y, labels); ax.invert_yaxis(); ax.set_xlim(0, m * 1.15)
    ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
med = lambda b, v: round(st.median([r["wall"] for r in R if r["board"] == b and r["version"] == v]), 1)
ro = [r for r in RF if r["version"].startswith("V2.16")][0]; rn = [r for r in RF if r["version"].startswith("V3.0")][-1]
panel(axs[0], "Claude turns to get a board out", "Pipeline commands per design. On the robot board V2.16 also needs a spec edit and a rerun after preflight stops it.",
      ["Robot", "C3 sensor", "Blinker"], [7, 4, 4], [2, 2, 2])
panel(axs[1], "Problems left to fix by hand", "Counted from each run's checks and report.",
      ["C3: parts with no JLCPCB number", "Robot: false logic-level warnings", "Robot: preflight stops the run", "Robot: connections left unrouted",
       "Blinker: parts with no JLCPCB number"],
      [16, 5, 1, ro.get("unrouted", 1), 2], [4, 0, 0, rn.get("unrouted", 1), 2])
panel(axs[2], "Engine time per board", "Median wall time. V3's C3 median includes a cold part search (3 s) and one slow routing run (15 s vs 7 s).",
      ["Robot", "C3 sensor", "Blinker"], [round(ro["wall"]), med("c3_sensor", "V2.16"), med("usb_blinker", "V2.16")],
      [round(rn["wall"]), med("c3_sensor", "V3.0"), med("usb_blinker", "V3.0")], " s")
k = ["build", "preflight", "route", "fab"]
panel(axs[3], "Robot board: where the time goes", rn.get("note", "Routing is ~95% of a complex board."),
      ["Build", "Preflight (V3: + auto-grow)", "Routing", "Files"], [ro["stages"].get(x, 0) for x in k], [rn["stages"].get(x, 0) for x in k], " s")
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v3-vs-v216.png"); fig.savefig(out, dpi=150); print(out)
