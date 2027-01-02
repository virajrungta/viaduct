# Changelog

All notable changes to the PCB Design plugin. Feature releases are
`V<major>.<minor>` (V3.0, V3.1, …) and each carries something you'll notice;
minor fixes ship on their own as patch releases, `V<major>.<minor>.<patch>`
(V3.0.1, V3.0.2, …). Add notes under **Unreleased** as you work;
`scripts/release.sh <version>` moves them under the new version, tags the
release and publishes it on GitHub.

## Unreleased

_Nothing yet._

## V3.4.1 - 2027-01-02

**Viaduct 3.4.1: a directory edition that installs nothing, with a clearer listing**

- **The edition for Claude's plugin directory no longer has Claude download software.** You
  install Viaduct's engine yourself, once, with the checksum-verified steps in its README. Its
  skills only check that the engine is there and say what's missing. The build now refuses any
  install command in that edition's skills.
- That README now covers example requests, installation, what runs on your computer, what goes
  online, limits and where to get help.
- The plugin is now shown as "Viaduct PCB Design", with a description that says what it does.
  Its name, commands and install steps from GitHub haven't changed.

## V3.4 - 2026-12-31

**Viaduct 3.4: 60% fewer tokens per board, one-line keyboards, and pins chosen from the layout**

- **Fewer tokens.** Every call Claude makes re-reads the whole conversation, so the number of calls is what a
  design costs. V3.4 removes calls: nothing polls a running route any more, one look-up replaces
  several, the spec is written and run in one step, and the design skill is 40% shorter.
  Measured in real Claude Code sessions (`benchmarks/v34`), same request, every board ready to order:

  | | V3.3.1 | V3.4 |
  |---|---|---|
  | ESP32-C3 sensor board (2 sessions each) | 596k tokens, 10 calls, $0.49 | 239k tokens, 4-5 calls, $0.33 |
  | 48-key ESP32-S3 keyboard (1 session each) | 655k tokens, 11 calls, $0.55 | 210k tokens, 4 calls, $0.33 |

  Cost falls about a third, less than the tokens, because re-read context is billed at a lower rate.
- **`kipcb brief "4x12 keyboard, ESP32-S3, USB-C data"`**: everything needed to start, in one call: the
  template and its checklist, the matching verified blocks with their ports, the parts that still need a
  look-up, and a starter spec to fill in.
- **`"matrix": {"rows": 4, "cols": 12}`**: a whole key matrix from one line, with every switch, diode and net.
  Wide keys are given as widths (`"1.5 1*12 1.5"`). `"hotswap": true` uses Kailh sockets, with a footprint
  built into Viaduct (KiCad has none), and lists them on the bottom side for assembly. `"rgb": 8` adds
  WS2812B underglow with its capacitors and 5 V level shifter. A 48-key hot-swap keyboard with an ESP32-S3
  and underglow routed completely in 3 of 3 runs, about 30 seconds each.
- **Failures explained in the report.** Unconnected nets are named, with the part they pile up at, and DRC
  errors are grouped by kind, so nobody has to read `drc.json`. Repeated findings take one line.
- **Cut-off ground is joined up.** A piece of ground pour isolated between tracks gets its own via where one fits.
- **`"assign"`: Viaduct picks the GPIOs.** List the signals that can use any pin
  (`"assign": "ROW0-3 COL0-11"` on a microcontroller block) and the pins are chosen after the parts are
  placed, so tracks leave the chip on the side they are heading to and don't cross. Boot-strap, debug,
  flash and input-only pins are never picked on the built-in blocks. Only listed signals move; anything
  in `connect` stays where the spec put it. Works on any part with a top-level `"assign"`.
- **`kipcb pins`** prints the map for the firmware: a table, a C header (`--c`), QMK's matrix settings with
  the diode direction (`--qmk`), or a lock to paste into the spec so the pins never move (`--lock`). An edit
  keeps the pins in use, and a rebuild that moves one says which.
- **Routing no longer gives up too early.** It stopped when a second round of short attempts was no better
  than the first, just before the longer attempts that finish dense boards. A round of longer attempts now
  always runs first. A board that can't be finished takes a few minutes longer to say so, within the same
  10-minute limit on attempts.
- **Measured** (`benchmarks/v33`): a 48-key keyboard with a bare RP2040 always left 5 or more connections in
  V3.3. With `assign` it routed completely in 2 of 3 runs, and with the routing fix as well in 3 of 3
  (1.5 to 12 minutes, clean DRC). An ESP32-S3 robot car that finished in 3 of 6 recorded runs finished in
  3 of 3 with `assign`, each in under 5 minutes.
- `kipcb check` suggests `assign` when ten or more numbered signals sit on fixed GPIOs, and the keyboard
  starter uses it.

## V3.3.1 - 2026-12-21

Viaduct 3.3.1: a test fix. The Pi HAT template test checks where the header lands only when KiCad's
footprint libraries are installed, so the Linux CI check (which has no KiCad) passes again. No change to
how boards are built.

## V3.3 - 2026-12-21

**Viaduct 3.3: board templates, a starting basis for 18 kinds of board, learned from 1,700+ real ones**

- **Board templates**: `"template": "keyboard"` (or `mcu_devboard`, `wireless`, `adapter`, `charger`,
  `power_supply`, `battery_bms`, `motor_driver`, `led_array`, `sensor_breakout`, `hat_shield`,
  `motherboard`, `audio`, `synth_module`, `rf_radio`, `io_controller`, `usb_tool`) starts a board from
  what an experienced designer already knows about that type: size and layers, net classes, a layout
  strategy, which Viaduct DRC rules matter more or less, a review checklist and the common mistakes.
  The spec still wins on anything it sets. `kipcb templates` lists them, `kipcb template <id>` shows
  one with real-board numbers, `kipcb template suggest <spec>` picks one, `kipcb new <id> <name>`
  writes a starter spec, and `kipcb check` prints a `TEMPLATE:` line (or the template a spec looks like).
- **Layout strategies** that solve each type's layout problem instead of placing parts one by one:
  - **matrix** (keyboards, LED grids): every key on the 19.05 mm grid read from the ROW/COL nets (or
    `layout.rows` with 2u / 6.25u widths and row stagger), each diode in the same spot under its key, and
    a controller strip above the keys sized from the controller's parts. A block's BOOT/RESET buttons
    stay out of the grid.
  - **inline** (adapters, USB-C cables, USB tools): the two main connectors at opposite ends.
  - **power_flow** (chargers, supplies, BMS, motor drivers): input on one edge, output on the other,
    inductors kept from sensors.
  - **edge_io** (relay / I/O boards): field terminals in a row on one edge.
- **Form factors**: `"form": "rpi_hat"` (also `rpi_phat`, `arduino_shield`, `feather`, `pico`,
  `eurorack_4hp/8hp/12hp`, `credit_card`) sets the outline and holes, and puts a Pi's 40-pin header
  where the HAT spec has it, solved from the footprint's own pads: a pin header lands on top, a socket
  on the underside, pin 1 the right way round on both.
