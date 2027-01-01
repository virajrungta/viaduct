"""V3.4: "matrix": a key matrix from one line of the spec.

A 48-key matrix is 96 parts and 64 nets that follow one pattern. Written out, they cost
thousands of tokens and are easy to get wrong; here the spec says what is wanted:

    "matrix": {"rows": 4, "cols": 12}
    "matrix": {"rows": ["1*15", "1.5 1*12 1.5", "1.25*3 6.25 1.25*4"]}      (key widths in u)

"hotswap": true uses Kailh sockets; "rgb": 8 adds that many WS2812B underglow LEDs on the
bottom, driven from net LED_DIN through a 3.3 V to 5 V buffer.

It adds a switch and a diode per key, nets ROW0.. and COL0.. (diodes COL2ROW), and the
physical rows for the keyboard template's layout.
"""

import re

WIDTHS = ("1.00", "1.25", "1.50", "1.75", "2.00", "2.25", "2.75", "6.25")
SWITCH = "Button_Switch_Keyboard:SW_Cherry_MX_{w}u_PCB"
DIODE = {"symbol": "Device:D", "value": "1N4148W", "footprint": "Diode_SMD:D_SOD-123", "lcsc": "C81598"}
HOTSWAP = {"footprint": "Viaduct_Keyboard:MX_Hotswap", "value": "MX_Hotswap", "lcsc": "C41430893"}
KEYS = {"hotswap", "rgb", "rows", "cols", "footprint", "value", "diode", "place", "lcsc"}


class MatrixError(Exception):
    pass


def widths(row):
    """"1.5 1*10 1.5" -> [1.5, 1, ... 1, 1.5]"""
    out = []
    for tok in str(row).split():
        m = re.match(r"^(\d+(?:\.\d+)?)u?(?:\*(\d+))?$", tok)
        if not m:
            raise MatrixError('matrix row %r: use key widths like "1.5 1*10 1.5"' % row)
        out += [float(m.group(1))] * int(m.group(2) or 1)
    return out


def _underglow(count, comps, nets, n):
    """A chain of WS2812B-2020 on the 5 V rail, each with its 100 nF, behind a level shifter.
    Returns [[led, cap], ...] for the layout."""
    used = {c.get("ref") for c in comps}

    def ref(prefix, i):
        while "%s%d" % (prefix, i) in used:
            i += 1
        used.add("%s%d" % (prefix, i))
        return "%s%d" % (prefix, i)

    def join(net, *pins):
        nets.setdefault(net, []).extend(pins)
    u, r, c = ref("U", 1), ref("R", 1), ref("C", 1)
    comps += [{"ref": u, "symbol": "Logic_LevelTranslator:SN74LV1T34DBV", "value": "SN74LV1T34", "lcsc": "C100024", "current_ma": 5},
              {"ref": r, "part": "R0603", "value": "330", "place": {"near": u + ".4"}},
              {"ref": c, "part": "C0603", "value": "100nF", "place": {"near": u + ".5"}}]
    join("LED_DIN", u + ".2")
    join("GND", u + ".3", c + ".2")
    join("VBUS", u + ".5", c + ".1")
    join("LED_5V", u + ".4", r + ".1")
    pairs, data = [], "LED_D0"
    join(data, r + ".2")
    for i in range(count):
        d, cap = ref("D", n + 1), ref("C", 1)
        comps += [{"ref": d, "part": "WS2812B-2020", "current_ma": 12, "place": {"side": "bottom"}},
                  {"ref": cap, "part": "C0603", "value": "100nF", "place": {"side": "bottom"}}]
        join("VBUS", d + ".VDD", cap + ".1")
        join("GND", d + ".VSS", cap + ".2")
        join(data, d + ".DIN")
        if i < count - 1:
            data = "LED_D%d" % (i + 1)
            join(data, d + ".DOUT")
        else:
            last = d + ".DOUT"
        pairs.append([d, cap])
    return pairs, last


def expand(raw):
    """raw with its "matrix" turned into components, nets and layout rows (raw is not changed)."""
    mx = raw.get("matrix")
    if not mx:
        return raw
    if not isinstance(mx, dict) or set(mx) - KEYS:
        raise MatrixError('"matrix" takes %s' % ", ".join(sorted(KEYS)))
    if mx.get("hotswap"):
        mx = dict(HOTSWAP, **mx)
    rgb = mx.get("rgb") or 0
    if isinstance(rgb, bool) or not isinstance(rgb, int) or not 0 <= rgb <= 40:
        raise MatrixError('"rgb" is the number of underglow LEDs (1-40), e.g. "rgb": 8')
    rows = mx.get("rows")
    if isinstance(rows, int):
        if not isinstance(mx.get("cols"), int) or rows < 1 or mx["cols"] < 1:
            raise MatrixError('"matrix" needs "rows" and "cols", e.g. {"rows": 4, "cols": 12}')
        rows = [[1.0] * mx["cols"] for _ in range(rows)]
    elif isinstance(rows, list) and rows:
        rows = [widths(r) for r in rows]
    else:
        raise MatrixError('"matrix" needs "rows": a number, or a list of key widths per row')
    fp = mx.get("footprint", SWITCH)
    spec = dict(raw)
    comps = list(raw.get("components") or [])
    nets = {k: (v.split() if isinstance(v, str) else list(v)) for k, v in (raw.get("nets") or {}).items()}
    used = {c.get("ref") for c in comps}
    n, phys = 0, []
    for r, row in enumerate(rows):
        line = []
        for c, w in enumerate(row):
            n += 1
            while "SW%d" % n in used or "D%d" % n in used:
                n += 1
            sw, d, key = "SW%d" % n, "D%d" % n, "KEY%d" % n
            if "{w}" in fp and "%.2f" % w not in WIDTHS:
                raise MatrixError("no %.2fu switch footprint; widths: %s" % (w, " ".join(WIDTHS)))
            s = {"ref": sw, "symbol": "Switch:SW_Push", "value": mx.get("value", "MX"), "footprint": fp.replace("{w}", "%.2f" % w)}
            if mx.get("lcsc"):
                s["lcsc"] = mx["lcsc"]
            if mx.get("place"):
                s["place"] = dict(mx["place"])
            comps += [s, dict(DIODE, **dict(mx.get("diode") or {}, ref=d))]
            nets.setdefault("COL%d" % c, []).append(sw + ".1")
            nets[key] = [sw + ".2", d + ".2"]
            nets.setdefault("ROW%d" % r, []).append(d + ".1")
            line.append(sw if w == 1 else "%s:%gu" % (sw, w))
        phys.append(" ".join(line))
    glow, last = _underglow(rgb, comps, nets, n) if rgb else ([], None)
    spec["components"], spec["nets"] = comps, nets
    if glow:
        nc = raw.get("no_connect") or []
        spec["no_connect"] = (nc.split() if isinstance(nc, str) else list(nc)) + [last]
        pn = raw.get("power_nets") or []
        pn = pn.split() if isinstance(pn, str) else list(pn)
        spec["power_nets"] = pn + [x for x in ("GND", "VBUS") if x not in pn]
    spec["layout"] = dict({"rows": phys}, **dict({"glow": glow} if glow else {}, **(raw.get("layout") or {})))
    spec.setdefault("template", "keyboard")
    spec.pop("matrix")
    return spec
