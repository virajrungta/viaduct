"""V3.1.1: an AMS1117 next to an RP2040 keeps its full spacing and its input cap at VI."""

import json
import math
import os
import tempfile
import unittest
from unittest import mock

from kipcb import kienv, learn, place

from test_v301 import SPEC, _learned

_HAVE_KICAD = bool(kienv.shared_support()) and os.path.isdir(os.path.join(kienv.shared_support() or "", "symbols"))


def _host(ref, bonus, bonus_learned):
    p = place.Part(ref, (-3, -3, 3, 3), [("1", -2.5, 0, "VDD")], {}, 8, margin=0.5 + bonus)
    p.bonus, p.bonus_learned = bonus, bonus_learned
    return p


class HostGapTests(unittest.TestCase):
    def test_two_chips_keeping_room_for_their_caps_dont_both_add_the_learned_top_up(self):
        mcu, reg = _host("U1", 3.2, 1.6), _host("U2", 2.8, 1.6)
        header = place.Part("J1", (-1, -5, 1, 5), [("1", 0, 0, "SWD")], {}, 5, margin=0.5)
        pl = place.Placer(60, 40, [mcu, reg, header], {"VDD": 3, "SWD": 2})
        self.assertAlmostEqual(pl._pair_gap(mcu, reg), (3.7 - 1.6) + (3.3 - 1.6))   # was 7.0
        self.assertAlmostEqual(pl._pair_gap(mcu, header), 3.7 + 0.5)              # kept: header keeps no room

    def test_a_chip_others_wait_for_is_placed_before_loose_parts(self):
        # a regulator wired only to rails (no small-net links) used to go in after an LED
        mcu = place.Part("U1", (-3, -3, 3, 3), [("1", -2.5, 0, "SIG"), ("2", 2.5, 0, "VDD")], {}, 8, margin=0.5)
        reg = place.Part("U2", (-3, -3, 3, 3), [("1", -2, 0, "VDD"), ("2", 2, 0, "VIN")], {}, 4, margin=0.5)
        cap = place.Part("C1", (-0.9, -0.5, 0.9, 0.5), [("1", -0.5, 0, "VIN"), ("2", 0.5, 0, "GND")],
                         {"near": "U2.2"}, 2, margin=0.5)
        led = place.Part("D1", (-0.9, -0.5, 0.9, 0.5), [("1", -0.5, 0, "SIG"), ("2", 0.5, 0, "GND")], {}, 2, margin=0.5)
        order = []
        pl = place.Placer(40, 30, [mcu, reg, cap, led], {"VDD": 20, "VIN": 20, "GND": 20, "SIG": 2})
        real = pl._place_free
        with mock.patch.object(pl, "_place_free", side_effect=lambda p, s: order.append(p.ref) or real(p, s)):
            pl.run(refine_passes=0)
        self.assertLess(order.index("U2"), order.index("D1"))


AMS = dict(SPEC, board=dict(SPEC["board"], width=57, height=42),
           blocks=[dict(b, use="ldo_ams1117_3v3") if b["use"] == "ldo_ap2112_3v3" else b for b in SPEC["blocks"]])


@unittest.skipUnless(_HAVE_KICAD, "KiCad libraries not installed")
class Ams1117Rp2040Tests(unittest.TestCase):
    def _place(self, learned):
        from kipcb import pcbgen
        from kipcb.spec import Design
        with tempfile.TemporaryDirectory() as d, mock.patch.object(learn, "extra_margin", learned):
            path = os.path.join(d, "t.json")
            with open(path, "w") as f:
                json.dump(AMS, f)
            design = Design(path)
            design.validate()
            W, H = pcbgen.board_size(design)
            _, _, holes = pcbgen._holes(design, W, H)
            res, failed, log = pcbgen.compute_placement(design, None, W, H, holes, quiet=True)
        self.assertEqual(failed, [])
        comps = {c.ref: c for c in design.components}

        def pads(ref):
            x, y, rot = res[ref]
            return [(p["number"],) + tuple(a + b for a, b in zip((x, y), place.rot_pt(p["x"], p["y"], rot)))
                    + (design.pin_net.get((ref, p["number"])),) for p in comps[ref].fp.pads]

        caps = [q for r in res if r.startswith("C") for q in pads(r)]
        far = {}
        for c in design.components:
            if not (c.value.startswith("RP2040") or c.value.startswith("AMS1117")):
                continue
            for num, x, y, net in pads(c.ref):
                if net not in ("+3V3", "VBUS") and "DVDD" not in (net or ""):
                    continue
                dist = min(math.hypot(x - cx, y - cy) for _, cx, cy, n in caps if n == net)
                key = "%s.%s" % (c.ref, num)      # SOT-223 pin 2 is a leg and the tab: either will do
                far[key] = min(far.get(key, dist), dist)
        far = {k: round(v, 1) for k, v in far.items() if v > 5.0}    # preflight fails at 5 mm pad-to-pad
        return far, [l for l in log if "reduced spacing" in l]

    def test_with_learned_margins(self):
        # V3.1: the AMS1117 squeezed to 1.65 mm in a corner, its input cap 8.2 mm pad-to-pad from VI
        self.assertEqual(self._place(_learned), ({}, []))

    def test_without_learning(self):
        self.assertEqual(self._place(lambda fp: 0.0), ({}, []))


if __name__ == "__main__":
    unittest.main()
