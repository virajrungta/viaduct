"""Build the Claude-directory edition of Viaduct (the repo's lite/ folder) from plugin/.

Claude's plugin directory only lists plugins from non-Verified organizations when they
contain no code: Markdown, text, JSON, YAML and images only, no hooks, no bin/. Its review
also refuses plugins that have Claude install software. So the directory edition ships just
the skills, the reviewer agent and their references, and never installs anything: people
install the kipcb engine themselves, once, with the commands in lite/README.md.

    python3 tools/build_lite.py            # from plugin/: writes ../lite
    python3 tools/build_lite.py OUT_DIR    # anywhere else (used by the tests)
"""
import json
import os
import shutil
import sys

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(PLUGIN)
ALLOWED = (".md", ".json", ".png")
MAX_BYTES = 256 * 1024

ENGINE = """## The kipcb engine

This plugin uses `kipcb`, Viaduct's open-source KiCad engine, which the user installs
themselves. Below, `kipcb` means `"$HOME/.viaduct/kipcb/plugin/bin/kipcb"`; always call it
by that full path. Before the first kipcb command in a session, run `kipcb --version`.

- **If it isn't there**, tell the user Viaduct needs its engine, and that the steps are
  under "Install the engine" in the plugin's README:
  https://github.com/virajrungta/viaduct/tree/main/lite#install-the-engine
  Don't download or install it, KiCad, Java or the autorouter for them. Until it's
  installed, help with what doesn't need it: requirements, part choices, circuit questions.
- **If its version isn't {v}**, say once that the README has the matching version, and carry on.
- `kipcb doctor` says whether KiCad 9, Java 21+ and the autorouter are ready. Tell the user
  plainly what's missing and leave installing it to them. The same goes for any other
  program or package that kipcb's output or guides suggest.
"""

SAVE = """
The user's defaults (manufacturer, build method, layer count, learning) are in
`kipcb settings`: JLCPCB, assembled by the manufacturer, auto layers and learning on
until the user changes them. When the user asks for different defaults, save them,
e.g. `kipcb settings --save --fab PCBWay --build "Hand soldering" --layers 4 --learning false`.
"""

ON_PATH = "`kipcb` is on PATH (fallback `${CLAUDE_PLUGIN_ROOT}/bin/kipcb`)."


def _sub(text, old, new, where):
    if old not in text:
        sys.exit("build_lite: %s no longer contains %r; update tools/build_lite.py" % (where, old[:60]))
    return text.replace(old, new)


SHA = {"value": None}


def engine_sha(v, required):
    """The engine archive's SHA-256 from ../engine.sha256 (written by scripts/release.sh)."""
    try:
        sha, name = open(os.path.join(REPO, "engine.sha256")).read().split()
    except (OSError, ValueError):
        sha = name = None
    if name == "viaduct-engine-v%s.tar.gz" % v:
        return sha
    if required:
        sys.exit("build_lite: engine.sha256 doesn't match V%s; scripts/release.sh writes it" % v)
    return "0" * 64


def _engine(v, save):
    return ENGINE.format(v=v) + (SAVE if save else "")


def skill(name, text, v):
    where = "skills/%s/SKILL.md" % name
    if name == "design":
        text = _sub(text, "`kipcb` (on PATH; fallback\n`${CLAUDE_PLUGIN_ROOT}/bin/kipcb`) turns",
                    "`kipcb` (see *The kipcb engine* below) turns", where)
        text = _sub(text, "\n## Work efficiently", "\n" + _engine(v, True) + "\n## Work efficiently", where)
        text = _sub(text, "- The session-start hook already checked the toolchain; run `kipcb doctor`\n"
                          "  only if it reported something missing.",
                    "- `kipcb doctor` checks the toolchain; run it when a step fails.", where)
        text = _sub(text, "The user's defaults (manufacturer, build method, layers) are in the session\n"
                          "context and in `kipcb settings`",
                    "The user's defaults (manufacturer, build method, layers) are in\n"
                    "`kipcb settings` (see *The kipcb engine* above)",
                    where)
        text = _sub(text, " Claude Code's status bar shows the\nprogress live from then on.", "", where)
        text = _sub(text, "Each check re-reads the whole conversation, and the user already sees\n"
                          "live progress in the status bar.", "Each check re-reads the whole conversation.", where)
        text = _sub(text, "If Freerouting is missing, ask before\n  `kipcb setup-router` (~65 MB download).",
                    "If the autorouter is\n  missing, the user installs it with the last command in the README's engine steps.", where)
        return text
    text = _sub(text, " " + ON_PATH if " " + ON_PATH in text else ON_PATH + "\n", "", where)
    # the engine section goes after the skill's first heading line
    head, sep, rest = text.partition("\n# ")
    title, nl, body = rest.partition("\n")
    return head + sep + title + nl + "\n" + _engine(v, name == "fab") + body


