#!/bin/zsh
# the hot-swap RGB keyboard, N runs: keeb50.sh <label> <n>
S=${0:a:h}
for i in $(seq 1 ${2:-3}); do
  D=$S/out/$1/r$i; rm -rf $D; mkdir -p $D; cp $S/../v33/specs/keeb50_hotswap_rgb.json $D/
  $S/../../plugin/bin/kipcb run $D/keeb50_hotswap_rgb.json --force < /dev/null > $D/run.log 2>&1
  grep -E "^(route|READY|NEEDS|Checks|  - .*unconn|  - DRC)" $D/run.log
done
