"""Collect one benchmark run: python3 collect.py out/<label>  ->  out/<label>/results.json + a table."""
import glob, json, os, re, sys

D = sys.argv[1]
rows = []
for log in sorted(glob.glob(os.path.join(D, "*", "run.log"))):
    b = os.path.dirname(log); n = os.path.basename(b)
    spec = json.load(open(os.path.join(b, n + ".json")))
    p = os.path.join(b, spec["name"], "reports")
    rd = lambda f: json.load(open(os.path.join(p, f))) if os.path.exists(os.path.join(p, f)) else {}
    route, drc, noise = rd("route.json"), rd("drc.json"), rd("noise.json")
    text = open(log, errors="replace").read()
    r = {"board": n, "wall": int(open(os.path.join(b, "wall")).read()),
         "status": (re.findall(r"^(READY[^\n]*|NEEDS[^\n]*|BUILT[^\n]*|STOP[^\n]*|ERROR[^\n]*)", text, re.M) or ["?"])[-1][:80],
         "unrouted": route.get("unconnected"), "vias": route.get("vias"), "tracks": route.get("tracks"),
         "drc_errors": sum(1 for v in drc.get("violations", []) if v.get("severity") == "error"),
         "drc_unconnected": len(drc.get("unconnected_items", [])),
         "route_s": route.get("seconds"), "attempts": len(route.get("attempts", []))}
    m = re.search(r"Board \| ([\d.]+) x ([\d.]+) mm, (\d+) layers, (\d+) parts", open(os.path.join(p, "REPORT.md")).read()) \
        if os.path.exists(os.path.join(p, "REPORT.md")) else None
    if m: r.update(size="%sx%s" % m.group(1, 2), layers=int(m.group(3)), parts=int(m.group(4)))
    usb = re.search(r"USB_D[PN]\w*/USB_D[PN]\w*: ([\d.]+) / ([\d.]+) mm -- length mismatch ([\d.]+) mm; via count differs \((\d+) vs (\d+)\)", json.dumps(noise) + text)
    usb2 = re.search(r"USB_D[PN]\w*/USB_D[PN]\w*: ([\d.]+) / ([\d.]+) mm", json.dumps(noise) + text)
    if usb: r["usb_skew_mm"] = float(usb.group(3)); r["usb_vias"] = "%s/%s" % usb.group(4, 5)
    elif usb2: r["usb_skew_mm"] = round(abs(float(usb2.group(1)) - float(usb2.group(2))), 2)
    rows.append(r)
json.dump(rows, open(os.path.join(D, "results.json"), "w"), indent=1)
keys = ["board", "parts", "layers", "size", "unrouted", "drc_errors", "drc_unconnected", "vias", "usb_skew_mm", "wall", "status"]
print(" | ".join(keys))
for r in rows: print(" | ".join(str(r.get(k, "")) for k in keys))
