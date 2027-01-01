"""Autorouting with Freerouting (Specctra DSN/SES round trip) and ground pours."""

import glob
import json
import math
import os
import re
import shutil
import subprocess
import time

from . import checks, kienv, render as rendermod
from . import ui
from .kicad import mm, pcbnew

# Freerouting >= 2.2 needs Java 25; 2.1.0 runs on Java 21+.
LATEST_FOR_JAVA = [(25, "2.4.1"), (21, "2.1.0")]
URL = "https://github.com/freerouting/freerouting/releases/download/v{v}/freerouting-{v}.jar"


def java_version():
    java = shutil.which("java")
    if not java:
        return None
    try:
        p = subprocess.run([java, "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=20)
    except Exception:
        return None
    m = re.search(r'version "(\d+)(?:\.(\d+))?', p.stdout)
    if not m:
        return None
    major = int(m.group(1))
    return int(m.group(2)) if major == 1 and m.group(2) else major


def find_jar():
    env = os.environ.get("KIPCB_FREEROUTING_JAR")
    if env and os.path.exists(env):
        return env
    jars = sorted(glob.glob(os.path.join(kienv.cache_dir(), "freerouting-*.jar")))
    return jars[-1] if jars else None


def setup(version=None):
    jv = java_version()
    if not jv:
        ui.say("Java not found. Install a JRE (Java 21+; Java 25 for the newest Freerouting), e.g. %s." % (
            "`winget install EclipseAdoptium.Temurin.21.JDK`" if kienv.WINDOWS else "`brew install --cask temurin`"))
        return 1
    if version is None:
        for need, v in LATEST_FOR_JAVA:
            if jv >= need:
                version = v
                break
    if version is None:
        ui.say("Java %d is too old; Freerouting needs Java 21+." % jv)
        return 1
    dest = os.path.join(kienv.cache_dir(), "freerouting-%s.jar" % version)
    if os.path.exists(dest):
        ui.say("already installed: %s" % dest)
        return 0
    url = URL.format(v=version)
    ui.say("downloading %s (Java %d detected)" % (url, jv))
    tmp = dest + ".part"
    try:
        from urllib.request import urlopen
        with urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
    except Exception as e:
        if not shutil.which("curl"):
            raise RuntimeError("download failed: %s" % e)
        try:
            subprocess.run(["curl", "-fsSL", "--max-time", "600", "-o", tmp, url], check=True, timeout=660)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e2:
            if os.path.exists(tmp):
                os.remove(tmp)            # never leave a half-downloaded jar behind
            raise RuntimeError("download failed: %s" % e2)
    os.replace(tmp, dest)
    ui.say("installed: %s (%.1f MB)" % (dest, os.path.getsize(dest) / 1e6))
    return 0


def _delete(board, item):
    # Delete() frees the item on the C++ side; Remove() leaves SWIG owning a dangling wrapper
    if hasattr(board, "Delete"):
        board.Delete(item)
    else:
        board.Remove(item)


def _zones(board):
    return [board.GetArea(i) for i in range(board.GetAreaCount())]


def _strip_routing(board):
    for t in list(board.GetTracks()):
        _delete(board, t)
    for z in _zones(board):
        if not z.GetIsRuleArea():
            _delete(board, z)


def _outline_poly(board):
    pn = pcbnew()
    poly = pn.SHAPE_POLY_SET()
    ok = board.GetBoardPolygonOutlines(poly)
    if not ok or poly.OutlineCount() == 0:
        bb = board.GetBoardEdgesBoundingBox()
        poly = pn.SHAPE_POLY_SET()
        poly.NewOutline()
        for x, y in ((bb.GetLeft(), bb.GetTop()), (bb.GetRight(), bb.GetTop()),
                     (bb.GetRight(), bb.GetBottom()), (bb.GetLeft(), bb.GetBottom())):
            poly.Append(x, y)
    return poly


def add_pours(board, net_name, clearance, layers=None):
    pn = pcbnew()
    net = board.FindNet(net_name)
    if net is None:
        return 0
    poly = _outline_poly(board)
    count = 0
    ids = layers or [pn.F_Cu, pn.B_Cu]
    for layer in ids:
        z = pn.ZONE(board)
        z.SetLayer(layer)
        z.SetNet(net)
        # write into the zone's own outline: SetOutline() takes ownership of a
        # pointer that Python would garbage-collect underneath it
        chain = poly.Outline(0)
        outline = z.Outline()
        outline.NewOutline()
        for i in range(chain.PointCount()):
            pt = chain.CPoint(i)
            outline.Append(pt.x, pt.y)
        z.SetLocalClearance(mm(clearance))
        z.SetMinThickness(mm(0.25))
        z.SetThermalReliefGap(mm(0.5))
        z.SetThermalReliefSpokeWidth(mm(0.5))
        z.SetPadConnection(pn.ZONE_CONNECTION_THERMAL)
        z.SetIslandRemovalMode(pn.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(0)
        z.SetZoneName("%s_%s" % (net_name.strip("/"), board.GetLayerName(layer)))
        board.Add(z)
        count += 1
    _fill(board)
    return count


def _fill(board):
    pn = pcbnew()
    board.BuildConnectivity()
    zones = board.Zones()          # keep a reference for the duration of the fill
    filler = pn.ZONE_FILLER(board)
    filler.Fill(zones)


def add_stitching_vias(board, net_name, pitch=5.0, drill=0.3, dia=0.6):
    """Sprinkle vias joining top and bottom pours where both layers are filled."""
    pn = pcbnew()
    net = board.FindNet(net_name)
    if net is None:
        return 0
    zones = [z for z in _zones(board) if z.GetNetname() == net_name and not z.GetIsRuleArea()]
    top = [z for z in zones if z.GetLayer() == pn.F_Cu]
    bot = [z for z in zones if z.GetLayer() == pn.B_Cu]
    if not top or not bot:
        return 0
    bb = board.GetBoardEdgesBoundingBox()
    r = mm(dia / 2 + 0.6)   # needs this much solid copper around it on both layers
    # the pour test samples a few points, so a diagonal track can slip between them:
    # also keep real clearance (+ margin) from every other net's copper
    keep = mm(dia / 2) + board.GetDesignSettings().m_MinClearance + mm(0.25)
    code = net.GetNetCode()
    foreign = [t for t in board.GetTracks() if t.GetNetCode() != code]
    foreign += [p for f in board.GetFootprints() for p in f.Pads() if p.GetNetCode() != code]

    def clear_of_others(x, y):
        q = pn.VECTOR2I(x, y)
        for o in foreign:
            b = o.GetBoundingBox()
            if b.GetRight() < x - keep or b.GetX() > x + keep or b.GetBottom() < y - keep or b.GetY() > y + keep:
                continue
            if o.HitTest(q, keep):
                return False
        return True

    added = 0
    y = bb.GetTop() + mm(pitch / 2)
    while y < bb.GetBottom():
        x = bb.GetLeft() + mm(pitch / 2)
        while x < bb.GetRight():
            ok = True
            for z in (top[0], bot[0]):
                fp = z.GetFilledPolysList(z.GetLayer())
                for dx, dy in ((0, 0), (r, 0), (-r, 0), (0, r), (0, -r)):
                    if not fp.Contains(pn.VECTOR2I(x + dx, y + dy)):
                        ok = False
                        break
                if not ok:
                    break
            if ok and clear_of_others(x, y):
                v = pn.PCB_VIA(board)
                v.SetPosition(pn.VECTOR2I(x, y))
                v.SetDrill(mm(drill)); v.SetWidth(mm(dia))
                v.SetNet(net)
                board.Add(v)
                added += 1
            x += mm(pitch)
        y += mm(pitch)
    if added:
        _fill(board)
    return added


def stitch_islands(board, net_name, drill=0.3, dia=0.6, step=0.2):
    """A via for each piece of pour the stitching grid missed (V3.4). A small island between
    tracks is real copper on the net but joined to nothing: one via to the other side's pour
    connects it. Returns the vias added."""
    pn = pcbnew()
    net = board.FindNet(net_name)
    zones = [z for z in _zones(board) if z.GetNetname() == net_name and not z.GetIsRuleArea()]
    fills = {lay: [z.GetFilledPolysList(lay) for z in zones if z.GetLayer() == lay] for lay in (pn.F_Cu, pn.B_Cu)}
    if net is None or not all(fills.values()):
        return 0
    code = net.GetNetCode()
    tracks = list(board.GetTracks())
    pads = [p for f in board.GetFootprints() for p in f.Pads()]
    ties = [t.GetPosition() for t in tracks if t.GetClass() == "PCB_VIA" and t.GetNetCode() == code]
    ties += [p.GetPosition() for p in pads if p.GetNetCode() == code and p.GetAttribute() == pn.PAD_ATTRIB_PTH]
    keep = mm(dia / 2) + board.GetDesignSettings().m_MinClearance + mm(0.05)
    # other nets' copper, and every pad: a via in a pad would wick its solder away
    blocked = [(o, o.GetBoundingBox()) for o in [t for t in tracks if t.GetNetCode() != code] + pads]
    keepouts = [z for z in board.Zones() if z.GetIsRuleArea() and z.GetDoNotAllowVias()]
    keepouts += [z for f in board.GetFootprints() for z in f.Zones() if z.GetIsRuleArea() and z.GetDoNotAllowVias()]
    r, added = mm(dia / 2), 0
    ring = [(0, 0), (r, 0), (-r, 0), (0, r), (0, -r)] + [(int(a * r * 0.71), int(b * r * 0.71)) for a in (1, -1) for b in (1, -1)]

    def free(q):
        for o, b in blocked:
            if (b.GetX() - keep <= q.x <= b.GetRight() + keep and b.GetY() - keep <= q.y <= b.GetBottom() + keep
                    and o.HitTest(q, int(keep))):
                return False
        return not any(z.Outline().Contains(q) for z in keepouts)

    for lay, other in ((pn.B_Cu, pn.F_Cu), (pn.F_Cu, pn.B_Cu)):
        for poly in fills[lay]:
            for i in range(poly.OutlineCount()):
                one = pn.SHAPE_POLY_SET()
                one.AddOutline(poly.Outline(i))
                for h in range(poly.HoleCount(i)):
                    one.AddHole(poly.Hole(i, h))
                if any(one.Contains(t) for t in ties):
                    continue
                bb = poly.Outline(i).BBox()
                spot, y = None, bb.GetTop()
                while spot is None and y <= bb.GetBottom():
                    x = bb.GetLeft()
                    while x <= bb.GetRight():
                        around = [pn.VECTOR2I(int(x + dx), int(y + dy)) for dx, dy in ring]
                        if (one.Contains(around[0]) and all(one.Contains(q) for q in around)
                                and all(any(f.Contains(q) for f in fills[other]) for q in around) and free(around[0])):
                            spot = around[0]
                            break
                        x += mm(step)
                    y += mm(step)
                if spot is None:
                    continue
                v = pn.PCB_VIA(board)
                v.SetPosition(spot)
                v.SetDrill(mm(drill)); v.SetWidth(mm(dia))
                v.SetNet(net)
                board.Add(v)
                ties.append(spot)
                added += 1
    if added:
        _fill(board)
    return added


def _has_planes(pn, board):
    return any(board.GetLayerType(l) == pn.LT_POWER for l in board.GetEnabledLayers().CuStack())


def _rules_file(board, path, bottom_cost, fanout=False):
    """Freerouting autoroute settings. Making the bottom layer expensive keeps
    signals on top so the bottom stays an unbroken ground plane (less noise)."""
    pn = pcbnew()
    # plane layers are not routing layers: leave them out so the router doesn't run tracks there
    names = [board.GetLayerName(l) for l in board.GetEnabledLayers().CuStack()
             if board.GetLayerType(l) != pn.LT_POWER]
    lines = ["(rules PCB board", "  (snap_angle fortyfive_degree)", "  (autoroute_settings",
             "    (fanout %s) (autoroute on) (postroute on) (vias on)" % ("on" if fanout else "off"),
             "    (via_costs 50) (plane_via_costs 5) (start_ripup_costs 100) (start_pass_no 1)"]
    for i, n in enumerate(names):
        bottom = (i == len(names) - 1)
        pref, against = (bottom_cost, bottom_cost * 1.5) if bottom else (1.0, 2.0)
        lines.append("    (layer_rule %s (active on) (preferred_direction %s)"
                     " (preferred_direction_trace_costs %.2f) (against_preferred_direction_trace_costs %.2f))"
                     % (n, "horizontal" if i % 2 == 0 else "vertical", pref, against))
    lines += ["  )", ")"]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def _export_dsn(pn, board, dsn):
    """Export for Freerouting with stacked duplicate pads hidden.

    Connectors like USB-C stack two same-net pads at one spot (A4/B9). Freerouting
    treats the duplicate as a separate pin in a crowded pin row and often fails
    to reach it. Hiding the duplicate's copper layers only while the DSN is
    written leaves the board untouched, and the stacked pad is still connected
    because it overlaps the routed one."""
    hidden = []
    for fp in board.GetFootprints():
        seen = {}
        for pad in fp.Pads():
            if not pad.GetNetname():
                continue
            key = (pad.GetPosition().x, pad.GetPosition().y, pad.GetNetname(), pad.GetSize().x, pad.GetSize().y)
            if key in seen:
                hidden.append((pad, pad.GetLayerSet()))
                pad.SetLayerSet(pn.LSET())
            else:
                seen[key] = pad
    # Freerouting rounds coordinates differently from KiCad, which can leave a
    # trace a few microns inside the clearance. Ask it for 0.01 mm extra.
    ns = board.GetDesignSettings().m_NetSettings
    classes = [ns.GetDefaultNetclass()] + [ns.GetNetClassByName(n) for n in _class_names(ns)]
    saved = [(nc, nc.GetClearance()) for nc in classes]
    for nc, clr in saved:
        nc.SetClearance(clr + mm(0.01))
    ns.ClearAllCaches()
    try:
        ok = pn.ExportSpecctraDSN(board, dsn)
        if ok:
            ds = board.GetDesignSettings()
            inset = (ds.m_CopperEdgeClearance - ns.GetDefaultNetclass().GetClearance()) / 1e3 - 10
            _inset_boundary(dsn, inset)
    finally:
        for pad, layers in hidden:
            pad.SetLayerSet(layers)
        for nc, clr in saved:
            nc.SetClearance(clr)
        ns.ClearAllCaches()
    return ok


def _prepare(pn, board, jar, dsn, ses, passes, timeout, bottom_cost=None, fanout=False, protect=False):
    """Export the router input for the board as it is now; return (command, log path).
    protect: the router must keep the existing wires (kipcb's fan-out stubs) as they are."""
    if not _export_dsn(pn, board, dsn):
        raise RuntimeError("DSN export failed")
    if protect:
        with open(dsn) as f:
            text = f.read()
        with open(dsn, "w") as f:
            f.write(text.replace("(type route)", "(type protect)"))
    rules = dsn[:-4] + ".rules"
    if os.path.exists(rules):
        os.remove(rules)
    extra = []
    # boards with inner planes (stackup.py): Freerouting reaches a plane from a surface pad
    # in its fan-out pass (a short stub and a via); without it the plane nets stay unrouted
    if _has_planes(pn, board):
        fanout = True
    if bottom_cost:
        _rules_file(board, rules, bottom_cost, fanout)
        extra = ["-dr", rules]
    if fanout:      # short escape stubs + vias from fine-pitch pins before the main routing
        extra += ["--router.fanout.enabled=true"]
    if os.path.exists(ses):
        os.remove(ses)
    budget = max(10, timeout)
    # apple.awt.UIElement: Java still starts its macOS UI layer with the GUI off, which puts a
    # Java icon in the Dock and pulls focus away from whatever the user is doing (Chrome...)
    # every time an attempt starts. As a background element it never takes focus.
    cmd = ["java", "-Dapple.awt.UIElement=true", "-jar", jar, "-de", dsn, "-do", ses] + extra + ["-mp", str(passes),
           "--router.max_passes=%d" % passes,
           "--router.job_timeout=%02d:%02d:%02d" % (budget // 3600, budget % 3600 // 60, budget % 60),
           "--gui.enabled=false",
           # Freerouting reports usage to its developers unless told not to; Viaduct sends nothing
           "--usage_and_diagnostic_data.disable_analytics=true", "--profile.allow_telemetry=false"]
    return cmd, dsn[:-4] + ".log"


def _launch(cmd, log_path, cwd):
    log = open(log_path, "w")
    try:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=cwd)
    except OSError:
        log.close()
        raise
    proc._kipcb_log = log
    return proc


PASS_RE = re.compile(r"pass #(\d+).*?\((\d+) unrouted\)")


def _collect(proc, timeout, log_path, ses, tick=None):
    """Wait for a router process; return its unrouted count (raises if it produced nothing).
    tick(pass_no, unrouted): called about every second with Freerouting's latest pass (V3:
    the live routing bar)."""
    t0 = time.time()
    pos = 0
    while True:
        try:
            proc.wait(timeout=1.0)
            break
        except subprocess.TimeoutExpired:
            pass
        if time.time() - t0 > timeout:
            proc.kill()
            proc.wait()
            break
        if tick:
            try:
                with open(log_path, errors="replace") as f:
                    f.seek(pos)
                    chunk = f.read()
                    pos = f.tell()
                hits = PASS_RE.findall(chunk)
                if hits:
                    tick(int(hits[-1][0]), int(hits[-1][1]))
            except (OSError, ValueError):
                pass
    proc._kipcb_log.close()
    with open(log_path, errors="replace") as f:
        text = f.read()
    if not os.path.exists(ses):
        ui.say(text[-1500:])
        raise RuntimeError("Freerouting produced no session file (log: %s)" % log_path)
    m = re.findall(r'"incomplete_count":\s*(\d+)', text) or re.findall(r"\((\d+) unrouted\)", text)
    return int(m[-1]) if m else 0


def _freeroute(pn, board, jar, dsn, ses, out, passes, timeout, bottom_cost=None):
    """Run one routing attempt to completion; return the number of unrouted connections."""
    cmd, log_path = _prepare(pn, board, jar, dsn, ses, passes, timeout, bottom_cost)
    return _collect(_launch(cmd, log_path, out), timeout + 20, log_path, ses)


def parallel_attempts():
    """How many routing strategies to run at once. One: two Freerouting processes running
    side by side interfere (both spin through hundreds of passes and leave connections
    unrouted), while one alone usually finishes a normal board in seconds."""
    env = os.environ.get("KIPCB_ROUTE_PARALLEL")
    if env and env.isdigit():
        return max(1, int(env))
    return 1




def bottom_signal_length(board, ground=None):
    """mm of non-ground track on the bottom copper layer (each mm slices the ground plane)."""
    pn = pcbnew()
    gnd = ground or _guess_ground(board)
    return sum(t.GetLength() for t in board.GetTracks()
               if t.GetClass() == "PCB_TRACK" and t.GetLayer() == pn.B_Cu and t.GetNetname() != gnd) / 1e6


def heal_dangling(board, max_gap=1.5):
    """Bridge track ends that stop just short of a same-net pad.

    Freerouting's pad geometry can differ slightly from KiCad's for stacked or
    custom pads, leaving a stub that misses the pad by a fraction of a mm."""
    pn = pcbnew()
    tracks = [t for t in board.GetTracks() if t.GetClass() == "PCB_TRACK"]
    vias = [t for t in board.GetTracks() if t.GetClass() == "PCB_VIA"]
    pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
    tol = mm(0.001)
    # group by net once: touches() only ever looks at same-net items
    pads_by_net, vias_by_net, tracks_by_net = {}, {}, {}
    for p in pads:
        pads_by_net.setdefault(p.GetNetCode(), []).append(p)
    for v in vias:
        vias_by_net.setdefault(v.GetNetCode(), []).append(v)
    for t in tracks:
        tracks_by_net.setdefault(t.GetNetCode(), []).append(t)

    def touches(pt, net, layer, skip):
        for p in pads_by_net.get(net, ()):
            if p.IsOnLayer(layer) and p.HitTest(pt):
                return True
        for v in vias_by_net.get(net, ()):
            if v.HitTest(pt):
                return True
        for t in tracks_by_net.get(net, ()):
            if t is skip or t.GetLayer() != layer:
                continue
            for q in (t.GetStart(), t.GetEnd()):
                if abs(q.x - pt.x) <= tol and abs(q.y - pt.y) <= tol:
                    return True
            if t.HitTest(pt, 0):
                return True
        return False

    clearance = board.GetDesignSettings().m_MinClearance

    def nearest_on_pad(p, pt):
        # closest point of the pad's bounding box, pulled slightly inside it
        bb = p.GetBoundingBox()
        inset = mm(0.05)
        x = min(max(pt.x, bb.GetLeft() + inset), bb.GetRight() - inset)
        y = min(max(pt.y, bb.GetTop() + inset), bb.GetBottom() - inset)
        q = pn.VECTOR2I(int(x), int(y))
        return q if p.HitTest(q) else p.GetPosition()

    def near(item, x0, y0, x1, y1):
        bb = item.GetBoundingBox()
        return not (bb.GetRight() < x0 or bb.GetX() > x1 or bb.GetBottom() < y0 or bb.GetY() > y1)

    def collides(a, b, net, layer, width):
        steps = max(2, int(((b.x - a.x) ** 2 + (b.y - a.y) ** 2) ** 0.5 / mm(0.05)))
        reach = int(clearance + width / 2)
        # only items whose box comes within reach of the segment can collide with it
        x0, x1 = min(a.x, b.x) - reach, max(a.x, b.x) + reach
        y0, y1 = min(a.y, b.y) - reach, max(a.y, b.y) + reach
        others = [p for p in pads if p.GetNetCode() != net and p.IsOnLayer(layer) and near(p, x0, y0, x1, y1)]
        others += [o for o in tracks if o.GetNetCode() != net and o.GetLayer() == layer and near(o, x0, y0, x1, y1)]
        others += [v for v in vias if v.GetNetCode() != net and near(v, x0, y0, x1, y1)]
        if not others:
            return False
        for i in range(steps + 1):
            q = pn.VECTOR2I(int(a.x + (b.x - a.x) * i / steps), int(a.y + (b.y - a.y) * i / steps))
            for o in others:
                if o.HitTest(q, reach):
                    return True
        return False

    healed = 0
    for t in list(tracks):
        for pt in (t.GetStart(), t.GetEnd()):
            if touches(pt, t.GetNetCode(), t.GetLayer(), t):
                continue
            cands = []
            for p in pads_by_net.get(t.GetNetCode(), ()):
                if not p.IsOnLayer(t.GetLayer()):
                    continue
                q = nearest_on_pad(p, pt)
                d = ((q.x - pt.x) ** 2 + (q.y - pt.y) ** 2) ** 0.5
                if d <= mm(max_gap):
                    cands.append((d, p, q))
            for d, p, q in sorted(cands, key=lambda c: c[0]):
                w = min(t.GetWidth(), p.GetSize().x, p.GetSize().y)
                if collides(pt, q, t.GetNetCode(), t.GetLayer(), w):
                    continue
                seg = pn.PCB_TRACK(board)
                seg.SetStart(pt)
                seg.SetEnd(q)
                seg.SetWidth(w)
                seg.SetLayer(t.GetLayer())
                seg.SetNet(t.GetNet())
                board.Add(seg)
                tracks.append(seg)
                tracks_by_net.setdefault(seg.GetNetCode(), []).append(seg)
                healed += 1
                break
    return healed


def widen_power(board, nets, target, floor=0.3, step=0.05):
    """V3.2: grow power tracks back to the Power class width where there is room.

    Routing attempts that route power at signal width (to finish a crowded board) leave every
    power trace at 0.25 mm. Each power segment narrower than `target` (mm) is widened to the
    widest of target, target - step, ... down to `floor` that keeps clearance to every other
    net's copper on its layer and to the board edge. Short necks into a fine-pitch pad stay
    narrow on their own: widening them would touch the neighbouring pads. Returns
    [(track, old width)] so the caller can undo it."""
    pn = pcbnew()
    ns = board.GetDesignSettings().m_NetSettings
    clr = ns.GetDefaultNetclass().GetClearance() + mm(0.01)
    edge_clr = board.GetDesignSettings().m_CopperEdgeClearance + mm(0.01)
    edge = board.GetBoardEdgesBoundingBox()
    tracks = [t for t in board.GetTracks() if t.GetClass() == "PCB_TRACK"]
    vias = [t for t in board.GetTracks() if t.GetClass() == "PCB_VIA"]
    pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
    want = [t for t in tracks if t.GetNetname() in nets and t.GetNetClassName() not in ("PowerFine", "Fine")
            and t.GetWidth() < mm(target) - 1000]
    widths = []
    w = target
    while w >= floor - 1e-9:
        widths.append(mm(round(w, 3)))
        w -= step

    def near(item, x0, y0, x1, y1):
        bb = item.GetBoundingBox()
        return not (bb.GetRight() < x0 or bb.GetX() > x1 or bb.GetBottom() < y0 or bb.GetY() > y1)

    def fits(t, width):
        a, b = t.GetStart(), t.GetEnd()
        half = width // 2
        for p in (a, b):              # copper-to-edge clearance (the outline's box; boards are rectangles)
            if min(p.x - edge.GetLeft(), edge.GetRight() - p.x, p.y - edge.GetTop(), edge.GetBottom() - p.y) < half + edge_clr:
                return False
        reach = int(clr + half)
        x0, x1 = min(a.x, b.x) - reach, max(a.x, b.x) + reach
        y0, y1 = min(a.y, b.y) - reach, max(a.y, b.y) + reach
        net, layer = t.GetNetCode(), t.GetLayer()
        others = [p for p in pads if p.GetNetCode() != net and p.IsOnLayer(layer) and near(p, x0, y0, x1, y1)]
        others += [o for o in tracks if o.GetNetCode() != net and o.GetLayer() == layer and near(o, x0, y0, x1, y1)]
        others += [v for v in vias if v.GetNetCode() != net and near(v, x0, y0, x1, y1)]
        if not others:
            return True
        steps = max(2, int(math.hypot(b.x - a.x, b.y - a.y) / mm(0.05)))
        for i in range(steps + 1):
            q = pn.VECTOR2I(int(a.x + (b.x - a.x) * i / steps), int(a.y + (b.y - a.y) * i / steps))
            for o in others:
                if o.HitTest(q, reach):
                    return False
        return True

    changed = []
    for t in sorted(want, key=lambda t: -t.GetLength()):      # long runs first: they matter most
        for wd in widths:
            if wd <= t.GetWidth():
                break
            if fits(t, wd):
                changed.append((t, t.GetWidth()))
                t.SetWidth(wd)
                break
    return changed


def net_gaps(board, skip=()):
    """Where routing is still missing, found from the copper itself: for every net whose pads,
    tracks and vias form more than one connected group, the shortest gap between the group
    holding most of its pads and each other group. Returns [(netname, (x0, y0), (x1, y1))]
    in board units. Nets in skip (planes, poured ground) are left out."""
    pn = pcbnew()
    tol = mm(0.001)
    by_net = {}
    for p in board.GetPads():
        if p.GetNetCode() > 0:
            by_net.setdefault(p.GetNetCode(), []).append(p)
    for t in board.GetTracks():
        if t.GetNetCode() > 0 and t.GetClass() in ("PCB_TRACK", "PCB_VIA", "PCB_ARC"):
            by_net.setdefault(t.GetNetCode(), []).append(t)

    def points(it):
        if it.GetClass() in ("PCB_TRACK", "PCB_ARC"):
            return [it.GetStart(), it.GetEnd()]
        return [it.GetPosition()]

    def layers(it):
        if it.GetClass() == "PCB_VIA":
            return None                                   # through via: every layer
        if it.GetClass() == "PAD":
            return None if it.GetAttribute() in (pn.PAD_ATTRIB_PTH, pn.PAD_ATTRIB_NPTH) else \
                {l for l in (pn.F_Cu, pn.B_Cu) if it.IsOnLayer(l)}
        return {it.GetLayer()}

    def touch(a, b):
        la, lb = layers(a), layers(b)
        if la is not None and lb is not None and not (la & lb):
            return False
        for q in points(a):
            if b.HitTest(q, tol):
                return True
        for q in points(b):
            if a.HitTest(q, tol):
                return True
        return False

    out = []
    for code, items in by_net.items():
        name = items[0].GetNetname()
        if name in skip or len(items) < 2:
            continue
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        boxes = [it.GetBoundingBox() for it in items]
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if find(i) == find(j) or not boxes[i].Intersects(boxes[j]):
                    continue
                if touch(items[i], items[j]):
                    parent[find(i)] = find(j)
        groups = {}
        for i in range(len(items)):
            groups.setdefault(find(i), []).append(items[i])
        if len(groups) < 2:
            continue
        gl = sorted(groups.values(), key=lambda g: -sum(1 for x in g if x.GetClass() == "PAD"))
        main = [q for it in gl[0] for q in points(it)]
        for g in gl[1:]:
            pts = [q for it in g for q in points(it)]
            d, a, b = min((((a.x - b.x) ** 2 + (a.y - b.y) ** 2), a, b) for a in main for b in pts)
            out.append((name, (a.x, a.y), (b.x, b.y)))
    return out


def _snapshot(board):
    pn = pcbnew()
    snap = []
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            snap.append(("v", pn.VECTOR2I(p.x, p.y), via_width(t), t.GetDrill(), t.GetNet(), t.IsLocked()))
        elif t.GetClass() == "PCB_TRACK":
            a, b = t.GetStart(), t.GetEnd()
            snap.append(("t", pn.VECTOR2I(a.x, a.y), pn.VECTOR2I(b.x, b.y), t.GetWidth(), t.GetNet(), t.GetLayer(), t.IsLocked()))
    return snap


def _restore(board, snap):
    pn = pcbnew()
    for t in list(board.GetTracks()):
        _delete(board, t)
    for s in snap:
        if s[0] == "v":
            v = pn.PCB_VIA(board)
            v.SetPosition(s[1]); v.SetWidth(s[2]); v.SetDrill(s[3]); v.SetNet(s[4]); v.SetLocked(s[5])
            board.Add(v)
        else:
            t = pn.PCB_TRACK(board)
            t.SetStart(s[1]); t.SetEnd(s[2]); t.SetWidth(s[3]); t.SetNet(s[4]); t.SetLayer(s[5]); t.SetLocked(s[6])
            board.Add(t)


def rip_up_and_reroute(pn, board, jar, out, name, passes, budget, skip=(), radii=(2.0, 4.0, 7.0, 12.0), tries=3):
    """Finish the last few connections the way a person would: around each gap, tear up the
    other nets' copper that blocks it and route that patch again, everything else held fixed.
    The patch grows step by step (radii, mm around the gaps), with a few tries at each size
    since the router is randomized; a result is kept only when it leaves fewer gaps. Fan-out
    stubs and plane vias are never torn up. Progress is counted in gaps on the nets in play:
    nets in skip (the ground the pour connects afterwards, inner planes) are neither chased
    nor counted, since tearing up a little ground copper costs nothing once the pour goes in.
    Returns (before, after) gap counts."""
    before = now = len(net_gaps(board, skip))
    t0 = time.time()
    dsn = os.path.join(out, name + ".ripup.dsn")
    ses = dsn[:-4] + ".ses"
    for r in radii:
        if now == 0 or time.time() - t0 > budget - 5:
            break
        for attempt in range(tries):
            limit = int(min(20 + 10 * attempt, budget - (time.time() - t0)))
            if now == 0 or limit < 5:
                break
            gaps = net_gaps(board, skip)
            # one patch per gap (a box around it, r mm bigger), not one box around them all
            boxes = [(min(a[0], b[0]) - mm(r), min(a[1], b[1]) - mm(r), max(a[0], b[0]) + mm(r), max(a[1], b[1]) + mm(r))
                     for _, a, b in gaps]
            snap = _snapshot(board)
            torn = _reroute_patches(pn, board, jar, out, dsn, ses, passes, limit, boxes)
            left_n = now if torn is None else len(net_gaps(board, skip))
            if left_n >= now:
                _restore(board, snap)
                ui.say("  rip-up %.0f mm around %d gap(s), try %d: no better" % (r, len(gaps), attempt + 1))
                continue
            ui.say("  rip-up %.0f mm around %d gap(s) (%d nets rerouted): %d -> %d gaps" % (r, len(gaps), len(torn), now, left_n))
            now = left_n
            break
    for f in (dsn, ses):
        if os.path.exists(f):
            os.remove(f)
    return before, now


def _reroute_patches(pn, board, jar, out, dsn, ses, passes, limit, boxes):
    """Tear up the unlocked copper inside the boxes (board units) and let the router redo it,
    everything else held fixed. Returns the nets torn up, or None if the router gave no result
    (the caller restores its snapshot either way when the result is no better)."""
    torn = set()
    for t in list(board.GetTracks()):
        if t.IsLocked() or t.GetClass() not in ("PCB_TRACK", "PCB_VIA", "PCB_ARC"):
            continue
        bb = t.GetBoundingBox()
        if not any(bb.GetRight() >= x0 and bb.GetX() <= x1 and bb.GetBottom() >= y0 and bb.GetY() <= y1
                   for x0, y0, x1, y1 in boxes):
            continue
        torn.add(t.GetNetname())
        _delete(board, t)
    # what is left is held fixed; the fan-out lists put the locked stubs back after import
    kept_t, kept_v = _kept_copper(board)
    try:
        cmd, log = _prepare(pn, board, jar, dsn, ses, passes, limit, protect=True)
        _collect(_launch(cmd, log, out), limit + 20, log, ses)
        _reset_to_fanout(board)
        pn.ImportSpecctraSES(board, ses)
        _dedupe_fanout(board)
        _dedupe_kept(board, kept_t, kept_v)
        heal_dangling(board)
    except RuntimeError:
        return None
    return torn


def clear_violations(pn, board, jar, out, name, passes, budget, check, skip=(), radii=(1.5, 3.0, 6.0), tries=2):
    """V3.1.1 fallback, for when no attempt came back DRC-clean: the best complete one goes
    in, and the copper around each routing DRC error (clearance, mostly) is torn up and
    routed again, the same way rip_up_and_reroute finishes gaps. A patch is kept only when
    it leaves fewer DRC errors and no more gaps. check() runs DRC and returns the routing
    errors. Returns (before, after) error counts."""
    errs = check() or []
    before = now = len(errs)
    gaps0 = len(net_gaps(board, skip))
    t0 = time.time()
    dsn = os.path.join(out, name + ".drcfix.dsn")
    ses = dsn[:-4] + ".ses"
    for r in radii:
        if now == 0 or time.time() - t0 > budget - 5:
            break
        for attempt in range(tries):
            limit = int(min(20 + 10 * attempt, budget - (time.time() - t0)))
            if now == 0 or limit < 5:
                break
            boxes = [(mm(min(p[0] for p in e["pos"]) - r), mm(min(p[1] for p in e["pos"]) - r),
                      mm(max(p[0] for p in e["pos"]) + r), mm(max(p[1] for p in e["pos"]) + r))
                     for e in errs if e["pos"]]
            if not boxes:
                break
            snap = _snapshot(board)
            torn = _reroute_patches(pn, board, jar, out, dsn, ses, passes, limit, boxes)
            new = None
            if torn is not None and len(net_gaps(board, skip)) <= gaps0:
                new = check()
            if new is None or len(new) >= now:
                _restore(board, snap)
                ui.say("  DRC fix %.1f mm around %d error(s), try %d: no better" % (r, len(boxes), attempt + 1))
                continue
            ui.say("  DRC fix %.1f mm around %d error(s) (%d nets rerouted): %d -> %d errors" % (
                r, len(boxes), len(torn), now, len(new)))
            errs, now = new, len(new)
            break
    for f in (dsn, ses):
        if os.path.exists(f):
            os.remove(f)
    return before, now


def _dedupe_kept(board, kept_t, kept_v):
    """The router hands protected wires back too: where two identical tracks or vias now sit
    on top of each other, drop the extra copy."""
    seen = set()
    for t in list(board.GetTracks()):
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            k = ("v", p.x, p.y, t.GetNetCode())
        elif t.GetClass() == "PCB_TRACK":
            a, b = t.GetStart(), t.GetEnd()
            k = ("t", min((a.x, a.y), (b.x, b.y)), max((a.x, a.y), (b.x, b.y)), t.GetLayer(), t.GetNetCode())
        else:
            continue
        if k in seen and not t.IsLocked():
            _delete(board, t)
        else:
            seen.add(k)


def routing_drc(board, pdir, name, out):
    """V3.1.1: the DRC errors the router's own copper causes, checked on a copy of the board as
    it stands (before the pour). A complete attempt is only finished when this is empty:
    Freerouting now and then hands back a complete result that breaks clearance. An error
    counts only when one of its items is an unlocked track or via (router copper), so
    placement or fan-out issues don't throw out every attempt. Returns a list of
    {"type", "pos": [(x, y) in mm], "nets"}, or None when DRC couldn't run (then the attempt
    is judged by connectivity alone, as before)."""
    pn = pcbnew()
    d = os.path.join(out, "drc_check")
    os.makedirs(d, exist_ok=True)
    for ext in (".kicad_pro", ".kicad_dru"):       # the project's rules, not KiCad's defaults
        src = os.path.join(pdir, name + ext)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(d, name + ext))
    pcb = os.path.join(d, name + ".kicad_pcb")
    rpt = os.path.join(d, "drc.json")
    fn = board.GetFileName()
    try:
        if os.path.exists(rpt):
            os.remove(rpt)
        pn.SaveBoard(pcb, board, True)              # True: leave the open project's settings alone
        kienv.run_cli(["pcb", "drc", "--format", "json", "--severity-error", "-o", rpt, pcb], check=False)
        with open(rpt) as f:
            data = json.load(f)
    except (OSError, ValueError, RuntimeError) as e:
        ui.say("  (couldn't check the attempt with DRC: %s)" % (str(e).strip().splitlines() or ["?"])[-1])
        return None
    finally:
        board.SetFileName(fn)
    return routing_errors(board, data)


def routing_errors(board, data):
    """The error-severity violations in a DRC report (kicad-cli JSON) that involve router
    copper: an unlocked track, arc or via on this board, matched by its uuid."""
    routed = {t.m_Uuid.AsString() for t in board.GetTracks()
              if not t.IsLocked() and t.GetClass() in ("PCB_TRACK", "PCB_VIA", "PCB_ARC")}
    errs = []
    for v in data.get("violations", []):
        items = v.get("items", [])
        if v.get("severity") != "error" or not any(i.get("uuid") in routed for i in items):
            continue
        errs.append({"type": v.get("type", "?"),
                     "pos": [(i["pos"]["x"], i["pos"]["y"]) for i in items if "pos" in i],
                     "nets": sorted(set(re.findall(r"\[([^\]]+)\]", " ".join(i.get("description", "") for i in items))))})
    return errs


def route(pdir, name, passes=100, timeout=600, pour=True, attempts_max=4, keep=None, accept=0):
    """keep: the board carries routing from an edit (edit.py): a list of the nets the edit
    touched (may be empty). The kept routing stays and only what is still unconnected is
    routed (nothing at all when the edit left every net routed). accept: the edit counts as
    finished with this many connections left (as many as the board had before the edit)."""
    pn = pcbnew()
    jar = find_jar()
    if not jar:
        ui.always("Freerouting is not installed. Run `kipcb setup-router` (downloads ~65 MB from GitHub).")
        return 2
    if not java_version():
        ui.always("Java isn't installed (or isn't on PATH), and the autorouter needs Java 21+. Install it: %s" % (
            "winget install EclipseAdoptium.Temurin.21.JDK" if kienv.WINDOWS else
            "brew install --cask temurin (macOS) or openjdk-21-jre (Linux)"))
        return 2
    pcb = os.path.join(pdir, name + ".kicad_pcb")
    from . import paths
    out = paths.work(pdir)
    dsn = os.path.join(out, name + ".dsn")
    ses = os.path.join(out, name + ".ses")

    board = pn.LoadBoard(pcb)
    stray = _parts_off_board(board)
    if stray:
        ui.always("Not routing: %s %s outside the board outline, so %s connections can never be routed.\n"
              "Fix the placement first (enlarge the board, relax spacing, or set positions), "
              "rebuild with `kipcb build`, then route." % (
                  ", ".join(stray), "is" if len(stray) == 1 else "are", "its" if len(stray) == 1 else "their"))
        return 3
    keep = None if keep is None or keep is False else list(keep if keep is not True else [])
    kept_t, kept_v = ([], []) if keep is None else _kept_copper(board)
    _strip_routing(board)
    # inner planes (4+ layers) go back before routing: the router connects to them with vias
    from . import paths, stackup
    planes = (paths.load_json(os.path.join(pdir, "reports", "build.json"), {}) or {}).get("planes") or {}
    if stackup.apply(board, planes):
        ui.say("planes: " + ", ".join("%s %s" % (l, n) for l, n in sorted(planes.items())))
    fan = fanout(board)
    if any(fan):
        ui.say("fan-out: %d escape stubs, %d same-net bridges on fine-pitch chips" % fan)
    board._kipcb_vias = []
    pv = plane_vias(board, planes)
    if pv[0]:
        ui.say("planes: %d pad(s) connected to their plane with a via%s" % (
            pv[0], (", %d had no room (routed instead)" % pv[1]) if pv[1] else ""))
    if kept_t or kept_v:          # the edit's kept routing goes back as ordinary copper
        _add_copper(board, kept_t, kept_v)
    ns = board.GetDesignSettings().m_NetSettings
    power = ns.GetNetClassByName("Power") if ns.HasNetclass("Power") else None
    base_w = power.GetTrackWidth() if power is not None else None
    signal_w = ns.GetDefaultNetclass().GetTrackWidth()

    def set_power_width(w):
        if power is None or w is None:
            return
        power.SetTrackWidth(w)
        ns.ClearAllCaches()
        if hasattr(board, "SynchronizeNetsAndNetClasses"):
            board.SynchronizeNetsAndNetClasses(False)

    # Freerouting is randomized, so judge each attempt by KiCad's own connectivity
    # and keep the best. Early attempts make the bottom layer expensive so it stays
    # an unbroken ground plane (lower noise); later ones trade that for completion.
    from . import learn
    features = learn.board_features(board)
    narrow_ok = power is not None and signal_w < (base_w or 0)
    arms, _ = learn.rank_arms(features, available_narrow=narrow_ok)
    pref = _template_routing(pdir)
    if pref.get("bottom") == "free":
        # V3.3: a key or LED matrix crosses every row with every column, so it needs both
        # layers (columns on one, rows on the other); try those strategies first
        arms = [a for a in arms if a[1] is None] + [a for a in arms if a[1] is not None]
        ui.say("routing: %s template: both layers free first (%s)" % (pref["template"], pref.get("why", "")))
    arms = arms[:max(1, attempts_max)]
    ui.say("routing plan (learned from %d past attempts): %s" % (
        len(learn.history("route_attempt")), " -> ".join("[%s]" % learn.arm_label(a) for a in arms)))
    plan = [((signal_w if narrow else base_w), bcost) for narrow, bcost in arms]
    # Freerouting is randomized and bimodal: on most boards a run either finishes completely
    # within seconds or wanders for minutes and still leaves connections. So: many short
    # attempts, stop at the first complete one, and lengthen the cap only if short ones fail.
    batch = parallel_attempts()
    from . import progress
    board.BuildConnectivity()
    total0 = board.GetConnectivity().GetUnconnectedCount(True)     # what routing has to connect
    cap0 = int(os.environ.get("KIPCB_ATTEMPT_SECONDS", "20"))
    best = None
    attempts = []
    kept = None
    t_route = time.time()
    n = 0
    done = False
    round_best = None
    skipped = False
    if keep is not None and total0 == 0:
        ui.say("routing: the edit left every connection routed; nothing to route")
        skipped = done = True
    elif keep is not None and not keep:
        # the edit touched no nets: what is left was left by the last run too; routing it
        # again for a value change would only repeat that run
        ui.say("routing: the edit touched no connections; %d left unrouted by the last run stay as they were"
               % total0)
        skipped = done = True
    elif keep is not None:
        # finish around the kept routing: it is in the router's input as existing wires, so
        # the router only has to add the missing connections (seconds, not a whole board)
        ui.say("routing: %d connection(s) to finish around the kept routing" % total0)
        def finish(cap):
            try:
                _freeroute(pn, board, jar, dsn, ses, out, passes, cap)
            except RuntimeError:
                return False
            _reset_to_fanout(board)
            pn.ImportSpecctraSES(board, ses)
            _dedupe_fanout(board)
            heal_dangling(board)
            board.BuildConnectivity()
            return board.GetConnectivity().GetUnconnectedCount(True) <= accept

        skipped = done = finish(min(cap0, timeout))
        nets = set(keep)
        nets.discard(_spec_pour_net(pdir, name, board) or _guess_ground(board) or "")
        if not done and nets:
            # second try: rip up the changed nets completely (not the ground pour net) and
            # route them again around everything else that was kept
            ui.say("routing: ripping up %s and finishing again" % ", ".join(sorted(nets)))
            _reset_to_fanout(board)
            _add_copper(board, [t for t in kept_t if t[3].GetNetname() not in nets],
                        [v for v in kept_v if v[3].GetNetname() not in nets])
            skipped = done = finish(min(cap0 + 10, timeout))
        if not done and not keep:
            # the edit touched no nets: what is left was left by the last run too, and routing
            # the whole board again for a value change would only repeat that run
            ui.say("routing: %d connection(s) were already unrouted before this edit; left as they were"
                   % board.GetConnectivity().GetUnconnectedCount(True))
            skipped = done = True
        elif not done:
            ui.always("route  finishing around the kept routing didn't connect everything; routing the "
                      "whole board again (same placement)")
    # V3.1: nets the rip-up pass leaves alone (the pour connects ground; planes connect by vias)
    rip_skip = set(planes.values()) | {_spec_pour_net(pdir, name, board) or _guess_ground(board) or ""}
    ripped = None
    in_place = False                          # finished by rip-up between rounds
    tried_in_place = False
    # V3.1.1: one time budget for finishing in place, shared by the try between rounds and the
    # one at the end, so a hard board can't spend it twice
    finish_left = float(os.environ.get("KIPCB_RIPUP_SECONDS", "180"))
    while not done:
        if n and n % len(plan) == 0:          # a full round of strategies finished
            now = best[0][0] if best else None
            score = best[0][:2] if best else None    # (unconnected, routing DRC errors)
            if now is not None and 0 < now <= int(os.environ.get("KIPCB_RIPUP_FROM", "6")) and not tried_in_place:
                # a few connections short: finishing them in place is usually much faster than
                # more whole-board attempts. If it doesn't work, the attempts carry on as before.
                tried_in_place = True
                ui.say("  %d connection(s) left; trying to finish them in place" % now)
                _reset_to_fanout(board)
                set_power_width(best[2])
                pn.ImportSpecctraSES(board, best[1])
                _dedupe_fanout(board)
                heal_dangling(board)
                t_fin = time.time()
                ripped = rip_up_and_reroute(pn, board, jar, out, name, passes,
                                            budget=int(min(finish_left, float(os.environ.get("KIPCB_RIPUP_MID_SECONDS", "90")))),
                                            skip=rip_skip)
                finish_left -= time.time() - t_fin
                if ripped[1] == 0:
                    in_place = True
                    break
                ui.say("  not finished in place; more whole-board attempts")
            if _give_up(n, len(plan), score, round_best):
                ui.say("  no improvement over the last round; stopping here")
                break
            round_best = score
        left = timeout - (time.time() - t_route)
        cap = cap0 * (1 if n < 2 * len(plan) else 2 if n < 3 * len(plan) else 4)
        if left < 10 or n >= 6 * len(plan):
            break
        cap = int(min(cap, left))
        group = list(range(n, n + batch))
        n += batch
        procs = []
        for k in group:                       # export each strategy's input, then start it
            i = k % len(plan)
            width, bcost = plan[i]
            set_power_width(width)
            _reset_to_fanout(board)
            dsn_i = os.path.join(out, "%s.attempt%d.dsn" % (name, k + 1))
            ses_i = dsn_i[:-4] + ".ses"
            cmd, log_i = _prepare(pn, board, jar, dsn_i, ses_i, passes, cap, bcost,
                                  protect=bool(getattr(board, "_kipcb_fanout", None) or getattr(board, "_kipcb_vias", None)))
            procs.append((k, i, _launch(cmd, log_i, out), log_i, ses_i, time.time()))
        for k, i, proc, log_i, ses_i, t0 in procs:
            if done:
                proc.kill()
                proc.wait()
                proc._kipcb_log.close()
                continue
            def tick(pass_no, left, k=k):
                progress.live(pdir, {"routed": 1 - left / float(max(total0, left, 1)), "left": left,
                                     "attempt": k + 1, "secs": time.time() - t_route})
            try:
                _collect(proc, cap + 20, log_i, ses_i, tick=tick)
            except RuntimeError:
                continue                      # killed before it wrote a result: try the next one
            set_power_width(plan[i][0])
            _reset_to_fanout(board)          # the router's result doesn't carry the locked stubs
            if not pn.ImportSpecctraSES(board, ses_i):
                raise RuntimeError("SES import failed")
            _dedupe_fanout(board)
            heal_dangling(board)
            board.BuildConnectivity()
            missing = board.GetConnectivity().GetUnconnectedCount(True)
            bottom = bottom_signal_length(board)
            secs = round(time.time() - t0)
            # V3.1.1: a complete attempt is done only when it is DRC-clean too (Freerouting now
            # and then hands back a complete result that breaks clearance)
            t_drc = time.time()
            errs = routing_drc(board, pdir, name, out) if missing == 0 else None
            drc_n, drc_s = len(errs or []), round(time.time() - t_drc, 1)
            ui.say("  attempt %d (%s, cap %ds): %d unconnected%s, %.0f mm on the bottom layer, %ds" % (
                k + 1, learn.arm_label(arms[i]), cap, missing,
                (", %d DRC error(s) (%s)" % (drc_n, ", ".join(sorted({e["type"] for e in errs})))) if drc_n else "",
                bottom, secs))
            learn.record("route_attempt", features=features, arm=list(arms[i]), missing=missing,
                         drc_errors=drc_n, bottom_mm=round(bottom, 1), seconds=secs)
            attempts.append({"strategy": learn.arm_label(arms[i]), "unconnected": missing, "drc_errors": drc_n,
                             "drc_s": drc_s, "bottom_mm": round(bottom, 1), "seconds": secs})
            kept = ses_i
            if best is None or (missing, drc_n, bottom) < best[0]:
                best = ((missing, drc_n, bottom), ses_i, plan[i][0], arms[i])
            if missing == 0 and drc_n == 0:
                done = True
    if best is None and not skipped:
        raise RuntimeError("no routing attempt produced a result (logs in %s)" % out)

    if best is not None and not in_place and (best[1] != kept or best[0][0] != 0):
        _reset_to_fanout(board)
        set_power_width(best[2])
        pn.ImportSpecctraSES(board, best[1])
        _dedupe_fanout(board)
    healed = heal_dangling(board)
    board.BuildConnectivity()
    reworked = in_place                       # copper changed since the attempt's DRC check
    if board.GetConnectivity().GetUnconnectedCount(True) and not skipped:
        reworked = True
        # completion pass: the DSN export carries the existing tracks, so the
        # router keeps them and only has to finish the few missing connections
        ui.say("completion pass for %d missing connection(s)..." % board.GetConnectivity().GetUnconnectedCount(True))
        try:
            _freeroute(pn, board, jar, dsn, ses, out, passes, min(60, max(20, timeout // 5)))
            completed = True
        except RuntimeError:
            completed = False                 # no result in time: keep the best attempt as it is
        if completed:
            _reset_to_fanout(board)
            pn.ImportSpecctraSES(board, ses)
            _dedupe_fanout(board)
        healed += heal_dangling(board)
        board.BuildConnectivity()
        ui.say("after completion: %d unconnected" % board.GetConnectivity().GetUnconnectedCount(True))
    if (not in_place and finish_left >= 20 and board.GetConnectivity().GetUnconnectedCount(True) and not skipped
            and net_gaps(board, rip_skip)):
        # V3.1: tear up what blocks the last gaps and route those patches again
        ripped = rip_up_and_reroute(pn, board, jar, out, name, passes, budget=int(finish_left), skip=rip_skip)
        board.BuildConnectivity()
        if ripped[1] < ripped[0]:
            ui.say("rip-up and reroute: %d -> %d gaps off ground" % ripped)
    fixed = None
    if (best is not None and not skipped and (best[0][1] or reworked)
            and not net_gaps(board, rip_skip)):
        # V3.1.1: no attempt came back DRC-clean, or the board was finished after the attempts
        # (in place, completion pass, rip-up): check it, and route the copper around each
        # routing DRC error again
        fixed = clear_violations(pn, board, jar, out, name, passes,
                                 budget=int(os.environ.get("KIPCB_DRCFIX_SECONDS", "90")),
                                 check=lambda: routing_drc(board, pdir, name, out), skip=rip_skip)
        if fixed[0]:
            ui.say("DRC fix: %d -> %d routing DRC error(s)" % fixed)
        board.BuildConnectivity()
    set_power_width(base_w)   # tracks keep their routed width; the project keeps the intended class
    widened = _widen_checked(pn, board, pdir, name, out, base_w) if base_w and not skipped else None
    for f in glob.glob(os.path.join(out, "%s.attempt*" % name)):
        if best is None or f != best[1]:
            os.remove(f)
    shutil.rmtree(os.path.join(out, "drc_check"), ignore_errors=True)
    ntracks = sum(1 for t in board.GetTracks() if t.GetClass() == "PCB_TRACK")
    nvias = sum(1 for t in board.GetTracks() if t.GetClass() == "PCB_VIA")
    ui.say("using best attempt: %d unconnected, %d track segments, %d vias%s" % (
        best[0][0] if best else 0, ntracks, nvias, (", %d bridged" % healed) if healed else ""))

    if pour:
        spec_pour = _spec_pour_net(pdir, name, board)
        gnd = spec_pour if spec_pour is not None else _guess_ground(board)
        if gnd:
            add_pours(board, gnd, 0.3)
            n = add_stitching_vias(board, gnd)
            n += stitch_islands(board, gnd)
            ui.say("poured %s on top and bottom, %d stitching vias" % (gnd, n))
    pn.SaveBoard(pcb, board)
    rc = checks.drc(pdir, name)
    from . import noise
    ui.say()
    noise.run(pdir, name, board=board, quiet=True)
    if best is not None:
        _record_final(pdir, name, board, features, best[3])
    board.BuildConnectivity()
    _write_route_json(pdir, {
        "seconds": round(time.time() - t_route), "parallel": batch, "attempts": attempts,
        "chosen": learn.arm_label(best[3]) if best else "kept from the last run",
        "edit": keep is not None, "ripup": list(ripped) if ripped else None,
        "drc_fix": list(fixed) if fixed else None, "widened": widened, "unconnected": board.GetConnectivity().GetUnconnectedCount(True),
        "tracks": ntracks, "vias": nvias, "bottom_mm": round(bottom_signal_length(board), 1),
        "drc_ok": rc == 0})
    for p in rendermod.render(pdir, name, "review"):
        if p.endswith(".png"):
            ui.say("preview:   %s" % os.path.relpath(p, pdir))
    if rc == 0:
        ui.say("\nDRC clean. Next: `kipcb fab %s`" % pdir)
    else:
        ui.say("\nFix remaining DRC issues (adjust placement/rules and re-run build + route, "
              "or finish by hand in KiCad).")
    return rc


def _give_up(n, strategies, score, round_best):
    """Stop after a round that was no better than the one before, but only once a round of
    longer attempts (the third) has run: V3.4. A dense board can look stuck at 20 s per
    attempt and then finish at 40 s, and stopping after round two never got that far."""
    return (n >= 3 * strategies and round_best is not None and score is not None and score >= round_best)


def _template_routing(pdir):
    """The board template's routing preference ({} without one)."""
    from . import report, templates
    t = (report._load(pdir, "build.json") or {}).get("template") or {}
    if not t.get("id"):
        return {}
    try:
        pref = dict(templates.get(t["id"]).get("routing") or {})
    except templates.TemplateError:
        return {}
    if pref:
        pref["template"] = t["id"]
    return pref


def _widen_checked(pn, board, pdir, name, out, base_w):
    """widen_power, kept only where it adds no routing DRC error: segments at an error go back
    to their routed width, and if the board still has more errors than before, all of them do."""
    ns = board.GetDesignSettings().m_NetSettings
    nets = {t.GetNetname() for t in board.GetTracks() if t.GetClass() == "PCB_TRACK"}
    nets = {n for n in nets if n and ns.GetEffectiveNetClass(n).GetName() == "Power"}
    if not nets:
        return None
    t0 = time.time()
    changed = widen_power(board, nets, base_w / 1e6)
    if not changed:
        return {"segments": 0}         # nothing thin to widen: no DRC run needed
    errs = routing_drc(board, pdir, name, out)
    if errs:
        # put back the segments at an error; keep the rest only if the board then has no more
        # routing DRC errors than it had before widening
        bad = set()
        for e in errs:
            for (x, y) in e.get("pos", []):
                p = pn.VECTOR2I(mm(x), mm(y))
                bad.update(c for c in changed if c[0].HitTest(p, mm(0.5)))
        for t, w in bad:
            t.SetWidth(w)
        changed = [c for c in changed if c not in bad]
        again = routing_drc(board, pdir, name, out)
        wide = [(t, t.GetWidth()) for t, _ in changed]
        for t, w in changed:
            t.SetWidth(w)
        base = routing_drc(board, pdir, name, out)
        if again is None or base is None or len(again) > len(base):
            ui.say("power widening: undone (it would add DRC errors)")
            return {"segments": 0, "undone": True}
        for t, w in wide:
            t.SetWidth(w)
    elif errs is None:
        for t, w in changed:
            t.SetWidth(w)
        ui.say("power widening: undone (DRC couldn't check it)")
        return {"segments": 0, "undone": True}
    ui.say("power widening: %d power track segment(s) widened toward %.2f mm (%.0fs)" % (
        len(changed), base_w / 1e6, time.time() - t0))
    return {"segments": len(changed)}


def _write_route_json(pdir, data):
    from . import paths
    with open(os.path.join(paths.reports(pdir), "route.json"), "w") as f:
        json.dump(data, f, indent=1)


def _parts_off_board(board):
    """References of footprints whose pads fall outside the board outline."""
    bb = board.GetBoardEdgesBoundingBox()
    out = []
    for fp in board.GetFootprints():
        pads = list(fp.Pads())
        if pads and not all(bb.Contains(p.GetPosition()) for p in pads):
            out.append(fp.GetReference())
    return sorted(out)


def _record_final(pdir, name, board, features, arm):
    """Log the outcome so later runs learn from it (strategy, sizing, hard footprints)."""
    from . import learn
    from . import paths
    out = paths.reports(pdir)
    try:
        with open(os.path.join(out, "drc.json")) as f:
            drc = json.load(f)
    except (OSError, ValueError):
        drc = {}
    unconnected = drc.get("unconnected_items", [])
    errors = [v for v in drc.get("violations", []) if v.get("severity") == "error"]
    fp_of = {fp.GetReference(): fp.GetFPIDAsString() for fp in board.GetFootprints()}
    hard = set()
    for item in unconnected:
        for it in item.get("items", []):
            m = re.search(r" of (\w+)", it.get("description", ""))
            if m and m.group(1) in fp_of:
                hard.add(fp_of[m.group(1)])
    try:
        with open(os.path.join(out, "noise.json")) as f:
            nz = json.load(f)
    except (OSError, ValueError):
        nz = []
    spec = _spec(pdir, name)
    b = spec.get("board", {})
    learn.record("route_final", features=features, arm=list(arm), unconnected=len(unconnected),
                 drc_errors=len(errors), hard_footprints=sorted(hard),
                 noise_fail=sum(1 for i in nz if i["level"] == "FAIL"),
                 noise_warn=sum(1 for i in nz if i["level"] == "WARN"),
                 auto_size=not (b.get("width") and b.get("height")))


def _spec(pdir, name):
    from . import paths
    return paths.project_spec(pdir, name)


def _guess_ground(board):
    names = [str(n) for n in board.GetNetsByName().keys()]
    for cand in ("GND", "/GND", "GNDD", "DGND", "VSS"):
        if cand in names:
            return cand
    return None


def _spec_pour_net(pdir, name, board):
    """Honour board.ground_pour from the project's spec."""
    b = _spec(pdir, name).get("board", {})
    if b:
        if "ground_pour" not in b:
            return None
        gp = b["ground_pour"]
        if not gp:
            return ""
        names = [str(n) for n in board.GetNetsByName().keys()]
        return gp if gp in names else ("/" + gp if "/" + gp in names else None)
    return None


def _class_names(ns):
    """Names of all non-default netclasses (Power, Ground, Fine, the spec's own...)."""
    try:
        return [str(k) for k in ns.GetNetclasses().keys()]
    except Exception:
        return [n for n in ("Power", "Ground", "Fine", "PowerFine") if ns.HasNetclass(n)]


def _inset_boundary(dsn, inset_um):
    """Freerouting keeps only the normal clearance to the board outline, so copper ends up
    closer to the edge than the edge-clearance rule (DRC errors). Shrink the outline it sees by
    the difference. Only for convex outlines (kipcb's rounded rectangles)."""
    import math
    import re
    if inset_um <= 0:
        return
    with open(dsn) as f:
        text = f.read()
    m = re.search(r"\(boundary\s*\(path pcb 0\s+([-\d.\s]+)\)", text)
    if not m:
        return
    nums = [float(x) for x in m.group(1).split()]
    pts = list(zip(nums[0::2], nums[1::2]))
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return
    area = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)) / 2
    sign = 1 if area > 0 else -1                 # counter-clockwise: inward normal is on the left
    crosses = []
    for i in range(n):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % n]
        crosses.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
    if any(c * sign < -1e-6 for c in crosses):
        return                                   # not convex: leave it alone
    out = []
    for i in range(n):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % n]
        def normal(px, py, qx, qy):
            l = math.hypot(qx - px, qy - py) or 1.0
            return (-(qy - py) / l * sign, (qx - px) / l * sign)
        n1, n2 = normal(ax, ay, bx, by), normal(bx, by, cx, cy)
        k = 1.0 + n1[0] * n2[0] + n1[1] * n2[1]
        if k < 1e-6:
            return
        out.append((bx + inset_um * (n1[0] + n2[0]) / k, by + inset_um * (n1[1] + n2[1]) / k))
    out.append(out[0])
    path = "  ".join("%.1f %.1f" % p for p in out)
    text = text[:m.start(1)] + path + text[m.end(1):]
    with open(dsn, "w") as f:
        f.write(text)

def fanout(board, stub=0.6, max_pitch=0.52, min_pads=24):
    """Escape routing for fine-pitch chips, done before autorouting (as a person would):
    a straight bridge between neighbouring pins on the same net, and a short locked stub
    from every other used pin straight out past the pad row, so the router only has to
    reach easy stub ends instead of threading between 0.4 mm-pitch pins.
    Returns (stubs, bridges)."""
    pn = pcbnew()
    ns = board.GetDesignSettings().m_NetSettings
    all_pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
    net_count = {}
    for p in all_pads:
        net_count[p.GetNetCode()] = net_count.get(p.GetNetCode(), 0) + 1
    stubs = bridges = 0
    added = []
    board._kipcb_fanout = []

    def width_of(pad):
        nc = ns.GetEffectiveNetClass(pad.GetNetname())
        return nc.GetTrackWidth(), nc.GetClearance()

    def clear(a, b, net, width, clr):
        steps = max(2, int(((b.x - a.x) ** 2 + (b.y - a.y) ** 2) ** 0.5 / mm(0.05)))
        reach = int(clr + width / 2)
        for i in range(steps + 1):
            q = pn.VECTOR2I(int(a.x + (b.x - a.x) * i / steps), int(a.y + (b.y - a.y) * i / steps))
            for p in all_pads:
                if p.GetNetCode() != net and p.IsOnLayer(pn.F_Cu) and p.HitTest(q, reach):
                    return False
            for t in added:
                if t.GetNetCode() != net and t.HitTest(q, reach):
                    return False
        return True

    def add(a, b, pad, width):
        t = pn.PCB_TRACK(board)
        t.SetStart(a)
        t.SetEnd(b)
        t.SetWidth(width)
        t.SetLayer(pn.F_Cu)
        t.SetNet(pad.GetNet())
        t.SetLocked(True)
        board.Add(t)
        added.append(t)
        board._kipcb_fanout.append((a, b, width, pad.GetNet()))

    for fp in board.GetFootprints():
        pads = [p for p in fp.Pads() if p.GetNumber() and p.IsOnLayer(pn.F_Cu) and p.GetAttribute() == pn.PAD_ATTRIB_SMD]
        if len(pads) < min_pads or fp.GetReference().rstrip("0123456789") not in ("U", "IC"):
            continue
        c = fp.GetPosition()
        rows = []
        for p in pads:
            pos, bb = p.GetPosition(), p.GetBoundingBox()
            dx, dy = pos.x - c.x, pos.y - c.y
            if abs(dx) < mm(0.3) and abs(dy) < mm(0.3):
                continue                                    # exposed pad: connects by the pour/vias
            if abs(dx) >= abs(dy):
                out, length, across = (1 if dx > 0 else -1, 0), bb.GetWidth(), bb.GetHeight()
            else:
                out, length, across = (0, 1 if dy > 0 else -1), bb.GetHeight(), bb.GetWidth()
            rows.append((p, out, length, across))
        # pitch of this chip
        coords = sorted(((r[1], (r[0].GetPosition().y if r[1][0] else r[0].GetPosition().x)) for r in rows))
        gaps = [abs(b[1] - a[1]) for a, b in zip(coords, coords[1:]) if a[0] == b[0] and b[1] != a[1]]
        if not gaps or min(gaps) > mm(max_pitch):
            continue
        pitch = min(gaps)
        bridged = set()
        # 1. same-net neighbours in a row: bridge them across the gap
        for i, (p, out, length, across) in enumerate(rows):
            net = p.GetNetname()
            if not net or net.startswith("unconnected-"):
                continue
            for q, out2, _, across2 in rows[i + 1:]:
                if out2 != out or q.GetNetname() != net:
                    continue
                d = ((q.GetPosition().x - p.GetPosition().x) ** 2 + (q.GetPosition().y - p.GetPosition().y) ** 2) ** 0.5
                if d > pitch * 1.1:
                    continue
                w = min(width_of(p)[0], across, across2)
                add(p.GetPosition(), q.GetPosition(), p, w)
                bridges += 1
                bridged.add(q.GetNumber())
        # 2. a stub straight out from every used pin (one per bridged group is enough)
        for p, out, length, across in rows:
            net = p.GetNetname()
            if not net or net.startswith("unconnected-") or p.GetNumber() in bridged:
                continue
            if net_count.get(p.GetNetCode(), 0) < 2:
                continue
            w, clr = width_of(p)
            w = min(w, across)
            pos = p.GetPosition()
            end = pn.VECTOR2I(int(pos.x + out[0] * (length / 2 + mm(stub))), int(pos.y + out[1] * (length / 2 + mm(stub))))
            edge = pn.VECTOR2I(int(pos.x + out[0] * length / 2), int(pos.y + out[1] * length / 2))
            if clear(edge, end, p.GetNetCode(), w, clr):
                add(pos, end, p, w)
                stubs += 1
    return stubs, bridges


def plane_vias(board, planes, step=0.25, tries=4):
    """Connect every surface pad on a plane net to its plane, as a designer does on a
    4-layer board: a short locked stub from the pad to a via just beside it. Freerouting
    doesn't make these connections itself, so without them a plane net is left unrouted.
    Placed after fanout(), recorded with it so every routing attempt starts with them.
    Returns (vias, pads that found no room)."""
    if not planes:
        return 0, 0
    pn = pcbnew()
    ds = board.GetDesignSettings()
    ns = ds.m_NetSettings
    default = ns.GetDefaultNetclass()
    via_d, via_drill = default.GetViaDiameter(), default.GetViaDrill()
    clr = max(ds.m_MinClearance, default.GetClearance())
    edge = mm(0.5) + via_d // 2
    bb = board.GetBoardEdgesBoundingBox()
    plane_nets = {board.FindNet(n).GetNetCode() for n in set(planes.values()) if board.FindNet(n) is not None}
    all_pads = [p for fp in board.GetFootprints() for p in fp.Pads()]
    placed = []                                  # (x, y, netcode) of vias placed here
    board._kipcb_vias = getattr(board, "_kipcb_vias", [])
    tracks = [t for t in board.GetTracks()]

    def free(q, net, r):
        if not (bb.GetLeft() + edge <= q.x <= bb.GetRight() - edge and bb.GetTop() + edge <= q.y <= bb.GetBottom() - edge):
            return False
        for p in all_pads:                       # a via spans every layer: check pads on both sides
            if p.GetNetCode() != net and p.HitTest(q, r):
                return False
        for t in tracks:
            if t.GetNetCode() != net and t.HitTest(q, r):
                return False
        for x, y, n in placed:
            if ((x - q.x) ** 2 + (y - q.y) ** 2) ** 0.5 < (via_d + (clr if n != net else 0)):
                return False
        return True

    def stub_clear(a, b, net, w):
        steps = max(2, int(((b.x - a.x) ** 2 + (b.y - a.y) ** 2) ** 0.5 / mm(0.05)))
        for i in range(steps + 1):
            q = pn.VECTOR2I(int(a.x + (b.x - a.x) * i / steps), int(a.y + (b.y - a.y) * i / steps))
            for p in all_pads:
                if p.GetNetCode() != net and p.HitTest(q, int(clr + w / 2)):
                    return False
        return True

    def fine_pitch(fp):
        pts = [p.GetPosition() for p in fp.Pads()]
        if len(pts) < 8:
            return False
        near = min(((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5 for i, a in enumerate(pts) for b in pts[i + 1:]
                   if (a.x, a.y) != (b.x, b.y))
        return near < mm(0.65)

    vias = missed = 0
    for fp in board.GetFootprints():
        if fine_pitch(fp):
            # a fine-pitch chip's supply pins run a short trace to their decoupling cap and
            # reach the plane through the cap's via, as designers do: vias between 0.4-0.5 mm
            # pins would block the escape routes the signal pins need
            continue
        c = fp.GetPosition()
        for pad in fp.Pads():
            net = pad.GetNetCode()
            if net not in plane_nets or pad.GetAttribute() != pn.PAD_ATTRIB_SMD:
                continue                         # through-hole pads already reach the plane
            layer = pn.F_Cu if pad.IsOnLayer(pn.F_Cu) else pn.B_Cu
            pos, pb = pad.GetPosition(), pad.GetBoundingBox()
            dx, dy = pos.x - c.x, pos.y - c.y
            out = (1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1)
            dirs = [out, (out[1], out[0]), (-out[1], -out[0]), (-out[0], -out[1])]
            w = min(ns.GetEffectiveNetClass(pad.GetNetname()).GetTrackWidth(), pb.GetWidth(), pb.GetHeight())
            done = False
            for ddx, ddy in dirs:
                half = (pb.GetWidth() if ddx else pb.GetHeight()) // 2
                for k in range(tries):
                    d = half + clr + via_d // 2 + mm(step * k)
                    q = pn.VECTOR2I(int(pos.x + ddx * d), int(pos.y + ddy * d))
                    if free(q, net, via_d // 2 + clr) and stub_clear(pos, q, net, w):
                        v = pn.PCB_VIA(board)
                        v.SetPosition(q)
                        v.SetWidth(via_d)
                        v.SetDrill(via_drill)
                        v.SetNet(pad.GetNet())
                        v.SetLocked(True)
                        board.Add(v)
                        t = pn.PCB_TRACK(board)
                        t.SetStart(pos)
                        t.SetEnd(q)
                        t.SetWidth(w)
                        t.SetLayer(layer)
                        t.SetNet(pad.GetNet())
                        t.SetLocked(True)
                        board.Add(t)
                        placed.append((q.x, q.y, net))
                        tracks.append(t)
                        board._kipcb_vias.append((q, via_d, via_drill, pad.GetNet()))
                        board._kipcb_fanout.append((pos, q, w, pad.GetNet()) + ((layer,) if layer != pn.F_Cu else ()))
                        vias += 1
                        done = True
                        break
                if done:
                    break
            if not done:
                missed += 1
    return vias, missed


def _kept_copper(board):
    """The unlocked tracks and vias on the board (an edit's kept routing), in the form of the
    fan-out lists so _reset_to_fanout puts them back as fixed wires."""
    pn = pcbnew()
    tracks, vias = [], []
    for t in board.GetTracks():
        if t.IsLocked():
            continue
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            vias.append((pn.VECTOR2I(p.x, p.y), via_width(t), t.GetDrill(), t.GetNet()))
        elif t.GetClass() == "PCB_TRACK":
            a, b = t.GetStart(), t.GetEnd()
            tracks.append((pn.VECTOR2I(a.x, a.y), pn.VECTOR2I(b.x, b.y), t.GetWidth(), t.GetNet(), t.GetLayer()))
    return tracks, vias


def _add_copper(board, tracks, vias):
    pn = pcbnew()
    for a, b, width, net, layer in tracks:
        t = pn.PCB_TRACK(board)
        t.SetStart(a); t.SetEnd(b); t.SetWidth(width); t.SetLayer(layer); t.SetNet(net)
        board.Add(t)
    for q, dia, drill, net in vias:
        v = pn.PCB_VIA(board)
        v.SetPosition(q); v.SetWidth(dia); v.SetDrill(drill); v.SetNet(net)
        board.Add(v)


def via_width(v):
    try:
        return v.GetWidth(pcbnew().F_Cu)      # KiCad 9: per-layer padstack
    except TypeError:
        return v.GetWidth()


def _reset_to_fanout(board):
    """Remove all tracks and vias, then put the fan-out stubs back (each routing attempt
    starts from the same escape stubs, not from the previous attempt's routing)."""
    pn = pcbnew()
    for t in list(board.GetTracks()):
        _delete(board, t)
    for item in getattr(board, "_kipcb_fanout", []):
        a, b, width, net = item[:4]
        t = pn.PCB_TRACK(board)
        t.SetStart(a)
        t.SetEnd(b)
        t.SetWidth(width)
        t.SetLayer(item[4] if len(item) > 4 else pn.F_Cu)
        t.SetNet(net)
        t.SetLocked(True)
        board.Add(t)
    for q, dia, drill, net in getattr(board, "_kipcb_vias", []):
        v = pn.PCB_VIA(board)
        v.SetPosition(q)
        v.SetWidth(dia)
        v.SetDrill(drill)
        v.SetNet(net)
        v.SetLocked(True)
        board.Add(v)


def _dedupe_fanout(board):
    """The router hands protected stubs back as ordinary wires: drop those copies."""
    keys = {(min((it[0].x, it[0].y), (it[1].x, it[1].y)), max((it[0].x, it[0].y), (it[1].x, it[1].y)))
            for it in getattr(board, "_kipcb_fanout", [])}
    tol = mm(0.002)
    vias = [(q.x, q.y) for q, _, _, _ in getattr(board, "_kipcb_vias", [])]
    for t in list(board.GetTracks()):                  # ... and the plane vias
        if t.GetClass() == "PCB_VIA" and not t.IsLocked():
            p = t.GetPosition()
            if any(abs(p.x - x) <= tol and abs(p.y - y) <= tol for x, y in vias):
                _delete(board, t)
    if not keys:
        return
    for t in list(board.GetTracks()):
        if t.IsLocked() or t.GetClass() != "PCB_TRACK":
            continue
        a, b = t.GetStart(), t.GetEnd()
        k = (min((a.x, a.y), (b.x, b.y)), max((a.x, a.y), (b.x, b.y)))
        if any(abs(k[0][0] - q[0][0]) <= tol and abs(k[0][1] - q[0][1]) <= tol and
               abs(k[1][0] - q[1][0]) <= tol and abs(k[1][1] - q[1][1]) <= tol for q in keys):
            _delete(board, t)
