"""V3.3: board templates."""

import copy
import json
import os
import re
import unittest

from kipcb import blocks, templates
from kipcb.noise import apply_template_levels


def keyboard_spec(rows=2, cols=3, extra=()):
    comps, nets = [], {}
    n = 0
    for r in range(rows):
        for c in range(cols):
            n += 1
            comps.append({"ref": "SW%d" % n, "symbol": "Switch:SW_Push",
                          "footprint": "Button_Switch_Keyboard:SW_Cherry_MX_1.00u_PCB"})
            comps.append({"ref": "D%d" % n, "symbol": "Device:D", "footprint": "Diode_SMD:D_SOD-123"})
            nets.setdefault("COL%d" % c, []).append("SW%d.1" % n)
            nets["K%d" % n] = ["SW%d.2" % n, "D%d.2" % n]
            nets.setdefault("ROW%d" % r, []).append("D%d.1" % n)
    comps += list(extra)
    return {"name": "kb", "template": "keyboard", "components": comps, "nets": nets}


class CatalogueTests(unittest.TestCase):
    def test_every_template_is_complete(self):
        data = templates.load_all()
        self.assertGreaterEqual(len(data), 15)
        known = set(blocks.builtin_blocks())
        forms = templates.load_forms()
        for tid, t in data.items():
            for k in ("name", "summary"):
                self.assertIn(k, t, tid)
            for b in t.get("blocks", []):
                self.assertIn(b, known, "%s lists unknown block %s" % (tid, b))
            for b in (t.get("starter") or {}).get("blocks", []):
                self.assertIn(b["use"], known, tid)
            for nc in t.get("net_classes", []):
                re.compile(nc["match"])
                self.assertNotIn(nc["name"], ("Default", "Power", "Ground", "Fine", "PowerFine"), tid)
                self.assertIn("track", nc)
            for f in t.get("forms", []) + ([t["form"]] if t.get("form") else []):
                self.assertIn(f, forms, tid)
            strat = (t.get("layout") or {}).get("strategy")
            if strat:
                self.assertIn(strat, templates.STRATEGIES, tid)
            for rid, how in (t.get("vdrc") or {}).items():
                self.assertIn(how["level"], ("info", "strict", "calibrated"), tid)

    def test_matrix_templates_route_on_both_layers(self):
        for tid in ("keyboard", "led_array"):
            self.assertEqual(templates.get(tid)["routing"]["bottom"], "free")
        for tid, t in templates.load_all().items():
            self.assertIn((t.get("routing") or {}).get("bottom", "free"), ("free",), tid)

    def test_template_classes_give_way_at_fine_pitch(self):
        raw = keyboard_spec(1, 2)
        templates.apply(raw)
        cls = [c for c in raw["net_classes"] if c["name"] == "Matrix"][0]
        self.assertTrue(cls["template"])

    def test_real_board_numbers(self):
        kb = templates.get("keyboard")
        self.assertGreater(kb["real"]["boards"], 30)
        self.assertEqual(len(kb["real"]["long_side_mm"]), 3)

    def test_unknown_template(self):
        with self.assertRaises(templates.TemplateError):
            templates.get("toaster")


class ClassifyTests(unittest.TestCase):
    def test_keyboard(self):
        self.assertEqual(templates.classify_spec(keyboard_spec(3, 4))[0], "keyboard")

    def test_block_specs(self):
        dev = {"name": "x", "blocks": [{"use": "usb_c_data"}, {"use": "rp2040_minimal"}, {"use": "swd_header"}]}
        self.assertEqual(templates.classify_spec(dev)[0], "mcu_devboard")
        esp = {"name": "x", "blocks": [{"use": "esp32_c3_wroom02"}]}
        self.assertEqual(templates.classify_spec(esp)[0], "wireless")
        chg = {"name": "x", "blocks": [{"use": "usb_c_power"}, {"use": "lipo_charger_tp4056"}]}
        self.assertEqual(templates.classify_spec(chg)[0], "charger")

    def test_adapter(self):
        s = {"name": "x", "components": [
            {"ref": "J1", "footprint": "Connector_USB:USB_C_Receptacle_GCT_USB4105"},
            {"ref": "J2", "footprint": "Connector_USB:USB_C_Receptacle_GCT_USB4105"},
            {"ref": "R1", "footprint": "Resistor_SMD:R_0402"}]}
        self.assertEqual(templates.classify_spec(s)[0], "adapter")


