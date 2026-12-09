#!/bin/zsh
# The V3.1 release numbers: every spec once, then the two hard boards twice more, one board at
# a time (Freerouting is randomized and boards routed side by side slow each other down).
#   usage: release_bench.sh <v3.0.1 checkout>     results in out/{v3.0.1,v3.1}-r{1,2,3}
S=${0:a:h}; OLD=${1:?path to a v3.0.1 checkout}
for v in ${=VERSIONS:-v3.0.1 v3.1}; do
  K=$S/../../plugin/bin/kipcb; [ $v = v3.0.1 ] && K=$OLD/plugin/bin/kipcb
  KIPCB=$K PAR=1 $S/run.sh $v-r1
  for r in 2 3; do KIPCB=$K PAR=1 $S/run.sh $v-r$r $S/specs/rp2040_logger.json $S/specs/esp32_car.json; done
done
