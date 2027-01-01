# `kipcb` command reference

`kipcb` is on your PATH whenever the plugin is enabled (it lives in `bin/`).
It runs under KiCad's bundled Python so it can use `pcbnew`. Claude runs
these commands for you, but they also work on their own.

## Setup

| Command | What it does |
|---|---|
| `kipcb doctor` | Checks KiCad, `pcbnew`, Java and Freerouting, plus the knowledge base and learning status |
| `kipcb setup-router [--version X]` | Downloads Freerouting into kipcb's cache folder (picks the newest version your Java can run) |

## Parts

| Command | What it does |
|---|---|
| `kipcb sym-search <words>` | Searches symbol libraries; shows pin count and default footprint |
| `kipcb sym-info Lib:Name` | Lists every pin (number, name, electrical type, unit) |
| `kipcb fp-search <words>` | Searches footprint libraries |
| `kipcb fp-info Lib:Name` | Shows a footprint's pads and courtyard size |
| `kipcb sym-search "a \| b \| c"` | Several searches in one call (8 results for one query, 5 each for several) |
| `kipcb sym-info A B C` | Compact pins of several symbols in one call (`-v` adds the datasheet URL) |
| `kipcb guide [topic]` | Prints one section of the design references (USB-C, LDO, decoupling, placement hints…); no topic lists them |
| `kipcb fmt spec.json` | Rewrites a spec in the compact one-line-per-part layout |
| `kipcb brief "<features>"` | Everything to start a spec in one call: the template and its checklist, the matching blocks with their ports, parts, what still needs a look-up, and a starter spec (`kipcb brief "4x12 keyboard, ESP32-S3, USB-C data"`) |
| `kipcb blocks [names or words]` | Prebuilt circuit blocks (43). Block names show ports, optional ports, parameters and parts; other words filter the list (`kipcb blocks i2c`) |
| `kipcb parts [query]` | Prebuilt part names for `"part": "…"` (symbol, footprint, JLCPCB part number), plus parts remembered from your boards |
| `kipcb lcsc C25804 …` | Live JLCPCB data for part numbers: part, package, basic/extended, stock, price |
| `kipcb lcsc -s "SHT31 \| 10uF 0805" [--basic]` | Searches JLCPCB's parts library, in-stock and basic parts first |
| `kipcb ref <part>` | Shows how open-source designs wire a part (uses the knowledge base shipped with the plugin) |

## Design

| Command | What it does |
|---|---|
| `kipcb pins spec.json [--c / --qmk / --lock]` | The GPIO map Viaduct picked from the layout for nets in `"assign"`: a table, a C header, QMK's matrix settings, or a lock to paste into the spec |
| `kipcb templates` | The board templates (18 types: keyboard, dev board, adapter, charger, HAT, motherboard...) and form factors |
| `kipcb template <id>` | What a template sets (size, layers, net classes, layout strategy, Viaduct DRC emphasis), its checklist and common mistakes, and what real boards of that type look like |
| `kipcb template suggest spec.json` | Which template fits a spec, and why |
| `kipcb new <template> <name> [-o file]` | Writes a starter spec from a template |
| `kipcb run spec.json [--no-fab] [--force]` | **The whole pipeline**: check → JLCPCB part numbers → build → preflight (applying placement fixes it can) → route → manufacturing files → report, with one progress line per step. An unchanged spec returns the last report instantly. After a routed run, a changed spec is an **edit**: unchanged parts keep their place and routing, and only what changed is placed and routed (`--force` rebuilds everything) |
| `kipcb run spec.json --until build\|preflight\|route` / `--resume` | The same pipeline in stages: stop after a stage, then continue where it left off. Each stage ends with a `checkpoint:` line; Claude ticks its progress checklist between stages |
| `kipcb progress` | The current design's progress checklist (the same one shown in Claude Code after each step) |
| `kipcb estimate spec.json [--no-fab]` | Approximate time for each step of `kipcb run` on this design, with the reason when a step is long (e.g. fine-pitch chips); learns from your own run times |
| `kipcb preflight spec.json` | Checks in under a second whether a built board can route cleanly: pad reach at each pin pitch, one netclass per net, manufacturer limits, copper near the edge, overlaps, decoupling and crystal placement, escape room around fine-pitch chips, routing density. `run` stops before routing if any of these fail |
| `kipcb check spec.json` | Validates the spec: symbols, footprints, pins, nets, unused pins, logic levels, and the power budget / regulator heat |
| `kipcb build spec.json [-o DIR] [--no-render]` | Generates the schematic and placed board, runs ERC, the placement DRC and placement noise checks, and renders previews |
| `kipcb route <project> [--attempts N] [--timeout S] [--no-pour]` | Autoroutes, pours ground, adds stitching vias, then runs DRC and noise checks |
| `kipcb fab <project> [--fab jlcpcb\|generic] [--force]` | Exports Gerbers and drill zip, BOM, CPL and a STEP 3D model (for enclosure design). Refuses while DRC has errors |
| `kipcb cost <project>` | Rough JLCPCB cost for 5, 10 and 100 boards: bare boards, Economic PCBA assembly and parts (live prices), with the priciest parts and extended-part fees. Estimates; the live quote is the real price |

