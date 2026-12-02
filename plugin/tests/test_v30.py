"""V3.0: automatic JLCPCB part numbers, auto-applied placement fixes, faster lookups."""

import json
import os
import tempfile
import unittest
from unittest import mock

from kipcb import autolcsc, lcsc, paths, preflight, run


class Comp(object):
    def __init__(self, ref, symbol, value, footprint, **extra):
        self.ref, self.value = ref, value
        self.d = dict(ref=ref, symbol=symbol, value=value, footprint=footprint, **extra)

    @property
    def footprint_id(self):
        return self.d["footprint"]

    @property
    def place(self):
        return self.d.get("place") or {}


class Design(object):
    def __init__(self, comps):
        self.components = comps


def row(code, mpn, package, desc, cls="basic", stock=1000):
    return {"code": code, "mpn": mpn, "package": package, "description": desc, "class": cls,
            "stock": stock, "found": True}


class ValueTests(unittest.TestCase):
    def test_values_are_read_and_written_the_way_jlcpcb_does(self):
        cases = [("C", "0.1uF", "100nF"), ("C", "100n", "100nF"), ("C", "22pF", "22pF"), ("C", "4.7u", "4.7uF"),
                 ("R", "4k7", "4.7kΩ"), ("R", "5.1k", "5.1kΩ"), ("R", "100", "100Ω"), ("R", "1M", "1MΩ"),
                 ("L", "10uH", "10uH")]
        for kind, raw, want in cases:
            self.assertEqual(autolcsc.jlc_value(kind, autolcsc.parse_value(raw)), want, raw)
        self.assertIsNone(autolcsc.parse_value("RESET"))


class FillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(lcsc, "_cache_path", return_value=os.path.join(self.tmp.name, "c.json"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        os.environ.pop("KIPCB_OFFLINE", None)

    def fill(self, comps, rows):
        with mock.patch.object(lcsc, "search", side_effect=lambda q, limit=20: rows.get(q, [])):
            return autolcsc.fill(Design(comps))

    def test_passives_need_the_same_value_package_and_a_safe_voltage(self):
        c = Comp("C1", "Device:C", "100nF", "Capacitor_SMD:C_0402_1005Metric")
        r = Comp("R1", "Device:R", "10k", "Resistor_SMD:R_0603_1608Metric")
        rows = {
            "100nF 0402 capacitor": [
                row("C9", "low-volt", "0402", "100nF 6.3V X5R 0402"),           # too low a rating
                row("C8", "wrong-size", "0603", "100nF 50V X7R 0603"),
                row("C2", "ext", "0402", "100nF 50V X7R 0402", cls="extended", stock=10 ** 7),
                row("C1525", "basic", "0402", "100nF 16V X7R 0402")],          # basic wins over stock
            "10k 0603 resistor": [row("C7", "x", "0603", "100kΩ 1% 0603"),       # 100k is not 10k
                                  row("C25804", "y", "0603", "10kΩ ±1% 0603")],
        }
        picked, left = self.fill([c, r], rows)
        self.assertEqual(c.d["lcsc"], "C1525")
        self.assertEqual(r.d["lcsc"], "C25804")
        self.assertEqual(left, [])
        self.assertEqual(len(picked), 2)

    def test_chips_need_an_exact_part_number_in_stock_and_a_matching_package(self):
        u = Comp("U3", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", "Package_TO_SOT_SMD:SOT-23-6")
        d = Comp("D1", "LED:WS2812B-2020", "WS2812B-2020", "LED_SMD:LED_WS2812B-2020_PLCC4_2.0x2.0mm")
        rows = {"USBLC6-2SC6": [row("C5180249", "USBLC6-2SC6-ES", "SOT-23-6L", "ESD"),
                                row("C2827654", "USBLC6-2SC6", "SOT-23-6", "ESD", cls="extended")],
                "WS2812B-2020": [row("C965555", "WS2812B-2020", "SMD,2.2x2mm", "LED", stock=0)]}
        picked, left = self.fill([u, d], rows)
        self.assertEqual(u.d["lcsc"], "C2827654")
        self.assertNotIn("lcsc", d.d)                    # out of stock: left for the user
        self.assertEqual(left, ["D1"])

    def test_parts_that_have_a_number_or_are_ambiguous_are_left_alone(self):
        keep = Comp("U1", "Regulator_Linear:AMS1117-3.3", "AMS1117-3.3", "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
                    lcsc="C6186")
        sw = Comp("SW1", "Switch:SW_Push", "RESET", "Button_Switch_SMD:SW_SPST_PTS810")
        hdr = Comp("J2", "Connector_Generic:Conn_01x04", "SENSOR", "Connector_PinHeader_2.54mm:PinHeader_1x04")
        with mock.patch.object(lcsc, "search") as search:
            picked, left = autolcsc.fill(Design([keep, sw, hdr]))
        search.assert_not_called()
        self.assertEqual(keep.d["lcsc"], "C6186")
        self.assertEqual((picked, left), ([], ["SW1", "J2"]))

    def test_offline_changes_nothing(self):
        c = Comp("C1", "Device:C", "1uF", "Capacitor_SMD:C_0402_1005Metric")
        with mock.patch.object(lcsc, "search", return_value=None):
            picked, left = autolcsc.fill(Design([c]))
        self.assertEqual((picked, left), ([], ["C1"]))
        self.assertNotIn("lcsc", c.d)

    def test_search_results_seed_the_part_cache(self):
        c = Comp("C1", "Device:C", "1uF", "Capacitor_SMD:C_0402_1005Metric")
        self.fill([c], {"1uF 0402 capacitor": [row("C52923", "x", "0402", "1uF 25V X5R 0402")]})
        with mock.patch.object(lcsc, "_fetch") as fetch:
            info = lcsc.lookup(["C52923"])
        fetch.assert_not_called()                        # no second network call for the stock check
        self.assertTrue(info["C52923"]["found"])


class FixTests(unittest.TestCase):
    def test_a_hint_the_part_already_has_is_not_suggested_again(self):
        by_ref = {"C4": Comp("C4", "Device:C", "100nF", "x", place={"near": "U3.3V3"}),
                  "C5": Comp("C5", "Device:C", "100nF", "x")}
        same = preflight._dedupe_fix('{"place": {"near": "U3.1"}} on C4', by_ref)
        self.assertIn("already has", same)
        new = '{"place": {"near": "U3.1"}} on C5'
        self.assertEqual(preflight._dedupe_fix(new, by_ref), new)
        self.assertEqual(preflight._dedupe_fix("enlarge the board", by_ref), "enlarge the board")

    def test_the_run_picks_up_structured_fixes_for_parts_the_user_did_not_place(self):
        with tempfile.TemporaryDirectory() as pdir:
            os.makedirs(paths.reports(pdir), exist_ok=True)
            items = [{"check": "layout", "level": "WARN", "message": "esd far", "fix": '{"place": {"near": "J1"}} on U3'},
                     {"check": "placement", "level": "WARN", "message": "cap far", "fix": '{"place": {"near": "U1.2"}} on C1'},
                     {"check": "density", "level": "WARN", "message": "full", "fix": "enlarge the board"},
                     {"check": "layout", "level": "PASS", "message": "ok", "fix": '{"place": {"near": "J1"}} on U9'}]
            with open(os.path.join(paths.reports(pdir), "preflight.json"), "w") as f:
                json.dump({"items": items}, f)
            d = Design([Comp("U3", "x", "x", "x"), Comp("C1", "x", "x", "x", place={"near": "U1.VDD"}),
                        Comp("U9", "x", "x", "x")])
            self.assertEqual(run._auto_fixes(pdir, d), {"U3": {"near": "J1"}})    # C1 is the user's


from kipcb import kienv as _kienv
_HAVE_KICAD = bool(_kienv.shared_support()) and os.path.isdir(os.path.join(_kienv.shared_support() or "", "symbols"))


@unittest.skipUnless(_HAVE_KICAD, "KiCad libraries not installed")
class LogicLevelTests(unittest.TestCase):
    def test_a_3v3_mcu_driving_a_5v_motor_drivers_inputs_is_a_note_not_warnings(self):
        from kipcb.spec import Design
        spec = {"name": "t", "board": {"width": 60, "height": 50}, "power_nets": "GND VBUS +3V3",
                "blocks": [{"use": "usb_c_power"}, {"use": "ldo_ams1117_3v3"},
                           {"use": "esp32_c3_wroom02", "connect": {"IO4": "AIN1", "IO5": "AIN2", "IO6": "BIN1",
                                                                     "IO7": "BIN2", "IO10": "FLT"}},
                           {"use": "drv8833_motor", "connect": {"VM": "VBUS", "FAULT": "FLT"}}]}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.json")
            with open(path, "w") as f:
                json.dump(spec, f)
            design = Design(path)
            design.validate()
        self.assertFalse([w for w in design.warnings if w.startswith("logic levels")])
        notes = [n for n in design.notes if n.startswith("logic levels")]
        self.assertEqual(len(notes), 1)
        self.assertIn("AIN1", notes[0])
        self.assertNotIn("FLT", notes[0])           # open-drain: the pull-up sets its level



class LiveProgressTests(unittest.TestCase):
    def test_the_routing_item_shows_a_live_bar_while_fresh(self):
        import time
        from kipcb import progress
        it = {"name": "Routing", "status": "active", "est": "~2 min",
              "live": {"routed": 0.75, "left": 17, "attempt": 1, "secs": 41, "at": time.time()}}
        self.assertEqual(progress.live_text(it), "▰▰▰▰▰▰▰▰▱▱ 75% routed, 17 left · attempt 1 · 0:41")
        state = {"name": "b", "items": [dict(it)]}
        self.assertIn("75% routed", progress.render_line(state))
        it["live"]["at"] = time.time() - 120                # stale: back to the estimate
        self.assertEqual(progress.live_text(it), "")
        self.assertIn("~2 min", progress.render_line({"name": "b", "items": [it]}))

    def test_live_updates_land_on_the_routing_item(self):
        from kipcb import progress
        with tempfile.TemporaryDirectory() as pdir, mock.patch.object(progress, "_pointer",
                                                                      return_value=os.path.join(pdir, "ptr.json")):
            progress.start(pdir, "b", {})
            progress._last_live[0] = 0
            progress.live(pdir, {"routed": 0.5, "left": 4, "attempt": 2, "secs": 10})
            item = [i for i in progress.load(pdir)["items"] if i["name"] == "Routing"][0]
            self.assertEqual((item["status"], item["live"]["left"]), ("active", 4))
            progress.stage(pdir, "b", "route", True)
            item = [i for i in progress.load(pdir)["items"] if i["name"] == "Routing"][0]
            self.assertNotIn("live", item)


class LayerSwitchReportTests(unittest.TestCase):
    def test_the_report_says_when_a_board_moved_to_4_layers(self):
        from kipcb import report
        with tempfile.TemporaryDirectory() as pdir:
            rdir = paths.reports(pdir)
            os.makedirs(rdir, exist_ok=True)
            for name, data in (("build.json", {"layers": 4, "width": 89, "height": 65}),
                               ("layer_switch.json", {"from": 2, "to": 4, "unrouted_before": 1, "unrouted_after": 0})):
                with open(os.path.join(rdir, name), "w") as f:
                    json.dump(data, f)
            r = report.collect(pdir, "b")
            self.assertTrue(r["attention"][0].startswith("switched to 4 layers: 2 layers left 1 connection(s) unrouted"))
            with open(os.path.join(rdir, "build.json"), "w") as f:
                json.dump({"layers": 2}, f)                  # kept 2 layers: no note
            self.assertFalse([a for a in report.collect(pdir, "b")["attention"] if a.startswith("switched")])


class BlockPlaceTests(unittest.TestCase):
    def test_a_block_entry_can_move_one_of_its_parts(self):
        from kipcb import blocks
        raw = {"name": "t", "blocks": [{"use": "usb_c_data", "place": {"U1": {"near": "J1.A6"}}}]}
        out, _ = blocks.expand(raw)
        u1 = [c for c in out["components"] if c["ref"] == "U1"][0]
        self.assertEqual(u1["place"], {"near": "J1.A6"})

    def test_an_unknown_part_is_an_error_that_lists_the_parts(self):
        from kipcb import blocks
        with self.assertRaises(blocks.BlockError) as e:
            blocks.expand({"name": "t", "blocks": [{"use": "usb_c_data", "place": {"Q9": {"near": "J1"}}}]})
        self.assertIn("J1", str(e.exception))


if __name__ == "__main__":
    unittest.main()


class EditTests(unittest.TestCase):
    """Board editing (edit.py): what a spec change keeps."""

    def _design(self, comps, board=None):
        d = Design(comps)
        d.raw = {"board": board if board is not None else {"spacing": "normal"}}
        return d

    def test_fingerprint_is_a_copy(self):
        from kipcb import edit
        d = self._design([Comp("R1", "Device:R", "1k", "R:0402", place={"near": "U1"})])
        fp = edit.fingerprint(d)
        d.raw["board"]["width"] = 50            # the run pins the size on the live dicts later
        d.components[0].d["place"]["near"] = "U2"
        self.assertNotIn("width", fp["board"]["board"])
        self.assertEqual(fp["parts"]["R1"]["place"], {"near": "U1"})

    def test_board_change_means_full_rebuild(self):
        from kipcb import edit
        with tempfile.TemporaryDirectory() as tmp:
            d = self._design([Comp("R1", "Device:R", "1k", "R:0402")])
            d.name = "b"
            open(os.path.join(tmp, "b.kicad_pcb"), "w").close()
            paths.save_json(os.path.join(paths.work(tmp), "edit_base.json"),
                            dict(edit.fingerprint(self._design([Comp("R1", "Device:R", "1k", "R:0402")],
                                                               {"spacing": "loose"})), size=[30, 20], layers=2))
            with mock.patch.object(edit.ui, "always"):
                self.assertIsNone(edit.plan(tmp, d))

    def test_no_base_means_first_build(self):
        from kipcb import edit
        with tempfile.TemporaryDirectory() as tmp:
            d = self._design([Comp("R1", "Device:R", "1k", "R:0402")])
            d.name = "b"
            self.assertIsNone(edit.plan(tmp, d))

    def test_summary(self):
        from kipcb import edit
        s = edit.summary({"kept_parts": 20, "placed": ["D9"], "removed": [], "kept_nets": 12,
                          "reroute": ["GND", "LED"], "tracks_kept": 280})
        self.assertIn("kept 20 part(s) in place", s)
        self.assertIn("placed D9", s)
        self.assertIn("2 net(s) to (re)connect: GND, LED", s)


class Pt(object):
    def __init__(self, x, y):
        self.x, self.y = x, y


MM = 1000000      # test geometry in mm, boards in nm


class Seg(object):
    def __init__(self, a, b, net="N"):
        self.a, self.b, self.net = Pt(a[0] * MM, a[1] * MM), Pt(b[0] * MM, b[1] * MM), net

    def GetClass(self):
        return "PCB_TRACK"

    def GetStart(self):
        return self.a

    def GetEnd(self):
        return self.b

    def GetNetname(self):
        return self.net


class Pad(object):
    def __init__(self, x, y, net="N"):
        self.p, self.net = Pt(x * MM, y * MM), net

    def GetNetname(self):
        return self.net

    def HitTest(self, p):
        return abs(p.x - self.p.x) <= MM and abs(p.y - self.p.y) <= MM


class TrimTests(unittest.TestCase):
    def test_trims_the_branch_to_a_removed_part(self):
        from kipcb import edit
        # pad A (0,0) -- (10,0) -- pad B (20,0), with a branch (10,0) -- (10,10) -- (10,20) to a removed part
        main = [Seg((0, 0), (10, 0)), Seg((10, 0), (20, 0))]
        branch = [Seg((10, 0), (10, 10)), Seg((10, 10), (10, 20))]
        kept = edit._trim(main + branch, [Pad(0, 0), Pad(20, 0)])
        self.assertEqual(kept, main)

    def test_keeps_a_t_junction(self):
        from kipcb import edit
        # a branch ending on the middle of another track, not on its end, is connected
        main = [Seg((0, 0), (20, 0))]
        branch = [Seg((10, 0), (10, 10))]
        self.assertEqual(edit._trim(main + branch, [Pad(0, 0), Pad(20, 0), Pad(10, 10)]), main + branch)

    def test_keeps_a_complete_route(self):
        from kipcb import edit
        segs = [Seg((0, 0), (5, 5)), Seg((5, 5), (20, 0))]
        self.assertEqual(edit._trim(segs, [Pad(0, 0), Pad(20, 0)]), segs)


class LockedSeg(Seg):
    def IsLocked(self):
        return True


class TrimAnchorTests(unittest.TestCase):
    def test_tracks_ending_on_fanout_stubs_stay(self):
        from kipcb import edit
        # pad (0,0) -- route -- (30,0), where a locked fan-out stub (30,0)-(31,0) leads to a fine-pitch pin
        route = [Seg((0, 0), (15, 0)), Seg((15, 0), (30, 0))]
        stub = [LockedSeg((30, 0), (31, 0))]
        self.assertEqual(edit._trim(route, [Pad(0, 0)], stub), route)
        self.assertEqual(edit._trim(route, [Pad(0, 0)]), [])      # without the stub it would all go
