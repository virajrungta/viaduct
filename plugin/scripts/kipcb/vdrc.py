"""Viaduct DRC: the checks KiCad's DRC doesn't make.

KiCad's DRC answers "can this be manufactured?" (clearances, unconnected pads, holes).
Viaduct DRC answers "will this board work well?": power traces sized for their current,
decoupling at the pin, crystals at their chip, an unbroken ground plane, noisy and
sensitive traces kept apart, connectors at the board edge.

Every rule has a stable id and the Viaduct version it arrived in. The protocol version
(VDRC-n) goes up whenever rules are added or a threshold changes, so a report always says
which rules a board was held to. New rules go at the end of RULES with the next free
number in their group; ids are never reused.

Rules are rules of thumb, not a field solver: each one names the mistake it catches and
the number it holds a board to, so a designer can disagree with it on purpose.
"""

import json
import os

from . import ui

PROTOCOL = "VDRC-1"   # V3.2

# id: (group, title, since, what it holds the board to)
RULES = {
    "VD-PWR-01": ("power", "Power trace width", "3.2",
                  "each rail's supply trunk (the copper between the parts that source and draw its current; "
                  "branches to pull-ups, LEDs and caps aside) carries 1.5x its estimated current (IPC-2221, outer "
                  "layer, 1 oz, 10 °C rise) and drops less than 2% of the rail voltage"),
    "VD-PWR-02": ("power", "Decoupling at the pin", "3.0",
                  "every chip supply pin has a capacitor to ground within 2.5 mm pad-to-pad (fails past 5 mm)"),
    "VD-PWR-03": ("power", "Switching loop", "3.0",
                  "a switching regulator's inductor sits within 4 mm of its SW/LX pin"),
    "VD-CLK-01": ("clock", "Crystal at its chip", "3.0",
                  "a crystal is within 6 mm of its chip's clock pins and its load caps within 5 mm of it"),
    "VD-CLK-02": ("clock", "Nothing under a crystal", "3.0",
                  "no other signal is routed under a crystal"),
    "VD-GND-01": ("ground", "Ground pour coverage", "3.0",
                  "the bottom ground pour covers at least as much as on the median real 2-layer board (67%); "
                  "fails under 40% (worse than 9 in 10 real boards); other pours cover 40% or more"),
    "VD-GND-02": ("ground", "Bottom layer kept for ground", "3.0",
                  "on 2-layer boards, no more signal track per cm² on the bottom (ground) layer than the median "
                  "real 2-layer board (8.8 mm per cm²)"),
    "VD-GND-03": ("ground", "Ground stitching", "3.0",
                  "at least 0.4 ground vias per cm² tie the top and bottom pours together"),
    "VD-SIG-01": ("signal", "Noisy nets short and inside", "3.0",
                  "clocks, switch nodes, PWM and USB lines stay under 60 mm, 1 mm off the board edge, with 2 vias at most (4 for Full-Speed USB)"),
    "VD-SIG-02": ("signal", "Sensitive nets clear of noise", "3.0",
                  "analog and sense nets run no more than 2 mm within 0.5 mm of a noisy net"),
    "VD-SIG-03": ("signal", "Differential pairs", "3.0",
                  "pairs (other than Full-Speed USB) match within 2 mm and have the same number of vias"),
    "VD-MEC-01": ("mechanical", "Connectors at the edge", "3.2",
                  "USB, barrel-jack and other cable connectors reach the board edge, so a plug fits"),
}

# What real routed open-source boards do (the knowledge base's 2-layer boards, measured with these
# same checks). Ground rules warn when a board is worse than the median real board and fail only
# when it is worse than 9 in 10 of them; fixed thresholds flagged boards better than most real ones.
REAL = {
    "boards_2layer": 710,
    "bottom_mm_per_cm2_p50": 8.8,     # signal track on the bottom layer per cm² of board (p75 16.6)
    "bottom_pour_boards": 487,
    "bottom_pour_p50": 67.0,          # % of the bottom layer the ground pour covers (p25 54, p10 40)
    "bottom_pour_p10": 40.0,
    "decoupling_gap_p75": 2.5,        # cap to supply pin, mm pad-to-pad, across 7,092 pins (p50 1.1)
}

# noise check names that map onto one rule (checks that split by message are tagged where they're made)
CHECK_RULE = {"decoupling": "VD-PWR-02", "switcher loop": "VD-PWR-03", "power width": "VD-PWR-01",
              "stitching": "VD-GND-03", "noisy nets": "VD-SIG-01", "crosstalk": "VD-SIG-02",
              "diff pair": "VD-SIG-03", "connector edge": "VD-MEC-01"}

ORDER = {"FAIL": 0, "WARN": 1, "PASS": 2}


def ipc_width_mm(amps, rise_c=10.0, oz=1.0, outer=True):
    """IPC-2221 trace width (mm) for a current: I = k * dT^0.44 * A^0.725 (A in mil²)."""
    if amps <= 0:
        return 0.0
    k = 0.048 if outer else 0.024
    area = (amps / (k * rise_c ** 0.44)) ** (1 / 0.725)
    return area / (1.378 * oz) * 0.0254


