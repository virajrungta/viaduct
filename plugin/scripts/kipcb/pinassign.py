"""V3.4: choose which GPIO each signal uses, after the parts are placed.

A microcontroller's GPIOs are mostly interchangeable, so a designer picks them from the
layout: each signal leaves the chip on the side it has to go to and the tracks don't cross.
A spec that numbers them up front (GPIO0 = ROW0, GPIO1 = ROW1...) can't know the layout,
and packs every line onto one side of the chip.

Opt-in, so firmware that already exists never breaks: only nets listed in a spec's
"assign" are moved, and only among pins that are safe for plain digital I/O.

    {"use": "rp2040_minimal", "assign": "ROW0-3 COL0-11"}                  on a block
    "assign": {"U1": {"nets": "ROW0-3 COL0-11", "pins": "PA0 PA1 ..."}}    on any part
    "assign": {"nets": "...", "pins": "GPIO2-20", "lock": {"ROW0": "GPIO5"}}

The result is saved as reports/pinmap.json and printed by `kipcb pins`.
"""

import math
import os
import random
import re

from . import paths
from .place import rot_pt

PORT = re.compile(r"^(GPIO|IO|GP|P[A-K])\d+$")

# GPIOs not handed out automatically: boot straps, debug, flash/PSRAM, serial console,
# input-only or weak-drive pins. They can still be connected by name, or listed in "pins".
AVOID = {
    "esp32_c3_wroom02": "IO2 IO8 IO9",
    "esp32_s3_wroom1": "IO0 IO3 IO35 IO36 IO37 IO45 IO46",
    "esp32_wroom32e": "IO0 IO2 IO5 IO12 IO15 IO34 IO35",
    "atmega328p_16mhz": "PD0 PD1 PB3 PB4 PB5",
    "stm32f103c8_core": "PA9 PA10 PA15 PB3 PB4 PC13 PC14 PC15",
}

ESCAPE = 1.5        # mm a track runs straight out of a pin before it can turn
CROSS = 12.0        # mm of extra track one crossing is worth (two vias and a detour)
BODY = 20.0         # mm for a track that has to go around or under its own chip


class AssignError(Exception):
    pass


def names(v):
    """"ROW0-3 COL0-11 LED" -> [ROW0, ROW1, ...]; lists pass through the same rules."""
    out = []
    for tok in (v.split() if isinstance(v, str) else list(v or [])):
        m = re.match(r"^(.*?)(\d+)(?:-|\.\.)(\d+)$", tok)
        if m and int(m.group(3)) >= int(m.group(2)):
            out += ["%s%d" % (m.group(1), i) for i in range(int(m.group(2)), int(m.group(3)) + 1)]
        else:
            out.append(tok)
    dup = sorted({n for n in out if out.count(n) > 1})
    if dup:
        raise AssignError("assign lists %s more than once" % ", ".join(dup))
    return out


def _parse(a, where):
    if isinstance(a, (str, list)):
        a = {"nets": a}
    if not isinstance(a, dict) or not a.get("nets"):
        raise AssignError('%s: "assign" needs the nets to place, e.g. "ROW0-3 COL0-11"' % where)
    unknown = set(a) - {"nets", "pins", "lock"}
    if unknown:
        raise AssignError('%s: unknown "assign" key %s (use nets, pins, lock)' % (where, ", ".join(sorted(unknown))))
    nets, lock = names(a["nets"]), dict(a.get("lock") or {})
    stray = sorted(set(lock) - set(nets))
    if stray:
        raise AssignError("%s: assign.lock has %s, which isn't in assign.nets" % (where, ", ".join(stray)))
    return nets, names(a["pins"]) if a.get("pins") else None, lock