def reference(fn, text):
    """Reference guides: nothing that has Claude install a package."""
    if fn == "spec-format.md":
        a, b = text.find("2. Otherwise fetch the part from LCSC/EasyEDA"), text.find("   This creates `./lib/easyeda.kicad_sym`")
        if not 0 <= a < b:
            sys.exit("build_lite: spec-format.md's custom parts section changed; update tools/build_lite.py")
        text = (text[:a] + "2. Otherwise use a part library the user already has or exports themselves, for example\n"
                "   from EasyEDA or the part maker's website, saved as `./lib/easyeda.kicad_sym` and\n"
                "   `./lib/easyeda.pretty`. Add\n" + text[text.index('   `"libraries"', b):])
    return text


def agent(text):
    return _sub(text, "(`kipcb` is on PATH; if not, look for `bin/kipcb` in the plugin root.)",
                "(`kipcb` is `\"$HOME/.viaduct/kipcb/plugin/bin/kipcb\"`; if it's missing, say so\n"
                "   and review from the spec and datasheets alone.)", "agents/circuit-reviewer.md")


README = """# Viaduct PCB Design

Describe a circuit board in plain English and get a KiCad project you can manufacture.
Claude asks a few questions, picks real parts, draws the schematic, lays out and routes
the board, checks it, and exports the files a manufacturer needs.

## What you can ask for

- `/viaduct:design a USB-C powered ESP32-C3 board with a temperature sensor and an RGB status LED`
- `/viaduct:design a 48-key hot-swap keyboard, 4 rows by 12, with an ESP32-S3 and USB-C`
- `/viaduct:review path/to/my_board`: a prioritized list of problems in an existing KiCad project
- `/viaduct:inquiry what pull-ups do I need for I2C at 400 kHz?`
- `/viaduct:fab path/to/my_board`: Gerbers, parts list, pick-and-place file and an ordering checklist

Plain requests such as "design me a PCB for a plant sensor" work too.

## Install the engine

The plugin itself is only text: skills, one reviewer agent and reference guides. The work is
done on your computer by `kipcb`, Viaduct's open-source engine, which drives KiCad. Claude
doesn't install it for you, so set it up once:

1. Install [KiCad 9](https://www.kicad.org/download/) and Java 21 or newer
   ([Temurin](https://adoptium.net/) works). On Windows, also install
   [Git for Windows](https://git-scm.com/downloads/win).
2. Open Terminal (on Windows, Git Bash) and paste this. It downloads release V{v} from
   [Viaduct's GitHub page](https://github.com/virajrungta/viaduct/releases/tag/v{v}), about
   3 MB, and unpacks it into `~/.viaduct/kipcb` only if its SHA-256 checksum matches:

   ```bash
   mkdir -p ~/.viaduct && cd ~/.viaduct &&
   curl -fsSLO https://github.com/virajrungta/viaduct/releases/download/v{v}/viaduct-engine-v{v}.tar.gz &&
   [ "$( (sha256sum viaduct-engine-v{v}.tar.gz 2>/dev/null || shasum -a 256 viaduct-engine-v{v}.tar.gz) | cut -d' ' -f1)" = "{sha}" ] &&
   rm -rf kipcb && mkdir kipcb && tar -xzf viaduct-engine-v{v}.tar.gz -C kipcb --strip-components=1 &&
   rm viaduct-engine-v{v}.tar.gz && echo "Viaduct's engine is installed"
   ```

3. Install the autorouter, [Freerouting](https://github.com/freerouting/freerouting)
   (about 65 MB, from its official GitHub releases):

   ```bash
   ~/.viaduct/kipcb/plugin/bin/kipcb setup-router
   ```

You also need a Claude app that can run commands on your computer, such as Claude Code.
To update the engine later, run the steps from this page again. To remove it, delete
`~/.viaduct`.

## What it does on your computer

- Writes your boards in the folder you're working in, and its settings, caches and layout
  notes in `~/.local/share/kipcb` and `~/.cache/kipcb` (on Windows, `%LOCALAPPDATA%\\kipcb`).
  The layout notes record which placement and routing choices worked; say "turn learning
  off" to stop them.
- The plugin doesn't install software or change Claude's settings.

## What goes online

- **Part lookups**: part numbers and search terms go to JLCPCB's and EasyEDA's parts
  services for stock, prices and footprints.
- **Datasheets and web pages** that Claude opens when a part needs checking.

Viaduct has no server, accounts or usage tracking, and never uploads your designs.
[Privacy policy](https://viaduct-pcb.github.io/privacy.html).

## Limits

Check every board before you order it. Autorouted boards work but aren't optimal. Switching
regulators, radio and high-speed signals need a human review, and Viaduct doesn't support
BGA chips, DDR, HDMI, mains voltage or more than 6 layers. It never places an order for you.

## Help

- [Getting started](https://viaduct-pcb.github.io/docs/getting-started.html) and
  [troubleshooting](https://viaduct-pcb.github.io/docs/troubleshooting.html)
- Questions, bugs and security concerns: [open an issue](https://github.com/virajrungta/viaduct/issues)

Viaduct is free, open source (MIT) and independent: it isn't made by Anthropic or KiCad.
"""


