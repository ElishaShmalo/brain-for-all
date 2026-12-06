#!/bin/zsh
# The math transport every 15 minutes, run by launchd local.brain.mathtransport, as the creator's BrainMathTransport15m does
# (The maker, after a morning at twice a day). The dream's own transport step is off
# (DREAM_STEPS_OFF.txt), so this job is the only thing that runs it. It writes into the live store as his does
# (The maker) and keeps the prefilter and the claim vectors in step with cards that landed.
# Off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/MATH_TRANSPORT_OFF. Nothing else runs the transport then,
# so to hand it back to the dream also delete the "math transport" line in DREAM_STEPS_OFF.txt.
D=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming
LOG=$D/logs/math_transport.log
PY={{PYTHON}}
[[ -e $D/MATH_TRANSPORT_OFF ]] && exit 0
# stand aside while a dream holds dream.lock; the next run is 15 minutes away
$PY -s -c 'import fcntl,sys
f=open(sys.argv[1],"a+")
try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError: sys.exit(3)' $D/dream.lock
rc=$?
[[ $rc -eq 3 ]] && exit 0
# any other failure (rc 127: no such interpreter) is not a dream holding the lock: say so and fail
[[ $rc -ne 0 ]] && { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') lock probe failed rc=$rc ($PY)" >> $LOG; exit 1; }
cd $D || exit 1
{
  print -r -- "$(date '+%Y-%m-%d %H:%M:%S') run"
  # MATHBRAIN_SRC: the sessions' math_brain package (src/), as in nightly_dream.sh (hole #11, 2 Dec)
  /usr/bin/env -u MATHBRAIN_STORE -u MATHBRAIN_BUILD_SRC MATHBRAIN_SRC=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/src \
    MATH_RECALL_SPAWN=0 COMPACT_NO_SPAWN=1 OMP_NUM_THREADS=1 \
    PYTHONUTF8=1 BRAIN_SLUG={{BRAIN_SLUG}} $PY -s $D/math_transport.py run 2>&1
  rc=$?
  print -r -- "$(date '+%Y-%m-%d %H:%M:%S') rc=$rc"
} >> $LOG
# keep the log to its last 3000 lines (about a month of quiet runs)
if (( $(wc -l < $LOG) > 3000 )); then tail -n 3000 $LOG > $LOG.tmp && mv $LOG.tmp $LOG; fi
