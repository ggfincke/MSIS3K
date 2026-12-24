# scratch_edition/program.py
# the compact scratch campaign: act order, actor order and the plain project dict the pack step writes

import json
from importlib import import_module

from scratch_edition import stored
from scratch_edition.actor import Declarations
from scratch_edition.actors import ORDER as ACTORS

# campaign order; each act's record start & size come from stored.pack_acts()
ACTS = (
    'angel-island/1', 'angel-island/2', 'hydrocity/1', 'hydrocity/2', 'marble-garden/1', 'marble-garden/2',
    'carnival-night/1', 'carnival-night/2', 'icecap/1', 'icecap/2', 'launch-base/1', 'launch-base/2',
)
META = {'semver': '3.0.0', 'vm': '14.2.0-accessibility-fixes-and-costume-updates.1', 'agent': ''}


def actors() -> list:
    """The Stage and every sprite, in project target order."""
    return [import_module(f'scratch_edition.actors.{name}').actor for name in ACTORS]


def build_project() -> dict:
    """Build the plain sb3 project dict, deterministic and without reading any archive."""
    packed = stored.pack_acts()['pack acts']
    if list(ACTS) != packed:
        raise ValueError(f'act order {ACTS} differs from the stored records {packed}')
    cast = actors()
    declarations = Declarations(cast)
    return {'targets': [actor.target(declarations) for actor in cast], 'monitors': [], 'extensions': ['pen'],
            'meta': dict(META)}


def required_assets() -> set[str]:
    """Every costume & sound file the project names, by md5ext."""
    return {item.md5ext for actor in actors() for item in (*actor.costumes, *actor.sounds)}


def main():
    project = build_project()
    for target in project['targets']:
        print(f'{target["name"]:42} {len(target["blocks"]):6} blocks {len(target["costumes"]):5} costumes')
    size = len(json.dumps(project, ensure_ascii=False, separators=(',', ':')).encode())
    print(f'{len(project["targets"])} targets, {len(required_assets())} assets, project.json {size:,} bytes')


if __name__ == '__main__':
    main()
