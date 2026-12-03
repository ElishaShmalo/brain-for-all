#!/usr/bin/env python3
"""The book library: a full-text page index of the PDFs the brain studies, as a standalone tool.

  add PATH... [--id ID] [--title T] [--force]   index PDFs (or text files, or folders of them) for page search
  list                                          the books, their text state, page offset and source card
  search WORDS... [--book ID] [--top N]         full-text search of every page (all the words, else any of them)
  pages BOOK N[-M]                              the extracted text of some PDF pages (at most 30)
  set BOOK [--offset N] [--title T]             printed page = PDF page - offset
  ocr [BOOK...] [--needed] [--jobs N]           OCR scanned books with ocrmypdf into <root>/ocr/
  remove BOOK                                   drop a book from the index (its files stay)
  export-meta [--out FILE]                      write books.tsv, the tracked metadata, from the index

It is the library half of `brain.py library` (~/Brain/masters_brain/tools/brain.py at c9ee9fd), ported for the
redo of the masters brain (plan step 5). The index schema, the normalisation, the stop words, the FTS5 query and its
AND-then-OR fallback, the snippet and the printed-page form are brain.py's; each copied piece cites its line there.
brain.py is not imported. Only the Python standard library is used; it runs under Python 3.9 and later.

The library root (the folder holding index.sqlite3, ocr/ and the PDFs) is --root, else $BRAIN_LIBRARY, else
brain-data/library (moved from the frozen ~/Brain/masters_brain/library on 29 Nov 2026). A path stored in the index is relative to the
folder above the root (as brain.py stores it relative to the brain folder), so the stored paths keep working when
the folder is moved, as long as it is still named `library`.

Each book's source card is data, not code: sources.tsv (--sources, else $BRAIN_LIBRARY_SOURCES, else
library/sources.tsv beside this tools/ folder), written by library_sources.py. A book missing from it, or a missing
file, falls back to the title in the index, then the file name.

The read commands (list, search, pages, export-meta) open the index read-only.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent / "library"      # moved here from the frozen ~/Brain/masters_brain/library on 29 Nov 2026
DEFAULT_SOURCES = HERE.parent / "library" / "sources.tsv"
DEFAULT_BOOKS_TSV = HERE.parent / "library" / "books.tsv"
SOURCES_COLUMNS = ("library_id", "card_id", "title", "logical_id", "digest")
BOOKS_COLUMNS = ("id", "path", "text_path", "title", "pages", "page_offset")

ROOT = DEFAULT_ROOT.expanduser()     # set in main()
SOURCES = DEFAULT_SOURCES            # set in main()


class LibraryError(Exception):
    pass


# ------------------------------------------------------------------------------------------ words
# brain.py:552-560 (GREEK, GREEK_RE, MARKS), :562-578 (STOP), :586-588 (normalize), :609-614 (slugify)

GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ϵ": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ϑ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu",
    "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma", "ς": "sigma", "τ": "tau", "υ": "upsilon", "φ": "phi",
    "ϕ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
}
GREEK_RE = re.compile("[" + "".join(GREEK) + "]")
MARKS = re.compile("[̀-ͯ]")

STOP = set("""
a about above after again against all also am an and any are as at be because been before being below between
both but by can could did do does doing done down during each few for from further had has have having he her
here hers him his how however i if in into is it its itself just let me more most my no nor not of off on once
only or other our ours out over own same she should so some such than that the their theirs them then there
these they this those though through thus to too under until up very via vs versus was we were what when where
which while who whom whose why will with would you your yours eg ie etc hence therefore although
please tell say says said brain card cards show find found look s re ve ll don doesn isn aren didn won wasn
rm mathrm mathbf mathcal mathbb mathit mathsf boldsymbol frac dfrac tfrac left right big bigg begin end text
textrm textit textbf emph cdot cdots ldots dots quad qquad langle rangle hat tilde bar overline underline
operatorname displaystyle label ref eqref cite sim approx simeq propto le ge leq geq ll gg neq equiv
explain explains explained explaining explanation explanations derive derives derived deriving derivation
derivations remind recall remember save understand understanding understood intuition intuitive intuitively
confused confusing help go get got study studying
""".split())


def normalize(text) -> str:
    text = GREEK_RE.sub(lambda m: " " + GREEK[m.group(0)] + " ", str(text).lower())
    return MARKS.sub("", unicodedata.normalize("NFKD", text))


def slugify(title: str, limit: int = 64) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", normalize(title)).strip("-")
    if len(text) > limit:
        cut = text[:limit]
        text = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return text or "card"


def short(text, n: int = 80) -> str:  # brain.py:775-777
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def home_path(path: Path) -> str:  # brain.py:168-173
    """The path written with ~ when it lies under the home directory."""
    try:
        return "~/" + str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


def tool_cmd() -> str:  # brain.py:176-177, naming this tool
    return "python3 " + home_path(HERE / "library.py")


def today() -> dt.date:  # brain.py:151-158, with this tool's own variable
    fixed = os.environ.get("BRAIN_LIBRARY_TODAY")
    if fixed:
        try:
            return dt.date.fromisoformat(fixed)
        except ValueError:
            pass
    return dt.date.today()


# ------------------------------------------------------------------------------------------ the index
# brain.py:4488-4495

THIN_LETTERS = 200  # a page with fewer letters than this has no usable text layer
LIBRARY_SCHEMA = """
CREATE TABLE IF NOT EXISTS books (id TEXT PRIMARY KEY, path TEXT NOT NULL, text_path TEXT, title TEXT,
    pages INTEGER, thin INTEGER, page_offset INTEGER, added TEXT, size INTEGER, mtime REAL);
CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(book UNINDEXED, page UNINDEXED, text, raw UNINDEXED,
    tokenize = 'porter unicode61 remove_diacritics 2');
"""


def base_dir() -> Path:
    """The folder stored paths are relative to: the one above the library root (brain.py: the brain folder)."""
    return ROOT.resolve().parent


def rel(path: Path) -> str:  # brain.py:180-184, against base_dir()
    try:
        return str(Path(path).relative_to(base_dir()))
    except ValueError:
        return str(path)


def index_path() -> Path:
    return ROOT / "index.sqlite3"


def library_db(create: bool = False, write: bool = False):
    """The index, or None when it does not exist and create is False (brain.py:4501-4514).

    Opened read-only unless write or create is set; only then is the schema applied."""
    path = index_path()
    if not create and not path.exists():
        return None
    if not (create or write):
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path))
    try:
        db.executescript(LIBRARY_SCHEMA)
    except sqlite3.OperationalError as exc:
        raise LibraryError(f"this Python's SQLite has no full-text search (FTS5): {exc}")
    return db


def need_db(write: bool = False):  # brain.py:4615-4619
    db = library_db(write=write)
    if db is None:
        raise LibraryError(f"the library is empty: {tool_cmd()} add <pdf or folder>")
    return db


@contextlib.contextmanager
def session(db):
    """`with db:` (commit, or roll back on an error), then close the connection."""
    try:
        with db:
            yield db
    finally:
        db.close()


def stored_path(path: Path) -> str:  # brain.py:4517-4521
    try:
        return str(path.resolve().relative_to(base_dir()))
    except ValueError:
        return home_path(path.resolve())


def open_path(stored: str) -> Path:  # brain.py:4524-4526
    path = Path(stored).expanduser()
    return path if path.is_absolute() else base_dir() / path


def book_id(path: Path) -> str:  # brain.py:4529-4532
    """An id from a file name: FeyHibbsQMPI.pdf -> fey-hibbs-qmpi."""
    stem = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z]{2,})", " ", path.stem)
    return slugify(stem, limit=48)


def extract_pages(path: Path) -> list:  # brain.py:4535-4552
    """The text of each page: pdftotext for a PDF; for a text file, pages separated by form feeds."""
    if path.suffix.lower() == ".pdf":
        try:
            run = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True)
        except FileNotFoundError:
            raise LibraryError("pdftotext is missing; install poppler (brew install poppler)")
        if run.returncode != 0:
            raise LibraryError(f"pdftotext failed on {path.name}: "
                               f"{run.stderr.decode(errors='replace').strip()[:200]}")
        text = run.stdout.decode("utf-8", errors="replace")
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
    pages = text.split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    return pages


def pdf_title(path: Path) -> str:  # brain.py:4555-4570
    if path.suffix.lower() != ".pdf":
        return ""
    try:
        run = subprocess.run(["pdfinfo", str(path)], capture_output=True)
    except FileNotFoundError:
        return ""
    for line in run.stdout.decode("utf-8", errors="replace").split("\n"):
        if line.startswith("Title:"):
            title = line[6:].strip()
            # file names, TeX job names and placeholders are not titles
            if len(title) > 6 and not re.search(r"\.(pdf|dvi|djvu|tex|ps)\b|^title$|^untitled", title, re.I):
                return title
    return ""


def index_pages(db, bid: str, pages: list) -> int:  # brain.py:4573-4578
    db.execute("DELETE FROM pages WHERE book = ?", (bid,))
    # text is what search matches (lowercased, Greek letters spelled out as in card search); raw is the page as read
    db.executemany("INSERT INTO pages (book, page, text, raw) VALUES (?, ?, ?, ?)",
                   [(bid, n, normalize(text), text) for n, text in enumerate(pages, 1)])
    return sum(1 for text in pages if len(re.findall(r"[^\W\d_]", text)) < THIN_LETTERS)


def text_state(pages: int, thin: int) -> str:  # brain.py:4581-4585
    if not pages:
        return "empty"
    share = thin / pages
    return "needs OCR" if share > 0.5 else f"text ({thin} thin pages)" if share > 0.1 else "text"


def printed(page: int, offset) -> str:  # brain.py:4599-4600
    return f"p. {page - offset} (pdf {page})" if offset is not None else f"pdf p. {page}"


def books_rows(db, ref: str | None = None) -> list:  # brain.py:4603-4612
    query = "SELECT id, path, text_path, title, pages, thin, page_offset FROM books"
    rows = db.execute(query + " ORDER BY id").fetchall()
    if ref is None:
        return rows
    hits = [r for r in rows if r[0] == ref] or [r for r in rows if r[0].startswith(ref)]
    if len(hits) != 1:
        names = ", ".join(r[0] for r in (hits or rows)) or "none yet"
        raise LibraryError(f"no single library book matches {ref!r}; books: {names}")
    return hits


def fts_query(words: str, joiner: str) -> str:  # brain.py:4761-4764
    terms = re.findall(r"[^\W_]+", normalize(words))
    terms = [t for t in terms if t not in STOP] or terms
    return joiner.join(f'"{t}"' for t in terms)


# ------------------------------------------------------------------------------------------ source cards (data)


class Source:
    __slots__ = ("library_id", "card_id", "title", "logical_id", "digest")

    def __init__(self, library_id, card_id, title, logical_id, digest):
        self.library_id, self.card_id, self.title = library_id, card_id, title
        self.logical_id, self.digest = logical_id, digest

    def ref(self) -> str:
        """How a line names the source card: its logical id in the math store, else our card id."""
        return self.logical_id if self.logical_id else f"card {self.card_id}"


def load_sources(path: Path = None) -> dict:
    """{library id: Source} from sources.tsv; {} when the file is missing or unreadable (the PDF title is used)."""
    path = Path(path or SOURCES)
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError):
        return {}
    out = {}
    for line in lines:
        if not line.strip() or line.startswith(("#", "library_id\t")):
            continue
        cols = line.split("\t") + [""] * len(SOURCES_COLUMNS)
        lid, cid, title, logical, digest = (c.strip() for c in cols[:5])
        if lid and cid:
            out[lid] = Source(lid, cid, title or cid, logical, digest)
    return out


def book_name(source, title, path) -> str:
    """The name a line shows for a book: its source card's title, else the PDF title, else the file name."""
    return source.title if source else title or Path(path).name


