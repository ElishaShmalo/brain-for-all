---
description: Mark task-checklist entries as seen by the partner - /seen all, /seen today, or /seen T-YYYYMMDD-NNN,T-YYYYMMDD-NNN.
---

The partner has looked at entries on the task checklist and wants them marked seen. This checkmark is
THEIRS; an agent never marks it on its own.

1. Take the argument: `all` (every done entry not yet seen), `today` (done today), or a comma-separated
   list of ids. With no argument, ask which - do not guess.
2. Run `"{{PYTHON}}" "{{DREAMING}}/task_checklist_hook.py" seen <arg>`.
3. Report one line: which ids moved to the Seen section.

The view: `CHECKLIST.md` in the checklist store: `{{USERPROFILE}}/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/12_cognitive_architecture/task_checklist/`
when that folder's parent exists, otherwise `{{RUNTIME_DIR}}/task_checklist/` (TASK_CHECKLIST_HOME overrides both).
