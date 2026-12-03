"""orders_fixture.py - a small brain of standing orders for the membrane's orders tests (test_orders_channel.py,
test_codex_orders.py), built in a temp folder so the tests check the mechanism on any brain (30 Nov 2026).

Until then both tests read the live sidecar and memory folder and named the Windows brain's GPU orders, which no other
brain holds, so on the Mac they failed for want of data. build(root, LM) writes:
  root/memory/      the orders below (frontmatter as the brain writes it) and neutral filler notes
  root/bm25.json.gz and its postings, built by the brain's own bm25.py over that folder
  root/sidecar.sqlite  the membrane's sidecar with the memory table filled from the same files
and points the loaded live_membrane module at them: Live() opens the fixture sidecar, order_candidates() scores with
the fixture index, order_facts() reads the fixture memory folder. Nothing outside root is written.

The orders mirror the shape of the ones the controls were written for: a GPU order chained two deep (allows ->
80 percent -> the law in force, which carries a part later overtaken), a newer order on the same ground, superseded
orders on other ground (pictures, voice), and a memory that is not his order but matches the GPU words (it must never
be a candidate).
"""
import json
import os
import sqlite3
import sys
import time

GPU_ALLOWS = "owner_allows_gpu_movies_before_restart_2026_09_05"
GPU_80 = "owner_order_use_80_percent_of_the_gpu_everyone_2026_09_05"
GPU_LAW = "owner_law_no_dnn_training_on_this_laptop_gpu_for_movies_only_2026_09_06"
RENDER_LOCAL = "owner_law_render_everything_locally_2026_09_23"
PICTURES_OLD = "owner_order_codex_pictures_ten_films_a_day_2026_09_20"
PICTURES = "owner_order_more_codex_pictures_twenty_films_a_day_2026_09_26"
VOICE_OLD = "owner_order_voice_calm_narration_2026_09_10"
VOICE = "owner_order_voice_speechify_benjamin_2026_09_15"
NOT_AN_ORDER = "gpu_driver_notes_nvenc_cuda_ffmpeg_2026_09_04"

# slug: (created, description, body, superseded_by, superseded_in_part, status)
ORDERS = {
    GPU_ALLOWS: ("2026-09-05", "He allows GPU movies before the restart: render the movies on the GPU",
                 "Movies may use the GPU before the restart. Render movies with blender and ffmpeg on the gpu.",
                 GPU_80, None, "owner-stated"),
    GPU_80: ("2026-09-05", "Use 80 percent of the GPU, everyone: renders and computations share it",
             "Everyone uses 80 percent of the gpu. Renders, ffmpeg nvenc encodes and computations share the gpu; "
             "check nvidia-smi utilization.", GPU_LAW, None, "owner-stated"),
    GPU_LAW: ("2026-09-06", "No DNN training on this laptop's GPU: the GPU is for the movies only",
              "The gpu on this laptop is for movies only, no dnn training. When the gpu is not being used at all and "
              "the computations have problems, fix it: render with ffmpeg -hwaccel cuda and h264_nvenc, blender -b, "
              "python -m manim render, movie_projects render_one films; check nvidia-smi query-gpu utilization.",
              None, ["gpu_rendering_stopped_2026_09_20: rendering on the gpu stopped for the overnight film batch"],
              "owner-stated"),
    RENDER_LOCAL: ("2026-09-23", "Render everything locally: films, boards and scenes on this machine",
                   "Render everything locally on this machine: the film, every board and scene, ffmpeg and blender "
                   "renders on the gpu.", None, None, "owner-stated"),
    PICTURES_OLD: ("2026-09-20", "Codex pictures for ten films a day",
                   "Codex draws the pictures, stock footage and slides for ten films a day.", PICTURES, None,
                   "owner-stated"),
    PICTURES: ("2026-09-26", "More Codex pictures: twenty films a day",
               "Codex draws more pictures: stock footage, slides and film stills for twenty films a day.", None, None,
               "owner-stated"),
    VOICE_OLD: ("2026-09-10", "A calm narration voice for the films",
                "The narration voice is calm and slow for every film.", VOICE, None, "owner-stated"),
    VOICE: ("2026-09-15", "The narration voice is Speechify Benjamin",
            "The narration voice is speechify benjamin, calm, for every film and youtube upload.", None, None,
            "owner-stated"),
    NOT_AN_ORDER: ("2026-09-04", "Notes on the GPU driver: nvenc, cuda and ffmpeg flags",
                   "gpu driver notes: ffmpeg -hwaccel cuda, h264_nvenc, nvidia-smi utilization, blender gpu render, "
                   "manim render, computations on the gpu not being used.", None, None, "provisional"),
}