def recall_hint(sources_shown) -> str:
    """One line on how to open a source card in the math store, or '' when no shown book has a logical id."""
    if not any(s and s.logical_id for s in sources_shown):
        return ""
    return ("source cards in the math store: math_recall.py --id takes a node id, not the logical id; "
            "math_recall.py \"<the card's title>\" --list prints it")


# ------------------------------------------------------------------------------------------ commands


def cmd_list(args) -> int:  # brain.py:4630-4640
    db = need_db()
    with session(db):
        rows = books_rows(db)
    sources = load_sources()
    total = sum(r[4] or 0 for r in rows)
    print(f"library · {len(rows)} books, {total} pages")
    for bid, path, text_path, title, pages, thin, offset in rows:
        source = sources.get(bid)
        state = text_state(pages or 0, thin or 0) + (", OCR" if text_path else "")
        # the digest cell is optional: a four-column sources.tsv shows no progress rather than a false "not mapped"
        where = (source.ref() + (f" · {source.digest}" if source.digest else "")) if source else "no source card yet"
        print(f"    {bid} — {short(book_name(source, title, path), 70)}")
        print(f"        {pages} pages · {state} · offset {offset if offset is not None else '?'} · {where}")
    hint = recall_hint(sources.get(r[0]) for r in rows)
    if hint:
        print(hint)
    return 0


