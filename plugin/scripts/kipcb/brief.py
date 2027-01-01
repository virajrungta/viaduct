"""V3.4: kipcb brief "<features>": everything needed to write a spec, in one call.

A design used to start with ten or more small look-ups (templates, blocks, ports, parts,
guide sections), and every call re-reads the whole conversation. This matches each feature
to a template, verified blocks and parts, and prints their ports, the template's checklist
and a starter spec to fill in."""

import json
import math
import re

from . import blocks, templates

STOP = set("a an the and or with for to of on in my board pcb circuit small please using use that has have "
           "some it is via data power connector module chip key keys".split())
# words that name a kind of thing, not a thing: on their own they only suggest a block
GENERIC = set("sensor header driver button input output supply regulator light display battery port pin protection indicator status reset boot native".split())
ALIAS = [(r"usb[- ]?type[- ]?c|type-c|usbc", "usb c"), (r"neopixels?|rgb leds?|sk6812|ws2812(?!b)", "ws2812b"),
         (r"\blipo\b|li-?ion", "lipo"), (r"micro ?sd|sd card", "microsd"), (r"\bhotswap\b", "hotswap"),
         (r"3\.3 ?v|3v3", "3v3"), (r"\brs-?485\b", "rs485")]


def _words(s):
    s = s.lower()
    for rx, to in ALIAS:
        s = re.sub(rx, to, s)
    return [w for w in re.findall(r"[a-z]+\d+[a-z0-9]*|\d+[a-z]+\d*|[a-z]+|\d+", re.sub(r"[_\-/]", " ", s)) if w not in STOP]


def _stem(ws):
    return {w[:-1] if len(w) > 3 and w[-1] == "s" and w[-2] != "s" else w for w in ws}


def features(text):
    return [p.strip() for p in re.split(r"[,;\n]|\band\b|\bwith\b|\+", text) if p.strip()]


def match_blocks(feature, cat=None, n=2):
    """The blocks that cover a feature's distinctive words, best first."""
    cat = cat or blocks.builtin_blocks()
    heads = {k: _stem(_words(k + " " + b.get("title", ""))) for k, b in cat.items()}
    bodies = {k: _stem(_words(b.get("description", ""))) for k, b in cat.items()}
    df = lambda w: sum(w in h for h in heads.values())
    words = _stem(_words(feature))
    weight = {w: math.log((len(cat) + 1.0) / (1 + df(w))) for w in words}
    known = [v for w, v in weight.items() if df(w)]
    for w in words:                       # "underglow", "robot": words no block uses say little
        if not df(w):
            weight[w] = 0.4 * min(known) if known else 0.0
    total = sum(weight.values())
    if not total:
        return []
    rows = []
    for k in cat:
        s = sum(v * (1.0 if w in heads[k] else 0.3 if w in bodies[k] else 0.0) for w, v in weight.items())
        if s >= 0.5 * total and any(w in heads[k] for w in words):
            rows.append((-s, cat[k].get("support") == "advanced", len(heads[k]), k))
    rows.sort()
    return [r[3] for r in rows if r[0] <= 0.85 * rows[0][0]][:n]


def sure(feature, block, cat):
    """True when the feature names this block by more than a generic word ("plant sensor" doesn't
    mean an SHT31), so it can go straight into the starter spec."""
    hit = _stem(_words(feature)) & _stem(_words(block + " " + cat[block].get("title", "")))
    return bool(hit - GENERIC)


def match_mcu(feature):
    return re.search(r"esp32|rp2040|stm32|atmega|usb|ldo|regulator", feature, re.I)


def match_parts(feature, n=3):
    words = [w for w in _words(feature) if len(w) > 2]
    rows = []
    for name, p in blocks.builtin_parts().items():
        text = ("%s %s %s" % (name, p.get("symbol", ""), p.get("kind", ""))).lower()
        k = sum(w in text for w in words)
        if words and k == len(words):
            rows.append(name)
    return sorted(rows, key=len)[:n]


SAYS = [(r"keyboard|macropad|macro pad|numpad|\bkeeb", "keyboard"), (r"raspberry pi hat|\bp?hat\b|shield|featherwing", "hat_shield"),
        (r"eurorack|synth", "synth_module"), (r"robot|motor", "motor_driver"), (r"\bbms\b|cell balanc", "battery_bms"),
        (r"charger", "charger"), (r"adapter|breakout cable|usb.?c cable", "adapter"), (r"led (matrix|strip|array|panel)", "led_array"),
        (r"motherboard|carrier", "motherboard"), (r"amplifier|audio|headphone", "audio")]


def choose_template(text, use):
    for rx, tid in SAYS:                  # the request names its kind of board
        if re.search(rx, text, re.I):
            return tid
    raw = {"name": text, "blocks": [{"use": u} for u in use]}
    tid, why = templates.classify_spec(raw)
    have = set(_words(text))
    best = (0, None)
    for k, t in templates.load_all().items():
        words = set(_words(k + " " + t["name"] + " " + " ".join(t.get("examples", []))))
        s = len(have & words) + (3 if set(_words(k)) <= have else 0)
        if k != "general" and s > best[0]:
            best = (s, k)
    return best[1] if best[0] >= 3 or (tid == "general" and best[0] >= 2) else tid


