"""Helpers for the artifact-policy tests: a real overlay store, and an artifact-policy-v2 file beside it."""
from types import SimpleNamespace


def _overlay_store(tmp_path):
    from math_brain.models import ClaimKind
    from math_brain.overlay import ContentAddressedTextStore, MathNodeRevision, SourceProvenance, append_revision
    from math_brain.store import ResearchStore

    # laid out as tools/integrate_drafts.py builds it: the object store's root is <store>/objects, so the files sit
    # at objects/objects/sha256/.. and every artifact path reads "objects/sha256/.." relative to that root
    db = tmp_path / "brain.sqlite3"
    rev = MathNodeRevision("probability", "chebyshev", ClaimKind.THEOREM, "Chebyshev inequality",
                           "P(|X - EX| >= t) <= Var X / t^2 for t > 0.",
                           SourceProvenance("textbook", "ed2", "thm 3.1", "test"))
    with ResearchStore(db) as store:
        stored = append_revision(store, ContentAddressedTextStore(tmp_path / "objects"), rev)
    return db, stored


def write_policy(tmp_path, profile='local_store', root='objects', inventory=None, manifest='a' * 64):
    """An artifact-policy-v2 file beside the store; inventory {node_id: [node_digest, path, artifact_digest]}."""
    import hashlib, json
    doc = {'schema': 'artifact-policy-v2', 'profile': profile, 'store': 'brain.sqlite3'}
    if root is not None:
        doc['artifact_root'] = root
    if inventory is not None:
        raw = json.dumps({'schema': 'import-artifact-inventory-v1', 'manifest_sha256': manifest,
                          'entries': inventory}).encode()
        sha = hashlib.sha256(raw).hexdigest()
        (tmp_path / 'generations').mkdir(exist_ok=True)
        (tmp_path / 'generations' / (sha + '.json')).write_bytes(raw)
        doc.update(source_manifest_sha256=manifest, inventory_sha256=sha, inventory_dir='generations')
    (tmp_path / 'artifact_policy.json').write_text(json.dumps(doc))