def _first_map(nets, pins, lock, where):
    """A valid starting map {net: pin}: the locked ones, then the rest in order."""
    for n, p in lock.items():
        if p not in pins:
            raise AssignError("%s: assign.lock puts %s on %s, which isn't free or listed" % (where, n, p))
    if len(set(lock.values())) != len(lock):
        raise AssignError("%s: assign.lock uses a pin twice" % where)
    free = [p for p in pins if p not in lock.values()]
    rest = [n for n in nets if n not in lock]
    if len(rest) > len(free):
        raise AssignError("%s: %d nets to assign but only %d free GPIOs; list more in assign.pins"
                          % (where, len(nets), len(pins)))
    return dict(lock, **dict(zip(rest, free)))


def for_block(use, body_nets, optional, connect, assign, where):
    """(connect with a starting map added, record) for a block's "assign"."""
    nets, pins, lock = _parse(assign, where)
    ports = {n[1:]: p.split() if isinstance(p, str) else list(p)
             for n, p in body_nets.items() if n.startswith("@")}
    taken = set(connect)
    if pins is None:
        avoid = set(AVOID.get(use, "").split())
        pins = [p for p in ports if PORT.match(p) and p in optional and p not in taken
                and (p not in avoid or p in lock.values()) and len(ports[p]) == 1]
    else:
        bad = [p for p in pins if p not in ports or len(ports[p]) != 1]
        if bad:
            raise AssignError("%s: assign.pins has %s, which isn't a single-pin port of the block" % (where, ", ".join(bad)))
        pins = [p for p in pins if p not in taken]
    already = sorted(set(nets) & {v for k, v in connect.items() if k in ports})
    if already:
        raise AssignError("%s: %s is in both connect and assign" % (where, ", ".join(already)))
    first = _first_map(nets, pins, lock, where)
    rec = {"nets": nets, "lock": sorted(lock), "pins": [[p, ports[p][0]] for p in pins]}
    return dict(connect, **{p: n for n, p in first.items()}), rec


def for_parts(raw):
    """Apply a spec's top-level "assign" {ref: {...}} by adding a starting map to its nets."""
    out = []
    for ref, a in (raw.get("assign") or {}).items():
        nets, pins, lock = _parse(a, "assign." + ref)
        if not pins:
            raise AssignError('assign.%s: list the GPIOs it may use in "pins"' % ref)
        rec = {"ref": ref, "nets": nets, "lock": sorted(lock), "pins": [[p, "%s.%s" % (ref, p)] for p in pins]}
        first = _first_map(nets, pins, lock, "assign." + ref)
        table = {k: (v.split() if isinstance(v, str) else list(v)) for k, v in (raw.get("nets") or {}).items()}
        for n, p in first.items():
            table.setdefault(n, []).append("%s.%s" % (ref, p))
        nc = raw.get("no_connect") or []
        nc = nc.split() if isinstance(nc, str) else list(nc)
        mine = {"%s.%s" % (ref, p) for p in pins}
        raw["no_connect"] = [p for p in nc if p not in mine] + sorted(mine - {"%s.%s" % (ref, p) for p in first.values()})
        raw["nets"] = table
        out.append(rec)
    return out


def resolve(design, records):
    """Turn port/pin names into pad numbers once the symbols are loaded."""
    out = []
    for r in records:
        pins = {}
        for label, pin in r["pins"]:
            keys = design._resolve(pin, "assign")
            if len(keys) == 1:
                pins[label] = keys[0][1]
                r["ref"] = keys[0][0]
            elif keys:
                design.errors.append("assign: %s is %d pins; name one" % (pin, len(keys)))
        out.append({"ref": r.get("ref"), "nets": r["nets"], "lock": set(r["lock"]), "pins": pins})
    return out


def current(design, rec):
    """{net: pin label} as the design has it now."""
    label = {num: l for l, num in rec["pins"].items()}
    return {design.pin_net[(rec["ref"], num)]: l for num, l in label.items()
            if design.pin_net.get((rec["ref"], num)) in rec["nets"]}


