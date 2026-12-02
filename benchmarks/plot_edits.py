"""Board editing: time to apply a spec change, full rebuild vs edit.

python3 plot_edits.py edit_results.json   ->   v3-edits.png

edit_results.json: {"<board>": {"full": seconds, "value": seconds, "add": ..., "remove": ..., "move": ...}}
(wall-clock `kipcb run` times from the same machine; "full" is `kipcb run --force`).
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

D = json.load(open(sys.argv[1]))
OLD, NEW = "#8f8e88", "#2a78d6"
INK, INK2, GRID, BG = "#0b0b0b", "#52514e", "#e6e5e0", "#fcfcfb"
plt.rcParams.update({"font.family": "Helvetica Neue", "font.size": 11, "text.color": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.edgecolor": GRID, "figure.facecolor": BG, "axes.facecolor": BG})
EDITS = [("value", "Change a value"), ("add", "Add a part (LED + resistor)"),
         ("remove", "Remove those parts"), ("move", "Move a part")]


def fmt(s):
    return "%d s" % s if s < 90 else "%d min %02d s" % (s // 60, s % 60) if s % 60 else "%d min" % (s // 60)


boards = list(D)
fig, axs = plt.subplots(1, len(boards), figsize=(6.6 * len(boards), 5.0), squeeze=False)
axs = axs[0]
fig.subplots_adjust(top=0.76, bottom=0.12, left=0.17, right=0.97, wspace=0.75)
fig.text(0.02, 0.94, "Viaduct V3.0: changing a finished board", fontsize=20, fontweight="bold")
fig.text(0.02, 0.885, "Time for `kipcb run` after a spec change. Before: the whole board is placed and routed again. "
         "Now: unchanged parts and their routing are kept.", fontsize=10.5, color=INK2)
fig.legend(handles=[Patch(color=OLD, label="Rebuild everything (V2.16)"), Patch(color=NEW, label="Edit (V3.0)")],
           loc="upper right", bbox_to_anchor=(0.98, 0.985), ncol=2, frameon=False, fontsize=11)
for ax, b in zip(axs, boards):
    r = D[b]
    rows = [(k, label) for k, label in EDITS if k in r]
    ax.set_title(b, loc="left", fontsize=13, fontweight="bold", pad=12)
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    full = r["full"]
    top = max([full] + [r[k] for k, _ in rows]) * 1.36
    for i, (k, label) in enumerate(rows):
        y = len(rows) - 1 - i
        ax.barh(y + 0.19, full, 0.34, color=OLD)
        ax.barh(y - 0.19, r[k], 0.34, color=NEW)
        ax.text(full + top * 0.01, y + 0.19, fmt(full), va="center", fontsize=10, color=INK2)
        ax.text(r[k] + top * 0.01, y - 0.19, "%s  (%d%% less)" % (fmt(r[k]), round(100 * (1 - r[k] / full)))
                if r[k] < full else "%s  (slower on a board this quick)" % fmt(r[k]), va="center", fontsize=10,
                fontweight="bold")
    ax.set_yticks(range(len(rows)), [label for _, label in reversed(rows)])
    ax.set_xlim(0, top)
    ax.set_xticks([])
fig.text(0.02, 0.03, "Every C3 edit ended ready to order. Moving a part is the hard case: when routing around the kept "
         "copper fails, the whole board is routed again (same placement). Scripts: benchmarks/edit_seq.sh.",
         fontsize=10.5, color=INK)
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v3-edits.png")
fig.savefig(out, dpi=150)
print(out)
