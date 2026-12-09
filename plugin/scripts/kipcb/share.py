"""`kipcb share`: a 3D clip and image of a finished board, ready to post.

Writes <project>/share/<name>-share.html: one self-contained page (no downloads, no network)
that plays the board in 3D with its connections lighting up one by one, power first, and
has buttons to record the animation as a video (MP4 where the browser can, else WebM) and
to save a still image. The page is rendered by a small canvas renderer shipped with the
plugin (data/share/share.html); this module exports the board into it."""

import heapq
import json
import math
import os
import platform
import re
import subprocess

from . import paths, ui
from .kicad import pcbnew

MM = 1e6
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "share", "share.html")

# light order: what a board does first when it gets power
POWER_RANK = [r"^VBUS|^VIN|^VBAT|^VSYS|^VCC_?IN|^\+?(12|9|24)V", r"^\+?5V|^VCC$", r"^\+?3V3|^\+?3\.3V|^VDD",
              r"^\+?1V\d|^\+?1\.\d|^DVDD|^VCORE|^VREG"]


def _block_prefixes():
    try:
        with open(os.path.join(os.path.dirname(TEMPLATE), "..", "blocks.json")) as f:
            b = json.load(f)
        return sorted((k for k in b.get("blocks", b) if not k.startswith("_")), key=len, reverse=True)
    except (OSError, ValueError):
        return []


def nice_net(n, blocks=()):
    """'/rp2040_minimal_QSPI_SD0' -> 'QSPI_SD0': the hierarchy path and a block's prefix are
    for KiCad, not for people."""
    n = n.rsplit("/", 1)[-1]
    for b in blocks:
        if n.startswith(b + "_") and len(n) > len(b) + 1:
            return n[len(b) + 1:]
    return n


def nice_title(name):
    """'rp2040_logger' -> 'RP2040 logger'."""
    words = re.split(r"[_\s-]+", name)
    return " ".join(w.upper() if re.search(r"\d", w) and re.search(r"[a-z]", w, re.I) or len(w) <= 3 and w.lower() in
                    ("usb", "led", "esp", "mcu", "rgb", "i2c", "spi", "can", "imu", "rtc", "adc", "ldo") else w
                    for w in words if w).strip()


def _r(v):
    return round(v / MM, 3)


def _part_kind(ref, fpid, value, w, h):
    pre = re.sub(r"\d.*$", "", ref).upper()
    f = fpid.lower()
    v = (value or "").lower()
    if re.search(r"wroom|wrover|mini-1|module|esp32-c3-0|esp32-s3-[wm]", f + " " + v):
        return "module"
    if pre in ("U", "IC"):
        return "chip"
    if pre == "C":
        return "elec" if "cp_elec" in f or "elec" in f else "cap"
    if pre in ("R", "RN", "FB"):
        return "res"
    if pre == "L":
        return "ind"
    if pre in ("D", "LED"):
        return "led" if "led" in f or "led" in v else "diode"
    if pre == "Y" or "crystal" in f:
        return "xtal"
    if pre == "SW" or "button" in f or "switch" in f:
        return "switch"
    if pre in ("J", "P", "CN", "USB"):
        if "usb" in f:
            return "usb"
        if "terminalblock" in f or "screw" in f:
            return "terminal"
        if "pinheader" in f or "pinsocket" in f or "header" in f:
            return "header"
        return "conn"
    if pre in ("Q", "T"):
        return "chip"
    if pre == "F":
        return "res"
    if pre in ("BZ", "LS"):
        return "buzzer"
    if pre in ("H", "MH", "TP", "FID"):
        return None
    return "chip"


HEIGHT = {"module": 3.1, "chip": 1.0, "cap": 0.55, "elec": 5.4, "res": 0.45, "ind": 1.8, "led": 0.6, "diode": 1.0,
          "xtal": 0.8, "switch": 1.6, "usb": 3.2, "terminal": 8.5, "header": 2.5, "conn": 3.0, "buzzer": 7.0}


