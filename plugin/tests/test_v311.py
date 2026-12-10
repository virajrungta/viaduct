"""V3.1.1: a complete routing attempt counts as done only when it is DRC-clean; the DRC errors
that count are the ones the router's own copper causes."""

import os
import tempfile
import unittest

try:
    import pcbnew as _pn
except ImportError:              # CI runs without KiCad: these need its Python module
    _pn = None


def _cli():
    from kipcb import kienv
    try:
        return kienv.kicad_cli()
    except RuntimeError:
        return None


def _board():
    b = _pn.BOARD()
    b._nets = {}                              # hold the net objects, as pcbgen does
    for name in ("A", "B"):
        b._nets[name] = _pn.NETINFO_ITEM(b, name)
        b.Add(b._nets[name])
    r = _pn.PCB_SHAPE(b)                      # DRC checks nothing else without an outline
    r.SetShape(_pn.SHAPE_T_RECT)
    r.SetStart(_pn.VECTOR2I(_pn.FromMM(0), _pn.FromMM(0)))
    r.SetEnd(_pn.VECTOR2I(_pn.FromMM(50), _pn.FromMM(30)))
    r.SetLayer(_pn.Edge_Cuts)
    b.Add(r)
    return b


def _track(b, net, x0, y0, x1, y1, locked=False):
    t = _pn.PCB_TRACK(b)
    t.SetStart(_pn.VECTOR2I(_pn.FromMM(x0), _pn.FromMM(y0)))
    t.SetEnd(_pn.VECTOR2I(_pn.FromMM(x1), _pn.FromMM(y1)))
    t.SetWidth(_pn.FromMM(0.25))
    t.SetLayer(_pn.F_Cu)
    t.SetNet(b._nets[net])
    t.SetLocked(locked)
    b.Add(t)
    # each track starts on a pad of its net, as router copper does: saving runs connectivity,
    # which hands a track touching no pad the net of whatever copper it touches
    fp = _pn.FOOTPRINT(b)
    pad = _pn.PAD(fp)
    pad.SetNumber("1")
    pad.SetShape(_pn.PAD_SHAPE_RECT)
    pad.SetAttribute(_pn.PAD_ATTRIB_SMD)
    pad.SetLayerSet(pad.SMDMask())
    pad.SetSize(_pn.VECTOR2I(_pn.FromMM(0.6), _pn.FromMM(0.6)))
    pad.SetPosition(t.GetStart())
    pad.SetNet(b._nets[net])
    fp.Add(pad)
    b.Add(fp)
    return t


def _violation(severity, *tracks, kind="clearance"):
    return {"type": kind, "severity": severity, "description": kind,
            "items": [{"description": "Track [%s] on F.Cu, length 5.0 mm" % t.GetNetname(),
                       "pos": {"x": 10.0 + i, "y": 20.0}, "uuid": t.m_Uuid.AsString()}
                      for i, t in enumerate(tracks)]}


@unittest.skipUnless(_pn, "KiCad's pcbnew module not available")
class RoutingErrorTests(unittest.TestCase):
    def setUp(self):
        from kipcb import route
        self.errors = route.routing_errors

    def test_an_error_on_router_copper_counts(self):
        b = _board()
        a, s = _track(b, "A", 0, 0, 5, 0), _track(b, "B", 0, 1, 5, 1)
        errs = self.errors(b, {"violations": [_violation("error", a, s)]})
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0]["type"], "clearance")
        self.assertEqual(errs[0]["nets"], ["A", "B"])
        self.assertEqual(errs[0]["pos"], [(10.0, 20.0), (11.0, 20.0)])

    def test_warnings_dont_count(self):
        b = _board()
        a = _track(b, "A", 0, 0, 5, 0)
        self.assertEqual(self.errors(b, {"violations": [_violation("warning", a, kind="track_dangling")]}), [])

    def test_errors_only_on_locked_fanout_stubs_dont_count(self):
        # a stub every attempt starts from would otherwise throw out every attempt
        b = _board()
        stub = _track(b, "A", 0, 0, 1, 0, locked=True)
        self.assertEqual(self.errors(b, {"violations": [_violation("error", stub)]}), [])

    def test_an_empty_report_is_clean(self):
        self.assertEqual(self.errors(_board(), {}), [])


@unittest.skipUnless(_pn and _cli(), "needs KiCad's pcbnew module and kicad-cli")
class RoutingDrcTests(unittest.TestCase):
    def test_crossing_tracks_of_two_nets_are_caught_and_a_clean_board_passes(self):
        from kipcb import route
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "work")
            os.makedirs(out)
            b = _board()
            _track(b, "A", 10, 10, 20, 10)
            _track(b, "B", 30, 10, 40, 10)
            self.assertEqual(route.routing_drc(b, d, "t", out), [])
            bad = _track(b, "B", 15, 5, 15, 15)            # runs straight across net A
            errs = route.routing_drc(b, d, "t", out)
            self.assertTrue(errs, "a short between two nets must be a routing DRC error")
            self.assertTrue(all(set(e["nets"]) & {"A", "B"} for e in errs))
            route._delete(b, bad)
            self.assertEqual(route.routing_drc(b, d, "t", out), [])


if __name__ == "__main__":
    unittest.main()
