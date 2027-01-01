"""Board templates: a starting basis for common kinds of board (V3.3).

A template is what an experienced designer already knows about a type of board before
placing the first part: the usual size and layer count, how the parts are laid out
(a key grid, connectors at both ends, power flowing input to output), which nets need
care, which Viaduct DRC rules matter more or less, and the review checklist. Each one is
calibrated on real boards of its type from the knowledge corpus (tools/template_stats.py).

A spec opts in with "template": "<id>" (kipcb template suggest picks one). The template
fills in only what the spec leaves out (board size, layers, spacing, rules, net classes,
placement hints) and every value the spec gives wins. Its layout strategy runs on the
expanded spec, so it can place block parts too.

    kipcb templates                 list them
    kipcb template keyboard         what it sets and checks, with real-board numbers
    kipcb template suggest x.json   which template fits a spec
    kipcb new keyboard mypad        a starter spec
"""

import copy
import json
import math
import os
import re

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "data", "templates.json")
_cache = None


class TemplateError(Exception):
    pass


def load_all():
    global _cache
    if _cache is None:
        with open(DATA) as f:
            _cache = json.load(f)
    return copy.deepcopy({k: v for k, v in _cache.items() if not k.startswith("_")})


def save_all(data):
    global _cache
    with open(DATA) as f:
        full = json.load(f)
    full.update(data)
    with open(DATA, "w") as f:
        json.dump(full, f, indent=1)
        f.write("\n")
    _cache = None


def get(tid):
    data = load_all()
    if tid not in data:
        near = [k for k in data if tid.lower() in k or k in tid.lower()]
        raise TemplateError("no template %r (try: %s)" % (tid, ", ".join(near or sorted(data))))
    t = data[tid]
    t["id"] = tid
    return t


# ---------------------------------------------------------------- recognising a board type

_KEYSW = re.compile(r"cherry|_mx|mx_|kailh|choc|gateron|hotswap|keyswitch|matias|alps|SW_MX|PG1350|PG1353", re.I)
_LEDADDR = re.compile(r"ws2812|sk6812|apa102|sk9822|ws2813|ws2815|neopixel|xl-?\d{4}rgb", re.I)
_WIRELESS = re.compile(r"e73-|e104|holyiot|esp32|esp8266|esp-|wroom|wrover|nrf52|nrf51|nrf24|cc2640|cc1101|rfm9|sx12|sx126|sx127|"
                       r"lora|bl602|rtl87|w600|cyw43|pico.?w|xiao|bluetooth|ble", re.I)
_MCU = re.compile(r"rp2040|rp2350|stm32|atmega|attiny|samd|sam[de]\d|atsam|gd32|ch32|nrf5|pic\d|msp430|"
                  r"lpc\d|efm32|ra4m|mimxrt|imxrt|ch55|ch57|esp32|teensy|pico", re.I)
_SOC = re.compile(r"cm4|compute.?module|som\b|so-?dimm|imx[68]|rk3\d|allwinner|zynq|sodimm|ddr|lpddr|"
                  r"mc68|68000|z80|6502|80386|i386|w65c|cy7c|sram|is61|as6c|is42|mt48", re.I)
_FPGA = re.compile(r"ice40|ecp5|artix|spartan|cyclone|max10|gowin|xc7|lfe5|machxo|efinix", re.I)
_CHARGER = re.compile(r"tp4056|mcp7383|bq24|bq25|ip53|ip23|ip5306|ltc40|max1555|cn3791|sgm4056|"
                      r"husb238|ch224|stusb|fusb302|tps2511|ip2721|ap33772|bq2510|lt3652", re.I)
_BMS = re.compile(r"dw01|fs8205|bq29|bq76|bq77|ltc68|isl94|s-8261|cell|18650|21700|bms", re.I)
_REG = re.compile(r"buck|boost|tps5|tps6|tps54|tps56|lm259|lm2596|mp1584|mp2|ap632|ap6320|sy8|xl40|xl60|"
                  r"lmr|ltc36|lt86|max1703|tlv62|rt8|mt36|lm5|uc384|inductor|mcp1640|tps61", re.I)
_MOTOR = re.compile(r"drv8|a4988|tmc2|tmc5|tmc4|l298|l293|tb6612|tb67|mp6|ir2|irs2|fd6288|vnh|bts79|"
                    r"motor|stepper|esc\b|servo|mosfet.?driver|gate.?driver|ucc27|half.?bridge", re.I)
