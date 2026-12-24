# scratch_edition/verification.py
# stage the generated campaign and check the exact bytes returned by the toolkit

import argparse
import hashlib
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import zlib

from . import content
from .program import build_project

ROOT = Path(__file__).resolve().parents[1]
MAX_LIST = 200_000
MAX_ASSET = 10_000_000
MEDIA_NAME = re.compile(r'[0-9a-f]{32}\.(?:png|svg|wav|mp3)')
SDK_CHECK = 'tools/core/py_imports.py'
PACKER_INPUTS = (
    'tools/compact/pack-compact.ts', 'tools/core/toolkit.mjs', 'tools/core/toolkit-root.mjs',
    'tools/core/toolkit-pin.json', 'tools/core/limits.mjs', 'tools/core/turbowarp-extensions.mjs',
    'tools/replay/vanilla-vm.ts', 'tools/core/archive-settings.mjs', 'tools/replay/tape.mjs', 'tools/core/engine.mjs',
    'engine/constants.json', SDK_CHECK,
)


def toolkit_serializer():
    """Check that scratch_agent comes from the selected toolkit before importing its serializer.

    Returns the package's resolved origin, which pack-compact.ts matches against the toolkit it loads, and js_dumps.
    """
    spec = spec_from_file_location('msis3_py_imports', ROOT / SDK_CHECK)
    checker = module_from_spec(spec)
    spec.loader.exec_module(checker)
    checker.check_sdk()
    from scratch_agent.js_compat import js_dumps
    return Path(find_spec('scratch_agent').origin).resolve(), js_dumps


def source_paths():
    package = ROOT / 'scratch_edition'
    sources = set(PACKER_INPUTS).union(content.source_paths())
    sources.update(path.relative_to(ROOT).as_posix() for path in package.rglob('*.py'))
    sources.update(path.relative_to(ROOT).as_posix() for path in (package / 'records').rglob('*')
                   if path.suffix in {'.json', '.txt'})
    return sorted(sources)


def source_identity():
    paths = source_paths()
    digest = hashlib.sha256()
    for name in paths:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Expected a source file inside the project at {name}')
        with path.open('rb') as source:
            digest.update(name.encode() + b'\0' + hashlib.file_digest(source, 'sha256').digest())
    return {'files': len(paths), 'sha256': digest.hexdigest(), 'python': platform.python_version(),
            'zlib': zlib.ZLIB_RUNTIME_VERSION}


def pack_input(folder, project, assets, serialize):
    # each file's owner, to name it in errors w/o printing its md5
    names = {}
    for target in project['targets']:
        for label, items in target['lists'].values():
            if len(items) > MAX_LIST:
                raise ValueError(f'{target["name"]} list {label} exceeds {MAX_LIST} items')
        for item in target['costumes'] + target['sounds']:
            names[item['md5ext']] = f'{target["name"]}: {item["name"]}'
    if names.keys() != assets.keys():
        raise ValueError(f'Media inventory differs by {len(names.keys() ^ assets.keys())} files')

    for name, payload in assets.items():
        if not MEDIA_NAME.fullmatch(name) or len(payload) >= MAX_ASSET:
            raise ValueError(f'Invalid compact asset for {names[name]} ({len(payload)} bytes)')
        if hashlib.md5(payload, usedforsecurity=False).hexdigest() != name.split('.')[0]:
            raise ValueError(f'Content does not match its md5 for {names[name]}')
        (folder / name).write_bytes(payload)

    text = serialize(project)
    (folder / 'project.json').write_bytes(text.encode())


def verify_output(folder, artifact):
    with ZipFile(artifact) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != {path.name for path in folder.iterdir()}:
            raise ValueError('Duplicate, missing or unexpected archive entries')
        for name in names:
            if archive.read(name) != (folder / name).read_bytes():
                raise ValueError('Packing changed ' + (name if name == 'project.json' else 'a media file'))


def build(destination):
    if destination.suffix != '.sb3':
        raise ValueError('Use an .sb3 destination')
    receipt = destination.with_suffix('.json')
    if destination.exists() or receipt.exists():
        raise FileExistsError('Choose a new output name to preserve prior archives and receipts')
    sdk_origin, serialize = toolkit_serializer()
    destination.parent.mkdir(parents=True, exist_ok=True)
    sources = source_identity()
    assets = content.assets()
    project = build_project()
    with TemporaryDirectory(dir=destination.parent) as work:
        folder = Path(work) / 'source'
        folder.mkdir()
        pack_input(folder, project, assets, serialize)
        packed = Path(work) / 'candidate.sb3'
        subprocess.run(['node', 'tools/compact/pack-compact.ts', folder, packed, sdk_origin], cwd=ROOT, check=True)
        verify_output(folder, packed)
        report_path = packed.with_suffix('.json')
        report = json.loads(report_path.read_bytes())
        if hashlib.sha256(packed.read_bytes()).hexdigest() != report['sha256']:
            raise ValueError('Archive changed after inspection')
        if sources != source_identity():
            raise ValueError('Compact campaign inputs changed during the build')
        report['sources'] = sources
        report_path.write_text(json.dumps(report, indent=2) + '\n')
        os.link(report_path, receipt)
        try:
            os.link(packed, destination)
        except OSError:
            receipt.unlink()
            raise
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    # a direct invocation must join the same allocation as the node build
    cgroup = Path('/proc/self/cgroup')
    scope = cgroup.read_text().strip().split('::')[-1] if cgroup.is_file() else ''
    if not scope.endswith('/msis3.slice/msis3-heavy.scope'):
        launcher = ROOT / 'tools/verify/coordinator.py'
        os.execv(sys.executable, [sys.executable, '-B', str(launcher), 'python', *sys.orig_argv[1:]])
    if '/sys/fs/cgroup' + scope != os.environ.get('MSIS3_SCOPE') or not os.environ.get('MSIS3_DEADLINE_MS'):
        raise SystemExit('Missing MSIS3 workload allocation')
    parser = argparse.ArgumentParser(description='Build the six-zone compact Scratch campaign')
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output.absolute())
