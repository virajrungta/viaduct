"""V3.0.1: an RP2040's DVDD caps reach their pins when learning has given 0402/0603 caps extra room."""

import json
import math
import os
import tempfile
import unittest
from unittest import mock

from kipcb import kienv, learn, place

_HAVE_KICAD = bool(kienv.shared_support()) and os.path.isdir(os.path.join(kienv.shared_support() or "", "symbols"))


def _cap(ref, net, near, learned=0.0):
    p = place.Part(ref, (-0.9, -0.5, 0.9, 0.5), [("1", -0.5, 0, net), ("2", 0.5, 0, "GND")],
                   {"near": near}, 2, margin=0.5 + learned)
    p.learned = learned
    return p


class PairGapTests(unittest.TestCase):
    def setUp(self):
        self.ic = place.Part("U1", (-4, -4, 4, 4), [("1", -3.4, 0, "VDD")], {}, 57, margin=3.5)
        self.ic.bonus = 1.6

    def test_learned_room_counts_once_between_a_cap_and_its_chip(self):
        cap = _cap("C1", "VDD", "U1.1", learned=0.8)
        pl = place.Placer(40, 40, [self.ic, cap], {"VDD": 2, "GND": 20})
        self.assertAlmostEqual(pl._pair_gap(cap, self.ic), 2 * 0.5 + 0.8)     # was 2 * 1.3
        plain = _cap("C2", "VDD", "U1.1")
        self.assertAlmostEqual(pl._pair_gap(plain, self.ic), 1.0)            # unchanged

    def test_learned_room_counts_once_between_caps_of_one_chip(self):
        a, b = _cap("C1", "VDD", "U1.1", 0.8), _cap("C2", "VDD", "U1.1", 0.8)
        other = _cap("C3", "VDD", "U9.1", 0.8)
        pl = place.Placer(40, 40, [self.ic, a, b, other], {"VDD": 2, "GND": 20})
        self.assertAlmostEqual(pl._pair_gap(a, b), 0.5 + 0.5 + 0.8)           # was 2.6
        self.assertAlmostEqual(pl._pair_gap(a, other), 2.6)                  # not siblings: unchanged


SPEC = {
    "name": "rp2040_logger",
    "board": {"layers": 2, "corner_radius": 2, "mounting_holes": {"size": "M2"},
              "ground_pour": "GND", "width": 60, "height": 44},
    "power_nets": "GND VBUS +3V3",
    "blocks": [{"use": "usb_c_data", "params": {"edge": "left"}},
               {"use": "ldo_ap2112_3v3"},
               {"use": "rp2040_minimal", "connect": {"GPIO4": "SDA", "GPIO5": "SCL", "GPIO25": "LED_IN"}},
               {"use": "sht31_i2c"},
               {"use": "i2c_pullups", "connect": {"VCC": "+3V3"}},
               {"use": "swd_header", "params": {"edge": "bottom"}},
               {"use": "led_indicator", "connect": {"IN": "LED_IN"}}],
}


def _learned(fp):
    # what a machine with some routed boards behind it has learned: every 0402/0603 cap has
    # sat at an unrouted connection near a fine-pitch chip at some point
    return 0.8 if fp.startswith("Capacitor_SMD") else 0.4 if fp.startswith("Resistor_SMD") else 0.0


@unittest.skipUnless(_HAVE_KICAD, "KiCad libraries not installed")
class Rp2040DecouplingTests(unittest.TestCase):
    def _far_pins(self, learned):
        from kipcb import pcbgen
        from kipcb.spec import Design
        with tempfile.TemporaryDirectory() as d, mock.patch.object(learn, "extra_margin", learned):
            path = os.path.join(d, "t.json")
            with open(path, "w") as f:
                json.dump(SPEC, f)
            design = Design(path)
            design.validate()
            W, H = pcbgen.board_size(design)
            _, _, holes = pcbgen._holes(design, W, H)
            res, failed, _ = pcbgen.compute_placement(design, None, W, H, holes, quiet=True)
        self.assertEqual(failed, [])
        comps = {c.ref: c for c in design.components}

        def pads(ref):
            x, y, rot = res[ref]
            return [(p["number"],) + tuple(a + b for a, b in zip((x, y), place.rot_pt(p["x"], p["y"], rot)))
                    + (design.pin_net.get((ref, p["number"])),) for p in comps[ref].fp.pads]

        u = next(c.ref for c in design.components if c.value.startswith("RP2040"))
        caps = [q for r in res if r.startswith("C") for q in pads(r)]
        far = {}
        for num, x, y, net in pads(u):
            if net not in ("+3V3",) and "DVDD" not in (net or ""):
                continue
            dist = min(math.hypot(x - cx, y - cy) for _, cx, cy, n in caps if n == net)
            if dist > 5.0:      # preflight fails at 5 mm pad-to-pad; centre to centre is stricter
                far[num] = round(dist, 1)
        return far

    def test_every_rp2040_supply_pin_has_a_cap_close_with_learned_margins(self):
        # V3.0: U3.23 (DVDD) 9.9 mm pad-to-pad, preflight FAIL, never routed
        self.assertEqual(self._far_pins(_learned), {})

    def test_and_without_learning(self):
        self.assertEqual(self._far_pins(lambda fp: 0.0), {})


if __name__ == "__main__":
    unittest.main()
