#!/bin/zsh
# The Mac twin of the creator's BrainEmbeddingRefresh (every 3 hours on Windows), run by launchd
# local.brain.embeddingrefresh. Between dreams it folds new memories into the meaning sidecar (the same incremental
# build and publish the dream runs) and rebuilds the lexical index only when bm25_refresh_if_stale.py finds it stale
# (older than 4 h, or more than 60 memories missing). About 30 s. Without it, a memory written after the dream waits
# up to a day for recall to see it by its words (review of 3 Dec 2026).
# Off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/EMBEDDING_REFRESH_OFF
D=$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming
LOG=$D/logs/embedding_refresh.log
PY={{PYTHON}}
[[ -e $D/EMBEDDING_REFRESH_OFF ]] && exit 0
[[ -e $D/STOP ]] && exit 0
# stand aside while a dream holds dream.lock; it runs these same steps
$PY -s -c 'import fcntl,sys
f=open(sys.argv[1],"a+")
try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError: sys.exit(3)' $D/dream.lock
rc=$?
[[ $rc -eq 3 ]] && exit 0
# any other failure (rc 127: no such interpreter) is not a dream holding the lock: say so and fail
[[ $rc -ne 0 ]] && { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') lock probe failed rc=$rc ($PY)" >> $LOG; exit 1; }
cd $D || exit 1
E=(/usr/bin/env PYTHONUTF8=1 OMP_NUM_THREADS=1 BRAIN_SLUG={{BRAIN_SLUG}})
{
  print -r -- "$(date '+%Y-%m-%d %H:%M:%S') run"
  $E $PY -s build_memory_embeddings.py --incremental-from $D/memory_embeddings.npz --out $D/memory_embeddings.next.npz 2>&1 | tail -3
  b=${pipestatus[1]}
  if (( b == 0 )); then
    $E $PY -s publish_memory_embeddings.py --staged $D/memory_embeddings.next.npz 2>&1 | tail -3
    p=${pipestatus[1]}
  else
    p=skipped
  fi
  $E $PY -s bm25_refresh_if_stale.py 2>&1 | tail -2
  s=${pipestatus[1]}
  print -r -- "$(date '+%Y-%m-%d %H:%M:%S') build=$b publish=$p bm25=$s"
} >> $LOG
if (( $(wc -l < $LOG) > 3000 )); then tail -n 3000 $LOG > $LOG.tmp && mv $LOG.tmp $LOG; fi
