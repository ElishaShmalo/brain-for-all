"""Controls for spread_recall's description cache (_desc_from_file, _desc_flush).

 D1 a first lookup reads the file's description and records it
 D2 with the prompt's shared folder read in _MEM_STATS, a cached entry is answered without calling os.stat
 D3 a shared stat that differs from the recorded one reads the file again
 D4 SPREAD_DESC_CACHE=0 reads the file even over a matching cached entry, and records nothing
 D5 the flush merges into entries another process wrote since this one read the file
 D6 a file missing from _MEM_STATS falls back to os.stat (and a missing file gives "")
 D7 a later process answers from the flushed file without opening the memory file

    python test_desc_cache_stats.py      (a second; ALL PASS at the end)
"""
# Ported 30 Nov 2026: same checks on the live cache (_DESC_DISK, _desc_flush, a pickle under spread_graph_cache), which replaced _FDESC; its only switch is SPREAD_DESC_CACHE=0 (no SPREAD_DESC_STATS).
if "-h" in __import__("sys").argv[1:] or "--help" in __import__("sys").argv[1:]:
    print((__doc__ or "").strip() or "usage: python %s" % __import__("os").path.basename(__file__))
    raise SystemExit(0)
import os
import pickle
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="desc_cache_")
os.environ["HOME"] = os.environ["USERPROFILE"] = TMP
os.environ.pop("SPREAD_DESC_CACHE", None)
import spread_recall as sr

results = []


def check(ok, what):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + what)


mem = os.path.join(TMP, "memory")
os.makedirs(mem)
sr.MEM = mem
# the module's own path is spread_graph_cache/ beside it, the live cache; its exit flush reads this name when it runs
sr.DESC_CACHE = os.path.join(TMP, "spread_graph_cache", "desc_cache.pickle")


def write(slug, desc):
    with open(os.path.join(mem, slug + ".md"), "w", encoding="utf-8") as fh:
        fh.write('---\nname: %s\ndescription: "%s"\n---\nbody\n' % (slug, desc))
    s = os.stat(os.path.join(mem, slug + ".md"))
    return (s.st_size, s.st_mtime_ns)


def fresh():
    """What a new hook process starts with: nothing read from disk yet, nothing new to save."""
    sr._DESC_DISK = None
    sr._DESC_NEW.clear()


try:
    st_a = write("alpha", "first note")
    st_b = write("beta", "second note")
    fresh()
    sr._MEM_STATS = None
    check(sr._desc_from_file("alpha") == "first note" and tuple(sr._DESC_DISK["alpha"][:2]) == st_a
          and "alpha" in sr._DESC_NEW, "D1 read and recorded")

    real_stat = os.stat
    calls = []

    def counting_stat(p, *a, **k):
        calls.append(p)
        return real_stat(p, *a, **k)

    sr._MEM_STATS = {"alpha.md": st_a, "beta.md": st_b}
    os.stat = counting_stat
    try:
        got = sr._desc_from_file("alpha")
        check(got == "first note" and not calls, "D2 the shared stat answers the cached entry, no os.stat")

        sr._MEM_STATS = {"alpha.md": (st_a[0] + 1, st_a[1]), "beta.md": st_b}
        sr._DESC_DISK["alpha"] = [st_a[0], st_a[1], "stale text"]
        check(sr._desc_from_file("alpha") == "first note", "D3 a differing stat reads the file again")
    finally:
        os.stat = real_stat

    fresh()
    sr._MEM_STATS = {"alpha.md": st_a}
    sr._DESC_DISK = {"alpha": [st_a[0], st_a[1], "cached text"]}
    os.environ["SPREAD_DESC_CACHE"] = "0"
    try:
        check(sr._desc_from_file("alpha") == "first note" and not sr._DESC_NEW,
              "D4 SPREAD_DESC_CACHE=0 reads the file over a matching entry and records nothing")
    finally:
        del os.environ["SPREAD_DESC_CACHE"]

    fresh()
    if os.path.exists(sr.DESC_CACHE):
        os.remove(sr.DESC_CACHE)
    sr._MEM_STATS = {"alpha.md": st_a, "beta.md": st_b}
    sr._desc_from_file("alpha")
    os.makedirs(os.path.dirname(sr.DESC_CACHE), exist_ok=True)
    with open(sr.DESC_CACHE, "wb") as fh:            # another hook saved its own entry meanwhile
        pickle.dump({"other": [1, 2, "theirs"]}, fh)
    sr._desc_flush()
    with open(sr.DESC_CACHE, "rb") as fh:
        disk = pickle.load(fh)
    check(disk.get("other") == [1, 2, "theirs"] and disk.get("alpha", [0, 0, ""])[2] == "first note",
          "D5 the flush merges with what another process wrote")

    fresh()
    sr._MEM_STATS = {"alpha.md": st_a}
    check(sr._desc_from_file("beta") == "second note" and sr._desc_from_file("missing") == "",
          "D6 not in the shared read: os.stat")

    fresh()
    sr._MEM_STATS = {"alpha.md": st_a}
    real_read, reads = sr._desc_read_file, []
    sr._desc_read_file = lambda slug: reads.append(slug) or real_read(slug)
    try:
        check(sr._desc_from_file("alpha") == "first note" and not reads,
              "D7 a new process answers from the flushed file, the memory file unopened")
    finally:
        sr._desc_read_file = real_read
finally:
    sr._DESC_NEW.clear()        # nothing left for the exit flush, which would recreate the temp folder
    shutil.rmtree(TMP, ignore_errors=True)

print("ALL PASS" if all(results) and len(results) == 7 else "FAILED %d of 7" % (7 - results.count(True)))
sys.exit(0 if all(results) and len(results) == 7 else 1)