_AUDIO = re.compile(r"pcm5|pcm1|cs43|wm8|tlv320|max9835|tpa3|tpa2|pam8|tda|lm386|ne5532|tl07|tl08|opa|"
                    r"lm358|lm324|tle24|tsv9|tlv2|ad8\d|ina1\d|lm339|mcp600|audio|jack_3\.5|thonkiconn|pj-3|3\.5mm|potentiometer|alpha_rv|pedal", re.I)
_EURO = re.compile(r"eurorack|thonkiconn|pj398|pj301|euro_power|IDC.*2x05|doepfer", re.I)
_RELAY = re.compile(r"relay|optocoupler|pc817|el817|tlp|moc30|triac|ssr|isolat|iso77|adum|si86|terminal.?block|"
                    r"phoenix|screw", re.I)
_USBTOOL = re.compile(r"ch340|cp210|ft232|ft2232|ft4232|pl2303|ch552|ch343|ch9102|cmsis|swd|jtag|j-?link|"
                      r"logic.?analy|programmer|debug", re.I)
_SENSOR = re.compile(r"bme|bmp|sht|hdc|aht|si70|mpu|icm|lsm|bno|lis3|adxl|ina2|ina3|ads1|vl53|apds|tsl|veml|"
                     r"max3010|hx711|mlx9|tmp1|lm75|ccs811|scd4|sgp|qmc|hmc58|ltr|mcp97|mcp98|ds18b|dht\d|abpm|ms5611|"
                     r"lps2|dps310|hdc|si114|bh1750|max318|max6675", re.I)
_RF = re.compile(r"coaxial|sma_|_sma\b|sma.?edge|u\.fl|\bufl|ipex|antenna|balun|\blna\b|si47|adf43|ad936|max283|"
                 r"cc1101|sx127|sx126|rfm9|at86rf|qn80|si53|rtl-?sdr|r820", re.I)
_CONN = re.compile(r"^(J|P|CN|USB|X)\d", re.I)
_HAT = re.compile(r"2x20|02x20|raspberry|rpi|arduino|uno|shield|feather|mikrobus|click|pmod|qwiic|hat\b", re.I)


def _features(comps, nets=(), name=""):
    """Counts of the kinds of part a board has. comps: [{ref, value, footprint, ...}]"""
    f = dict(n=len(comps), keys=0, diodes=0, leds_addr=0, leds=0, conns=0, usb_c=0, mcu=0, wireless=0,
             soc=0, fpga=0, charger=0, bms=0, reg=0, inductors=0, motor=0, audio=0, euro=0, relay=0,
             usbtool=0, sensor=0, rf=0, hat=0, ics=0, header_2x20=0, mosfets=0)
    for c in comps:
        ref = (c.get("ref") or "").upper()
        txt = " ".join(str(c.get(k) or "") for k in ("value", "footprint", "part", "lib", "symbol", "use"))
        pre = re.match(r"[A-Z]+", ref)
        pre = pre.group(0) if pre else ""
        if _KEYSW.search(txt) or (pre in ("SW", "K", "S", "MX", "KEY") and re.search(r"key|mx|choc|kailh", txt, re.I)):
            f["keys"] += 1
        if pre == "D" and not re.search(r"led|tvs|zener|schottky|esd", txt, re.I):
            f["diodes"] += 1
        if _LEDADDR.search(txt):
            f["leds_addr"] += 1
        elif pre in ("LED", "D") and re.search(r"led", txt, re.I):
            f["leds"] += 1
        if _CONN.match(ref):
            f["conns"] += 1
            if re.search(r"usb.?c|type.?c|usb_c|GCT_USB4|USB4105|HRO", txt, re.I):
                f["usb_c"] += 1
            if re.search(r"2x20|02x20", txt):
                f["header_2x20"] += 1
        if pre in ("U", "IC"):
            f["ics"] += 1
        if pre == "Q" or re.search(r"mosfet|ao34|irf|si23", txt, re.I):
            f["mosfets"] += 1
        if pre in ("L",) and re.search(r"\d\s*u?H|inductor", txt, re.I):
            f["inductors"] += 1
        for k, rx in (("wireless", _WIRELESS), ("mcu", _MCU), ("soc", _SOC), ("fpga", _FPGA),
                      ("charger", _CHARGER), ("bms", _BMS), ("reg", _REG), ("motor", _MOTOR),
                      ("audio", _AUDIO), ("euro", _EURO), ("relay", _RELAY), ("usbtool", _USBTOOL),
                      ("sensor", _SENSOR), ("rf", _RF), ("hat", _HAT)):
            if rx.search(txt):
                f[k] += 1
    if re.search(r"keyboard|macropad|keeb|split|ergo|numpad|\d\d%", name, re.I):
        f["keys"] += 4
        f["kb_name"] = 1
    if re.search(r"eurorack|\bmodular\b|\bsynth\b(?!-)", name, re.I) and not re.search(r"circuit-synth", name, re.I):
        f["euro"] += 2
    if re.search(r"hat\b|shield|feather|wing", name, re.I):
        f["hat"] += 2
    f["netn"] = len(nets)
    return f


