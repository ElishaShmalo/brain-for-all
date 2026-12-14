"""Fill brain/ from a source brain: the files the inventory ships, with the home folder made into install tokens.

    python installer/sync_from_source.py --source <brain folder> [--apply]

Without --apply it writes nothing into brain/ and prints a report, with the rows in
installer/sync_report.tsv:
  - each shipping row of docs/inventory/units.tsv, where its source file is, and whether the copy the source brain
    runs (local/runtime, local/framework-tree) differs from the framework file beyond the install tokens: the package
    takes the file that ran, so a difference is shown, not settled silently;
  - files with changes not committed in the source repository;
  - every spelling of the home folder that becomes a token, counted by form;
  - every private label left after the tokens (the framework's no-names checker, with the local rule file).
With --apply it copies the KEEP and MODIFY rows into brain/ at their path under the brain folder, tokens in, and
refuses (exit 1) when a copied file still carries a private label. ASK and VANILLA rows wait for their decision
(docs/INVENTORY.md section 9); the report lists them.

Tokens, expanded again by install.py:
  {{BRAIN_PARENT}}, {{BRAIN_NAME}}     the two folder names of the brain folder (~/<parent>/<name>)
  {{brain_parent}}, {{brain_name}}     the same, lower case, where the source spells them lower case
  {{BRAIN_SLUG}}                       the Claude Code project slug of the home folder
A package-only patch (PATCHES) may also put in {{PROJECTS_DIR}}, the folder under home that holds research projects.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITS = os.path.join(REPO, "docs", "inventory", "units.tsv")
OUT = os.path.join(REPO, "brain")
REPORT = os.path.join(REPO, "installer", "sync_report.tsv")
SHIP = ("KEEP", "MODIFY")
# ASK and VANILLA rows that ship, by feature, with the decision behind each (docs/INVENTORY.md section 9)
SHIP_FEATURES = {
    "proofswarm": "item 3, optional organs ship behind their switch",
    "filmbrain": "item 3",
    "project memory": "item 3",
    "literature lane": "item 3 (the literature harvest)",
    "dream git sync": "item 3",
    "resilience backup": "item 3 (the cloud backup), ships not set up",
    "writing brain": "item 4, one of the four folders the creator cleared",
    "fleet agent A": "the fleet ships not set up (PLAN.md)",
    "dream extras": "item 9, ships as it runs",
    "semantic recall": "item 9: the numpy-only fallback and the unarmed Windows refresh ship as they are",
    "transport": "item 9, ships as it is",
    "owner-prompt ledger": "item 9: the shard fetch ships; it skips itself without a shared repository",
    "sidecar refresh": "item 9, ships unarmed as in the source",
    "brain graph": "a test fixture beside the graph tools",
}
TEXT_EXT = {".py", ".sh", ".ps1", ".vbs", ".cmd", ".bat", ".md", ".json", ".jsonl", ".txt", ".toml", ".cfg", ".ini",
            ".yml", ".yaml", ".plist", ".tex", ".tsv", ".csv", ".html", ".js", ".css", ".xml", ".lean", ".sql", ".diff",
            ""}
# The python.org interpreter the source Mac runs, written into its shell jobs (PY=..., or the default of an override
# variable the plists never set). In a shipped .sh or .plist it becomes {{PYTHON}}, the Python the install ran with:
# on a Mac with another Python the jobs would otherwise fail every run (the live brain keeps its literal).
PY_ORG = re.compile(r"/Library/Frameworks/Python\.framework/Versions/[0-9.]+/bin/python3(?![\w.])")

# installed places of framework subfolders in the source brain (framework/bootstrap/install.py, SUBSYSTEMS)
INSTALLED = {
    "framework/dreaming": "local/runtime/dreaming",
    "framework/brain_graph": "local/runtime/brain_graph",
    "framework/fleet": "local/runtime/fleet",
    "framework/mathbrain": "local/runtime/mathbrain",
    "framework/governor": "local/framework-tree/governor",
    "framework/mesh": "local/framework-tree/mesh",
    "framework/workspace": "local/framework-tree/workspace",
    "framework/tools": "local/framework-tree/tools",
}


def token_rules(source, home):
    """(compiled pattern, replacement, form name), most specific first. Built from the source folder's own names."""
    parent, name = os.path.basename(os.path.dirname(source)), os.path.basename(source)
    slug = re.sub(r"[:\\/]", "-", home)
    P, N = re.escape(parent), re.escape(name)
    bs = re.escape("\\")
    return [
        (re.compile(r'(["\'])%s\1(\s*,\s*)(["\'])%s\3' % (P, N)), r'\1{{BRAIN_PARENT}}\1\2\3{{BRAIN_NAME}}\3', "join"),
        (re.compile(r'(["\'])%s\1(\s*/\s*)(["\'])%s\3' % (P, N)), r'\1{{BRAIN_PARENT}}\1\2\3{{BRAIN_NAME}}\3', "pathlib join"),
        (re.compile(r"%s(/|%s{1,2})%s" % (P, bs, N)), r"{{BRAIN_PARENT}}\1{{BRAIN_NAME}}", "path"),
        (re.compile(r"%s(/|%s{1,2})%s" % (re.escape(parent.lower()), bs, re.escape(name.lower()))),
         r"{{brain_parent}}\1{{brain_name}}", "path, lower case"),
        (re.compile(re.escape(slug)), "{{BRAIN_SLUG}}", "slug"),
        (re.compile(re.escape(slug.lower())), "{{brain_slug}}", "slug, lower case"),
        (re.compile(re.escape(home)), "{{USERPROFILE}}", "home"),
        (re.compile(r"\b%s\b" % N), "{{BRAIN_NAME}}", "brain name alone"),
    ]


def tokenize(text, rules, counts):
    for rx, rep, form in rules:
        text, n = rx.subn(rep, text)
        if n:
            counts[form] = counts.get(form, 0) + n
    return text


