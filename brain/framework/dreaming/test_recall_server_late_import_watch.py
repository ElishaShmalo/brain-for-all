"""The recall server's code watch must see an edit to a module first imported after the server started.

Runs code_changed on a Brain built without __init__ (no index load), with the server's folder pointed at a temp dir and
its log caught in memory. Control: when the late module is already in the watch's seen set, so watch_new never adds it,
the same edit goes unseen, so the test can fail."""
# Ported 30 Nov 2026: the watch is now watch_new() over self._seen (set in __init__, no off switch), so the bare Brain gets _seen and the control pre-seeds it.
if __name__ == "__main__" and __import__("sys").argv[1:2] in (["-h"], ["--help"]):
    print((__doc__ or "").strip() or "run with no arguments")
    raise SystemExit(0)

import importlib, os, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import brain_recall_server as brs


def bump(path):
    t = time.time() - 600   # an edit that is already quiet, so the server's quiet-file hold does not delay it
    os.utime(path, (t, t))


def run(switch):
    d = tempfile.mkdtemp()
    old_d, old_log = brs.D, brs.log
    brs.D = d
    logged = []
    brs.log = logged.append   # the real log is the server's own server.log beside the module
    sys.path.insert(0, d)
    try:
        start = os.path.join(d, "mod_at_start_%s.py" % switch)
        late = os.path.join(d, "mod_late_%s.py" % switch)
        open(start, "w").write("X = 1\n")
        open(late, "w").write("Y = 1\n")
        importlib.import_module("mod_at_start_%s" % switch)
        b = brs.Brain.__new__(brs.Brain)
        b.code = {start: os.stat(start).st_mtime_ns}
        b._held = None
        b._seen = set(sys.modules)                     # what __init__ sets after its own imports
        if switch == "0":
            b._seen.add("mod_late_%s" % switch)        # control: the late module counts as seen, so it is never added
        first = b.code_changed()                       # nothing edited yet
        importlib.import_module("mod_late_%s" % switch)  # imported inside a call
        second = b.code_changed()                      # first sight of the late module
        bump(late)
        third = b.code_changed()                       # the edit
        bump(start)
        fourth = b.code_changed()
        return first, second, third, fourth, late, start, logged
    finally:
        brs.D, brs.log = old_d, old_log
        sys.path.remove(d)


def test_late_import_edit_is_seen():
    first, second, third, fourth, late, start, logged = run("1")
    assert first is None and second is None
    assert third == late
    assert fourth in (late, start)
    assert any("mod_late_1.py" in m for m in logged)


def test_control_late_module_already_seen_misses_it():
    first, second, third, fourth, late, start, logged = run("0")
    assert first is None and second is None
    assert third is None
    assert fourth == start


if __name__ == "__main__":
    test_late_import_edit_is_seen()
    test_control_late_module_already_seen_misses_it()
    print("2/2 ok")