def apply(design, rec, mapping):
    """Move the assigned nets to the pins in mapping {net: label}; the other pins go unused."""
    ref = rec["ref"]
    for num in rec["pins"].values():
        net = design.pin_net.pop((ref, num), None)
        if net is not None:
            design.nets[net].remove((ref, num))
        design.no_connect.add((ref, num))
    for net, label in mapping.items():
        key = (ref, rec["pins"][label])
        design.pin_net[key] = net
        design.nets.setdefault(net, []).append(key)
        design.no_connect.discard(key)


# ---------------------------------------------------------------- geometry
def _cross(a, b, c, d):
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0


def _hits(a, b, box):
    x0, y0, x1, y1 = box
    if x0 < a[0] < x1 and y0 < a[1] < y1:
        return True
    return (_cross(a, b, (x0, y0), (x1, y1)) or _cross(a, b, (x0, y1), (x1, y0)))


def _pads(design, placement):
    """{(ref, number): (x, y)} on the board for every placed part."""
    out = {}
    for c in design.components:
        if c.fp is None or c.ref not in placement:
            continue
        x, y, rot = placement[c.ref]
        flip = -1 if (c.place or {}).get("side") == "bottom" else 1
        for p in c.fp.pads:
            rx, ry = rot_pt(p["x"], p["y"], rot % 360)
            out[(c.ref, p["number"])] = (x + flip * rx, y + ry)
    return out


def solve(design, rec, placement, keep=()):
    """Best {net: label} for this placement, and (cost before, after, crossings before, after)."""
    ref = rec["ref"]
    at = _pads(design, placement)
    mine = [(k, p) for k, p in at.items() if k[0] == ref]
    xs, ys = [p[0] for _, p in mine], [p[1] for _, p in mine]
    box = (min(xs), min(ys), max(xs), max(ys))
    cx, cy, hw, hh = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (box[2] - box[0]) / 2 or 1, (box[3] - box[1]) / 2 or 1

    def escape(p):        # straight out of the side the pin is on
        u, v = (p[0] - cx) / hw, (p[1] - cy) / hh
        if abs(u) >= abs(v):
            return (p[0] + math.copysign(ESCAPE, u), p[1])
        return (p[0], p[1] + math.copysign(ESCAPE, v))

    def far(net, e):      # where the track heads: the net's nearest pin on another part
        others = [at[k] for k in design.nets.get(net, []) if k[0] != ref and k in at]
        return min(others, key=lambda q: math.dist(e, q)) if others else None

    start = current(design, rec)
    nets = [n for n in rec["nets"] if n in start]
    labels = [l for l, num in rec["pins"].items() if (ref, num) in at]
    wires = {}
    for n in nets:
        for l in labels:
            e = escape(at[(ref, rec["pins"][l])])
            t = far(n, e)
            if t is not None:
                wires[(n, l)] = (e, t)
    # the chip's other signals (crystal, flash, USB) are tracks to stay clear of
    skip = set(design.power_nets) | {design.board.get("ground_pour", "GND")} | set(rec["nets"])
    fixed = []
    for (r, num), net in design.pin_net.items():
        if r == ref and net not in skip and (r, num) in at:
            e = escape(at[(r, num)])
            t = far(net, e)
            if t is not None:
                fixed.append((e, t))
    alone = {}
    for k, (e, t) in wires.items():
        alone[k] = (math.dist(e, t) + (BODY if _hits(e, t, box) else 0.0)
                    + CROSS * sum(_cross(e, t, a, b) for a, b in fixed))
    memo = {}

    def pair(n, l, m, k):
        key = (n, l, m, k) if n < m else (m, k, n, l)
        if key not in memo:
            a, b = wires.get((n, l)), wires.get((m, k))
            memo[key] = CROSS if a and b and _cross(a[0], a[1], b[0], b[1]) else 0.0
        return memo[key]

    def one(mp, n, l, but=()):
        return alone.get((n, l), 0.0) + sum(pair(n, l, m, k) for m, k in mp.items() if m != n and m not in but)

    def total(mp):
        ns = list(mp)
        return (sum(alone.get((n, mp[n]), 0.0) for n in ns)
                + sum(pair(a, mp[a], b, mp[b]) for i, a in enumerate(ns) for b in ns[i + 1:]))

    still = rec["lock"] | set(keep)
    move = [n for n in nets if n not in still]

    def improve(mp):
        while True:
            better = False
            for n in move:
                used = {l: m for m, l in mp.items()}
                for l in labels:
                    o = used.get(l)
                    if o == n or (o is not None and o not in move):
                        continue
                    old = mp[n]
                    if o is None:
                        gain = one(mp, n, old) - one(mp, n, l)
                    else:
                        gain = (one(mp, n, old, (o,)) + one(mp, o, l, (n,)) + pair(n, old, o, l)
                                - one(mp, n, l, (o,)) - one(mp, o, old, (n,)) - pair(n, l, o, old))
                    if gain > 1e-6:
                        mp[n] = l
                        if o is not None:
                            mp[o] = old
                        used = {v: k for k, v in mp.items()}
                        better = True
            if not better:
                return mp

    rng = random.Random(1)                    # same board, same map
    best = improve(dict(start))
    cost = total(best)
    held = {start[n] for n in nets if n in still}
    for _ in range(12 if move else 0):
        pool = [l for l in labels if l not in held]
        rng.shuffle(pool)
        mp = improve(dict({n: start[n] for n in nets if n in still}, **dict(zip(move, pool))))
        c = total(mp)
        if c < cost - 1e-6:
            best, cost = mp, c

    def crossings(mp):
        ns = [n for n in mp if (n, mp[n]) in wires]
        w = [wires[(n, mp[n])] for n in ns]
        return (sum(_cross(*(w[i] + w[j])) for i in range(len(w)) for j in range(i))
                + sum(_cross(*(a + b)) for a in w for b in fixed))
    return best, (total(start), cost, crossings(start), crossings(best))


