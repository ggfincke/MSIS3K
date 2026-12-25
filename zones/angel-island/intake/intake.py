# zones/angel-island/intake/intake.py
# angel island's source media, exact water palettes & asset admission gate
import json
import subprocess
import time
from pathlib import Path

import s3k_assets as lib

OWNERS = [Path(__file__).with_name(name) for name in ['intake_world.py', 'intake_water.py', 'intake_objects.py', 'intake_audio.py']]
COMBINED_BASELINE = lib.read_original('zones/angel-island/intake/intake.py', 'COMBINED_BASELINE', dict)
TRANSFORMATIONS = lib.read_original('zones/angel-island/intake/intake.py', 'TRANSFORMATIONS', list)
# the report & catalog wording that names the admission gate
BUDGET_SCOPE = lib.read_original('zones/angel-island/intake/intake.py', 'BUDGET_SCOPE', str)
GATE_KEY = lib.read_original('zones/angel-island/intake/intake.py', 'GATE_KEY', str)
PREPARED_STATUS = lib.read_original('zones/angel-island/intake/intake.py', 'PREPARED_STATUS', str)


# read the same ceilings as build and certify rather than carrying a second set of admission constants
def build_limits():
    program = "import {BUILD_LIMITS} from './tools/core/limits.mjs'; process.stdout.write(JSON.stringify(BUILD_LIMITS))"
    return json.loads(subprocess.run(['node', '--input-type=module', '-e', program], cwd=lib.PROJECT, check=True, capture_output=True, text=True).stdout)


# every source-art target reports its unique costumes separately from blank/fence reservations
def admit_assets(world, objects, stage='preflight'):
    limits = build_limits()
    targets = [dict(target) for audit in [world, objects] for target in audit.get('targets', [])]
    for target in targets:
        target['totalCostumes'] = target['costumes'] + target.get('reservedCostumes', 0)
    total = sum(target['totalCostumes'] for target in targets)
    exceeded = [{'target': target['name'], 'costumes': target['totalCostumes'], 'limit': limits['costumesPerTarget']} for target in targets if target['totalCostumes'] > limits['costumesPerTarget']]
    if total > limits['costumeRecords']:
        exceeded.append({'archive': 'angel-island', 'costumes': total, 'limit': limits['costumeRecords']})
    combined_total = total + COMBINED_BASELINE['costumes']
    if combined_total > limits['costumeRecords']:
        exceeded.append({'archive': 'combined-conservative-reservation', 'costumes': combined_total, 'limit': limits['costumeRecords']})
    if len(targets) + COMBINED_BASELINE['targets'] > limits['targets']:
        exceeded.append({'archive': 'combined-conservative-reservation', 'targets': len(targets) + COMBINED_BASELINE['targets'], 'limit': limits['targets']})
    texture_bytes = sum(target.get('textureBytes', 0) for target in targets)
    if texture_bytes + COMBINED_BASELINE['textureBytes'] > limits['decodedCostumeBytes']:
        exceeded.append({'archive': 'combined-conservative-reservation', 'textureBytes': texture_bytes + COMBINED_BASELINE['textureBytes'], 'limit': limits['decodedCostumeBytes']})
    complete = all(audit.get('complete', False) for audit in [world, objects])
    required_failure = objects.get('requiredSubset', {}).get('provesTargetLimitExceeded', False)
    status = 'source-art-fail' if required_failure or complete and exceeded else 'source-art-pass' if complete else 'incomplete'
    failures = exceeded if complete else []
    if required_failure:
        failures.append({'reason': 'source-required native object subset exceeds the ordered stamper limit', 'proof': objects['requiredSubset']})
    report = {'schemaVersion': 1, 'status': status, 'stage': stage, 'complete': complete, 'scope': BUDGET_SCOPE, GATE_KEY: {'status': 'pending', 'required': ['remaining cinematic, polish and UI accounting', 'compiled archive admission', 'GPU source pixels and strict native slot order', 'representative frame cost, texture and load measurements']}, 'gameplayAcceptance': False, 'limits': limits, 'targets': targets, 'totalSourceCostumes': total, 'sourceTextureBytes': texture_bytes, 'existingCombinedReservation': COMBINED_BASELINE, 'combinedReservedCostumes': combined_total, 'candidateExcesses': [] if complete else exceeded, 'failures': failures, 'world': world, 'objects': objects}
    lib.write_atomic(lib.ZONE / 'asset-budget.json', (json.dumps(report, indent=2) + '\n').encode())
    return report