def _choose(f, w=None, h=None):
    """(template id, reason) for a feature count. Ordered from the most specific shape of
    board to the most general, so a keyboard with an RP2040 is a keyboard, not a dev board."""
    n = max(1, f["n"])
    if (f["keys"] >= 6 and f["keys"] + f["diodes"] >= 0.3 * n) or (f.get("kb_name") and f["diodes"] >= 6):
        return "keyboard", "%d key switches" % f["keys"]
    if f["leds_addr"] >= 8 or (f["leds"] >= 16 and f["leds"] >= 0.3 * n):
        return "led_array", "%d LEDs" % (f["leds_addr"] or f["leds"])
    if f["euro"] >= 2 or (f["audio"] >= 4 and h and 100 <= max(w, h) <= 130):
        return "synth_module", "jacks and pots in a panel format"
    if f["soc"] >= 2 or f["fpga"] or (f["conns"] >= 8 and f["ics"] >= 6) or f["n"] >= 220:
        return "motherboard", "processor, memory or many connectors (%d parts)" % f["n"]
    if f["bms"] >= 2:
        return "battery_bms", "cell protection / balancing"
    if f["charger"]:
        return "charger", "charger or USB PD part"
    if f["motor"] >= 2 or (f["mosfets"] >= 4 and f["motor"]):
        return "motor_driver", "motor or gate driver"
    if f["relay"] >= 2 and f["ics"] <= 6:
        return "io_controller", "relays, isolation or field terminals"
    if f["euro"] or f["audio"] >= 3 or (f["audio"] and f["ics"] <= 4 and not f["mcu"]):
        return "audio", "audio parts"
    if f["rf"] >= 2 and not f["wireless"] or (f["rf"] and re.search(r"sx12|si47|adf4|qn80", "", re.I)):
        return "rf_radio", "RF connector and front end"
    if f["wireless"]:
        return "wireless", "radio module or wireless MCU"
    if f["usbtool"] and not f["mcu"] and f["ics"] <= 6 and f["conns"] >= 2:
        return "usb_tool", "USB bridge or debug probe"
    if (f["header_2x20"] or f["hat"] >= 2) and f["n"] >= 6:
        return "hat_shield", "add-on board header"
    if f["mcu"]:
        return "mcu_devboard", "microcontroller"
    if f["reg"] >= 1 and (f["inductors"] or f["reg"] >= 2) and f["n"] <= 40:
        return "power_supply", "regulator and inductor"
    if f["sensor"] and f["n"] <= 25:
        return "sensor_breakout", "sensor on a small board"
    if f["conns"] >= 2 and f["ics"] <= 1 and f["n"] <= 20:
        return "adapter", "connectors with few or no active parts"
    return "general", "no clear type"


def classify_board(d):
    """A knowledge-corpus board (extracted JSON)."""
    pcb = d.get("pcb") or {}
    f = _features(d.get("components") or [], d.get("nets") or [], (d.get("repo") or "") + " " + (d.get("path") or ""))
    return _choose(f, pcb.get("w"), pcb.get("h"))


def classify_spec(raw):
    """A spec (raw JSON, before or after block expansion)."""
    comps = list(raw.get("components") or [])
    for b in raw.get("blocks") or []:
        comps.append({"ref": "U0", "use": b.get("use", "")})
    b = raw.get("board") or {}
    f = _features(comps, raw.get("nets") or {}, (raw.get("name") or "") + " " + (raw.get("title") or "")
                  + " " + str(raw.get("requirements") or ""))
    return _choose(f, b.get("width"), b.get("height"))


# ---------------------------------------------------------------- applying a template