# Changes the package makes to a source file, applied after the tokens. A patch that no longer finds its text stops
# the sync: the source moved and the change has to be read again.
PATCHES = {
    # the restart-handoff reminder named one person's dated node, evidence folder and other projects (the no-names
    # rule): the package keeps the pointer check and a generic reminder
    "framework/dreaming/restart_handoff_hook.py": [
        ("('Also read brain.py node codex_restart_handoff_2026_09_09, including every attached part. ' if pointer.get('brain_node_registered') else 'Shared-memory index registration is pending behind a live peer claim; the full canonical brain-repository copy and anchor draft are preserved at ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/12_cognitive_architecture/audits/evidence/2026/09/09/codex-restart-handoff. Register and attach them when the index claim is available. ') +\n",
         "('Also read the brain node the pointer names, including every attached part. ' if pointer.get('brain_node_registered') else '') +\n"),
        ("      'It contains all six subagent reviews, installed changes, pending patches, exact paths and next steps. '\n"
         "      'Brain self-care remains DEGRADED/UNVERIFIED; do not convert pending tests or partial movie audits into passes. '\n"
         "      'The rebalancing bot was stopped by the owner: verify its hold and never restart it from a stale readiness instruction. '\n",
         "      'It holds the paused work: changes made, pending patches, exact paths and next steps. '\n"
         "      'Do not count a pending test or a partial audit as passed. '\n"),
        ("      'Do not duplicate movie supervisors, simulations or workers. After reading fully,",
         "      'Do not duplicate running supervisors, simulations or workers. After reading fully,"),
    ],
    # hook approvals obey HOOK_ALLOW_ON on every system (the framework let every allow through on Windows);
    # docs/BUILD_LOG.md, 3 December
    "framework/dreaming/hook_dispatch.py": [
        ('allow_on = os.name == "nt" or os.path.exists(HOOK_ALLOW_ON)', 'allow_on = os.path.exists(HOOK_ALLOW_ON)'),
        # and the drop of an "allow" on an irreversible call (rm -rf, Remove-Item -Recurse, a force push) holds on
        # every system too: with HOOK_ALLOW_ON on, the framework kept it on the Mac only (the comment above it is
        # matched as the name rules leave it)
        ('    if os.name != "nt" and allow_on and _IRREVERSIBLE_RX.search(', '    if allow_on and _IRREVERSIBLE_RX.search('),
        ('    # Windows keeps his behaviour (owner): the drop is a Mac departure, so there no "allow" is touched.\n',
         '    # The package drops on every system (installer/sync_from_source.py PATCHES).\n'),
    ],
    # hook commands wired into settings.json get forward slashes on Windows too: Claude Code there runs a hook command
    # through Git Bash, which takes a backslash as an escape, so every hook of a Windows install failed (7 Dec 2026).
    # The dispatch list (fold=False) keeps its backslashes: the dispatcher runs it as an argument list, no shell.
    "framework/bootstrap/install.py": [
        ("    the installer ran under (--python), its args folded into the command, forward slashes off\n"
         "    Windows, and, off Windows, the installed",
         "    the installer ran under (--python), its args folded into the command, forward slashes on\n"
         "    every system (on Windows Claude Code runs the command through Git Bash, where a backslash is\n"
         "    an escape), and, off Windows, the installed"),
        ('                if not win:\n'
         '                    argv = [x.replace(chr(92), "/") for x in argv]\n'
         '                if argv[0] in ("python", "python3", "py"):\n'
         '                    argv[0] = python\n'
         '                elif argv[0] == "powershell" and not win:\n'
         '                    part = argv[argv.index("-Part") + 1] if "-Part" in argv else None\n'
         '                    argv = [python, "-s", wake] + (["--part", part] if part else [])\n',
         '                if argv[0] in ("python", "python3", "py"):\n'
         '                    argv[0] = python\n'
         '                elif argv[0] == "powershell" and not win:\n'
         '                    part = argv[argv.index("-Part") + 1] if "-Part" in argv else None\n'
         '                    argv = [python, "-s", wake] + (["--part", part] if part else [])\n'
         '                # forward slashes on every system, the interpreter too: Claude Code on Windows runs a hook command\n'
         '                # through Git Bash, which takes a backslash as an escape (C:/Users/... works there and in cmd)\n'
         '                argv = [x.replace(chr(92), "/") for x in argv]\n'),
        # and quoted for bash, not cmd: list2cmdline quotes only on whitespace, so a home with ' & ( or $ broke
        ('        return subprocess.list2cmdline(argv) if win else " ".join(shlex.quote(x) for x in argv)\n',
         '        if not win:\n'
         '            return " ".join(shlex.quote(x) for x in argv)\n'
         '        # Git Bash parses the command on Windows: a word with anything but plain path characters goes in double\n'
         '        # quotes with $ ` " escaped, which bash reads literally (a home folder named O\'Brien, R&D or a(b)) and which\n'
         '        # still holds a path with a space together for cmd\n'
         '        return " ".join(x if re.fullmatch(r"[\\w@%+=:,./-]+", x) else\n'
         '                        \'"%s"\' % re.sub(r\'([$`"])\', r"\\\\\\1", x) for x in argv)\n'),
        # ported from the creator's framework installer (382def218, 14 Dec 2026): a hook is its matcher and its
        # command, and a re-install refreshes commandWindows too; the ledger seed asks for the reflex tag the live
        # ledger uses. The source brain's installer does not have these yet.
        ('    "MISTAKES.md": "# Mistakes ledger\\n\\nOne dated entry per real mistake: what happened, the correction, the reflex it should become.\\n",\n',
         '    "MISTAKES.md": "# Mistakes ledger\\n\\nOne dated entry per real mistake: what happened, the correction, the reflex it should become."\n                   " End each entry with `reflex: <id>` when a live reflex covers it, or `reflex: none` when none does;"\n                   " foresight reads only tagged entries.\\n",\n'),
        ('    def ungated_error_graph(h):\n',
         '    def matcher(group):\n        # no matcher, an empty one and the two wildcards all mean every tool\n        value = group.get("matcher")\n        return None if value in (None, "", "*", ".*") else value\n\n    def ungated_error_graph(h):\n'),
        ('        present = {}\n        for g in mine:\n            for h in g.get("hooks", []):\n                present.setdefault(key(h), h)\n        for g in groups:\n            # Already wired hooks: a re-install that picked another interpreter rewrites the command in place;\n            # keying on the full command instead would wire every hook a second time.\n            for h in g.get("hooks", []):\n                if key(h) in present:\n                    old = present[key(h)]\n                    if old.get("command") != h.get("command"):\n                        old["command"] = h.get("command")\n                        swapped += 1\n            new_hooks = [h for h in g.get("hooks", []) if key(h) not in present]\n            if not new_hooks:\n                continue\n            # a group that holds a wired hook beside a new one adds only the new one (appending the whole group\n            # wired the old hook a second time)\n            g = dict(g, hooks=new_hooks)\n            mine.append(g)\n            for h in g.get("hooks", []):\n                present.setdefault(key(h), h)\n            added += 1\n    if swapped:\n        print(f"  {swapped} existing hook command(s) moved to the new interpreter")\n',
         '        present = {}\n        for g in mine:\n            for h in g.get("hooks", []):\n                present.setdefault((matcher(g), key(h)), h)\n        for g in groups:\n            # A hook is its matcher and its command: the same script under another matcher is a hook of its own.\n            # Already wired hooks are updated in place (a re-install that picked another interpreter, a new Windows\n            # line); keying on the full command instead would wire every hook a second time. A group that holds a\n            # wired hook beside a new one adds only the new one (appending the whole group wired the old hook a\n            # second time), and a new group wires each command once.\n            missing = []\n            for h in g.get("hooks", []):\n                k = (matcher(g), key(h))\n                old = present.get(k)\n                if old is None:\n                    missing.append(h)\n                    present[k] = h\n                else:\n                    for field in ("command", "commandWindows"):\n                        if h.get(field) and old.get(field) != h[field]:\n                            old[field] = h[field]\n                            swapped += 1\n            if missing:\n                mine.append(dict(g, hooks=missing))\n                added += 1\n    if swapped:\n        print(f"  {swapped} existing hook command(s) updated in place")\n'),
    ],
    # the fundamental hook is the user's own, written at install (PLAN.md, decided 2 December, item 2; INSTALL.md
    # step 5): <brain folder>/fundamental_hook.md replaces the example line, and an empty file means no line
    "framework/dreaming/primary_hook.py": [
        ('FIRES = os.path.join(HERE, "primary_hook_fires.tsv")\n',
         'FIRES = os.path.join(HERE, "primary_hook_fires.tsv")\n'
         '# The user\'s own fundamental hook, written at install, replaces the example line above; an empty file\n'
         '# means no line at all.\n'
         '_USER_HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "fundamental_hook.md")\n'
         'if os.path.isfile(_USER_HOOK):\n'
         '    with io.open(_USER_HOOK, encoding="utf-8") as _f:\n'
         '        _t = " ".join(_f.read().split())\n'
         '    LINE = ("[primary-hook] " + _t) if _t else ""\n'),
    ],
    # the Lean check: the maker's own project folder leaves the candidate list, and a setup failure names the
    # Lean kit (kits/lean); docs/BUILD_LOG.md, 3 December
    "framework/dreaming/lean_check.py": [
        (",\n                           Path.home() / 'phase_retrieval_omega/lean/omega_comb') if p]",
         ") if p]"),
        ("        print('SETUP_UNVERIFIED:', str(exc))\n",
         "        print('SETUP_UNVERIFIED:', str(exc))\n"
         "        if not _built(PROJECT):\n"
         "            print('The Lean check is not set up: brain.py kit setup lean (kits/lean/SETUP.md).')\n"),
    ],
    # off switches for four hooks that hold a stop or refuse a call and had none: a flag file beside the hook turns
    # it off (the maker's ruling, 3 December; docs/BUILD_LOG.md). The GPU refusal ships off: the install writes
    # GPU_REFUSAL_OFF unless the user asks for it.
    "framework/dreaming/verify_gate.py": [
        ('def main():\n    runtime = ',
         'def main():\n'
         '    if os.path.exists(os.path.join(HERE, "VERIFY_GATE_OFF")):    # the off switch\n'
         '        return\n'
         '    runtime = '),
    ],
    "framework/dreaming/voice_guard_hook.py": [
        ('def main():\n    try:\n        raw = sys.stdin.read()',
         'def main():\n'
         '    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VOICE_GUARD_OFF")):  # off switch\n'
         '        return\n'
         '    try:\n        raw = sys.stdin.read()'),
        ('or "\\\\{{BRAIN_NAME}}\\\\memory\\\\" in low or "\\\\{{BRAIN_NAME}}\\\\local\\\\runtime\\\\" in low):',
         'or "\\\\{{brain_name}}\\\\memory\\\\" in low or "\\\\{{brain_name}}\\\\local\\\\runtime\\\\" in low):'),
    ],
    "framework/dreaming/effort_guard.py": [
        ('def main():\n    if "--session-start" in sys.argv:',
         'def main():\n'
         '    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "EFFORT_GUARD_OFF")):  # off switch\n'
         '        return\n'
         '    if "--session-start" in sys.argv:'),
        ('model_reasoning_effort high, medium or low." % (',
         'model_reasoning_effort high, medium or low. A file named EFFORT_GUARD_OFF beside this hook turns the guard off." % ('),
        ('maxEffortLevel). Codex is not covered."',
         'maxEffortLevel). Codex is not covered. A file named EFFORT_GUARD_OFF beside this hook turns the guard off."'),
    ],
    "framework/dreaming/compute_sense.py": [
        ('        if _clause_is_local_gpu(clause, cwd):\n',
         '        if not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "GPU_REFUSAL_OFF")) \\\n'
         '                and _clause_is_local_gpu(clause, cwd):    # GPU_REFUSAL_OFF: the off switch\n'),
    ],
    # codex_profile_hooks.py ships (public in the same list) with an off switch like the other hooks that refuse a
    # call (the maker's ruling, 3 December): a flag file beside the hook turns it off
    "framework/dreaming/codex_profile_hooks.py": [
        ('def main():\n    if "--check" in sys.argv:',
         'def main():\n'
         '    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "CODEX_PROFILE_HOOKS_OFF")):  # off switch\n'
         '        return\n'
         '    if "--check" in sys.argv:'),
    ],
    # the dream's sync is given the live dreaming folder for its machinery mirror: dream_git_sync.ps1's
    # Sync-LocalMainToAdvertised falls back to %USERPROFILE%\.claude\dreaming, the creator's layout, when the caller
    # passes none (plan item 2 of 5 December; installer/schedulers/windows/README.md)
    # the landing tool's checks folder is the maker's own research folder; the package's is under ~/{{PROJECTS_DIR}}
    "framework/dreaming/math_transport_land.py": [
        ('CHECKS_DEFAULT = os.path.join(HOME, "research", "masters_projects", "checks")\n',
         'CHECKS_DEFAULT = os.path.join(HOME, "{{PROJECTS_DIR}}", "checks")\n'),
    ],
    "framework/dreaming/run_dream.ps1": [
        ("-MemoryDir $memLive -Logger ${function:Log}", "-MemoryDir $memLive -MachineryDir $base -Logger ${function:Log}"),
    ],
    # two comments that tied a date to a person (the no-names rule): the dates go, the rest stays
    "framework/dreaming/error_graph/hook.py": [
        ("(2 Dec 2026, hole #10 of the 1 Dec scan, ", "(hole #10 of a scan of the brain's least-used parts, "),
    ],
    "local/runtime/dreaming/DREAM_STEPS_OFF.txt": [
        ("Delete a line to switch the step back on. 25 Nov 2026, an agent, on ",
         "Delete a line to switch the step back on. Set on "),
    ],
    # landing a card on a fresh install (docs/BUILD_LOG.md, the card landing test): bin/ingest moves HOME to a
    # sandbox, so the integrator's fallback for the lexical prefilter never found the installed hooks' copy
    "tools/integrate_drafts.py": [
        ('    if not prefilter.exists():\n        prefilter = Path.home()',
         '    if not prefilter.exists():    # the installed hooks beside this brain (bin/ingest moves HOME to a sandbox)\n'
         '        prefilter = BUILD_ROOT / "local" / "runtime" / "dreaming" / "math_prefilter.py"\n'
         '    if not prefilter.exists():\n        prefilter = Path.home()'),
    ],
    # the package leaves out the codex prompts, cited_works.py and fpp_l2prime_kurtosis.py (docs/inventory/units.tsv:
    # LEAVE, "drop the left-out tools"), so the README stops describing them
    "tools/README.md": [
        (
         'The `codex_prompt_*.txt` files are the prompts the authoring lanes (algebra, analysis, geometry, topology) and the\n'
         'two review rounds were given. They refer to the inbox and to the bundle spec, which is now\n'
         '[../docs/adding-cards.md](../docs/adding-cards.md). They are kept as they were given, with Windows paths\n'
         '(`~\\math-brain-inbox\\...`); the inbox is now `brain-data/inbox` (or `MATH_BRAIN_INBOX`), so a prompt reused here\n'
         'needs its paths rewritten first.\n'
         '\n',
         ""),
        (
         '## For the public repository\n'
         '\n'
         '| script | what it does |\n'
         '|---|---|\n'
         '| `cited_works.py` | Collects every work cited by the papers in this repository (`.bib` files and bibliography lists) and writes [../docs/cited-works.md](../docs/cited-works.md). Bibliographic data only. |\n'
         '\n',
         ""),
        (
         '\n'
         '## A research measurement\n'
         '\n'
         '`fpp_l2prime_kurtosis.py` reproduces one measurement from the first-passage percolation campaign: the conditional\n'
         'kurtosis of the block-resampling increment in planar first-passage percolation, with U[1,2] weights on Z^2 and exact\n'
         'Dijkstra. At the sizes measured it saturates near 6.2 rather than growing. It is kept here so the ladder can be\n'
         'extended to larger boxes; nothing at the measured sizes bounds anything asymptotic.\n',
         ""),
    ],
    # a private plan path (docs/inventory/units.tsv: "drop the redo-plan paths"); the name rule had also rewritten the
    # name inside its file name, so it named a file that never existed
    "brain-data/README.md": [
        (" (plan: `~/research/masters_projects/brain_improvement/plans/2026-11-17_redo_on_creator_plan.md`)", ""),
    ],
    "brain-data/env.sh": [
        ('export PY313="/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"',
         'export PY313="{{PYTHON}}"    # the Python the installer ran with'),
        # the name rule rewrote a file name inside this comment, so it named a file that never existed; the
        # notes it pointed to do not ship
        (' (r3 table, fixes/creator/r3_math_store_write_path.md).', '.'),
    ],
    "brain-data/skills/digest/SKILL.md": [
        ('Below, `python3` means `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3`,',
         'Below, `python3` means `{{PYTHON}}` (the Python the brain was installed with),'),
        ('/brain-data/bin/ingest --only masters-brain` is the only way anything enters the store.\n',
         '/brain-data/bin/ingest --only masters-brain` is the only way anything enters the store. On Windows, and '
         'wherever bash is missing, `python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain.py ingest --only masters-brain` '
         'runs the same launcher, and `brain.py his <tool> ...` stands for `bin/his <tool> ...`.\n'),
    ],
    # the package leaves out these docs and the starter (inventory LEAVE): its copy links them upstream
    "docs/everything-is-a-node.md": [
        ("[build-your-own-brain.md](build-your-own-brain.md)",
         "[build-your-own-brain.md](https://github.com/{{UPSTREAM_OWNER}}/math-brain-public/blob/main/docs/build-your-own-brain.md)", 2),
        ("[brain-in-an-afternoon.md](brain-in-an-afternoon.md)",
         "[brain-in-an-afternoon.md](https://github.com/{{UPSTREAM_OWNER}}/math-brain-public/blob/main/docs/brain-in-an-afternoon.md)"),
        ("(../examples/field_brain_starter/hooks/compaction_hook.py)",
         "(https://github.com/{{UPSTREAM_OWNER}}/math-brain-public/blob/main/examples/field_brain_starter/hooks/compaction_hook.py)"),
        ("[TESTS.md](../TESTS.md)", "[TESTS.md](https://github.com/{{UPSTREAM_OWNER}}/math-brain-public/blob/main/TESTS.md)"),
    ],
    # the package leaves the supervisor's tests out (EXCLUDE), so its README does not name them
    "framework/fleet/supervisor/README.md": [
        ("    python -m unittest discover -s tests -v\n", ""),
    ],
    # the REM's Bash rules and header name the installer's Python, and the REM is told who its owner is
    "framework/dreaming/rem_dream.py": [
        ('PY3 = "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"\n',
         'PY3 = r"{{PYTHON}}"    # the Python the installer ran with (a Mac may have no python.org 3.13)\n'),
        ('"- The owner is the maker; refer to them',
         '"- The owner is your partner, the person this brain belongs to; refer to them'),
    ],
    # the placeholder-home scrub turns the fixture's home into "username", so the assertion names it
    "tests/test_requests.py": [
        ('    assert "someone" not in text and "example.org" not in text\n',
         '    assert "username" not in text and "example.org" not in text\n'),
    ],
    # the film craft files quoted one person's own words and choices (the maker's ruling, 6 Dec: strip them from the
    # package); the craft they teach stays
    "framework/filmbrain/craft/narration.py": [
        ('His standing complaint, 2026-09-04: the narration is "still not totally human\n'
         'sounding ... even having something sounding a little robotic is not good", and his\n'
         'hypothesis is that a deeper voice is easier to make human.\n',
         'The standing complaint about synthetic narration is that it does not sound fully\n'
         'human: even a little robotic is not good enough. One hypothesis is that a deeper\n'
         'voice is easier to make human.\n'),
        ('     "His hypothesis, 2026-09-04: \'the deeper the voice I think the easier it would be for us to make "\n'
         '     "it sound human.\' There are real reasons it might be true.',
         '     "The hypothesis: the deeper the voice, the easier it is to make it sound human. "\n'
         '     "There are real reasons it might be true.'),
    ],
    "framework/filmbrain/craft/tools_free.py": [
        ("Licence is recorded for every one, because he may sell what we make.\n",
         "Licence is recorded for every one, because what is made with them may be sold.\n"),
        ('"His standing narrator for everything spoken - novels, the Atlas, business documents. Chosen by "',
         '"The standing narrator for everything spoken. Chosen by "'),
        ('already defined. He declined a package "\n     "update, so any manim',
         'already defined. A package "\n     "update was declined, so any manim'),
    ],
    # agent_tools/math_sense.py, read from the working copy (WORKING_COPY): the maker's anchor list is cut (CUTS),
    # and the hook runs without one, as the framework's copy does
    "agent_tools/math_sense.py": [
        ('OURS_ANCHORS = re.compile("|".join(_ours_term_re(t) for t in sorted(OURS_ANCHOR_TERMS, key=len, reverse=True)),\n'
         '                          re.IGNORECASE)\n',
         'OURS_ANCHORS = (re.compile("|".join(_ours_term_re(t) for t in sorted(OURS_ANCHOR_TERMS, key=len, reverse=True)),\n'
         '                           re.IGNORECASE) if OURS_ANCHOR_TERMS else None)\n'),
        ("    if OURS_ANCHORS_ON and OURS_ANCHORS.search(prompt):\n",
         "    if OURS_ANCHORS_ON and OURS_ANCHORS is not None and OURS_ANCHORS.search(prompt):\n"),
    ],
    # the contract route named the maker's own folders: research is ~/{{PROJECTS_DIR}} (the install's
    # projects_folder answer, default "projects"), and the maker's workshop and package folders drop out (the maker's
    # ruling, 6 Dec: work on a fresh PC). The brain-for-all section still fires when a prompt names it.
    "framework/dreaming/canonical_route.py": [
        ("  brain-for-all  the session works in the brain-for-all folder, or the prompt names it.\n",
         "  brain-for-all  the prompt names it.\n"),
        ('BRAIN_ROOTS = (os.path.join(_H, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}"),\n'
         '               os.path.join(_H, "research", "masters_projects", "brain_improvement"))\n'
         'BFA_ROOTS = (os.path.join(_H, "research", "masters_projects", "brain-for-all"),)\n'
         'RESEARCH_ROOTS = (os.path.join(_H, "research"),)\n',
         'BRAIN_ROOTS = (os.path.join(_H, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}"),)\n'
         'BFA_ROOTS = ()\n'
         '# research projects live under ~/{{PROJECTS_DIR}} (the install\'s projects_folder answer)\n'
         'RESEARCH_ROOTS = (os.path.join(_H, "{{PROJECTS_DIR}}"),)\n'),
        ('    """The sections the session\'s folder calls for. brain-for-all and the brain workshop sit under ~/research but are\n'
         '    not research folders."""\n',
         '    """The sections the session\'s folder calls for. The brain\'s own folder is not a research folder, even under\n'
         '    the projects folder."""\n'),
        ('    check(folder_sections(os.path.join(home, "research", "masters_projects", "brain-for-all")) == ["bfa"],\n'
         '          "folder: brain-for-all calls for brain-for-all only (not research)")\n'
         '    check(folder_sections(os.path.join(home, "research", "masters_projects", "brain_improvement")) == ["brain"],\n'
         '          "folder: the brain workshop calls for brain work only (not research)")\n'
         '    check(folder_sections(os.path.join(home, "research", "masters_projects", "3d-ising-solution")) == ["research"],\n'
         '          "folder: a research project calls for research")\n'
         '    check(folder_sections(os.path.join(home, "research_notes_elsewhere")) == [] and folder_sections("/tmp") == [],\n',
         '    check(folder_sections(os.path.join(home, "{{PROJECTS_DIR}}", "example-project")) == ["research"],\n'
         '          "folder: a research project calls for research")\n'
         '    check(folder_sections(os.path.join(home, "{{PROJECTS_DIR}}_notes_elsewhere")) == [] and folder_sections("/tmp") == [],\n'),
        ('    check("research" not in prompt_sections("see ~/research/masters_projects/x and /Users/a/research/y") and\n'
         '          "bfa" not in prompt_sections("open ~/research/masters_projects/brain-for-all/README.md"),\n',
         '    check("research" not in prompt_sections("see ~/{{PROJECTS_DIR}}/research/x and /Users/a/research/y") and\n'
         '          "bfa" not in prompt_sections("open ~/{{PROJECTS_DIR}}/brain-for-all/README.md"),\n'),
        ('        ising = os.path.join(home, "research", "masters_projects", "3d-ising-solution")\n',
         '        ising = os.path.join(home, "{{PROJECTS_DIR}}", "example-project")\n'),
    ],
    # fix reports (installer/brain.py report; INSTALL.md, "Fix reports"): an agent that fixes a bug in a file the
    # brain came with runs brain.py report, which does what the user chose at install (off by default)
    "framework/bootstrap/templates/CLAUDE.template.md": [
        ("## Writing that leaves this machine must sound human — never like AI\n",
         "## AFTER FIXING A BUG IN A FILE THE BRAIN CAME WITH: a fix report\n"
         "\n"
         "When you find and fix a bug in a file this brain was installed with (its framework,\n"
         "runtime, tools or installer files; never a memory or a card), run\n"
         "`python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain.py report \"<short title>\" --file <the file>\n"
         "--error \"<the error text>\" --fix \"<what you changed>\" --details \"<what happened>\"`.\n"
         "It does what <PARTNER> chose at install: nothing when fix reports are off, a draft to\n"
         "show them in ask mode, a queued report in collect mode, a sent one in auto mode. A report\n"
         "becomes a public GitHub issue on the brain's package; the command scrubs paths, names and\n"
         "secret-looking lines and prints the text as it would go out. Never put a prompt, a\n"
         "transcript, a memory or a card's text in a report. In ask mode add `--yes` only after\n"
         "<PARTNER> said yes to that draft, and run `brain.py report send` only when they ask (in ask\n"
         "mode `brain.py report send --yes`, once they have read the queue it shows).\n"
         "\n"
         "## Writing that leaves this machine must sound human — never like AI\n"),
    ],
}


