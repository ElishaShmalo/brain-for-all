"""Which artifact check applies to a card: configured, never inferred from the folders that happen to exist.

The policy is <store folder>/artifact_policy.json. MATHBRAIN_ARTIFACT_POLICY may name another file only while the
store has none of its own (scratch runs and tests); once the store's own policy exists, an override naming any other
file is refused (artifact_policy_conflict), so every reader of a store and its writer load one policy.

    {"schema": "artifact-policy-v2",
     "profile": "local_store" | "rootless_public_export",
     "store": "<the database this policy governs>",
     "artifact_root": "<folder the declared artifact_path is relative to>",      (local_store only)
     "source_manifest_sha256": "<sha256 of the export MANIFEST.json the import verified>" | null,
     "inventory_sha256": "<sha256 of the active inventory generation>" | null,
     "inventory_table": "artifact_inventory"}            (or, the older form, "inventory_dir": "<folder>")

Relative paths are taken from the policy file's folder. An inventory generation lists the revisions a verified import
brought in whose artifact the export does not ship, each as node id -> [full node digest, declared path, declared
digest]. It is immutable and addressed by its own digest; activate_artifact_generation.py checks it before it writes
the policy that points at it, and every load checks it again: the bytes are hashed each time, and only the parsed
entries are kept, under that content digest. Nothing is cached on a file's size, mtime or inode.

The inventory table (13 Dec 2026, from the answer to question 3): tools/import_store.py writes the generation into the
store it rebuilt, as rows of artifact_inventory under one artifact_inventory_generations row named by the digest of
those rows (inventory_table_digest), and prints that digest. activate_artifact_generation.py --inventory-table
recomputes the digest from the rows and requires it to equal the one the import printed. A reader then checks only
that the pinned generation row is there with the policy's manifest pin, and looks each declaring card up by id: no
file is parsed in a hook process. The rows are not hashed again on every load (a recount of the 81,987 rows of the 9 Dec
import takes 0.17 s, more than parsing the file did), so this is weaker than the file form: triggers keep a sealed
generation from being changed by a tool that writes the store by mistake, but a row inserted with the triggers dropped
that names a local card with its true node digest and declaration would make that card read as not exported.

local_store: every card that declares an artifact is checked against artifact_root. An imported revision (exact match
on all four values) whose file is absent from a healthy root reads as not exported; any other absent file is
local_artifact_missing. A missing or unreadable root refuses the selection; it never makes a card "not exported".
rootless_public_export: a verified export served without its objects. Only exact inventory matches are served, as not
exported; any other declaring card is refused, and nothing may land artifacts into it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

POLICY_SCHEMA = 'artifact-policy-v2'
INVENTORY_SCHEMA = 'import-artifact-inventory-v1'
PROFILES = ('local_store', 'rootless_public_export')
NOT_SHIPPED = 'Source artifact not shipped'
_HEX = re.compile(r'[0-9a-f]{64}')
INVENTORY_TABLE = 'artifact_inventory'
INVENTORY_TABLE_SCHEMA = 'import-artifact-inventory-table-v1'
# A generation is sealed once its generations row exists: the import writes the rows first and that row last, in one
# transaction, and the triggers refuse any later insert into a sealed generation and every update or delete. They stop
# a tool that writes the store by mistake; they do not stop someone who drops them, since rows are not rehashed per load.
INVENTORY_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS artifact_inventory_generations (
    sha256 TEXT PRIMARY KEY, schema TEXT NOT NULL, manifest_sha256 TEXT NOT NULL, entries INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS artifact_inventory (
    generation TEXT NOT NULL REFERENCES artifact_inventory_generations(sha256) DEFERRABLE INITIALLY DEFERRED,
    node_id TEXT NOT NULL, node_digest TEXT NOT NULL, artifact_path TEXT NOT NULL, artifact_digest TEXT NOT NULL,
    PRIMARY KEY (generation, node_id)) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS artifact_inventory_sealed BEFORE INSERT ON artifact_inventory
    WHEN EXISTS (SELECT 1 FROM artifact_inventory_generations WHERE sha256 = NEW.generation)
    BEGIN SELECT RAISE(ABORT, 'artifact inventory generation is sealed'); END;
CREATE TRIGGER IF NOT EXISTS artifact_inventory_no_update BEFORE UPDATE ON artifact_inventory
    BEGIN SELECT RAISE(ABORT, 'artifact inventory rows are immutable'); END;
CREATE TRIGGER IF NOT EXISTS artifact_inventory_no_delete BEFORE DELETE ON artifact_inventory
    BEGIN SELECT RAISE(ABORT, 'artifact inventory rows are immutable'); END;
CREATE TRIGGER IF NOT EXISTS artifact_inventory_generations_no_update BEFORE UPDATE ON artifact_inventory_generations
    BEGIN SELECT RAISE(ABORT, 'artifact inventory generations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS artifact_inventory_generations_no_delete BEFORE DELETE ON artifact_inventory_generations
    BEGIN SELECT RAISE(ABORT, 'artifact inventory generations are immutable'); END;
"""


