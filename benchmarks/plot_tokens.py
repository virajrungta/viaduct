"""Token use per design session (real headless Claude Code sessions): python3 plot_tokens.py token_results.json"""
import json, os, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
D = json.load(open(sys.argv[1]))
OLD, NEW, MID = "#8f8e88", "#2a78d6", "#a9c8ef"
INK, INK2, GRID, BG = "#0b0b0b", "#52514e", "#e6e5e0", "#fcfcfb"
plt.rcParams.update({"font.family": "Helvetica Neue", "font.size": 11, "text.color": INK, "xtick.color": INK2, "ytick.color": INK2,
                     "axes.edgecolor": GRID, "figure.facecolor": BG, "axes.facecolor": BG})
series = [("V2.16", OLD), ("V3 first pass", MID), ("V3.0", NEW)]
metrics = [("tokens", "Tokens Claude reads per design", lambda v: "%dk" % round(v / 1000)),
           ("calls", "Tool calls per design", lambda v: "%.1f" % v if v % 1 else "%d" % v),
           ("cost", "Cost per design (USD)", lambda v: "$%.2f" % v)]
fig, axs = plt.subplots(1, 3, figsize=(13, 5.2))
fig.subplots_adjust(top=0.74, bottom=0.12, left=0.04, right=0.98, wspace=0.32)
fig.text(0.04, 0.94, "Viaduct V3.0: tokens per design", fontsize=20, fontweight="bold")
fig.text(0.04, 0.885, "Real headless Claude Code sessions designing the same ESP32-C3 sensor board to manufacturing files (%s). "
         "Bars: average; dots: each session." % "Opus", fontsize=10.5, color=INK2)
fig.legend(handles=[Patch(color=c, label=s) for s, c in series], loc="upper right", bbox_to_anchor=(0.98, 0.985), ncol=3,
           frameon=False, fontsize=11)
for ax, (key, title, fmt) in zip(axs, metrics):
    ax.set_title(title, loc="left", fontsize=13, fontweight="bold", pad=12)
    for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
    ax.grid(axis="y", color=GRID, lw=0.8); ax.set_axisbelow(True); ax.tick_params(length=0)
    for i, (s, c) in enumerate(series):
        vals = [r[key] for r in D[s]]
        avg = sum(vals) / len(vals)
        ax.bar(i, avg, 0.62, color=c)
        ax.scatter([i] * len(vals), vals, s=22, color=INK, zorder=3, alpha=0.55)
        ax.text(i, max(vals) * 1.03 + 0.001, fmt(avg), ha="center", va="bottom", fontsize=11, fontweight="bold")
    ax.set_xticks(range(len(series)), [s for s, _ in series]); ax.set_yticks([])
    top = max(max(r[key] for r in D[s]) for s, _ in series)
    ax.set_ylim(0, top * 1.2)
old = sum(r["tokens"] for r in D["V2.16"]) / len(D["V2.16"]); new = sum(r["tokens"] for r in D["V3.0"]) / len(D["V3.0"])
fig.text(0.04, 0.03, "V3.0 reads %d%% fewer tokens than V2.16. Every session finished ready to order." % round(100 * (1 - new / old)),
         fontsize=11, color=INK)
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v3-tokens.png"); fig.savefig(out, dpi=150); print(out)
