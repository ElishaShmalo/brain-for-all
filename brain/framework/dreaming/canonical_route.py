#!/usr/bin/env python3
"""canonical_route.py - say the part of the canonical contract that fits the situation.

WHY (2026-09-05, the creator). The canonical brain-improvement contract had no prompt-time route: a session opened with "keep
improving the brain" got twelve hooks' worth of context and not one line naming the contract. This hook runs the SAME
intent gate deliberate recall uses (brain._intent_gate_strength on the node's intent_gate in recall_policy.json), so
the two cannot drift apart.

(The maker, T-20261130-005: "great job. Implement it with the correct triggers"). This brain's own contract,
in sections, each with its own trigger:
  core           primary_hook.py says it: first prompt, after each compaction, then hourly.
  brain          the session works in the brain's folders, or the prompt asks to change the brain (the intent gate).
  brain-for-all  the session works in the brain-for-all folder, or the prompt names it.
  research       the session works in a research folder, or the prompt asks for research work (prove, derive ...).
A section is said once per session per 24 h and again after a compaction (SessionStart source "compact" clears the
session's marks). On SubagentStart the child gets the core and every section its parent session has been given or
its folder calls for, with the research section in its subagent wording (report a useful generalization up).
Every fire is logged to canonical_route_fires.tsv. Fail-safe silent on any error; honours the brain switch (/dont).
The sections' text is also the memory node canonical_brain_work_contract_2026_11_30.

    python canonical_route.py --selftest    the gate on the recall regression's fixtures (when the policy has the
                                            node), and the hook protocol (stdin JSON -> stdout) on temp state
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time

if any(a in ("-h", "--help") for a in sys.argv[1:]):
    # Discovery is not execution: this file does its work at module scope, so the
    # guard must come before the first statement that runs.
    print(__doc__ or os.path.basename(__file__))
    raise SystemExit(0)


DR = os.path.dirname(os.path.abspath(__file__))
if DR not in sys.path:
    sys.path.insert(0, DR)

NODE = "canonical_brain_work_contract_2026_11_30"
CONTRACT = "~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory/" + NODE + ".md"
STATE = os.environ.get("CANONICAL_ROUTE_STATE", os.path.join(DR, "canonical_route_state.json"))
FIRES = os.environ.get("CANONICAL_ROUTE_FIRES", os.path.join(DR, "canonical_route_fires.tsv"))
DEDUP_SECS = 24 * 3600
NOISE_PREFIXES = ("Diagnostic ping", "Your tool call was malformed", "[Request interrupted", "API Error")
# the harness delivers a subagent's hand-back, a peer message or a background job's notice as a prompt: it is not the
# owner asking for anything, and its text (paths, reports) must not trip a section (30 Nov: a hand-back quoting
# ~/research/... fired the research section)
HARNESS_RX = re.compile(r"^\s*(?:\[SYSTEM NOTIFICATION|Another Claude session sent a message|<(?:task-notification|"
                        r"agent-notification|cross-session-message|agent-message|system-reminder|local-command-stdout)"
                        r"(?=[\s/>]))")
PATH_RX = re.compile(r"\S*[/\\]\S*")

_CREATOR_STANDARD = ("the creator's math brain and framework are the standard: when our brain has a problem or a gap and his has "
         "something that fills it, implement his version, even if another method looks better. Exceptions only with "
         "the maker's approval.")
_RESEARCH_HEAD = ("Our research isn't only about solving problems; it's about building tools for mathematicians and "
                  "physicists. Always ask how a result generalizes, whether things we've seen connect into something "
                  "more general and powerful, and prefer attempts whose success would itself teach us something.")
SECTIONS = {
    "brain": "[contract: brain work] Everything must work on the Mac at least. " + _CREATOR_STANDARD,
    "bfa": "[contract: brain-for-all] Everything must run on both Mac and Windows. " + _CREATOR_STANDARD,
    "research": "[contract: research] " + _RESEARCH_HEAD + " That is where real research happens.",
}
# the maker, the subagent wording of the research section, his sentence verbatim
SUBAGENT_RESEARCH = ("[contract: research] " + _RESEARCH_HEAD + " If you find a generalization or methodology that is "
                     "useful make sure to report it to the agent above you. That is where real research happens.")
ORDER = ("brain", "bfa", "research")
_H = os.path.expanduser("~")
BRAIN_ROOTS = (os.path.join(_H, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}"),
               os.path.join(_H, "research", "masters_projects", "brain_improvement"))
BFA_ROOTS = (os.path.join(_H, "research", "masters_projects", "brain-for-all"),)
RESEARCH_ROOTS = (os.path.join(_H, "research"),)
BFA_RX = re.compile(r"(?i)\bbrain[\s_-]*for[\s_-]*all\b")
# a research ask: a verb of mathematical or physical work as a word (not "approve", "proofread")
RESEARCH_RX = re.compile(r"(?i)\b(prove|proving|proof|proofs|derive|derivation|theorem|lemma|conjecture|"
                         r"counterexample|simulate|simulation|simulations|numerics|numerically|estimate the exponent|"
                         r"critical exponent|phase transition|research)\b")


def _under(cwd, roots):
    try:
        c = os.path.realpath(os.path.expanduser(cwd or ""))
    except Exception:
        return False
    for r in roots:
        r = os.path.realpath(r)
        if c == r or c.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


def folder_sections(cwd):
    """The sections the session's folder calls for. brain-for-all and the brain workshop sit under ~/research but are
    not research folders."""
    out = []
    if _under(cwd, BRAIN_ROOTS):
        out.append("brain")
    if _under(cwd, BFA_ROOTS):
        out.append("bfa")
    if _under(cwd, RESEARCH_ROOTS) and not _under(cwd, BRAIN_ROOTS + BFA_ROOTS):
        out.append("research")
    return out


def prompt_sections(prompt):
    out = []
    if gate_strength(prompt) > 0:
        out.append("brain")
    words = PATH_RX.sub(" ", prompt)            # a folder name inside a path is not an ask
    if BFA_RX.search(words):
        out.append("bfa")
    if RESEARCH_RX.search(words):
        out.append("research")
    return out


def _read_stdin_json():
    try:
        buf = getattr(sys.stdin, "buffer", None)
        raw = buf.read() if buf is not None else sys.stdin.read().encode("utf-8", "surrogateescape")
        text = raw.decode("utf-8", "replace").lstrip("\ufeff")
        return json.loads(text) if text.strip() else {}
    except Exception:
        return None


_CONTRACTIONS = (("don't", "dont"), ("can't", "cant"), ("won't", "wont"), ("let's", "let us"), ("i'd", "i would"),
                 ("we'd", "we would"), ("you'd", "you would"))


def _no_referent(prompt: str) -> bool:
    """True only when the gate cannot fire: every positive path of brain._intent_gate_strength needs, after its own
    normalisation, "brain", one of the gate's ai_anchors or a term of a canonical group somewhere in the prompt.

    11 Nov 2026 (an agent): importing brain costs about 60 ms of every prompt and the gate 1 ms; about 60 pct of
    prompts hold none of those terms (his last 3,000: 1,975; none of them gates above 0). The terms come from the same
    recall_policy.json the gate reads, so they cannot drift; any trouble reading it answers False and the full gate runs.
    """
    try:
        path = os.environ.get("BRAIN_RECALL_POLICY", os.path.join(DR, "recall_policy.json"))
        with io.open(path, encoding="utf-8") as handle:
            nodes = json.load(handle)["nodes"]
        # 30 Nov: a policy with no gate for the contract (this brain's has {"nodes": {}}) made every prompt import
        # brain for an answer gate_strength gives as 0.0 without one; say so here instead
        if not isinstance(nodes, dict) or not ((nodes.get(NODE) or {}).get("intent_gate")):
            return True
        gate = nodes[NODE]["intent_gate"]
        terms = {"brain"} | {str(t).lower() for t in gate["ai_anchors"]}
        terms |= {str(t).lower() for group in gate["canonical_groups"] for t in group}
        norm = {str(k).lower(): str(v).lower() for k, v in gate.get("normalization_map", {}).items()}
        act = {str(k).lower(): str(v).lower() for k, v in gate.get("action_normalization", {}).items()}
        text = prompt.lower()
        for a, b in _CONTRACTIONS:
            text = text.replace(a, b)
        for token in re.findall(r"[a-z0-9]+", text):
            n = norm.get(token, token)
            if n in terms or act.get(n, n) in terms:
                return False
        return True
    except Exception:
        return False


def gate_strength(prompt: str) -> float:
    """The recall path's own intent gate on this prompt; 0.0 means silent."""
    if _no_referent(prompt):
        return 0.0
    try:
        import brain

        policy = brain._load_recall_policy()
        gate = (policy.get(NODE) or {}).get("intent_gate")
        if not gate:
            return 0.0
        return float(brain._intent_gate_strength(prompt, gate) or 0.0)
    except Exception:
        return 0.0                               # the folder and name triggers still run