FILLER_WORDS = ("garden tomatoes basil watering station calibration serial swap harbour ferry timetable violin "
                "practice scales bread starter flour oven bicycle chain gears lantern battery hiking trail map "
                "kettle tea leaves notebook margin ink stamp postcard museum ticket orchard pears ladder").split()


def _md(slug, created, descr, body, sup, part, status):
    fm = ["---", "name: %s" % slug, "description: %s" % json.dumps(descr), "metadata:",
          "  type: %s" % ("feedback" if slug.startswith("owner_") else "reference"),
          "status: %s" % status, "created: %s" % created]
    if sup:
        fm.append("superseded_by: %s" % sup)
    if part:
        fm.append("superseded_in_part: %s" % json.dumps(part))
    fm.append("---")
    return "\n".join(fm) + "\n\n" + body + "\n"


def write_memory(mem, n_filler=48):
    os.makedirs(mem, exist_ok=True)
    rows = []
    for slug, (created, descr, body, sup, part, status) in ORDERS.items():
        with open(os.path.join(mem, slug + ".md"), "w", encoding="utf-8") as fh:
            fh.write(_md(slug, created, descr, body, sup, part, status))
        rows.append((slug, descr, status, sup, "feedback" if slug.startswith("owner_") else "reference"))
    w = FILLER_WORDS
    for i in range(n_filler):
        words = [w[(i * 7 + k * 3) % len(w)] for k in range(14)]
        slug = "note_%02d_%s_%s" % (i, words[0], words[1])
        descr = "A note about %s and %s" % (words[0], words[1])
        with open(os.path.join(mem, slug + ".md"), "w", encoding="utf-8") as fh:
            fh.write(_md(slug, "2026-08-%02d" % (1 + i % 28), descr, " ".join(words) + ".", None, None, "provisional"))
        rows.append((slug, descr, "provisional", None, "reference"))
    with open(os.path.join(mem, "MEMORY.md"), "w", encoding="utf-8") as fh:
        fh.write("# Memory Index\n" + "".join("- [%s.md](%s.md) - %s\n" % (r[0], r[0], r[1]) for r in rows))
    return rows


def write_sidecar(path, rows):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE node(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, in_w REAL, out_sum REAL, uses TEXT);
    CREATE TABLE edge(src INTEGER, dst INTEGER, k INTEGER, pmi REAL, cnt REAL, s REAL, t_first REAL, t_last REAL);
    CREATE TABLE link(src TEXT, dst TEXT, etype TEXT, w REAL);
    CREATE TABLE content(node TEXT, slug TEXT, w REAL);
    CREATE TABLE memory(slug TEXT PRIMARY KEY, descr TEXT, status TEXT, superseded_by TEXT, mtype TEXT, mtime REAL);
    CREATE TABLE attractor(id INTEGER PRIMARY KEY, size INTEGER, cohesion REAL, members TEXT, leads TEXT, mistakes TEXT);
    CREATE TABLE member(node INTEGER, attractor INTEGER);
    """)
    now = time.time()
    db.executemany("INSERT INTO meta VALUES (?, ?)", [("built", json.dumps(now)), ("fixture", json.dumps(True))])
    db.executemany("INSERT INTO memory VALUES (?, ?, ?, ?, ?, ?)", [r + (now,) for r in rows])
    db.commit()
    db.close()


def build(root, LM):
    """Write the fixture brain under root and point the live_membrane module LM at it. Returns the bm25 module."""
    mem = os.path.join(root, "memory")
    rows = write_memory(mem)
    sidecar = os.path.join(root, "sidecar.sqlite")
    write_sidecar(sidecar, rows)
    index = os.path.join(root, "bm25.json.gz")
    os.environ["BRAIN_MEM_DIR"], os.environ["BRAIN_BM25_INDEX"] = mem, index
    os.environ["BRAIN_DOC_EXPANSION"] = "0"           # the live expansion table is not part of the fixture
    d = os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming")
    if d not in sys.path:
        sys.path.insert(0, d)
    import bm25
    bm25.MEM, bm25.INDEX = mem, index
    bm25.build(mem_dir=mem, out=index)
    bm25.build_postings(index_path=index)
    if bm25._postings_conn(index) is None:
        raise RuntimeError("the fixture's bm25 postings did not build")
    LM._BM25["m"] = bm25
    LM._ORDER_MEM = mem
    LM.Live.__init__.__defaults__ = (sidecar, os.path.join(root, "learned.sqlite"), "auto")
    return bm25
