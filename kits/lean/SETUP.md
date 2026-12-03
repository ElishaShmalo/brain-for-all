# Setting up the Lean check

Claude walks the user through these steps when they ask for the Lean check, or say yes when `lean_check.py` reports
that it is not set up. Each step says what to run and what a good result looks like. `<brain>` is the brain folder.

The check needs about 6 GB of disk for Lean and Mathlib, and a compile starts only when at least 5.5 GB of memory is
free (a one-line Mathlib check uses about 4 GB). On a machine with 8 GB of memory it will often wait; set
`LEAN_START_FLOOR_MB` lower only if the user accepts the slowdown.

## 1. Copy the checker project into the brain

    python3 <brain>/brain.py kit setup lean          (Windows: python)

This writes `<brain>/local/lean_verify/` with three small files: the Lean version (`lean-toolchain`), the Mathlib
version (`lakefile.toml`) and the exact package revisions (`lake-manifest.json`). The versions are the ones the
brain's checks were made against: Lean 4.33.1 and its Mathlib.

## 2. Install elan, Lean's installer

On a Mac:

    curl https://elan.lean-lang.org/elan-init.sh -sSf | sh -s -- -y --default-toolchain none

On Windows, in PowerShell:

    curl.exe -O --location https://elan.lean-lang.org/elan-init.ps1
    powershell -ExecutionPolicy Bypass -f elan-init.ps1
    del elan-init.ps1

Then open a new terminal so `lake` is on the PATH. `elan --version` prints a version.

## 3. Fetch the built Mathlib

    cd <brain>/local/lean_verify
    lake exe cache get

The first `lake` call installs the pinned Lean (a few hundred MB); `cache get` then downloads Mathlib's built files
instead of compiling them, which would take hours. It ends with the number of files unpacked. When it is done,
`<brain>/local/lean_verify/.lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean` exists, and the kit reads as
set up (`brain.py feature list`).

## 4. Check it

    python3 <brain>/local/runtime/dreaming/lean_check.py --selftest

prints `true: FORMAL_TARGET_VERIFIED`, `false: COMPILE_FAILED` and `admitted: ADMITTED_TARGET`, and exits 0. Then
one Mathlib check:

    python3 <brain>/local/runtime/dreaming/lean_check.py --stmt "example : (2:ℝ) + 2 = 4 := by norm_num"

prints `COMPILED_NO_NAMED_TARGET` (exit 3: it compiled, and no theorem was named for a certificate). `SETUP_UNVERIFIED` names what is
missing: the toolchain (step 2), the built Mathlib (step 3), or memory (the admission floor above).

## Another Lean project

To check against a project of the user's own instead, set `LEAN_CHECK_PROJECT` to its folder. It must have a built
Mathlib in `.lake/packages/mathlib`, and its `lean-toolchain` names the Lean the check runs.

## Removing it

Delete `<brain>/local/lean_verify`. Lean itself is removed with `elan self uninstall`.
