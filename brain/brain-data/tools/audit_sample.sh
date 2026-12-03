#!/bin/zsh
# audit_sample.sh - the launchd job's body for the weekly blind audit sample (audit_sample.py beside it). launchd
# starts it every hour. It exits at once when switched off, while the owner is at the keyboard (idle under 30 min),
# while a dream runs, or when the last run finished under 7 days ago and none is unfinished; otherwise it starts or
# resumes the week's run under nice. The run itself stops between cards when the owner comes back, and resumes the
# next hour. Off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/audit-sample/OFF (remove it to switch back on), or
# launchctl bootout gui/$(id -u)/local.brain.auditsample.
set -u
R=${AUDIT_SAMPLE_ROOT:-$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/audit-sample}
PY=${AUDIT_PY:-/Library/Frameworks/Python.framework/Versions/3.13/bin/python3}
T=${0:A:h}
mkdir -p $R/logs
LOG=$R/logs/audit_sample.log
say() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') $*" >> $LOG; }

[[ -e $R/OFF ]] && { say "skip: OFF present"; exit 0; }
idle=$(${AUDIT_IOREG:-/usr/sbin/ioreg} -c IOHIDSystem | /usr/bin/awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
(( ${idle:-0} < ${AUDIT_MIN_IDLE_S:-1800} )) && { say "skip: owner active (idle ${idle:-?} s)"; exit 0; }
# the dream lock and whether a run is due: audit_sample.py gate (exit 0 = work to do)
why=$($PY -s $T/audit_sample.py gate 2>&1)
(( $? != 0 )) && { say "skip: ${why}"; exit 0; }

say "run start (idle ${idle} s): ${why}"
/usr/bin/env PYTHONUTF8=1 BRAIN_SLUG=${BRAIN_SLUG:-{{BRAIN_SLUG}}} \
  /usr/bin/nice -n 15 $PY -s $T/audit_sample.py run >> $R/logs/run_$(date +%Y%m%d_%H%M%S).log 2>&1
say "run end rc=$?"