`<project>` can be the project folder, the `.kicad_pro` / `.kicad_pcb`, or the spec `.json`.

## Checks and inspection

| Command | What it does |
|---|---|
| `kipcb erc <project>` | Schematic electrical rules check |
| `kipcb drc <project>` | Board design rules check, including schematic parity |
| `kipcb noise <project> [-q]` | Noise / signal-integrity checks (`-q` shows problems only) |
| `kipcb inspect <project or .kicad_sch> [--schematic-only\|--board-only] [--json]` | Compares a KiCad project, hand-drawn or generated, with real open-source designs. **Schematic**: each chip's pins against how real designs wire them (decoupling caps and pull-ups most designs have, pins left open that designs connect, unusual values); WARN needs strong agreement across 8+ designs, weaker hints are notes. **Board**: how full it is against the most similar routed boards, the layout score, and how close crystals, ESD arrays, inductors and bootstrap capacitors sit. Two-sided boards are compared per side |
| `kipcb netlist <project>` | Components and nets with pin functions, for review |
| `kipcb render <project> [--what build\|review\|full]` | Previews into `previews/`: `review.png` (board, top), `schematic.png/.pdf`; `full` adds `bottom.png` and `board.pdf` |
| `kipcb share <project> [--format vertical\|square\|wide] [--no-open]` | Writes `share/<name>-share.html` and opens it: the board in 3D with its connections lighting up one by one (power first), with buttons to record a 12 s clip (MP4 where the browser supports it, else WebM) and save a PNG. One self-contained page: no downloads, nothing uploaded |
| `kipcb report <project>` | Prints the summary (status, project location, board, checks, files, what to check); also in `reports/REPORT.md` |

## Learning

| Command | What it does |
|---|---|
| `kipcb settings` | Your defaults from the install dialog |
| `kipcb learn` | What has been learned: strategy success rates, hard footprints, sizing, and how many runs were ignored |
| `kipcb learn reset` | Forget all local experience |

## Output layout

```
my_board.json              design spec (source of truth)
my_board/
  my_board.kicad_pro/.kicad_sch/.kicad_pcb    the KiCad project
  fab/        <name>-gerbers.zip, <name>-bom.csv, <name>-cpl.csv, <name>.step, gerbers/
  previews/   review.png, schematic.png/.pdf, bottom.png, board.pdf
  reports/    REPORT.md, erc/drc/noise/placement/build/route/fab/cost .json
  .kipcb/     router working files and logs (safe to delete)
```

## Environment variables

| Variable | Purpose |
|---|---|
| `KIPCB_PYTHON` | Python with `pcbnew` (if KiCad isn't in the default location) |
| `KIPCB_KICAD_CLI` | Path to `kicad-cli` |
| `KIPCB_FREEROUTING_JAR` | Use a specific Freerouting jar |
| `KIPCB_KNOWLEDGE` | Path to a `knowledge.json` (default: `knowledge.json` in the data folder if you built one, else the copy shipped in the plugin's `data/knowledge/`) |
| `KIPCB_EXPERIENCE` | Path to the experience log |
| `KIPCB_LEARN=0` | Disable learning |
| `KIPCB_CACHE` | Library index and Freerouting cache (default `~/.cache/kipcb`; Windows `%LOCALAPPDATA%\kipcb\cache`) |
| `KIPCB_KICAD_ROOT` | Windows: KiCad's install folder, if not `C:\Program Files\KiCad\9.0` |
| `KIPCB_ATTEMPT_SECONDS` | Time cap for the first routing attempt, in seconds (default 20; later attempts get longer) |
| `KIPCB_ROUTE_PARALLEL` | Routing attempts to run at once (default 1: parallel Freerouting processes slow each other down) |
| `KIPCB_CLI_TIMEOUT` | Seconds before a `kicad-cli` call is abandoned (default 300) |
| `KIPCB_CLI_NO_MIRROR` | Windows: run `kicad-cli` on the project in place instead of on a temporary copy |
| `KIPCB_BROWSER` | Chromium-based browser used to render previews when no PDF rasterizer is available (default: Edge or Chrome) |
| `KIPCB_FORCE_SVG_RASTER` | Render previews through the browser even when a PDF rasterizer exists |
| `KIPCB_OFFLINE=1` | Skip the online JLCPCB stock check when exporting |
| `KIPCB_DEBUG=1` | Show the full Python traceback instead of a one-line error |
| `XDG_DATA_HOME` | Data folder base (default `~/.local/share`; Windows `%LOCALAPPDATA%`) for settings, learning and progress |
