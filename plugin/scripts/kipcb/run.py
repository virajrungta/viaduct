"""kipcb run: spec -> checked, routed board and manufacturing files in one command.

Prints one progress line per step and then the final report, instead of the
full output of four separate commands. If the spec hasn't changed since the
last successful run, it skips straight to the report.
"""

import hashlib
import json
import math
import os
import time

from . import __version__, paths, report, ui


def _spec_hash(spec_path):
    with open(spec_path, "rb") as f:
        return hashlib.sha256(f.read() + __version__.encode()).hexdigest()[:16]


def _cache_file(pdir):
    return os.path.join(paths.work(pdir), "last_run.json")


def _stage_file(pdir):
    return os.path.join(paths.work(pdir), "stage.json")


STAGES = ("build", "preflight", "route", "fab")
STAGED = False           # True with --until / --resume: Claude reads the output between stages


def _erc_errors(pdir):
    erc = report._load(pdir, "erc.json") or {}
    return sum(1 for sh in erc.get("sheets", []) for v in sh.get("violations", []) if v.get("severity") == "error")


def _checkpoint(done, summary, d, nxt):
    """One line Claude can relay and tick in its checklist: what finished, what's next."""
    from . import estimate
    if not STAGED:
        return                        # an unattended run ends with one report (V3.4)
    line = "checkpoint: %s done -- %s" % (done, summary)
    if nxt:
        est, _, _ = estimate.estimate(d)
        lo, hi = est.get(nxt, (0, 0))
        line += "; next: %s %s" % ({"fab": "manufacturing files"}.get(nxt, nxt), estimate.span(lo, hi))
    ui.always(line)


def _snapshot(pdir):
    """Copy of the project folder, to put back if a rebuild turns out worse."""
    import shutil, tempfile
    tmp = tempfile.mkdtemp(prefix="kipcb_prev_")
    dst = os.path.join(tmp, "p")
    shutil.copytree(pdir, dst)
    return dst


def _restore(snap, pdir):
    import shutil
    shutil.rmtree(pdir, ignore_errors=True)
    shutil.copytree(snap, pdir)
    _drop(snap)


def _drop(snap):
    import shutil
    shutil.rmtree(os.path.dirname(snap), ignore_errors=True)


def _auto_fixes(pdir, d):
    """V3: the placement fixes preflight suggests as spec hints ('{"place": {"near": "J1"}} on U3'),
    as {ref: hint}, for parts the spec doesn't already place by hand (the user's hints win)."""
    import re
    items = (report._load(pdir, "preflight.json") or {}).get("items", [])
    by_ref = {c.ref: c for c in d.components}
    fixes = {}
    for it in items:
        if it.get("level") == "PASS" or not it.get("fix"):
            continue
        m = re.match(r'^\s*(\{.*\})\s+on\s+([A-Za-z]+[0-9]+)\b', it["fix"])
        if not m:
            continue
        try:
            hint = json.loads(m.group(1)).get("place")
        except ValueError:
            continue
        c = by_ref.get(m.group(2))
        if not isinstance(hint, dict) or c is None or c.d.get("place") or c.ref in fixes:
            continue
        fixes[c.ref] = hint
    return fixes


def _problems(pdir):
    items = (report._load(pdir, "preflight.json") or {}).get("items", [])
    return (sum(1 for i in items if i.get("level") == "FAIL"), sum(1 for i in items if i.get("level") == "WARN"))


def _try_fixes(spec_path, out, pdir, d):
    """Apply preflight's placement fixes, rebuild and re-check; keep the result only if it is
    better (fewer failures, then fewer warnings). Saves a Claude round trip of editing the spec
    and running again. Returns [(ref, hint)] applied, or []."""
    from . import build as buildmod, preflight
    fixes = _auto_fixes(pdir, d)
    if not fixes:
        return []
    before = _problems(pdir)
    snap = _snapshot(pdir)
    by_ref = {c.ref: c for c in d.components}
    old = {r: (by_ref[r].place, by_ref[r].d.get("place")) for r in fixes}
    for r, hint in fixes.items():
        by_ref[r].place = dict(hint)
        by_ref[r].d["place"] = dict(hint)
    ok = False
    try:
        if buildmod.build(spec_path, out, render=True, design=d) != 2:
            b = report._load(pdir, "build.json") or {}
            if not b.get("placement_failed"):
                preflight.run(pdir, d.name, d, quiet=True)
                after = _problems(pdir)
                ok = after < before
    except Exception:
        ok = False
    if ok:
        _drop(snap)
        paths.save_json(os.path.join(paths.reports(pdir), "autofix.json"),
                        {"applied": [{"ref": r, "place": h} for r, h in fixes.items()]})
        return sorted(fixes.items())
    for r, (place, raw) in old.items():
        by_ref[r].place = place
        if raw is None:
            by_ref[r].d.pop("place", None)
        else:
            by_ref[r].d["place"] = raw
    _restore(snap, pdir)
    return []


