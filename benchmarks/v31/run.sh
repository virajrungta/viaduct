#!/bin/zsh
# V3.1 routing benchmark: build and route every spec in specs/ from scratch, then collect
# unrouted connections, DRC errors, USB pair skew and time.   usage: run.sh <label> [spec ...]
# Results: out/<label>/<board>/ (project + run log) and out/<label>/results.json
S=${0:a:h}; LABEL=${1:?label}; shift
SPECS=(${@:-$S/specs/*.json}); OUT=$S/out/$LABEL; mkdir -p $OUT
export PATH=$(echo "$PATH" | tr ':' '\n' | grep -v "plugins/cache/viaduct" | paste -sd: -)
K=${KIPCB:-$S/../../plugin/bin/kipcb}
one() {
  local spec=$1 n=${1:t:r}; mkdir -p $OUT/$n; cp $spec $OUT/$n/$n.json
  local t0=$(date +%s)
  $K run $OUT/$n/$n.json --force --no-fab > $OUT/$n/run.log 2>&1
  echo $(( $(date +%s) - t0 )) > $OUT/$n/wall
  echo "done $n $(cat $OUT/$n/wall)s"
}
# PAR boards at a time (default 1: boards routed side by side slow each other down)
batch=()
for s in $SPECS; do
  one $s & batch+=($!)
  if (( ${#batch} >= ${PAR:-1} )); then wait $batch; batch=(); fi
done
wait
python3 $S/collect.py $OUT
