"""V3.4 token efficiency: brief, matrix, failure diagnosis and the single final report."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from kipcb import blocks, brief, diagnose, matrixgen, report  # noqa: E402


class Matrix(unittest.TestCase):
    def test_uniform(self):
        raw = {"name": "k", "matrix": {"rows": 4, "cols": 12}, "nets": {"GND": "J1.1"}}
        s = matrixgen.expand(raw)
        self.assertEqual(len(s["components"]), 96)
        self.assertEqual(len([n for n in s["nets"] if n.startswith("COL")]), 12)
        self.assertEqual(len(s["nets"]["ROW3"]), 12)
        self.assertEqual(s["nets"]["GND"], ["J1.1"])
        self.assertEqual(s["template"], "keyboard")
        self.assertIn("matrix", raw)                 # the input is untouched

    def test_every_pin_connected_once(self):
        s = matrixgen.expand({"matrix": {"rows": 2, "cols": 3}})
        pins = [p for v in s["nets"].values() for p in v]
        self.assertEqual(len(pins), len(set(pins)))
        self.assertEqual(len(pins), 2 * len(s["components"]))

    def test_widths(self):
        s = matrixgen.expand({"matrix": {"rows": ["1.5 1*2 2.25", "6.25"]}})
        fps = {c["ref"]: c["footprint"] for c in s["components"]}
        self.assertTrue(fps["SW1"].endswith("1.50u_PCB"))
        self.assertTrue(fps["SW5"].endswith("6.25u_PCB"))
        self.assertEqual(s["layout"]["rows"][0], "SW1:1.5u SW2 SW3 SW4:2.25u")

    def test_refs_in_use_are_skipped(self):
        s = matrixgen.expand({"components": [{"ref": "D1"}], "matrix": {"rows": 1, "cols": 2}})
        refs = [c["ref"] for c in s["components"]]
        self.assertEqual(len(refs), len(set(refs)))

    def test_hotswap_and_underglow(self):
        s = matrixgen.expand({"power_nets": "GND", "no_connect": "J1.5",
                              "matrix": {"rows": 2, "cols": 3, "hotswap": True, "rgb": 3}})
        by = {c["ref"]: c for c in s["components"]}
        self.assertEqual(by["SW1"]["footprint"], "Viaduct_Keyboard:MX_Hotswap")
        leds = [g[0] for g in s["layout"]["glow"]]
        self.assertEqual([by[r]["part"] for r in leds], ["WS2812B-2020"] * 3)
        # one chain: each DOUT drives the next DIN, the last is a no-connect
        for a, b in zip(leds, leds[1:]):
            self.assertTrue(any(a + ".DOUT" in v and b + ".DIN" in v for v in s["nets"].values()))
        self.assertEqual(s["no_connect"], ["J1.5", leds[-1] + ".DOUT"])
        self.assertEqual(s["power_nets"], ["GND", "VBUS"])
        refs = [c["ref"] for c in s["components"]]
        self.assertEqual(len(refs), len(set(refs)))

    def test_hotswap_socket_is_assembled_on_the_bottom(self):
        from kipcb import fab
        r = {"Ref": "SW1", "Package": "MX_Hotswap", "PosX": "10", "PosY": "-20", "Rot": "0", "Side": "top"}
        out = fab.socket_position(r)
        self.assertEqual((out["Side"], float(out["PosX"]), float(out["PosY"])), ("bottom", 9.365, -16.19))
        other = dict(r, Package="R_0603")
        self.assertIs(fab.socket_position(other), other)

    def test_errors(self):
        for mx in ({"rows": 1, "cols": 2, "rgb": True}, {"rows": 4}, {"rows": ["abc"]}, {"rows": ["1.1"]}, {"rows": 1, "cols": 2, "color": 1}, {"cols": 2}):
            with self.assertRaises(matrixgen.MatrixError):
                matrixgen.expand({"matrix": mx})


class Brief(unittest.TestCase):
    def blocks_of(self, text):
        out = brief.brief(text)
        spec = out[out.index("\n{") + 1:out.index("\nRULES")]
        return json.loads(spec), out

    def test_keyboard(self):
        s, out = self.blocks_of("4x12 keyboard, ESP32-S3, USB-C data, WS2812 underglow, 3.3V LDO")
        self.assertEqual(s["template"], "keyboard")
        self.assertEqual(s["matrix"], {"rows": 4, "cols": 12, "rgb": 8})
        self.assertEqual([b["use"] for b in s["blocks"]], ["esp32_s3_wroom1", "usb_c_data", "ldo_ams1117_3v3"])
        self.assertLess(len(out), 4000)

    def test_keyboard_options_go_in_the_matrix(self):
        s, _ = self.blocks_of("4x12 keyboard, hot-swap MX, ESP32-S3, USB-C data, RGB underglow, 3.3V LDO")
        self.assertEqual(s["matrix"], {"rows": 4, "cols": 12, "hotswap": True, "rgb": 8})
        self.assertEqual(s["blocks"][0]["assign"], "ROW0-3 COL0-11 LED_DIN")
        self.assertNotIn("ws2812b_led", [b["use"] for b in s["blocks"]])

    def test_generic_words_do_not_pick_blocks(self):
        s, out = self.blocks_of("plant sensor, soil moisture probe, esp32-c3")
        self.assertEqual([b["use"] for b in s["blocks"]], ["esp32_c3_wroom02"])
        self.assertIn("LOOK UP  soil moisture probe", out)
        s, _ = self.blocks_of("reset button, sht31")
        self.assertNotIn("esp32_wroom32e", [b["use"] for b in s["blocks"]])

    def test_every_block_is_found_by_its_name(self):
        cat = blocks.builtin_blocks()
        for k in cat:
            self.assertIn(k, brief.match_blocks(k.replace("_", " "), cat, n=3), k)


class Diagnose(unittest.TestCase):
    def test_unconnected_names_nets_and_part(self):
        item = lambda net, x: {"items": [{"description": "Pad 4 [/%s] of U5 on F.Cu" % net, "pos": {"x": x, "y": 80}},
                                         {"description": "PTH pad 2 [/%s] of J11" % net, "pos": {"x": 150, "y": 80}}]}
        line = diagnose.unconnected({"unconnected_items": [item("MA2", 100), item("MB1", 101), item("MB1", 102)]},
                                    {"U5": {"x": 50, "y": 30}})
        self.assertEqual(line, "3 unconnected: MB1 x2, MA2; 3 of 3 are at U5")
        self.assertIsNone(diagnose.unconnected({}, {}))

    def test_errors_grouped(self):
        v = {"type": "clearance", "severity": "error", "items": [{"description": "Track"}, {"description": "Pad 1"}]}
        self.assertEqual(diagnose.errors({"violations": [v, v, dict(v, severity="warning")]}),
                         ["DRC clearance x2, e.g. Track / Pad 1"])

    def test_drc_kinds_all_block(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "reports"))
            for name, data in (("route.json", {"unconnected": 0}), ("drc.json", {"violations": [
                    {"type": "odd", "severity": "error"}]})):
                with open(os.path.join(t, "reports", name), "w") as f:
                    json.dump(data, f)
            self.assertIn("DRC odd x1", " ".join(report.collect(t, "x")["blockers"]))

    def test_repeated_findings_become_one_line(self):
        out = report.grouped(["VD-PWR-02: a", "VD-PWR-02: b", "VD-PWR-02: c", "VD-CLK-01: d", "note: e", "note: f"])
        self.assertEqual(len(out), 4)
        self.assertIn("2 more like it", out[0])


try:
    import pcbnew
except ImportError:
    pcbnew = None


@unittest.skipUnless(pcbnew, "needs KiCad's Python")
class GroundIslands(unittest.TestCase):
    def test_small_island_gets_a_via(self):
        from kipcb import route
        mm = pcbnew.FromMM
        b = pcbnew.NewBoard(os.path.join(tempfile.mkdtemp(), "t.kicad_pcb"))
        for name in ("GND", "SIG"):
            b.Add(pcbnew.NETINFO_ITEM(b, name))
        pts = [(0, 0), (30, 0), (30, 20), (0, 20)]
        for a, z in zip(pts, pts[1:] + pts[:1]):
            e = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_SEGMENT)
            e.SetLayer(pcbnew.Edge_Cuts)
            e.SetStart(pcbnew.VECTOR2I(mm(a[0]), mm(a[1]))); e.SetEnd(pcbnew.VECTOR2I(mm(z[0]), mm(z[1])))
            b.Add(e)
        box = [(10.8, 8.3), (14.2, 8.3), (14.2, 11.7), (10.8, 11.7)]     # a signal loop on the bottom
        for a, z in zip(box, box[1:] + box[:1]):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I(mm(a[0]), mm(a[1]))); t.SetEnd(pcbnew.VECTOR2I(mm(z[0]), mm(z[1])))
            t.SetWidth(mm(0.25)); t.SetLayer(pcbnew.B_Cu); t.SetNet(b.FindNet("SIG"))
            b.Add(t)
        # a ground pad inside the loop keeps the island from being removed
        fp = pcbnew.FOOTPRINT(b)
        pad = pcbnew.PAD(fp)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD); pad.SetShape(pcbnew.PAD_SHAPE_RECT)
        layers = pcbnew.LSET()
        layers.AddLayer(pcbnew.B_Cu)
        pad.SetLayerSet(layers)
        pad.SetSize(pcbnew.VECTOR2I(mm(0.5), mm(0.5))); pad.SetPosition(pcbnew.VECTOR2I(mm(11.7), mm(9.2)))
        pad.SetNet(b.FindNet("GND")); fp.Add(pad); b.Add(fp)
        route.add_pours(b, "GND", 0.3)
        self.assertEqual(route.stitch_islands(b, "GND"), 1)
        vias = [t.GetPosition() for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]
        self.assertTrue(any(mm(11) < v.x < mm(14) and mm(8.5) < v.y < mm(11.5) for v in vias))
        self.assertEqual(route.stitch_islands(b, "GND"), 0)       # nothing left to join


class SkillText(unittest.TestCase):
    def test_no_polling_advice(self):
        with open(os.path.join(HERE, "..", "skills", "design", "SKILL.md"), encoding="utf-8") as f:
            t = f.read()
        self.assertNotIn("check it every", t)
        self.assertIn("run_in_background", t)
        self.assertLess(len(t), 9500)


if __name__ == "__main__":
    unittest.main()
