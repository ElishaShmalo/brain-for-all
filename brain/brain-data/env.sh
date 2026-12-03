# Source this before running the creator's tools on our store: . ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/env.sh
# Until the cut-over (plan step 6), run his tools through bin/his instead: sourcing this alone does not move HOME,
# and his recall, walk and hook write under ~/.claude.
# Every path his tools read from the environment is pinned to our checkout (r3 table, fixes/creator/r3_math_store_write_path.md).
# Two spellings exist in his code: MATH_BRAIN_BUILD (integrate_drafts.py) and MATHBRAIN_BUILD (record_review.py).
export BRAIN_DATA="$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data"
export MATH_BRAIN_OURS="$HOME/{{BRAIN_PARENT}}/{{BRAIN_NAME}}"   # math-brain-ours is its old name (a symlink)
export MATH_BRAIN_BUILD="$MATH_BRAIN_OURS"
export MATHBRAIN_BUILD="$MATH_BRAIN_OURS"
export MATHBRAIN_BUILD_SRC="$MATH_BRAIN_OURS/src"
export MATHBRAIN_STORE="$MATH_BRAIN_OURS/local/population/brain.sqlite3"
export MATH_BRAIN_INBOX="$BRAIN_DATA/inbox"
# apply_verdicts.py writes its draft straight into this folder, so it names the contributor folder (s1 audit F3)
export MATH_BRAIN_DRAFT_INBOX="$BRAIN_DATA/inbox/masters-brain"
export PY313="{{PYTHON}}"    # the Python the installer ran with
