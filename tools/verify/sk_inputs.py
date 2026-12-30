# tools/verify/sk_inputs.py
# fingerprint the selected indexes and their live inputs, including locally staged asset candidates

import gzip
import hashlib
import json
from pathlib import Path
import sys

from tools.assets import catalog


def check_music(path):
    load = gzip.open if path.suffix == '.gz' else open
    with load(path, 'rb') as stream:
        document = json.load(stream)
    groups = [document, *(value for value in document.values() if isinstance(value, dict))]
    for group in groups:
        if group.get('missingMusic') or any(sound.get('missingMusic') for sound in group.get('sounds', ())):
            raise ValueError(f'Incomplete music inventory in {path}')


def _check_candidate_sources(root, folder, keys, suite):
    from tools.assets import check_source, stage

    base, _ = catalog.descriptor(root, ())
    _, doc, indexes = catalog.validate_candidate(folder, base, staged_keys=keys if root == folder else None,
                                                 selected_keys=keys)
    # hash the exact selection used here, even when a resumed case skips preflight
    allowlist = catalog.safe(root, check_source.ALLOWLIST_PATH).read_bytes()
    records = doc['sourceDigests']
    if type(records) is not dict or records.get(check_source.ALLOWLIST_PATH) != hashlib.sha256(allowlist).hexdigest():
        raise ValueError('Stale or missing candidate source digest: ' + check_source.ALLOWLIST_PATH)
    paths = check_source.parse_allowlist(allowlist.decode('utf-8'))
    # preflight covers individual runtime zones. bind the additional sources used by the selected verifier
    if suite == 'scratch':
        selected = [name for name in paths if name in catalog.SK_HELPERS
                    or name.startswith(('tools/compact/', 'scratch_edition/sk/'))]
    else:
        prefixes = ('web/', 'zones/multi/tapes/lbz2-')
        if suite == 'gate':
            prefixes += tuple(f'zones/{zone}/tapes/' for zone in catalog.ZONES_SK)
        selected = [name for name in paths if name.startswith(prefixes) or name == 'zones/multi/manifest.json']
    # a resumed batch must also reject changes to the intake owners since preflight
    zones = tuple(zone for zone in catalog.ZONES_SK if 'zones/' + zone in keys)
    stage.check_sources(root, doc, sorted(selected), zones, staged=folder == root)
    return indexes


def inputs(scope, suite):
    root = Path(__file__).resolve().parents[2]
    candidate = catalog.sk_candidate_root(root)
    folder = candidate or root
    files = {}
    keys = catalog.selection(scope)
    indexes = _check_candidate_sources(root, folder, keys, suite) if candidate else catalog.read_indexes(folder, keys)
    catalog.require_sk_inputs(indexes)
    if set(catalog.COMPACT_SK[:-1]) <= indexes.keys() and 'reference/ending/source-inventory-act1.json' not in indexes['shared']:
        raise ValueError('Missing ending inventory')
    for zone, act in catalog.SK_ACTS:
        group = 'zones/' + zone
        if group in indexes and f'reference/{zone}/source-inventory-act{act}.json' not in indexes[group]:
            raise ValueError(f'Missing source inventory for {zone} act {act}')

    def include(name, path):
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Expected canonical file {path}')
        with path.open('rb') as stream:
            files[name] = hashlib.file_digest(stream, 'sha256').hexdigest()

    if candidate:
        include('candidate', folder / 'candidate.json')
    for key, names in indexes.items():
        index = catalog.index_path(key)
        include(index, folder / index)
        if key.startswith('zones/'):
            if candidate:
                for filename in ('rows.pin.json', 'placement-patches.json'):
                    optional = key + '/' + filename
                    if optional not in names and (root / optional).exists(follow_symlinks=False):
                        raise ValueError('Unindexed campaign input: ' + optional)
            media = {key + '/media-catalog.json', key + '/media-catalog.json.gz'}.intersection(names)
            if len(media) != 1:
                raise ValueError(f'Missing or ambiguous media catalog for {key}')
            check_music(root / media.pop())
        for name in names:
            include(name, root / name)
    return {'groups': list(keys), 'files': len(files),
            'sha256': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}


if __name__ == '__main__':
    scope, suite = sys.argv[1:]
    if suite == 'scratch':
        from scratch_edition.sk import PROTOTYPE_ACTS
        from scratch_edition.sk.verification import source_digests, source_identity
        prototype = ','.join(dict.fromkeys(key.split('/')[0] for key in PROTOTYPE_ACTS))
        if scope not in ('scratch-sk', prototype):
            raise ValueError('Expected the full or prototype Scratch campaign scope')
    result = inputs(scope, suite)
    if suite == 'scratch':
        result['sources'] = source_identity(source_digests(scope != 'scratch-sk'))
    print(json.dumps(result))