- **Checks tuned per type**: a template marks Viaduct DRC rules `strict` (a crystal far from a dev
  board's MCU blocks), `info` (matrix scan lines aren't noise-sensitive) or `calibrated` (a keyboard's
  bottom-layer routing is compared with real keyboards, not all boards).
- **Calibrated, never copied**: `tools/template_stats.py` sorts every board in the knowledge base into
  a template and records what real boards of each type look like (size, layers, track widths, vias,
  bottom-layer routing, decoupling distance). Only these statistics come from real boards.
- **Bigger knowledge base**: 399 routed boards from the PCBench research corpus join it (license-checked
  the same way as the rest; board-only records count toward layout statistics, not pin wiring):
  1,409 routed boards from 703 repositories, up from 1,017 from 425.
- **Routing that suits the type**: a keyboard or LED matrix routes with both layers free first
  (columns on one layer, rows on the other) instead of the usual keep-the-bottom-for-ground
  strategies, which can't cross a matrix. A template's net classes give way on nets that reach
  fine-pitch pins (a matrix line ending on the RP2040's 0.4 mm pins gets the fine-pitch class).
- **Measured on keyboards** (`benchmarks/v33`): a 3x4 RP2040 macropad without a template is auto-sized
  to 86 x 63 mm, where 12 key switches don't fit, and the build stops. With `"template": "keyboard"` it
  builds 82 x 102 mm on the key grid and routes completely with a clean DRC. A 48-key 4x12 board with an
  ESP32-S3 module routes completely in 32 s. With a bare RP2040 the same 48 keys leave 5-12 connections
  at the chip's 0.4 mm pins, so the template now steers big keyboards toward a module.
- New placement hint `{"region": [x0, y0, x1, y1]}` keeps a part inside an area (falls back to the
  whole board when it can't fit).

## V3.2 - 2026-12-19

**Viaduct 3.2: Viaduct DRC, a check for boards that work well, not just boards that can be made**

- **Viaduct DRC (protocol VDRC-1).** KiCad's DRC answers "can this be manufactured?". Viaduct DRC answers "will it work well?": power traces sized for their current, decoupling at the pin, crystals at their chip, an unbroken ground plane, noisy and sensitive traces kept apart, cable connectors at the board edge. It has 12 rules with stable ids (`VD-PWR-01` ... `VD-MEC-01`). Each finding is tagged with its rule, and the report gets one line: `Viaduct DRC (VDRC-1) 9/11 rules pass, 2 warn`. `kipcb vdrc <project>` checks a board, `kipcb vdrc --rules` lists every rule and the number it holds a board to, and the results are in `reports/viaduct_drc.json`. Later versions add rules under new ids and bump the protocol version, so a report always says what a board was held to. `kipcb noise` still works.
- **Thresholds calibrated on real boards.** The ground rules used to hold every board to fixed numbers (80% bottom pour, under 15 mm of bottom-layer signal) that most working boards miss: they flagged every benchmark board, including ones better than typical. Rules now come from the 710 routed 2-layer boards in the knowledge base. A board warns when it is worse than the median real board (67% bottom pour, 8.8 mm of bottom signal per cm²) and fails only when it is worse than 9 in 10 of them.
- **Power traces judged by what they carry.** The new power rule finds each rail's supply trunk, the copper between the parts that source and draw its current, and skips branches out to pull-ups, LEDs and caps. It checks the trunk against IPC-2221 for 1.5x the rail's estimated current and against a voltage drop of 2% of the rail, measured from the source to the farthest load. Rail currents come from `current_ma`, as in the power budget.
- **Power traces widened after routing.** Some routing attempts route power at signal width (0.25 mm) to finish a crowded board, and when one of those won, every power trace stayed thin. Routing now widens each power segment toward the Power class width wherever it keeps clearance, and checks the result with KiCad's DRC, putting back any segment that would cause an error. On a 50-part ESP32-S3 robot board routed that way, thin power segments went from 80 to 17 in under 2 s, and the worst-case drop on its 500 mA 3.3 V rail from 82 to 60 mV. KiCad DRC stays clean. When the winning attempt already has full-width power, nothing changes and no time is spent.
- **Crystals sit at their chip.** The placer kept a crystal as far from its own chip as from a stranger: the room it reserves for its load caps was counted against the chip it serves too, a 7 mm gap where decoupling caps get 1.8. Crystals and their load caps are also placed right after the decoupling caps, before resistors and pull-ups. The STM32 board's 8 MHz crystal moved from 14.6 mm to 8.5 mm from its chip, the RP2040 board's 12 MHz crystal from 11.6 mm to 8.5 mm. Its 60 x 44 mm outline and the SWD header don't leave room closer without squeezing parts, so that one still warns.
- **Connectors reach the board edge (new rule VD-MEC-01).** A USB, barrel-jack, SD-card, terminal-block or JST connector placed inside the board can't take a plug; Viaduct DRC now says so.
- **Fewer false alarms.** Full-Speed USB lines may have up to 4 vias, power rails aren't treated as sensitive analog nets, and values are judged as shown (a cap at "2.5 mm" no longer warns for missing "< 2.5 mm").
- All 7 benchmark boards still come out fully routed with no KiCad DRC errors. Routing times are the same as V3.1.3 within Freerouting's run-to-run spread.

## V3.1.3 - 2026-12-14

- **The router no longer sends usage data.** Freerouting, the autorouter Viaduct runs, reports anonymous usage and diagnostics to its developers by default. Viaduct now turns that off on every run, so routing a board sends nothing anywhere. Routing results are unchanged.

## V3.1.2 - 2026-12-10

- **Releases stop on a failed plugin check.** The release script ran `claude plugin validate` on the repo, the full plugin and the directory edition, but a failure didn't stop it, so a release could go out with a plugin that doesn't validate. Each check must now pass before anything is committed or pushed. The full plugin is allowed its one known warning (its tools live in `bin/`, which only matters for claude.ai's directory, where the lite edition is listed and passes with no warnings).

## V3.1.1 - 2026-12-10

**Viaduct 3.1.1: 62% fewer tokens per design than V3.1, and boards that come out DRC-clean**

![Tokens per design: V3.0.1 352k, V3.1 518k, V3.1.1 198k](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v311-tokens.png)

- **Fewer tokens per design: about 198k instead of 518k.** In real Claude Code sessions (Opus 5.5) designing the same ESP32-C3 board to manufacturing files, most of the tokens after the first build went on Claude shrinking the board it had just made: when asked for a board "as small as practical", it switched to compact spacing and rebuilt at smaller and smaller sizes, looking at the preview after each one. Auto-sizing already makes the board as small as it can while every part keeps its full spacing, so the design skill now takes the size the run picks and only mentions that a tighter board is possible. Each design now takes 5 tool calls instead of 12, costs $0.41 instead of $0.53, and finishes in about 45 s of session time instead of about 2 minutes, with parts keeping their spacing. Two sessions per version; the numbers are in `benchmarks/v31/token_results_v31.json`.
- **Finishing the last connections has one time budget.** On a hard board, finishing in place could run twice (once between routing rounds and again at the end), which is how one 50-part board took 7.5 minutes in the V3.1 benchmark. Both now share a single 3-minute budget (`KIPCB_RIPUP_SECONDS`). Across 3 runs of every benchmark board, every board came out fully routed with no DRC errors, the same as V3.1; total times are about the same, since most of the time on the hardest boards is the router's own attempts.
- **AMS1117 boards with an RP2040 pass preflight again.** On a 57 x 42 mm RP2040 logger the AMS1117 regulator went in after the LED and pull-ups, was squeezed into a corner and left its input capacitor 8.2 mm from VI. A chip that other parts are waiting to sit next to is now placed before loose parts. Two such chips no longer both add the extra room learned for their capacitors to the gap between them, which had put the RP2040 and the regulator 8.4 mm apart instead of 5.2 mm. A capacitor can also reach a pin at any of its pads (the SOT-223 tab is pin 2 too). The regulator now keeps its full spacing, its capacitors sit within 5 mm, and the board routes on 2 layers.
- **A fully routed board is also a DRC-clean one.** The autorouter now and then hands back a complete result that breaks clearance rules, and Viaduct used to accept it as finished, so the board stopped at the manufacturing export with DRC errors (seen once on the `c3_blocks` example). Each complete routing attempt is now checked with KiCad's DRC before it counts as done. If it has errors, routing carries on with the next attempt and keeps the best clean one; if no attempt comes back clean, Viaduct reroutes just the traces around each error, the way it finishes the last few connections. The check takes about a second and runs only on complete attempts. All 7 benchmark boards finish fully routed with no DRC errors.

## V3.1 - 2026-12-09

**Viaduct 3.1: boards finish routing themselves, and every board becomes a clip you can share**

![V3.0.1 vs V3.1: the two hardest benchmark boards came out fully routed in 3 of 3 runs instead of 2 of 3](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v31-routing.png)

![kipcb share: an RP2040 board in 3D with its reset and debug lines lit](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v31-share.png)

- **The last connections finish themselves.** When the autorouter gets a board within a few connections of done, Viaduct now finishes them the way a person would: it finds each gap from the copper, tears up the traces crowding it, and routes just that patch again with the rest of the board held in place, widening the patch until everything connects. A result is kept only if it leaves fewer gaps. If that doesn't close the board, routing carries on exactly as before, and the patch pass gets a second go at the end. On the two hardest benchmark boards (a 43-part RP2040 logger and a 50-part ESP32-S3 robot controller), V3.1 came out fully routed in all 6 runs; V3.0.1 left 3 connections to finish by hand in 2 of 6. All 7 benchmark boards have no DRC errors. Finishing in place can take a few minutes on the hardest boards, so they can take longer than a lucky V3.0.1 run (median 184 s instead of 130 s on the RP2040 logger, 245 s instead of 75 s on the robot board); smaller boards take the same time as before. The benchmark and its specs are in `benchmarks/v31/`.
- **Share your board: `kipcb share <project>`.** Opens your finished board in 3D with its connections lighting up one by one: power first, then each group of signals (USB data, flash, sensors, clock…), ending with the whole board glowing. Record clip saves a 12-second video for Reels, TikTok or Shorts (9:16), a feed post (1:1) or YouTube and X (16:9); Save image saves a PNG. It's one self-contained page: nothing is downloaded or uploaded. After a design, Claude offers it in one line.
- **No more USB length warnings that don't apply.** Every USB chip in the block library (RP2040, ESP32-C3/S3, STM32F103, CH340C…) runs USB at Full Speed (12 Mbit/s), where D+/D- lengths don't need matching, so the noise check now passes those pairs and says why. Boards with a High-Speed USB part (USB3300-family PHYs, FT232H, USB hubs…) still get the length and via checks.

## V3.0.1 - 2026-12-03

- **The Claude-directory edition verifies the engine it downloads.** The engine archive is now built by the release script, its SHA-256 is pinned in the directory edition's install steps, and the archive is unpacked only if the checksum matches, so what runs is exactly what was reviewed.
- **CI runs again.** GitHub's newest Ubuntu runner dropped Python 3.9 (the Python bundled with KiCad 9), so CI is pinned to Ubuntu 24.04.
- **RP2040 boards route again.** Any spec using the `rp2040_minimal` block stopped at preflight with its DVDD capacitor 9.9 mm from pin 23. Once Viaduct had learned to give 0402/0603 capacitors extra room (they often sit next to unrouted connections), that room was counted twice between a capacitor and its chip and between neighbouring capacitors, and the space kept around the chip for its capacitors didn't grow to match. Capacitors on a chip's own supply pins (like the RP2040's 1.1 V core) also lost their spots to the 3.3 V capacitors next to them. Now every RP2040 supply pin gets a capacitor within 4.5 mm, and a 60 x 44 mm RP2040 logger routes completely on 2 layers. Spacing between all other parts is unchanged.

## V3.0 - 2026-12-02

**Viaduct 3: 61% fewer tokens per board, edits in seconds, and boards that fix themselves**

![Tokens per design: V2.16 466k, V3.0 184k](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v3-tokens.png)

![Changing a finished board: a value change takes 6 s instead of an 11-minute rebuild](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v3-edits.png)

![Engine and board quality, V2.16 vs V3.0](https://raw.githubusercontent.com/virajrungta/viaduct/main/benchmarks/v3-vs-v216.png)

- **Edit a finished board instead of rebuilding it.** After a board is routed, change the spec and run `kipcb run` again: parts you didn't touch stay exactly where they are and keep their routing, new or changed parts are placed around them, and only their connections are routed. On a 42-part ESP32-S3 board that takes 11 minutes to build, a value change now takes 6 s (the copper doesn't change at all) and adding or removing an LED and its resistor takes 30 s; on a 20-part ESP32-C3 board, 5 to 9 s. Moving a part is the hard case: when the router can't finish around the kept copper, it rips up the nearby nets, and if that fails too it routes the whole board again with the same placement (3 min 50 s instead of 11 min on the big board). Changes to `board`, `rules`, `net_classes` or `rails` still rebuild everything, as does `--force`, and the run says why. Measured with `benchmarks/edit_seq.sh`.
- **JLCPCB part numbers are filled in for you.** Resistors, capacitors and inductors get an LCSC number when the value and package match a JLCPCB part exactly (basic parts first, capacitors rated 10 V or more); chips get one when the part number and package match exactly. Anything ambiguous is left for you and listed. The picks are in `reports/lcsc_auto.json`, and the report reminds you to check them in JLCPCB's BOM preview. Offline, nothing changes.
- **Placement fixes are applied automatically.** When preflight suggests a `place` hint for a part your spec doesn't place itself, `kipcb run` applies it, rebuilds, and keeps the result only if it's better. Hints a part already has are no longer suggested again; preflight says what would help instead.
- **Decoupling warnings name the exact pin and capacitor** (`{"place": {"near": "U3.1"}} on C4`) instead of a placeholder.
- **Crowded boards fix themselves.** When an auto-sized board is too tight for a part's decoupling capacitor to reach its pin, `kipcb run` rebuilds it a step larger, with the same spacing, and carries on, instead of stopping for a spec edit. A 42-part ESP32-S3 robot controller that stopped at preflight in V2.16 now goes straight through.
- **Boards that won't route on 2 layers try 4.** When layers are on auto and 2 layers leave connections unrouted, `kipcb run` rebuilds the board on 4 layers (inner ground and power planes), same size and spacing, routes it again and keeps it only if it routes better. The report says so, since 4-layer boards cost more. A layer count you set yourself is never changed.
- **Snappier files step:** manufacturing files export in parallel and reuse the DRC report routing just wrote; JLCPCB stock and price lookups run a few at a time and reuse the part search results.
- **No more false logic-level warnings** when a 3.3 V microcontroller drives a 5 V-supplied part's inputs (a motor driver on VM): that's one note to check the input threshold, and open-drain pins (whose level the pull-up sets) are left out. A warning still appears when the higher-voltage part drives the line.
- **Bigger knowledge base:** 1,136 open-source projects from 425 repositories, with 1,017 routed boards behind the placement, sizing and design-rule statistics.
- **You hear about new versions.** Once a day, in the background, Viaduct checks GitHub for a newer release and tells you at the start of a session, with the update command. It never delays the session and sends nothing (`VIADUCT_NO_UPDATE_CHECK=1` turns it off). The welcome message also shows how to turn on auto-update.
- **Live routing progress:** while the autorouter runs, the progress bar shows how much is routed (`▶ Routing ▰▰▰▰▰▰▰▱▱▱ 75% routed, 17 left · attempt 1 · 0:03`), live in the status bar and in `kipcb progress`.
- **61% fewer tokens per design.** In real Claude Code sessions designing the same ESP32-C3 board to manufacturing files, Claude now reads about 184k tokens instead of 466k, makes 5 tool calls instead of 13.5, and the session costs about 38% less. `/viaduct:design` runs the whole pipeline in one command, and Viaduct's output tells Claude what is blocking and what simply goes in the hand-off, so it no longer goes researching non-blocking warnings, re-checking automatic part numbers or polishing the layout after the preview. The measurements and the scripts that made them are in `benchmarks/`.
- **Move a part inside a block:** `"place": {"U1": {"near": "J1"}}` on a block entry replaces that part's placement hint.

## V2.16 - 2026-11-22

**A note on how to support Viaduct**

- The welcome message after installing mentions that a GitHub star helps other people find Viaduct. It's shown once, never again after that.

## V2.15 - 2026-11-22

**The directory edition downloads its engine from the release page**

- Each release now includes `viaduct-engine-vX.Y.tar.gz`, and the directory edition downloads that file instead of GitHub's source archive. Same contents, and a stable, versioned file to fetch.

## V2.14 - 2026-11-11

**Plugin directory fix**

- The directory edition (`lite/`) has no install-dialog options; its defaults live in `kipcb settings`, and Claude saves new ones when you ask.

## V2.13 - 2026-11-11

**Plugin directory fix**

- The repository download is now exactly the repository: no files are left out of it, as Claude's plugin directory requires.

## V2.12 - 2026-11-11

**A tidier repository, and an edition for Claude's plugin directory**

- The plugin now lives in `plugin/`, so the README shows near the top of the repository page. Installing and updating work as before (`viaduct@viaduct`).
- New `lite/` edition for Claude's plugin directory: the same skills and reviewer agent with no code. On first use it asks, then downloads the matching kipcb engine from this repository's release into `~/.viaduct/engine/`.
- `kipcb settings --save` updates your defaults (the directory edition uses it, since it has no startup script).

## V2.11 - 2026-11-08

**A clearer README, with the demo video**

- The README is reorganised: what it does, commands, a three-step install, an example, privacy, limits and docs. A thumbnail at the top opens the demo video.
- The startup script no longer reads `KIPCB_*` environment variables; `kipcb doctor` still honours custom install paths.
- The circuit-reviewer subagent lists its tools as a plain list, and a screenshot no longer carries an embedded colour profile.

## V2.10 - 2026-11-08

**New website address: [viaduct-pcb.github.io](https://viaduct-pcb.github.io/)**

- The plugin's homepage and the README now point to the new address. The old one redirects there.

## V2.9 - 2026-11-08

**Startup script the plugin directory can read**

- The startup script no longer builds commands from variables or writes script lines out of strings: it calls Python by name and copies a shipped launcher (`scripts/statusline-launcher.sh`) for the status bar. Same behaviour.
- The status line runs a small file (`scripts/statusline.py`) instead of inline Python.
- Removed embedded metadata text from a README image.

## V2.8 - 2026-11-07

**Ready for Claude's plugin directory**

- The knowledge base now ships as small files (`data/knowledge/`) instead of one 1 MB file, so every file fits the directory's size limits. Answers from `kipcb ref` and layout learning are unchanged.
- New "Network access" section in the README listing everything Viaduct fetches or sends, and what the startup script does.
- The startup script is rewritten so every command can be read on its own (same behaviour); the status bar setup moved into `scripts/statusline_setup.py`.

## V2.7 - 2026-11-06

**What a board will cost, a 3D model for its enclosure, and tighter decoupling around dense chips.**

### Update

```bash
claude plugin marketplace update viaduct
claude plugin update viaduct@viaduct
```

### What changed

- **Cost estimate.** `kipcb cost <project>` (and a one-line summary after
  the manufacturing files) estimates JLCPCB's price for 5, 10 and 100
  boards: bare boards, Economic PCBA assembly and parts at live prices. It
  names the priciest parts and the extended parts that add a loading fee,
  so you can swap them before ordering. `/viaduct:fab` reports it. The
  numbers are estimates without shipping; the live quote is the real price.
- **STEP 3D model.** The manufacturing files now include `<name>.step`, the
  assembled board for designing an enclosure in Fusion 360, Onshape,
  FreeCAD or SolidWorks.
- **Fix: decoupling caps on small local rails go first.** A capacitor from a
  chip's supply pin to ground now claims its spot right after the chip,
  however small the rail. The RP2040's core-voltage (DVDD) caps used to go
  after the crystal parts had taken the room and ended up 5-8 mm from their
  pins; now they sit at them, which also lets larger boards and 4-layer
  RP2040 boards pass preflight.
- **Fix:** spreading parts out on a roomy board no longer pushes one chip's
  decoupling caps apart.
- The website moved to
  [virajrungta.github.io/viaduct](https://virajrungta.github.io/viaduct/).

## V2.6 - 2026-11-05

**The plugin is now Viaduct.**

Same plugin, new name: commands are now `/viaduct:design`, `/viaduct:review`,
`/viaduct:inquiry` and `/viaduct:fab`, the repo is
[virajrungta/viaduct](https://github.com/virajrungta/viaduct), and there's a
website at [virajrungta.github.io/viaduct](https://virajrungta.github.io/viaduct/).

### Move to the new name

The plugin and marketplace were renamed, so `plugin update` can't carry an
existing install across. Remove the old one and install Viaduct (your settings
are asked again; your boards and learned data are kept):

```bash
claude plugin uninstall pcb@pcb-claude-plugin
claude plugin marketplace remove pcb-claude-plugin
claude plugin marketplace add virajrungta/viaduct
claude plugin install viaduct@viaduct
```

### What changed

- **New name and logo.** Commands, the reviewer agent
  (`viaduct:circuit-reviewer`), docs and messages all say Viaduct. The
  `kipcb` engine and your spec files are unchanged.
- **Website** with install steps, example boards and what's next.

## V2.5 - 2026-11-05

**4- and 6-layer boards, with the layer count chosen for you.**

V2.5 builds boards with more than 2 layers, with solid inner ground and
power planes, and can decide the layer count itself.

### Update

```bash
claude plugin marketplace update pcb-claude-plugin
claude plugin update pcb@pcb-claude-plugin
```

### What changed

- **Two modes for layers.** Pick 2, 4 or 6 yourself (in the spec or the
  plugin's default setting), or leave it on **Auto**, the new default. Auto
  chooses from the design's complexity and says why (`LAYERS:` in
  `kipcb check` and the run report). It picks 4 layers for BGAs, high-speed
  interfaces (Ethernet PHYs, DDR, HDMI, USB 3, MIPI) or when a clear majority
  of similar real routed boards use 4+ layers; otherwise 2, which is cheaper.
- **Real stackups.** On 4 layers, In1.Cu is a solid GND plane and In2.Cu a
  plane for the main supply rail; on 6, In1.Cu GND and In4.Cu power with two
  signal layers between. `board.planes` picks other nets, and `{}` keeps
  every inner layer for signals. kipcb places the via from each SMD pad to
  its plane itself, since the autorouter doesn't.
- **Auto stays conservative for fine-pitch chips.** Boards with 0.4 mm QFNs
  like the RP2040 currently route more completely on 2 layers, so auto
  keeps them there; you can still ask for 4.
- **Fix: auto-shrink no longer pushes decoupling caps away from their
  pins.** A smaller board is only accepted if every cap stays as close to its
  pin as it was at the starting size (the RP2040 board is back to 62 x 45 mm,
  preflight clean).
- **Fix: the autorouter no longer steals focus** from your browser or editor
  on macOS while it runs.
- **Fix: the unrouted-board safety net stops early** when a larger board
  doesn't route better, and keeps the nearly-routed board when a larger
  rebuild places or routes worse, instead of ending with nothing routed.

## V2.4 - 2026-10-09

**Check a schematic you already have against real designs.**

V2.4 compares your KiCad schematic, before there's any board, with how real
open-source designs wire the same chips, pin by pin.

### Update

```bash
claude plugin marketplace update pcb-claude-plugin
claude plugin update pcb@pcb-claude-plugin
```

### What changed

- **`kipcb inspect` reads schematics.** For every chip the knowledge base
  knows (parts seen in 3+ open-source designs), each pin is compared with
  what real designs do there: a decoupling capacitor or pull-up most designs
  have and yours doesn't, a pin left unconnected that designs connect, and
  values far from the usual one. Works on a schematic alone or a full
  project; `--schematic-only` / `--board-only` pick one.
- **`/pcb:inquiry` and `/pcb:review` use it**: share a `.kicad_sch` (no board
  needed) and the feedback includes the comparison. From a schematic,
  `/pcb:design` can build the board.
- Warnings only for strong agreement: 75% of 8+ real designs, and only for
  capacitors and pull-up/pull-down resistors. Topology choices (series
  resistors, diodes, ferrites) and weaker patterns are notes. On 40 working
  open-source schematics it raised no warnings; on our example with the
  regulator's input capacitor removed, it flagged exactly that.
- The knowledge base now also records each pin's wiring regardless of value
  ("a capacitor to GND in 15 of 17 designs"), since real designs agree on
  whether a part is there far more than on its value, and rebuilds are
  ordered consistently.

## V2.3 - 2026-10-05

**Ask questions and get feedback on any design: `/pcb:inquiry`.**

V2.3 adds a command for everything that isn't designing a new board: ask about
circuits, parts, layout, manufacturing or what the plugin can do, or share a
design for quick feedback.

### Update

```bash
claude plugin marketplace update pcb-claude-plugin
claude plugin update pcb@pcb-claude-plugin
```

### What changed

- **`/pcb:inquiry`**: two modes in one command.
  - Questions get a direct answer first, grounded in the plugin's design
    guides and in how real open-source designs wire the same parts, with
    values, the reason and the source.
  - Feedback works on a KiCad project, a design spec, a schematic or board
    image or PDF, or a Gerber zip: a short verdict, then must-fix /
    should-fix / nice-to-have items with the concrete fix, and what looks good.
- **`kipcb inspect`**: compares any KiCad board, including hand-drawn ones,
  with real routed open-source boards: how full it is against the most similar
  ones, the layout score, and how close crystals, ESD arrays, inductors and
  bootstrap capacitors sit compared with real designs. Two-sided boards are
  compared per side.
- The ESP32-C3 examples now use an MCP6002 op-amp instead of an LM358, which
  can't reach the upper part of the ADC range on 3.3 V (found by
  `/pcb:inquiry` on our own example). The MCP6002 is in the parts catalog
  with its JLCPCB number.
- Time estimates before a run no longer get stuck high after one unusually
  slow run (e.g. the computer sleeping mid-build): they use recent runs and
  ignore outliers.

## V2.2 - 2026-10-03

**Board sizing learned from real routed boards.**

V2.2 sizes boards from what similar real boards look like, finds the smallest
board that keeps every part at full spacing, and rebuilds a step larger by
itself if a board doesn't route.

### Update

```bash
claude plugin marketplace update pcb-claude-plugin
claude plugin update pcb@pcb-claude-plugin
```

### What changed

- Auto-sizing and preflight now compare your design with the most similar of
  about 500 fully routed open-source boards (same layer count, similar pads,
  parts, connections and fine-pitch share). A board isn't shrunk tighter than
  most of them, and preflight warns when parts cover more of the board than
  90% of them. Before, a single density figure per layer count was used, which
  was about 1.8x off for a typical board; the new measure is about 1.35x off.
- Your own boards' placement quality (fill, crowding, R/C orientation, layout
  score) is now recorded with their routing results, so learning sees both.
- Auto-shrink finds the smallest board where every part keeps its full
  spacing (a search between the estimate and the floor) instead of stepping
  down until the first squeeze, and no longer stops early on a fixed
  "routing room" rule. Spacing is never reduced to make a board smaller.
- Safety net: if an auto-sized board doesn't route completely, `kipcb run`
  rebuilds it about 6% larger and routes again (up to twice). The failure is
  remembered, so similar boards start larger next time. Your spec is not
  changed.
- The plugin always uses the newest knowledge base: a fresh one from
  pcb-knowledge is picked up immediately, and a plugin update is never
  shadowed by an older local copy.

## V2.1 - 2026-10-02

**Better placement, faster builds and a much larger knowledge base.**

V2.1 makes the boards the plugin lays out look more like ones an experienced
designer would place: parts that must sit together (decoupling capacitors,
ESD protection, crystals, regulator parts) end up where application notes and
hundreds of real routed boards say they belong, and anything that doesn't is
flagged before routing with the rule, its source and the fix. Builds are also
several times faster.

### Update

```bash
claude plugin marketplace update pcb-claude-plugin
claude plugin update pcb@pcb-claude-plugin
```

Nothing changes in how you use it, on macOS or Windows. Existing design specs
build as before.

### Placement

- Layout rules from manufacturer application notes now run on every placed
  board before routing: USB ESD protection at the connector, crystal load
  capacitors, the buck input loop, bootstrap and feedback parts, temperature
  sensors away from heat, RF modules at the edge, stray support parts and
  mounting-hole clearance. Each finding names its source and the fix.
- New layout score in the report: how typical your layout is of real routed
  boards (crowding, R/C orientation, connectors at the edge, decoupling
  distance). It is informational; the rules above are the hard checks.
- Temperature sensors automatically keep their distance from regulators,
  inductors and MCUs, and crystals from switching inductors.
- `away_from` takes per-part distances: `{"away_from": {"L1": 15, "U5": 10}}`.
- A `near` hint on a part now aims at the pins the two parts share, so ESD
  arrays and similar parts sit at the right pins.
- Decoupling capacitors with their own bulk capacitor no longer get pushed
  out of the slot beside their pin.
- Switching-regulator inductors are placed before other helpers.
- Resistors and capacitors are turned to one orientation where it costs
  nothing.
- When the board auto-shrinks, the final layout is polished on the fine grid
  instead of falling back to the coarse trial layout.

### Speed

- Builds are about 3-5x faster (placement does far less repeated geometry
  work): the ESP32-C3 examples build in 6-8 s instead of about 30 s.
- Experience, block and part files are read once per run.

### Knowledge

- The knowledge base now covers 666 open-source projects from 264
  repositories (587 routed boards), including about 120 curated designs from
  established open-hardware makers.
- Placement statistics from those boards (fill, crowding, orientation,
  connector and decoupling distances) drive the layout score, and layout
  warnings say how close real designs put the same parts (crystals, ESD
  arrays, inductors, bootstrap capacitors).

### Reliability

- Settings, specs and caches are written atomically, so an interrupted run
  can't leave a half-written file.
- Clearer error messages; `KIPCB_DEBUG=1` shows the full traceback.
- Router download has a timeout and cleans up after a failed download.
- Ground stitching vias keep real clearance from other nets' tracks (one could
  land too close to a diagonal track and fail DRC).
- All environment variables are documented in docs/cli.md.

## V2.0 - 2026-10-02

**The PCB Design plugin now runs on Windows.** Describe a board in Claude Code
on Windows 10/11 and get the same result as on a Mac: a checked KiCad 9
project, a routed board and manufacturing files ready to order. It's the same
plugin and the same commands on both; only the one-time install of KiCad and
Java differs.

### Install on Windows

In PowerShell:

```powershell
winget install Git.Git
winget install KiCad.KiCad
winget install EclipseAdoptium.Temurin.21.JDK
```

Then, as on macOS:

```bash
claude plugin marketplace add virajrungta/viaduct
claude plugin install pcb@pcb-claude-plugin
```

Already using the plugin on macOS? Update as usual
(`claude plugin marketplace update pcb-claude-plugin`, then
`claude plugin update pcb@pcb-claude-plugin`); nothing changes for you.

### What's new

- **Windows 10/11 support.** kipcb finds KiCad 9 automatically (in
  `C:\Program Files\KiCad\9.x` or a per-user install) and runs on the Python
  that ships with KiCad, so there's no separate Python to install. Claude Code
  on Windows runs the plugin through Git Bash, which it already requires.
- **Previews on every platform.** Schematic previews no longer depend on
  macOS's `sips`. On Windows they're rendered from KiCad's SVG export by
  Microsoft Edge, which ships with Windows (headless; Chrome works too).
- **Windows-native locations.** Settings, learning and caches live in
  `%LOCALAPPDATA%\kipcb`, and install hints, the "open in KiCad" command
  (`start "" board.kicad_pro`) and the docs match the platform. The README
  has a side-by-side macOS / Windows setup and a "where files live" table.
- **Sturdier on any machine.**
  - Unicode output works in Windows consoles.
  - Scripts are pinned to LF line endings, so a Windows checkout can't break
    them.
  - When KiCad's Python can't be found, kipcb now says what it tried and why it
    failed.
- **Better placement on a fresh install.**
  - Chips with capacitors or resistors pinned to their pins now keep other
    parts at a distance, so those helpers fit right at the pin. Before, a new
    user (no learning history yet) could get a regulator pressed against the
    USB connector with its input capacitor 7 mm away, and preflight then
    stopped the run.
  - kipcb also sets up KiCad's global library tables if KiCad was never
    opened, and retries or times out kicad-cli calls that crash or hang.
- **Tested on Windows on every change.** A GitHub Actions job installs KiCad 9
  and Java on Windows, runs the test suite and designs the example boards end
  to end, requiring each to come out ready to order.

### Notes

- **Requirements:** KiCad 9, Java 21+, and on Windows Git for Windows. KiCad 10
  isn't supported yet.
- **Fine-pitch chips:** the RP2040 and STM32 blocks stay marked *advanced* on
  2 layers, on every platform.

## V1.11 - 2026-10-01

- **Status bar progress is built in**: a new install option, *Show design
  progress in the status bar* (on by default), makes the plugin set up Claude
  Code's status bar by itself at session start. There's nothing to run. It never
  replaces a status line you already have, and turning the option off removes
  it again. The "ask once" step in the design flow is gone.

## V1.10 - 2026-10-01

- **Readable progress**: Claude now reports progress in its own messages after
  each step (**PCB progress** ■■■■■□□□□ 5/9 · ▶ Routing (~1 min)). This
  replaces the dim "PostToolUse:Bash says" notice, which is how Claude Code
  shows any plugin hook message and couldn't be styled. The design commands
  print a ready-made `progress:` line for Claude to relay.
- **Status bar, one click**: the first time you design a board, Claude offers to
  pin live progress in Claude Code's status bar. `kipcb progress
  --install-statusline` sets it up and only touches `~/.claude/settings.json`
  if no status line is configured. It keeps a backup.

## V1.9 - 2026-10-01

- **Cleaner progress display**: the progress line is now a short bar,
  `PCB · board  ■■■■■□□□□ 5/9  ▶ Routing ~1 min` (or `✘ Preflight: 2 problems
  to fix`), shown only when progress changes instead of after every command.
- **Status bar option**: the same bar can live in Claude Code's status line
  and update in place. Add
  `"statusLine": {"type": "command", "command": "~/.local/share/kipcb/statusline.sh"}`
  to `~/.claude/settings.json`. It's empty when no design is in progress.
  `kipcb progress --statusline` prints it.

## V1.8 - 2026-10-01

- **Progress checklist from the start**: it now appears as soon as you've
  answered the requirements questions (`kipcb progress --start <name>`), not
  only once the design file exists, and fills in the step times when the
  estimate is ready.

## V1.7 - 2026-10-01

- **Progress checklist that actually shows up**: V1.6 asked Claude to use
  Claude Code's task-list tool, which many Claude Code versions don't have, so
  no checklist appeared. Now the plugin shows it itself after every
  `kipcb estimate` / `kipcb run` step, and it ticks forward as the design
  progresses:
  `PCB progress · board  ✔ Requirements  ✔ Components  ✔ Schematic  ✔ Placement 3s  ▶ Preflight ~1s  ☐ Routing ~6s  ☐ DRC  ☐ Files  ☐ Hand-off`.
  A failed step shows ✘ with the reason. It's drawn by a plugin hook from the
  pipeline's own progress file, so it can't be skipped and costs no tokens.
  `kipcb progress` prints the full checklist.
- The design skill starts the checklist right after the requirements
  questions, before any design work.

## V1.6 - 2026-10-01

- **Progress checklist**: after the requirements questions, Claude shows a
  checklist in Claude Code's task list and ticks it off as the work happens:
  Requirements → Components & circuit → Schematic → Placement → Preflight
  checks → Routing → DRC & noise checks → Manufacturing files → Review &
  hand-off. Long steps show their expected time and the reason. Backed by
  `kipcb run --until build|preflight|route` and `--resume`; each stage ends
  with a `checkpoint:` line.
- **Routing is several times faster on normal boards**: the ESP32-C3
  examples' route step (routing, pour, DRC, previews) takes 7-30 s instead of
  32-99 s, and the whole pipeline about 40 s. Two Freerouting processes running at once were slowing each
  other down and leaving connections unrouted. Attempts now run one at a time,
  each capped at 20 s, stop at the first complete route, and give up early
  when a round brings no improvement.
- **Fan-out for fine-pitch chips**: before routing, kipcb bridges neighbouring
  same-net pins and adds a locked escape stub from every used pin, so the
  router doesn't have to thread between 0.4 mm-pitch pads. The RP2040 test
  board now gets within about 9 connections on 2 layers (from 15-26). It stays
  marked advanced.
- **Better use of the board**:
  - Parts spread over spare room instead of packing into one corner. Parts
    that must sit at a pin (decoupling, crystal caps) stay close.
  - Auto-size no longer shrinks a board denser than most real boards that
    routed at that layer count.
  - Preflight warns when one area is crowded while the rest of the board is
    empty.
- **Learning fixes**: failures from before V1.6 no longer make boards bigger
  or add footprint margins. They were caused by bugs that are now fixed, and
  had been inflating board sizes.
- Fixed: a completion pass that ran out of time crashed the route step
  instead of keeping the best result.

## V1.5 - 2026-10-01

- **Preflight before routing**: a new step between build and route
  (`kipcb preflight`, automatic in `kipcb run`) checks in under a second
  whether the placed board can route cleanly:
  - every pad is reachable at its net's track width given the pin pitch;
  - each net has exactly one netclass;
  - track, clearance, via, drill and edge sizes are within the manufacturer's
    standard limits;
  - no pads too near the edge, no overlapping parts, no parts off the board;
  - decoupling and crystal parts are close to their pins;
  - fine-pitch chips have room to fan their tracks out;
  - routing density compared with real routed boards and your own history.

  Failures stop the run before the slow routing step and print the fix.
- **Fine-pitch chips route**: nets on 0.4-0.5 mm pitch parts (RP2040's
  QFN-56, STM32's LQFP-48, ...) automatically get the track width and
  clearance real boards use at that pitch (0.2 / 0.15 mm at 0.4 mm). Before,
  0.25 mm tracks physically couldn't reach those pins. Fine-pitch chips also
  get extra room around them for escape routing.
- **Fixes**:
  - A net could end up in two netclasses, which KiCad merged with the wrong
    width.
  - Rebuilds kept the previous build's netclass assignments.
  - The autorouter didn't respect the copper-to-edge clearance.
  - Board-wide minimum clearance and track width could be stricter than a
    netclass, which turned that class's legitimate tracks into DRC errors.
  - Stale routing and manufacturing results survived a rebuild.
- **Much bigger parts catalog**:
  - JLCPCB part numbers for 265 resistor and capacitor values (0402-1206,
    from JLCPCB's basic library, no extra assembly fee). Capacitors use the
    highest voltage rating stocked, and `kipcb check` warns when a capacitor
    sits on a rail too close to its rating.
  - About 50 new named parts with verified part numbers: transistors and
    MOSFETs, diodes, TVS, polyfuse, regulators, crystals, ferrite beads,
    inductor, op-amps, logic, interface chips, sensors, MCUs, microSD socket,
    relay, barrel jack, buzzer.
  - LED colours pick the part (`"part": "LED0805", "value": "green"`).
- **28 new blocks (43 total)**:
  - MCUs and USB: `rp2040_minimal`, `stm32f103c8_core`, `esp32_wroom32e`,
    `ch340c_usb_uart`, `esp_autoprogram`.
  - Power: `buck_ap63203_3v3`, `ldo_ams1117_5v0`, `ldo_xc6206_3v3`,
    `lipo_charger_tp4056`, `input_protection_5v`, `reverse_polarity_pfet`,
    `dc_jack_input`.
  - Drivers: `drv8833_motor`, `relay_5v`, `buzzer_driver`.
  - Sensors and peripherals: `bme280_i2c`, `sht31_i2c`, `mpu6050_i2c`,
    `ina219_current`, `ads1115_adc`, `ds3231_rtc`, `micro_sd_spi`.
  - Buses and headers: `rs485_transceiver`, `can_sn65hvd230`,
    `level_shifter_bss138`, `swd_header`, `uart_header`, `oled_i2c_header`.
  - Values come from datasheets and real open-source boards.
  - `rp2040_minimal` and `stm32f103c8_core` are marked advanced: on 2 layers
    autorouting may leave a few connections near the chip (4 layers or a quick
    hand-route finishes them). Automatic fan-out for such chips is planned.
- **Block options**: `"omit": ["R1"]` drops a part from a block. Bus ports
  (USB, SWD, reset) join a same-named net automatically. `kipcb blocks i2c`
  filters the list, and `kipcb blocks a b` shows several blocks.
- **Live JLCPCB data**: `kipcb lcsc C25804` shows stock, price and
  basic/extended for a part, and `kipcb lcsc -s "SHT31 | 10uF 0805"` searches
  JLCPCB's library. Manufacturing export warns about out-of-stock BOM parts.
- **Learning**:
  - The knowledge base now includes design rules mined from 417 real boards:
    track widths and clearances at each pin pitch, and the routing density
    real 2- and 4-layer boards reach.
  - Preflight and routing results feed a local routability estimate.
- **Time checkpoints**: before a run, Claude tells you the approximate time
  of each step (check, build, preflight, route, files) and why a step is
  long. For example, boards with 0.4 mm-pitch chips need 5-8 minutes of
  autorouting. `kipcb run` prints the same plan, and `kipcb estimate` shows it
  on its own. Estimates switch to your own measured timings once similar boards
  have run.
- **README**: installation and updating are now step-by-step terminal
  commands, including the update commands.
- **Says what's possible before designing**: after the requirements
  questions, Claude sorts the features into automatic, advanced (may need
  4 layers or a little hand routing, e.g. the RP2040) and not supported (BGA,
  custom RF, high-speed links, mains), and offers easier alternatives before
  any work starts. Blocks carry a support level, `kipcb blocks` marks advanced
  ones, `kipcb check` prints `SUPPORT:` lines, and `kipcb guide capabilities`
  has the full list.
- `usb_blinker.json` now uses an in-stock ATtiny85.

## V1.4 - 2026-09-30

- **Prebuilt circuit blocks**: 15 verified sub-circuits that drop into a design
  with one line and need no part research: `usb_c_power`, `usb_c_data` (with
  ESD), `ldo_ams1117_3v3`, `ldo_ap2112_3v3`, `lipo_charger_mcp73831`,
  `esp32_c3_wroom02`, `esp32_s3_wroom1`, `atmega328p_16mhz`, `ws2812b_led`,
  `led_indicator`, `button`, `i2c_pullups`, `qwiic_connector`,
  `lowside_switch`, `voltage_divider`. Ports join your nets by name or through
  `connect`; spare MCU pins become no-connects automatically; part numbers are
  assigned to fit. `kipcb blocks` lists them.
- **Prebuilt part names**: `{"part": "R0603", "value": "10k"}` fills in symbol,
  footprint and, for common values, the JLCPCB part number. Covers passives,
  LEDs, buttons, crystals, headers of any size, USB-C connectors, regulators,
  the charger, ESD, MCUs and modules, the WS2812, LM358 and AO3400A.
  `kipcb parts` lists them.
- **Remembers your parts**: chips and connectors from every board that reaches
  "ready to order" are saved locally and usable by name next time.
- **New example** `c3_blocks.json`: the ESP32-C3 sensor board in 1,253
  characters instead of 4,309, with no library searches, and 7 parts without
  JLCPCB numbers instead of 17.
- Every block and part is tested against KiCad's libraries
  (`tests/test_blocks_kicad.py`).

## V1.3 - 2026-09-30

- **One command for the whole pipeline**: `kipcb run <spec>` checks, builds,
  routes and exports manufacturing files, prints one line per step, and ends
  with a report: ready or not, **the project's location**, board size, checks,
  power budget, manufacturing files, previews, what to check, and timing. The
  report is saved as `reports/REPORT.md`, and `kipcb report` prints it again.
  An unchanged spec returns the last report instantly.
- **About 3x faster**: routing tries two strategies at once and stops the moment
  one finishes cleanly (ESP32-C3 example: 44 s → 7 s; full run about 20 s
  instead of over a minute). Previews render in parallel, and only what's needed.
- **Organized project folders**: `fab/` (send to the manufacturer),
  `previews/` (images and PDFs), `reports/` (report and check results), and a
  hidden `.kipcb/` for router working files.
- **Far fewer tokens per design**:
  - part search output is ~75% smaller, and `kipcb sym-search "a | b | c"`
    runs several searches in one call
  - `kipcb sym-info A B C` gives compact pins for several parts at once (~70% smaller)
  - `kipcb guide <topic>` prints one section of the design references
    (~50–300 tokens) instead of whole files (~2,000 each)
  - previews are sized for review: one ~1100 px board image per iteration,
    with the schematic image only when the circuit changes
  - a compact spec layout (nets as one-line strings, one line per part) is
    ~30% smaller; `kipcb fmt` converts existing specs
  - the design skill is ~40% shorter and tells Claude to batch lookups, run the
    whole pipeline in one call, edit specs instead of rewriting them, check
    `kipcb ref` before fetching datasheets, and use the reviewer agent only
    for complex boards
  - the reviewer agent is capped at three datasheet fetches and a short report

## V1.2 - 2026-09-30

- **Setup dialog at install**: installing from `/plugin` asks for your usual
  manufacturer, how boards get built (assembled or hand-soldered), your
  default layer count, and whether kipcb may learn from your boards. Claude
  uses these as defaults instead of asking every time, `kipcb fab` picks the
  matching output format, and `/plugin configure pcb@pcb-claude-plugin`
  changes them later.
- **Welcome and update notices**: the first session after installing shows a
  welcome with an example to try; after an update it tells you the new
  version and links to what's new. It also warns when KiCad, Java or the
  autorouter is missing, and otherwise stays quiet.
- **`kipcb settings`** shows your defaults.
- **Install guide**: one-line install (`/plugin install pcb --marketplace
  virajrungta/viaduct`), the setup dialog, desktop-app and terminal
  installs, auto-update, updating, changing settings and uninstalling are all
  documented in the README.

## V1.1 - 2026-09-30

- **Faster failures**: `kipcb route` refuses in about a second when a part sits
  outside the board, instead of spending minutes on routing attempts that can
  never succeed.
- **Parts no longer get stranded**: if a part doesn't fit at the chosen spacing
  (e.g. `"roomy"` on a small board), placement retries with tighter spacing
  before giving up, and says so in the build output.
- **Learning ignores broken runs**: routing attempts that followed a placement
  with a part off the board no longer count against good strategies or mark
  innocent footprints as "hard". Existing experience logs are repaired
  automatically. A failure at a size that has also routed fine no longer
  inflates future boards.
- **Knowledge base ships with the plugin**: `kipcb ref <part>` works out of the
  box (82 parts from 391 open-source projects). A locally built base still
  takes priority.
- **Logic-level check**: `kipcb check` flags signals shared by chips on
  different supply voltages (e.g. a 3.3 V MCU driving a 5 V shift register).
- **Power budget**: add `current_ma` to the main loads, and `kipcb check` adds
  up each rail and warns when a linear regulator would run too hot for its
  package. Rail voltages come from net names, or from a new `rails` field.
- **Auto-shrink**: auto-sized boards shrink until the parts no longer fit at
  full spacing (the ESP32-C3 example went from 76 x 55 to 57 x 42 mm), never
  below routing room or a size that failed before. `"auto_shrink": false` opts out.
- **Cleaner routing**: a small safety margin for the autorouter removes
  occasional micron-level clearance errors.

## V1.0 - 2026-09-30

- **Idea to PCB**: `/pcb:design` takes a plain-English idea through
  requirements, part selection, schematic, placement, autorouting, checks
  and manufacturing files, producing a normal KiCad 9 project.
- **Requirements first**: a short mandatory question round (size, power,
  I/O, build method, noise sensitivity) before any part is chosen.
- **Design review**: `/pcb:review` checks any KiCad project (ERC, DRC,
  netlist checklist, noise checks, renders); a `circuit-reviewer` agent gives an
  independent second opinion against datasheets.
- **Manufacturing**: `/pcb:fab` exports Gerbers and drill files, a
  JLCPCB-format BOM and pick-and-place file, plus an ordering checklist.
- **Placement**: connectors flush to edges facing out, decoupling caps
  placed first and pulled to their pins, exact courtyard shapes, spacing
  presets, `near` / `away_from` / `edge` hints.
- **Routing**: Freerouting with several strategies, a completion pass,
  ground pours with stitching vias, and fixes for stacked connector pads.
- **Noise checks** (`kipcb noise`): decoupling distance, ground-plane
  coverage, bottom-layer cuts, stitching, noisy and sensitive nets, crystals,
  switch-node loops, differential pairs, supply track width.
- **Learning**: routing strategy, board sizing and footprint clearances
  improve with every board you route (`kipcb learn`), and `kipcb ref`
  shows how open-source designs wire a part.