def ports(b):
    """A block's ports on one line, numbered runs as ranges (GPIO0-29)."""
    opt = set(b.get("optional", []))
    names = [n[1:] for n in b["nets"] if n.startswith("@")]

    def squash(ns):
        out, runs = [], {}
        for n in ns:
            m = re.match(r"^([A-Za-z_]+)(\d+)$", n)
            if m:
                if m.group(1) not in runs:
                    out.append(m.group(1))
                runs.setdefault(m.group(1), []).append(int(m.group(2)))
            else:
                out.append("=" + n)
        txt = []
        for o in out:
            if o[0] == "=":
                txt.append(o[1:])
                continue
            v, parts = sorted(runs[o]), []
            for i in v:
                if parts and parts[-1][1] == i - 1:
                    parts[-1][1] = i
                else:
                    parts.append([i, i])
            txt += ["%s%d%s" % (o, a, "-%d" % z if z > a else "") for a, z in parts]
        return " ".join(txt)
    d = b.get("defaults", {})
    req = " ".join("%s%s" % (p, "=" + d[p] if p in d else "") for p in names if p not in opt)
    return req + (" | optional: " + squash([p for p in names if p in opt]) if opt else "")


def brief(text):
    cat = blocks.builtin_blocks()
    found, extra, left = [], [], []
    keys = bool(re.search(SAYS[0][0], text, re.I))
    hotswap = keys and re.search(r"hot[- ]?swap", text, re.I)
    perkey = keys and re.search(r"per[- ]?key", text, re.I)
    glow = keys and not perkey and re.search(r"underglow|rgb|ws2812|neopixel", text, re.I)
    for f in features(text):
        if keys and re.search(r"hot[- ]?swap|underglow|rgb|ws2812|neopixel|\bmx\b|cherry", f, re.I) and not match_mcu(f):
            continue                      # part of the "matrix" line below
        hits = match_blocks(f, cat)
        if hits and not sure(f, hits[0], cat):
            extra += [h for h in hits if h not in found + extra]
            left.append(f)
        elif hits:
            if hits[0] not in found:
                found.append(hits[0])
            extra += [h for h in hits[1:] if h not in found + extra]
        else:
            left.append(f)
    tid = choose_template(text, found)
    t = templates.get(tid)
    dims = re.search(r"\b(\d+)\s*x\s*(\d+)\b(?!\s*mm)", text)
    L = ["TEMPLATE %s: %s" % (tid, t["summary"])]
    if t.get("layout", {}).get("strategy"):
        L.append("  layout: " + t["layout"]["strategy"])
    L += ["  check: " + c for c in t.get("checklist", [])[:6]]
    L += ["  avoid: " + c for c in t.get("pitfalls", [])[:3]]
    if found:
        L.append("BLOCKS (verified, nothing to look up)")
    for k in found:
        b = cat[k]
        L.append("  %s: %s%s" % (k, b["title"], " [advanced: %s]" % b["support_note"] if b.get("support") == "advanced" else ""))
        L.append("    ports: " + ports(b))
        if b.get("params"):
            L.append("    params: " + " ".join("%s=%s" % kv for kv in b["params"].items()))
    extra = [e for e in extra if e not in found]
    if extra:
        L.append("  also fit: " + "; ".join("%s (%s)" % (k, cat[k]["title"]) for k in extra[:4]))
    known = set(_words(t["name"] + " " + tid + " " + " ".join(t.get("examples", []))))
    for f in left:
        ps = match_parts(f)
        if ps:
            L.append("PART   %s -> %s" % (f, ", ".join(ps)))
        elif not (set(_words(f)) & known):
            L.append('LOOK UP  %s: no prebuilt block or part (kipcb sym-search "%s")' % (f, f))
    s = {"name": "my_board", "template": tid, "power_nets": "GND",
         "blocks": [{"use": k} for k in found] or (t.get("starter") or {}).get("blocks", [])}
    if tid == "keyboard":
        r, c = (int(dims.group(1)), int(dims.group(2))) if dims else (4, 12)
        s["matrix"] = {"rows": r, "cols": c}
        if hotswap:
            s["matrix"]["hotswap"] = True
        if glow:
            s["matrix"]["rgb"] = 8
            L.append("MATRIX  \"rgb\": 8 is the underglow LED count; LEDs, caps, 5 V level shifter and net LED_DIN are all added for you")
        if perkey:
            L.append("NOTE   per-key RGB isn't built in; offer underglow (\"rgb\": 8 in the matrix) or wire ws2812b_led blocks")
        for b in s["blocks"]:
            if any(n.startswith(("@GPIO", "@IO", "@PB")) for n in cat.get(b["use"], {}).get("nets", {})):
                b["assign"] = "ROW0-%d COL0-%d%s" % (r - 1, c - 1, " LED_DIN" if glow else "")
                break
        for b in s["blocks"]:
            if b["use"].startswith("usb_c"):
                b["params"] = {"edge": "top"}
    s["components"], s["nets"] = [], {}
    L.append("STARTER SPEC (add what is missing, save it, then `kipcb run`)")
    L.append("{" + ",\n ".join("%s: %s" % (json.dumps(k), json.dumps(v)) for k, v in s.items()) + "}")
    L.append("RULES  ports join the net of the same name unless \"connect\" says otherwise; every pin of your own parts goes on "
             "a net or in \"no_connect\"; list supply nets in power_nets; connectors take {\"edge\": ...}, decoupling caps "
             "{\"near\": \"U1.VDD\"}; part names like R0603, C0805, HEADER_1x04 need no look-up")
    return "\n".join(L)
