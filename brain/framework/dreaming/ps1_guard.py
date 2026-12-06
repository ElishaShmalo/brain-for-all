#!/usr/bin/env python3
"""ps1_guard.py - PostToolUse machinery for the .ps1 parse-validate rule.

heed_audit (2026-07-15) measured the ps1_hook_edit reflex as the fleet's most read-past
warning: fired 185 times in 4 days, followed by an actual ParseFile check only 12% of the
time (control 7%). The the author's law: a rule that must always hold is a spec for MACHINERY,
not a promise to be careful - so this hook runs the parse itself after every Edit/Write
that touches a .ps1/.psm1 file and injects a LOUD context line only when the file fails
to parse or carries non-ASCII in a string-literal-bearing file (the exact 07-08 scar that
stopped sessions waking).

Fail-open by construction (the instinct_prime discipline): any internal error -> exit 0,
no output, never block or slow the chain. Cost only on .ps1 edits (rare), one powershell
-NoProfile invocation. Silent on a clean parse - no nag, no token cost.

Selftest: python ps1_guard.py --selftest (writes temp .ps1 files, asserts loud-on-broken
and silent-on-clean).
"""
import json
import os
import subprocess
import sys
import tempfile


def _check(path, exe="powershell"):
    """Return (parse_errors, non_ascii_count) for a PowerShell file."""
    # A PowerShell single-quoted literal (a ' doubled): Python's %r gave a double-quoted string for a path with an
    # apostrophe, where PowerShell expands $name, so a broken script under such a path printed "0|0".
    quoted = "'" + str(path).replace("'", "''") + "'"
    ps = (
        "$tokens=$null;$errors=$null;"
        "[System.Management.Automation.Language.Parser]::ParseFile(%s,[ref]$tokens,[ref]$errors)|Out-Null;"
        "$bad=@([System.IO.File]::ReadAllText(%s).ToCharArray()|Where-Object{[int]$_ -gt 127}).Count;"
        "Write-Output (\"$($errors.Count)|$bad\")" % (quoted, quoted)
    )
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=30)
    out = (r.stdout or "").strip().splitlines()
    line = out[-1] if out else "0|0"
    n_err, n_bad = (line.split("|") + ["0"])[:2]
    return int(n_err or 0), int(n_bad or 0)


# macOS / Linux (30 Nov 2026): no Windows PowerShell here. A .ps1 is parsed by pwsh when it is installed (the same
# [Parser]::ParseFile); the scripts that run the brain on a Mac are zsh and bash (nightly_dream.sh and the launchd
# bodies), so those get the shell's own no-exec parse instead. The shell is chosen by the shebang, not the extension
# (nightly_dream.sh is zsh). The non-ASCII count is a Windows PowerShell 5.1 encoding scar and is not applied to shells.
SHELL_EXT = (".sh", ".zsh", ".bash")


def _shell_for(path):
    """The shell that runs this script: its shebang's, else zsh for .zsh, bash for .bash, sh for .sh."""
    import shutil
    try:
        with open(path, "rb") as fh:
            first = fh.readline(200).decode("utf-8", "replace").strip()
    except OSError:
        first = ""
    name = ""
    if first.startswith("#!"):
        parts = first[2:].split()
        if parts:
            name = os.path.basename(parts[0])
            if name == "env" and len(parts) > 1:
                name = os.path.basename([x for x in parts[1:] if not x.startswith("-")][0] if any(
                    not x.startswith("-") for x in parts[1:]) else "")
    if name not in ("zsh", "bash", "sh", "dash", "ksh"):
        name = {".zsh": "zsh", ".bash": "bash"}.get(os.path.splitext(path)[1].lower(), "sh")
    return shutil.which(name)


