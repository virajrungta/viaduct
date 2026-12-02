"""Board editing: change a routed board without starting over.

After a routed run, kipcb remembers what the board was built from. When the spec
changes later, `kipcb run` compares the two:

- parts whose footprint and placement hint are unchanged stay exactly where they are
  (a new value, part number or connection doesn't move a part);
- new parts, and parts with a new footprint or "place" hint, are placed around them;
- routing is kept on every net whose pins and parts didn't change; only the nets that
  did are routed again (the router treats the kept copper as fixed).

A value or part-number change therefore re-routes nothing, and adding a part routes a
handful of nets instead of the whole board. A change to the board itself (size,
layers, spacing, rules, net classes, rails) or one that moves most parts is a full
rebuild, as is any edit whose new parts don't fit around the existing layout.
"""

import json
import os
import shutil
import time

from . import paths, ui

# spec sections that shape the whole board: any change there is a full rebuild
BOARD_KEYS = ("board", "rules", "net_classes", "rails")
MIN_KEPT = 0.5          # below this share of parts kept in place, rebuild from scratch
TOL = 2000              # nm: "same position" after a save/load round trip
NEAR = 3000000          # nm: copper this close to a new/moved part may be ripped up


def _base_path(pdir):
    return os.path.join(paths.work(pdir), "edit_base.json")


def _prev_pcb(pdir, name):
    return os.path.join(paths.work(pdir), name + ".prev.kicad_pcb")


def fingerprint(d):
    """What the board's layout depends on (taken before any automatic fixes touch the design)."""
    # a deep copy: the run later pins the board's size on the same dicts
    return json.loads(json.dumps({
        "board": {k: d.raw.get(k) for k in BOARD_KEYS},
        "parts": {c.ref: {"fp": c.footprint_id, "place": c.place or {}} for c in d.components}}))


def save(pdir, fp0):
    """Remember the routed board's basis, so the next spec change can be an edit."""
    from . import report
    b = report._load(pdir, "build.json") or {}
    if not b.get("width"):
        return
    paths.save_json(_base_path(pdir), dict(fp0, size=[b["width"], b["height"]], layers=b.get("layers", 2)))


def forget(pdir):
    try:
        os.remove(_base_path(pdir))
    except OSError:
        pass


def plan(pdir, d):
    """What can stay: {"pinned": {ref: (x, y, rot)}, "placed": [refs], "removed": [refs], ...},
    or None when the change needs a full rebuild."""
    base = paths.load_json(_base_path(pdir), None)
    pcb = os.path.join(pdir, d.name + ".kicad_pcb")
    if not base or not os.path.exists(pcb):
        return None                            # never routed: an ordinary first build
    now = fingerprint(d)
    changed = [k for k in BOARD_KEYS if json.dumps(now["board"].get(k), sort_keys=True) !=
               json.dumps(base["board"].get(k), sort_keys=True)]
    if changed:
        ui.always("edit   the spec's %s changed, which reshapes the whole board; rebuilding it" % "/".join(changed))
        return None
    rots = paths.load_json(os.path.join(paths.reports(pdir), "placement.json"), {}) or {}
    from .kicad import pcbnew
    from .pcbgen import ORIGIN
    board = pcbnew().LoadBoard(pcb)
    pos = {fp.GetReference(): fp.GetPosition() for fp in board.GetFootprints()}
    ox, oy = ORIGIN
    pinned, placed = {}, []
    for ref, p in now["parts"].items():
        old = base["parts"].get(ref)
        if (old and old["fp"] == p["fp"] and json.dumps(old["place"], sort_keys=True) ==
                json.dumps(p["place"], sort_keys=True) and ref in pos and ref in rots):
            q = pos[ref]
            pinned[ref] = (q.x / 1e6 - ox, q.y / 1e6 - oy, rots[ref]["rot"])
        else:
            placed.append(ref)
    if len(pinned) < max(1, MIN_KEPT * len(now["parts"])):
        ui.always("edit   %d of %d parts changed; rebuilding the whole board" % (len(placed), len(now["parts"])))
        return None
    removed = sorted(set(base["parts"]) - set(now["parts"]))
    return {"pinned": pinned, "placed": sorted(placed), "removed": removed,
            "W": base["size"][0], "H": base["size"][1], "layers": base.get("layers", 2)}


def _nets(board):
    """net name -> frozenset of (ref, pad) on it, ignoring single-pad and no-net pads."""
    nets = {}
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            name = pad.GetNetname()
            if name:
                nets.setdefault(name, set()).add((fp.GetReference(), pad.GetNumber()))
    return {n: frozenset(s) for n, s in nets.items() if len(s) > 1}


def _place_key(fp):
    p = fp.GetPosition()
    return (p.x, p.y, round(fp.GetOrientationDegrees()) % 360, fp.IsFlipped(), fp.GetFPIDAsString())


def _same(a, b):
    return (abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL and a[2:] == b[2:])