# save source media and validation before reporting a budget failure, so the failed gate remains reviewable
def finish(world, objects):
    lib.save_catalog()
    for relative in ['sonic3k.asm', 's3.asm', 'sonic3k.constants.asm']:
        lib.source(relative)
    lib.provenance('Angel Island Zone Acts 1 and 2', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog({'world': world.get('sourceChecks', {}), 'objects': objects.get('sourceChecks', {}), 'gameplayAcceptance': False}, OWNERS)
    lib.load_module(OWNERS[3]).validate_audio(lib)
    return admit_assets(world, objects, stage='prepared-media')


# refuse metadata refresh until a complete admitted catalog exists; an sfx intake_audio gained after the last full pass
# joins the end of act 1's sounds, where prepare_audio places it
def refresh():
    if not lib.catalog_file().is_file():
        raise SystemExit('Angel Island has no admitted media catalog to refresh; run its source-art preflight first')
    catalog = lib.read_catalog()
    budget = catalog.get('sourceArtBudget', {})
    if budget.get('status') != 'source-art-pass':
        raise SystemExit('Angel Island source-art admission is incomplete; metadata refresh cannot establish it')
    lib.CATALOG.clear()
    lib.CATALOG.update(catalog)
    lib.refresh_records({})
    audio = lib.load_module(OWNERS[3])
    held = {record['name'] for record in lib.CATALOG['sounds']}
    lib.CATALOG['sounds'] += [audio.sfx_record(lib, sound_id) for sound_id, (name, _) in audio.SFX_NAMES.items() if name not in held]
    # the stored pass is the last full run's; the refresh admits again under today's limits & fails as main() does
    report = finish(budget['world'], budget['objects'])
    if report['failures']:
        print(json.dumps({'status': report['status'], 'totalSourceCostumes': report['totalSourceCostumes'], 'failures': report['failures']}, indent=2))
        raise SystemExit(2)


# measure source art without creating a speculative catalog or thousands of unadmitted pngs
def preflight():
    owners_before = lib.owner_records([Path(__file__), *OWNERS])
    revision = subprocess.run(['git', '-C', str(lib.SOURCE), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', '-C', str(lib.SOURCE), 'status', '--porcelain'], check=True, capture_output=True, text=True).stdout
    if revision != lib.COMMIT or dirty:
        raise ValueError('Angel Island intake requires the clean pinned skdisasm checkout at ' + lib.COMMIT)
    inventories = [lib.PROJECT / f'reference/angel-island/source-inventory-act{act}.json' for act in (1, 2)]
    missing = [lib.rel(path) for path in inventories if not path.is_file()]
    if missing:
        raise ValueError(f'{", ".join(missing)} missing; run tools/media/decode-level.py --zone angel-island for both acts')
    world = lib.load_module(OWNERS[0]).measure_world()
    objects = lib.load_module(OWNERS[2]).measure_objects()
    if owners_before != lib.owner_records([Path(__file__), *OWNERS]):
        raise ValueError('Angel Island intake owner changed during preflight; rerun on stable source')
    report = admit_assets(world, objects)
    receipt = {
        'schemaVersion': 1, 'status': 'reference inputs verified; source-art admission reported separately',
        'gameplayAcceptance': False, 'commit': lib.COMMIT,
        'budgetStatus': report['status'], 'sources': list(lib.SOURCES.values()),
        'owners': owners_before,
        'decodedInventories': [{'path': lib.rel(path), 'sha256': lib.sha(path.read_bytes())} for path in inventories],
        'note': 'No prepared media catalog or gameplay acceptance is implied. Original audio verification is in audio-validation.json.',
    }
    lib.write_atomic(lib.ZONE / 'source-intake.json', (json.dumps(receipt, indent=2) + '\n').encode())
    return report


def main():
    started = time.perf_counter()
    admission = preflight()
    if admission['status'] != 'source-art-pass':
        print(json.dumps({'status': admission['status'], 'totalSourceCostumes': admission['totalSourceCostumes'], 'candidateExcesses': admission['candidateExcesses'], 'failures': admission['failures'], 'mediaEmitted': False, 'seconds': round(time.perf_counter() - started, 1)}, indent=2))
        raise SystemExit(2)
    owners_before = lib.owner_records([Path(__file__), *OWNERS])
    lib.CATALOG['act2'] = {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}, 'objectRoles': {}}
    world = lib.load_module(OWNERS[0]).prepare_world()
    objects = lib.load_module(OWNERS[2]).prepare_objects()
    lib.load_module(OWNERS[3]).prepare_audio(lib)
    if owners_before != lib.owner_records([Path(__file__), *OWNERS]):
        raise ValueError('Angel Island intake owner changed during media preparation; rerun on stable source')
    lib.CATALOG['status'] = PREPARED_STATUS
    lib.CATALOG['sourceArtBudget'] = admission
    report = finish(world, objects)
    print(json.dumps({'status': report['status'], 'totalSourceCostumes': report['totalSourceCostumes'], 'failures': report['failures'], 'seconds': round(time.perf_counter() - started, 1)}, indent=2))
    if report['failures']:
        raise SystemExit(2)
