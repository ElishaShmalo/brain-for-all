"""The brain's folders that moved on 29 Nov 2026 (22:33-22:41): an old path -> its place under the brain home.

The graph names a folder or file by its lower-case path under the home ("dir:~/.claude/dreaming"). Events captured
before the move carry the old names and events after it the new ones, so without this one folder would become two
nodes and its history would stop counting. canon_event() is applied wherever events are read (graph_store.build,
live_delta.read_events) and canon_abs() where a path becomes a name (extract_touch_events.path_nodes), so the store
holds one node per folder. ~/research/ghdata is not here: it was copied into the brain, not moved.
BRAIN_GRAPH_CANON=0 turns the mapping off."""
import os

_ON = os.environ.get("BRAIN_GRAPH_CANON", "1") != "0"
# Claude Code's folder rule: every character other than a letter, digit or "-" becomes "-" (install.py slug_for)
_SLUG = (os.environ.get("BRAIN_SLUG") or __import__("re").sub(r"[^A-Za-z0-9-]", "-", os.path.expanduser("~"))).lower()
_BH = "{{brain_parent}}/{{brain_name}}"
# old (under the home) -> new (under the home), lower case; the longest old prefix wins
MOVES = sorted([
    (".claude/dreaming", _BH + "/local/runtime/dreaming"),
    (".claude/brain_graph", _BH + "/local/runtime/brain_graph"),
    (".claude/compute", _BH + "/local/runtime/compute"),
    (".claude/fleet", _BH + "/local/runtime/fleet"),
    (".claude/brain_health", _BH + "/local/runtime/brain_health"),
    (".claude/brain_offline", _BH + "/local/runtime/brain_offline"),
    (".claude/compact_hooks", _BH + "/local/runtime/compact_hooks"),
    (".claude/compact_mac", _BH + "/local/runtime/compact_mac"),
    (".claude/day_cutover", _BH + "/local/runtime/day_cutover"),
    (".claude/mathbrain", _BH + "/local/runtime/mathbrain"),
    (".claude/brain_startup.md", _BH + "/local/runtime/brain_startup.md"),
    (".claude/wake_brain.py", _BH + "/local/runtime/wake_brain.py"),
    (".claude/wake_brain.ps1", _BH + "/local/runtime/wake_brain.ps1"),
    (".claude/hk_backups", _BH + "/local/runtime/hk_backups"),
    (".claude/math_sense_fix_backups", _BH + "/local/runtime/math_sense_fix_backups"),
    (".claude/port_mac_backups", _BH + "/local/runtime/port_mac_backups"),
    (".claude/projects/" + _SLUG + "/memory", _BH + "/memory"),
    ("brain/brain-data", _BH + "/brain-data"),
    ("brain-repo", _BH + "/local/brain-repo"),
    ("brain-views", _BH + "/local/brain-views"),
    ("brain/dream-class-inbox", _BH + "/local/inboxes/dream-class-inbox"),
    ("brain/dream-judged-inbox", _BH + "/local/inboxes/dream-judged-inbox"),
    ("brain/dream-reflex-inbox", _BH + "/local/inboxes/dream-reflex-inbox"),
    ("brain/memory-snapshots", _BH + "/local/snapshots/memory"),
    ("brain/store-snapshots", _BH + "/local/snapshots/store"),
    (".brain-framework", _BH + "/local/brain-framework"),
    ("brain-framework", _BH + "/local/framework-tree"),
    (".brain-resilience", _BH + "/local/brain-resilience"),
    (".cache/brain", _BH + "/local/cache"),
    (".agents", _BH + "/local/agents"),
    ("brain/amarel-agent", _BH + "/local/agents_work/amarel-agent"),
    ("brain/ghdata-agent", _BH + "/local/agents_work/ghdata-agent"),
    ("brain/audit-sample", _BH + "/local/agents_work/audit-sample"),
    ("lean_verify", _BH + "/local/lean_verify"),
    # the two links to the brain home, removed in the move
    ("math-brain-build", _BH),
    ("brain/math-brain-ours", _BH),
], key=lambda r: -len(r[0]))
PATH_KINDS = ("dir", "file", "repo", "proj")