def cmd_search(args) -> int:  # brain.py:4767-4805
    words = " ".join(args.words)
    db = need_db()
    with session(db):
        books = {r[0]: r for r in books_rows(db)}
        scope, params = "", []
        if args.book:
            scope, params = " AND book = ?", [books_rows(db, args.book)[0][0]]
        sql = ("SELECT book, page, snippet(pages, 2, '»', '«', ' … ', 18), bm25(pages) FROM pages "
               "WHERE pages MATCH ?" + scope + " ORDER BY bm25(pages) LIMIT ?")
        note, rows = "", []
        for joiner in (" ", " OR "):
            query = fts_query(words, joiner)
            if not query:
                raise LibraryError("no searchable words")
            try:
                rows = db.execute(sql, [query] + params + [args.top]).fetchall()
            except sqlite3.OperationalError as exc:
                raise LibraryError(f"the search failed: {exc}")
            if rows or joiner != " " or " " not in query:
                break
            note = "no page has all the words; these pages have some of them"
    sources = load_sources()
    print(f'library search · {len(rows)} pages · "{words}"')
    print("leads into the books: open the page before you rely on it; cite the book's source card with the page")
    if note:
        print(note)
    if not rows:
        print("NO MATCH in the library.")
        return 0
    for n, (bid, page, snip, _) in enumerate(rows, 1):
        _, path, text_path, title, pages, thin, offset = books[bid]
        source = sources.get(bid)
        print(f"[{n}] {bid} {printed(page, offset)} · {short(book_name(source, title, path), 70)}"
              + (f" · {source.ref()}" if source else ""))
        print("    " + short(" ".join(snip.split()), 300))
    hint = recall_hint(sources.get(r[0]) for r in rows)
    if hint:
        print(hint)
    return 0


def cmd_pages(args) -> int:  # brain.py:4642-4656
    db = need_db()
    with session(db):
        (bid, path, text_path, title, pages, thin, offset), = books_rows(db, args.book)
        m = re.match(r"^(\d+)(?:-(\d+))?$", args.range or "")
        if not m:
            raise LibraryError("give the PDF pages as N or N-M, e.g. 12-15")
        first, last = int(m.group(1)), int(m.group(2) or m.group(1))
        if last < first or last - first >= 30:
            raise LibraryError("at most 30 pages at a time")
        rows = db.execute("SELECT page, raw FROM pages WHERE book = ? AND page BETWEEN ? AND ? ORDER BY page",
                          (bid, first, last)).fetchall()
    source = load_sources().get(bid)
    print(f"library · {bid} · pdf pages {first}-{last} of {pages} · pdf: {path}")
    if source:
        print(f"source card: {short(source.title, 100)} · {source.ref()}")
    else:
        print(f"source card: none in sources.tsv; the book: {short(book_name(None, title, path), 100)}")
    print("extracted text: equations and tables come out garbled; read the PDF pages themselves for those")
    for page, text in rows:
        print(f"\n--- {printed(page, offset)} ---")
        print(text.strip() or "(no text on this page)")
    hint = recall_hint([source])
    if hint:
        print("\n" + hint)
    return 0


def cmd_set(args) -> int:  # brain.py:4657-4665
    if args.offset is None and args.title is None:
        raise LibraryError("nothing to set: give --offset and/or --title")
    db = need_db(write=True)
    with session(db):
        (bid, *_), = books_rows(db, args.book)
        if args.offset is not None:
            db.execute("UPDATE books SET page_offset = ? WHERE id = ?", (args.offset, bid))
        if args.title is not None:
            db.execute("UPDATE books SET title = ? WHERE id = ?", (args.title, bid))
    print(f"updated {bid}")
    return 0


