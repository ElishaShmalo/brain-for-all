"""Candidate gate: complete-note consistency, not mathematical truth."""
from pathlib import Path
import time
from math_brain.current_note import read_current_note, NoteReadError
from math_brain.artifact_policy import load_policy, ArtifactPolicyError


class SelectionUnavailable(RuntimeError):
    """A partial pool cannot establish the original rank-margin comparison."""


ON_REFUSAL = ('drop', 'first', 'all')
# reasons that say the store or its configuration failed, not one card: the whole selection is refused
# (12 Dec 2026, dot: a broken root, a permission failure or a store fault is never one card's problem)
_SELECTION_LEVEL = {'read_failed_or_inconsistent', 'unsupported_store_schema',
                    'artifact_root_unavailable', 'artifact_root_unreadable', 'artifact_unreadable',
                    'artifact_policy_not_configured', 'artifact_policy_missing', 'artifact_policy_unreadable',
                    'artifact_policy_schema', 'artifact_policy_store_mismatch', 'artifact_policy_conflict', 'import_inventory_missing',
                    'import_inventory_digest_mismatch', 'import_inventory_schema',
                    'import_inventory_manifest_mismatch'}
_UNLOADED = object()


def _takes_policy(reader):
    import inspect
    try:
        return 'artifact_policy' in inspect.signature(reader).parameters
    except (TypeError, ValueError):
        return False


def consistent_hits(hits, database, *, deadline, reader=read_current_note,
                    clock=time.monotonic, diagnostics=None, on_refusal='drop'):
    """The hits whose complete current note reads back consistent, in their order.

    on_refusal says what a selected card the read refuses does to the whole
    selection. The caller ranked and gated the list as a whole - a margin
    against the runner-up, an exception granted to the first card, a test over
    the set - so a card dropped afterwards can leave a list no gate passed
    (29 Sep 2026):
      'drop'   the refused card is dropped and the rest kept, the behaviour
               before that audit; a refused first card moves the runner-up
               first under the first card's decision.
      'first'  a refused first card refuses the selection. A later one is
               dropped, which only widens the first card's margin; a caller
               that decided anything over the whole set decides it again.
      'all'    any refused card refuses the selection.
    """
    if on_refusal not in ON_REFUSAL:
        raise ValueError(f'on_refusal must be one of {ON_REFUSAL}')
    checked=[]
    first=True
    policy=_UNLOADED
    for hit in hits:
        if clock()>=deadline:
            raise SelectionUnavailable('integrity_budget_exhausted')
        node=hit.node
        if str(node.kind)=='evidence':
            continue
        metadata=node.metadata or {}
        declared=any(k in metadata for k in ('artifact_path','artifact_digest'))
        # 12 Dec 2026: which check a card gets follows its own revision and a configured policy, not whether a
        # sibling objects/ folder exists. Before, creating that folder (the first stock landing) turned every
        # unshipped public artifact into FileNotFoundError -> read_failed_or_inconsistent and the whole selection
        # was refused; without it no artifact was checked at all. See artifact_policy.py.
        try:
            if declared:
                if policy is _UNLOADED:
                    try:
                        policy=load_policy(database)
                    except ArtifactPolicyError as exc:
                        raise SelectionUnavailable(str(exc)) from exc
                if policy is None:
                    raise SelectionUnavailable('artifact_policy_not_configured')
                # a reader passed in (a test's wrapper, an older signature) may not take the policy; it then
                # resolves the same policy itself through read_current_note's default
                full=(reader(database,node.id,artifact_policy=policy) if _takes_policy(reader)
                      else reader(database,node.id))
            else:
                full=reader(database,node.id,artifact_root=None)
        except NoteReadError as exc:
            reason=str(exc)
            if diagnostics is not None:
                diagnostics.append({'id':node.id,'status':'REFUSED','reason':reason})
            if reason in _SELECTION_LEVEL:
                raise SelectionUnavailable(reason) from exc
            if on_refusal=='all' or (on_refusal=='first' and first):
                raise SelectionUnavailable('selected_card_refused:'+reason) from exc
            first=False
            continue
        first=False
        if clock()>=deadline:
            raise SelectionUnavailable('integrity_budget_exhausted')
        if (full['current_id']!=node.id or
                full['computed_node_digest']!=node.digest()):
            raise SelectionUnavailable('candidate_changed_since_ranking')
        if not full.get('body_complete'):
            raise SelectionUnavailable('incomplete_note_contract')
        checked.append(hit)
        if diagnostics is not None:
            diagnostics.append({'id':node.id,'status':'CONSISTENT',
                                'artifact':full['artifact']['verification'],
                                'evidence_notes':full.get('evidence_notes',[])})
    if clock()>=deadline:
        raise SelectionUnavailable('integrity_budget_exhausted')
    return checked
