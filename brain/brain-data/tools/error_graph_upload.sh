#!/bin/zsh
# error_graph_upload.sh - the launchd job's body for the daily error-graph upload (error_graph_upload.py beside it).
# launchd starts it every hour. It exits at once when switched off, while the owner is at the keyboard (idle under
# 30 min), or when the last good run was under 20 hours ago and no batch is half done; otherwise it runs under nice.
# Off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/error-graph-upload/OFF (remove it to switch back on), or
# launchctl bootout gui/$(id -u)/local.brain.errorgraphupload.
set -u
R=${EGU_STATE:-$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/error-graph-upload}
PY=${EGU_PY:-/Library/Frameworks/Python.framework/Versions/3.13/bin/python3}
T=${0:A:h}
mkdir -p $R/logs
LOG=$R/logs/error_graph_upload.log
say() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') $*" >> $LOG; }

[[ -e $R/OFF ]] && { say "skip: OFF present"; exit 0; }
idle=$(${EGU_IOREG:-/usr/sbin/ioreg} -c IOHIDSystem | /usr/bin/awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
(( ${idle:-0} < ${EGU_MIN_IDLE_S:-1800} )) && { say "skip: owner active (idle ${idle:-?} s)"; exit 0; }
why=$($PY -s $T/error_graph_upload.py gate 2>&1)
(( $? != 0 )) && { say "skip: ${why}"; exit 0; }

say "run start (idle ${idle} s): ${why}"
/usr/bin/env PYTHONUTF8=1 /usr/bin/nice -n 15 $PY -s $T/error_graph_upload.py run >> $R/logs/run_$(date +%Y%m%d_%H%M%S).log 2>&1
say "run end rc=$?"
