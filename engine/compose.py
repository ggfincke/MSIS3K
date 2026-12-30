# engine/compose.py
# compose a zone's factories in python for the node build, or write the exact compose snapshot

import argparse
import errno
import functools
import hashlib
import importlib
import importlib.machinery
import importlib.util
import json
import math
import os
import re
import stat
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
# run as a script, python puts engine/ first on the path; the twins import as engine.<module> from the repo root
if __name__ == '__main__':
    sys.path[0] = str(ROOT)
    # the workload launcher runs only at the cli boundary, outside the composition import graph
    from runpy import run_path
    run_path(str(ROOT / 'tools/verify/coordinator.py'))['guard_python']()

# every repo file this process opens to read, by repo path, hooked before the twins import so their own reads count
_OPENED = {}
_WRITING = os.O_WRONLY | os.O_RDWR


def _record_open(event, args):
    if event != 'open' or not isinstance(args[0], (str, bytes, os.PathLike)):
        return
    mode, flags = args[1], args[2]
    if set(mode) & set('wax+') if isinstance(mode, str) else isinstance(flags, int) and flags & _WRITING:
        return
    path = os.path.abspath(os.fsdecode(args[0]))
    if path.startswith(str(ROOT) + os.sep):
        _OPENED[Path(path).relative_to(ROOT).as_posix()] = True


sys.addaudithook(_record_open)

from engine.player.characters import finish as finish_characters
from engine.core.fence import fence_costume
from engine.core.js_compat import js_dumps, js_entries, js_loads, node_path_join, ordered_unique
from engine.core.maps import BY_ID, map_ids, selectable_acts, zone_maps
from engine.objects.runtime import row_pin_text
from engine.presentation.audio import sk_sound_index
from engine.presentation.stage import BLANK_COSTUME, HELD_COSTUME_TARGETS, PRESERVED_TARGETS
from engine.session.progress import ZONE_ORDER
from engine.presentation.raster import read_png
from engine.core.view import PROFILES, VIEW
from engine.world.water import water_reach_cells
from engine.presentation.zone_select import create_zone_select
from scratch_agent.composition import Unit, check_unique, ref, unresolved

# cli for tools/build/zone-host.mjs (--input, --zone-select) & the compose-only tools (--snapshot, --compare, --write-pin,
# --water); usage & io formats: engine/NOTES.md#main
# * identical snapshots do not prove identical archives; the rebuild's archive sha is the gate

# the game-wide donor pin & the engine's own catalogs, which node reads from engine/constants.json (tools/core/engine.mjs)
DONOR_PIN = 'reference/sa3/donor-pin.json'
PREPARED_DONOR_MANIFEST = 'reference/sa3/prepared/manifest.json'
PREPARED_DONOR_ASSET_RE = re.compile(r'reference/sa3/prepared/assets/frame-[0-9]{5}\.png')
ENGINE_CATALOGS = ['assets/engine-catalog.json', 'assets/advance-spindash.json']
PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])
PNG_IEND = b'\x00\x00\x00\x00IEND\xaeB\x60\x82'
_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_HEX32 = re.compile(r'^[0-9a-f]{32}$')
_PIN_KEYS = frozenset({'path', 'sha256', 'repinnedAt', 'reason', 'prepared'})
_SOURCE_KEYS = frozenset({'path', 'sha256', 'repinnedAt', 'reason'})
_META_KEYS = ('semver', 'vm', 'agent')
_STAGE_KEYS = (
    'isStage', 'name', 'volume', 'layerOrder', 'tempo',
    'videoTransparency', 'videoState', 'textToSpeechLanguage',
)
_COSTUME_KEYS = frozenset({
    'name', 'assetId', 'md5ext', 'dataFormat', 'bitmapResolution',
    'rotationCenterX', 'rotationCenterY',
})
_MANIFEST_KEYS = frozenset({'schemaVersion', 'source', 'meta', 'stage', 'targets', 'assets', 'thumbnail'})
_ASSET_KEYS = frozenset({'path', 'sha256', 'md5', 'byteLength', 'width', 'height'})
_EXECUTABLE_KEYS = frozenset({'blocks', 'scripts', 'opcode', 'opcodes', 'commands', 'program', 'executable', 'sourceCode'})


class UnknownZoneError(RuntimeError):
    """A zone folder without a python entry (zones/<zone>/index.py)."""


def load_json(path):
    return js_loads(Path(path).read_text(encoding='utf-8'))


# the build's own tier table (tools/core/tiers.json, which tools/core/tiers.mjs exports as TIERS)
@functools.cache
def load_tiers():
    return load_json(ROOT / 'tools' / 'core' / 'tiers.json')


# a zone's catalog & sounds as its compose takes them: the zone's own (its entry's load_catalog, engine/zone_entry.py
# load_zone_catalog) w/ the engine catalogs riding in the catalog and the engine's jingles after the zone's sounds
_zone_inputs = {}


def load_zone_inputs(zone):
    if zone not in _zone_inputs:
        loaded = zone_entry(zone).load_catalog(str(ROOT / 'zones' / zone))
        engine_catalog, spin_dash = (load_json(ROOT / path) for path in ENGINE_CATALOGS)
        sounds = [*loaded['sounds'], *engine_catalog['sounds']]
        if BY_ID[zone]['issuer'] >= BY_ID['mushroom-hill']['issuer']:
            sk_sound_index(sounds, catalog=loaded['catalog'])
        _zone_inputs[zone] = ({**loaded['catalog'], 'engine': engine_catalog, 'spinDash': spin_dash}, sounds)
    return _zone_inputs[zone]


