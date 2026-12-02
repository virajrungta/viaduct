"""Pick JLCPCB/LCSC part numbers for parts that don't have one (V3).

JLCPCB can only assemble parts with an LCSC number. Most specs leave them off the
resistors and capacitors, so a "ready to order" board still needed hand edits before
assembly. This fills them in, conservatively:

  - resistors, capacitors, inductors: the value and the package size must both match
    (and a capacitor must be rated 10 V or more); basic parts in stock win, since they
    carry no extended-part fee
  - chips and modules named by their part number (value "USBLC6-2SC6"): only an exact
    part-number match, in stock, whose package agrees with the footprint
  - anything else (switches, headers, connectors with a description as value) is left
    alone: a wrong guess is worse than a missing number

Searches use JLCPCB's public parts search (lcsc.py), are cached for a week, and are
skipped entirely when offline (KIPCB_OFFLINE=1 or no network): the build never waits on it.
"""
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

from . import lcsc

PASSIVE = {"R": "resistor", "C": "capacitor", "L": "inductor"}
SIZES = ("01005", "0201", "0402", "0603", "0805", "1206", "1210", "1812", "2010", "2512")
PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
SEARCH_TTL = 7 * 24 * 3600
MIN_CAP_VOLTS = 10.0


def _kind(c):
    """'R', 'C', 'L' for a plain passive (Device:R / Device:C_Small / ...), else None."""
    sym = (c.d.get("symbol") or "").split(":")[-1]
    m = re.match(r"^(R|C|L)(_Small|_Polarized|_US)?$", sym)
    if m and not sym.startswith("C_Polarized"):
        return m.group(1)
    return None


def _size(fp_id):
    m = re.search(r"[_:](%s)_" % "|".join(SIZES), fp_id or "")
    return m.group(1) if m else None


def parse_value(v):
    """'5.1k' / '4k7' / '100nF' / '0.1uF' / '10uH' / '100' -> float in base units, or None."""
    s = str(v).strip().replace(" ", "").replace("Ω", "").replace("ohm", "")
    s = re.sub(r"(?i)(F|H)$", "", s)
    m = re.match(r"^(\d+)([pnuµmkKMG])(\d+)$", s)            # 4k7, 2u2
    if m:
        return float(m.group(1) + "." + m.group(3)) * PREFIX[m.group(2)]
    m = re.match(r"^(\d+(?:\.\d+)?)([pnuµmkKMG]?)$", s)
    if not m:
        return None
    return float(m.group(1)) * PREFIX.get(m.group(2), 1.0)


def _num(x):
    t = ("%.3f" % x).rstrip("0").rstrip(".")
    return t


def jlc_value(kind, base):
    """The way JLCPCB writes a value in part descriptions: 5.1kΩ, 100nF, 10uF, 4.7uH."""
    if kind == "R":
        for unit, mult in (("MΩ", 1e6), ("kΩ", 1e3)):
            if base >= mult:
                return _num(base / mult) + unit
        return _num(base) + "Ω"
    unit = "F" if kind == "C" else "H"
    for p, mult in (("u", 1e-6), ("n", 1e-9), ("p", 1e-12)):
        if base >= mult * 0.999:
            return _num(base / mult) + p + unit
    return _num(base / 1e-12) + "p" + unit


def _volts(desc):
    vs = [float(x) for x in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)V(?![\w])", desc or "")]
    return max(vs) if vs else None


def _alnum(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _query(c):
    """(query, matcher) for a component, or None when it isn't one we pick for."""
    kind = _kind(c)
    fp_id = c.footprint_id
    if kind:
        size = _size(fp_id)
        base = parse_value(c.value)
        if not size or base is None or base <= 0:
            return None
        want = jlc_value(kind, base)
        pat = re.compile(r"(?<![\d.])" + re.escape(want) + r"(?![\d])")

        def ok(r):
            if r.get("package") != size or not pat.search(r.get("description", "")):
                return False
            if kind == "C":
                v = _volts(r.get("description"))
                if v is None or v < MIN_CAP_VOLTS:
                    return False
            return True
        return "%s %s %s" % (c.value, size, PASSIVE[kind]), ok
    v = (c.value or "").strip()
    sym = c.d.get("symbol") or ""
    if (not re.match(r"^[A-Za-z0-9][A-Za-z0-9\-./+]{3,}$", v) or not re.search(r"\d", v)
            or not re.search(r"[A-Za-z]", v) or sym.split(":")[0] in ("Connector", "Connector_Generic", "Switch",
                                                                      "Mechanical", "Jumper", "power")):
        return None
    fp = _alnum(fp_id)

    def ok(r):
        if (r.get("mpn") or "").upper() != v.upper():
            return False
        pkg = _alnum(r.get("package"))
        return bool(pkg) and len(pkg) >= 3 and pkg in fp
    return v, ok


def _rank(r):
    cls = {"basic": 0, "preferred": 1}.get(r.get("class"), 2)
    return (cls, -(r.get("stock") or 0))


def _search(query, cache, now):
    key = "q:" + query
    hit = cache.get(key)
    if hit and now - hit.get("_t", 0) < SEARCH_TTL:
        return hit["rows"]
    rows = lcsc.search(query, limit=20)
    if rows is None:
        return None
    cache[key] = {"_t": now, "rows": rows}
    return rows


def fill(design, enabled=True):
    """Set c.d["lcsc"] for components without one. Returns ([(ref, code, summary)], [refs left])."""
    todo = [c for c in design.components if not c.d.get("lcsc") and not c.d.get("dnp")]
    if not enabled or not todo or os.environ.get("KIPCB_OFFLINE") == "1":
        return [], [c.ref for c in todo]
    jobs = {}
    for c in todo:
        q = _query(c)
        if q:
            jobs.setdefault(q[0], []).append((c, q[1]))
    if not jobs:
        return [], [c.ref for c in todo]
    cache = lcsc._load_cache()
    now = time.time()
    queries = sorted(jobs)
    with ThreadPoolExecutor(max_workers=4) as ex:       # a few at once: polite, and ~4x faster
        results = dict(zip(queries, ex.map(lambda q: _search(q, cache, now), queries)))
    if all(r is None for r in results.values()):
        return [], [c.ref for c in todo]                 # offline: say nothing, change nothing
    for rows in results.values():          # the search rows double as part lookups (stock, price)
        for r in rows or []:
            if r.get("code") and r["code"] not in cache:
                cache[r["code"]] = dict(r, _t=now)
    lcsc._save_cache(cache)
    picked = []
    for q in queries:
        rows = results.get(q) or []
        for c, ok in jobs[q]:
            good = sorted((r for r in rows if (r.get("stock") or 0) > 0 and ok(r)), key=_rank)
            if good:
                r = good[0]
                c.d["lcsc"] = r["code"]
                picked.append((c.ref, r["code"], "%s %s, %s" % (r.get("mpn", ""), r.get("package", ""), r.get("class", ""))))
    done = {ref for ref, _, _ in picked}
    return picked, [c.ref for c in todo if c.ref not in done]
