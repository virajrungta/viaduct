#!/bin/zsh
# V3.3 template benchmark: kipcb run on each spec (labels: out/<label>/<board>)
S=${0:a:h}; LABEL=${1:?label}; shift
SPECS=(${@:-$S/specs/*.json}); OUT=$S/out/$LABEL; mkdir -p $OUT
K=${KIPCB:-$S/../../plugin/bin/kipcb}
for spec in $SPECS; do
  n=${spec:t:r}; mkdir -p $OUT/$n; cp $spec $OUT/$n/$n.json
  t0=$(date +%s); $K run $OUT/$n/$n.json --force --no-fab > $OUT/$n/run.log 2>&1
  echo "$n $(( $(date +%s) - t0 ))s" | tee -a $OUT/times.txt
done