# ---------------------------------------------------------------- build hooks
def _file(pdir):
    return os.path.join(pdir, "reports", "pinmap.json")


def saved(pdir):
    return paths.load_json(_file(pdir), {}) or {}


def restore(design, pdir):
    """Give a freshly loaded spec the pins its built board uses."""
    old = saved(pdir)
    for rec in getattr(design, "assign", []):
        prev = (old.get(rec["ref"]) or {}).get("nets") or {}
        now = current(design, rec)
        mp = {n: now[n] for n in now if n in rec["lock"]}
        for n, l in prev.items():
            if n in now and n not in mp and l in rec["pins"] and l not in mp.values():
                mp[n] = l
        rec["kept"] = set(mp)
        free = [l for l in rec["pins"] if l not in mp.values()]
        for n in now:
            if n not in mp:
                l = now[n] if now[n] in free else free[0]
                mp[n] = l
                free.remove(l)
        apply(design, rec, mp)


def assign(design, placement, edit=False):
    """Choose the pins for this placement. In a board edit, pins already in use stay.
    Returns the lines to show, and whether any pin moved."""
    lines, moved = [], False
    for rec in getattr(design, "assign", []):
        if rec["ref"] not in placement:
            continue
        before = current(design, rec)
        mp, (_, _, x0, x1) = solve(design, rec, placement, rec.get("kept", ()) if edit else ())
        if mp != before:
            apply(design, rec, mp)
            moved = True
        lines.append("pins   %s: %d signals on GPIOs chosen from the layout (%d crossing%s at the chip, %d in list order); "
                     "`kipcb pins` prints the map" % (rec["ref"], len(mp), x1, "" if x1 == 1 else "s", x0))
    return lines, moved


