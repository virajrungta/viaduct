"""Build the kipcb engine archive that the directory edition's README (lite/README.md) links to.

    python3 tools/engine_tarball.py VERSION OUT.tar.gz     # prints the archive's SHA-256

The archive holds plugin/ (and the LICENSE) under viaduct-VERSION/: every file git
tracks or would track (ignored files such as generated example projects, caches and
plugin/data/knowledge.json are left out). It is reproducible: entries are sorted, and
times, owners and modes are fixed, so the same tree always gives the same checksum.
scripts/release.sh builds it before committing, writes the checksum to ../engine.sha256
(which tools/build_lite.py puts into lite/README.md's install steps), and uploads this exact
file to the GitHub release.
"""
import gzip
import hashlib
import io
import os
import subprocess
import sys
import tarfile

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(PLUGIN)
MTIME = 315532800  # 1980-01-01, a fixed time for every entry


def files():
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                          "--", "plugin", "LICENSE"], cwd=REPO, check=True, capture_output=True).stdout
    names = sorted({n for n in out.decode().split("\0") if n})
    return [n for n in names if os.path.isfile(os.path.join(REPO, n))]


def build(version, out):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in files():
            path = os.path.join(REPO, name)
            info = tarfile.TarInfo("viaduct-%s/%s" % (version, name))
            data = open(path, "rb").read()
            info.size = len(data)
            info.mtime = MTIME
            info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    with open(out, "wb") as f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as gz:
            gz.write(raw.getvalue())
    return hashlib.sha256(open(out, "rb").read()).hexdigest()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: tools/engine_tarball.py VERSION OUT.tar.gz")
    print(build(sys.argv[1], sys.argv[2]))