def _load_state():
    try:
        return json.load(io.open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    except Exception:
        return {}


def _save_state(state, session):
    if not re.match(r"^[0-9a-f]{8}-", session or ""):
        return                                   # test fixtures (non-uuid sessions) never persist
    try:
        tmp = STATE + ".%d.tmp" % os.getpid()
        with io.open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(tmp, STATE)
    except Exception:
        pass


def _fresh(session: str, section: str, state: dict, now: float) -> bool:
    """True once per session and section per 24 h (keys "<session>|<section>"); records the mark in state."""
    if not session:
        return True
    key = "%s|%s" % (session, section)
    if now - float(state.get(key, 0)) < DEDUP_SECS:
        return False
    state[key] = now
    return True


def _given(session: str, state: dict, now: float):
    return [s for s in ORDER if now - float(state.get("%s|%s" % (session, s), 0)) < DEDUP_SECS]


def _log_fire(session: str, section: str, why: str, prompt: str = "") -> None:
    """time, session, section, why (folder / prompt / gate strength / subagent), a hash of the prompt (never its text)."""
    try:
        digest = hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:12] if prompt else "-"
        with io.open(FIRES, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%.0f\t%s\t%s\t%s\t%s\n" % (time.time(), session[:12], section, why, digest))
    except Exception:
        pass


def message(sections, subagent=False) -> str:
    lines = [SUBAGENT_RESEARCH if (subagent and s == "research") else SECTIONS[s] for s in sections]
    return "\n".join(lines) + "\n(the canonical contract, brain node %s; said once per session and after a " \
        "compaction)" % NODE


def _subagent(data: dict, session: str, state: dict, now: float) -> str:
    try:
        import primary_hook
        core = "[primary-hook] " + primary_hook.CORE + " " + primary_hook.SAVE
    except Exception:
        core = ""
    secs = set(_given(session, state, now)) | set(folder_sections(str(data.get("cwd") or "")))
    secs = [s for s in ORDER if s in secs]
    for s in secs:
        _log_fire(session, s, "subagent:%s" % str(data.get("agent_type") or "")[:30])
    parts = [p for p in (core, message(secs, subagent=True) if secs else "") if p]
    return "\n".join(parts)


def route(data: dict) -> str | None:
    """Return the injection text for this hook event, or None to stay silent."""
    if not isinstance(data, dict):
        return None
    event = data.get("hook_event_name")
    session = str(data.get("session_id") or "")
    now = time.time()
    if event == "SessionStart":
        if data.get("source") == "compact" and session:
            state = _load_state()
            for s in ORDER:
                state.pop("%s|%s" % (session, s), None)
            _save_state(state, session)
        return None
    if event == "SubagentStart":
        return _subagent(data, session, _load_state(), now) or None
    if event != "UserPromptSubmit":
        return None
    prompt = data.get("prompt", "") or ""
    if not prompt.strip() or prompt.lstrip().startswith(NOISE_PREFIXES) or HARNESS_RX.match(prompt):
        return None
    by_folder = folder_sections(str(data.get("cwd") or ""))
    by_prompt = prompt_sections(prompt)
    wanted = [s for s in ORDER if s in by_folder or s in by_prompt]
    if not wanted:
        return None
    state = {k: v for k, v in _load_state().items() if now - float(v) < DEDUP_SECS}
    fired = [s for s in wanted if _fresh(session, s, state, now)]
    if not fired:
        return None
    _save_state(state, session)
    for s in fired:
        _log_fire(session, s, "folder" if s in by_folder else "prompt", prompt)
    return message(fired)


def main() -> int:
    try:
        import brain_switch

        brain_switch.gate()
    except SystemExit:
        raise
    except Exception:
        pass
    data = _read_stdin_json()
    if data is None:
        return 0
    try:
        text = route(data)
    except Exception:
        return 0
    if text:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": data.get("hook_event_name") or "UserPromptSubmit", "additionalContext": text}},
            ensure_ascii=True))
    return 0