def _footprint_box(pn, fp):
    """The body of a part in its own frame (mm, unrotated): the F.Fab outline when there is
    one (that is the package), else the pads' extent."""
    ang = fp.GetOrientation().AsRadians()
    c = fp.GetPosition()
    ca, sa = math.cos(ang), math.sin(ang)

    def local(p):
        dx, dy = (p.x - c.x) / MM, (p.y - c.y) / MM
        return dx * ca - dy * sa, dx * sa + dy * ca           # undo the footprint rotation

    pts = []
    for g in fp.GraphicalItems():
        if g.GetClass() == "PCB_SHAPE" and g.GetLayer() in (pn.F_Fab, pn.B_Fab):
            bb = g.GetBoundingBox()
            for p in (pn.VECTOR2I(bb.GetX(), bb.GetY()), pn.VECTOR2I(bb.GetRight(), bb.GetBottom()),
                      pn.VECTOR2I(bb.GetX(), bb.GetBottom()), pn.VECTOR2I(bb.GetRight(), bb.GetY())):
                pts.append(local(p))
    if not pts:
        for p in fp.Pads():
            bb = p.GetBoundingBox()
            for q in (pn.VECTOR2I(bb.GetX(), bb.GetY()), pn.VECTOR2I(bb.GetRight(), bb.GetBottom())):
                pts.append(local(q))
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


FAMILIES = [(r"^USB_?D|^D[+-]$|^USB_D[PN]", "USB data"), (r"^QSPI|^FLASH|^SPI_?CS|^QSPI_SS", "Flash memory"),
            (r"^SDA|^SCL|^I2C", "I2C sensors"), (r"^XIN|^XOUT|^XTAL|^OSC|^XI$|^XO$|^CLK", "Crystal clock"),
            (r"^SWD|^SWCLK|^SWDIO|^NRST|^RUN$|^RESET|^EN$|^BOOT|^IO0$", "Reset and debug"),
            (r"^MOSI|^MISO|^SCK|^SPI|^CS", "SPI bus"), (r"^TX|^RX|^UART", "Serial"),
            (r"LED|WS28|DIN|DOUT|HEAD", "Lights"), (r"^M[AB]\d|^[AB]IN\d|^[AB]OUT|MOT", "Motors"),
            (r"^CC\d|^SBU", "USB-C setup")]


def family(n):
    for rx, label in FAMILIES:
        if re.search(rx, n, re.I):
            return label
    return None


def _net_order(board, nets, gnd, blocks=()):
    """Which nets light up, in what order and colour group: power rails in the order power
    flows, then signals, longest first."""
    ns = board.GetDesignSettings().m_NetSettings
    power, signal = [], []
    for n, length in nets.items():
        if not n or n == gnd or n.startswith("unconnected-"):
            continue
        try:
            is_power = ns.GetEffectiveNetClass(n).GetName() == "Power"
        except Exception:
            is_power = False
        short = nice_net(n, blocks)
        rank = None if re.search(r"SENSE|ADC|DIV|MON|_EN$|_PG$|GOOD", short, re.I) else \
            next((i for i, rx in enumerate(POWER_RANK) if re.search(rx, short, re.I)), None)
        if is_power or rank is not None:
            power.append((rank if rank is not None else len(POWER_RANK), -length, n))
        else:
            signal.append((-length, n))
    return [n for _, _, n in sorted(power)], [n for _, n in sorted(signal)]


