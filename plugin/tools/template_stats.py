"""Calibrate the board templates against real boards.

Sorts every board in the knowledge corpus into a template (kipcb.templates.classify) and
prints, per template, what real boards of that type look like: how many, layer counts,
size, track widths, vias, bottom-layer routing. `--write` stores the numbers in
data/templates.json under each template's "real" key, which `kipcb template` shows and
the Viaduct DRC uses for that type's ground rules.

    python3 tools/template_stats.py ~/Developer/pcb-knowledge/cache/extracted [--write]
"""

import glob
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from kipcb import templates  # noqa: E402


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    i = min(len(xs) - 1, max(0, int(round(q / 100.0 * (len(xs) - 1)))))
    return xs[i]


def bottom_density(pcb):
    """mm of bottom-layer signal per cm2 on a routed 2-layer board (0 when none was flagged)."""
    if (pcb.get("layers") or 2) > 2 or not pcb.get("routed") or not pcb.get("noise"):
        return None
    area = (pcb.get("w") or 0) * (pcb.get("h") or 0) / 100.0
    for it in pcb["noise"]:
        m = re.match(r"(\d+) mm of signal track on the bottom", it.get("message", ""))
        if m and area:
            return int(m.group(1)) / area
    return 0.0


def decoupling_gaps(pcb):
    out = []
    for it in pcb.get("noise") or []:
        if it.get("check") == "decoupling":
            m = re.search(r"([\d.]+) mm pad-to-pad", it.get("message", ""))
            if m:
                out.append(float(m.group(1)))
    return out


def main(src, write=False):
    by = {}
    for f in sorted(glob.glob(os.path.join(src, "*.json"))):
        try:
            d = json.load(open(f))
        except ValueError:
            continue
        pcb = d.get("pcb") or {}
        if not pcb.get("w") or not pcb.get("h"):
            continue
        t, why = templates.classify_board(d)
        by.setdefault(t, []).append(d)
    data = templates.load_all()
    print("%-16s %5s %7s %13s %9s %7s %7s %11s %9s" % ("template", "n", "2-layer", "size p50 mm", "track", "vias", "parts", "bottom/cm2", "decoup"))
    for t in sorted(by, key=lambda k: -len(by[k])):
        ds = by[t]
        layers = [d["pcb"].get("layers") or 2 for d in ds]
        two = sum(1 for n in layers if n <= 2) / float(len(ds))
        w = [max(d["pcb"]["w"], d["pcb"]["h"]) for d in ds]
        h = [min(d["pcb"]["w"], d["pcb"]["h"]) for d in ds]
        routed = [d for d in ds if d["pcb"].get("routed")]
        tw = [d["pcb"]["track_width_median"] for d in routed if d["pcb"].get("track_width_median")]
        vias = [d["pcb"].get("vias", 0) / max(1.0, d["pcb"]["w"] * d["pcb"]["h"] / 100.0) for d in routed]
        parts = [len(d.get("components") or []) for d in ds]
        real = {"boards": len(ds), "two_layer_share": round(two, 2),
                "layers_p50": pct(layers, 50),
                "long_side_mm": [round(pct(w, 25), 1), round(pct(w, 50), 1), round(pct(w, 75), 1)],
                "short_side_mm": [round(pct(h, 25), 1), round(pct(h, 50), 1), round(pct(h, 75), 1)],
                "track_mm_p50": pct(tw, 50), "vias_per_cm2_p50": round(pct(vias, 50) or 0, 2),
                "parts_p50": pct(parts, 50)}
        bd = [x for x in (bottom_density(d["pcb"]) for d in ds) if x is not None]
        if len(bd) >= 8:
            real["bottom_mm_per_cm2"] = [round(pct(bd, 50), 1), round(pct(bd, 90), 1)]
        gaps = [g for d in ds for g in decoupling_gaps(d["pcb"])]
        if len(gaps) >= 30:
            real["decoupling_mm"] = [round(pct(gaps, 50), 1), round(pct(gaps, 75), 1)]
        print("%-16s %5d %6d%% %6s x %-5s %9s %7s %7s %11s %9s" % (
            t, len(ds), two * 100, real["long_side_mm"][1], real["short_side_mm"][1],
            real["track_mm_p50"], real["vias_per_cm2_p50"], real["parts_p50"],
            real.get("bottom_mm_per_cm2", "-"), real.get("decoupling_mm", "-")))
        if write and t in data:
            data[t]["real"] = real
    if write:
        templates.save_all(data)
        print("wrote", templates.DATA)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else os.path.expanduser("~/Developer/pcb-knowledge/cache/extracted"),
         write="--write" in sys.argv)
