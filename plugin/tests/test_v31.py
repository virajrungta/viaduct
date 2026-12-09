"""V3.1: the last unrouted connections are found from the copper and finished by rip-up and
reroute; `kipcb share` turns a finished board into a clip."""

import glob
import json
import os
import re
import tempfile
import unittest

from kipcb import share

try:
    import pcbnew as _pn
except ImportError:              # CI runs without KiCad: these need its Python module
    _pn = None


def _board():
    b = _pn.BOARD()
    for name in ("A", "B"):
        n = _pn.NETINFO_ITEM(b, name)
        b.Add(n)
    return b


def _track(b, net, x0, y0, x1, y1, layer=None):
    t = _pn.PCB_TRACK(b)
    t.SetStart(_pn.VECTOR2I(_pn.FromMM(x0), _pn.FromMM(y0)))
    t.SetEnd(_pn.VECTOR2I(_pn.FromMM(x1), _pn.FromMM(y1)))
    t.SetWidth(_pn.FromMM(0.2))
    t.SetLayer(_pn.F_Cu if layer is None else layer)
    t.SetNet(b.FindNet(net))
    b.Add(t)
    return t


def _via(b, net, x, y):
    v = _pn.PCB_VIA(b)
    v.SetPosition(_pn.VECTOR2I(_pn.FromMM(x), _pn.FromMM(y)))
    v.SetWidth(_pn.FromMM(0.6))
    v.SetDrill(_pn.FromMM(0.3))
    v.SetNet(b.FindNet(net))
    b.Add(v)
    return v


@unittest.skipUnless(_pn, "KiCad's pcbnew module not available")
class NetGapTests(unittest.TestCase):
    def setUp(self):
        from kipcb import route
        self.gaps = route.net_gaps

    def test_joined_tracks_have_no_gap(self):
        b = _board()
        _track(b, "A", 0, 0, 5, 0)
        _track(b, "A", 5, 0, 5, 5)
        self.assertEqual(self.gaps(b), [])

    def test_a_break_is_found_between_its_nearest_ends(self):
        b = _board()
        _track(b, "A", 0, 0, 5, 0)
        _track(b, "A", 8, 0, 12, 0)
        gaps = self.gaps(b)
        self.assertEqual(len(gaps), 1)
        name, a, c = gaps[0]
        self.assertEqual(name, "A")
        self.assertEqual(sorted([a[0], c[0]]), [_pn.FromMM(5), _pn.FromMM(8)])

    def test_tracks_on_different_layers_meet_only_through_a_via(self):
        b = _board()
        _track(b, "A", 0, 0, 5, 0)
        _track(b, "A", 5, 0, 5, 5, layer=_pn.B_Cu)
        self.assertEqual(len(self.gaps(b)), 1)
        _via(b, "A", 5, 0)
        self.assertEqual(self.gaps(b), [])

    def test_crossing_another_net_is_not_a_connection(self):
        b = _board()
        _track(b, "A", 0, 0, 5, 0)
        _track(b, "B", 5, 0, 10, 0)
        _track(b, "A", 10, 0, 15, 0)
        self.assertEqual([g[0] for g in self.gaps(b)], ["A"])

    def test_skipped_nets_are_left_out(self):
        b = _board()
        _track(b, "A", 0, 0, 5, 0)
        _track(b, "A", 8, 0, 12, 0)
        self.assertEqual(self.gaps(b, skip={"A"}), [])