def drop_mv(trunk, ma, board=None, net=None, oz=1.0):
    """Voltage drop (mV) at `ma` from the rail's source (a regulator output, a connector) to its
    farthest load along the trunk, with the whole current on that path (loads tapping off along
    the way only lower it). Copper at 25 °C. Without a source to start from, the whole trunk."""
    rho, t = 1.72e-8, 35e-6 * oz
    ohm = lambda s: rho * (s.GetLength() / 1e9) / ((s.GetWidth() / 1e9) * t)
    if board is None or not trunk:
        return sum(ohm(s) for s in trunk) * ma
    adj, pads = _graph(board, net, trunk)
    sources = [n for n, (ref, kind) in pads.items() if kind == "power_out" or ref.rstrip("0123456789") in ("J", "P", "CN", "USB", "BT", "L")]
    loads = [n for n, (ref, kind) in pads.items() if ref.rstrip("0123456789") in TRUNK_PART]
    if not sources or not loads:
        return sum(ohm(s) for s in trunk) * ma
    import heapq
    dist = {n: 0.0 for n in sources}
    heap = [(0.0, i, n) for i, n in enumerate(sources)]
    k = len(heap)
    while heap:
        d, _, n = heapq.heappop(heap)
        if d > dist.get(n, 1e18):
            continue
        for m, edge in adj.get(n, ()):
            nd = d + (ohm(trunk[edge]) if edge is not None else 0.0)
            if nd < dist.get(m, 1e18):
                dist[m] = nd
                k += 1
                heapq.heappush(heap, (nd, k, m))
    far = max((dist[n] for n in loads if n in dist), default=0.0)
    return far * ma


def summarize(items):
    """{rule id: worst level} over the items that carry a rule; rules with nothing to check
    are left out (a board without a crystal has no VD-CLK result)."""
    out = {}
    for it in items:
        r = it.get("rule")
        if not r:
            continue
        lvl = it["level"]
        if r not in out or ORDER[lvl] < ORDER[out[r]]:
            out[r] = lvl
    return out


def result(items):
    rules = summarize(items)
    return {
        "protocol": PROTOCOL,
        "rules": [{"id": rid, "title": RULES[rid][1], "group": RULES[rid][0], "since": RULES[rid][2],
                   "holds": RULES[rid][3], "status": rules[rid],
                   "items": [{"level": i["level"], "message": i["message"]} for i in items if i.get("rule") == rid]}
                  for rid in RULES if rid in rules],
        "pass": sum(1 for v in rules.values() if v == "PASS"),
        "warn": sum(1 for v in rules.values() if v == "WARN"),
        "fail": sum(1 for v in rules.values() if v == "FAIL"),
    }


def save(pdir, items):
    from . import paths
    res = result(items)
    with open(os.path.join(paths.reports(pdir), "viaduct_drc.json"), "w") as f:
        json.dump(res, f, indent=1)
    return res


def headline(res):
    """'Viaduct DRC (VDRC-1) 10/12 rules pass, 2 warn' for the report and the run output."""
    n = res["pass"] + res["warn"] + res["fail"]
    s = "Viaduct DRC (%s) %d/%d rules pass" % (res["protocol"], res["pass"], n)
    if res["warn"]:
        s += ", %d warn" % res["warn"]
    if res["fail"]:
        s += ", %d fail" % res["fail"]
    return s


def print_rules(full=False):
    ui.say("Viaduct DRC %s: %d rules" % (PROTOCOL, len(RULES)))
    for rid, (group, title, since, holds) in RULES.items():
        ui.say("  %s  %-30s (since V%s)%s" % (rid, title, since, ("\n             " + holds) if full else ""))


TRUNK_PART = ("U", "IC", "J", "P", "CN", "Q", "L", "F", "BT", "SW", "M", "K", "D", "USB")


def _graph(board, net, tracks):
    """Copper graph of one net: nodes are track ends (rounded to 10 µm; a via joins the layers
    at its spot) and pads; edges are track indices (None for pad-to-track contacts).
    Returns (adjacency {node: {(node, edge)}}, {pad node: (ref, pin type)})."""
    key = lambda p: (int(round(p.x / 1e4)), int(round(p.y / 1e4)))
    adj, pads = {}, {}

    def link(a, b, edge):
        adj.setdefault(a, set()).add((b, edge))
        adj.setdefault(b, set()).add((a, edge))

    for i, t in enumerate(tracks):
        link(key(t.GetStart()), key(t.GetEnd()), i)
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            if pad.GetNetname() != net:
                continue
            node = ("pad", ref, pad.GetNumber())
            for t in tracks:
                for p in (t.GetStart(), t.GetEnd()):
                    if pad.HitTest(p, 0):
                        link(node, key(p), None)
            if node in adj:
                pads[node] = (ref, pad.GetPinType())
    return adj, pads


def power_trunk(board, net, tracks=None):
    """The segments of a power net that carry its current: the copper between the parts that
    source or draw it (chips, connectors, regulators, inductors, fuses, diodes, switches), with
    dead-end branches to passives only (a pull-up, an LED's resistor, a decoupling cap) pruned
    off until no such leaf is left."""
    tracks = [t for t in (tracks if tracks is not None else board.GetTracks())
              if t.GetClass() == "PCB_TRACK" and t.GetNetname() == net]
    if not tracks:
        return []
    adj, pads = _graph(board, net, tracks)
    keep = {n for n, (ref, _) in pads.items() if ref.rstrip("0123456789") in TRUNK_PART}
    if len(keep) < 2:
        return tracks              # nothing to trim against: judge the whole net
    alive = {n: set(e) for n, e in adj.items()}
    leaves = [n for n, e in alive.items() if len(e) <= 1 and n not in keep]
    while leaves:
        n = leaves.pop()
        for m, edge in alive.pop(n, ()):
            if m in alive:
                alive[m].discard((n, edge))
                if len(alive[m]) <= 1 and m not in keep:
                    leaves.append(m)
    used = {edge for e in alive.values() for _, edge in e if edge is not None}
    return [tracks[i] for i in sorted(used)]
