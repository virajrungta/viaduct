#!/usr/bin/env bash
# Cut a release (from plugin/): scripts/release.sh 3.1 (a feature release) or
# scripts/release.sh 3.0.1 (a patch: a minor fix, released on its own right away)
#
#  1. moves the "Unreleased" notes in CHANGELOG.md under "V1.1 - <date>"
#  2. sets the version in .claude-plugin/plugin.json and scripts/kipcb/__init__.py
#  3. rebuilds ../lite (the Claude-directory edition) and runs the tests
#     (and `claude plugin validate` if the CLI is installed)
#  4. builds the engine archive the directory edition downloads, and pins its SHA-256 in lite/
#  5. commits "V1.1", tags v1.1, pushes, and publishes the release with that exact archive
set -euo pipefail

VERSION="${1:-}"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]; then
  echo "usage: scripts/release.sh <major.minor[.patch]>   e.g. 3.1, or 3.0.1 for a minor fix" >&2
  exit 2
fi
TAG="v$VERSION"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "tag $TAG already exists" >&2; exit 1
fi
if [[ "$(git rev-parse --abbrev-ref HEAD)" != "main" ]]; then
  echo "release from main" >&2; exit 1
fi

python3 - "$VERSION" <<'EOF'
import datetime, json, re, sys
v = sys.argv[1]
today = datetime.date.today().isoformat()

p = "CHANGELOG.md"
s = open(p).read()
m = re.search(r"## Unreleased\n(.*?)(?=\n## |\Z)", s, re.S)
notes = m.group(1).strip() if m else ""
if not notes or notes == "_Nothing yet._":
    sys.exit("CHANGELOG.md has no notes under '## Unreleased'; add what changed first")
s = s.replace(m.group(0), "## Unreleased\n\n_Nothing yet._\n\n## V%s - %s\n\n%s\n" % (v, today, notes), 1)
open(p, "w").write(s)

# one row per version in the README's Releases table and RELEASES.md: the notes' bold
# headline, else the first bullet's bold lead
head = re.search(r"^\*\*(.+?)\*\*", notes, re.M) or re.search(r"^- \*\*(.+?)\*\*", notes, re.M)
summary = head.group(1).strip().rstrip(":") if head else notes.splitlines()[0].lstrip("- ")
row = "| [V%s](https://github.com/virajrungta/viaduct/releases/tag/v%s) | %s | %s |" % (v, v, today, summary)
for p in ("../README.md", "RELEASES.md"):
    t = open(p).read()
    i = t.find("| Version | Date | What's new |\n|---|---|---|\n")
    if i < 0:
        sys.exit("%s has no Releases table" % p)
    j = i + len("| Version | Date | What's new |\n|---|---|---|\n")
    open(p, "w").write(t[:j] + row + "\n" + t[j:])

p = ".claude-plugin/plugin.json"
d = json.load(open(p)); d["version"] = v
open(p, "w").write(json.dumps(d, indent=2) + "\n")

p = "scripts/kipcb/__init__.py"
s = open(p).read()
open(p, "w").write(re.sub(r'__version__ = "[^"]*"', '__version__ = "%s"' % v, s))
EOF

# ship the knowledge base as small files (the plugin directory caps file size)
if [[ -f data/knowledge.json ]]; then
  PYTHONPATH=scripts python3 -m kipcb.knowledge shard data/knowledge.json data/knowledge
fi

# the engine archive the directory edition downloads: built here, before the commit, so
# lite/ can pin its SHA-256; this exact file is uploaded to the release below
mkdir -p ../dist
ENGINE="../dist/viaduct-engine-$TAG.tar.gz"
SHA="$(python3 tools/engine_tarball.py "$VERSION" "$ENGINE")"
echo "$SHA  viaduct-engine-$TAG.tar.gz" > ../engine.sha256

# the code-free edition listed in Claude's plugin directory (../lite), pinned to this version and checksum
python3 tools/build_lite.py

PYTHONPATH=scripts python3 -m unittest discover -s tests
# Each validation must pass, or the release stops here (before anything is committed or pushed).
# The one allowance: the full edition keeps its tools in bin/, which claude.ai's plugin directory
# refuses. That's expected (the directory gets ../lite, which must pass with no warnings at all).
validate() {   # validate <dir> [allowed warning text]
  local out
  if out="$(claude plugin validate --strict "$1" 2>&1)"; then return 0; fi
  if [[ -n "${2:-}" ]] && grep -q "Found 1 warning" <<<"$out" && grep -q "$2" <<<"$out" \
     && ! grep -qiE "Found [0-9]+ error" <<<"$out"; then
    echo "validate $1: passed (the one warning is the expected one: $2)"
    return 0
  fi
  echo "$out" >&2
  echo "release stopped: \`claude plugin validate --strict $1\` failed (nothing was committed)" >&2
  exit 1
}
if command -v claude >/dev/null; then
  validate ..
  validate . "files in its bin/ folder"
  validate ../lite
fi

NOTES="$(python3 - "$VERSION" <<'EOF'
import re, sys
s = open("CHANGELOG.md").read()
m = re.search(r"## V%s - [^\n]*\n(.*?)(?=\n## |\Z)" % re.escape(sys.argv[1]), s, re.S)
print(m.group(1).strip())
EOF
)"

git add -A
git commit -q -m "V$VERSION" -m "$NOTES"
git tag -a "$TAG" -m "V$VERSION" -m "$NOTES"
git push -q origin main
git push -q origin "$TAG"

# the release page, with the engine archive whose checksum lite/ pins
gh release create "$TAG" "$ENGINE" --title "V$VERSION" --notes "$NOTES" --verify-tag
tmp="$(mktemp -d)"
gh release download "$TAG" -p "viaduct-engine-$TAG.tar.gz" -D "$tmp"
GOT="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$tmp/viaduct-engine-$TAG.tar.gz")"
rm -rf "$tmp"
if [[ "$GOT" != "$SHA" ]]; then
  echo "the uploaded engine archive's checksum ($GOT) doesn't match lite/ ($SHA)" >&2; exit 1
fi
echo "released V$VERSION ($TAG); engine archive verified ($SHA)."