class ShareNamingTests(unittest.TestCase):
    def test_block_prefixes_and_paths_come_off_net_names(self):
        blocks = share._block_prefixes()
        self.assertIn("rp2040_minimal", blocks)
        self.assertEqual(share.nice_net("/rp2040_minimal_QSPI_SD0", blocks), "QSPI_SD0")
        self.assertEqual(share.nice_net("/usb_c_data_CC1", blocks), "CC1")
        self.assertEqual(share.nice_net("SDA", blocks), "SDA")

    def test_titles_read_like_titles(self):
        self.assertEqual(share.nice_title("rp2040_logger"), "RP2040 logger")
        self.assertEqual(share.nice_title("esp32_car"), "ESP32 car")
        self.assertEqual(share.nice_title("usb_blinker"), "USB blinker")

    def test_signals_are_grouped_by_what_they_do(self):
        self.assertEqual(share.family("USB_DP"), "USB data")
        self.assertEqual(share.family("QSPI_SCLK"), "Flash memory")
        self.assertEqual(share.family("SCL"), "I2C sensors")
        self.assertEqual(share.family("XOUT"), "Crystal clock")
        self.assertIsNone(share.family("BTN"))

    def test_part_kinds(self):
        k = lambda ref, fp, v="": share._part_kind(ref, fp, v, 1, 1)
        self.assertEqual(k("U3", "ESP32-S3-WROOM-1"), "module")
        self.assertEqual(k("U1", "QFN-56-1EP_7x7mm_P0.4mm"), "chip")
        self.assertEqual(k("C4", "C_0402_1005Metric"), "cap")
        self.assertEqual(k("D1", "LED_0603_1608Metric", "green"), "led")
        self.assertEqual(k("J1", "USB_C_Receptacle_HRO_TYPE-C-31-M-12"), "usb")
        self.assertIsNone(k("H1", "MountingHole_2.2mm_M2"))


class ShareFlowTests(unittest.TestCase):
    def test_light_travels_out_from_the_connector(self):
        # J1 -- 10 mm -- branch point; one branch 5 mm on, one 20 mm on
        tracks = [{"a": [10, 0], "b": [0, 0]}, {"a": [10, 0], "b": [15, 0]}, {"a": [10, 0], "b": [10, 20]}]
        pads = [{"p": [0, 0], "ref": "J1"}, {"p": [15, 0], "ref": "U1"}]
        flow = share._flow_distances(tracks, pads)
        self.assertEqual(flow[0][:2], (0, 10))
        self.assertTrue(flow[0][2])                     # drawn from the connector end
        self.assertEqual(flow[1][:2], (10, 15))
        self.assertEqual(flow[2][:2], (10, 30))


@unittest.skipUnless(_pn, "KiCad's pcbnew module not available")
class ShareExportTests(unittest.TestCase):
    def test_a_routed_example_becomes_a_self_contained_page(self):
        here = os.path.dirname(os.path.abspath(__file__))
        pdir = os.path.join(here, "..", "examples", "usb_blinker")
        if not glob.glob(os.path.join(pdir, "*.kicad_pcb")):
            self.skipTest("example not built")
        data = share.export(pdir, "usb_blinker")
        self.assertTrue(data["nets"])
        self.assertTrue(all(n["g"] in ("power", "signal") for n in data["nets"]))
        self.assertEqual(data["nets"][0]["g"], "power")   # power lights up first
        with tempfile.TemporaryDirectory() as d:
            path = share.write(d, "usb_blinker", data, "square")
            page = open(path).read()
        self.assertNotIn("/*BOARD_DATA*/", page)
        self.assertNotRegex(page, r"<script[^>]+src=|https?://(?!viaduct)")   # nothing loaded from the web
        blob = re.search(r"const B = (\{.*?\});\n", page).group(1)
        self.assertEqual(json.loads(blob)["name"], "usb_blinker")
        self.assertIn('let FORMAT = "square"', page)


class FullSpeedUsbTests(unittest.TestCase):
    def test_high_speed_parts_are_told_apart_from_full_speed_ones(self):
        from kipcb import noise
        for hs in ("USB3320C-EZK", "FT232HL", "USB2514B", "CY7C68013A", "STM32H743VIT6", "TUSB320"):
            self.assertTrue(noise.USB_HS_PART.search(hs), hs)
        for fs in ("RP2040", "ESP32-S3-WROOM-1", "STM32F103C8T6", "CH340C", "ATmega32U4-AU", "CP2102N"):
            self.assertFalse(noise.USB_HS_PART.search(fs), fs)


if __name__ == "__main__":
    unittest.main()