def _try_grow(spec_path, out, pdir, d, steps=2, factor=1.08):
    """V3: when preflight still fails on a crowded auto-sized board (a decoupling cap boxed out
    of its pin), rebuild it a step larger, keeping the spacing, and keep the first size that
    clears the failures. Returns (W, H) of the kept board, or None."""
    from . import build as buildmod, preflight
    b = report._load(pdir, "build.json") or {}
    W0, H0 = b.get("width"), b.get("height")
    if not (W0 and H0) or not _auto_sized(d):
        return None
    before = _problems(pdir)
    if not before[0]:
        return None
    snap = _snapshot(pdir)
    prev_wh = (d.board.get("width"), d.board.get("height"))
    W, H = W0, H0
    for _ in range(steps):
        W, H = math.ceil(W * factor), math.ceil(H * factor)
        d.board["width"], d.board["height"] = W, H
        try:
            if buildmod.build(spec_path, out, render=True, design=d) == 2:
                continue
            if (report._load(pdir, "build.json") or {}).get("placement_failed"):
                continue
            preflight.run(pdir, d.name, d, quiet=True)
        except Exception:
            continue
        if not _problems(pdir)[0]:
            _drop(snap)
            return (W, H)
    d.board["width"], d.board["height"] = prev_wh
    _restore(snap, pdir)
    return None


def _auto_sized(d):
    b = d.raw.get("board", {}) if isinstance(d.raw.get("board"), dict) else {}
    return not (b.get("width") and b.get("height")) and b.get("auto_shrink", True)