def canon_rel(rel):
    """'~/<old>/rest' -> '~/<new>/rest' (lower-case names as the graph writes them); anything else unchanged."""
    if not _ON or not isinstance(rel, str) or not rel.startswith("~/"):
        return rel
    body = rel[2:]
    for old, new in MOVES:
        if body == old or body.startswith(old + "/"):
            return "~/" + new + body[len(old):]
    return rel


def canon_abs(low, home_low):
    """The same for a lower-case absolute path under the lower-case home."""
    if not _ON or not low.startswith(home_low + "/"):
        return low
    rel = canon_rel("~" + low[len(home_low):])
    return home_low + rel[1:]


def canon_id(kind, nid):
    """A node id of a path kind under its new name. A project is the first two folders under the home, as
    extract_touch_events names it, so a moved project id is cut back to that."""
    if kind not in PATH_KINDS or not isinstance(nid, str):
        return nid
    new = canon_rel(nid)
    if new is nid or new == nid:
        return nid
    if kind == "proj":
        new = "/".join(new.split("/")[:3])
    return new


def canon_event(e):
    """An event dict with its id renamed in place (and returned); a malformed event is returned untouched."""
    try:
        k, i = e.get("kind"), e.get("id")
        if k in PATH_KINDS:
            n = canon_id(k, i)
            if n != i:
                e["id"] = n
    except Exception:
        pass
    return e


def selftest():
    ok = True

    def check(name, cond):
        nonlocal ok
        ok = ok and bool(cond)
        print(("ok    " if cond else "FAIL  ") + name)

    check("dreaming folder", canon_id("dir", "~/.claude/dreaming") == "~/{{brain_parent}}/{{brain_name}}/local/runtime/dreaming")
    check("file under it", canon_id("file", "~/.claude/dreaming/brain.py") ==
          "~/{{brain_parent}}/{{brain_name}}/local/runtime/dreaming/brain.py")
    check("no partial-name match", canon_id("dir", "~/.claude/dreaming_old") == "~/.claude/dreaming_old")
    check("brain-repo not framework-tree", canon_id("dir", "~/brain-repo/x") == "~/{{brain_parent}}/{{brain_name}}/local/brain-repo/x")
    check(".brain-framework before brain-framework",
          canon_id("dir", "~/.brain-framework/runtime") == "~/{{brain_parent}}/{{brain_name}}/local/brain-framework/runtime")
    check("memory folder", canon_id("dir", "~/.claude/projects/%s/memory" % _SLUG) == "~/{{brain_parent}}/{{brain_name}}/memory")
    check("another project's memory untouched",
          canon_id("dir", "~/.claude/projects/%s-brain/memory" % _SLUG) == "~/.claude/projects/%s-brain/memory" % _SLUG)
    check("link alias", canon_id("file", "~/math-brain-build/src/math_brain/x.py") == "~/{{brain_parent}}/{{brain_name}}/src/math_brain/x.py")
    check("project cut to two folders", canon_id("proj", "~/.claude/dreaming") == "~/{{brain_parent}}/{{brain_name}}")
    check("ghdata copy not moved", canon_id("dir", "~/research/ghdata") == "~/research/ghdata")
    check("non-path kind untouched", canon_id("cmd", "~/.claude/dreaming") == "~/.claude/dreaming")
    check("absolute", canon_abs("/users/x/.claude/compute/a.json", "/users/x") ==
          "/users/x/{{brain_parent}}/{{brain_name}}/local/runtime/compute/a.json")
    e = {"kind": "dir", "id": "~/brain/brain-data/tools", "ts": 1.0}
    check("event renamed in place", canon_event(e)["id"] == "~/{{brain_parent}}/{{brain_name}}/brain-data/tools")
    check("malformed event survives", canon_event({"kind": "dir"}) == {"kind": "dir"})
    print("PASS - moved paths" if ok else "FAIL - moved paths")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(selftest() if "--selftest" in sys.argv else 0)