# Spans the package replaces, by marker: (start, end, new). The text from `start` (found exactly once) through the
# first `end` after it becomes `new`, so a list between the markers may grow or shrink; a marker that is not found
# stops the sync, as a patch that no longer fits does.
CUTS = {
    # the maker's anchor list, drawn from his own cards (docs/inventory/units.tsv: the list stays out; the package
    # ships the framework's empty list, which an install may fill from its own cards)
    "agent_tools/math_sense.py": [
        ("# MASTERS-BRAIN ANCHORS (", "\n)\n",
         "# THE INSTALL'S OWN ANCHORS (not in the creator's code). One more strong-anchor list: words and pairs of words\n"
         "# from this brain's own cards (titles, first aliases and statements) that are physics or research vocabulary, that\n"
         "# his lists do not admit, and that fire on none of a set of non-math prompts. The package ships it empty; an install\n"
         "# may fill OURS_ANCHOR_TERMS from its own store. A term matches as whole words, a space or a hyphen between its\n"
         "# words, a plural ending allowed. MATHBRAIN_OURS_ANCHORS=0 turns the list off.\n"
         "OURS_ANCHORS_ON = os.environ.get(\"MATHBRAIN_OURS_ANCHORS\", \"1\").strip().lower() not in (\"0\", \"off\", \"false\", \"\")\n"
         "OURS_ANCHOR_TERMS = ()   # empty in the package: an install may fill it from its own cards\n"),
    ],
}

