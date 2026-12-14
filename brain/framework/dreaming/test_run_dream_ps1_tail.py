"""test_run_dream_ps1_tail.py - every step of run_dream.py's TAIL either runs in run_dream.ps1 or is named here with
the reason it does not (9 Dec 2026). A Windows install dreams through run_dream.ps1, so a step added only to the Mac's
TAIL never ran there; this test fails on such a step until it is ported or listed below.

    python test_run_dream_ps1_tail.py [--ps1 RUN_DREAM.ps1] [--py RUN_DREAM.py]

 P1  each ported step is a RunPy call with the TAIL's script, arguments and cap (an argument the TAIL builds, such as
     a path, must be built in the ps1 too and end in the same file name)
 P2  the ported steps keep the TAIL's order, after the REM phase; the supersede merge comes before schema_supersede
 P3  the card pairs are proposed before the agenda is built (dream.py), as run_dream.py does
 P4  the reflex inbox merge comes before the instincts selftest and the compile, so a merged reflex is compiled that night
 P5  each step ported in the second round asks StepOff by its own name before its RunPy call (its DREAM_STEPS_OFF.txt
     switch, as on the Mac)
 C1  every other TAIL step runs in the ps1 under its script's name, or is in NOT_PORTED with a reason
 C2  every NOT_PORTED name is still a TAIL step (a stale entry is dropped, not kept)
 C3  no NOT_PORTED step's script is run in the ps1 after all (its reason would be wrong)
Nothing here runs PowerShell; it reads both files as text.
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ARGS = sys.argv[1:]


def arg(name, default):
    return os.path.abspath(ARGS[ARGS.index(name) + 1]) if name in ARGS else default


PS1 = arg("--ps1", os.path.join(HERE, "run_dream.ps1"))
PY = arg("--py", os.path.join(HERE, "run_dream.py"))

# the TAIL steps ported into run_dream.ps1, in TAIL order: the first eight on 9 Dec 2026 (the owner: "port them", and
# the drafter beside the judge), the nine held ones later that day at the owner's word (SECOND_ROUND)
SECOND_ROUND = ["reflex inbox merge", "supersession cascade", "project-memory hourly", "graph-fire recalibrate",
                "build_communities", "embedding generation prune", "checklist stale asks",
                "delegation hand-back harvest", "heed weekly report"]
PORTED = ["judged inbox merge", "prompt class inbox merge", "supersede inbox merge", "card links: check and land",
          "math transport judge", "math transport draft", "math transport draft health",
          "spread push archive", "math sidecar log trim"] + SECOND_ROUND

# TAIL steps that do not run in run_dream.ps1, each with the reason
NOT_PORTED = {
    "prompt shards fetch": "the Mac's partial prompt ledger only; the ps1 publishes its own shards",
    "math transport": "Windows runs it every 15 minutes from Task Scheduler (BrainMathTransport15m)",
    "embedding refresh": "Windows builds the embeddings in sidecar_refresh.ps1 (the brain-embeddingrefresh task)",
    "embedding publish": "Windows publishes them in sidecar_refresh.ps1",
    "reconsolidate": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "reactivation": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "schema_extract": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "link_audit": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "humility_check": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "ascii_lint": "SWS sleep stage: a Windows SWS dream's session runs it; dream_git_sync.ps1 too",
    "eval_recall_signals": "SWS sleep stage: a Windows SWS dream's session runs it (dream_prompt_sws.md)",
    "intentions age": "the ageing paragraph of dream_prompt_sws.md, done by a Windows SWS dream's session",
    "memory mirror commit": "the Mac twin of the ps1's own memory mirror (robocopy into the brain repo)",
}

fails, ran = [], []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    ran.append(what)
    if not ok:
        fails.append(what)


def _norm(p):
    return p.replace("\\", "/")


def _last_name(strings):
    """("path", the file name of the last string) for an argument that is built rather than written out."""
    return ("path", _norm(strings[-1]).split("/")[-1] if strings else None)


def _script(node):
    """The script a TAIL argv names: its first element when that is a string, else the last .py string inside it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    names = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and n.value.endswith(".py")]
    return names[-1] if names else ""


def _tail_arg(node):
    if isinstance(node, ast.Constant):
        return node.value
    return _last_name([n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)])


def tail_steps(src):
    """[(name, script, [args], cap or None)] in TAIL order. The script keeps its folder (graph_fire/recalibrate.py); an
    argument the TAIL builds reads as ("path", its last file name)."""
    tree = ast.parse(src)
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            consts[node.targets[0].id] = node.value
    out = []
    for el in consts["TAIL"].elts:
        if isinstance(el, ast.Name):
            el = consts.get(el.id)
        if not isinstance(el, ast.Tuple):
            continue
        name = el.elts[0].value
        argv = el.elts[1]
        script = _script(argv.elts[0]) if isinstance(argv, ast.List) and argv.elts else _script(argv)
        rest = [_tail_arg(e) for e in argv.elts[1:]] if isinstance(argv, ast.List) else []
        cap = el.elts[2].value if len(el.elts) > 2 and isinstance(el.elts[2], ast.Constant) else None
        out.append((name, _norm(script), rest, cap))
    return out


def base_name(script):
    return script.split("/")[-1]


CALL = re.compile(r"RunPy '([^']+)' @\(")
LITERAL = re.compile(r"^'((?:[^']|'')*)'$")


def _array_body(line, start):
    """The text of a PowerShell @( ... ) from start (just inside it) to its closing parenthesis, and what follows it."""
    depth, quote = 1, False
    for i in range(start, len(line)):
        ch = line[i]
        if quote:
            quote = ch != "'"
        elif ch == "'":
            quote = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return line[start:i], line[i + 1:]
    return None, None


