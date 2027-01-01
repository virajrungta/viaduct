"""V3.4: GPIOs chosen from the layout."""

import json
import os
import re
import tempfile
import types
import unittest

from kipcb import blocks, pinassign


class SpecTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(pinassign.names("ROW0-2 LED COL9..11"), ["ROW0", "ROW1", "ROW2", "LED", "COL9", "COL10", "COL11"])
        with self.assertRaises(pinassign.AssignError):
            pinassign.names("ROW0-2 ROW1")

    def expand(self, assign, use="rp2040_minimal", **kw):
        return blocks.expand({"name": "x", "blocks": [dict({"use": use, "assign": assign}, **kw)]})[0]

    def test_block_gets_a_starting_map(self):
        s = self.expand("ROW0-3 COL0-11", connect={"GPIO0": "LED"})
        rec = s["_assign"][0]
        self.assertEqual(len(rec["nets"]), 16)
        self.assertNotIn("GPIO0", [p for p, _ in rec["pins"]])        # the spec's own choice is kept
        self.assertEqual(len(s["nets"]["LED"]), 1)
        self.assertTrue(all(len(s["nets"][n]) == 1 for n in rec["nets"]))

    def test_lock_and_limits(self):
        s = self.expand({"nets": "A B", "lock": {"B": "GPIO7"}})
        ic = dict(s["_assign"][0]["pins"])
        self.assertEqual(s["nets"]["B"], [ic["GPIO7"]])
        for bad in ({"nets": "A", "lock": {"Z": "GPIO1"}}, {"nets": "A B", "pins": "GPIO1"}, {"nets": "A", "pins": "FOO"},
                    {"nets": "A", "typo": 1}, {"pins": "GPIO1"}, {"nets": "A B", "lock": {"A": "GPIO1", "B": "GPIO1"}}):
            with self.assertRaises(blocks.BlockError, msg=str(bad)):
                self.expand(bad)
        with self.assertRaises(blocks.BlockError):
            self.expand("LED", connect={"GPIO3": "LED"})

    def test_unsafe_pins_are_not_handed_out(self):
        for use, avoid in pinassign.AVOID.items():
            b = blocks.builtin_blocks()[use]
            ports = {n[1:] for n in b["nets"]}
            self.assertTrue([p for p in avoid.split() if p in ports], use)
            pins = {p for p, _ in self.expand("A", use)["_assign"][0]["pins"]}
            self.assertTrue(pins)
            self.assertFalse(pins & set(avoid.split()), use)

    def test_any_part(self):
        raw = {"nets": {"A": "R1.1"}, "no_connect": "U1.PA0 U1.PA1 U1.PA2 U1.NC",
               "assign": {"U1": {"nets": "A B", "pins": "PA0-2"}}}
        pinassign.for_parts(raw)
        self.assertEqual(raw["nets"], {"A": ["R1.1", "U1.PA0"], "B": ["U1.PA1"]})
        self.assertEqual(raw["no_connect"], ["U1.NC", "U1.PA2"])


def chip(n=8, order=None):
    """A chip with n pins along its bottom edge and n targets below, in reverse order."""
    def part(ref, pads):
        return types.SimpleNamespace(ref=ref, place={}, value=ref, fp=types.SimpleNamespace(pads=pads),
                                     sym=types.SimpleNamespace(pins=[]))
    pads = [{"number": str(i), "x": i - n / 2, "y": 4.0} for i in range(n + 4)] + [{"number": "99", "x": 0, "y": -4.0}]
    d = types.SimpleNamespace(power_nets=[], board={}, no_connect=set(), nets={}, pin_net={}, components=[part("U1", pads)])
    placed = {"U1": (50, 50, 0)}
    for i in range(n):
        ref, net = "J%d" % i, "N%d" % i
        d.components.append(part(ref, [{"number": "1", "x": 0, "y": 0}]))
        placed[ref] = (50 - 10 * (i - n / 2), 90, 0)
        d.nets[net] = [("U1", str(i)), (ref, "1")]
        d.pin_net.update({("U1", str(i)): net, (ref, "1"): net})
    d.by_ref = {c.ref: c for c in d.components}
    d.assign = [{"ref": "U1", "nets": ["N%d" % i for i in range(n)], "lock": set(),
                 "pins": {"GPIO%d" % i: str(i) for i in range(n + 4)}}]
    return d, placed