def _flow_distances(tracks, pads):
    """For one net: how far along the copper each track starts, measured from the net's
    source pad (a connector or regulator pin when it has one), so the light can travel out
    from there. Returns {track index: (d_start, d_end, flipped)}."""
    key = lambda p: (round(p[0], 2), round(p[1], 2))
    adj = {}
    for i, t in enumerate(tracks):
        a, b = key(t["a"]), key(t["b"])
        L = math.hypot(t["a"][0] - t["b"][0], t["a"][1] - t["b"][1])
        adj.setdefault(a, []).append((b, L, i))
        adj.setdefault(b, []).append((a, L, i))
    if not adj:
        return {}
    src = sorted(pads, key=lambda p: ({"J": 0, "U": 1}.get(re.sub(r"\d.*$", "", p["ref"]), 2)))
    starts = []
    for p in src[:1]:
        near = min(adj, key=lambda k: math.hypot(k[0] - p["p"][0], k[1] - p["p"][1]))
        starts.append(near)
    if not starts:
        starts = [next(iter(adj))]
    dist = {}
    pq = [(0.0, s) for s in starts]
    while pq:
        d, k = heapq.heappop(pq)
        if k in dist:
            continue
        dist[k] = d
        for k2, L, _ in adj[k]:
            if k2 not in dist:
                heapq.heappush(pq, (d + L, k2))
    # parts of a net the copper doesn't join (connected through a via cluster or a pour):
    # start them where they are closest to what is already reached
    out = {}
    far = max(dist.values()) if dist else 0
    for i, t in enumerate(tracks):
        a, b = key(t["a"]), key(t["b"])
        da, db = dist.get(a), dist.get(b)
        if da is None and db is None:
            da = db = far
        da = db if da is None else da
        db = da if db is None else db
        out[i] = (da, db, False) if da <= db else (db, da, True)
    return out


def export(pdir, name):
    """The board as the page needs it (mm, origin at the board's top-left corner)."""
    pn = pcbnew()
    board = pn.LoadBoard(os.path.join(pdir, name + ".kicad_pcb"))
    bb = board.GetBoardEdgesBoundingBox()
    ox, oy = bb.GetX(), bb.GetY()

    def pt(p):
        return [_r(p.x - ox), _r(p.y - oy)]

    from .route import _guess_ground
    gnd = _guess_ground(board)
    outline = []
    polys = pn.SHAPE_POLY_SET()
    if board.GetBoardPolygonOutlines(polys) and polys.OutlineCount():
        o = polys.Outline(0)
        outline = [pt(o.CPoint(k)) for k in range(o.PointCount())]
    if len(outline) < 3:
        w, h = _r(bb.GetWidth()), _r(bb.GetHeight())
        outline = [[0, 0], [w, 0], [w, h], [0, h]]

    tracks_by_net, lengths = {}, {}
    vias = []
    for t in board.GetTracks():
        n = t.GetNetname()
        if t.GetClass() == "PCB_VIA":
            vias.append({"p": pt(t.GetPosition()), "d": _r(t.GetWidth(pn.F_Cu) if _takes_layer(t) else t.GetWidth()), "n": n})
        elif t.GetClass() in ("PCB_TRACK", "PCB_ARC"):
            tracks_by_net.setdefault(n, []).append({"a": pt(t.GetStart()), "b": pt(t.GetEnd()), "w": _r(t.GetWidth()),
                                                     "l": 0 if t.GetLayer() == pn.F_Cu else 1})
            lengths[n] = lengths.get(n, 0) + t.GetLength() / MM

    pads, parts = [], []
    pads_by_net = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        back = fp.GetLayer() == pn.B_Cu
        for p in fp.Pads():
            if not (p.IsOnLayer(pn.F_Cu) or p.IsOnLayer(pn.B_Cu)):
                continue
            sz = p.GetSize(pn.F_Cu) if _takes_layer(p, "GetSize") else p.GetSize()
            d = {"p": pt(p.GetPosition()), "w": _r(sz.x), "h": _r(sz.y), "r": round(p.GetOrientation().AsDegrees(), 1),
                 "s": {pn.PAD_SHAPE_CIRCLE: "c", pn.PAD_SHAPE_OVAL: "o", pn.PAD_SHAPE_ROUNDRECT: "rr"}.get(p.GetShape(), "r"),
                 "th": p.GetAttribute() == pn.PAD_ATTRIB_PTH, "n": p.GetNetname(), "ref": ref,
                 "top": p.IsOnLayer(pn.F_Cu)}
            pads.append(d)
            pads_by_net.setdefault(d["n"], []).append(d)
        if back:
            continue
        fpid = str(fp.GetFPID().GetLibItemName())
        box = _footprint_box(pn, fp)
        if not box:
            continue
        kind = _part_kind(ref, fpid, fp.GetValue(), box[2] - box[0], box[3] - box[1])
        if not kind:
            continue
        parts.append({"ref": ref, "v": fp.GetValue(), "k": kind, "p": pt(fp.GetPosition()),
                      "r": round(fp.GetOrientation().AsDegrees(), 1), "box": [round(x, 3) for x in box],
                      "hgt": HEIGHT.get(kind, 1.0)})

    blocks = _block_prefixes()
    power, signal = _net_order(board, lengths, gnd, blocks)
    nets = []
    for group, names in (("power", power), ("signal", signal)):
        for n in names:
            ts = tracks_by_net.get(n, [])
            if not ts:
                continue
            flow = _flow_distances(ts, pads_by_net.get(n, []))
            for i, t in enumerate(ts):
                d0, d1, flip = flow.get(i, (0, 0, False))
                if flip:
                    t["a"], t["b"] = t["b"], t["a"]
                t["d"] = round(d0, 2)
            nets.append({"n": nice_net(n, blocks), "g": group, "f": family(nice_net(n, blocks)) if group == "signal" else None, "len": round(lengths.get(n, 0), 1), "t": ts})
    others = [t for n, ts in tracks_by_net.items() if n == gnd or n not in power + signal for t in ts]

    from .route import _spec
    spec = _spec(pdir, name) or {}
    build = paths.load_json(os.path.join(pdir, "reports", "build.json"), {}) or {}
    chips = [p["v"] for p in parts if p["k"] in ("chip", "module") and len(p["v"]) <= 16]
    return {"name": name, "title": spec.get("title") or (build.get("title") if build.get("title") not in (None, name) else None) or nice_title(name),
            "w": _r(bb.GetWidth()), "h": _r(bb.GetHeight()), "layers": board.GetCopperLayerCount(),
            "outline": outline, "nets": nets, "other": others, "vias": vias, "pads": pads, "parts": parts,
            "ground": (gnd or "").rsplit("/", 1)[-1], "chips": chips[:4],
            "stats": {"parts": len([f for f in board.GetFootprints()]), "nets": len(lengths),
                      "tracks": sum(len(v) for v in tracks_by_net.values()), "vias": len(vias),
                      "mm": round(sum(lengths.values()))}}