def transplant(old_pcb, new_pcb, ground=None):
    """Copy the old board's routing onto the rebuilt board, keeping everything the change
    didn't touch: copper near a new, moved or removed part is cut away and the loose ends
    that leaves are trimmed back, so the router only has to make the missing connections.
    Returns (untouched nets, nets to (re)connect, tracks kept)."""
    from .kicad import pcbnew
    from .route import via_width
    pn = pcbnew()
    old, new = pn.LoadBoard(old_pcb), pn.LoadBoard(new_pcb)
    old_fps = {fp.GetReference(): fp for fp in old.GetFootprints()}
    new_fps = {fp.GetReference(): fp for fp in new.GetFootprints()}
    old_key = {r: _place_key(fp) for r, fp in old_fps.items()}
    moved = {r for r, fp in new_fps.items() if r not in old_key or not _same(old_key[r], _place_key(fp))}
    gone = {r for r in old_fps if r not in new_fps} | (moved & set(old_fps))
    on, nn = _nets(old), _nets(new)
    clear = new.GetDesignSettings().m_MinClearance
    boxes = []                       # copper can't stay here: new/moved parts, and removed ones
    for r in moved:
        bb = new_fps[r].GetBoundingBox(False, False)
        bb.Inflate(clear)
        boxes.append(bb)
    for r in gone:
        boxes.append(old_fps[r].GetBoundingBox(False, False))

    def hits(item):
        b = item.GetBoundingBox()
        return any(b.Intersects(x) for x in boxes)

    # a net whose surviving pins all stay on it (under the same name) keeps its copper
    keepable = {n for n in nn if n in on and {p for p in on[n] if p[0] not in gone} <= nn[n]}
    items = [t for t in old.GetTracks() if not t.IsLocked() and t.GetClass() in ("PCB_TRACK", "PCB_VIA")]
    ends = [(p.x, p.y) for t in items if t.GetClass() == "PCB_TRACK" for p in (t.GetStart(), t.GetEnd())]

    def stitching(v):
        # ground stitching vias are re-sprinkled after the pour; keep only vias a track uses
        if v.GetClass() != "PCB_VIA" or v.GetNetname() != ground:
            return False
        p, r = v.GetPosition(), max(via_width(v) // 2, 1)
        return not any(abs(x - p.x) <= r and abs(y - p.y) <= r for x, y in ends)

    items = [t for t in items if not stitching(t)]
    before = {}
    for t in items:
        before[t.GetNetname()] = before.get(t.GetNetname(), 0) + 1
    kept = [t for t in items if t.GetNetname() in keepable and not hits(t)]
    # locked copper (fan-out stubs, plane vias) isn't copied, routing makes it again; tracks
    # ending on it are still connected
    fixed = [t for t in old.GetTracks() if t.IsLocked() and not hits(t)]
    kept = _trim(kept, [p for r, fp in old_fps.items() if r not in gone for p in fp.Pads()], fixed)
    after = {}
    n = 0
    for t in kept:
        net = new.FindNet(t.GetNetname())
        if net is None:
            continue
        after[t.GetNetname()] = after.get(t.GetNetname(), 0) + 1
        if t.GetClass() == "PCB_VIA":
            v = pn.PCB_VIA(new)
            v.SetPosition(pn.VECTOR2I(t.GetPosition().x, t.GetPosition().y))
            v.SetWidth(via_width(t))
            v.SetDrill(t.GetDrill())
            v.SetNet(net)
            new.Add(v)
        else:
            c = pn.PCB_TRACK(new)
            c.SetStart(pn.VECTOR2I(t.GetStart().x, t.GetStart().y))
            c.SetEnd(pn.VECTOR2I(t.GetEnd().x, t.GetEnd().y))
            c.SetWidth(t.GetWidth())
            c.SetLayer(t.GetLayer())
            c.SetNet(net)
            new.Add(c)
        n += 1
    pn.SaveBoard(new_pcb, new)
    untouched = sorted(m for m in keepable if on[m] == nn[m] and after.get(m, 0) == before.get(m, 0))
    # nets whose kept copper runs right past a new or moved part: if routing around them
    # fails, the router rips these up too (a part's pins need room to escape)
    near = []
    for r in moved:
        bb = new_fps[r].GetBoundingBox(False, False)
        bb.Inflate(NEAR)
        near.append(bb)
    crowd = sorted({t.GetNetname() for t in kept if any(t.GetBoundingBox().Intersects(b) for b in near)})
    return untouched, sorted(set(nn) - set(untouched)), n, crowd


def _on_segment(p, s):
    a, b = s.GetStart(), s.GetEnd()
    if (p.x, p.y) in ((a.x, a.y), (b.x, b.y)):
        return False                 # an endpoint is a junction only if counted in pts
    dx, dy = b.x - a.x, b.y - a.y
    L = dx * dx + dy * dy
    if not L:
        return False
    t = max(0.0, min(1.0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / float(L)))
    ex, ey = a.x + t * dx - p.x, a.y + t * dy - p.y
    w = s.GetWidth() / 2.0 if hasattr(s, "GetWidth") else 0
    return ex * ex + ey * ey <= max(w, 1000) ** 2


def _trim(items, pads, fixed=()):
    """Drop track ends left hanging (they led to a part that moved or went away), repeatedly,
    and vias no track reaches any more. `pads`: the pads of the parts that stayed; `fixed`:
    locked copper that stays (it anchors tracks but isn't trimmed)."""
    from .route import via_width
    anchor = {}
    for t in fixed:
        if t.GetClass() == "PCB_TRACK":
            for p in (t.GetStart(), t.GetEnd()):
                anchor[(p.x, p.y, t.GetNetname())] = 1
    fixed_vias = [(t.GetPosition(), via_width(t) // 2, t.GetNetname()) for t in fixed if t.GetClass() == "PCB_VIA"]
    segs_fixed = [t for t in fixed if t.GetClass() == "PCB_TRACK"]
    while True:
        pts = dict(anchor)
        segs = segs_fixed + [t for t in items if t.GetClass() == "PCB_TRACK"]
        for t in items:
            if t.GetClass() == "PCB_TRACK":
                for p in (t.GetStart(), t.GetEnd()):
                    k = (p.x, p.y, t.GetNetname())
                    pts[k] = pts.get(k, 0) + 1
        vias = fixed_vias + [(t.GetPosition(), via_width(t) // 2, t.GetNetname())
                             for t in items if t.GetClass() == "PCB_VIA"]

        def anchored(p, net):
            if pts.get((p.x, p.y, net), 0) > 1 or (p.x, p.y, net) in anchor:
                return True
            if any(vn == net and abs(q.x - p.x) <= r and abs(q.y - p.y) <= r for q, r, vn in vias):
                return True
            if any(pad.GetNetname() == net and pad.HitTest(p) for pad in pads):
                return True
            # a T-junction: the router often ends a track on the middle of another one
            return any(s.GetNetname() == net and _on_segment(p, s) for s in segs)

        def reached(v):
            q, r, net = v.GetPosition(), via_width(v) // 2, v.GetNetname()
            return any(n_ == net and abs(x - q.x) <= r and abs(y - q.y) <= r for (x, y, n_) in pts)

        keep = [t for t in items if (reached(t) if t.GetClass() == "PCB_VIA" else
                                 anchored(t.GetStart(), t.GetNetname()) and anchored(t.GetEnd(), t.GetNetname()))]
        if len(keep) == len(items):
            return keep
        items = keep


def start(spec_path, out, pdir, d):
    """Rebuild the board as an edit of the last routed one. Returns a summary dict, or None
    when the change needs a full rebuild (then the caller builds as usual)."""
    t0 = time.time()
    p = plan(pdir, d)
    if not p:
        return None
    pcb = os.path.join(pdir, d.name + ".kicad_pcb")
    prev = _prev_pcb(pdir, d.name)
    shutil.copy2(pcb, prev)
    from . import report
    unrouted_before = (report._load(pdir, "route.json") or {}).get("unconnected", 0) or 0
    saved = dict(d.board)
    d.board["width"], d.board["height"], d.board["layers"] = p["W"], p["H"], p["layers"]
    from . import build as buildmod, preflight
    rc = buildmod.build(spec_path, out, render=True, design=d, pinned=p["pinned"])
    if rc == 2 or preflight.run(pdir, d.name, d, quiet=True):
        d.board.clear()
        d.board.update(saved)
        ui.always("edit   %s doesn't fit around the existing layout; rebuilding the whole board" %
                  (", ".join(p["placed"][:4]) or "the change"))
        return None
    ground = d.board.get("ground_pour", "GND")
    kept, reroute, ntracks, crowd = transplant(prev, pcb, ground)
    info = {"kept_parts": len(p["pinned"]), "placed": p["placed"], "removed": p["removed"],
            "kept_nets": len(kept), "reroute": reroute, "tracks_kept": ntracks, "crowd": crowd,
            "unrouted_before": unrouted_before,
            "seconds": round(time.time() - t0)}
    paths.save_json(os.path.join(paths.reports(pdir), "edit.json"), info)
    return info


def summary(info):
    bits = ["kept %d part(s) in place" % info["kept_parts"]]
    if info["placed"]:
        bits.append("placed %s" % ", ".join(info["placed"][:6]) +
                    (" +%d" % (len(info["placed"]) - 6) if len(info["placed"]) > 6 else ""))
    if info["removed"]:
        bits.append("removed %s" % ", ".join(info["removed"][:6]))
    bits.append("kept the routing on %d net(s)" % info["kept_nets"])
    bits.append("%d net(s) to (re)connect%s" % (len(info["reroute"]), (": " + ", ".join(info["reroute"][:5]) +
                                                                  (" ..." if len(info["reroute"]) > 5 else ""))
                                           if info["reroute"] else ""))
    return "; ".join(bits)
