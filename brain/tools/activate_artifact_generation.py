"""Activate an import-artifact inventory generation for one store (scratch tool, 12 Dec 2026).

usage: activate_artifact_generation.py --policy P --store DB --profile local_store|rootless_public_export
           [--artifact-root R] --inventory-table --expected-sha256 HEX --manifest MANIFEST.json
       the older file form: ... --inventory CANDIDATE.json --expected-sha256 HEX --manifest M --generations DIR

--inventory-table (13 Dec 2026): the generation is the one tools/import_store.py wrote into the store's
artifact_inventory table; --expected-sha256 is the digest the import printed. The digest is recomputed from the rows
(artifact_policy.inventory_table_digest) and must equal it, the generation row must name the same MANIFEST.json and
its entry count, and the rows meet the store as below. The policy then names the table instead of a folder.

The candidate is the inventory a verified import wrote (build_inventory.py re-checks the export tables against
MANIFEST.json and lists the declaring revisions). --expected-sha256 is the digest that import reported; a candidate
with other bytes is refused, so a different well-formed inventory cannot be swapped in between import and activation.
A local_store needs --artifact-root naming an existing folder (os.stat), and a rootless one must not name a root.
It is checked before anything is written: its digest, schema, the
sha256 of MANIFEST.json it names, every row's shape, and how its entries meet the store (exact, absent, differing; none exact stops it). It is then stored as <generations>/<sha256>.json, read-only; a different file
already under that name stops the activation. The new policy is written beside the old one, loaded through
artifact_policy.load_policy as a trial, and only then moved over the old one (os.replace). Any failure leaves the
old policy as it was. Rolling back is activating the previous digest again.
"""
import argparse, hashlib, json, os, sqlite3, stat, sys
from pathlib import Path
from math_brain.artifact_policy import (parse_inventory, load_policy, ArtifactPolicyError, POLICY_SCHEMA,
                                       INVENTORY_TABLE, inventory_table_digest, table_generation)


def fail(reason):
    print(json.dumps({'activated': False, 'reason': reason})); return 2


def main(argv=None):
    a = argparse.ArgumentParser()
    for k in ('--policy', '--store', '--profile', '--expected-sha256', '--manifest'):
        a.add_argument(k, required=True)
    a.add_argument('--artifact-root')
    a.add_argument('--inventory-table', action='store_true')
    a.add_argument('--inventory')
    a.add_argument('--generations')
    args = a.parse_args(argv)
    if args.inventory_table == bool(args.inventory or args.generations) or (
            not args.inventory_table and not (args.inventory and args.generations)):
        a.error('give --inventory-table, or --inventory with --generations')
    policy, store = Path(args.policy), Path(args.store)
    try:
        raw = None if args.inventory_table else Path(args.inventory).read_bytes()
        manifest = hashlib.sha256(Path(args.manifest).read_bytes()).hexdigest()
    except FileNotFoundError as exc:
        return fail('missing_input:' + Path(exc.filename).name)
    sha = args.expected_sha256 if args.inventory_table else hashlib.sha256(raw).hexdigest()
    if sha != args.expected_sha256:
        return fail('candidate_is_not_the_imported_inventory')
    if args.profile == 'local_store':
        if not args.artifact_root:
            return fail('local_store_needs_artifact_root')
        try:
            st = os.stat(args.artifact_root)
        except FileNotFoundError:
            return fail('artifact_root_unavailable')
        except PermissionError:
            return fail('artifact_root_unreadable')
        if not stat.S_ISDIR(st.st_mode):
            return fail('artifact_root_unavailable')
    elif args.profile == 'rootless_public_export':
        if args.artifact_root:
            return fail('rootless_profile_takes_no_root')
    else:
        return fail('unknown_profile')
    if args.inventory_table:
        try:
            count = table_generation(store, sha, manifest)
        except ArtifactPolicyError as exc:
            return fail(str(exc))
        con = sqlite3.connect(f'file:{store}?mode=ro', uri=True)
        rows = con.execute('SELECT node_id, node_digest, artifact_path, artifact_digest FROM artifact_inventory'
                           ' WHERE generation = ? ORDER BY node_id', (sha,)).fetchall()
        con.close()
        if inventory_table_digest(manifest, rows) != sha:
            return fail('inventory_table_rows_differ_from_digest')
        if len(rows) != count:
            return fail('inventory_table_count_differs')
        entries = {r[0]: tuple(r[1:]) for r in rows}
    else:
        try:
            entries = parse_inventory(raw, sha, manifest)
        except ArtifactPolicyError as exc:
            return fail(str(exc))
    con = sqlite3.connect(f'file:{store}?mode=ro', uri=True)
    seen = {'exact': 0, 'absent': 0, 'differs': 0}     # a mixed store may lack rows or hold local revisions;
    for nid, (digest, rel, adigest) in entries.items():   # only exact rows are ever admitted at read time
        row = con.execute('select digest, metadata_json from nodes where id=?', (nid,)).fetchone()
        if not row:
            seen['absent'] += 1; continue
        m = json.loads(row[1])
        ok = row[0] == digest and m.get('artifact_path') == rel and m.get('artifact_digest') == adigest
        seen['exact' if ok else 'differs'] += 1
    con.close()
    if not seen['exact']:
        return fail('inventory_matches_nothing_in_store')
    base = policy.parent
    rel = lambda p: os.path.relpath(Path(p).resolve(), base.resolve())
    spec = {'schema': POLICY_SCHEMA, 'profile': args.profile, 'store': rel(store),
            'source_manifest_sha256': manifest, 'inventory_sha256': sha}
    if args.inventory_table:
        spec['inventory_table'] = INVENTORY_TABLE
    else:
        gen = Path(args.generations); gen.mkdir(parents=True, exist_ok=True)
        target = gen / f'{sha}.json'
        try:
            existing = target.read_bytes()
        except FileNotFoundError:
            tmp = gen / f'.{sha}.json.tmp'; tmp.write_bytes(raw); os.chmod(tmp, 0o444); os.replace(tmp, target)
        else:
            if existing != raw:
                return fail('generation_name_holds_other_bytes')
        spec['inventory_dir'] = rel(gen)
    if args.artifact_root:
        spec['artifact_root'] = rel(args.artifact_root)
    tmp = policy.with_name(policy.name + '.next')
    tmp.write_text(json.dumps(spec, indent=1))
    try:
        trial = load_policy(store, path=tmp)
    except ArtifactPolicyError as exc:
        tmp.unlink(); return fail('trial_load:' + str(exc))
    os.replace(tmp, policy)
    print(json.dumps({'activated': True, 'inventory_sha256': sha, 'entries': len(trial.inventory), 'rows': seen,
                      'profile': trial.profile, 'manifest_sha256': manifest}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
