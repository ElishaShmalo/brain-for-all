"""Replacements for the two upstream tests that encoded the sibling-folder rule, and dot's cases of 12 Dec."""
import os
from types import SimpleNamespace
import pytest
from math_brain.current_note import read_current_note, NoteReadError
from math_brain.selection_integrity import SelectionUnavailable, consistent_hits
from artifact_policy_helpers import _overlay_store, write_policy

INF = float('inf')


def _gate(db, node, **kw):
    diag = []
    return consistent_hits([SimpleNamespace(node=node)], db, deadline=INF, diagnostics=diag, **kw), diag


def _exact(node):
    return [node.digest(), node.metadata['artifact_path'], node.metadata['artifact_digest']]


def test_no_policy_refuses_a_declared_card_and_the_folder_changes_nothing(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)              # this also creates <store>/objects
    with pytest.raises(SelectionUnavailable, match='artifact_policy_not_configured'):
        _gate(db, stored.node)
    with pytest.raises(NoteReadError, match='artifact_policy_not_configured'):
        read_current_note(db, stored.node.id)
    note = read_current_note(db, stored.node.id, unchecked_artifacts=True)     # the one named opt-out
    assert note['artifact']['verification'] == 'NOT_REQUESTED'


def test_a_configured_root_verifies_and_a_tampered_file_is_refused(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    write_policy(tmp_path)
    out, diag = _gate(db, stored.node)
    assert out and diag[-1]['artifact'] == 'HASH_MATCHED'
    (tmp_path / 'objects' / stored.artifact.relative_path).write_text('tampered\n', encoding='utf-8')
    out, diag = _gate(db, stored.node)
    assert out == [] and diag[-1]['reason'] == 'artifact_digest_mismatch'


def test_a_missing_local_file_has_its_own_reason(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    write_policy(tmp_path)
    (tmp_path / 'objects' / stored.artifact.relative_path).unlink()
    out, diag = _gate(db, stored.node)
    assert out == [] and diag[-1]['reason'] == 'local_artifact_missing'


def test_an_exact_inventory_match_reads_as_not_exported_and_nothing_less_does(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    node = stored.node
    (tmp_path / 'objects' / stored.artifact.relative_path).unlink()
    write_policy(tmp_path, inventory={node.id: _exact(node)})
    out, diag = _gate(db, node)
    assert out and diag[-1]['artifact'] == 'UNAVAILABLE_NOT_EXPORTED'
    assert diag[-1]['evidence_notes'] == ['Source artifact not shipped']
    for i in range(3):                                   # any field off: the card is not the imported revision
        wrong = _exact(node); wrong[i] = 'sha256:' + '0' * 64 if i != 1 else 'objects/sha256/00/other.md'
        write_policy(tmp_path, inventory={node.id: wrong})
        out, diag = _gate(db, node)
        assert out == [] and diag[-1]['reason'] == 'local_artifact_missing'


def test_a_broken_root_refuses_the_selection_even_for_an_imported_card(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    node = stored.node
    (tmp_path / 'afile').write_text('x')
    for root, reason in (('gone', 'artifact_root_unavailable'), ('afile', 'artifact_root_unavailable')):
        for inventory in (None, {node.id: _exact(node)}):
            write_policy(tmp_path, root=root, inventory=inventory)
            with pytest.raises(SelectionUnavailable, match=reason):
                _gate(db, node)


def test_rootless_profile_serves_only_exact_inventory_rows(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    node = stored.node
    write_policy(tmp_path, profile='rootless_public_export', root=None, inventory={node.id: _exact(node)})
    out, diag = _gate(db, node)                          # the bytes are even present: a rootless store never reads them
    assert out and diag[-1]['artifact'] == 'UNAVAILABLE_NOT_EXPORTED'
    write_policy(tmp_path, profile='rootless_public_export', root=None, inventory={'claim_other': _exact(node)})
    out, diag = _gate(db, node)
    assert out == [] and diag[-1]['reason'] == 'local_artifact_in_rootless_profile'


def test_a_bad_policy_or_inventory_refuses_the_selection(tmp_path) -> None:
    db, stored = _overlay_store(tmp_path)
    node = stored.node
    write_policy(tmp_path, profile='rootless_public_export', root='objects', inventory={node.id: _exact(node)})
    with pytest.raises(SelectionUnavailable, match='artifact_policy_schema'):       # rootless with a root
        _gate(db, node)
    write_policy(tmp_path, profile='rootless_public_export', root=None)
    with pytest.raises(SelectionUnavailable, match='artifact_policy_schema'):       # rootless without an inventory
        _gate(db, node)
    write_policy(tmp_path, inventory={node.id: _exact(node)})
    gen = next((tmp_path / 'generations').iterdir())
    gen.write_bytes(gen.read_bytes() + b' ')            # corrupted active generation
    with pytest.raises(SelectionUnavailable, match='import_inventory_digest_mismatch'):
        _gate(db, node)
    gen.unlink()
    with pytest.raises(SelectionUnavailable, match='import_inventory_missing'):
        _gate(db, node)
    import json
    doc = json.loads((tmp_path / 'artifact_policy.json').read_text())
    doc['store'] = 'other.sqlite3'; (tmp_path / 'other.sqlite3').write_bytes(b'')
    (tmp_path / 'artifact_policy.json').write_text(json.dumps(doc))
    with pytest.raises(SelectionUnavailable, match='artifact_policy_store_mismatch'):
        _gate(db, node)


def test_an_override_cannot_replace_the_stores_own_policy(tmp_path) -> None:
    import json
    db, stored = _overlay_store(tmp_path)
    node = stored.node
    write_policy(tmp_path)                                         # the store's own policy
    alt = tmp_path / 'alt'; alt.mkdir()
    (alt / 'p.json').write_text(json.dumps({'schema': 'artifact-policy-v2', 'profile': 'local_store',
                                            'store': str(db), 'artifact_root': str(tmp_path / 'objects')}))
    old = os.environ.get('MATHBRAIN_ARTIFACT_POLICY')
    try:
        os.environ['MATHBRAIN_ARTIFACT_POLICY'] = str(alt / 'p.json')
        with pytest.raises(SelectionUnavailable, match='artifact_policy_conflict'):
            _gate(db, node)
        os.environ['MATHBRAIN_ARTIFACT_POLICY'] = str(tmp_path / 'artifact_policy.json')   # naming its own file is fine
        out, diag = _gate(db, node)
        assert out and diag[-1]['artifact'] == 'HASH_MATCHED'
        (tmp_path / 'artifact_policy.json').unlink()                # with no policy of its own, the override applies
        os.environ['MATHBRAIN_ARTIFACT_POLICY'] = str(alt / 'p.json')
        out, diag = _gate(db, node)
        assert out and diag[-1]['artifact'] == 'HASH_MATCHED'
    finally:
        if old is None:
            os.environ.pop('MATHBRAIN_ARTIFACT_POLICY', None)
        else:
            os.environ['MATHBRAIN_ARTIFACT_POLICY'] = old