def cmd_remove(args) -> int:  # brain.py:4666-4670
    db = need_db(write=True)
    with session(db):
        (bid, *_), = books_rows(db, args.book)
        db.execute("DELETE FROM pages WHERE book = ?", (bid,))
        db.execute("DELETE FROM books WHERE id = ?", (bid,))
    print(f"removed {bid} from the index; its files are untouched")
    return 0


def cmd_add(args) -> int:  # brain.py:4677-4720
    files = []
    for name in args.paths:
        path = Path(name).expanduser().resolve()
        if path.is_dir():
            files += sorted(f for f in path.iterdir() if f.suffix.lower() in (".pdf", ".txt") and f.is_file())
        elif path.is_file():
            files.append(path)
        else:
            raise LibraryError(f"no such file or folder: {name}")
    if args.id and len(files) != 1:
        raise LibraryError("--id names one book; add the others separately")
    if not files:
        raise LibraryError("no .pdf or .txt files found")
    db = library_db(create=True)
    with session(db):
        known = {r[0]: r for r in db.execute("SELECT id, path, size, mtime FROM books")}
        by_path = {r[1]: r[0] for r in known.values()}
        added, scanned = 0, []
        for path in files:
            stat = path.stat()
            where = stored_path(path)
            bid = args.id or by_path.get(where) or book_id(path)
            old = known.get(bid)
            if old and old[1] != where:
                raise LibraryError(f"the id {bid!r} is taken by {old[1]}; pass --id")
            if old and not args.force and old[2] == stat.st_size and old[3] == stat.st_mtime:
                print(f"    {bid}: already indexed (--force re-reads it)")
                continue
            pages = extract_pages(path)
            thin = index_pages(db, bid, pages)
            title = args.title or pdf_title(path)
            db.execute("INSERT OR REPLACE INTO books (id, path, text_path, title, pages, thin, page_offset, added, "
                       "size, mtime) VALUES (?, ?, NULL, ?, ?, ?, NULL, ?, ?, ?)",
                       (bid, where, title, len(pages), thin, today().isoformat(), stat.st_size, stat.st_mtime))
            state = text_state(len(pages), thin)
            if state == "needs OCR":
                scanned.append(bid)
            print(f"    {bid}: {len(pages)} pages · {state}" + (f" · {short(title, 60)}" if title else ""))
            added += 1
    print(f"indexed {added} of {len(files)} file(s)")
    if scanned:
        print(f"{len(scanned)} without a usable text layer: {tool_cmd()} ocr {' '.join(scanned)}")
    return 0


def cmd_ocr(args) -> int:  # brain.py:4723-4758
    import shutil

    if not shutil.which("ocrmypdf"):
        raise LibraryError("ocrmypdf is missing: brew install ocrmypdf")
    db = need_db(write=True)
    try:
        return ocr_books(db, args)
    finally:
        db.close()


def ocr_books(db, args) -> int:  # brain.py:4730-4758
    rows = books_rows(db)
    if args.needed:
        rows = [r for r in rows if text_state(r[4] or 0, r[5] or 0) == "needs OCR" and not r[2]]
    else:
        rows = [books_rows(db, ref)[0] for ref in args.books]
    if not rows:
        print("no books need OCR")
        return 0
    out_dir = ROOT / "ocr"
    out_dir.mkdir(parents=True, exist_ok=True)
    for bid, path, *_ in rows:
        source, target = open_path(path), out_dir / f"{bid}.pdf"
        if source.suffix.lower() != ".pdf":
            print(f"    {bid}: not a PDF; skipped")
            continue
        print(f"    {bid}: OCR of {source.name} -> {rel(target.resolve())} (a few minutes per book)", flush=True)
        command = ["ocrmypdf", "--skip-text", "--jobs", str(args.jobs or os.cpu_count() or 4), "--output-type",
                   "pdf", "--optimize", "0", "--quiet", str(source), str(target)]
        run = subprocess.run(command)
        if run.returncode != 0 or not target.exists():
            print(f"    {bid}: ocrmypdf failed (exit {run.returncode}); the book stays unsearchable")
            continue
        pages = extract_pages(target)
        with db:
            thin = index_pages(db, bid, pages)
            db.execute("UPDATE books SET text_path = ?, pages = ?, thin = ? WHERE id = ?",
                       (stored_path(target), len(pages), thin, bid))
        print(f"    {bid}: {len(pages)} pages · {text_state(len(pages), thin)} after OCR", flush=True)
    return 0