def _is_finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_pos_int(value):
    return type(value) is int and value > 0


# reject duplicate keys & executable fields when loading prepared donor json
def _passive_object(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError('Duplicate key in prepared donor metadata')
    if doc.keys() & _EXECUTABLE_KEYS:
        raise ValueError('Executable donor material refused')
    return doc


def _load_passive_json(raw):
    return json.loads(raw.decode('utf-8'), object_pairs_hook=_passive_object)


def _check_safe_donor_rel(rel):
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel:
        raise ValueError(f'Unsafe prepared donor path: {rel!r}')
    parts = rel.split('/')
    if any(not part or part in {'.', '..'} or part.startswith('.') for part in parts):
        raise ValueError(f'Unsafe prepared donor path: {rel!r}')


# read a regular, non-executable file under root without following symlinks
def _read_verified_donor_file(root, rel, digest=None):
    _check_safe_donor_rel(rel)
    path = root / rel
    if path.is_symlink() or path.resolve() != path or not path.resolve().is_relative_to(root):
        raise ValueError('Unexpected link in prepared donor: ' + rel)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('Unexpected link in prepared donor: ' + rel) from error
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Non-regular prepared donor file: ' + rel)
        if info.st_mode & 0o111:
            raise ValueError('Executable donor material refused: ' + rel)
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            data = stream.read()
    finally:
        if fd >= 0:
            os.close(fd)
    if digest is not None and hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Prepared donor changed ' + rel)
    return data


def _validate_donor_pin(pin):
    if not isinstance(pin, dict) or not set(pin) <= _PIN_KEYS:
        raise ValueError('Invalid donor-pin.json')
    if not isinstance(pin.get('path'), str) or not pin['path']:
        raise ValueError('Invalid donor-pin.json')
    if not isinstance(pin.get('sha256'), str) or not _HEX64.fullmatch(pin['sha256']):
        raise ValueError('Invalid donor-pin.json')
    for key in ('repinnedAt', 'reason'):
        if key in pin and not isinstance(pin[key], str):
            raise ValueError('Invalid donor-pin.json')
    prepared = pin.get('prepared')
    if (not isinstance(prepared, dict) or set(prepared) != {'path', 'sha256'}
            or prepared['path'] != PREPARED_DONOR_MANIFEST
            or not isinstance(prepared['sha256'], str) or not _HEX64.fullmatch(prepared['sha256'])):
        raise ValueError('Missing or invalid prepared donor pin')
    return prepared


def _validate_donor_stage(stage):
    if not isinstance(stage, dict) or set(stage) != set(_STAGE_KEYS):
        raise ValueError('Prepared donor stage holds unexpected fields')
    if stage['isStage'] is not True or stage['name'] != 'Stage' or not isinstance(stage['videoState'], str):
        raise ValueError('Prepared donor stage holds unexpected fields')
    tts = stage['textToSpeechLanguage']
    if tts is not None and not isinstance(tts, str):
        raise ValueError('Prepared donor stage holds unexpected fields')
    if any(not _is_finite(stage[key]) for key in ('volume', 'layerOrder', 'tempo', 'videoTransparency')):
        raise ValueError('Prepared donor stage holds unexpected fields')


def _validate_donor_costume(costume, target_name, seen):
    if not isinstance(costume, dict) or set(costume) != _COSTUME_KEYS:
        raise ValueError(f'Prepared donor costume in {target_name} holds unexpected fields')
    name = costume['name']
    if not isinstance(name, str) or not name or name in seen:
        raise ValueError(f'Invalid or duplicate prepared costume {target_name}/{name}')
    seen.add(name)
    asset_id, md5ext = costume['assetId'], costume['md5ext']
    if (costume['dataFormat'] != 'png' or not isinstance(asset_id, str)
            or not _HEX32.fullmatch(asset_id) or md5ext != f'{asset_id}.png'):
        raise ValueError(f'Invalid prepared costume asset id {target_name}/{name}')
    if type(costume['bitmapResolution']) is not int or costume['bitmapResolution'] not in (1, 2):
        raise ValueError(f'Invalid prepared bitmapResolution {target_name}/{name}')
    if not (_is_finite(costume['rotationCenterX']) and _is_finite(costume['rotationCenterY'])):
        raise ValueError(f'Invalid prepared rotation center {target_name}/{name}')
    return md5ext


def _validate_donor_costumes(costumes, target_name, referenced):
    if not isinstance(costumes, list) or not costumes:
        raise ValueError(f'Prepared donor target {target_name} has no costumes')
    seen = set()
    for costume in costumes:
        referenced.add(_validate_donor_costume(costume, target_name, seen))


def _validate_donor_asset(md5ext, entry, seen_paths):
    if not isinstance(entry, dict) or set(entry) != _ASSET_KEYS:
        raise ValueError('Prepared donor asset metadata holds unexpected fields: ' + md5ext)
    rel = entry['path']
    valid_path = isinstance(rel, str) and bool(PREPARED_DONOR_ASSET_RE.fullmatch(rel)) and rel not in seen_paths
    valid_hashes = (isinstance(entry['sha256'], str) and bool(_HEX64.fullmatch(entry['sha256']))
                    and isinstance(entry['md5'], str) and bool(_HEX32.fullmatch(entry['md5']))
                    and f"{entry['md5']}.png" == md5ext)
    valid_dims = _is_pos_int(entry['byteLength']) and _is_pos_int(entry['width']) and _is_pos_int(entry['height'])
    if not (valid_path and valid_hashes and valid_dims):
        raise ValueError('Invalid prepared donor asset metadata: ' + md5ext)
    seen_paths.add(rel)


def _validate_donor_assets(assets, referenced):
    if not isinstance(assets, dict) or set(assets) != referenced:
        raise ValueError('Prepared donor asset list differs from referenced costumes')
    seen_paths = set()
    for md5ext, entry in assets.items():
        _validate_donor_asset(md5ext, entry, seen_paths)


def _validate_donor_thumbnail(thumb, targets):
    if not isinstance(thumb, dict) or set(thumb) != {'target', 'costume', 'md5ext'}:
        raise ValueError('Prepared donor thumbnail metadata is invalid')
    thumb_target = next((item for item in targets if item['name'] == thumb['target']), None)
    thumb_costume = next((c for c in thumb_target['costumes'] if c['name'] == thumb['costume']), None) if thumb_target else None
    if not thumb_costume or thumb_costume['md5ext'] != thumb['md5ext']:
        raise ValueError('Prepared donor thumbnail does not match target costumes')


def _validate_donor_targets_and_thumbnail(manifest):
    targets = manifest['targets']
    if not isinstance(targets, list) or len(targets) != len(PRESERVED_TARGETS):
        raise ValueError('Prepared donor targets differ from PRESERVED_TARGETS')
    referenced = set()
    for spec, target in zip(PRESERVED_TARGETS, targets):
        if not isinstance(target, dict) or set(target) != {'name', 'costumes'} or target['name'] != spec['name']:
            raise ValueError('Prepared donor target order differs from PRESERVED_TARGETS at ' + spec['name'])
        _validate_donor_costumes(target['costumes'], spec['name'], referenced)
    _validate_donor_thumbnail(manifest['thumbnail'], targets)
    return referenced


def _validate_donor_manifest(manifest, pin):
    if not isinstance(manifest, dict) or set(manifest) != _MANIFEST_KEYS or type(manifest['schemaVersion']) is not int or manifest['schemaVersion'] != 1:
        raise ValueError('Unsupported prepared donor manifest schema')
    source = manifest['source']
    if (not isinstance(source, dict) or source.get('sha256') != pin['sha256'] or source.get('path') != pin['path']
            or not set(source) <= _SOURCE_KEYS or any(not isinstance(value, str) for value in source.values())):
        raise ValueError('Prepared donor provenance differs from donor-pin.json')
    meta = manifest['meta']
    if not isinstance(meta, dict) or set(meta) != set(_META_KEYS) or any(not isinstance(meta[key], str) for key in _META_KEYS):
        raise ValueError('Prepared donor meta holds unexpected fields')
    _validate_donor_stage(manifest['stage'])
    referenced = _validate_donor_targets_and_thumbnail(manifest)
    _validate_donor_assets(manifest['assets'], referenced)


def _check_donor_png(data, entry):
    if (len(data) != entry['byteLength'] or len(data) < 24 or not data.startswith(PNG_SIGNATURE)
            or not data.endswith(PNG_IEND) or struct.unpack('>I', data[8:12])[0] != 13
            or data[12:16] != b'IHDR' or struct.unpack('>II', data[16:24]) != (entry['width'], entry['height'])
            or hashlib.sha256(data).hexdigest() != entry['sha256']
            or hashlib.md5(data).hexdigest() != entry['md5']):
        raise ValueError('Prepared donor asset changed ' + entry['path'])


class DonorArchive:
    """Read only inert prepared costume metadata and verified pinned PNGs."""

    def __init__(self, root=ROOT):
        root_path = Path(root)
        if root_path.is_symlink():
            raise ValueError('Unexpected link in prepared donor root')
        self._root = root_path.resolve()
        pin = _load_passive_json(_read_verified_donor_file(self._root, DONOR_PIN))
        prepared = _validate_donor_pin(pin)
        manifest = _load_passive_json(_read_verified_donor_file(self._root, PREPARED_DONOR_MANIFEST, prepared['sha256']))
        _validate_donor_manifest(manifest, pin)
        self._source = manifest['source']
        self._meta = manifest['meta']
        self._stage = manifest['stage']
        self._thumbnail = manifest['thumbnail']
        self._assets = manifest['assets']
        self._targets = {target['name']: target for target in manifest['targets']}
        self._cache = {}

    @property
    def stage(self):
        return dict(self._stage)

    @property
    def meta(self):
        return dict(self._meta)

    def target(self, name):
        return self._targets.get(name)

    def asset(self, path):
        if path in self._cache:
            return self._cache[path]
        entry = self._assets.get(path)
        if not entry:
            return None
        data = _read_verified_donor_file(self._root, entry['path'], entry['sha256'])
        _check_donor_png(data, entry)
        self._cache[path] = data
        return data


_donor_archive = None


def donor_archive():
    global _donor_archive
    if _donor_archive is None:
        _donor_archive = DonorArchive()
    return _donor_archive


# tools/build/zone-host.mjs donorFor: the zone may draw new art from a preserved donor costume, its png bytes & rotation
# centre in the png's pixels
def donor_for(archive):
    def donor(name, costume_name):
        target = archive.target(name)
        costume = next((c for c in target['costumes'] if c['name'] == costume_name), None) if target else None
        data = archive.asset(costume['md5ext']) if costume else None
        if not data:
            raise ValueError(f'Missing donor costume {name} / {costume_name}')
        return {'bytes': data, 'center': {'x': costume['rotationCenterX'], 'y': costume['rotationCenterY']}}
    return donor


# tools/build/zone-host.mjs donorNamesFor: a preserved target's costume names in the order the build adds them
def donor_names_for(archive):
    def donor_names(name):
        return [costume['name'] for costume in archive.target(name)['costumes']]
    return donor_names


# tools/core/archives.mjs archiveId: the profile ('scratch-act12' for scratch), a tier other than max & site, '-standalone'
def archive_id(view, acts, tier='max', standalone=False):
    base = view['name'] + '-act' + ''.join(str(act) for act in acts) if view['name'] == 'scratch' else view['name']
    return base + ('' if tier in ('max', 'site') else '-' + tier) + ('-standalone' if standalone else '')


# the pngs engine/presentation/raster.py read_png decodes: 8-bit, non-interlaced, rgba (6) or indexed (3)
def readable_png(data):
    return data.startswith(PNG_SIGNATURE) and len(data) > 28 and data[24] == 8 and data[25] in (3, 6) and data[28] == 0


# a byte array's exact form: a png read_png decodes as the sha of its decoded pixels (width & height as u32 big-endian,
# then the rgba bytes), any other byte array as the sha of its bytes
def byte_form(data):
    data = bytes(data)
    if not readable_png(data):
        return {'bytes_sha256': hashlib.sha256(data).hexdigest()}
    image = read_png(data)
    return {'png_rgba_sha256': hashlib.sha256(struct.pack('>II', image['width'], image['height']) + bytes(image['data'])).hexdigest()}


# the exact form's stand-ins for what json can't hold: byte arrays as byte_form, functions as '[function]' & a
# namespace of functions (blocks.gamepad) as the object of them
def exact_default(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return byte_form(value)
    if callable(value):
        return '[function]'
    if isinstance(value, SimpleNamespace):
        return vars(value)
    raise TypeError(f'No exact json form for {type(value).__name__}')


# a generated image's sha256 beside its bytes hashes the encoded png, which differs between node's & python's zlib, so
# the exact form writes BYTES_SHA in its place (the bytes' own form already stands for the pixels)
BYTES_SHA = '[sha256 of bytes]'


def _mask_bytes_shas(value):
    if isinstance(value, (list, tuple)):
        return [_mask_bytes_shas(element) for element in value]
    if not isinstance(value, dict) or isinstance(value, SimpleNamespace):
        return value
    has_bytes = isinstance(value.get('bytes'), (bytes, bytearray, memoryview))
    return {key: BYTES_SHA if has_bytes and key == 'sha256' else _mask_bytes_shas(element) for key, element in value.items()}


# the exact json text of a value (-0 kept, bytes & functions stood in for)
def exact_dumps(value):
    return js_dumps(_mask_bytes_shas(value), negative_zero=True, default=exact_default)


# a zone folder w/ hyphens imports as zones.<name w/ underscores> (zones.marble_garden.world.world), so zone twins
# import each other w/ plain absolute imports
def _alias_zone_packages():
    for folder in sorted((ROOT / 'zones').iterdir()):
        name = 'zones.' + folder.name.replace('-', '_')
        if folder.is_dir() and '-' in folder.name and name not in sys.modules:
            spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
            spec.submodule_search_locations = [str(folder)]
            sys.modules[name] = importlib.util.module_from_spec(spec)


# a module path w/ the folders' own names (engine/objects/rows, zones/marble-garden/objects/platforms) -> its python
# module (engine.objects.rows, zones.marble_garden.objects.platforms)
def twin_name(module_path):
    return module_path.replace('-', '_').replace('/', '.')


def load_twin(module_path):
    if module_path.startswith('zones/'):
        importlib.import_module('zones')
        _alias_zone_packages()
    return importlib.import_module(twin_name(module_path))


# the zone's python entry (zones/<zone>/index.py) & its compose
def zone_entry(zone):
    if not (ROOT / 'zones' / zone / 'index.py').exists():
        raise UnknownZoneError(f'Unknown zone {zone}: zones/{zone}/index.py is missing')
    return load_twin(f'zones/{zone}/index')


# how the build assembles a zone's factories into targets: the stage takes each factory's stage declarations, the
# hidden simulation sprite the game's scripts & four factories' procedures, & the other targets follow the stage
_DECLARATION_LISTS = (('physics', 'declarations'), ('game', 'declarations'), ('objects', 'declarations'),
                      ('presentation', 'stageDeclarations'), ('audio', 'stageDeclarations'))
_SIMULATION_LISTS = (('game', 'scripts'), ('physics', 'procedures'), ('game', 'procedures'),
                     ('presentation', 'procedures'), ('objects', 'procedures'))
_TARGET_LISTS = (('presentation', 'targets'), ('objects', 'targets'), ('audio', 'targets'))


# each declaration id has one owning factory, never a silent override; the stage's declarations as refs, in order
def check_declarations(parts):
    entries = [(declaration['id'], part, key, i) for part, key in _DECLARATION_LISTS
               for i, declaration in enumerate(parts[part][key])]
    check_unique(((id, part) for id, part, _, _ in entries), 'declaration')
    return [ref(part, key, i) for _, part, key, i in entries]


def assembly(parts, simulation):
    """The definitions the build compiles a composed zone as, by reference into its factories (resolve_refs).

    The stage comes first & the hidden simulation sprite (the manifest's simulation) last, at the plan's simulation
    index, so it sits above the audio workers & never shifts another sprite's layering. tools/build/zone-host.mjs assemble
    resolves the refs to the factories' own entries, which its layout then places.
    """
    stage = {'id': 'stage', 'name': 'Stage', 'declarations': check_declarations(parts), 'scripts': [], 'procedures': []}
    entries = {kind: [ref(part, key, i) for part, key in _SIMULATION_LISTS if key == kind
                      for i in range(len(parts[part][key]))] for kind in ('scripts', 'procedures')}
    targets = [ref(part, key, i) for part, key in _TARGET_LISTS for i in range(len(parts[part][key]))]
    return {'definitions': [stage, *targets, {**simulation, 'declarations': [], **entries}], 'simulation': len(targets) + 1}


# the procedures the multi-zone merge defines after the compose (tools/build/multi_zone.py zone_procedures), which a zone calls
MERGE_PROCEDURES = ('s3k_zone_defaults', 's3k_zone_reset', 's3k_zone_refill')


# each target as assembly assembles it, w/ its units named by the factory that emitted them: the simulation first
def _assembled_targets(parts):
    units = [Unit(part + ' ' + key[:-1], entry['id'], entry['file']) for part, key in _SIMULATION_LISTS
             for entry in parts[part][key]]
    yield 'the simulation', [], units
    for part, key in _TARGET_LISTS:
        for target in parts[part][key]:
            units = [Unit(part + ' ' + kind[:-1], entry['id'], entry['file']) for kind in ('scripts', 'procedures')
                     for entry in target.get(kind, [])]
            yield target['name'], target.get('declarations', []), units


# * a call or a variable, list or message id is a string no import checks, and the toolkit's own error names a block
# path, not the id; so every reference must resolve here, where the factory & unit can be named
def check_references(parts, multi):
    stage = {declaration['id'] for part, key in _DECLARATION_LISTS for declaration in parts[part][key]}
    problems = []
    for target, declarations, units in _assembled_targets(parts):
        defined = {unit.id for unit in units if 'signature' in unit.tree}
        defined.update(MERGE_PROCEDURES if multi is not None and target == 'the simulation' else ())
        for problem in unresolved(units, defined, stage | {declaration['id'] for declaration in declarations}):
            unit = problem.unit
            problems.append(f'{unit.owner} {unit.id} calls {problem.ref}, which {target} does not define'
                            if problem.kind == 'call' else
                            f'{unit.owner} {unit.id} names {problem.ref}, which neither the stage nor {target} declares')
    if problems:
        raise ValueError('Unresolved references: ' + '; '.join(problems[:12]) + ('; ...' if len(problems) > 12 else ''))


def archive_maps(zone, acts, *, combined=False):
    """Expand a public archive selection once, before any zone factory sees it."""
    maps = zone_maps(zone)
    declared = zone_entry(zone).manifest['acts']
    if sorted(map(int, declared)) != [entry['act'] for entry in maps]:
        raise ValueError(f'{zone} manifest maps differ from engine/maps.json')
    if combined:
        acts = [act for act in acts if any(entry['shown'] == act for entry in maps)]
    return map_ids(zone, acts)


# a missing private map can otherwise compile cleanly when both the declarations and the lookup skip it
def check_map_tables(zone, acts, physics):
    tables = {d['id'] for d in physics['declarations'] if d['kind'] == 'list'
              and re.fullmatch(r'act\d+_(layout|chunk_tiles|collision_indices)', d['id'])}
    expected = {f'act{act}_{table}' for act in acts for table in ('layout', 'chunk_tiles', 'collision_indices')}
    if tables != expected:
        raise ValueError(f'{zone} collision tables differ from the selected maps: {sorted(tables ^ expected)}')


# one zone composed as tools/build/build.mjs composeZone composes it; the options (standalone, pin) are compose-input.json's
# fields past zone & profile, w/ the catalog, sounds & donor helpers filled in, and pin=None composes unpinned
# * audio.sounds is the sound catalog list the compose took, which the build imports each sound from by name
def compose_zone(zone, view, acts, tier, ui_root, *, multi=None, **options):
    entry = zone_entry(zone)
    acts = archive_maps(zone, acts, combined=multi is not None)
    if BY_ID[zone]['issuer'] >= BY_ID['mushroom-hill']['issuer']:
        view = {**view, 'zoneId': zone, 'mhzCharacters': True}
    catalog, sounds = load_zone_inputs(zone)
    archive = donor_archive()
    parts = entry.compose(view=view, acts=acts, tier=tier, catalog=catalog, sounds=sounds,
                          ui_root=ui_root, donor=donor_for(archive), donor_names=donor_names_for(archive),
                          multi=multi, **options)
    check_map_tables(zone, acts, parts['physics'])
    parts['audio'] = {**parts['audio'], 'sounds': sounds}
    # a characters build (turbowarp) checks the player record & adds its swap (engine/player/characters.py finish)
    finish_characters(parts, view)
    check_declarations(parts)
    check_references(parts, multi)
    return parts


# every catalog entry's sha by its repo path: the art & sounds intake pins
def catalog_pins(value, pins):
    if isinstance(value, list):
        for element in value:
            catalog_pins(element, pins)
    elif isinstance(value, dict):
        if isinstance(value.get('path'), str) and isinstance(value.get('sha256'), str):
            pins[os.path.normpath(value['path'])] = value['sha256']
        for element in value.values():
            catalog_pins(element, pins)
    return pins


# the repo files the compose read that the build must hash: python sources (the import walk's), build outputs & art
# its catalog pins are left out, the pinned art once its bytes match the pin. the check: tools/build/build.mjs checkReads
def observed_reads(catalog=None):
    pins, reads = None, []
    for path in _OPENED:
        if path.endswith(('.py', '.pyc')) or '/generated/' in path:
            continue
        pins = catalog_pins(catalog, {}) if pins is None else pins
        if path not in pins:
            reads.append(path)
        elif hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != pins[path]:
            raise ValueError('Asset intake changed ' + path)
    return sorted(reads)


def write_reads(out_dir, catalog=None):
    (Path(out_dir) / 'reads.json').write_text(js_dumps(observed_reads(catalog)), encoding='utf-8')


# each generated byte array leaves the json as a file at its entry's path, w/ the sha the build checks it by
def _externalise_bytes(value):
    if isinstance(value, list):
        return [_externalise_bytes(element) for element in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, element in value.items():
        if isinstance(element, (bytes, bytearray)):
            if not isinstance(value.get('path'), str):
                raise ValueError(f'Generated bytes under {key!r} have no entry path to be written at')
            path = Path(value['path'])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(element)
            out[key] = {'$file': {'path': value['path'], 'sha256': hashlib.sha256(element).hexdigest()}}
        else:
            out[key] = _externalise_bytes(element)
    return out


# a composition written as out_dir/name for node, its generated bytes as files beside their entries' paths
def write_composed(value, out_dir, name):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / name).write_text(js_dumps(_externalise_bytes(value), negative_zero=True), encoding='utf-8')


def compose_input(input_path, out_dir):
    request = load_json(input_path)
    view = PROFILES[request['profile']]
    pin = {'pin': request['pin']} if 'pin' in request else {}
    parts = compose_zone(request['zone'], view, request['acts'], request['tier'], request['uiRoot'],
                         multi=request.get('multi'), standalone=request.get('standalone', False), **pin)
    plan = assembly(parts, zone_entry(request['zone']).manifest['simulation'])
    maps = archive_maps(request['zone'], request['acts'], combined=request.get('multi') is not None)
    write_composed({**parts, 'assembly': plan, 'mapIds': maps}, out_dir, 'composition.json')
    write_reads(out_dir, load_zone_inputs(request['zone'])[0])


# a zone's act start png its own act select shows, by act
def menu_shot(zone):
    return lambda act: node_path_join(str(ROOT / 'zones' / zone), 'assets', 'menu', 'act' + str(act) + '.png')


def selector_zones(held):
    picks = []
    for index, item in enumerate(held, 1):
        zone = item['zone']
        acts = selectable_acts(zone)
        if acts:
            picks.append({'id': zone, 'index': index, 'title': item['title'], 'acts': acts, 'shot': menu_shot(zone)})
    return picks


def compose_zone_select(input_path, out_dir):
    request = load_json(input_path)
    zones = selector_zones(request['zones'])
    zone_select = create_zone_select(view=PROFILES[request['profile']], zones=zones, ui_root=request['uiRoot'])
    write_composed(zone_select, out_dir, 'zone-select.json')
    write_reads(out_dir)


# the costumes each held sprite (engine/presentation/stage.py HELD_COSTUME_TARGETS) of a composed zone holds, in
# tools/build/build.mjs composeZone's order: the donor's preserved costumes, each art assignment's entries, the blank w/o art
# & the fence last; a later multi-zone zone numbers by the union over earlier ones (tools/build/multi-zone.mjs heldCostumes)
def held_names(view, parts):
    preserved_targets = {target['name'] for target in PRESERVED_TARGETS}
    assignments = [*parts['presentation']['media'], parts['objects']['media'], parts['objects']['giantMedia']]
    fenced_targets = [*parts['presentation']['fencedTargets'], *parts['objects']['fencedTargets']]
    names = {}
    for name in HELD_COSTUME_TARGETS:
        preserved = donor_names_for(donor_archive())(name) if name in preserved_targets else []
        art = [entry['name'] for assignment in assignments if assignment['targetName'] == name
               for entry in assignment['entries']]
        fenced = view['fencing'] and name in fenced_targets
        names[name] = [*preserved, *art, *([] if preserved or art else [BLANK_COSTUME]),
                       *([fence_costume['record']['name']] if fenced else [])]
    return names


def union_names(earlier):
    return {name: ordered_unique([costume for names in earlier for costume in names[name]]) for name in HELD_COSTUME_TARGETS}


# a zone's manifest & sound catalog entries as the snapshot records them
def zone_meta(zone, manifest):
    _, sounds = load_zone_inputs(zone)
    return {'manifest': manifest, 'sounds': [{'name': s['name'], 'sha256': s['sha256']} for s in sounds]}


# the multi-zone project's archive: each held zone composed w/ the multi opt-in (held: the union of the earlier zones'
# held costume names), then the zone select over them
def multi_archive(held, view, acts, tier, ui_root):
    zones, earlier = {}, []
    for i, zone in enumerate(held):
        multi = {'index': i + 1, 'count': len(held), 'zones': list(held), 'held': union_names(earlier)}
        zones[zone] = compose_zone(zone, view, acts, tier, node_path_join(ui_root, zone), multi=multi)
        earlier.append(held_names(view, zones[zone]))

    # each zone's act cards come from the start pngs its own act select shows
    picks = selector_zones([{'title': zone_entry(zone).manifest['name'].upper(), 'zone': zone} for zone in held])
    zone_select = create_zone_select(view=view, zones=picks, ui_root=node_path_join(ui_root, 'multi'))
    return {'zones': zones, 'zoneSelect': zone_select}


# every archive the zone's manifest lists, composed as the build composes it (--snapshot); the multi-zone project's
# snapshot holds each held zone's composition & the zone select
def snapshot(zone, out_path):
    zone_root = ROOT / 'zones' / zone
    manifest = load_json(zone_root / 'manifest.json')
    multi = manifest.get('zones')
    if multi is None:
        zone_entry(zone)
        result = {'zone': zone_meta(zone, manifest), 'archives': {}}
    else:
        # tools/build/zone-host.mjs loadProject: a zone's act 2 clear enters the project's next zone, so the project holds its
        # zones in game order
        game_order = [next((i for i, (id, _) in enumerate(ZONE_ORDER) if id == entry['id']), -1) for entry in multi]
        if any(place < 0 or i > 0 and place <= game_order[i - 1] for i, place in enumerate(game_order)):
            raise ValueError(f'zones/{zone}/manifest.json must list its zones in ZONE_ORDER (engine/session/progress.py)')
        held = [entry['id'] for entry in multi]
        # the project's own entry (zones/multi/index.py) holds the manifest it records
        manifest = load_twin(f'zones/{zone}/index').manifest
        held_meta = [zone_meta(z, zone_entry(z).manifest) for z in held]
        result = {'zone': {'manifest': manifest, 'held': held_meta}, 'archives': {}}
    tiers = load_tiers()
    for archive in manifest['archives']:
        profile, acts = archive['profile'], archive['acts']
        tier, standalone = archive.get('tier', 'max'), archive.get('standalone', False)
        if profile not in PROFILES:
            raise ValueError('Unknown profile ' + profile)
        if tier not in tiers:
            raise ValueError('Unknown tier ' + tier)
        view = PROFILES[profile]
        id = archive_id(view, acts, tier, standalone)
        # ui art paths name the folder the build would write it to; this tool writes none
        ui_root = node_path_join(str(zone_root), 'generated', 'compose-snapshot', id, 'ui')
        if multi is None:
            result['archives'][id] = compose_zone(zone, view, acts, tiers[tier], ui_root, standalone=standalone)
        else:
            result['archives'][id] = multi_archive(held, view, acts, tiers[tier], ui_root)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(exact_dumps(result), encoding='utf-8')
    print(f'wrote {out_path} ({", ".join(result["archives"])})')


# the first (up to 20) paths at which two snapshots differ, as 'path: a -> b'; a media entry's path names where the
# build reads a file whose bytes & sha the entry pins, so moved or relativised paths are no difference
def compare(a_path, b_path):
    differences = []
    MISSING = object()

    def text(value):
        return 'undefined' if value is MISSING else js_dumps(value, negative_zero=True)[:120]

    # js ===: numbers by value (-0 is 0), other scalars by type & value; MISSING only equals itself
    def same(x, y):
        if x is MISSING or y is MISSING:
            return x is y
        if isinstance(x, bool) or isinstance(y, bool):
            return x is y
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return x == y
        return type(x) is type(y) and not isinstance(x, (dict, list)) and x == y

    def walk(x, y, path):
        if len(differences) >= 20 or same(x, y):
            return
        # a key one side lacks reads as js's undefined, apart from null
        if x is MISSING or y is MISSING:
            differences.append(f'{path}: {text(x)} -> {text(y)}')
            return
        if path.endswith('.path') and isinstance(x, str) and isinstance(y, str):
            return
        if not (isinstance(x, dict) and isinstance(y, dict) or isinstance(x, list) and isinstance(y, list)):
            differences.append(f'{path}: {text(x)} -> {text(y)}')
            return
        if isinstance(x, list):
            if len(x) != len(y):
                differences.append(f'{path}: length {len(x)} -> {len(y)}')
            for i, (u, v) in enumerate(zip(x, y)):
                walk(u, v, f'{path}[{i}]')
            return
        for key in dict.fromkeys([*x, *y]):
            walk(x.get(key, MISSING), y.get(key, MISSING), f'{path}.{key}')
    walk(load_json(a_path), load_json(b_path), '')
    print('\n'.join(differences) if differences else 'identical')
    return not differences


# every full archive composed unpinned must hold the same rows, including character variants and private arenas
def write_pin(zone):
    zone_root = ROOT / 'zones' / zone
    manifest = load_json(zone_root / 'manifest.json')
    if 'zones' in manifest:
        raise ValueError(f'--write-pin takes a zone with its own object rows, not {zone}')
    zone_entry(zone)
    tiers = load_tiers()
    texts = set()
    for archive in manifest['archives']:
        maps = archive_maps(zone, archive['acts'])
        if len(maps) != len(manifest['acts']):
            continue
        view, acts, tier = PROFILES[archive['profile']], archive['acts'], archive.get('tier', 'max')
        standalone = archive.get('standalone', False)
        id = archive_id(view, acts, tier, standalone)
        ui_root = node_path_join(str(zone_root), 'generated', 'compose-snapshot', id, 'ui')
        parts = compose_zone(zone, view, acts, tiers[tier], ui_root, standalone=standalone, pin=None)
        texts.add(row_pin_text(parts['objects']['metadata']['rows'], maps))
    if len(texts) != 1:
        raise ValueError(zone + ' holds ' + ('different rows in its full archives' if texts
                                             else 'no archive holding every map'))
    text = texts.pop()
    path = zone_root / 'rows.pin.json'
    path.write_text(text, encoding='utf-8')
    print(f'wrote {path} ({js_loads(text)["count"]} rows)')


# the zone's water table per act & each such act's chunk layout (--water); w/ half widths & a cell size also reach,
# by half width & act the cells that can show wet art (engine/world/water.py water_reach_cells), for tools/replay/reach-check.mjs
def water(zone, half_widths=None, cell=None):
    entry = zone_entry(zone)
    # an entry w/o a water table (zones/multi) reads as one w/ none
    table = getattr(entry, 'water', None)
    maps = {}
    for act, _ in js_entries(table or {}):
        data = entry.collision_data(int(act))
        maps[act] = {'layout': data['layout'], 'widthChunks': data['widthChunks']}
    result = {'water': table, 'maps': maps}
    if half_widths is not None:
        views = {half: {'halfWidth': half, 'cameraLeadMax': VIEW['cameraLeadMax']} for half in half_widths}
        result['reach'] = {str(half): {act: sorted(water_reach_cells(table[act], maps[act], view, cell)[0]) for act in maps}
                           for half, view in views.items()}
    # a hook (hold, freeze) is a function, which the tools never read
    print(js_dumps(result, default=exact_default))


def main():
    parser = argparse.ArgumentParser(description='Compose a zone in python for the node build, or snapshot, compare, '
                                                 're-pin or read its water.')
    parser.add_argument('--input', help='compose-input.json (see engine/NOTES.md#main)')
    parser.add_argument('--zone-select', help='the zone select\'s input json (see engine/NOTES.md#main)')
    parser.add_argument('--snapshot', action='store_true', help='write the exact snapshot of every archive of --zone')
    parser.add_argument('--zone', help='the zone a snapshot composes')
    parser.add_argument('--compare', nargs=2, metavar=('A', 'B'), help='name the first paths two snapshots differ at')
    parser.add_argument('--write-pin', metavar='ZONE', help='rewrite the zone\'s rows.pin.json from its composed rows')
    parser.add_argument('--water', metavar='ZONE', help='print the zone\'s water tables & chunk layouts as json')
    parser.add_argument('--sounds', metavar='ZONE', help='print the sound catalog list the zone\'s compose takes as json')
    parser.add_argument('--half-widths', help='w/ --water & --cell: also print the wet reach at these view half widths')
    parser.add_argument('--cell', type=int, help='w/ --water & --half-widths: the terrain cell size in px')
    parser.add_argument('--out', help='the output folder (--input, --zone-select) or file (--snapshot)')
    args = parser.parse_args()
    modes = [bool(args.input), bool(args.zone_select), args.snapshot, bool(args.compare), bool(args.write_pin),
             bool(args.water), bool(args.sounds)]
    reach = bool(args.half_widths) and bool(args.cell)
    if modes.count(True) != 1 or bool(args.zone) != args.snapshot or bool(args.out) != any(modes[:3]) \
            or bool(args.half_widths) != bool(args.cell) or reach and not args.water:
        parser.error('use --input FILE --out DIR, --zone-select FILE --out DIR, --snapshot --zone Z --out FILE, '
                     '--compare A B, --write-pin Z, --water Z [--half-widths A,B --cell N] or --sounds Z')
    try:
        if args.snapshot:
            snapshot(args.zone, args.out)
        elif args.zone_select:
            compose_zone_select(args.zone_select, args.out)
        elif args.input:
            compose_input(args.input, args.out)
        elif args.compare:
            sys.exit(0 if compare(*args.compare) else 1)
        elif args.write_pin:
            write_pin(args.write_pin)
        elif args.sounds:
            print(js_dumps(load_zone_inputs(args.sounds)[1]))
        elif reach:
            water(args.water, [int(half) for half in args.half_widths.split(',')], args.cell)
        else:
            water(args.water)
    except UnknownZoneError as error:
        sys.exit(str(error))


if __name__ == '__main__':
    main()