def build(out, version=None):
    manifest = json.load(open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")))
    v = version or manifest["version"]
    SHA["value"] = engine_sha(v, required=version is None)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, ".claude-plugin"))

    manifest["version"] = v
    manifest.pop("userConfig", None)     # the directory can't check option values used in skills
    manifest["description"] += " Needs KiCad 9, Java and Viaduct's free engine, which you install from the README."
    with open(os.path.join(out, ".claude-plugin", "plugin.json"), "w") as f:
        f.write(json.dumps(manifest, indent=2) + "\n")
    shutil.copy(os.path.join(PLUGIN, ".claude-plugin", "icon.png"), os.path.join(out, ".claude-plugin"))

    for root, _dirs, files in os.walk(os.path.join(PLUGIN, "skills")):
        for fn in files:
            if not fn.endswith(".md"):
                continue
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, PLUGIN)
            text = open(src, encoding="utf-8").read()
            if fn == "SKILL.md":
                text = skill(os.path.basename(root), text, v)
            else:
                text = reference(fn, text)
            dest = os.path.join(out, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    os.makedirs(os.path.join(out, "agents"))
    for fn in os.listdir(os.path.join(PLUGIN, "agents")):
        text = open(os.path.join(PLUGIN, "agents", fn), encoding="utf-8").read()
        if fn == "circuit-reviewer.md":
            text = agent(text)
        with open(os.path.join(out, "agents", fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    with open(os.path.join(out, "README.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(README.format(v=v, sha=SHA["value"]))
    if os.path.exists(os.path.join(REPO, "LICENSE")):
        shutil.copy(os.path.join(REPO, "LICENSE"), out)
    problems = check(out)
    if problems:
        sys.exit("build_lite: " + "; ".join(problems))
    return out


def check(out):
    """What Claude's plugin directory would refuse from a non-Verified organization."""
    problems = []
    for root, dirs, files in os.walk(out):
        for d in dirs:
            if d in ("bin", "hooks"):
                problems.append("%s/ folder" % os.path.relpath(os.path.join(root, d), out))
        for fn in files:
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, out)
            data = open(p, "rb").read()
            if not (fn.endswith(ALLOWED) or fn == "LICENSE"):
                problems.append("%s: file type not allowed" % rel)
            if not fn.endswith(".png"):
                if len(data) > MAX_BYTES:
                    problems.append("%s: over 256 KiB" % rel)
                if data.startswith(b"#!") or b"\0" in data:
                    problems.append("%s: starts with #! or has NUL bytes" % rel)
                try:
                    data.decode("utf-8")
                except UnicodeDecodeError:
                    problems.append("%s: not UTF-8" % rel)
    # the directory's review refuses plugins that have Claude install software
    for folder in ("skills", "agents"):
        for root, _dirs, files in os.walk(os.path.join(out, folder)):
            for fn in files:
                text = open(os.path.join(root, fn), encoding="utf-8", errors="replace").read()
                for word in ("curl ", "tar -x", "pip install", "npm install", "brew install",
                             "winget install", "setup-router", "releases/download"):
                    if word in text:
                        problems.append("%s: has Claude install something (%s)" % (fn, word.strip()))
    # the README is the public listing, and people get only this folder: no links out of it
    path = os.path.join(out, "README.md")
    if not os.path.exists(path):
        problems.append("README.md is missing")
    elif "](../" in open(path, encoding="utf-8").read():
        problems.append("README.md links outside the plugin folder")
    manifest = json.load(open(os.path.join(out, ".claude-plugin", "plugin.json")))
    if "hooks" in manifest or "mcpServers" in manifest:
        problems.append("plugin.json declares hooks or servers")
    return problems


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].startswith("-"):
        sys.exit("usage: build_lite.py [output folder]")
    print("built", build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "lite")))