def _selftest() -> int:
    import subprocess
    import tempfile

    failures = []

    def check(condition, label):
        print(("  ok   " if condition else "  FAIL ") + label)
        if not condition:
            failures.append(label)

    # 1. The gate itself, on the recall regression's fixtures, when the policy carries this node's gate.
    try:
        import brain
        has_gate = bool(((brain._load_recall_policy() or {}).get(NODE) or {}).get("intent_gate"))
    except Exception:
        has_gate = False
    if not has_gate:
        print("  SKIP gate: recall_policy.json has no intent_gate for %s yet (folder and name triggers still run)" % NODE)
    else:
        import recall_policy_regression as reg
        pos = {q: gate_strength(q) for q in reg.POSITIVES}
        neg = {q: gate_strength(q) for q in reg.NEGATIVES}
        hits = sum(1 for s in pos.values() if s > 0)
        check(hits == len(pos), "gate: all %d recall positives route (%d did)" % (len(pos), hits))
        loud = [q for q, s in neg.items() if s > 0]
        check(not loud, "gate: all %d recall negatives stay silent (loud: %s)" % (len(neg), loud))
        quiet = [
            "keep working on the Bastogne documentary and open a chrome window",
            "how much cpu are we using right now",
            "what did the brain say about the rebalancing clock yesterday",
            "explain how the brain's recall works, no changes",
        ]
        loud2 = [q for q in quiet if gate_strength(q) > 0]
        check(not loud2, "gate: owner-shaped non-brain-change prompts stay silent (loud: %s)" % loud2)

    # 2. Triggers without the gate.
    home = os.path.expanduser("~")
    check(folder_sections(os.path.join(home, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local")) == ["brain"],
          "folder: the brain home calls for brain work")
    check(folder_sections(os.path.join(home, "research", "masters_projects", "brain-for-all")) == ["bfa"],
          "folder: brain-for-all calls for brain-for-all only (not research)")
    check(folder_sections(os.path.join(home, "research", "masters_projects", "brain_improvement")) == ["brain"],
          "folder: the brain workshop calls for brain work only (not research)")
    check(folder_sections(os.path.join(home, "research", "masters_projects", "3d-ising-solution")) == ["research"],
          "folder: a research project calls for research")
    check(folder_sections(os.path.join(home, "research_notes_elsewhere")) == [] and folder_sections("/tmp") == [],
          "folder: a sibling name and /tmp call for nothing")
    check("bfa" in prompt_sections("how is brain-for-all coming along") and
          "bfa" in prompt_sections("the Brain For All package"), "prompt: brain-for-all by name")
    check("research" in prompt_sections("prove the lemma for the spin chain") and
          "research" not in prompt_sections("please approve this and proofread the memo"),
          "prompt: a research verb as a word, not inside approve/proofread")
    check("research" not in prompt_sections("see ~/research/masters_projects/x and /Users/a/research/y") and
          "bfa" not in prompt_sections("open ~/research/masters_projects/brain-for-all/README.md"),
          "prompt: a folder name inside a path is not an ask")

    # 3. The hook protocol end to end: stdin JSON -> stdout JSON, dedupe, compaction reset, subagent, temp state.
    with tempfile.TemporaryDirectory(prefix="canonical_route_selftest_") as tmp:
        env = dict(os.environ)
        env["CANONICAL_ROUTE_STATE"] = os.path.join(tmp, "state.json")
        env["CANONICAL_ROUTE_FIRES"] = os.path.join(tmp, "fires.tsv")
        env["PYTHONIOENCODING"] = "utf-8"

        def run(payload):
            proc = subprocess.run([sys.executable, "-s", os.path.abspath(__file__)],
                                  input=json.dumps(payload).encode("utf-8"),
                                  capture_output=True, env=env, timeout=60)
            out = proc.stdout.decode("utf-8", "replace").strip()
            return proc.returncode, (json.loads(out) if out else None)

        def ctx(out):
            return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")

        session = "0123abcd-selftest-0000-0000-000000000000"
        ising = os.path.join(home, "research", "masters_projects", "3d-ising-solution")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": ising,
                         "prompt": "keep going on the transfer matrix"})
        c = ctx(out)
        check(code == 0 and "[contract: research]" in c and NODE in c and "report it to the agent above" not in c,
              "hook: a research folder gives the research section, session wording")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": ising,
                         "prompt": "and the next step"})
        check(code == 0 and out is None, "hook: the same section is silent the second time in a session")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": ising,
                         "prompt": "how does this compare with brain-for-all"})
        c = ctx(out)
        check(code == 0 and "[contract: brain-for-all]" in c and "[contract: research]" not in c,
              "hook: a new section fires alone when its trigger first appears")
        code, out = run({"hook_event_name": "SubagentStart", "session_id": session, "cwd": ising,
                         "agent_type": "general-purpose", "agent_id": "a1"})
        c = ctx(out)
        check(code == 0 and out["hookSpecificOutput"]["hookEventName"] == "SubagentStart" and "[primary-hook]" in c
              and "report it to the agent above you" in c and "[contract: brain-for-all]" in c,
              "subagent: core, the parent's sections, research in its subagent wording")
        code, out = run({"hook_event_name": "SessionStart", "session_id": session, "source": "compact", "cwd": ising})
        check(code == 0 and out is None, "compaction: silent itself")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": ising,
                         "prompt": "continue"})
        check(code == 0 and "[contract: research]" in ctx(out), "compaction: the folder's section is said again after it")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "abcd0123-other-0000-0000-000000000000",
                         "cwd": "/tmp", "prompt": "Build a sales dashboard for the restaurant"})
        check(code == 0 and out is None, "hook: an unrelated prompt in an unrelated folder is silent")
        code, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "abcd0123-hand-0000-0000-000000000000",
                         "cwd": "/tmp", "prompt": "Another Claude session sent a message:\n<agent-message from=\"x\">"
                         "prove the lemma for brain-for-all</agent-message>"})
        check(code == 0 and out is None, "hook: a relayed agent message is not an ask")
        code, out = run({"hook_event_name": "PreToolUse", "session_id": "abcd0123-tool-0000-0000-000000000000",
                         "cwd": ising, "tool_input": {"command": "prove it"}})
        check(code == 0 and out is None, "hook: a tool event is never routed")
        proc = subprocess.run([sys.executable, "-s", os.path.abspath(__file__)], input=b"{not json",
                              capture_output=True, env=env, timeout=60)
        check(proc.returncode == 0 and not proc.stdout.strip(), "hook: malformed stdin is silent and exits 0")
        fires = (io.open(env["CANONICAL_ROUTE_FIRES"], encoding="utf-8").read().splitlines()
                 if os.path.exists(env["CANONICAL_ROUTE_FIRES"]) else [])
        check(len(fires) == 5 and all(f.count("\t") == 4 for f in fires),
              "log: one five-field row per section fired (%d rows)" % len(fires))
    print("selftest: %d failure(s)" % len(failures))
    return 3 if failures else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(_selftest())
    sys.exit(main())
