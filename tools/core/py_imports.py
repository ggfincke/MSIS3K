# tools/core/py_imports.py
# walk the python imports the composition reaches from its entries, for tools/build/build-inputs.mjs's closure & layer rule

import ast
import json
import os
from importlib.util import find_spec
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# usage: uv run tools/core/py_imports.py ENTRY.py [ENTRY.py ...]; prints repo-relative {edges, outside} json: edges
# [[from, to]] for imports of engine/ & zones/ modules, outside [[from, module]] for the non-stdlib rest (refused)
# * python resolves it all (relative imports, `from a import b` as b's file when a module, zone hyphens as underscores)


# a module name's repo file, or None when no file holds it (the standard library, a namespace folder)
def module_file(module):
    top, *rest = module.split('.')
    if top == 'engine':
        base = ROOT / 'engine'
    elif top == 'zones' and rest:
        folders = (f for f in (ROOT / 'zones').iterdir() if f.is_dir())
        folder = next((f for f in folders if f.name.replace('-', '_') == rest[0]), None)
        if folder is None:
            return None
        base, rest = folder, rest[1:]
    else:
        return None
    path = base.joinpath(*rest)
    for candidate in (path.with_name(path.name + '.py') if rest else None, path / '__init__.py'):
        if candidate is not None and candidate.is_file():
            return candidate.relative_to(ROOT).as_posix()
    return None


# the dotted package a repo file's relative imports start from (engine/x.py -> engine; zones/marble-garden/objects/y.py
# -> zones.marble_garden.objects)
def package_of(path):
    parts = Path(path).parent.parts
    return '.'.join(part.replace('-', '_') for part in parts)


# every module an import statement names: `import a.b` -> a.b, `from a import b, c` -> a, a.b, a.c (relative ones
# resolved against the importer's package)
def imported_modules(path, tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = package_of(path).split('.')
                base = '.'.join(package[:len(package) - node.level + 1] + ([node.module] if node.module else []))
            else:
                base = node.module
            yield base
            for alias in node.names:
                if alias.name != '*':
                    yield base + '.' + alias.name


def check_sdk():
    toolkit = Path(os.environ.get('SA3_TOOLKIT', Path.home() / 'Projects/Tools/agentic-scratch'))
    expected = (toolkit / 'python/scratch_agent/__init__.py').resolve()
    installed = find_spec('scratch_agent')
    if not installed or not installed.origin or Path(installed.origin).resolve() != expected:
        raise RuntimeError(f'Expected scratch_agent from {expected}, use uv run --project {toolkit}')


def walk(entries):
    edges, outside, seen, pending = [], [], set(), list(entries)
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        tree = ast.parse((ROOT / path).read_text(encoding='utf-8'), filename=path)
        # importing a.b.c runs every package above it too (a/__init__.py)
        named = [module.split('.') for module in imported_modules(path, tree)]
        for module in dict.fromkeys('.'.join(parts[:i]) for parts in named for i in range(1, len(parts) + 1)):
            found = module_file(module)
            if found is not None:
                edges.append([path, found])
                pending.append(found)
                continue
            top = module.split('.')[0]
            # `from a import b` w/ b a value, or a namespace folder, resolves to no file
            # the toolkit receipt covers the whole client, including generated authoring metadata
            if top == 'scratch_agent' and path.startswith(('engine/', 'tools/')):
                check_sdk()
                continue
            if top not in ('engine', 'zones') and top not in sys.stdlib_module_names:
                outside.append([path, module])
    return {'edges': edges, 'outside': outside}


if __name__ == '__main__':
    print(json.dumps(walk(sys.argv[1:])))
