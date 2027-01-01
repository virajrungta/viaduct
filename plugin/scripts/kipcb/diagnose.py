"""V3.4: what is wrong with a routed board, in a few lines.

drc.json for an unfinished board is easily 15,000 characters of near-identical items. What
decides the next step is which nets are left, which part they pile up at, and which kinds
of DRC error there are: that is what the report prints. The full list stays in the file."""

import math
import re

ORIGIN = 50.0        # pcbgen.ORIGIN: the board's corner on the sheet


def _nearest(pos, placement, reach=12.0):
    best = None
    for ref, p in placement.items():
        if ref[:1] not in "UJ":
            continue
        d = math.hypot(p["x"] + ORIGIN - pos["x"], p["y"] + ORIGIN - pos["y"])
        if d <= reach and (best is None or d < best[0]):
            best = (d, ref)
    return best[1] if best else None


def unconnected(drc, placement, limit=10):
    """One line: the nets left and where they pile up. None when everything is connected."""
    nets, at = {}, {}
    items = drc.get("unconnected_items") or []
    for it in items:
        ends = it.get("items") or []
        net = next((m.group(1) for e in ends for m in [re.search(r"\[([^\]]+)\]", e.get("description", ""))] if m), "?")
        nets[net.lstrip("/")] = nets.get(net.lstrip("/"), 0) + 1
        near = {_nearest(e["pos"], placement) for e in ends if e.get("pos")} - {None}
        for ref in near:
            at[ref] = at.get(ref, 0) + 1
    if not items:
        return None
    names = ["%s%s" % (n, " x%d" % k if k > 1 else "") for n, k in sorted(nets.items(), key=lambda t: (-t[1], t[0]))]
    shown = ", ".join(names[:limit]) + (" and %d more nets" % (len(names) - limit) if len(names) > limit else "")
    text = "%d unconnected: %s" % (len(items), shown)
    if at:
        ref, k = max(at.items(), key=lambda t: (t[1], t[0]))
        if k * 2 >= len(items):
            text += "; %d of %d are at %s" % (k, len(items), ref)
    return text


def errors(drc, limit=5):
    """One line per kind of DRC error, with its count and one example."""
    kinds = {}
    for v in drc.get("violations") or []:
        if v.get("severity") == "error":
            kinds.setdefault(v.get("type", "?"), []).append(v)
    out = []
    for kind, vs in sorted(kinds.items(), key=lambda t: -len(t[1]))[:limit]:
        ex = " / ".join(re.sub(r"\s+", " ", i.get("description", ""))[:60] for i in (vs[0].get("items") or [])[:2])
        out.append("DRC %s x%d, e.g. %s" % (kind, len(vs), ex))
    if len(kinds) > limit:
        out.append("%d more kinds of DRC error in reports/drc.json" % (len(kinds) - limit))
    return out