# Source files read as they are on disk even when the source repository has changes to them not committed (the
# sync otherwise takes the committed version): the live math hook is never committed on purpose, and the package
# takes its working copy, cut and patched as above (the maker's ruling, 6 Dec: ship a cleaner copy).
WORKING_COPY = {"agent_tools/math_sense.py"}

# Keys of the source's session environment that stay out of installer/settings_env.json: the maker's math-hook
# experiment switches and research populations (docs/INVENTORY.md: the MB_OPT_* switches ship off, the term lists
# empty; the shipped store has none of these populations)
ENV_LEFT_OUT = {"MB_OPT_RECALL_TOP", "MB_OPT_STAVSKAYA", "MB_OPT_STORE_ROUTE", "MB_POINTER_OPTS",
                "MATHBRAIN_LEAD_POPULATIONS",
                # the maker's own repositories and machines, which the push guard keeps private text out of
                "PW1K_PRIVATE_REPOS", "PW1K_PRIVATE_HOSTS"}

# Keys of the source's session environment that ship (tokenized). A key in neither set stops the sync with its name:
# a deny-list alone let the maker's hostnames and private repositories into settings_env.json on 6 Dec, with the
# label check reading clean, so every new key is classified by hand before it can ship (7 Dec 2026).
ENV_SHIPPED = {"BRAIN_HOOKS", "BRAIN_SLUG", "COMPACT_NO_SPAWN", "MATHBRAIN_BUILD_SRC", "MATHBRAIN_ENUM_MIN_SHARE",
               "MATHBRAIN_SRC", "MATHBRAIN_STORE", "MATH_RECALL_SPAWN", "OUTER_COMPACT"}

