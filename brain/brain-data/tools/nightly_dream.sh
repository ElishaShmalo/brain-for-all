#!/bin/zsh
# nightly_dream.sh - the launchd job's body (Mac port, 2026-11-24). launchd starts it every 15 minutes; it dreams at most
# once in 20 hours, only while the owner has been away from the keyboard for 30 minutes, and snapshots the math store
# first. The human comes first: a Mac that wakes at 9 am with a missed run does not dream in the owner's face.
# Night only: echo 23-5 > DREAM_HOURS beside the dream scripts (see below).
# Switch off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/STOP (or launchctl bootout gui/$(id -u)/local.brain.dream).
set -u
D=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming
PY={{PYTHON}}
STORE=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/population/brain.sqlite3
SNAPS=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/snapshots/store
LOG=$D/logs/nightly_dream.log
mkdir -p $D/logs
say() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') $*" >> $LOG; }

# the owner-prompt layers (Windows ran owner_prompts_hourly.py from Task Scheduler every hour): rebuilt here when the
# last build is over 55 minutes old, whether or not a dream follows. Under a second. Off: touch $D/OWNER_PROMPTS_OFF
MEMD=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory
opj=$MEMD/prompts/owner_prompts_hourly.json
if [[ ! -e $D/OWNER_PROMPTS_OFF && ( ! -e $opj || $(( $(date +%s) - $(/usr/bin/stat -f %m $opj) )) -gt 3300 ) ]]; then
  /usr/bin/env BRAIN_MEMORY_DIR=$MEMD PYTHONUTF8=1 /usr/bin/nice -n 10 $PY -s $D/owner_prompts_hourly.py >/dev/null 2>>$D/logs/owner_prompts_hourly.err \
    || say "owner-prompt build failed rc=$? (logs/owner_prompts_hourly.err)"
fi

[[ -e $D/STOP ]] && { say "skip: STOP present"; exit 0; }
# the hours a dream may start (the owner, 8 Dec 2026: dreams wait for the night), from DREAM_HOURS or the file
# DREAM_HOURS beside the dream scripts: "start-end" in whole hours, both included, so 23-5 is 23:00 to 05:59.
# Neither set: any hour, as before.
hours=${DREAM_HOURS:-$(/bin/cat $D/DREAM_HOURS 2>/dev/null)}
if [[ -n $hours ]]; then
  if [[ $hours == <0-23>-<0-23> ]]; then
    hs=${hours%-*}; he=${hours#*-}; hn=$(( 10#$(date +%H) ))
    (( hs <= he ? (hn >= hs && hn <= he) : (hn >= hs || hn <= he) )) \
      || { say "skip: outside the dream hours $hours (now $(date +%H:%M))"; exit 0; }
  else
    say "DREAM_HOURS '$hours' not understood (want start-end hours, e.g. 23-5) - ignored"
  fi
fi
idle=$(/usr/sbin/ioreg -c IOHIDSystem | /usr/bin/awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
(( ${idle:-0} < ${DREAM_MIN_IDLE_S:-1800} )) && { say "skip: owner active (idle ${idle:-?} s)"; exit 0; }
last=( $D/logs/dream_*.log(N.om[1]) ); last=${last[1]:-}   # newest dream log, none -> empty
if [[ -n $last ]]; then
  age=$(( $(date +%s) - $(/usr/bin/stat -f %m $last) ))
  # a REM session that got no answer from the API (failed, nothing spent, nothing written) leaves the dream unfinished:
  # the tail ran, but the dream itself did not happen, so it waits for the 6 h retry and not the 20 h gap
  if /usr/bin/grep -q "dream cycle complete" $last \
     && ! /usr/bin/grep -Eq "REM session on .* cost_usd=0(\.0*)? error=True; 0 memory file" $last; then
    (( age < ${DREAM_EVERY_S:-72000} )) && { say "skip: last dream finished ${age} s ago"; exit 0; }
  else
    # a dream that did not finish (or whose REM failed as above) is retried after 6 h, not every idle hour
    (( age < ${DREAM_RETRY_S:-21600} )) && { say "skip: last dream did not finish (${age} s ago); retry after ${DREAM_RETRY_S:-21600} s"; exit 0; }
  fi
fi

# the store snapshot: one a day, only with 10 GB free; the newest 5 are kept (snapshot_prune.sh)
today=$SNAPS/brain.sqlite3.$(date +%Y-%m-%d)
free_gb=$(/bin/df -g $HOME | /usr/bin/awk 'NR==2 {print $4}')
newest=( $SNAPS/brain.sqlite3.20??-??-??(N.om[1]) ); newest=${newest[1]:-}
# only when the store changed since the newest snapshot (it changes when bundles land)
# (the store is in WAL mode: a write not yet checkpointed shows only in a non-empty -wal file)
if [[ -n $newest && ! $STORE -nt $newest ]] && ! [[ -s $STORE-wal && $STORE-wal -nt $newest ]]; then
  say "snapshot not needed: store unchanged since $newest"
elif [[ ! -e $today && -e $STORE ]] && (( ${free_gb:-0} >= 10 )); then
  mkdir -p $SNAPS
  if /usr/bin/nice -n 15 /usr/bin/sqlite3 "file:$STORE?mode=ro" ".backup '$today.tmp'" \
     && [[ "$(/usr/bin/sqlite3 "file:$today.tmp?immutable=1" 'PRAGMA quick_check;')" == ok ]]; then
    /bin/mv $today.tmp $today; say "snapshot $today"
    # retention (The maker): the newest 5, pruned only after a good new snapshot
    /bin/zsh ${0:A:h}/snapshot_prune.sh $SNAPS ${SNAP_KEEP:-5} | while read -r l; do say "snapshot retention: $l"; done
  else
    say "snapshot FAILED (left $today.tmp)"
  fi
fi

say "dream start (idle ${idle} s)"
cd $D || exit 1
# MATHBRAIN_STORE unset: math transport writes into the live store (local/population/brain.sqlite3), as the creator's does
# (The maker). It backs the store up before its first write of a day and keeps the newest 2 backups.
# BRAIN_FRAMEWORK_DIR: the navigation views' builder is in our framework copy, not the creator's ~/brain/brain-framework
# (the views land in ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/01_ai_consciousness/brain/, linked from ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-views/)
# MATHBRAIN_SRC: the dream imports the same math_brain package as the sessions and the recall keeper (src/, the creator's
# math brain build), as his transport and recall share one; without it the dream fell back to the framework's
# vendored copy in local/runtime/mathbrain (hole #11, the maker). Undo: delete MATHBRAIN_SRC=... below.
/usr/bin/env -u MATHBRAIN_STORE -u MATHBRAIN_BUILD_SRC BRAIN_FRAMEWORK_DIR=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/framework \
  MATHBRAIN_SRC=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/src \
  MATH_RECALL_SPAWN=0 COMPACT_NO_SPAWN=1 OMP_NUM_THREADS=1 \
  PYTHONUTF8=1 BRAIN_SLUG={{BRAIN_SLUG}} $PY -s $D/run_dream.py --type mixed
# --type mixed: one dream a day here (Windows dreamt three: dawn SWS filing, a nap, evening REM), so the one dream gets
# the full agenda and prompt, consolidation first, then connection. Its REM session is rem_dream.py (off: touch $D/REM_OFF).
say "dream end rc=$?"