def run(spec_path, out=None, do_fab=True, force=False, passes=100, timeout=600, until=None, resume=False):
    """until: stop after that stage ("build", "preflight", "route"); resume: continue after the
    last finished stage of a staged run (so Claude can tick a checklist between stages)."""
    from .spec import Design, SpecError
    ui.QUIET = True
    timings = {}
    t0 = time.time()

    # 1. check
    try:
        d = Design(spec_path)
    except SpecError as e:
        ui.always("ERROR: %s" % e)
        return 1
    d.validate()
    timings["check"] = round(time.time() - t0)
    if d.errors:
        ui.always("check  %d error(s) in the spec; nothing was built:" % len(d.errors))
        for e in d.errors[:15]:
            ui.always("  - " + e)
        if len(d.errors) > 15:
            ui.always("  - ... %d more (kipcb check %s)" % (len(d.errors) - 15, spec_path))
        return 1
    pdir = os.path.abspath(out) if out else os.path.join(d.dir, d.name)
    os.makedirs(pdir, exist_ok=True)
    from . import edit as editmod
    fp0 = editmod.fingerprint(d)          # before automatic fixes add hints the spec doesn't have

    digest = _spec_hash(spec_path)
    try:
        with open(_cache_file(pdir)) as f:
            last = json.load(f)
    except (OSError, ValueError):
        last = {}
    start = 0
    if resume:
        try:
            with open(_stage_file(pdir)) as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = {}
        if st.get("hash") != digest or not os.path.exists(os.path.join(pdir, d.name + ".kicad_pcb")):
            ui.always("nothing to resume: the spec changed or no staged run exists; start with "
                      "`kipcb run %s --until preflight`" % spec_path)
            return 1
        start = STAGES.index(st["stage"]) + 1
        timings.update(st.get("timings", {}))
        if start >= len(STAGES):
            ui.always(report.text(report.write(pdir, d.name, timings)))
            return 0
    stop = STAGES.index(until) if until in STAGES else len(STAGES)
    global STAGED
    STAGED = bool(resume or until in STAGES)

    def staged(stage):
        """Save progress after a stage; True if the run should stop here."""
        with open(_stage_file(pdir), "w") as f:
            json.dump({"hash": digest, "stage": stage, "timings": timings}, f)
        return STAGES.index(stage) >= stop

    if (not resume and not force and last.get("hash") == digest and last.get("ready")
            and os.path.exists(os.path.join(pdir, d.name + ".kicad_pcb"))):
        ui.always("unchanged since the last successful run; nothing to redo (use --force to rebuild)\n")
        ui.always(report.text(report.write(pdir, d.name, last.get("timings"))))
        return 0
    from . import estimate, progress
    est, _, _f = estimate.estimate(d)
    est_txt = {k: "~" + estimate.fmt((v[0] + v[1]) / 2) for k, v in est.items()}

    def mark(stage_name, ok, note=""):
        try:
            progress.stage(pdir, d.name, stage_name, ok, timings.get(stage_name), note, est_txt)
            if STAGED:
                ui.always("progress: " + progress.render_line(progress.load(pdir)))
        except Exception:
            pass                      # the checklist is a nicety; never fail a run over it

    if not resume:
        ui.always("check  ok: %d parts, %d nets, %d warning(s)" % (len(d.components), len(d.nets), len(d.warnings)))
        lc = getattr(d, "layer_choice", None)
        if lc and lc["auto"]:
            ui.always("       layers %d (auto: %s)" % (lc["layers"], "; ".join(lc["reasons"])))
        for line in getattr(d, "block_summary", []):
            ui.always("       block " + line)
        for line in getattr(d, "support", []):
            ui.always("       support " + line)
        for line in estimate.lines(d, fab=do_fab):
            ui.always(line)

    # 1b. JLCPCB part numbers for parts that have none (cached; silent offline)
    if start <= STAGES.index("build") and do_fab:
        from . import autolcsc, learn
        if learn.settings().get("fab_house", "JLCPCB") == "JLCPCB":
            t = time.time()
            picked, left = autolcsc.fill(d)
            timings["parts"] = round(time.time() - t)
            paths.save_json(os.path.join(paths.reports(pdir), "lcsc_auto.json"),
                            {"picked": [{"ref": r, "lcsc": c, "part": s} for r, c, s in picked], "left": left})
            if picked:
                ui.always("parts  %d JLCPCB part number(s) picked (value + package matched)%s" % (
                    len(picked), "; %d left for you: %s" % (len(left), ", ".join(left[:6])) if left else ""))

    # 2a. edit: the spec changed since the last routed run, so keep what the change didn't touch
    editing = None
    if start == 0 and not force and last.get("hash") not in (None, digest):
        try:
            editing = editmod.start(spec_path, out, pdir, d)
        except Exception as e:                 # never let an edit attempt break a run
            ui.always("edit   couldn't reuse the last board (%s); rebuilding the whole board" % e)
            editing = None
        if editing:
            timings["build"] = editing["seconds"]
            ui.always("edit   " + editmod.summary(editing) + " (%ds)" % editing["seconds"])
            mark("build", True)
            mark("preflight", True)
            if staged("preflight"):
                return 0
    if force:
        editmod.forget(pdir)

    # 2. build: schematic + placed board
    if start <= STAGES.index("build") and not editing:
        from . import build as buildmod
        t = time.time()
        rc = buildmod.build(spec_path, out, render=True, design=d)
        timings["build"] = round(time.time() - t)
        b = report._load(pdir, "build.json") or {}
        if b.get("placement_failed") or rc == 2:
            mark("build", False, "parts didn't fit")
            ui.always("build  stopped: %s did not fit on the board" % ", ".join(b.get("placement_failed", [])))
            ui.always("\n" + report.text(report.write(pdir, d.name, timings)))
            return 1
        ui.always("build  %.0f x %.0f mm, %d layers (%ds)" % (b.get("width", 0), b.get("height", 0),
                                                             b.get("layers", 2), timings["build"]))
        _checkpoint("schematic + placement", "%d parts on a %.0f x %.0f mm board, ERC %s" % (
            len(d.components), b.get("width", 0), b.get("height", 0),
            "ok" if not _erc_errors(pdir) else "%d error(s)" % _erc_errors(pdir)), d, "preflight")
        mark("build", True)
        if staged("build"):
            return 0

    # 3. preflight: everything that would make routing fail, checked in seconds instead of minutes
    if start <= STAGES.index("preflight") and not editing:
        from . import preflight
        t = time.time()
        fails = preflight.run(pdir, d.name, d, quiet=True)
        applied = _try_fixes(spec_path, out, pdir, d)
        if applied:
            ui.always("fixes  applied %d placement fix(es) from the layout rules and rebuilt: %s" % (
                len(applied), "; ".join("%s %s" % (r, json.dumps(h)) for r, h in applied)))
            ui.always("       (to keep them for good, add these \"place\" hints to the spec)")
        if _problems(pdir)[0]:
            grown = _try_grow(spec_path, out, pdir, d)
            if grown:
                ui.always("fixes  the board was too crowded for every part to reach its pins; rebuilt at "
                          "%d x %d mm (same spacing) and preflight passes" % grown)
        # the report lists what is left, so only a run that stops here prints it in full
        fails = preflight.run(pdir, d.name, d, quiet=until != "preflight")
        timings["preflight"] = round(time.time() - t)
        if fails:
            mark("preflight", False, "%d problem(s) to fix" % fails)
            ui.always("preflight  %d problem(s); not routing until they're fixed" % fails)
            ui.always("\n" + report.text(report.write(pdir, d.name, timings)))
            return 1
        ui.always("preflight  ok (%ds)" % timings["preflight"])
        _checkpoint("preflight", "the board can route cleanly", d, "route")
        mark("preflight", True)
        if staged("preflight"):
            return 0

    # 4. route (+ DRC and noise checks)
    if start <= STAGES.index("route"):
        from . import route as routemod
        t = time.time()
        rc = routemod.route(pdir, d.name, passes=passes, timeout=timeout, keep=(editing["reroute"] + editing.get("crowd", [])) if editing else None,
                            accept=(editing or {}).get("unrouted_before", 0))
        timings["route"] = round(time.time() - t)
        rj = report._load(pdir, "route.json") or {}
        if rc in (2, 3) or not rj:
            ui.always("route  not done (see above)")
            ui.always("\n" + report.text(report.write(pdir, d.name, timings)))
            return 1
        vias = rj.get("vias", 0)
        ui.always("route  %s, %d via%s (%ds)" % ("complete" if not rj.get("unconnected") else
                                                "%d unconnected" % rj["unconnected"],
                                                vias, "" if vias == 1 else "s", timings["route"]))
        drc = report._load(pdir, "drc.json") or {}
        errs = sum(1 for v in drc.get("violations", []) if v.get("severity") == "error")
        _checkpoint("routing + DRC + noise checks", "%s, DRC %s" % (
            "all connections routed" if not rj.get("unconnected") else "%d connection(s) left" % rj["unconnected"],
            "clean" if not errs else "%d error(s)" % errs), d, "fab" if do_fab else None)
        # safety net for auto-sizing: a board shrunk too far is rebuilt a step larger and
        # routed again (the failure is in the experience log, so similar boards start larger)
        b = report._load(pdir, "build.json") or {}
        grown, auto, before = 0, _auto_sized(d), None
        while rj.get("unconnected") and auto and grown < 2 and not editing:
            if before is not None and rj["unconnected"] >= before:
                ui.always("route  a larger board didn't help (%d connection(s) left either way); stopping there"
                          % rj["unconnected"])
                break                   # not a size problem: don't spend another routing run on it
            before = rj["unconnected"]
            grown += 1
            W, H = math.ceil(b.get("width", 0) * 1.06), math.ceil(b.get("height", 0) * 1.06)
            ui.always("route  %d connection(s) left on %.0f x %.0f mm; rebuilding at %d x %d mm and routing again"
                      % (rj["unconnected"], b.get("width", 0), b.get("height", 0), W, H))
            # keep the board we have: a rebuild can place worse (preflight fails) or route
            # worse, and then the nearly-routed board is better than none
            prev, prev_wh = _snapshot(pdir), (d.board.get("width"), d.board.get("height"))
            d.board["width"], d.board["height"] = W, H
            from . import build as buildmod, preflight
            t = time.time()
            if buildmod.build(spec_path, out, render=True, design=d) == 2 or preflight.run(pdir, d.name, d, quiet=True):
                _restore(prev, pdir)
                d.board["width"], d.board["height"] = prev_wh
                ui.always("route  the %d x %d mm rebuild didn't pass preflight; keeping the %.0f x %.0f mm board "
                          "(%d connection(s) left)" % (W, H, b.get("width", 0), b.get("height", 0), before))
                break
            routemod.route(pdir, d.name, passes=passes, timeout=timeout)
            timings["route"] += round(time.time() - t)
            rj = report._load(pdir, "route.json") or {}
            ui.always("route  %s on %d x %d mm" % ("complete" if not rj.get("unconnected") else
                                                   "%d unconnected" % rj["unconnected"], W, H))
            if rj.get("unconnected", 0) > before:
                _restore(prev, pdir)
                d.board["width"], d.board["height"] = prev_wh
                rj = report._load(pdir, "route.json") or {}
                ui.always("route  keeping the smaller board (%d connection(s) left)" % before)
                break
            _drop(prev)
            b = report._load(pdir, "build.json") or {}
            drc = report._load(pdir, "drc.json") or {}
            errs = sum(1 for v in drc.get("violations", []) if v.get("severity") == "error")
        # V3: an auto 2-layer choice that leaves connections unrouted gets one try on 4 layers, at
        # the same size and spacing (inner GND and power planes free the outer layers for
        # signals). Kept only if it routes better; a layer count set in the spec is never changed.
        lc = getattr(d, "layer_choice", None) or {}
        if rj.get("unconnected") and lc.get("auto") and int(d.board.get("layers", 2)) == 2 and not editing:
            before = rj["unconnected"]
            b = report._load(pdir, "build.json") or {}
            ui.always("route  %d connection(s) left on 2 layers; trying 4 layers (inner ground and power "
                      "planes), same board size" % before)
            prev, prev_board = _snapshot(pdir), dict(d.board)
            d.board["layers"] = 4
            if b.get("width") and b.get("height"):
                d.board["width"], d.board["height"] = b["width"], b["height"]
            from . import build as buildmod, preflight
            t = time.time()
            ok = False
            try:
                if buildmod.build(spec_path, out, render=True, design=d) != 2 and not preflight.run(pdir, d.name, d, quiet=True):
                    routemod.route(pdir, d.name, passes=passes, timeout=timeout)
                    rj4 = report._load(pdir, "route.json") or {}
                    ok = bool(rj4) and rj4.get("unconnected", 0) < before
            except Exception:
                ok = False
            timings["route"] += round(time.time() - t)
            if ok:
                _drop(prev)
                rj = report._load(pdir, "route.json") or {}
                d.layer_choice = dict(lc, layers=4, reasons=list(lc.get("reasons", [])) +
                                      ["2 layers left %d connection(s) unrouted; 4 layers routed %s" % (
                                          before, "completely" if not rj.get("unconnected") else
                                          "all but %d" % rj["unconnected"])])
                ui.always("route  4 layers: %s (2 layers left %d)" % (
                    "complete" if not rj.get("unconnected") else "%d unconnected" % rj["unconnected"], before))
                paths.save_json(os.path.join(paths.reports(pdir), "layer_switch.json"),
                                {"from": 2, "to": 4, "unrouted_before": before, "unrouted_after": rj.get("unconnected", 0)})
            else:
                _restore(prev, pdir)
                d.board.clear()
                d.board.update(prev_board)
                rj = report._load(pdir, "route.json") or {}
                ui.always("route  4 layers didn't route it better; keeping the 2-layer board")
            drc = report._load(pdir, "drc.json") or {}
            errs = sum(1 for v in drc.get("violations", []) if v.get("severity") == "error")
        editmod.save(pdir, fp0)       # the next spec change can be an edit of this board
        left = rj.get("unconnected") or errs
        mark("route", not left, ("%d unrouted" % rj["unconnected"]) if rj.get("unconnected") else
             ("%d DRC error(s)" % errs if errs else ""))
        if staged("route"):
            return 0

    # 5. manufacturing files
    if do_fab:
        from . import fab as fabmod, learn
        t = time.time()
        fmt = "jlcpcb" if learn.settings().get("fab_house", "JLCPCB") == "JLCPCB" else "generic"
        frc = fabmod.export(pdir, d.name, fmt)
        timings["fab"] = round(time.time() - t)
        ui.always("fab    %s (%ds)" % ("exported" if frc == 0 else "skipped: fix the DRC problems first",
                                      timings["fab"]))
        if frc == 0:
            _checkpoint("manufacturing files", "Gerbers, BOM and pick-and-place in fab/", d, None)
        mark("fab", frc == 0, "" if frc == 0 else "blocked by DRC")
    staged("fab")

    # printable extras for people (bottom view, board PDF); Claude doesn't need to read them
    from . import render as rendermod
    rendermod.render(pdir, d.name, "full")

    r = report.write(pdir, d.name, timings)
    ready = not r["blockers"]
    if ready:
        try:
            progress.finish(pdir)
        except (OSError, ValueError):
            pass
    if ready:
        from . import blocks, learn
        if learn.enabled():
            blocks.remember(d)          # its parts become instant `part` names next time
    with open(_cache_file(pdir), "w") as f:
        json.dump({"hash": digest, "ready": ready, "timings": timings}, f)
    if timings.get("route") is not None:
        estimate.record(d, timings)       # future estimates use real timings of similar boards
    ui.always("\n" + report.text(r))
    return 0 if ready else 1