# Scheduled jobs that do not ship as they are: the cluster watcher becomes part of the cluster kit.
JOBS_LEFT_OUT = {"local.brain.amarelwatch.plist"}

# Files the package leaves out, with the reason. Test fixtures that hold made-up secrets (to test the scanners and
# sanitizers) would stop every push of this repository at the secret scan.
EXCLUDE = {
    "framework/resilience/tests/test_sanitized_snapshot.py": "fixture secrets; the disaster backup ships not set up",
    "framework/workspace/global_workspace/tests/test_workspace.py": "fixture secrets",
    "framework/fleet/supervisor/tests/test_supervisor.py": "fixture secrets; the fleet supervisor ships not set up",
    "brain-data/tools/test_ghdata_hooks.py": "fixture secrets; ghdata ships as a kit, not set up",
    "framework/dreaming/core_steer_selftest.py": "needs core_steer.py, a Windows-only daemon that does not ship",
    "local/runtime/wake_brain.ps1": "rendered by framework/bootstrap/install.py from hooks/wake_brain.template.ps1; a shipped copy made the installer write the template to wake_brain.ps1.new, which nothing promotes",
    "local/runtime/brain_startup.md": "rendered by framework/bootstrap/install.py from hooks/brain_startup.template.md with the install's Python; the shipped copy named one machine's interpreter path",
}


# Folders that ship as a kit (kits/<name>, installed by `brain.py kit setup <name>`, not set up until its site file is
# filled), so the brain's own copies stay out of brain/.
KIT_OWNED = {
    "tools/ghdata/": "ships as the ghdata kit",
    "brain-data/hooks/ghdata/": "ships as the ghdata kit",
    "brain-data/skills/ghdata/": "ships as the ghdata kit",
}


