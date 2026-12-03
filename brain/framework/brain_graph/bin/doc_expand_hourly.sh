#!/bin/zsh
# doc_expand_hourly.sh - Mac twin of doc_expand_launcher.vbs, the body of local.brain.docexpand (hourly). It runs
# doc_expand.py --new: every memory the store has no questions for (or whose text changed) gets three plain-words
# questions from one headless Haiku call per 40 memories, appended to the store bm25.py reads
# (~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_graph/doc_expansion/expansions.jsonl); the next index refresh picks
# them up. At most 400 memories an hour, two calls at a time, nice 15. It skips the hour while the governor reports
# distress or throttle. Off: touch <store>/OFF, or launchctl bootout gui/$(id -u)/local.brain.docexpand
set -u
BIN=${0:A:h}
STORE=${DOC_EXPAND_STORE:-$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_graph/doc_expansion}
PY=${BRAIN_PYTHON:-/Library/Frameworks/Python.framework/Versions/3.13/bin/python3}
COMPUTE=${DOC_EXPAND_COMPUTE_STATE:-$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/compute/compute_state.json}
mkdir -p $STORE
LOG=$STORE/expand.log
[[ -e $STORE/OFF ]] && exit 0
gov_mode=$(/usr/bin/plutil -extract mode raw -o - $COMPUTE 2>/dev/null)
gov_status=$(/usr/bin/plutil -extract status raw -o - $COMPUTE 2>/dev/null)
if [[ $gov_status == distress || $gov_mode == throttle ]]; then
  print -r -- "$(date '+%Y-%m-%d %H:%M:%S') skip: compute $gov_status/$gov_mode" >> $LOG
  exit 0
fi
cd $BIN || exit 1
/usr/bin/nice -n 15 $PY -s -u doc_expand.py --new --out $STORE/expansions.jsonl --max 400 --workers 2 >> $LOG 2>&1
