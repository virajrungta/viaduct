"""Compare two .kicad_pcb files: copper kept, parts moved, values changed (run with KiCad's Python)."""
import sys, pcbnew
def sig(p):
    b = pcbnew.LoadBoard(p)
    t = sorted((x.GetClass(), x.GetNetname(), x.GetStart().x, x.GetStart().y, x.GetEnd().x, x.GetEnd().y, x.GetLayer()) for x in b.GetTracks())
    f = {fp.GetReference(): (fp.GetPosition().x, fp.GetPosition().y, fp.GetOrientationDegrees(), fp.GetValue()) for fp in b.GetFootprints()}
    locked = sum(1 for x in b.GetTracks() if x.IsLocked())
    return t, f, locked
a, fa, la = sig(sys.argv[1]); b, fb, lb = sig(sys.argv[2])
print("tracks+vias:", len(a), "->", len(b), "| identical:", a == b, "| shared:", len(set(a) & set(b)))
print("locked:", la, "->", lb)
print("moved parts:", [r for r in fb if r in fa and fa[r][:3] != fb[r][:3]], "| new:", [r for r in fb if r not in fa])
print("value changes:", {r: (fa[r][3], fb[r][3]) for r in fb if r in fa and fa[r][3] != fb[r][3]})