def _merge_missing(dst, src):
    for k, v in src.items():
        if k not in dst:
            dst[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(dst[k], dict):
            _merge_missing(dst[k], v)


def apply(raw, notes=None):
    """Fill the spec's gaps from its template and run the template's layout strategy.
    Returns the template (or None). raw is the block-expanded spec, changed in place."""
    tid = raw.get("template")
    if not tid:
        return None
    t = get(tid)
    notes = notes if notes is not None else []
    board = raw.setdefault("board", {})
    form = raw.get("form") or t.get("form")
    if isinstance(form, str):
        forms = load_forms()
        if form not in forms:
            raise TemplateError("no form %r (try: %s)" % (form, ", ".join(sorted(forms))))
        fd = forms[form]
        _merge_missing(board, fd.get("board", {}))
        for ref, hint in _form_hints(raw, fd).items():
            notes.append("%s placed where the %s form puts it" % (ref, fd["name"]))
    _merge_missing(board, t.get("board", {}))
    if "rules" in t:
        r = raw.setdefault("rules", {})
        _merge_missing(r, t["rules"])
    for nc in t.get("net_classes", []):
        nets = _match_nets(raw, nc.get("match", ""))
        have = {n for c in raw.get("net_classes", []) for n in c.get("nets", [])}
        nets = [n for n in nets if n not in have]
        if nets:
            c = {k: v for k, v in nc.items() if k != "match"}
            c["nets"] = nets
            c["template"] = True      # fine-pitch fitting may take nets back (spec._fit_tracks_to_pitch)
            raw.setdefault("net_classes", []).append(c)
            notes.append("net class %s for %s" % (c["name"], _short(nets)))
    if t.get("net_roles"):
        roles = raw.setdefault("net_roles", {})
        for rx, role in t["net_roles"].items():
            for n in _match_nets(raw, rx):
                roles.setdefault(n, role)
    lay = dict(t.get("layout") or {})
    lay.update(raw.get("layout") or {})
    strat = lay.get("strategy")
    if strat in STRATEGIES:
        STRATEGIES[strat](raw, lay, notes)
    raw["_template"] = {"id": tid, "name": t["name"], "vdrc": t.get("vdrc", {}), "notes": notes,
                        "checklist": t.get("checklist", [])}
    return t


def _short(xs, n=4):
    xs = list(xs)
    return ", ".join(xs[:n]) + (" +%d" % (len(xs) - n) if len(xs) > n else "")


def _match_nets(raw, rx):
    if not rx:
        return []
    pat = re.compile(rx, re.I)
    return sorted(n for n in (raw.get("nets") or {}) if pat.search(n))


def _comp(raw, ref):
    for c in raw.get("components") or []:
        if c.get("ref") == ref:
            return c
    return None


def _hint(c, **kw):
    """Set placement hints a spec didn't set itself."""
    p = c.setdefault("place", {})
    if any(k in p for k in ("x", "y", "edge")) and any(k in kw for k in ("x", "y", "edge")):
        return False
    for k, v in kw.items():
        p.setdefault(k, v)
    return True


def _pins_by_comp(raw):
    """(ref -> {pin: net}), (net -> [(ref, pin)])"""
    by, nets = {}, {}
    for net, pins in (raw.get("nets") or {}).items():
        for p in pins:
            ref, _, pin = str(p).partition(".")
            by.setdefault(ref, {})[pin] = net
            nets.setdefault(net, []).append((ref, pin))
    return by, nets


def _refnum(ref):
    m = re.search(r"(\d+)$", ref)
    return int(m.group(1)) if m else 0


def _index(name, words):
    """ROW2 -> 2, COL_10 -> 10, R3 -> 3 for nets whose name starts with one of words."""
    m = re.match(r"^[^A-Za-z]*(%s)[_\-\s]?(\d+)$" % "|".join(words), name, re.I)
    return int(m.group(2)) if m else None


# --- strategy: matrix (keyboards, macropads, LED grids, test-point arrays)

def _footprint_center(fp_id):
    """Courtyard centre of a footprint relative to its origin: the key centre of a switch
    footprint, whose origin is usually pin 1, not the middle of the key."""
    try:
        from . import fplib, kienv
        fp = fplib.load(kienv.lib_table("fp", ".", {}), fp_id)
        box = fp.courtyard
        if box:
            return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
    except Exception:
        pass
    m = re.search(r"Cherry_MX|MX_", fp_id or "")
    return (-2.54, 5.08) if m else (0.0, 0.0)


def _symbol_footprint(c):
    """The symbol's default footprint (block ICs leave "footprint" out)."""
    try:
        from . import kienv, symlib
        return symlib.load(kienv.lib_table("sym", ".", {}), c["symbol"]).footprint
    except Exception:
        return None


def _courtyard_dims(c):
    """(w, h) of a part's courtyard in mm; a small passive's when unknown."""
    fp_id = c.get("footprint") or (_symbol_footprint(c) if c.get("symbol") else None)
    if fp_id:
        try:
            from . import fplib, kienv
            b = fplib.load(kienv.lib_table("fp", ".", {}), fp_id).courtyard
            if b:
                return (b[2] - b[0], b[3] - b[1])
        except Exception:
            pass
    return (4.0, 2.0)


def _key_width(fp_id, value=""):
    m = re.search(r"(\d+(?:\.\d+)?)u", (fp_id or "") + " " + (value or ""))
    return float(m.group(1)) if m else 1.0


def matrix(raw, lay, notes):
    """Lay switches (or LEDs) out on the physical grid they're used on, each with its diode
    beside it in the same spot, and the controller in a strip above the grid.

    Rows and columns come, in order of preference, from layout.rows (["SW1 SW2 SW3", ...],
    with optional "SW5:2u" widths), else from the matrix nets the switches sit on (ROWn and
    COLn by name, through the diode for rows), else from reference order in a near-square
    grid. Every key at the same offset from its own diode is what makes a matrix route in
    seconds: each row and column becomes the same short pattern repeated."""
    pitch = float(lay.get("pitch", 19.05))
    by, _ = _pins_by_comp(raw)
    keyrx = re.compile(lay.get("parts", r"^(SW|K|S|KEY|MX|LED|D)\d+$"), re.I)
    keys = []
    for c in raw.get("components") or []:
        ref = c.get("ref", "")
        fp = c.get("footprint", "") or ""
        if not keyrx.match(ref):
            continue
        if ref[:1].upper() == "D" and not re.search(r"led", (fp + c.get("value", "")), re.I):
            continue
        keys.append(c)
    if not lay.get("parts"):
        # key switches by footprint when there are any, so a block's BOOT / RESET buttons stay out
        byfp = [c for c in keys if _KEYSW.search((c.get("footprint") or "") + " " + (c.get("value") or ""))]
        keys = byfp or [c for c in keys if re.match(r"^(SW|K|KEY|MX)\d", c["ref"], re.I)]
    if len(keys) < 2:
        return
    rows = []
    if lay.get("rows"):
        for line in lay["rows"]:
            row = []
            for tok in line.split():
                ref, _, w = tok.partition(":")
                row.append((ref, float(w.rstrip("u")) if w else None))
            rows.append(row)
    else:
        grid = {}
        for c in keys:
            ref = c["ref"]
            r = cidx = None
            for pin, net in by.get(ref, {}).items():
                ci = _index(net, ["COL", "C", "COLUMN"])
                ri = _index(net, ["ROW", "R"])
                if ci is not None:
                    cidx = ci
                if ri is not None:
                    r = ri
                if r is None and ci is None:          # through the diode: switch -> D -> ROW
                    for ref2, pins2 in by.items():
                        if ref2 != ref and ref2[:1] == "D" and net in pins2.values():
                            for net2 in pins2.values():
                                ri2 = _index(net2, ["ROW", "R"])
                                if ri2 is not None:
                                    r = ri2
            if r is not None and cidx is not None:
                grid[ref] = (r, cidx)
        if len(grid) >= 0.8 * len(keys):
            rmin = min(v[0] for v in grid.values())
            cmin = min(v[1] for v in grid.values())
            nr = max(v[0] for v in grid.values()) - rmin + 1
            rows = [[] for _ in range(nr)]
            for ref in sorted(grid, key=lambda k: (grid[k][0], grid[k][1])):
                r, ci = grid[ref]
                rows[r - rmin].append((ref, None, ci - cmin))
            rest = [c["ref"] for c in keys if c["ref"] not in grid]
            if rest:
                rows.append([(ref, None) for ref in rest])
            notes.append("key grid from the matrix nets: %d rows x %d columns"
                         % (nr, max(v[1] for v in grid.values()) - cmin + 1))
        else:
            refs = sorted((c["ref"] for c in keys), key=_refnum)
            ncols = int(lay.get("cols") or math.ceil(math.sqrt(len(refs) * 1.6)))
            rows = [[(r, None) for r in refs[i:i + ncols]] for i in range(0, len(refs), ncols)]
            notes.append("key grid by reference order: %d rows x %d columns (set layout.rows for the real layout)"
                         % (len(rows), ncols))
    margin = float(lay.get("margin", 3.0))
    strip = float(lay.get("controller_strip", 0 if lay.get("controller") == "none" else 24.0))
    # (top is set once the grid's width is known: the strip grows with the controller's parts)
    width_u = 0.0
    placed = 0
    diode_of = {}
    for ref, pins in by.items():
        if ref[:1] == "D":
            for net in pins.values():
                for k in keys:
                    if net in by.get(k["ref"], {}).values() and not re.match(r"^(GND|VCC|\+)", net, re.I):
                        diode_of.setdefault(k["ref"], ref)
    stagger = lay.get("stagger") or []
    width_u = max(sum((it[1] or _key_width(( _comp(raw, it[0]) or {}).get("footprint"))) for it in row)
                  + (float(stagger[i]) if i < len(stagger) else 0.0) for i, row in enumerate(rows))
    if strip and "controller_strip" not in (raw.get("layout") or {}):
        # room for the controller at the fill the RP2040 / STM32 benchmark boards route cleanly at
        keyset = {c["ref"] for c in keys} | set(diode_of.values())
        dims = sorted((_courtyard_dims(c) for c in raw.get("components") or [] if c["ref"] not in keyset),
                      key=lambda d: -d[0] * d[1])
        big = dims[0] if dims and dims[0][0] * dims[0][1] > 150 else None     # a module or big IC
        area = sum(w * h for w, h in (dims[1:] if big else dims))
        # the controller sits in one cluster, not spread along a wide board's whole strip
        usable = min(70.0, max(20.0, width_u * pitch - 2 * margin))
        need = area / (float(lay.get("strip_fill", 0.16)) * usable)
        if big:      # one big part needs its own depth plus room around it, not fill-ratio scaling
            need = max(need, min(big) + 12.0)
        strip = max(strip, round(min(need, 60.0), 1))
        notes.append("controller strip %.0f mm deep for %.0f mm2 of parts%s" % (
            strip, area + (big[0] * big[1] if big else 0), " (incl. a %.0f x %.0f mm part)" % big if big else ""))
    top = margin + strip
    width_u = 0.0
    for ri, row in enumerate(rows):
        x_u = float(stagger[ri]) if ri < len(stagger) else 0.0
        for item in row:
            ref, w = item[0], item[1]
            col = item[2] if len(item) > 2 else None
            c = _comp(raw, ref)
            if not c:
                continue
            w = w or _key_width(c.get("footprint"), c.get("value"))
            if col is not None and not lay.get("rows"):
                x_u = max(x_u, float(col))
            cx = margin + (x_u + w / 2.0) * pitch
            cy = top + (ri + 0.5) * pitch
            ox, oy = _footprint_center(c.get("footprint"))
            if _hint(c, x=round(cx - ox, 3), y=round(cy - oy, 3), rot=0):
                placed += 1
            d = _comp(raw, diode_of.get(ref, ""))
            if d:
                dx, dy = lay.get("diode_offset", [0.0, pitch / 2.0 - 0.6])
                _hint(d, x=round(cx + dx, 3), y=round(cy + dy, 3), rot=lay.get("diode_rot", 0))
            x_u += w
            width_u = max(width_u, x_u)
    glow = lay.get("glow") or []
    if glow:       # underglow on the bottom, on the lines between key rows, which are clear there
        lines = [len(rows) // 2] if len(rows) > 1 and len(glow) < width_u else list(range(1, len(rows))) or [0]
        per = int(math.ceil(len(glow) / float(len(lines))))
        for i, (led, cap) in enumerate(glow):
            ln, k = i // per, i % per
            n = min(per, len(glow) - ln * per)
            k = k if ln % 2 == 0 else n - 1 - k                  # the chain snakes back
            x, y = margin + (k + 0.5) * width_u * pitch / n, top + lines[ln] * pitch
            # data out faces the next LED: the other way round, the chain walls in each ground pad
            turn = 180 if ln % 2 == 0 else 0
            _hint(_comp(raw, led), x=round(x, 2), y=round(y, 2), rot=turn)
            _hint(_comp(raw, cap), x=round(x, 2), y=round(y - 2.3, 2), rot=turn)
        notes.append("%d underglow LEDs on the bottom, between the key rows" % len(glow))
    b = raw.setdefault("board", {})
    b.setdefault("width", round(2 * margin + width_u * pitch, 1))
    b.setdefault("height", round(top + len(rows) * pitch + margin, 1))
    b.setdefault("auto_shrink", False)
    if strip:
        _controller_strip(raw, keys, diode_of, margin, strip, b["width"])
    notes.append("%d keys on a %.2f mm grid, diodes in the gap below each key" % (placed, pitch))


def _controller_strip(raw, keys, diode_of, margin, strip, width):
    """USB at the top edge, centred over the grid; the rest of the controller in the strip."""
    keyrefs = {k["ref"] for k in keys} | set(diode_of.values())
    # the controller chip (most connected pins) in the middle of the strip: left to the placer
    # it hugs the first key row, and every matrix line has to squeeze past its fan-out there
    by, _ = _pins_by_comp(raw)
    ics = [c for c in raw.get("components") or [] if c["ref"] not in keyrefs and c["ref"][:1] == "U"]
    main = max(ics, key=lambda c: len(by.get(c["ref"], {})), default=None)
    if main and len(by.get(main["ref"], {})) >= 16:
        ox, oy = _footprint_center(main.get("footprint") or _symbol_footprint(main))
        _hint(main, x=round(width / 2.0 - ox, 2), y=round(margin + strip * 0.55 - oy, 2))
    for c in raw.get("components") or []:
        if c["ref"] in keyrefs:
            continue
        fp = (c.get("footprint") or "") + (c.get("value") or "")
        p = c.get("place") or {}
        if re.search(r"usb", fp, re.I) and c["ref"][:1] in "JP":
            if "edge" in p and p["edge"] != "top":
                p["edge"] = "top"
            _hint(c, edge="top", at=round(width / 2.0, 1))
        elif not any(k in p for k in ("x", "y", "edge", "near")):
            c.setdefault("place", {})["region"] = [margin, 0, width - margin, margin + strip]


# --- strategy: inline (cables, adapters, breakouts: in one end, out the other)

def inline(raw, lay, notes):
    by, _ = _pins_by_comp(raw)
    conns = [c for c in raw.get("components") or [] if _CONN.match(c.get("ref", ""))]
    if len(conns) < 2:
        return
    conns.sort(key=lambda c: -len(by.get(c["ref"], {})))
    a, b = conns[0], conns[1]
    ends = lay.get("ends", ["left", "right"])
    _hint(a, edge=ends[0])
    _hint(b, edge=ends[1])
    for c in conns[2:]:
        _hint(c, edge=lay.get("others", "bottom"))
    notes.append("%s and %s at opposite ends (%s / %s)" % (a["ref"], b["ref"], ends[0], ends[1]))


# --- strategy: power_flow (supplies, chargers, motor drivers: input -> conversion -> output)

def power_flow(raw, lay, notes):
    by, nets = _pins_by_comp(raw)
    conns = [c for c in raw.get("components") or [] if _CONN.match(c.get("ref", ""))]
    if not conns:
        return
    power_in = lay.get("input_edge", "left")
    power_out = lay.get("output_edge", "right")
    rx_in = re.compile(lay.get("input_nets", r"vin|vbus|vbat|vsys|12v|24v|dc|vmot|vm\b|in"), re.I)
    first = None
    for c in sorted(conns, key=lambda c: c["ref"]):
        ns = " ".join(by.get(c["ref"], {}).values())
        fp = (c.get("footprint") or "") + (c.get("value") or "")
        if first is None and (rx_in.search(ns) or re.search(r"usb|barrel|dc.?jack|xt\d0", fp, re.I)):
            first = c
            _hint(c, edge=power_in)
        else:
            _hint(c, edge=power_out)
    for c in raw.get("components") or []:
        if c.get("ref", "")[:1] == "L" and not (c.get("place") or {}).get("away_from"):
            sens = [x["ref"] for x in raw.get("components") or []
                    if _SENSOR.search((x.get("footprint") or "") + (x.get("value") or ""))]
            if sens:
                _hint(c, away_from=sens, min_dist=8)
    notes.append("power enters on the %s edge and leaves on the %s" % (power_in, power_out))


# --- strategy: edge_io (I/O and relay boards: field terminals in a row on one edge)

def edge_io(raw, lay, notes):
    edge = lay.get("terminal_edge", "bottom")
    n = 0
    for c in raw.get("components") or []:
        fp = (c.get("footprint") or "") + (c.get("value") or "")
        if _CONN.match(c.get("ref", "")) and re.search(r"terminal|screw|phoenix|kf\d|dg\d|wago", fp, re.I):
            n += _hint(c, edge=edge)
    if n:
        notes.append("%d field terminals along the %s edge" % (n, edge))


STRATEGIES = {"matrix": matrix, "inline": inline, "power_flow": power_flow, "edge_io": edge_io}


# ---------------------------------------------------------------- form factors

def load_forms():
    with open(DATA) as f:
        return json.load(f).get("_forms", {})


def _form_hints(raw, fd):
    """Put the parts a form factor fixes (the Pi's 40-pin header, Arduino's headers) where
    the form puts them, matched by footprint."""
    done = {}
    for slot in fd.get("parts", []):
        rx = re.compile(slot["match"], re.I)
        for c in raw.get("components") or []:
            if c["ref"] in done:
                continue
            if rx.search((c.get("footprint") or "") + " " + (c.get("value") or "")):
                place = slot.get("place") or _fit_pins(c.get("footprint"), slot.get("pins") or {})
                if place:
                    _hint(c, **place)
                    done[c["ref"]] = slot
                break
    return done


def _fit_pins(fp_id, pins):
    """Position and rotation that put the footprint's pads where the form wants pins 1, 2
    and 3. Pin headers and sockets number their rows in opposite directions, so a fixed
    rotation would mirror the connector on one of them."""
    from . import fplib, kienv
    from .place import rot_pt
    try:
        fp = fplib.load(kienv.lib_table("fp", ".", {}), fp_id)
    except Exception:
        return None
    pads = {p["number"]: (p["x"], p["y"]) for p in fp.pads}
    if not all(n in pads for n in pins):
        return None
    for side, mx in (("top", 1), ("bottom", -1)):        # a socket fits only from the back
        for rot in (0, 90, 180, 270):
            pt = lambda n: rot_pt(mx * pads[n][0], pads[n][1], deg=rot)
            r1 = pt("1")
            ox, oy = pins["1"][0] - r1[0], pins["1"][1] - r1[1]
            if all(abs(ox + pt(n)[0] - tx) <= 0.05 and abs(oy + pt(n)[1] - ty) <= 0.05
                   for n, (tx, ty) in pins.items()):
                out = {"x": round(ox, 3), "y": round(oy, 3), "rot": rot}
                if side == "bottom":
                    out["side"] = "bottom"
                return out
    return None


# ---------------------------------------------------------------- starter specs and text

def starter(tid, name):
    t = get(tid)
    s = copy.deepcopy(t.get("starter") or {})
    s["name"] = name
    s["template"] = tid
    s.setdefault("requirements", t.get("summary", ""))
    if "components" not in s and "blocks" not in s:
        s["blocks"] = []
    return s


def listing():
    out = []
    for tid, t in sorted(load_all().items(), key=lambda kv: kv[1].get("order", 99)):
        real = t.get("real") or {}
        n = real.get("boards")
        out.append("%-16s %s%s" % (tid, t["summary"], ("  [%d real boards]" % n) if n else ""))
    return out


def describe(tid):
    t = get(tid)
    L = ["%s: %s" % (t["id"], t["name"]), t["summary"], ""]
    if t.get("examples"):
        L.append("Examples: " + ", ".join(t["examples"]))
    real = t.get("real")
    if real:
        L.append("Real boards of this type (%d): %d%% are 2-layer; median %s x %s mm; median track %s mm; "
                 "%s vias/cm2; %s parts" % (real["boards"], real["two_layer_share"] * 100,
                                             real["long_side_mm"][1], real["short_side_mm"][1],
                                             real.get("track_mm_p50"), real.get("vias_per_cm2_p50"),
                                             real.get("parts_p50")))
    b = t.get("board") or {}
    if b:
        L.append("Board: " + ", ".join("%s %s" % (k, v) for k, v in b.items()))
    lay = t.get("layout") or {}
    if lay.get("strategy"):
        L.append("Layout: %s. %s" % (lay["strategy"], lay.get("why", "")))
    if t.get("form"):
        L.append("Form factor: %s" % t["form"])
    forms = t.get("forms")
    if forms:
        L.append("Forms: " + ", ".join(forms))
    for nc in t.get("net_classes", []):
        L.append("Net class %s (%s): track %s mm" % (nc["name"], nc["match"], nc.get("track")))
    v = t.get("vdrc") or {}
    for rid, how in sorted(v.items()):
        L.append("Viaduct DRC %s: %s (%s)" % (rid, how.get("level"), how.get("why", "")))
    if real and real.get("decoupling_mm"):
        L.append("Real boards of this type put decoupling caps %s mm from the pin (median), %s mm at the 75th percentile"
                 % tuple(real["decoupling_mm"]))
    if t.get("blocks"):
        L.append("Useful blocks: " + ", ".join(t["blocks"]))
    if t.get("checklist"):
        L.append("")
        L.append("Checklist:")
        L += ["  - " + x for x in t["checklist"]]
    if t.get("pitfalls"):
        L.append("Common mistakes:")
        L += ["  - " + x for x in t["pitfalls"]]
    return L
