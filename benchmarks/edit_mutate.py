"""Apply one kind of edit to a spec in place: value | add | remove | move (see edit_seq.sh)."""
import json, sys
p, what = sys.argv[1], sys.argv[2]
d = json.load(open(p))
comps = {c["ref"]: c for c in d["components"]}
gnd = d.get("board", {}).get("ground_pour", "GND")
pwr = "+3V3"
def nets_add(net, pin): d["nets"][net] = d["nets"].get(net, "") + " " + pin
if what == "value":
    r = next((c for c in d["components"] if c.get("symbol") == "Device:R"), d["components"][0])
    r["value"] = ("4.7k" if r["value"] != "4.7k" else "10k") if r.get("symbol") == "Device:R" else r["value"] + "_v2"
elif what == "add":
    d["components"] += [{"ref": "D90", "symbol": "Device:LED", "footprint": "LED_SMD:LED_0603_1608Metric", "value": "Green"},
                        {"ref": "R90", "symbol": "Device:R", "footprint": "Resistor_SMD:R_0402_1005Metric", "value": "1k", "place": {"near": "D90"}}]
    nets_add(pwr, "R90.1"); d["nets"]["EDIT_LED"] = "R90.2 D90.A"; nets_add(gnd, "D90.K")
elif what == "remove":
    d["components"] = [c for c in d["components"] if c["ref"] not in ("D90", "R90")]
    d["nets"].pop("EDIT_LED", None)
    for n in (pwr, gnd):
        if n not in d["nets"]: continue
        d["nets"][n] = " ".join(x for x in d["nets"][n].split() if not x.startswith(("D90.", "R90.")))
elif what == "move":           # drop a part's place hint, so the part goes elsewhere
    c = next((c for c in d["components"] if c.get("symbol") == "Device:R" and c.get("place")),
             next(c for c in d["components"] if c.get("place")))
    c["place"] = {}
d["nets"] = {k: v for k, v in d["nets"].items() if v.strip()}
json.dump(d, open(p, "w"), indent=1)
