# scratch_edition/sk/verification.py
# build, pack and verify the stock Scratch &K archive under scratch-sk scope

import argparse
import hashlib
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import platform
import re
from runpy import run_path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import zlib

from scratch_edition.sk import ACTS, ASSET_LIMIT, CAMPAIGN, COMPILER_LIST_LIMIT, PROTOTYPE_ACTS, SAVE_LIMIT, ZONE, ZONES
from scratch_edition.sk import content, program, stored
from tools.assets.catalog import BASE, read_indexes, sk_candidate_root

ROOT = Path(__file__).resolve().parents[2]
MEDIA_NAME = re.compile(r'[0-9a-f]{32}\.(?:png|svg|wav|mp3)')
SDK_CHECK = 'tools/core/py_imports.py'
PACKER_INPUTS = (
    'tools/compact/pack-sk.ts', 'tools/compact/pack-compact.ts',
    'tools/core/toolkit.mjs', 'tools/core/toolkit-root.mjs', 'tools/core/toolkit-pin.json',
    'tools/core/limits.mjs', 'tools/core/turbowarp-extensions.mjs', 'tools/replay/vanilla-vm.ts',
    'tools/core/archive-settings.mjs', 'tools/replay/tape.mjs', 'tools/core/engine.mjs',
    'tools/core/tiers.json', 'engine/constants.json', SDK_CHECK,
)
_SKIP_ZONE_DIRS = frozenset({'builds', 'generated', 'evidence', 'tapes', 'intake', '__pycache__'})


def toolkit_serializer():
    """Verify scratch_agent comes from the pinned toolkit and return (origin, js_dumps)."""
    spec = spec_from_file_location('msis3_py_imports', ROOT / SDK_CHECK)
    checker = module_from_spec(spec)
    spec.loader.exec_module(checker)
    checker.check_sdk()
    from scratch_agent.js_compat import js_dumps
    return Path(find_spec('scratch_agent').origin).resolve(), js_dumps


def source_paths(prototype=False) -> list[str]:
    """Sorted repo-relative source paths for the scratch-sk build (independent of 6-zone compact)."""
    sources = set(PACKER_INPUTS)
    zones = tuple(dict.fromkeys(key.split('/')[0] for key in PROTOTYPE_ACTS)) if prototype else ZONES
    groups = (*BASE, *(f'zones/{zone}' for zone in zones))
    folder = sk_candidate_root(ROOT) or ROOT
    for names in read_indexes(folder, groups).values():
        sources.update(names)
    sources.add('tools/assets/catalog.py')
    for folder in ('tools/build', 'tools/core', 'tools/verify'):
        sources.update(path.relative_to(ROOT).as_posix() for path in (ROOT / folder).iterdir()
                       if path.suffix in {'.mjs', '.ts', '.py'} and '.test.' not in path.name)
    if not prototype:
        sources.update(content.source_paths())
        sources.update(stored.source_paths())
    # top-level shared helpers in scratch_edition/ plus all python files in scratch_edition/sk/
    for name in ('stored.py', 'blocks.py', 'actor.py'):
        if (ROOT / 'scratch_edition' / name).is_file():
            sources.add(f'scratch_edition/{name}')
    sk_dir = ROOT / 'scratch_edition' / 'sk'
    sources.update(p.relative_to(ROOT).as_posix() for p in sk_dir.glob('*.py'))
    for base_rel in ('engine', *(f'zones/{zone}' for zone in zones)):
        base = ROOT / base_rel
        if not base.is_dir():
            continue
        for path in base.rglob('*'):
            if not path.is_file() or path.suffix not in {'.py', '.json'}:
                continue
            parts = path.relative_to(base).parts
            if any(part in _SKIP_ZONE_DIRS for part in parts):
                continue
            sources.add(path.relative_to(ROOT).as_posix())
    return sorted(sources)


def source_digests(prototype=False) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for name in source_paths(prototype):
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Expected an SK source file inside the repo at {name}')
        with path.open('rb') as stream:
            found[name] = hashlib.file_digest(stream, 'sha256').digest()
    return found