# Files the package carries in its own version, which the sync never overwrites: the fleet supervisor's Mac port
# (kits/fleet; docs/BUILD_LOG.md, 3 December). A change in the source to one of these is read and carried over by hand.
PACKAGE_OWN = {
    "framework/fleet/supervisor/supervisor.py": "the Mac port (kits/fleet)",
    "framework/fleet/supervisor/integration_probe.py": "the Mac port (kits/fleet)",
    "framework/dreaming/push_reminder.py": "the live copy's routing text is the owner's own (his mirrors and names); the package says push each repository to its own remote and names <brain>/PUSH_ROUTING.md",
    "framework/dreaming/brain_graph_dial.json": "a new install starts the graph lane at 0 (the creator's answer, 13 Dec 2026); the source brain's dial stays at 0.1",
    "framework/dreaming/hook_dispatch_list.json": "wires recognize_on_read and running_script_edit_guard as the framework's public template does (13 Dec 2026); the source brain's own list does not yet. Carry other changes over by hand",
    "framework/dreaming/literature_to_drafts.py": "the creator's inbox split (13 Dec 2026), with the package's brain-data/inbox as the default root; the source brain does not have it yet",
    "framework/dreaming/literature_license.py": "the creator's inbox split (13 Dec 2026), with the package's brain-data/inbox as the default root; the source brain does not have it yet",
    "framework/dreaming/fetch_prompt_shards.py": "the creator's fail-closed fetch and safe refresh (13-14 Dec 2026), with the package's paths and checkout guard; the source brain does not have it yet",
    "framework/dreaming/shard_prompt_archive.py": "the creator's verified union (14 Dec 2026), with the package's paths; the source brain does not have it yet",
    "tools/import_store.py": "the creator's copy with public-import activation (13 Dec 2026); brain.py cards keeps its own local_store activation",
    "framework/dreaming/paper_acknowledgment.txt": "the package's own fixed acknowledgment (the maker's ruling, 7 Dec 2026): brain-for-all and the two people who built it, not the source brain's sentence",
}
# The paper-writing hooks: the source's copies carry the original author's grant numbers, journal records and paper
# title; the package's copies are neutral and read the user's own grants from PW_ENDED_GRANTS and PW_STANDING_FUNDERS.
for _f in ("PAPER_RULES.md", "PW1K_RULES.md", "pw1k_detect.py", "pw1k_rules.py", "pw_core.py", "pw_hooks.py", "pw_run.py"):
    PACKAGE_OWN["framework/paper_writing_hooks/" + _f] = "neutral copy: no grant numbers, journal records or paper title"


def patch(rel, text):
    # the inventory spells some paths in lower case (skill.md for SKILL.md); this disk and NTFS ignore case.
    # A patch is (old, new), where old must be found once, or (old, new, n), where it must be found exactly n times
    # and every one is replaced.
    key = rel.replace(os.sep, "/").lower()
    for start, end, new in next((v for k, v in CUTS.items() if k.lower() == key), []):
        i = text.find(start)
        j = text.find(end, i + len(start)) if i >= 0 else -1
        if i < 0 or j < 0 or text.count(start) != 1:
            raise SystemExit("CUT NO LONGER FITS: %s: %r found %d times, end %r %s"
                             % (rel, start[:60], text.count(start), end, "found" if j >= 0 else "not found"))
        text = text[:i] + new + text[j + len(end):]
    for p in next((v for k, v in PATCHES.items() if k.lower() == key), []):
        old, new, n = (p + (1,))[:3]
        if text.count(old) != n:
            raise SystemExit("PATCH NO LONGER FITS: %s: %r found %d times, expected %d"
                             % (rel, old[:60], text.count(old), n))
        text = text.replace(old, new)
    return text


def committed_text(source, rel):
    """The file as committed in the source repository that holds it (brain-data has its own)."""
    repo, r = source, rel.replace(os.sep, "/")
    if r.startswith("brain-data/"):
        repo, r = os.path.join(source, "brain-data"), r[len("brain-data/"):]
    p = subprocess.run(["git", "-C", repo, "show", "HEAD:" + r], capture_output=True)
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


MONTHS = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
PERSON_DATE = re.compile(r"\b[Tt]he (?:maker|creator)(?:'s)?[^.\n]{0,25}\b\d{1,2} %s|\b\d{1,2} %s[a-z]*"
                         r"(?: 20\d\d)?[^.\n]{0,20}\b[Tt]he (?:maker|creator)\b" % (MONTHS, MONTHS))


def name_rules(path):
    """Names to roles, from a local file of 'kind|literal' lines that never enters a repository (kind: maker,
    creator, maker_account, creator_account, family). The published script holds no name."""
    out = []
    try:
        lines = io.open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return out
    pairs = [l.split("|", 1) for l in lines if l.strip() and not l.startswith("#") and "|" in l]
    full = {}
    for k, v in pairs:
        full.setdefault(k.strip(), []).append(v.strip())
    fam = (full.get("family") or [""])[0]

    def role(word):
        def rep(m):
            s, e = m.string, m.start()
            head = s[max(0, e - 2):e]
            start = e == 0 or s[e - 1] == "\n" or head in (". ", "! ", "? ", '" ') or s[max(0, e - 1):e] in ("(", "*")
            return ("T" if start else "t") + "he " + word
        return rep
    for kind, word in (("maker", "maker"), ("creator", "creator")):
        for lit in sorted(full.get(kind, []), key=len, reverse=True):
            if fam:
                out.append((re.compile(r"\b%s(?:\s+\w+)?\s+%s\b" % (re.escape(lit), re.escape(fam))),
                            role(word), kind + " full name"))
            out.append((re.compile(r"\b%s\b" % re.escape(lit)), role(word), kind))
    for lit in full.get("maker_account", []):
        out.append((re.compile(re.escape(lit)), lambda m: "{{GH_OWNER}}", "maker account"))
    for lit in full.get("creator_account", []):
        out.append((re.compile(re.escape(lit)), lambda m: "{{UPSTREAM_OWNER}}", "creator account"))
    for lit in full.get("creator_ident", []):
        out.append((re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(lit)), lambda m: "_CREATOR_STANDARD",
                    "creator identifier"))
    for lit in full.get("creator_host", []):
        out.append((re.compile(r"\b%s\b" % re.escape(lit)), lambda m: "the creator's machine", "creator machine"))
    for lit in full.get("cluster_user", []):
        out.append((re.compile(r"\b%s\b" % re.escape(lit)), lambda m: "username", "cluster user"))
    # a name in lower case inside a file name or identifier ("redo_on_<name>_plan.md"): the role word, no article
    for kind in ("maker", "creator"):
        for lit in full.get(kind, []):
            out.append((re.compile(r"(?<![A-Za-z])%s(?![A-Za-z0-9])" % re.escape(lit.lower())),
                        (lambda w: lambda m: w)(kind), kind + " in a name"))
    # a date tied to a person: "(the maker, 1 Dec 2026 11:4x)", "the maker's yes of 25 Nov", "owner, 18 Nov 2026"
    out.append((re.compile(r"(\b(?:[Tt]he (?:maker|creator)|[Oo]wner)(?:'s)?(?: [a-z]+){0,2}?)"
                           r"(,? (?:of |on )?\d{1,2} %s[a-z]*(?:,? 20\d\d)?(?:(?: and| to|-)\s?\d{1,2}(?: %s[a-z]*)?(?: 20\d\d)?)?"
                           r"(?:,? \d{1,2}:\d[\dx])?)" % (MONTHS, MONTHS)),
                lambda m: m.group(1), "date tied to a person"))
    out.append((re.compile(r"\b\d{1,2} %s[a-z]*(?:,? 20\d\d)?(?:,? \d{1,2}:\d[\dx])?(,? \(?|,? [a-z]+ \()?"
                           r"((?:[Tt]he (?:maker|creator))(?:'s)?)\b" % MONTHS),
                lambda m: (m.group(1) or "").lstrip(", ") + m.group(2), "date tied to a person"))
    # ISO dates beside a role ("the maker, 2026-11-24:") and dates tied through a pronoun ("his order, 7 Oct 02:44")
    out.append((re.compile(r"(\b[Tt]he (?:maker|creator)(?:'s)?)(?:,? \d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d[\dx])?"
                           r"(?: \([^)]{0,30}\))?)"), lambda m: m.group(1), "date tied to a person"))
    out.append((re.compile(r"(\b(?:his|her|their) (?:order|orders|word|words|yes|go|rule|ask|request|directive))"
                           r"(?:,? (?:of |on )?\d{1,2} %s[a-z]*(?: 20\d\d)?(?:,? \d{1,2}:\d[\dx](?:-\d{1,2}:\d[\dx])?)?)"
                           % MONTHS), lambda m: m.group(1), "date tied to a person"))
    # agent session ids in notes (a runtime name, a dash and eight hex digits) say which session did something: "an agent"
    # fixture ids (one repeated digit, 1234abcd, 0000000x) stay, as the no-names checker allows them
    out.append((re.compile(r"\b(?:claude|codex|gemini)-(?!(?:([0-9a-f])\1{7}|1234abcd|0{7}[0-9a-f])\b)[0-9a-f]{8}(?:[0-9a-f-]{4,})?\b"), lambda m: "an agent",
                "agent session id"))
    # placeholder homes in docs and fixtures, spelled with the names the no-names checker allows
    out.append((re.compile(r"(?i)(\b[a-z]:[\\/]+Users[\\/]+|/home/)(someone|name)\b"),
                lambda m: m.group(1) + "username", "placeholder home"))
    out.append((re.compile(r"(\b[A-Za-z]--Users-)(someone|name)\b"), lambda m: m.group(1) + "username",
                "placeholder slug"))
    return out


