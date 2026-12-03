# The Lean kit

The brain's Lean check (`framework/dreaming/lean_check.py`) compiles a statement or a file against Mathlib and writes
a receipt: what was compiled, by which Lean, against which Mathlib, and whether a named theorem stands on the three
standard axioms only. `verify_sense.py` offers it to an agent whose work will produce a proof. A receipt says the
Lean compiles; whether the Lean says what the prose says is a separate question, and the receipt marks it unverified.

The check ships with every install. What needs setting up is Lean and a built Mathlib, which this kit provides: a
pinned checker project copied to `<brain>/local/lean_verify`, and `SETUP.md`, the steps Claude walks the user
through. Until Mathlib is built there, the kit reads "not set up" and the check says so with the setup command.

On both systems the compiler runs one process tree at a time, below normal priority, with a memory cap: a Windows Job
Object on Windows, a watched process group on the Mac (`lean_process.py`). Lean source can run code while it
compiles, so the check is not a sandbox.
