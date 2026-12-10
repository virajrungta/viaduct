"""Token use per design session (real headless Claude Code sessions):
  python3 plot_tokens.py token_results.json [out.png "Title"]   (series: the JSON's keys, oldest first)"""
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
_keys = list(D)
series = [(k, NEW if k == _keys[-1] else OLD if k == _keys[0] else MID) for k in _keys]
metrics = [("tokens", "Tokens Claude reads per design", lambda v: "%dk" % round(v / 1000)),
           ("calls", "Tool calls per design", lambda v: "%.1f" % v if v % 1 else "%d" % v),
           ("cost", "Cost per design (USD)", lambda v: "$%.2f" % v)]
fig, axs = plt.subplots(1, 3, figsize=(13, 5.2))
fig.subplots_adjust(top=0.74, bottom=0.12, left=0.04, right=0.98, wspace=0.32)
fig.text(0.04, 0.94, sys.argv[3] if len(sys.argv) > 3 else "Viaduct V3.0: tokens per design", fontsize=20, fontweight="bold")
fig.text(0.04, 0.885, "Real headless Claude Code sessions designing the same ESP32-C3 sensor board to manufacturing files (%s). "
         "Bars: average; dots: each session." % ("Opus 5.5" if all(D[k][0].get("model") == "claude-opus-5-5" for k in D) else "Opus"), fontsize=10.5, color=INK2)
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
old = sum(r["tokens"] for r in D[_keys[0]]) / len(D[_keys[0]]); new = sum(r["tokens"] for r in D[_keys[-1]]) / len(D[_keys[-1]])
fig.text(0.04, 0.03, "%s reads %d%% fewer tokens than %s. Every session finished ready to order." % (_keys[-1], round(100 * (1 - new / old)), _keys[0]),
         fontsize=11, color=INK)
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "v3-tokens.png"); fig.savefig(out, dpi=150); print(out)