def inventory_table_digest(manifest_sha256, rows):
    """The digest naming one table generation: its schema, manifest pin and rows (id, node digest, path, digest) in
    node id order. SQLite's default ordering of TEXT and Python's ordering of str agree, so the import, which sorts in
    SQL, and any recount give the same bytes."""
    h = hashlib.sha256(json.dumps([INVENTORY_TABLE_SCHEMA, manifest_sha256], separators=(',', ':')).encode('utf8'))
    for row in rows:
        h.update(b'\n' + json.dumps(list(row), separators=(',', ':'), ensure_ascii=False).encode('utf8'))
    return h.hexdigest()


class ArtifactPolicyError(RuntimeError):
    """The configured policy or its inventory cannot be trusted; nothing that declares an artifact is served."""


class ArtifactPolicy:
    def __init__(self, path, profile, store, artifact_root, inventory, manifest_sha256, inventory_sha256):
        self.path = path
        self.profile = profile
        self.store = store                          # Path of the governed database
        self.artifact_root = artifact_root          # Path (local_store) or None (rootless)
        self.inventory = inventory                  # node_id -> (full node digest, artifact_path, artifact_digest)
        self.manifest_sha256 = manifest_sha256
        self.inventory_sha256 = inventory_sha256

    @property
    def rootless(self):
        return self.profile == 'rootless_public_export'

    def imported(self, node_id, node_digest, relative, digest):
        return self.inventory.get(node_id) == (node_digest, relative, digest)


class TableInventory:
    """The rows of one inventory generation in the store, read by node id when a card asks; a mapping like the
    parsed file's (node_id -> (full node digest, artifact_path, artifact_digest)) for the tools that list it."""

    def __init__(self, store, generation, entries):
        self.store, self.generation, self.entries = store, generation, entries
        self._con = None

    def _rows(self, sql, args=()):
        if self._con is None:
            self._con = sqlite3.connect(f'file:{self.store}?mode=ro', uri=True)
        try:
            return self._con.execute(sql, (self.generation,) + tuple(args))
        except sqlite3.Error as exc:
            raise ArtifactPolicyError('artifact_policy_unreadable') from exc

    def get(self, node_id, default=None):
        row = self._rows('SELECT node_digest, artifact_path, artifact_digest FROM artifact_inventory'
                         ' WHERE generation = ? AND node_id = ?', (node_id,)).fetchone()
        return tuple(row) if row else default

    def items(self):
        return ((r[0], tuple(r[1:])) for r in self._rows(
            'SELECT node_id, node_digest, artifact_path, artifact_digest FROM artifact_inventory'
            ' WHERE generation = ? ORDER BY node_id'))

    def values(self):
        return (v for _, v in self.items())

    def __len__(self):
        return self.entries

    def __contains__(self, node_id):
        return self.get(node_id) is not None


def table_generation(store, sha, manifest_sha256):
    """The pinned generation row of a store's inventory table: present, of the table schema and pinned to the same
    manifest, or ArtifactPolicyError. Returns its entry count."""
    try:
        con = sqlite3.connect(f'file:{store}?mode=ro', uri=True)
        try:
            row = con.execute('SELECT schema, manifest_sha256, entries FROM artifact_inventory_generations'
                              ' WHERE sha256 = ?', (sha,)).fetchone()
        finally:
            con.close()
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):
            raise ArtifactPolicyError('import_inventory_missing') from exc
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc
    except sqlite3.Error as exc:
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc
    if row is None:
        raise ArtifactPolicyError('import_inventory_missing')
    if row[0] != INVENTORY_TABLE_SCHEMA or not isinstance(row[2], int):
        raise ArtifactPolicyError('import_inventory_schema')
    if row[1] != manifest_sha256:
        raise ArtifactPolicyError('import_inventory_manifest_mismatch')
    return row[2]


_PARSED = {}        # inventory content digest -> (its manifest pin, entries); the bytes are hashed on every load first


def store_policy_path(database):
    return Path(database).parent / 'artifact_policy.json'