def label_rules(source):
    sys.path.insert(0, os.path.join(source, "framework", "scripts"))
    import check_no_private_labels as c          # PRIVATE = the published shapes + the local rule files
    return [(re.compile(p) if isinstance(p, str) else p, what) for p, what in c.PRIVATE]


def labels_in(text, rules):
    hits = []
    for rx, what in rules:
        m = rx.search(text)
        if m:
            hits.append("%s (%s)" % (m.group(0)[:40], what))
    return hits


def disk_case(path):
    """The path as it is spelled on disk. A case-insensitive disk opens any spelling, and on a Mac os.path.realpath
    keeps the spelling it was given, so each part is looked up in its folder's listing."""
    head, parts = os.path.abspath(path), []
    while True:
        parent, name = os.path.split(head)
        if not name:
            break
        try:
            names = os.listdir(parent)
        except OSError:
            names = []
        if name not in names:
            same = [n for n in names if n.lower() == name.lower()]
            if len(same) == 1:
                name = same[0]
        parts.append(name)
        head = parent
    return os.path.join(head, *reversed(parts))


def source_of(row_path, source, home, canon):
    if not row_path.startswith("~/"):
        return None
    # the move table holds lower-case names, so the row is mapped as written and lower-cased (the disk is
    # case-insensitive here); the case that exists on disk is what is returned, so the uncommitted check, git show
    # and the file written into brain/ all use the source's own name
    for p in (row_path, canon(row_path), canon(row_path.lower())):
        a = os.path.join(home, p[2:])
        for cand in (a, a.replace("/brain/", "/Brain/", 1)):
            if os.path.isfile(cand):
                real = os.path.realpath(cand)
                return disk_case(real if real.lower() == cand.lower() else cand)
    return None


def rel_in_brain(path, source):
    # lower-cased on purpose: a row mapped through the move table comes back lower case, and on this disk
    # (case-insensitive) it is the same file; os.path.normcase does not fold case on a Mac
    s = (os.path.normcase(source) + os.sep).lower()
    q = os.path.normcase(path).lower()
    return path[len(s):] if q.startswith(s) else None


def git_dirty(repo_dir):
    r = subprocess.run(["git", "-C", repo_dir, "status", "--porcelain"], capture_output=True, text=True)
    return {l[3:].strip() for l in r.stdout.splitlines()} if r.returncode == 0 else set()