def record(design, pdir):
    """Save the map, and say which pins changed since the last build (firmware needs to know)."""
    recs = getattr(design, "assign", [])
    if not recs:
        try:
            os.remove(_file(pdir))
        except OSError:
            pass
        return []
    old, new, lines = saved(pdir), {}, []
    for rec in recs:
        mp = current(design, rec)
        new[rec["ref"]] = {"part": design.by_ref[rec["ref"]].value,
                           "nets": {n: mp[n] for n in rec["nets"] if n in mp}}
        prev = (old.get(rec["ref"]) or {}).get("nets") or {}
        diff = ["%s %s -> %s" % (n, prev[n], mp[n]) for n in rec["nets"] if n in mp and prev.get(n, mp[n]) != mp[n]]
        if diff:
            lines.append("pins   changed since the last build, update any firmware: " + ", ".join(diff))
    paths.save_json(_file(pdir), new)
    return lines


# ---------------------------------------------------------------- kipcb pins
def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def table(pm):
    lines = []
    for ref, m in sorted(pm.items()):
        lines.append("%s %s" % (ref, m.get("part", "")))
        w = max([len(n) for n in m["nets"]] or [0])
        lines += ["  %-*s  %s" % (w, n, m["nets"][n]) for n in sorted(m["nets"], key=_natural)]
    return lines


def c_header(pm):
    lines = ["#pragma once", "// GPIO map chosen from the board layout by Viaduct (kipcb pins --c)"]
    for ref, m in sorted(pm.items()):
        lines.append("// %s %s" % (ref, m.get("part", "")))
        for n in sorted(m["nets"], key=_natural):
            num = re.match(r"^(?:GPIO|IO|GP)(\d+)$", m["nets"][n])
            lines.append("#define PIN_%s %s" % (re.sub(r"\W", "_", n).upper(), num.group(1) if num else m["nets"][n]))
    return lines


def qmk(pm, design=None):
    """The matrix part of a QMK keyboard.json, or None when the nets aren't ROWn/COLn."""
    def name(l):
        m = re.match(r"^(?:GPIO|IO|GP)(\d+)$", l)
        return "GP" + m.group(1) if m else re.sub(r"^P(?=[A-K]\d)", "", l)
    for _, m in sorted(pm.items()):
        nets = m["nets"]
        rows = sorted((n for n in nets if re.match(r"^ROW\d+$", n)), key=_natural)
        cols = sorted((n for n in nets if re.match(r"^COL\d+$", n)), key=_natural)
        if not rows or not cols:
            continue
        out = {"matrix_pins": {"rows": [name(nets[n]) for n in rows], "cols": [name(nets[n]) for n in cols]}}
        direction = _diodes(design, rows, cols) if design is not None else None
        if direction:
            out["diode_direction"] = direction
        return out
    return None


def _diodes(design, rows, cols):
    """COL2ROW when the diodes' cathodes face the rows, ROW2COL the other way, None if unclear."""
    seen = set()
    for c in design.components:
        if not c.ref.startswith("D"):
            continue
        for p in c.sym.pins:
            net = design.pin_net.get((c.ref, p["number"]))
            if p["name"] in ("K", "A") and net in rows + cols:
                seen.add((p["name"] == "K") == (net in rows))
    return {True: "COL2ROW", False: "ROW2COL"}[seen.pop()] if len(seen) == 1 else None


def lock_text(pm):
    """The "assign" lock to paste into the spec so the pins never move again."""
    import json
    return ["%s: \"lock\": %s" % (ref, json.dumps({n: m["nets"][n] for n in sorted(m["nets"], key=_natural)}))
            for ref, m in sorted(pm.items())]


def hint(design):
    """A `kipcb check` note when many numbered lines are fixed to GPIOs in list order."""
    if getattr(design, "assign", None):
        return None
    for c in design.components:
        rows = []
        for p in c.sym.pins:
            m = re.match(r"^(?:GPIO|IO|GP)(\d+)", p["name"])
            net = design.pin_net.get((c.ref, p["number"]))
            if m and net and re.match(r"^[A-Za-z_]+\d+$", net):
                rows.append((int(m.group(1)), net))
        if len(rows) >= 10:
            return ("%s has %d numbered signals on fixed GPIOs. If no firmware depends on them, use \"assign\" "
                    "instead of connecting each one: the pins are then picked from the layout and route far more easily"
                    % (c.ref, len(rows)))
    return None