def tsv_cell(value) -> str:
    return "" if value is None else " ".join(str(value).replace("\t", " ").split())


def cmd_export_meta(args) -> int:
    """books.tsv: the tracked metadata of the index (the index and the PDFs stay untracked)."""
    if not args.out and ROOT.resolve() != DEFAULT_ROOT.expanduser().resolve():
        raise LibraryError(f"another root than the default: give --out (the default, "
                           f"{home_path(DEFAULT_BOOKS_TSV)}, describes the default root)")
    out = Path(args.out).expanduser() if args.out else DEFAULT_BOOKS_TSV
    if out.resolve() == index_path().resolve():
        raise LibraryError("--out would overwrite the index")
    db = need_db()
    with session(db):
        rows = db.execute("SELECT id, path, text_path, title, pages, page_offset FROM books ORDER BY id").fetchall()
    lines = ["\t".join(BOOKS_COLUMNS)] + ["\t".join(tsv_cell(v) for v in row) for row in rows]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print(f"wrote {home_path(out.resolve())}: {len(rows)} books")
    return 0


# ------------------------------------------------------------------------------------------ main


def build_parser() -> argparse.ArgumentParser:  # brain.py:5608-5634, plus export-meta
    parser = argparse.ArgumentParser(prog="library.py", description="The book library: a page index of the PDFs.")
    parser.add_argument("--root", help="the library folder (default: $BRAIN_LIBRARY, else brain-data/library)")
    parser.add_argument("--sources", help="the source-card mapping (default: $BRAIN_LIBRARY_SOURCES, else "
                                          "library/sources.tsv beside tools/)")
    lib = parser.add_subparsers(dest="action", metavar="ACTION")
    lib.required = True
    q = lib.add_parser("add", help="index PDFs (or a folder of them) for page search")
    q.add_argument("paths", nargs="+", help="PDF or text files, or folders holding them")
    q.add_argument("--id", help="the book's id (default: from the file name)")
    q.add_argument("--title", help="the book's title (default: from the PDF)")
    q.add_argument("--force", action="store_true", help="re-read files that are already indexed")
    lib.add_parser("list", help="the books, their text state, page offset, source card and digest progress")
    q = lib.add_parser("search", help="full-text search of every page")
    q.add_argument("words", nargs="+")
    q.add_argument("--book", help="only this book")
    q.add_argument("--top", type=int, default=10, help="how many pages (default 10)")
    q = lib.add_parser("pages", help="print the extracted text of some pages")
    q.add_argument("book")
    q.add_argument("range", help="PDF pages, N or N-M (at most 30)")
    q = lib.add_parser("set", help="set a book's page offset or title")
    q.add_argument("book")
    q.add_argument("--offset", type=int, help="printed page = PDF page - offset")
    q.add_argument("--title")
    q = lib.add_parser("ocr", help="OCR scanned books (needs ocrmypdf); the original files stay as they are")
    q.add_argument("books", nargs="*")
    q.add_argument("--needed", action="store_true", help="every book that has no usable text layer")
    q.add_argument("--jobs", type=int, help="parallel OCR jobs (default: all cores)")
    q = lib.add_parser("remove", help="drop a book from the index (its files stay)")
    q.add_argument("book")
    q = lib.add_parser("export-meta", help="write books.tsv (id, path, text path, title, pages, offset) from the index")
    q.add_argument("--out", help=f"the file to write (default: {home_path(DEFAULT_BOOKS_TSV)})")
    return parser


COMMANDS = {"add": cmd_add, "list": cmd_list, "search": cmd_search, "pages": cmd_pages, "set": cmd_set,
            "ocr": cmd_ocr, "remove": cmd_remove, "export-meta": cmd_export_meta}


def main(argv=None) -> int:
    global ROOT, SOURCES
    args = build_parser().parse_args(argv)
    ROOT = Path(args.root or os.environ.get("BRAIN_LIBRARY") or DEFAULT_ROOT).expanduser()
    SOURCES = Path(args.sources or os.environ.get("BRAIN_LIBRARY_SOURCES") or DEFAULT_SOURCES).expanduser()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    try:
        return COMMANDS[args.action](args)
    except LibraryError as exc:
        print(f"library.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 0
    sys.exit(code)