def git_head(repo_dir):
    r = subprocess.run(["git", "-C", repo_dir, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "?"


def drop_unshipped_hooks(text, shipped):
    """The source's dispatch list wires the maker's own hooks from brain-data/hooks (amarel, ghdata), which the package
    does not ship. Their entries go, so every hook in the package's list is one it carries and installs like the rest
    (the maker's ruling, 7 Dec 2026). shipped: package paths (brain-data/hooks/...) of the files in the package."""
    d = json.loads(text)
    n = 0
    for ev, groups in d.items():
        for g in groups:
            keep = []
            for h in g.get("hooks", []):
                names = [str(x).replace(chr(92), "/") for x in [h.get("command", "")] + list(h.get("args") or [])]
                hit = ["brain-data/hooks/" + x.split("/brain-data/hooks/", 1)[1] for x in names
                       if x.startswith("{{") and "/brain-data/hooks/" in x]
                if hit and not any(x in shipped for x in hit):
                    n += 1
                    continue
                keep.append(h)
            g["hooks"] = keep
        d[ev] = [g for g in groups if g.get("hooks")]
    return json.dumps(d, indent=2) + "\n", n


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    source = disk_case(os.path.abspath(os.path.expanduser(a.source)))
    home = os.path.expanduser("~")
    sys.path.insert(0, os.path.join(source, "framework", "brain_graph", "bin"))
    import moved_paths
    names = os.environ.get("BFA_NAME_RULES") or os.path.join(home, ".config", "brain-for-all", "names.local")
    rules, lab = token_rules(source, home) + name_rules(names), label_rules(source)
    dirty = {os.path.join(source, d) for d in git_dirty(source)} | \
            {os.path.join(source, "brain-data", d) for d in git_dirty(os.path.join(source, "brain-data"))}
    counts, rows, by_bucket, missing, differ, labelled, dated = {}, [], {}, 0, 0, 0, []
    with io.open(UNITS, encoding="utf-8") as f:
        units = list(csv.DictReader(f, delimiter="\t"))
    for u in units:
        b = u["bucket"]
        if b in ("LEAVE", "EMPTY"):
            continue
        by_bucket[b] = by_bucket.get(b, 0) + 1
        src = source_of(u["path"], source, home, moved_paths.canon_rel)
        rel = rel_in_brain(src, source) if src else None
        rec = {"path": u["path"], "bucket": b, "source": rel or "", "ran": "", "uncommitted": "", "labels": "",
               "dates": "", "status": ""}
        if not rel:
            rec["status"] = "no source file in the brain folder"
            missing += 1
            rows.append(rec)
            continue
        if rel.replace(os.sep, "/") in EXCLUDE:
            rec["status"] = "left out: " + EXCLUDE[rel.replace(os.sep, "/")]
            rows.append(rec)
            continue
        if rel.replace(os.sep, "/") in PACKAGE_OWN:
            rec["status"] = "package's own version kept: " + PACKAGE_OWN[rel.replace(os.sep, "/")]
            rows.append(rec)
            continue
        kit = [why for pre, why in KIT_OWNED.items() if rel.replace(os.sep, "/").startswith(pre)]
        if kit:
            rec["status"] = "left out: " + kit[0]
            rows.append(rec)
            continue
        if os.path.splitext(src)[1].lower() not in TEXT_EXT:
            # copied byte for byte when its row ships; a gzip file is read for private labels first
            hits = []
            if src.endswith(".gz"):
                import gzip
                try:
                    hits = labels_in(gzip.open(src).read().decode("utf-8", "replace"), lab)
                except (OSError, EOFError):
                    pass
            ships = b in SHIP or u["feature"] in SHIP_FEATURES
            if hits:
                rec["labels"] = "; ".join(hits)
                labelled += 1
            if ships and a.apply:
                if hits:
                    print("REFUSED: %s still carries %s" % (rel, rec["labels"]))
                    return 1
                dst = os.path.join(OUT, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
                rec["status"] = "binary, copied as is"
            else:
                rec["status"] = "binary, " + ("would be copied as is" if ships else "waits for its decision (%s)" % b)
            rows.append(rec)
            continue
        text = io.open(src, encoding="utf-8", errors="replace").read()
        if src in dirty and rel.replace(os.sep, "/") not in WORKING_COPY:
            committed = committed_text(source, rel)
            if committed is not None:
                text = committed
                rec["status"] = "committed version (working copy has changes)"
        base = tokenize(text, rules, counts)
        tok = patch(rel, base)
        if src.endswith((".sh", ".plist")):
            tok = PY_ORG.sub("{{PYTHON}}", tok)
        for fw, inst in INSTALLED.items():
            if rel.replace(os.sep, "/").startswith(fw + "/"):
                ip = os.path.join(source, inst, rel.replace(os.sep, "/")[len(fw) + 1:])
                if os.path.isfile(ip):
                    # compared with the framework file before the package's patches: the copy that ran never has them
                    itok = tokenize(io.open(ip, encoding="utf-8", errors="replace").read(), rules, {})
                    if itok != base:
                        rec["ran"] = os.path.relpath(ip, source)
                        differ += 1
                break
        if src in dirty:
            rec["uncommitted"] = "yes"
        hits = labels_in(tok, lab)
        pd = PERSON_DATE.findall(tok)
        if pd:
            rec["dates"] = len(pd)
            dated.append((rel, PERSON_DATE.search(tok).group(0)))
        if hits:
            rec["labels"] = "; ".join(hits)
            labelled += 1
        ships = b in SHIP or u["feature"] in SHIP_FEATURES
        if ships and a.apply:
            if hits:
                print("REFUSED: %s still carries %s" % (rel, rec["labels"]))
                return 1
            dst = os.path.join(OUT, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            io.open(dst, "w", encoding="utf-8", newline="").write(tok)
            rec["status"] = (rec["status"] + "; " if rec["status"] else "") + "copied"
        elif not ships:
            rec["status"] = "waits for its decision (%s)" % b
        rows.append(rec)
    # the dispatch list keeps only hooks whose brain-data/hooks script is in the package itself (a kit wires its own)
    dl = os.path.join(OUT, "framework", "dreaming", "hook_dispatch_list.json")
    if a.apply and os.path.isfile(dl):
        have = set()
        for dp, _, fns in os.walk(os.path.join(OUT, "brain-data", "hooks")):
            have |= {os.path.relpath(os.path.join(dp, fn), OUT).replace(os.sep, "/") for fn in fns}
        txt, n_dropped = drop_unshipped_hooks(io.open(dl, encoding="utf-8").read(), have)
        io.open(dl, "w", encoding="utf-8", newline="").write(txt)
        print("dispatch list: %d hook entries left out (their scripts are not in the package)" % n_dropped)
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with io.open(REPORT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        for r in rows:
            r["path"] = r["path"].replace(home, "~")
            w.writerow(r)
    # the environment the source brain's sessions run with (~/.claude/settings.json "env"), tokenized; install.py adds
    # each key the user's settings lack
    try:
        env = json.load(io.open(os.path.join(home, ".claude", "settings.json"), encoding="utf-8")).get("env") or {}
    except (OSError, ValueError):
        env = {}
    unclassified = sorted(k for k in env if k not in ENV_SHIPPED and k not in ENV_LEFT_OUT)
    if unclassified:
        print("REFUSED: settings environment key(s) not classified: %s (add each to ENV_SHIPPED or ENV_LEFT_OUT in "
              "installer/sync_from_source.py)" % ", ".join(unclassified))
        return 1
    env = {k: tokenize(str(v), rules, counts) for k, v in sorted(env.items()) if k in ENV_SHIPPED}
    hits = labels_in(json.dumps(env), lab)
    if hits:
        print("REFUSED: the settings environment still carries %s" % "; ".join(hits))
        return 1
    if a.apply:
        io.open(os.path.join(REPO, "installer", "settings_env.json"), "w", encoding="utf-8").write(
            json.dumps(env, indent=1, sort_keys=True) + "\n")
    print("settings environment keys: %d" % len(env))
    # the Mac's scheduled jobs: the source brain's launchd plists, tokenized, into installer/schedulers/launchd
    agents = os.path.join(home, "Library", "LaunchAgents")
    jobs_out = os.path.join(REPO, "installer", "schedulers", "launchd")
    jobs = sorted(f for f in (os.listdir(agents) if os.path.isdir(agents) else [])
                  if f.startswith("local.brain.") and f.endswith(".plist") and f not in JOBS_LEFT_OUT)
    py = re.compile(r"/Library/Frameworks/Python\.framework/Versions/[0-9.]+/bin/python3")
    for f in jobs:
        t = tokenize(io.open(os.path.join(agents, f), encoding="utf-8").read(), rules, counts)
        t = py.sub(lambda m: "{{PYTHON}}", t)
        hits = labels_in(t, lab)
        if hits:
            print("REFUSED: job %s still carries %s" % (f, "; ".join(hits)))
            return 1
        if a.apply:
            os.makedirs(jobs_out, exist_ok=True)
            io.open(os.path.join(jobs_out, f), "w", encoding="utf-8").write(t)
    print("launchd jobs: %d %s" % (len(jobs), "written" if a.apply else "to write"))
    print("source %s (framework %s, brain-data %s)" % (os.path.basename(source), git_head(source),
                                                        git_head(os.path.join(source, "brain-data"))))
    print("rows by bucket: %s" % ", ".join("%s %d" % kv for kv in sorted(by_bucket.items())))
    print("no source file: %d; the copy that ran differs from the framework file: %d; uncommitted: %d" %
          (missing, differ, sum(1 for r in rows if r["uncommitted"])))
    print("tokens put in: %s" % (", ".join("%s %d" % kv for kv in sorted(counts.items())) or "none"))
    print("files with a private label left after the tokens: %d" % labelled)
    print("files with a date still tied to a person: %d" % len(dated))
    for rel, ex in dated[:8]:
        print("  %s: %s" % (rel, ex[:90]))
    print("report: %s%s" % (os.path.relpath(REPORT, REPO), "" if a.apply else " (dry run: brain/ untouched)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
