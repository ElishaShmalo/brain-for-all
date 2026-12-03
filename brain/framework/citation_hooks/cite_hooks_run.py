# -*- coding: utf-8 -*-
"""Runs the citation hooks C01..C26 on one hook payload (an agent, 11 Nov 2026, his 07:1x order; the credit
hooks C17..C26 an agent, his 14 Nov 23:34 order).

Wired in hook_dispatch_list.json on UserPromptSubmit and PreToolUse (Bash, PowerShell, Write, Edit, MultiEdit and the
browser tools). Reads the payload from stdin and prints what fires. Warns, never blocks.

    python cite_hooks_run.py --list       every hook: id, channels, title
    python cite_hooks_run.py --selftest   fire and quiet controls plus the cool-down; no state written
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import cite_hook_core as C  # noqa: E402


def _pre(cmd, tool="Bash", cwd=None, **extra):
    ti = {"command": cmd}
    ti.update(extra)
    p = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "session_id": "selftest"}
    if cwd:
        p["cwd"] = cwd
    return p


def _tool(tool, ti):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "session_id": "selftest"}


def _prompt(t):
    return {"hook_event_name": "UserPromptSubmit", "prompt": t, "session_id": "selftest"}


def selftest():
    tmp = tempfile.mkdtemp(prefix="cite_selftest_")
    paper = os.path.join(tmp, "p0072-ants").replace("\\", "/")
    plain = os.path.join(tmp, "notes").replace("\\", "/")
    os.makedirs(paper)
    os.makedirs(plain)
    with open(os.path.join(paper, "main.tex"), "w", encoding="utf-8") as f:
        f.write("\\documentclass{amsart}\n\\begin{document}\\end{document}\n")
    with open(os.path.join(plain, "README.md"), "w", encoding="utf-8") as f:
        f.write("notes\n")
    fire = [
        ("C01", _pre("cd " + paper + " && git push origin main")),
        ("C03", _pre("git push origin main", cwd=paper)),
        ("C16", _pre("cd ~/open-problems-repo && git add papers/p0072.tex && git push")),
        ("C01", _pre("gh release create v1 paper.pdf -R {{UPSTREAM_OWNER}}/p0245-cover-time")),
        ("C14", _pre("curl -X POST https://zenodo.org/api/deposit/depositions -H 'Authorization: Bearer $Z'")),
        ("C14", _pre("python ~/papers/zenodo_upload.py --all")),
        ("C14", _tool("mcp__claude-in-chrome__navigate", {"url": "https://zenodo.org/uploads/new", "tabId": 3})),
        ("C15", _tool("mcp__claude-in-chrome__navigate", {"url": "https://www.researchgate.net/upload", "tabId": 3})),
        ("C05", _tool("mcp__claude-in-chrome__computer", {"action": "left_click", "text": "researchgate.net Publish"})),
        ("C08", _tool("Write", {"file_path": "C:/p/refs.bib", "content": "@article{a, title={x}}"})),
        ("C07", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a", "new_string": "as in \\cite{kms}"})),
        ("C01", _prompt("open the zendo website, get a api key and push all of the new papers onto that website")),
        ("C02", _prompt("publish the p0245 paper on github and researchgate")),
        ("C10", _prompt("post the new paper to zenodo")),
        # his 14 Nov order: credit the mathematicians in development, writing and acknowledgment
        ("C17", _pre("python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/problem_recall.py P0072")),
        ("C19", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a",
                               "new_string": "\\begin{lemma}\\label{l1} x \\end{lemma}"})),
        ("C20", _tool("Write", {"file_path": "C:/p/main.tex", "content": "\\section{Introduction} The problem"})),
        ("C22", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a", "new_string": "\\begin{abstract} We"})),
        ("C24", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a",
                               "new_string": "\\section*{AI declaration} The proofs were drafted by"})),
        ("C25", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a",
                               "new_string": "\\section*{Acknowledgments} We thank"})),
        ("C26", _pre("cd " + paper + " && git push origin main")),
        ("C01", _pre("cd " + plain + " && cat > README.md <<'EOF'\nnotes\nEOF\ngit add main.tex README.md && git push")),
    ]
    quiet = [
        ("*", _pre("cd " + plain + " && git push origin main")),
        ("*", _pre("git push origin main", cwd=plain)),
        ("*", _pre("cat ~/papers/zenodo_upload.py")),
        ("*", _pre("grep -n zenodo ~/notes.md")),
        ("*", _pre("python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/brain.py remember zenodo_paper_x --desc 'posted the paper to zenodo'")),
        ("*", _pre("python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/citation_hooks/cite_hooks_run.py --selftest")),
        ("*", _tool("Write", {"file_path": "~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/citation_hooks/C99_x.py",
                              "content": "\\cite{x} zenodo researchgate"})),
        ("*", _tool("Write", {"file_path": "C:/p/main.tex", "content": "\\section{Intro} no references here"})),
        ("*", _tool("mcp__claude-in-chrome__navigate", {"url": "https://www.kaggle.com/competitions", "tabId": 3})),
        ("*", _prompt("keep working on the trading simulations")),
        ("*", _prompt("fire this every 3 minutes for the next 10 days. ... solve math problem, publish papers, solve kaggle")),
        ("*", _prompt("agents are working on improving the brian ... remove bugs, solve math problem, publish papers, solve "
                      "kaggle, solve bitxion, imprvoe trading simualtions, and so on. make youtubevideos")),
        ("*", _prompt("Stop hook feedback: post the paper to zenodo")),
        # a heredoc writing "papers" into a board row is not a paper being pushed (an agent, 11 Nov 08:2x)
        ("*", _pre("cd " + plain + " && cat > s.py <<'EOF'\nrow = 'final papers 15 Jan'\nEOF\npython s.py && git push origin main")),
        ("C14", _pre("cd " + paper + " && git push origin main")),
        ("C15", _tool("mcp__claude-in-chrome__navigate", {"url": "https://zenodo.org/uploads/new", "tabId": 3})),
        ("C16", _tool("mcp__claude-in-chrome__navigate", {"url": "https://www.researchgate.net/upload", "tabId": 3})),
        ("C03", _tool("Write", {"file_path": "C:/p/refs.bib", "content": "@article{a, title={x}}"})),
        ("*", _tool("Write", {"file_path": "C:/p/notes.md", "content": "## Introduction \\begin{lemma} acknowledgments"})),
        ("C24", _tool("Edit", {"file_path": "C:/p/main.tex", "old_string": "a", "new_string": "\\section{Introduction} x"})),
        ("C17", _tool("Write", {"file_path": "C:/p/main.tex", "content": "\\section*{Acknowledgments} We thank"})),
        ("*", _pre("python ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/math_recall.py 'spanning tree'")),
        ("*", _pre("cat > x.py <<'EOF'\nimport problem_recall\nEOF\necho problem_recall.py && grep problem_recall.py notes.md")),
        ("*", _pre("echo hi")),
        ("*", _prompt("hello")),
    ]
    hooks = C.load_hooks()
    ok = 10 <= len(hooks) <= 30
    print("loaded %d hooks %s" % (len(hooks), "ok" if ok else "WANT 10-30"))
    for want, p in fire:
        got, ch, _ = C.decide(p, hooks, now=1000.0, state={})
        ids = [h["id"] for h in got]
        good = want in ids
        ok &= good
        print("FIRE  %s %s ch=%s got=%s  %s" % (want, "ok  " if good else "MISS", ",".join(sorted(ch)), ",".join(ids),
                                                json.dumps(p)[:70]))
    for notwant, p in quiet:
        got, ch, _ = C.decide(p, hooks, now=1000.0, state={})
        ids = [h["id"] for h in got]
        good = (not ids) if notwant == "*" else (notwant not in ids)
        ok &= good
        print("QUIET %s %s ch=%s got=%s  %s" % (notwant, "ok  " if good else "LOUD", ",".join(sorted(ch)), ",".join(ids),
                                                json.dumps(p)[:70]))
    st = {}
    a, _, _ = C.decide(_pre("cd " + paper + " && git push"), hooks, now=1000.0, state=st)
    b, _, _ = C.decide(_pre("cd " + paper + " && git push"), hooks, now=1300.0, state=st)
    c, _, _ = C.decide(_pre("cd " + paper + " && git push"), hooks, now=1000.0 + 1900, state=st)
    cool = len(a) >= 10 and not b and len(c) >= 10
    print("COOLDOWN (silent on a second push within 10 min, all back after 30) %s  a=%d b=%d c=%d"
          % ("ok" if cool else "FAIL", len(a), len(b), len(c)))
    ok &= cool
    print("ALL PASS" if ok else "FAILED")
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--list" in sys.argv:
        for h in C.load_hooks():
            print("%s %-8s %-42s %s" % (h["id"], "MASSIVE" if h.get("massive") else "", ",".join(h["on"]), h["title"]))
        return
    raw = sys.stdin.read()
    out = C.run_payload(raw)
    if out:
        if os.name != "nt":  # the Mac has python3 only
            out = out.replace("python ~/", "python3 ~/")
        print(out)


if __name__ == "__main__":
    main()