class SolveTests(unittest.TestCase):
    def test_uncrosses(self):
        d, placed = chip()
        mp, (c0, c1, x0, x1) = pinassign.solve(d, d.assign[0], placed)
        self.assertEqual((x0, x1), (28, 0))
        self.assertLess(c1, c0)
        self.assertEqual(len(set(mp.values())), 8)
        self.assertEqual(mp, pinassign.solve(d, d.assign[0], placed)[0])      # same board, same map

    def test_lock_stays(self):
        d, placed = chip()
        d.assign[0]["lock"] = {"N0", "N7"}
        mp, _ = pinassign.solve(d, d.assign[0], placed)
        self.assertEqual((mp["N0"], mp["N7"]), ("GPIO0", "GPIO7"))

    def test_apply_keeps_the_netlist_whole(self):
        d, placed = chip()
        lines, moved = pinassign.assign(d, placed)
        self.assertTrue(moved and lines)
        for net, pins in d.nets.items():
            self.assertEqual(len(pins), 2)
            self.assertTrue(all(d.pin_net[p] == net for p in pins))
        used = {k for k in d.pin_net if k[0] == "U1"}
        self.assertEqual(len(used), 8)
        self.assertFalse(used & d.no_connect)
        self.assertEqual(len(d.no_connect), 4)

    def test_saved_map_survives_reload_and_edit(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "reports"))
            d, placed = chip()
            pinassign.assign(d, placed)
            self.assertEqual(pinassign.record(d, t), [])
            want = pinassign.current(d, d.assign[0])
            e, moved_parts = chip()
            pinassign.restore(e, t)
            self.assertEqual(pinassign.current(e, e.assign[0]), want)
            moved_parts["J0"] = (20, 10, 0)                         # an edit never moves pins in use
            self.assertFalse(pinassign.assign(e, moved_parts, edit=True)[1])
            f, _ = chip()                                            # a changed map is called out
            self.assertIn("changed since the last build", pinassign.record(f, t)[0])


class GiveUpTests(unittest.TestCase):
    def test_longer_attempts_run_before_stopping(self):
        from kipcb.route import _give_up
        stuck, better = ((48, 0), (48, 0)), ((40, 0), (48, 0))
        self.assertFalse(_give_up(4, 4, (48, 0), None))
        self.assertFalse(_give_up(8, 4, *stuck))         # round 3 doubles the time per attempt
        self.assertTrue(_give_up(12, 4, *stuck))
        self.assertFalse(_give_up(12, 4, *better))


class OutputTests(unittest.TestCase):
    PM = {"U3": {"part": "RP2040", "nets": {"COL10": "GPIO4", "COL2": "GPIO7", "ROW0": "GPIO16"}}}

    def test_formats(self):
        self.assertEqual([l.split()[0] for l in pinassign.table(self.PM)], ["U3", "COL2", "COL10", "ROW0"])
        self.assertIn("#define PIN_ROW0 16", pinassign.c_header(self.PM))
        self.assertEqual(pinassign.qmk(self.PM)["matrix_pins"], {"rows": ["GP16"], "cols": ["GP7", "GP4"]})
        avr = {"U1": {"nets": {"ROW0": "PB0", "COL0": "PD2"}}}
        self.assertEqual(pinassign.qmk(avr)["matrix_pins"], {"rows": ["B0"], "cols": ["D2"]})
        self.assertIsNone(pinassign.qmk({"U1": {"nets": {"LED": "PB0"}}}))
        self.assertIn('"ROW0": "GPIO16"', pinassign.lock_text(self.PM)[0])


if __name__ == "__main__":
    unittest.main()