def _check_shell(path):
    """(parse_errors, 0) for a shell script: 1 when `<shell> -n` refuses it, 0 when it parses or no shell is found."""
    sh = _shell_for(path)
    if not sh:
        return 0, 0
    r = subprocess.run([sh, "-n", path], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    return (1 if r.returncode != 0 else 0), 0


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        # Discovery is not execution: this script writes, so a help request must
        # exit before any work. See script_help_flag_can_execute_work.
        print(__doc__ or os.path.basename(__file__))
        return
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        ti = data.get("tool_input", {}) or {}
        path = ti.get("file_path", "") or ""
        is_shell = os.name != "nt" and path.lower().endswith(SHELL_EXT)
        if not (path.lower().endswith((".ps1", ".psm1", ".psd1")) or is_shell):
            return
        if not os.path.exists(path):
            return
        if is_shell:
            n_err, n_bad = _check_shell(path)
        elif os.name != "nt":
            import shutil
            if not shutil.which("pwsh"):
                return  # no PowerShell on this machine: nothing can parse it, stay silent as before
            n_err, n_bad = _check(path, exe="pwsh")
        else:
            n_err, n_bad = _check(path)
        if n_err == 0 and n_bad == 0:
            return  # clean parse, pure ASCII - silent
        msgs = []
        if n_err:
            msgs.append("%d PARSE ERROR(S)" % n_err)
        if n_bad:
            msgs.append("%d non-ASCII char(s)" % n_bad)
        if is_shell:
            ctx = ("[ps1_guard] %s in %s - `%s -n` refuses this script; a broken shell script on the launchd or hook "
                   "path (nightly_dream.sh and the like) stops that job silently. Fix it NOW and re-run the -n check."
                   % (" + ".join(msgs), os.path.basename(path), os.path.basename(_shell_for(path) or "sh")))
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PostToolUse", "additionalContext": ctx}}))
            return
        ctx = ("[ps1_guard] %s in %s - a broken/mojibake .ps1 on the hook path can stop "
               "sessions waking into the brain (the 07-08 scar). Fix it NOW and re-run: "
               "powershell [Parser]::ParseFile validation. This is machinery for the "
               "ps1_hook_edit rule (measured 12%% manual heed - hence the hook)."
               % (" + ".join(msgs), os.path.basename(path)))
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse", "additionalContext": ctx}}))
    except Exception:
        return  # fail-open, always


def _selftest():
    ok = True
    with tempfile.TemporaryDirectory() as d:
        good = os.path.join(d, "good.ps1")
        bad = os.path.join(d, "bad.ps1")
        open(good, "w", encoding="ascii").write('Write-Output "hello"\n')
        open(bad, "w", encoding="utf-8").write('Write-Output "unterminated\n')
        cases = [(good, False), (bad, True)]
        if os.name != "nt":
            import shutil
            if not shutil.which("pwsh"):
                print("no PowerShell here: the .ps1 cases are not run (a .ps1 stays silent)")
                cases = []
            # the shell cases: zsh syntax that bash refuses picks the shell by its shebang, and a .txt is ignored
            sh_cases = [("good.sh", "#!/bin/sh\necho hello\n", False),
                        ("bad.sh", "#!/bin/sh\nif true; then\n  echo x\n", True),
                        ("good_zsh.sh", "#!/bin/zsh\nlast=( $HOME/*(N.om[1]) )\nprint -r -- ${last[1]:-}\n", False),
                        ("bad.zsh", "print -r -- \"unterminated\n", True),
                        ("good.bash", "#!/usr/bin/env bash\nfor i in 1 2; do echo $i; done\n", False),
                        ("bad.bash", "#!/usr/bin/env bash\ncase x in\n", True),
                        ("note.txt", "if then fi (\n", False)]
            for name, body, loud in sh_cases:
                p = os.path.join(d, name)
                open(p, "w", encoding="utf-8").write(body)
                if loud and not _shell_for(p) and not name.endswith(".txt"):
                    loud = False      # that shell is not installed: nothing can parse it
                cases.append((p, loud))
        for path, expect_loud in cases:
            payload = json.dumps({"tool_input": {"file_path": path}})
            r = subprocess.run([sys.executable, os.path.abspath(__file__)],
                               input=payload, capture_output=True, text=True, timeout=60)
            loud = bool(r.stdout.strip())
            print("%s -> %s (expected %s)" % (os.path.basename(path),
                                              "loud" if loud else "silent",
                                              "loud" if expect_loud else "silent"))
            ok = ok and (loud == expect_loud)
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_selftest())
    main()
