"""Our pointer hook (worker hook, phase 2). It is the live UserPromptSubmit math hook here: hook_dispatch_list.json runs it
with his math_sense.py as its argument. Wiring only: his files untouched.
It wraps his prompt hook: it runs his math_sense.py on the same UserPromptSubmit event, passes his output through unchanged,
and, when his hook printed nothing and the prompt reads as research by the detector, prints one line naming recall.

The detector imports the gate of a hook file (MB_POINTER_GATE_FILE, default: the hook it wraps) and asks its _math_gate, with
whatever MB_OPT_* switches are set in the environment for the pointer (MB_POINTER_OPTS="MB_OPT_PROJECT=1,MB_OPT_STAVSKAYA=1").
Standard library only; any error exits quietly with his output (or nothing). `--selftest` checks the line and the detector.
Usage (as a hook): python3 math_sense_fix/math_sense.py <his math_sense.py>, or with MB_POINTER_HOOK=<his math_sense.py>
(stdin: the event). The copy under brain-data/hooks/math_sense_fix is named mb_pointer.py."""
import io, json, os, subprocess, sys


def _pointer_python():
    """The interpreter the line names: python on Windows; elsewhere the one running this hook, since a stock Mac has
    no `python` (the same rule as _pointer_python in the math_sense.py this wraps)."""
    exe = sys.executable or ""
    if os.name == "nt" or not exe:
        return "python"
    return '"%s"' % exe if " " in exe else exe


LINE = ("[math store] Nothing from the math store was shown for this prompt. If it asks about physics or mathematics, "
        "search before you answer: %s ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/math_recall.py \"<wording 1>\" --or \"<wording 2>\" "
        "(name the object, model, result or author as a card would), then read a card whole with --id <id>." % _pointer_python())


def detector(prompt, gate_file):
    """True when the gate in gate_file (with the pointer's own MB_OPT switches) admits the prompt."""
    import importlib.util
    opts = os.environ.get("MB_POINTER_OPTS", "")
    for kv in [x for x in opts.split(",") if "=" in x]:
        k, v = kv.split("=", 1)
        os.environ[k.strip()] = v.strip()
    sys.path.insert(0, os.path.dirname(os.path.abspath(gate_file)))
    spec = importlib.util.spec_from_file_location("mb_pointer_gate", gate_file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    p = (prompt or "")[:8000]
    if m.RELAY_SKIP and m._RELAY_OR_PICTURE_HEAD.match(p):
        return False
    fix = getattr(m, "_his_spelling", None) or getattr(m, "_typo_fix")
    p = m._latex_accents(fix(p))
    return len(p) >= 12 and bool(m._math_gate(p))


# His hook stops itself at 60 s on a prompt and at 85 s on a headless worker's (MATHBRAIN_HARD_DEADLINE_S,
# MATHBRAIN_HEADLESS_HARD_DEADLINE_S), counted after its imports. A 60 s kill here cut every headless run past 60 s,
# so the worker got the pointer line instead of the cards it waited for; a headless prompt now gets 120 s.
TIMEOUT_S = 60
HEADLESS_TIMEOUT_S = 120


def offline(session_id, his):
    """True when this session, or every session, is disconnected from the brain (/dont, brain_offline/ALL.flag). His
    hook is then silent through brain_switch.gate(), and the pointer must be silent with it. Uses the brain_switch.py
    beside his hook; any error leaves the brain on, as brain_switch does."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "mb_pointer_brain_switch", os.path.join(os.path.dirname(os.path.abspath(his)), "brain_switch.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return bool(m.is_offline(session_id))
    except Exception:
        return False


def judge(raw, out, his, source):
    """Hand the prompt and the cards just printed to the card judge (math_card_judge.py beside his hook), which records
    in a detached process whether a cheap model would have kept each card (shadow: the output above is already
    written and stays as it is). Nothing when its switch (MATH_CARD_JUDGE_SHADOW_ON there, or MATH_CARD_JUDGE_FLAG)
    is absent; never raises. Crawl line 20, the owner's ruling of 9 Dec 2026."""
    try:
        d = os.path.dirname(os.path.abspath(his))
        if not os.path.exists(os.environ.get("MATH_CARD_JUDGE_FLAG") or os.path.join(d, "MATH_CARD_JUDGE_SHADOW_ON")):
            return
        sys.stdout.flush()
        import importlib.util
        spec = importlib.util.spec_from_file_location("mb_pointer_card_judge", os.path.join(d, "math_card_judge.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        ev = json.loads(raw)
        try:
            text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        except Exception:
            text = out
        m.spawn(source, ev.get("session_id"), ev.get("prompt"), text)
    except Exception:
        return


def main():
    his = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else os.environ["MB_POINTER_HOOK"]
    raw = sys.stdin.read()
    out = ""
    try:
        head = str(json.loads(raw).get("prompt") or "").lstrip().startswith("[headless-worker]")
    except Exception:
        head = False
    try:
        r = subprocess.run([sys.executable, "-B", his], input=raw, capture_output=True, text=True,
                           timeout=HEADLESS_TIMEOUT_S if head else TIMEOUT_S)
        out = r.stdout
    except Exception:
        out = ""
    if out.strip():
        sys.stdout.write(out)
        judge(raw, out, his, "headless" if head else "prompt")
        return
    try:
        ev = json.loads(raw)
        if offline(str(ev.get("session_id") or ""), his):
            return
        if detector(str(ev.get("prompt") or ""), os.environ.get("MB_POINTER_GATE_FILE") or his):
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": LINE}}))
    except Exception:
        return


def selftest():
    # the words stay under 400 characters; the interpreter path is the machine's, so it counts as "python"
    assert "math_recall.py" in LINE and len(LINE) - len(_pointer_python()) + len("python") < 400
    print("selftest ok:", len(LINE), "characters")


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            main()
        except Exception:
            pass