def source_identity(digests: dict[str, bytes]) -> dict[str, object]:
    digest = hashlib.sha256(b''.join(name.encode() + b'\0' + value for name, value in digests.items()))
    return {
        'files': len(digests),
        'sha256': digest.hexdigest(),
        'python': platform.python_version(),
        'zlib': zlib.ZLIB_RUNTIME_VERSION,
    }


def unreleased_inputs(digests: dict[str, bytes], *, prototype=False) -> list[str]:
    """Identify SK inputs not matching the pinned asset manifest or public source allowlist."""
    lock_path = ROOT / 'assets.lock.json'
    if not lock_path.is_file():
        return sorted(digests)
    release = json.loads(lock_path.read_bytes()).get('manifest')
    manifest_path = ROOT / f'cache/assets/{release}.json' if release else None
    groups = json.loads(manifest_path.read_bytes())['entries'] if manifest_path and manifest_path.is_file() else {}
    pinned = {name: record[1] for group in groups.values() for name, record in group.items()}
    allowlist_path = ROOT / 'tools/assets/source-allowlist.txt'
    public = set(allowlist_path.read_text(encoding='utf-8').splitlines()) if allowlist_path.is_file() else set()
    changed = [
        name for name, value in digests.items()
        if (pinned[name] != value.hex() if name in pinned else name not in public)
    ]
    sk_group = {} if prototype else groups.get('scratch-sk', {})
    missing = sorted(name for name in sk_group.keys() - digests.keys() if not (ROOT / name).exists())
    return changed + missing


def pack_input(folder: Path, project: dict, assets: dict[str, bytes], serialize) -> None:
    """Validate list/asset caps and stage project.json + exact MD5 assets into folder."""
    names: dict[str, str] = {}
    for target in project['targets']:
        for label, items in target['lists'].values():
            if not isinstance(items, list) or len(items) > COMPILER_LIST_LIMIT:
                raise ValueError(f'{target["name"]} list {label} exceeds {COMPILER_LIST_LIMIT} items')
        for item in target['costumes'] + target['sounds']:
            names[item['md5ext']] = f'{target["name"]}: {item["name"]}'
    if names.keys() != assets.keys():
        raise ValueError(f'SK media inventory differs by {len(names.keys() ^ assets.keys())} files')

    for name, payload in assets.items():
        if not MEDIA_NAME.fullmatch(name) or len(payload) >= ASSET_LIMIT:
            raise ValueError(f'Invalid SK asset for {names[name]} ({len(payload)} bytes)')
        if hashlib.md5(payload, usedforsecurity=False).hexdigest() != name.split('.')[0]:
            raise ValueError(f'SK asset md5 mismatch for {names[name]}')
        (folder / name).write_bytes(payload)

    raw = serialize(project).encode('utf-8')
    if len(raw) > SAVE_LIMIT:
        raise ValueError(f'SK project.json is {len(raw)} bytes (limit {SAVE_LIMIT})')
    (folder / 'project.json').write_bytes(raw)


def verify_output(folder: Path, artifact: Path) -> None:
    """Confirm every entry in the packed .sb3 matches the staged source bytes 1:1."""
    with ZipFile(artifact) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != {path.name for path in folder.iterdir()}:
            raise ValueError('Duplicate, missing or unexpected SK archive entries')
        for name in names:
            if archive.read(name) != (folder / name).read_bytes():
                raise ValueError('SK packing changed ' + (name if name == 'project.json' else 'a media file'))


