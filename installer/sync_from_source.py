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
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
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
            ".yml", ".yaml", ".plist", ".tex", ".tsv", ".csv", ".html", ".js", ".css", ".xml", ".lean", ""}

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
    # hook approvals obey HOOK_ALLOW_ON on every system (the framework let every allow through on Windows);
    # docs/BUILD_LOG.md, 3 December
    "framework/dreaming/hook_dispatch.py": [
        ('allow_on = os.name == "nt" or os.path.exists(HOOK_ALLOW_ON)', 'allow_on = os.path.exists(HOOK_ALLOW_ON)'),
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
    ],
    "framework/dreaming/effort_guard.py": [
        ('def main():\n    if "--session-start" in sys.argv:',
         'def main():\n'
         '    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "EFFORT_GUARD_OFF")):  # off switch\n'
         '        return\n'
         '    if "--session-start" in sys.argv:'),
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
    "brain-data/env.sh": [
        ('export PY313="/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"',
         'export PY313="{{PYTHON}}"    # the Python the installer ran with'),
    ],
    "brain-data/skills/digest/SKILL.md": [
        ('Below, `python3` means `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3`,',
         'Below, `python3` means `{{PYTHON}}` (the Python the brain was installed with),'),
        ('/brain-data/bin/ingest --only masters-brain` is the only way anything enters the store.\n',
         '/brain-data/bin/ingest --only masters-brain` is the only way anything enters the store. On Windows, and '
         'wherever bash is missing, `python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain.py ingest --only masters-brain` '
         'runs the same launcher, and `brain.py his <tool> ...` stands for `bin/his <tool> ...`.\n'),
    ],
}


# Scheduled jobs that do not ship as they are: the cluster watcher becomes part of the cluster kit.
JOBS_LEFT_OUT = {"local.brain.amarelwatch.plist"}

# Files the package leaves out, with the reason. Test fixtures that hold made-up secrets (to test the scanners and
# sanitizers) would stop every push of this repository at the secret scan.
EXCLUDE = {
    "framework/resilience/tests/test_sanitized_snapshot.py": "fixture secrets; the disaster backup ships not set up",
    "framework/workspace/global_workspace/tests/test_workspace.py": "fixture secrets",
    "framework/fleet/supervisor/tests/test_supervisor.py": "fixture secrets; the fleet supervisor ships not set up",
    "brain-data/tools/test_ghdata_hooks.py": "fixture secrets; ghdata ships as a kit, not set up",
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
    out.append((re.compile(r"\b(?:claude|codex|gemini)-[0-9a-f]{8}(?:[0-9a-f-]{4,})?\b"), lambda m: "an agent",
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


def source_of(row_path, source, home, canon):
    if not row_path.startswith("~/"):
        return None
    # the move table holds lower-case names, so the row is mapped as written and lower-cased (the disk is
    # case-insensitive here; the case that exists on disk is what is returned)
    for p in (row_path, canon(row_path), canon(row_path.lower())):
        a = os.path.join(home, p[2:])
        for cand in (a, a.replace("/brain/", "/Brain/", 1)):
            if os.path.isfile(cand):
                return os.path.realpath(cand) if os.path.realpath(cand).lower() == cand.lower() else cand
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    source = os.path.abspath(os.path.expanduser(a.source))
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
            rec["status"] = "binary, copied as is"
            rows.append(rec)
            continue
        text = io.open(src, encoding="utf-8", errors="replace").read()
        if src in dirty:
            committed = committed_text(source, rel)
            if committed is not None:
                text = committed
                rec["status"] = "committed version (working copy has changes)"
        tok = patch(rel, tokenize(text, rules, counts))
        for fw, inst in INSTALLED.items():
            if rel.replace(os.sep, "/").startswith(fw + "/"):
                ip = os.path.join(source, inst, rel.replace(os.sep, "/")[len(fw) + 1:])
                if os.path.isfile(ip):
                    itok = tokenize(io.open(ip, encoding="utf-8", errors="replace").read(), rules, {})
                    if itok != tok:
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
    env = {k: tokenize(str(v), rules, counts) for k, v in sorted(env.items())}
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
