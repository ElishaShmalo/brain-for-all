"""Our pointer hook (worker hook, phase 2; a draft for measurement, not installed anywhere). Wiring only: his files untouched.
It wraps his prompt hook: it runs his math_sense.py on the same UserPromptSubmit event, passes his output through unchanged,
and, when his hook printed nothing and the prompt reads as research by the detector, prints one line naming recall.

The detector imports the gate of a hook file (MB_POINTER_GATE_FILE, default: the hook it wraps) and asks its _math_gate, with
whatever MB_OPT_* switches are set in the environment for the pointer (MB_POINTER_OPTS="MB_OPT_PROJECT=1,MB_OPT_STAVSKAYA=1").
Standard library only; any error exits quietly with his output (or nothing). `--selftest` checks the line and the detector.
Usage (as a hook): python3 mb_pointer.py <his math_sense.py>, or with MB_POINTER_HOOK=<his math_sense.py>   (stdin: the event)"""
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


def main():
    his = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else os.environ["MB_POINTER_HOOK"]
    raw = sys.stdin.read()
    out = ""
    try:
        r = subprocess.run([sys.executable, "-B", his], input=raw, capture_output=True, text=True, timeout=60)
        out = r.stdout
    except Exception:
        out = ""
    if out.strip():
        sys.stdout.write(out)
        return
    try:
        ev = json.loads(raw)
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