def build(destination: Path, *, extract: bool = False, target_budget: int = 4_300_000, prototype: bool = False) -> dict:
    """Build, pack and verify the stock Scratch &K archive and its JSON receipt."""
    if prototype and extract:
        raise ValueError('Prototype cannot replace the full campaign inputs')
    if destination.suffix != '.sb3':
        raise ValueError('Use an .sb3 destination')
    receipt = destination.with_suffix('.json')
    if destination.exists() or receipt.exists():
        raise FileExistsError('Choose a new output name to preserve prior archives and receipts')
    sdk_origin, serialize = toolkit_serializer()
    destination.parent.mkdir(parents=True, exist_ok=True)

    sources_before = source_digests(prototype)
    project, assets, metrics = program.build_project(
        write_artifacts=extract, target_budget=target_budget, prototype=prototype)
    compaction = metrics['compaction']
    maps = PROTOTYPE_ACTS if prototype else ACTS
    if tuple(compaction['maps']) != maps or compaction['prototype'] is not prototype:
        raise ValueError('SK assembly returned the wrong campaign')
    slots = compaction['bytecode']['registers']
    if extract:
        # re-verify extracted independent records & media round-trip cleanly from disk
        verified_assets = content.assets()
        if verified_assets != assets:
            raise ValueError('Extracted SK media manifest disagrees with built project assets')
        sources = source_digests()

        def inputs(digests):
            return {key: value for key, value in digests.items()
                    if not key.startswith(('scratch_edition/sk/media/', 'scratch_edition/sk/records/'))}

        if inputs(sources_before) != inputs(sources):
            raise ValueError('SK campaign inputs changed during extraction')
    else:
        if not prototype and content.assets() != assets:
            raise ValueError('Rebuild scratch-sk media and records with --extract before packaging')
        sources = sources_before

    with TemporaryDirectory(dir=destination.parent) as work:
        folder = Path(work) / 'source'
        folder.mkdir()
        pack_input(folder, project, assets, serialize)
        packed = Path(work) / 'candidate.sb3'
        cmd = ['node', 'tools/compact/pack-sk.ts', '--pack', str(folder), str(packed), str(sdk_origin)]
        if extract:
            cmd.append('--extract')
        if prototype:
            cmd.append('--prototype')
        subprocess.run(cmd, cwd=ROOT, check=True)
        verify_output(folder, packed)
        report_path = packed.with_suffix('.json')
        report = json.loads(report_path.read_bytes())
        if hashlib.sha256(packed.read_bytes()).hexdigest() != report['sha256']:
            raise ValueError('SK archive changed after inspection')
        raw = (folder / 'project.json').read_bytes()
        if (report['schemaVersion'] != 1 or report['projectSha256'] != hashlib.sha256(raw).hexdigest()
                or report['archiveBytes'] != packed.stat().st_size or report['projectBytes'] != len(raw)
                or report['assetCount'] != len(assets) or report['saveLimit'] != SAVE_LIMIT
                or not 0 < report['headlessFreshBytes'] <= SAVE_LIMIT or report['static']['error'] != 0
                or not report['roundTrip']['lossless'] or not report['roundTrip']['contentExact']):
            raise ValueError('Invalid SK packer receipt')
        if sources != source_digests(prototype):
            raise ValueError('SK campaign inputs changed during the build')
        report['campaign'] = CAMPAIGN
        report['zone'] = ZONE
        report['prototype'] = prototype
        report['status'] = 'candidate'
        report['compiled'] = {'slots': {name: [1, index, name] for index, name in enumerate(slots, 1)}}
        report['sources'] = source_identity(sources)
        report['metrics'] = metrics
        if unreleased := unreleased_inputs(sources, prototype=prototype):
            report['unreleasedInputs'] = unreleased
        report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        os.link(report_path, receipt)
        try:
            os.link(packed, destination)
        except OSError:
            receipt.unlink()
            raise
    print(json.dumps({key: report[key] for key in (
        'status', 'prototype', 'sha256', 'archiveBytes', 'projectBytes', 'headlessFreshBytes',
        'assetCount', 'assetRequests', 'loadWarning', 'static',
    )}, indent=2))
    return report


if __name__ == '__main__':
    launcher = ROOT / 'tools/verify/coordinator.py'
    scope = run_path(str(launcher))['allocation']()
    if scope is None:
        os.execv(sys.executable, [sys.executable, '-B', str(launcher), 'python', *sys.orig_argv[1:]])
    if scope != os.environ.get('MSIS3_SCOPE') or not os.environ.get('MSIS3_DEADLINE_MS'):
        raise SystemExit('Missing MSIS3 workload allocation')
    parser = argparse.ArgumentParser(description='Build and verify the stock Scratch &K campaign')
    parser.add_argument('output', type=Path)
    parser.add_argument('--prototype', action='store_true', help='Build only MHZ, FBZ and Knuckles Sanctuary')
    parser.add_argument('--extract', action='store_true', help='Also materialize scratch_edition/sk/{records,media}/')
    parser.add_argument('--target-budget', type=int, default=4_300_000)
    args = parser.parse_args()
    build(args.output.absolute(), extract=args.extract, target_budget=args.target_budget, prototype=args.prototype)
