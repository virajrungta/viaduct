# Viaduct PCB Design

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
2. Open Terminal (on Windows, Git Bash) and paste this. It downloads release V3.4.1 from
   [Viaduct's GitHub page](https://github.com/virajrungta/viaduct/releases/tag/v3.4.1), about
   3 MB, and unpacks it into `~/.viaduct/kipcb` only if its SHA-256 checksum matches:

   ```bash
   mkdir -p ~/.viaduct && cd ~/.viaduct &&
   curl -fsSLO https://github.com/virajrungta/viaduct/releases/download/v3.4.1/viaduct-engine-v3.4.1.tar.gz &&
   [ "$( (sha256sum viaduct-engine-v3.4.1.tar.gz 2>/dev/null || shasum -a 256 viaduct-engine-v3.4.1.tar.gz) | cut -d' ' -f1)" = "9e337b663c542f6cdd514ae9ad18e4abf7e255ff7386a696021f62c377c39ed3" ] &&
   rm -rf kipcb && mkdir kipcb && tar -xzf viaduct-engine-v3.4.1.tar.gz -C kipcb --strip-components=1 &&
   rm viaduct-engine-v3.4.1.tar.gz && echo "Viaduct's engine is installed"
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
  notes in `~/.local/share/kipcb` and `~/.cache/kipcb` (on Windows, `%LOCALAPPDATA%\kipcb`).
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
