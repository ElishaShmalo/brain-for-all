"""tag_mistakes_ledger: an untagged ledger gives foresight no rows; after tagging, every dated entry is read, an entry a
live reflex cites gets that reflex's id, the rest get none, and a second run changes nothing."""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

LEDGER = (
    "# Mistakes\n"
    "- 2026-11-02 reported a run as finished from its log, the output file was empty. Fix: read the output.\n"
    "  The log line was written before the write.\n"
    "- 2026-11-05 quoted a stale usage figure. Fix: write the read time beside it.\n"
    "- 2026-11-07 already tagged entry. reflex: none\n"
)


def _load(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(HERE)
    for m in ("foresight", "tag_mistakes_ledger"):
        sys.modules.pop(m, None)
    f = importlib.import_module("foresight")
    t = importlib.import_module("tag_mistakes_ledger")
    mem, dr = tmp_path / "memory", tmp_path / "dreaming"
    mem.mkdir()
    dr.mkdir()
    (mem / "MISTAKES.md").write_text(LEDGER, encoding="utf-8")
    (dr / "instincts.tsv").write_text(
        "id\ta\tb\tc\tgut\tsting\tsource\n"
        "read_the_output_not_the_log\t\t\t\tRead the output.\t"
        "11-02: reported a run as finished from its log, the output file was empty\tledger\n",
        encoding="utf-8")
    monkeypatch.setattr(f, "MEM", str(mem))
    monkeypatch.setattr(f, "DR", str(dr))
    monkeypatch.setattr(f, "_MIS_CACHE", str(tmp_path / "cache.json"))
    f._STINGS.clear()
    return f, t, mem / "MISTAKES.md"


def test_tagging_makes_the_ledger_readable(tmp_path, monkeypatch):
    f, t, ledger = _load(tmp_path, monkeypatch)
    assert [r[1] for r in f._mistakes_parse()] == ["none"]          # only the tagged entry is read
    assert t.main(["--ledger", str(ledger)]) == 0                    # dry run
    assert ledger.read_text(encoding="utf-8") == LEDGER
    assert t.main(["--ledger", str(ledger), "--write"]) == 0
    text = ledger.read_text(encoding="utf-8")
    assert "The log line was written before the write. reflex: read_the_output_not_the_log\n" in text
    assert "write the read time beside it. reflex: none\n" in text
    assert text.count("reflex:") == 3
    rows = f._mistakes_parse()
    assert sorted((r[0], r[1]) for r in rows) == [
        ("2026-11-02", "read_the_output_not_the_log"), ("2026-11-05", "none"), ("2026-11-07", "none")]
    assert t.main(["--ledger", str(ledger), "--write"]) == 0         # idempotent
    assert ledger.read_text(encoding="utf-8") == text
    assert len(list(tmp_path.glob("memory/MISTAKES.md.bak_*"))) == 1