class MatrixTests(unittest.TestCase):
    def test_grid_from_matrix_nets(self):
        boot = {"ref": "SW7", "symbol": "Switch:SW_Push", "footprint": "Button_Switch_SMD:SW_SPST_PTS645"}
        raw = keyboard_spec(2, 3, extra=[boot])
        notes = []
        templates.apply(raw, notes)
        by = {c["ref"]: c for c in raw["components"]}
        p1, p2, p4 = by["SW1"]["place"], by["SW2"]["place"], by["SW4"]["place"]
        self.assertAlmostEqual(p2["x"] - p1["x"], 19.05, places=2)      # same row, next column
        self.assertAlmostEqual(p4["y"] - p1["y"], 19.05, places=2)      # next row
        self.assertAlmostEqual(p4["x"], p1["x"], places=2)
        # each diode in the same spot relative to its key
        off = [(by["D%d" % i]["place"]["x"] - by["SW%d" % i]["place"]["x"],
                by["D%d" % i]["place"]["y"] - by["SW%d" % i]["place"]["y"]) for i in range(1, 7)]
        self.assertTrue(all(abs(o[0] - off[0][0]) < 1e-6 and abs(o[1] - off[0][1]) < 1e-6 for o in off))
        self.assertNotIn("x", boot.get("place", {}))                    # the BOOT button isn't a key
        b = raw["board"]
        self.assertAlmostEqual(b["width"], 2 * 3 + 3 * 19.05, places=1)
        self.assertFalse(b["auto_shrink"])
        self.assertEqual(raw["_template"]["id"], "keyboard")
        self.assertTrue(any("2 rows x 3 columns" in n for n in notes))

    def test_layout_rows_with_wide_key(self):
        raw = keyboard_spec(1, 3)
        raw["layout"] = {"rows": ["SW1 SW2:2u SW3"]}
        templates.apply(raw)
        by = {c["ref"]: c["place"] for c in raw["components"] if c["ref"].startswith("SW")}
        self.assertAlmostEqual(by["SW3"]["x"] - by["SW2"]["x"], 1.5 * 19.05, places=2)

    def test_spec_values_win(self):
        raw = keyboard_spec(1, 2)
        raw["board"] = {"width": 120, "layers": 4}
        raw["components"][0]["place"] = {"x": 50, "y": 50}
        templates.apply(raw)
        self.assertEqual(raw["board"]["width"], 120)
        self.assertEqual(raw["board"]["layers"], 4)
        self.assertEqual(raw["components"][0]["place"], {"x": 50, "y": 50})


class OtherStrategyTests(unittest.TestCase):
    def test_inline_adapter(self):
        raw = {"name": "x", "template": "adapter", "components": [
            {"ref": "J1", "footprint": "Connector_USB:USB_C_Receptacle_GCT_USB4105"},
            {"ref": "J2", "footprint": "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"}],
            "nets": {"VBUS": ["J1.A4", "J2.1"], "GND": ["J1.A1", "J2.4"], "D+": ["J1.A6", "J2.2"], "D-": ["J1.A7", "J2.3"]}}
        templates.apply(raw)
        edges = sorted(c["place"]["edge"] for c in raw["components"])
        self.assertEqual(edges, ["left", "right"])
        self.assertTrue(any(c["name"] == "USB" for c in raw["net_classes"]))

    def test_hat_form(self):
        raw = {"name": "x", "template": "hat_shield", "components": [
            {"ref": "J1", "footprint": "Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical"}], "nets": {}}
        templates.apply(raw)
        self.assertEqual((raw["board"]["width"], raw["board"]["height"]), (65, 56.5))
        self.assertEqual(len(raw["board"]["mounting_holes"]["positions"]), 4)
        if _kicad_footprints():    # the header's position is solved from its pads
            self.assertIn("x", raw["components"][0]["place"])

    def test_power_flow(self):
        raw = {"name": "x", "template": "power_supply", "components": [
            {"ref": "J1", "footprint": "Connector:Barrel_Jack"}, {"ref": "J2", "footprint": "TerminalBlock:TB_1x02"}],
            "nets": {"VIN": ["J1.1"], "VOUT": ["J2.1"], "GND": ["J1.2", "J2.2"]}}
        templates.apply(raw)
        by = {c["ref"]: c["place"]["edge"] for c in raw["components"]}
        self.assertEqual(by, {"J1": "left", "J2": "right"})

    def test_starter_specs(self):
        for tid in templates.load_all():
            s = templates.starter(tid, "demo")
            self.assertEqual(s["template"], tid)
            json.dumps(s)


def _kicad_footprints():
    try:
        from kipcb import fplib, kienv
        fplib.load(kienv.lib_table("fp", ".", {}), "Connector_PinHeader_2.54mm:PinHeader_2x20_P2.54mm_Vertical")
        return True
    except Exception:
        return False


@unittest.skipUnless(_kicad_footprints(), "needs KiCad's footprint libraries")
class FormPinTests(unittest.TestCase):
    PINS = {"1": [8.37, 4.77], "2": [8.37, 2.23], "3": [10.91, 4.77]}

    def test_header_on_top_socket_underneath(self):
        h = templates._fit_pins("Connector_PinHeader_2.54mm:PinHeader_2x20_P2.54mm_Vertical", self.PINS)
        s = templates._fit_pins("Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical", self.PINS)
        self.assertEqual((h["x"], h["y"], h.get("side")), (8.37, 4.77, None))
        self.assertEqual(s.get("side"), "bottom")


class TemplateDrcTests(unittest.TestCase):
    def test_levels(self):
        tpl = {"name": "Keyboard", "vdrc": {"VD-SIG-02": {"level": "info", "why": "slow"},
                                            "VD-MEC-01": {"level": "strict", "why": "plug"}}}
        items = [{"check": "crosstalk", "level": "WARN", "message": "a", "rule": "VD-SIG-02"},
                 {"check": "connector edge", "level": "WARN", "message": "b", "rule": "VD-MEC-01"},
                 {"check": "decoupling", "level": "WARN", "message": "c", "rule": "VD-PWR-02"}]
        apply_template_levels(items, tpl)
        self.assertEqual([i["level"] for i in items], ["PASS", "FAIL", "WARN"])
        self.assertIn("not counted", items[0]["message"])
        apply_template_levels(items, None)       # no template: nothing changes


if __name__ == "__main__":
    unittest.main()
