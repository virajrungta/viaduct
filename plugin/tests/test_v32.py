"""V3.2: Viaduct DRC (VDRC-1), power traces widened after routing, crystals at their chip."""

import re
import unittest

from kipcb import place, vdrc


class ProtocolTests(unittest.TestCase):
    def test_rule_ids_are_stable_and_complete(self):
        for rid, (group, title, since, holds) in vdrc.RULES.items():
            self.assertRegex(rid, r"^VD-(PWR|CLK|GND|SIG|MEC)-\d\d$")
            self.assertRegex(since, r"^\d+\.\d+$")
            self.assertTrue(title and holds)
        for check, rid in vdrc.CHECK_RULE.items():
            self.assertIn(rid, vdrc.RULES, check)
        self.assertRegex(vdrc.PROTOCOL, r"^VDRC-\d+$")

    def test_a_rule_takes_its_worst_result(self):
        items = [{"rule": "VD-PWR-02", "level": "PASS", "message": "a"},
                 {"rule": "VD-PWR-02", "level": "WARN", "message": "b"},
                 {"rule": "VD-GND-03", "level": "PASS", "message": "c"},
                 {"rule": "VD-SIG-02", "level": "FAIL", "message": "d"},
                 {"rule": None, "level": "FAIL", "message": "not a rule"}]
        res = vdrc.result(items)
        self.assertEqual((res["pass"], res["warn"], res["fail"]), (1, 1, 1))
        self.assertEqual([r["id"] for r in res["rules"]], ["VD-PWR-02", "VD-GND-03", "VD-SIG-02"])
        self.assertEqual(vdrc.headline(res), "Viaduct DRC (%s) 1/3 rules pass, 1 warn, 1 fail" % vdrc.PROTOCOL)

    def test_ipc_2221_widths(self):
        # outer layer, 1 oz, 10 °C rise: about 0.3 mm for 1 A, 0.8 mm for 2 A, nothing for nothing
        self.assertAlmostEqual(vdrc.ipc_width_mm(1.0), 0.30, places=2)
        self.assertAlmostEqual(vdrc.ipc_width_mm(2.0), 0.78, places=1)
        self.assertEqual(vdrc.ipc_width_mm(0), 0.0)
        self.assertLess(vdrc.ipc_width_mm(0.5), 0.25)       # 0.25 mm signal width is fine for 500 mA

    def test_calibration_is_from_real_boards(self):
        self.assertGreater(vdrc.REAL["boards_2layer"], 500)
        self.assertLess(vdrc.REAL["bottom_pour_p10"], vdrc.REAL["bottom_pour_p50"])


class CrystalPlacementTests(unittest.TestCase):
    def test_a_crystals_own_room_isnt_kept_from_its_chip(self):
        # the RP2040's crystal keeps room at its pins for its load caps (bonus); that room isn't
        # needed between the crystal and the chip it serves: was 2 * 3.3 = 6.6 mm, now ~1 mm
        ic = place.Part("U1", (-4, -4, 4, 4), [("20", -3.4, 0, "XIN")], {}, 57, margin=3.5)
        ic.bonus = 3.0
        y = place.Part("Y1", (-2.1, -1.75, 2.1, 1.75), [("1", -1.1, 0, "XIN"), ("3", 1.1, 0, "XTAL")],
                       {"near": "U1.20"}, 4, margin=3.3)
        y.bonus = 2.8
        pl = place.Placer(40, 40, [ic, y], {"XIN": 2, "XTAL": 2})
        self.assertAlmostEqual(pl._pair_gap(y, ic), 2 * 0.5)

    def test_crystal_and_its_load_caps_go_right_after_decoupling(self):
        ic = place.Part("U1", (-4, -4, 4, 4), [("20", -3.4, 0, "XIN"), ("1", 3.4, 0, "VDD")], {}, 57, margin=1.0)
        ic.x, ic.y = 20, 20
        y = place.Part("Y1", (-2.1, -1.75, 2.1, 1.75), [("1", -1.1, 0, "XIN"), ("2", 1.1, 0, "GND")],
                       {"near": "U1.20"}, 4, margin=0.5)
        r = place.Part("R1", (-0.9, -0.5, 0.9, 0.5), [("1", -0.5, 0, "XIN"), ("2", 0.5, 0, "SIG")],
                       {"near": "U1.20"}, 2, margin=0.5)
        pl = place.Placer(40, 40, [ic, r, y], {"XIN": 3, "GND": 20, "SIG": 2, "VDD": 2})
        pl.run(step=1.0, refine_passes=0)
        d = lambda p: min(abs(px - (ic.x - 3.4)) + abs(py - ic.y) for _, px, py, n in p.pad_abs(p.x, p.y, p.rot)
                          if n == "XIN")
        self.assertLessEqual(d(y), d(r))          # the crystal got the spot at the pin, not the resistor


if __name__ == "__main__":
    unittest.main()