def _split_top(body):
    """The elements of an array body: split on the commas outside quotes and parentheses."""
    parts, cur, depth, quote = [], "", 0, False
    for ch in body:
        if quote:
            quote = ch != "'"
        elif ch == "'":
            quote = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _resolve(elem, above):
    """A bare $variable is read as the last assignment to it above the call."""
    m = re.match(r"^\$(\w+)$", elem)
    if m:
        for ln in reversed(above):
            a = re.match(r"\s*\$%s\s*=\s*(.+)$" % re.escape(m.group(1)), ln)
            if a and not ln.lstrip().startswith("#"):
                return a.group(1)
    return elem


def _ps_arg(elem, above):
    m = LITERAL.match(elem)
    if m:
        return m.group(1).replace("''", "'")
    return _last_name(re.findall(r"'([^']*)'", _resolve(elem, above)))


def ps1_calls(text):
    """{name: (line, script, [args], cap or None)} for every RunPy call; the script is the last .py string in the
    array's first element (its folder kept), an argument written out is a string, one built is ("path", file name)."""
    out = {}
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        m = CALL.search(line)
        if not m or line.lstrip().startswith("#"):
            continue
        body, after = _array_body(line, m.end())
        if body is None:
            continue
        elems = _split_top(body)
        first = _resolve(elems[0], lines[:i - 1]) if elems else ""
        pys = [_norm(s) for s in re.findall(r"'([^']*)'", first) if s.endswith(".py")]
        script = pys[-1] if pys else ""
        args = [_ps_arg(e, lines[:i - 1]) for e in elems[1:]]
        cap = re.match(r"\s+(\d+)\b", after)
        out.setdefault(m.group(1), (i, script, args, int(cap.group(1)) if cap else None))
    return out


def line_of(text, pattern, comments=False):
    for i, line in enumerate(text.splitlines(), 1):
        if re.search(pattern, line) and (comments or not line.lstrip().startswith("#")):
            return i
    return None


def runs(script, text):
    return re.search(r"(?<![\w.])%s(?!\w)" % re.escape(base_name(script)), text) is not None


def main():
    src = open(PY, encoding="utf-8").read()
    ps = open(PS1, encoding="utf-8-sig").read()
    tail = tail_steps(src)
    by_name = {t[0]: t for t in tail}
    calls = ps1_calls(ps)
    bad = []
    for name in PORTED:
        t, c = by_name.get(name), calls.get(name)
        if not t or not c or c[1] != t[1] or c[2] != t[2] or c[3] != t[3]:
            bad.append("%s: TAIL %s, ps1 %s" % (name, t and t[1:], c and c[1:]))
    check(not bad, "P1 the %d ported steps match the TAIL's script, arguments and cap%s"
          % (len(PORTED), ("; " + "; ".join(bad)) if bad else ""))
    lines = [calls[n][0] for n in PORTED if n in calls]
    tail_order = [n for n, _, _, _ in tail if n in PORTED]
    rem = line_of(ps, r"# 2\. REM phase", comments=True)
    sup = calls.get("supersede inbox merge", (None,))[0]
    schema = line_of(ps, r"RunPy 'schema_supersede'")
    check(len(lines) == len(PORTED) and lines == sorted(lines) and tail_order == PORTED and rem is not None
          and min(lines) > rem and sup is not None and schema is not None and sup < schema,
          "P2 in the TAIL's order, after the REM phase (line %s), the supersede merge (line %s) before schema_supersede "
          "(line %s)" % (rem, sup, schema))
    prop = calls.get("card pairs (before the agenda)")
    agenda = line_of(ps, r"Join-Path \$base 'dream\.py'")
    check(prop is not None and prop[1] == "card_links.py" and prop[2] == ["propose"] and agenda is not None
          and prop[0] < agenda and "card_links.py\", \"propose\"" in src,
          "P3 card pairs proposed (line %s) before the agenda (line %s), as run_dream.py does"
          % (prop and prop[0], agenda))
    order = [calls.get(n, (None,))[0] for n in ("reflex inbox merge", "instincts selftest", "instincts compile")]
    check(None not in order and order == sorted(order),
          "P4 reflex inbox merge, instincts selftest, instincts compile at lines %s" % order)
    unswitched = []
    for name in SECOND_ROUND:
        at = calls.get(name, (None,))[0]
        off = line_of(ps, r"StepOff '%s'" % re.escape(name))
        between = [c[0] for n, c in calls.items() if n != name and off and at and off < c[0] < at]
        if at is None or off is None or off > at or between:
            unswitched.append(name)
    check(not unswitched and line_of(ps, r"^function StepOff\(") is not None,
          "P5 each of the %d second-round steps asks StepOff by its name first%s"
          % (len(SECOND_ROUND), (": not " + ", ".join(unswitched)) if unswitched else ""))
    missing = [n for n, script, _, _ in tail if n not in PORTED and n not in NOT_PORTED
               and not runs(script, ps)]
    check(not missing, "C1 every TAIL step runs in the ps1 or is named with a reason%s"
          % ((": unclassified " + ", ".join(missing)) if missing else " (%d steps, %d not ported)"
             % (len(tail), len(NOT_PORTED))))
    stale = [n for n in NOT_PORTED if n not in by_name]
    check(not stale, "C2 every NOT_PORTED name is a TAIL step%s" % ((": stale " + ", ".join(stale)) if stale else ""))
    there = [n for n in NOT_PORTED if n in by_name and runs(by_name[n][1], ps)]
    check(not there, "C3 no NOT_PORTED step runs in the ps1 after all%s" % ((": " + ", ".join(there)) if there else ""))
    print("FAIL" if fails else "PASS", "- %d controls, %d failed" % (len(ran), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in ARGS):
        print(__doc__)
        raise SystemExit(0)
    sys.exit(main())
