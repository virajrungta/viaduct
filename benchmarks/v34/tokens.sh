#!/bin/zsh
# Tokens per design: one real headless Claude Code session per call.
#   tokens.sh <label> <plugin-dir> "<request>"     -> out/<label>/{session.jsonl,result.json}
S=${0:a:h}; L=${1:?label}; P=${2:?plugin dir}; Q=${3:?request}
D=$S/out/$L; [[ -e $D ]] && { echo "$D exists"; exit 1; }
mkdir -p $D/work && cd $D/work
# the version under test, not whatever kipcb the calling shell has on its PATH
export PATH=$P/bin:$PATH
[[ $(which kipcb) == $P/bin/kipcb ]] || { echo "wrong kipcb"; exit 1; }
T0=$(date +%s)
claude -p "/viaduct:design $Q Take the recommended option for anything I haven't said; don't ask questions." \
  --plugin-dir $P --model claude-opus-5-5 --allowedTools "Bash,Read,Write,Edit,Glob,Grep" \
  --output-format stream-json --verbose < /dev/null > $D/session.jsonl 2> $D/err.txt
python3 $S/tokens.py $D/session.jsonl $(( $(date +%s) - T0 )) | tee $D/result.json