def _takes_layer(item, method="GetWidth"):
    """KiCad 9 sizes some pads and vias per layer (the method takes a layer)."""
    try:
        getattr(item, method)(pcbnew().F_Cu)
        return True
    except TypeError:
        return False


def write(pdir, name, data, fmt="vertical"):
    with open(TEMPLATE) as f:
        page = f.read()
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    page = page.replace("/*BOARD_DATA*/null", blob).replace("/*FORMAT*/\"vertical\"", json.dumps(fmt))
    page = page.replace("<title>Viaduct board</title>", "<title>%s</title>" % _esc(data["title"]))
    out = os.path.join(pdir, "share")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, name + "-share.html")
    with open(path, "w") as f:
        f.write(page)
    return path


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _open(path):
    try:
        if platform.system() == "Darwin":
            subprocess.Popen(["open", path])
        elif platform.system() == "Windows":
            os.startfile(path)                            # noqa: the default browser
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, AttributeError):
        return False


def run(pdir, name, fmt="vertical", open_page=True):
    if not os.path.exists(os.path.join(pdir, name + ".kicad_pcb")):
        ui.always("No board yet: run `kipcb run <spec>` first.")
        return 1
    data = export(pdir, name)
    if not data["nets"]:
        ui.always("The board has no routed connections yet: route it first (`kipcb run <spec>`).")
        return 1
    path = write(pdir, name, data, fmt)
    ui.always("share: %s" % path)
    ui.always("  plays the board in 3D with its connections lighting up; 'Record clip' saves a %s video, "
              "'Save image' a PNG. Nothing is uploaded." % {"vertical": "9:16", "square": "1:1", "wide": "16:9"}[fmt])
    if open_page and not _open(path):
        ui.always("  open it in a browser to play and record it")
    return 0
