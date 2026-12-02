#!/bin/zsh
# Board-editing benchmark: a full run, then four kinds of spec edit, each timed and compared
# with the board before it.   usage: edit_seq.sh <spec.json>   (STEPS="value add" to pick)
# Logs go to $OUT (default: a temp dir). The spec is modified in place: use a copy.
S=${0:a:h}; OUT=${OUT:-$(mktemp -d)}; SPEC=$1; NAME=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['name'])" $SPEC); P=${SPEC:h}/$NAME
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
export PATH=$(echo "$PATH" | tr ':' '\n' | grep -v "plugins/cache/viaduct" | paste -sd: -)
cd $S/../plugin
step() {
  cp $P/$NAME.kicad_pcb $OUT/prev.kicad_pcb 2>/dev/null
  python3 $S/edit_mutate.py $SPEC $1
  local t0=$(date +%s)
  bin/kipcb run $SPEC $2 > $OUT/out_$1.txt 2>&1
  local t1=$(date +%s)
  echo "== $1: $((t1-t0))s"
  grep -aE "^(edit|build|route|fab) |^(READY|NEEDS|BUILT)|^Checks" $OUT/out_$1.txt
  [ "$1" != full ] && $KPY $S/edit_compare.py $OUT/prev.kicad_pcb $P/$NAME.kicad_pcb 2>/dev/null | grep -v Debug
}
for s in ${=STEPS:-full value add remove move}; do if [ $s = full ]; then step full --force; else step $s; fi; done
