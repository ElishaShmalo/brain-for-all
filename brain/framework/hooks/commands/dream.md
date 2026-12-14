---
description: Take a nap — run one dream cycle now (consolidate memories, update the journal) and report what the brain dreamed.
---

Run one on-demand dream cycle for the brain (a "nap"), then report. The installer writes this machine's paths and
interpreter into the commands below; follow the steps for this system.

1. Check the kill switch: if `{{DREAMING}}/STOP` exists, say so
   and stop — the owner has dreams disabled.

On Windows:

2. Run `powershell -NoProfile -ExecutionPolicy Bypass -File "{{DREAMING}}\run_dream.ps1"`
   in the background (it takes ~8–15 minutes: agenda → headless REM session →
   journal → repo push → Codex wake-file refresh). Do other work or wait; check the
   newest log in `{{DREAMING}}\logs\` for completion
   ("dream cycle complete").
3. When done, read the newest journal in
   `{{USERPROFILE}}\{{BRAIN_PARENT}}\{{BRAIN_NAME}}\memory\dreams\` and give the
   owner a short human summary: what was consolidated, what was linked or flagged
   stale, any new open questions or hunches, and the reflection. If the run was cut
   by the watchdog or errored, say so plainly with the log tail.

On macOS and Linux:

2. Run, in the background (Bash `run_in_background`), exactly:
   `cd "{{DREAMING}}" && /usr/bin/env -u MATHBRAIN_STORE -u MATHBRAIN_BUILD_SRC BRAIN_FRAMEWORK_DIR="$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/framework" MATHBRAIN_SRC="$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/src" MATH_RECALL_SPAWN=0 COMPACT_NO_SPAWN=1 OMP_NUM_THREADS=1 PYTHONUTF8=1 BRAIN_SLUG={{BRAIN_SLUG}} nice -n 15 "{{PYTHON}}" -s run_dream.py --type mixed`
   This is the line the nightly job (brain-data/tools/nightly_dream.sh) runs, without its idle and 20-hour gates, so a nap is
   the same full dream as a night's, as on Windows: agenda, headless REM session, journal, then the mechanical
   tail. It runs until the REM deadline (resumed until the agenda is done) and costs what a night's REM does;
   the nightly job then waits 20 hours from it. The two store variables are unset because the transport
   writes into the live store itself. The REM session is skipped while a `REM_OFF` file sits in the dreaming
   folder; the mechanical tail runs either way.
3. When it finishes, read the newest `{{DREAMING}}/logs/dream_*.log`: the final line ("dream cycle complete", with
   N failed steps), and every `STEP FAILED`, `STEP CAPPED` and `STEP SKIPPED` line. If the REM session wrote a
   journal, read the newest one in `{{USERPROFILE}}/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory/dreams/`. Give the owner a short
   human summary: what ran, what was consolidated or linked, what the tail rebuilt, and each failed step with its
   reason. If it errored or was cut, say so plainly with the log tail.

Notes: the nightly dream also runs by itself at 3:30 am (task `BrainDream`) — this
command is for an extra nap when a lot just happened. On macOS the nightly run is a launchd job, when the owner has
turned it on. Never run two dreams at once (the lock file handles this; respect it).
