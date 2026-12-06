#!/usr/bin/env python3
"""Tests for library.py and library_sources.py (stdlib unittest; Python 3.9 and later).

Every test works in a temporary library root; none can reach the live library (setUp checks it).
Run: python3 test_library.py   (also under /usr/bin/python3)
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import library  # noqa: E402
import library_sources  # noqa: E402

LIVE = library.DEFAULT_ROOT.expanduser().resolve()  # the live root, wherever DEFAULT_ROOT points (audit F1a)
HAVE_PDFTOTEXT = shutil.which("pdftotext") is not None
HK = str(Path("library/books/HeatKernels.txt"))      # library.py stores the system's own form (backslashes on Windows)
SMALL = str(Path("library/ocr/small-pdf.pdf"))

PAGES = [
    "Chapter 1. The heat kernel and the Fejér kernel are good kernels; the Poisson kernel too.",
    "The β function and the Dirichlet kernel. Uniqueness of Fourier series.",
    "Martingale convergence theorem: an L1-bounded martingale converges almost surely.",
    "Fejér's theorem: Cesàro means converge. Nothing about martingales here.",
]


def minimal_pdf(pages) -> bytes:
    """A small valid PDF with one line of Helvetica text per page (for pdftotext)."""
    objs = {1: "<< /Type /Catalog /Pages 2 0 R >>", 3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    kids, n = [], 4
    for text in pages:
        content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objs[n] = f"<< /Length {len(content)} >>\nstream\n{content}\nendstream"
        objs[n + 1] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{n + 1} 0 R")
        n += 2
    objs[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", {}
    for i in sorted(objs):
        offsets[i] = len(out)
        out += f"{i} 0 obj\n{objs[i]}\nendobj\n".encode("latin-1")
    xref = len(out)
    size = max(objs) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    for i in range(1, size):
        out += f"{offsets[i]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def run(*argv, env=None):
    """(exit code, stdout, stderr) of library.main(argv)."""
    out, err = io.StringIO(), io.StringIO()
    old = dict(os.environ)
    os.environ.pop("BRAIN_LIBRARY", None)
    os.environ.pop("BRAIN_LIBRARY_SOURCES", None)
    os.environ.update(env or {})
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = library.main(list(argv))
    finally:
        os.environ.clear()
        os.environ.update(old)
    return code, out.getvalue(), err.getvalue()


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libtest-")).resolve()
        self.root = self.tmp / "brain" / "library"
        (self.root / "books").mkdir(parents=True)
        self.book = self.root / "books" / "HeatKernels.txt"
        self.book.write_text("\f".join(PAGES) + "\f", encoding="utf-8")
        self.sources = self.tmp / "sources.tsv"        # absent unless a test writes it
        self.assertNotEqual(self.root.resolve(), LIVE)
        self.assertFalse(str(self.root.resolve()).startswith(str(LIVE)))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lib(self, *argv, root=None, env=None):
        root = root or self.root
        self.assertNotEqual(Path(root).resolve(), LIVE)
        return run("--root", str(root), "--sources", str(self.sources), *argv, env=env)

    def add(self, *extra):
        code, out, err = self.lib("add", str(self.book), *extra)
        self.assertEqual(code, 0, err)
        return out

    def write_sources(self, rows):
        lines = ["\t".join(library.SOURCES_COLUMNS), "# test"] + ["\t".join(r) for r in rows]
        self.sources.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestIndexing(LibraryCase):
    def test_add_indexes_pages_and_stores_a_path_relative_to_the_folder_above_the_root(self):
        out = self.add("--title", "Heat kernels, a test book")
        self.assertIn("heat-kernels: 4 pages", out)
        self.assertIn("indexed 1 of 1 file(s)", out)
        db = sqlite3.connect(str(self.root / "index.sqlite3"))
        (bid, path, pages, offset), = db.execute("SELECT id, path, pages, page_offset FROM books").fetchall()
        self.assertEqual((bid, path, pages, offset), ("heat-kernels", HK, 4, None))
        # the search text is normalised (lowercase, Greek spelled out, accents dropped); raw is the page as read
        text, raw = db.execute("SELECT text, raw FROM pages WHERE page = 2").fetchone()
        self.assertIn(" beta ", text)
        self.assertIn("β", raw)
        db.close()

    def test_add_again_is_skipped_unless_forced(self):
        self.add()
        self.assertIn("already indexed", self.add())
        self.assertIn("heat-kernels: 4 pages", self.add("--force"))

    def test_book_id_from_file_name(self):
        self.assertEqual(library.book_id(Path("FeyHibbsQMPI.pdf")), "fey-hibbs-qmpi")
        self.assertEqual(library.book_id(Path("L&LClassicalFields.pdf")), "l-l-classical-fields")

    def test_list_with_no_index_says_the_library_is_empty(self):
        code, _, err = self.lib("list")
        self.assertEqual(code, 2)
        self.assertIn("the library is empty", err)
        self.assertFalse((self.root / "index.sqlite3").exists())


class TestSearch(LibraryCase):
    def setUp(self):
        super().setUp()
        self.add("--title", "Heat kernels, a test book")

    def test_all_words_on_one_page(self):
        code, out, _ = self.lib("search", "bounded", "martingale")
        self.assertEqual(code, 0)
        self.assertNotIn("no page has all the words", out)
        self.assertIn('library search · 1 pages · "bounded martingale"', out)
        self.assertIn("[1] heat-kernels pdf p. 3 · Heat kernels, a test book", out)
        self.assertIn("l1-»bounded« »martingale«", out)

    def test_or_fallback_when_no_page_has_all_the_words(self):
        code, out, _ = self.lib("search", "poisson", "martingale")
        self.assertEqual(code, 0)
        self.assertIn("no page has all the words; these pages have some of them", out)
        self.assertIn("pdf p. 1", out)
        self.assertIn("pdf p. 3", out)

    def test_single_word_does_not_fall_back(self):
        code, out, _ = self.lib("search", "zzqqx")
        self.assertIn("NO MATCH in the library.", out)
        self.assertNotIn("no page has all the words", out)

    def test_no_match_after_fallback(self):
        code, out, _ = self.lib("search", "zzqqx", "yyppw")
        self.assertIn("no page has all the words", out)
        self.assertIn("NO MATCH in the library.", out)

    def test_stop_words_and_greek_and_accents(self):
        self.assertEqual(library.fts_query("the of", " "), '"the" "of"')          # only stop words: kept
        self.assertEqual(library.fts_query("the fejér kernel", " OR "), '"fejer" OR "kernel"')
        _, out, _ = self.lib("search", "β", "function")
        self.assertIn("pdf p. 2", out)
        _, out, _ = self.lib("search", "fejer")
        self.assertIn("pdf p. 1", out)
        self.assertIn("pdf p. 4", out)

    def test_porter_stemming(self):
        _, out, _ = self.lib("search", "converges")
        self.assertIn("pdf p. 3", out)
        self.assertIn("pdf p. 4", out)

    def test_book_scope_prefix_and_top(self):
        other = self.root / "books" / "OtherBook.txt"
        other.write_text("A martingale appears here too.\f", encoding="utf-8")
        self.assertEqual(self.lib("add", str(other))[0], 0)
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("other-book", out)
        _, out, _ = self.lib("search", "martingale", "--book", "heat")
        self.assertNotIn("other-book", out)
        self.assertIn("heat-kernels", out)
        _, out, _ = self.lib("search", "martingale", "--top", "1")
        self.assertIn("· 1 pages ·", out)
        code, _, err = self.lib("search", "martingale", "--book", "zz")
        self.assertEqual(code, 2)
        self.assertIn("no single library book matches 'zz'", err)


class TestPagesSetRemove(LibraryCase):
    def setUp(self):
        super().setUp()
        self.add()

    def test_pages_and_offset(self):
        _, out, _ = self.lib("pages", "heat-kernels", "2-3")
        self.assertIn("library · heat-kernels · pdf pages 2-3 of 4 · pdf: " + HK, out)
        self.assertIn("--- pdf p. 2 ---", out)
        self.assertIn("The β function", out)
        self.assertEqual(self.lib("set", "heat", "--offset", "1"), (0, "updated heat-kernels\n", ""))
        _, out, _ = self.lib("pages", "heat", "3")
        self.assertIn("--- p. 2 (pdf 3) ---", out)
        _, out, _ = self.lib("search", "martingale", "convergence")
        self.assertIn("heat-kernels p. 2 (pdf 3)", out)
        _, out, _ = self.lib("list")
        self.assertIn("offset 1", out)

    def test_pages_bad_ranges(self):
        self.assertIn("at most 30 pages", self.lib("pages", "heat", "1-31")[2])
        self.assertIn("at most 30 pages", self.lib("pages", "heat", "3-2")[2])
        self.assertIn("give the PDF pages as N or N-M", self.lib("pages", "heat", "x")[2])

    def test_set_title_and_nothing_to_set(self):
        self.lib("set", "heat", "--title", "A new title")
        _, out, _ = self.lib("list")
        self.assertIn("heat-kernels — A new title", out)
        self.assertIn("nothing to set", self.lib("set", "heat")[2])

    def test_remove(self):
        self.assertEqual(self.lib("remove", "heat")[1], "removed heat-kernels from the index; its files are untouched\n")
        self.assertTrue(self.book.exists())
        _, out, _ = self.lib("list")
        self.assertIn("library · 0 books, 0 pages", out)
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("NO MATCH", out)

    def test_read_commands_leave_the_index_unchanged_and_cannot_write(self):
        index = self.root / "index.sqlite3"
        before = (index.read_bytes(), index.stat().st_mtime_ns)
        for argv in (("list",), ("search", "kernel"), ("pages", "heat", "1-2"), ("export-meta", "--out",
                                                                                str(self.tmp / "b.tsv"))):
            self.assertEqual(self.lib(*argv)[0], 0)
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["books", "index.sqlite3"])
        library.ROOT = self.root
        db = library.need_db()
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM books")
        db.close()

    def test_export_meta(self):
        self.lib("set", "heat", "--offset", "2", "--title", "Tab\there")
        out_file = self.tmp / "meta" / "books.tsv"
        code, out, _ = self.lib("export-meta", "--out", str(out_file))
        self.assertEqual(code, 0)
        self.assertEqual(out_file.read_text(encoding="utf-8").split("\n"),
                         ["id\tpath\ttext_path\ttitle\tpages\tpage_offset",
                          "heat-kernels\t" + HK + "\t\tTab here\t4\t2", ""])
        code, _, err = self.lib("export-meta", "--out", str(self.root / "index.sqlite3"))
        self.assertEqual(code, 2)
        self.assertIn("overwrite the index", err)
        # a temporary root never writes the tracked books.tsv by default
        tracked = library.DEFAULT_BOOKS_TSV
        before = tracked.read_bytes() if tracked.exists() else None
        code, _, err = self.lib("export-meta")
        self.assertEqual(code, 2)
        self.assertIn("give --out", err)
        self.assertEqual(tracked.read_bytes() if tracked.exists() else None, before)


class TestRoot(LibraryCase):
    def test_env_root_and_a_moved_library_folder(self):
        self.add()
        code, out, _ = run("--sources", str(self.sources), "search", "martingale",
                           env={"BRAIN_LIBRARY": str(self.root)})
        self.assertEqual(code, 0)
        self.assertIn("heat-kernels pdf p. 3", out)
        # the cut-over: the whole folder moves under another parent, still named library
        new_root = self.tmp / "brain-data" / "library"
        new_root.parent.mkdir()
        shutil.move(str(self.root), str(new_root))
        code, out, _ = self.lib("pages", "heat", "1", root=new_root)
        self.assertEqual(code, 0)
        # the moved file keeps its stored path, size and mtime: a later add finds it already indexed
        code, out, _ = self.lib("add", str(new_root / "books" / "HeatKernels.txt"), root=new_root)
        self.assertEqual(code, 0)
        self.assertIn("heat-kernels: already indexed", out)
        library.ROOT = new_root
        self.assertEqual(library.open_path("library/books/HeatKernels.txt"), new_root / "books" / "HeatKernels.txt")
        self.assertTrue(library.open_path("library/books/HeatKernels.txt").exists())
        self.assertEqual(library.open_path("~/x.pdf"), Path.home() / "x.pdf")

    def test_symlinked_root_stores_paths_against_the_real_folder(self):
        link = self.tmp / "elsewhere" / "library"
        link.parent.mkdir()
        try:
            os.symlink(str(self.root), str(link))
        except (OSError, NotImplementedError):   # Windows without Developer Mode makes no symlinks
            self.skipTest("this system makes no symlinks")
        code, out, err = self.lib("add", str(link / "books" / "HeatKernels.txt"), root=link)
        self.assertEqual(code, 0, err)
        db = sqlite3.connect(str(self.root / "index.sqlite3"))
        self.assertEqual(db.execute("SELECT path FROM books").fetchone()[0], HK)
        db.close()
        self.assertIn("heat-kernels pdf p. 3", self.lib("search", "martingale", root=link)[1])

    def test_a_file_outside_the_base_is_stored_absolute_or_with_tilde(self):
        outside = self.tmp / "Outside.txt"
        outside.write_text("Outside page about kernels.\f", encoding="utf-8")
        self.assertEqual(self.lib("add", str(outside))[0], 0)
        db = sqlite3.connect(str(self.root / "index.sqlite3"))
        stored = db.execute("SELECT path FROM books WHERE id = 'outside'").fetchone()[0]
        db.close()
        self.assertEqual(stored, library.home_path(outside))
        self.assertEqual(library.open_path(stored), outside)


class TestSourceMapping(LibraryCase):
    def setUp(self):
        super().setUp()
        self.add("--title", "PDF title of the book")

    def test_mapped_book_shows_card_title_and_logical_id(self):
        self.write_sources([("heat-kernels", "heat-card", "Author (2001): Heat Kernels", "math:masters.sources:heat-card",
                             "2/5 digested")])
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("· Author (2001): Heat Kernels · math:masters.sources:heat-card", out)
        self.assertIn("math_recall.py --id takes a node id", out)
        _, out, _ = self.lib("list")
        self.assertIn("heat-kernels — Author (2001): Heat Kernels", out)
        self.assertIn("· math:masters.sources:heat-card · 2/5 digested", out)
        _, out, _ = self.lib("pages", "heat", "1")
        self.assertIn("source card: Author (2001): Heat Kernels · math:masters.sources:heat-card", out)

    def test_four_column_file_shows_no_digest_progress(self):
        lines = ["\t".join(library.SOURCES_COLUMNS[:4]),
                 "\t".join(("heat-kernels", "heat-card", "Four Columns", "math:masters.sources:heat-card"))]
        self.sources.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, out, _ = self.lib("list")
        self.assertIn("· math:masters.sources:heat-card\n", out)
        self.assertNotIn("not mapped", out)
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("· Four Columns · math:masters.sources:heat-card", out)

    def test_card_without_logical_id_is_named_by_card_id(self):
        self.write_sources([("heat-kernels", "heat-card", "Author (2001): Heat Kernels", "", "not mapped")])
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("· Author (2001): Heat Kernels · card heat-card", out)
        self.assertNotIn("math_recall.py", out)
        _, out, _ = self.lib("list")
        self.assertIn("· card heat-card · not mapped", out)

    def test_missing_file_falls_back_to_the_pdf_title(self):
        self.assertFalse(self.sources.exists())
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("[1] heat-kernels pdf p. 3 · PDF title of the book\n", out)
        _, out, _ = self.lib("list")
        self.assertIn("heat-kernels — PDF title of the book", out)
        self.assertIn("no source card yet", out)
        _, out, _ = self.lib("pages", "heat", "1")
        self.assertIn("source card: none in sources.tsv; the book: PDF title of the book", out)

    def test_book_not_in_the_file_falls_back_and_no_title_gives_the_file_name(self):
        self.write_sources([("another-book", "x", "X", "math:masters.sources:x", "not mapped")])
        self.lib("set", "heat", "--title", "")
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("[1] heat-kernels pdf p. 3 · HeatKernels.txt\n", out)
        self.assertNotIn("math_recall.py", out)

    def test_env_sources_and_a_malformed_file(self):
        self.write_sources([("heat-kernels", "heat-card", "From env", "", "")])
        code, out, _ = run("--root", str(self.root), "search", "martingale",
                           env={"BRAIN_LIBRARY_SOURCES": str(self.sources)})
        self.assertIn("· From env · card heat-card", out)
        self.sources.write_bytes(b"\xff\xfe not utf-8")
        _, out, _ = self.lib("search", "martingale")
        self.assertIn("· PDF title of the book\n", out)


class TestSourcesScript(unittest.TestCase):
    def test_frontmatter_title_and_digest_progress(self):
        text = ('---\nid: src\ntitle: "Author (2001): A \\"quoted\\" title"\nkind: source\nlibrary: book-x\n---\n'
                "Lead.\n\n## Digest\n\n- [x] Ch. 1 <!-- - [ ] hidden -->\n- [ ] Ch. 2\n- [X] Ch. 3\n\n"
                "## Links\n\n- [ ] not an item of the Digest\n- cites: [[a]]\n")
        fm, body = library_sources.split_frontmatter(text)
        meta = library_sources.parse_frontmatter(fm)
        self.assertEqual(library_sources.get(meta, "title"), 'Author (2001): A "quoted" title')
        self.assertEqual(library_sources.digest_progress(library_sources.body_text(body)), "2/3 digested")
        self.assertEqual(library_sources.digest_progress("Lead only."), "not mapped")

    def test_choose_keeps_the_live_card(self):
        a = {"id": "a", "status": "literature", "superseded_by": ""}
        b = {"id": "b", "status": "superseded", "superseded_by": "a"}
        notes = []
        self.assertIs(library_sources.choose([a, b], {"a": a, "b": b}, notes, "lib"), a)
        self.assertIn("brain.py shows b", notes[0])
        # every candidate superseded: follow the chain to the live card
        c = {"id": "c", "status": "superseded", "superseded_by": "a"}
        self.assertIs(library_sources.choose([b, c], {"a": a, "b": b, "c": c}, [], "lib"), a)
        self.assertIs(library_sources.choose([a], {"a": a}, [], "lib"), a)


class TestPdfAndOcr(LibraryCase):
    @unittest.skipUnless(HAVE_PDFTOTEXT, "pdftotext (poppler) is not installed")
    def test_add_a_pdf_and_ocr_it_with_a_stand_in_ocrmypdf(self):
        pdf = self.root / "books" / "SmallPdf.pdf"
        pdf.write_bytes(minimal_pdf(["First page about kernels", "Second page about martingales"]))
        code, out, err = self.lib("add", str(pdf))
        self.assertEqual(code, 0, err)
        self.assertIn("small-pdf: 2 pages · needs OCR", out)          # under 200 letters a page: thin
        self.assertIn("library.py ocr small-pdf", out)
        _, out, _ = self.lib("search", "martingales")
        self.assertIn("small-pdf pdf p. 2", out)
        # a stand-in for ocrmypdf: copies its input (the second-last argument) to its output (the last)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "ocrmypdf"
        fake.write_text('#!/bin/sh\nfor a; do src="$dst"; dst="$a"; done\ncp "$src" "$dst"\n', encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        code, out, err = self.lib("ocr", "--needed", env=env)
        self.assertEqual(code, 0, err)
        self.assertIn("small-pdf: OCR of SmallPdf.pdf -> " + SMALL, out)
        self.assertTrue((self.root / "ocr" / "small-pdf.pdf").exists())
        db = sqlite3.connect(str(self.root / "index.sqlite3"))
        self.assertEqual(db.execute("SELECT text_path FROM books WHERE id = 'small-pdf'").fetchone()[0],
                         SMALL)
        db.close()
        _, out, _ = self.lib("list")
        self.assertIn("needs OCR, OCR", out)
        self.assertEqual(self.lib("ocr", "--needed", env=env)[1], "no books need OCR\n")


if __name__ == "__main__":
    unittest.main(verbosity=1)
