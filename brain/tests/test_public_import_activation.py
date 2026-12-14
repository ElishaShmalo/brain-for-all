"""Public import activation from a small local export, with no external corpus."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import pytest

from artifact_policy_helpers import _overlay_store, write_policy
from math_brain.artifact_policy import load_policy
from math_brain.current_note import NoteReadError, read_current_note


@pytest.fixture
def public_import(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import import_store

    source = tmp_path / "source"
    source.mkdir()
    original, stored = _overlay_store(source)
    export = tmp_path / "export"
    export.mkdir()
    digests = {}
    rows = {}
    conn = sqlite3.connect(original)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, keys in import_store.TABLES.items():
            data = import_store.dump_table(conn, table, keys) if table in tables else ""
            (export / f"{table}.jsonl").write_bytes(data.encode())
            digests[table] = hashlib.sha256(data.encode()).hexdigest()
            rows[table] = [json.loads(line) for line in data.splitlines()]
    finally:
        conn.close()
    (export / "MANIFEST.json").write_text(json.dumps({"digests": digests}), encoding="utf8")
    db = tmp_path / "rebuilt" / "brain.sqlite3"
    db.parent.mkdir()
    monkeypatch.setattr(import_store, "STORE", tmp_path / "no-live-store")
    import_store.build_db(db, rows)
    return import_store, db, export, stored.node.id


def test_public_reader_requires_exact_inventory(public_import):
    importer, db, export, node_id = public_import
    with pytest.raises(NoteReadError, match="artifact_policy_not_configured"):
        read_current_note(db, node_id)
    assert importer.activate_public_store(db, export) == 0
    policy = db.parent / "artifact_policy.json"
    original = policy.read_bytes()
    assert load_policy(db).rootless
    assert "UNAVAILABLE_NOT_EXPORTED" in str(read_current_note(db, node_id))
    assert importer.activate_public_store(db, export) == 0
    assert policy.read_bytes() == original


@pytest.mark.parametrize("defect", ["changed", "missing", "unlisted"])
def test_bad_export_stays_inactive(public_import, defect):
    importer, db, export, _ = public_import
    if defect == "changed":
        (export / "nodes.jsonl").write_bytes(b"")
    elif defect == "missing":
        (export / "mistakes.jsonl").unlink()
    else:
        manifest = export / "MANIFEST.json"
        doc = json.loads(manifest.read_bytes())
        del doc["digests"]["nodes"]
        manifest.write_text(json.dumps(doc), encoding="utf8")
    with pytest.raises(SystemExit, match="manifest|MANIFEST|missing a table"):
        importer.activate_public_store(db, export)
    assert not (db.parent / "artifact_policy.json").exists()


@pytest.mark.parametrize("pending", [False, True])
def test_existing_policy_is_preserved(public_import, pending):
    importer, db, export, _ = public_import
    policy = db.parent / "artifact_policy.json"
    if pending:
        policy = policy.with_name(policy.name + ".next")
        policy.write_bytes(b"pending")
    else:
        (db.parent / "objects").mkdir()
        write_policy(db.parent)
    original = policy.read_bytes()
    with pytest.raises(SystemExit, match="policy|unfinished"):
        importer.activate_public_store(db, export)
    assert policy.read_bytes() == original


def test_existing_import_refuses_a_damaged_node(public_import, monkeypatch):
    importer, db, _, node_id = public_import
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE nodes SET title = ? WHERE id = ?", ("edited", node_id))
    conn.close()
    monkeypatch.setattr(sys, "argv", ["import_store.py", "--activate-existing", str(db)])
    with pytest.raises(SystemExit, match="invalid digests"):
        importer.main()
    assert not (db.parent / "artifact_policy.json").exists()