def policy_path(database):
    explicit = os.environ.get('MATHBRAIN_ARTIFACT_POLICY')
    if not explicit:
        return store_policy_path(database)
    explicit = Path(explicit)
    own = store_policy_path(database)
    try:
        os.stat(own)
    except FileNotFoundError:
        return explicit
    except OSError as exc:
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc
    try:
        same = os.path.samefile(explicit, own)
    except FileNotFoundError:
        same = False
    if not same:
        raise ArtifactPolicyError('artifact_policy_conflict')
    return own


def _read(path, missing_reason):
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise ArtifactPolicyError(missing_reason) from exc
    except OSError as exc:
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc


def parse_inventory(raw, expected_sha256, manifest_sha256):
    """Entries of one inventory generation, after its digest, schema, manifest pin and rows are checked."""
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ArtifactPolicyError('import_inventory_digest_mismatch')
    if digest in _PARSED:
        cached_manifest, entries = _PARSED[digest]
        if cached_manifest != manifest_sha256:
            raise ArtifactPolicyError('import_inventory_manifest_mismatch')
        return entries
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ArtifactPolicyError('import_inventory_schema') from exc
    if not isinstance(data, dict) or data.get('schema') != INVENTORY_SCHEMA:
        raise ArtifactPolicyError('import_inventory_schema')
    if data.get('manifest_sha256') != manifest_sha256:
        raise ArtifactPolicyError('import_inventory_manifest_mismatch')
    entries = data.get('entries')
    if not isinstance(entries, dict):
        raise ArtifactPolicyError('import_inventory_schema')
    out = {}
    for nid, row in entries.items():
        if not isinstance(row, list) or len(row) != 3 or not all(isinstance(v, str) for v in row):
            raise ArtifactPolicyError('import_inventory_schema')
        out[nid] = tuple(row)
    _PARSED.clear()
    _PARSED[digest] = (data.get('manifest_sha256'), out)
    return out


def load_policy(database, path=None):
    """The configured policy, or None when none is configured. Raises ArtifactPolicyError when it is unusable."""
    path = Path(path) if path is not None else policy_path(database)
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        if os.environ.get('MATHBRAIN_ARTIFACT_POLICY'):
            raise ArtifactPolicyError('artifact_policy_missing') from exc
        return None
    except OSError as exc:
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc
    try:
        spec = json.loads(raw)
    except ValueError as exc:
        raise ArtifactPolicyError('artifact_policy_schema') from exc
    if not isinstance(spec, dict) or spec.get('schema') != POLICY_SCHEMA or spec.get('profile') not in PROFILES:
        raise ArtifactPolicyError('artifact_policy_schema')
    base = path.parent
    profile = spec['profile']
    store = spec.get('store')
    if not isinstance(store, str) or not store:
        raise ArtifactPolicyError('artifact_policy_schema')
    store = base / store
    try:
        same = os.path.samefile(store, database)
    except FileNotFoundError:
        same = False
    except OSError as exc:
        raise ArtifactPolicyError('artifact_policy_unreadable') from exc
    if not same:
        raise ArtifactPolicyError('artifact_policy_store_mismatch')
    root = spec.get('artifact_root')
    if profile == 'local_store':
        if not isinstance(root, str) or not root:
            raise ArtifactPolicyError('artifact_policy_schema')
        root = base / root
    elif root is not None:
        raise ArtifactPolicyError('artifact_policy_schema')
    manifest = spec.get('source_manifest_sha256')
    inv_sha = spec.get('inventory_sha256')
    if manifest is not None and not (isinstance(manifest, str) and _HEX.fullmatch(manifest)):
        raise ArtifactPolicyError('artifact_policy_schema')
    inventory = {}
    if inv_sha is not None:
        if not (isinstance(inv_sha, str) and _HEX.fullmatch(inv_sha)) or manifest is None:
            raise ArtifactPolicyError('artifact_policy_schema')
        inv_dir, table = spec.get('inventory_dir'), spec.get('inventory_table')
        if table is not None:
            if table != INVENTORY_TABLE or inv_dir is not None:
                raise ArtifactPolicyError('artifact_policy_schema')
            inventory = TableInventory(store, inv_sha, table_generation(store, inv_sha, manifest))
        else:
            if not isinstance(inv_dir, str) or not inv_dir:
                raise ArtifactPolicyError('artifact_policy_schema')
            raw_inv = _read(base / inv_dir / (inv_sha + '.json'), 'import_inventory_missing')
            inventory = parse_inventory(raw_inv, inv_sha, manifest)
    elif profile == 'rootless_public_export':
        raise ArtifactPolicyError('artifact_policy_schema')     # a rootless store serves only what an inventory names
    return ArtifactPolicy(path, profile, store, root, inventory, manifest, inv_sha)
