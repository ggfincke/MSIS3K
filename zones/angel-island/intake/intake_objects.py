# zones/angel-island/intake/intake_objects.py
# angel island's source object frames, exact water variants & per-renderer media accounting

import collections
import functools
import json
import struct
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict

import s3k_assets as lib

water = lib.load_module(Path(__file__).with_name('intake_water.py'))
LEVEL = lib.read_original('zones/angel-island/intake/intake_objects.py', 'LEVEL', str)
MISC = f'{LEVEL}/Misc Object Data'
COMMON = lib.read_original('zones/angel-island/intake/intake_objects.py', 'COMMON', str)
TARGET_OBJECTS = 'S3K objects'
TARGET_RINGS = 'S3K Giant Ring'
TARGET_STORY = 'Angel Island Story'
RENDER_RESERVATIONS = 2
INDEXED_FRAMES = []
IMAGES = {}
TARGET_IMAGES = collections.defaultdict(set)
EXCLUSIONS = []
EMIT_MEDIA = True
NATIVE_LIBRARY = None
# poses (act:kind:frame) the library gained after its pages were laid out: collect_objects moves them last, their art
# follows every other pose's & native_draw.py numbers them last (the library's latePoses), so nothing earlier renumbers
LATE_POSES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'LATE_POSES', set)

# these layout objects own collision or control state only and never submit visible mapping art
INVISIBLE_IDS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'INVISIBLE_IDS', set)
KNOWN_IDS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'KNOWN_IDS', set)
# each act's (level tile, nemesis art file) loads over the combined tiles
LEVEL_ART_LOADS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'LEVEL_ART_LOADS', dict)


@functools.cache
def placements(act):
    return json.loads((lib.PROJECT / f'reference/angel-island/decoded/act{act}/objects.json').read_text())


@functools.cache
def level_tiles(act):
    data = bytearray(2048 * 32)
    level = (lib.PROJECT / f'reference/angel-island/decoded/act{act}/tiles/combined.bin').read_bytes()
    data[:len(level)] = level
    loads = LEVEL_ART_LOADS[1] if act == 1 else LEVEL_ART_LOADS[2]
    for tile, name in loads:
        art = lib.decompress(f'{LEVEL}/Nemesis Art/{name}.nem')
        data[tile * 32:tile * 32 + len(art)] = art
    return bytes(data[32:])


@functools.cache
def palette_pair(act):
    return lib.palettes(f'{LEVEL}/Palettes/{"Main" if act == 1 else "Fire"}.bin', f'{LEVEL}/Palettes/{"Water" if act == 1 else "Act 2 Water"}.bin')


@functools.cache
def scene_palette_configurations(act):
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    return tuple({'name': state['name'], 'mode': state['mode'], 'palette': world.palette_at(act, 0, state['palette'], state['mode']), 'banks': world.palette_banks(act, state['mode'])} for state in world.state_specs(act))


# all source scene bases and every bank entry participate in this equality proof, regardless of clock phase
@functools.cache
def possible_dry_colours(act, custom_palette, dry_palettes):
    colours = [set() for _ in range(64)]
    for palette in dry_palettes:
        for index in range(64):
            colours[index].add(palette[index * 3:index * 3 + 3])
    if not custom_palette:
        for config in scene_palette_configurations(act):
            for index in range(64):
                colours[index].add(config['palette'][index * 3:index * 3 + 3])
            for bank in config['banks']:
                for frame in bank['frames']:
                    rgb = lib.genesis_rgb(struct.pack('>' + 'H' * len(frame), *frame))
                    for position, index in enumerate(bank['indices']):
                        colours[index].add(rgb[position * 3:position * 3 + 3])
    return tuple(frozenset(values) for values in colours)


def water_pixels(indexed, act, custom_palette, states, wet):
    colours = possible_dry_colours(act, custom_palette, tuple(dry for _, dry, _ in states))
    unchanged = {index for index, values in enumerate(colours) if values == {wet[index * 3:index * 3 + 3]}}
    return bytes(0 if index in unchanged else index for index in indexed)


def rows_for(act, object_id, frame=None, selector=None):
    rows = [row for row in placements(act) if row['id'] == object_id]
    return rows if selector is None else [row for row in rows if selector(row) == frame]


# a placement's x alone does not prove water is off; the ship art load precedes AIZ2SE_ShipRefresh's water clear
def static_exposure(act, rows, shift=0):
    return [{'minY': row['y'] + shift, 'maxY': row['y'] + shift, 'x': row['x'], 'placement': row['index'], 'flipY': row.get('flipY', False), 'source': 'sonic3k.asm: fixed object position', 'waterEnabled': True} for row in rows]


def interval_exposure(act, rows, above, below, source):
    return [{**entry, 'minY': entry['minY'] - above, 'maxY': entry['maxY'] + below, 'source': source} for entry in static_exposure(act, rows)]


def flip_rgba(rgba, width, height, flip_x, flip_y):
    rows = [rgba[y * width * 4:(y + 1) * width * 4] for y in range(height)]
    if flip_x:
        rows = [b''.join(row[x * 4:x * 4 + 4] for x in reversed(range(width))) for row in rows]
    return b''.join(reversed(rows) if flip_y else rows)


def canonical_shape(width, height, rgba, pivot, flip_x=False, flip_y=False):
    box = lib.crop_box(rgba[3::4], width, height)
    if box is None:
        return None
    if box != (0, 0, width, height):
        rgba = b''.join(rgba[(y * width + box[0]) * 4:(y * width + box[2]) * 4] for y in range(box[1], box[3]))
        pivot = {'x': pivot['x'] - box[0], 'y': pivot['y'] - box[1]}
        width, height = box[2] - box[0], box[3] - box[1]
    common_pivot = {'x': width / 2, 'y': height / 2}
    return {'width': width, 'height': height, 'rgba': flip_rgba(rgba, width, height, flip_x, flip_y), 'pivot': common_pivot, 'sourceLocalOffset': {'x': common_pivot['x'] - pivot['x'], 'y': common_pivot['y'] - pivot['y']}, 'stampFlipX': flip_x, 'stampFlipY': flip_y}


# frame aliases retain source offsets while equal finished pixels use one geometric-centre costume
def emit_image(name, width, height, rgba, pivot, target, act, **metadata):
    source_flip = metadata.get('sourcePieceFlip', {})
    shape = canonical_shape(width, height, rgba, pivot, source_flip.get('x', False), False)
    if shape is None:
        return None
    width, height, rgba, pivot = shape['width'], shape['height'], shape['rgba'], shape['pivot']
    key = (lib.sha(rgba), width, height, pivot['x'], pivot['y'])
    if key not in IMAGES:
        canonical = f'aiz-object-{len(IMAGES):05d}'
        IMAGES[key] = water.emit_rgba('objects', canonical, width, height, rgba, pivot, act=act, **metadata) if EMIT_MEDIA else {'name': canonical, 'width': width, 'height': height, 'pivot': pivot, 'rgbaSha256': key[0]}
    entry = IMAGES[key]
    TARGET_IMAGES[target].add(key)
    return {'image': entry['name'], 'sourceLocalOffset': shape['sourceLocalOffset'], 'stampFlipX': shape['stampFlipX'], 'stampFlipY': False, 'wholeObjectFlipYApplied': metadata.get('wholeObjectFlipYApplied', False)}


# a mapping piece's tile word carries its own priority bit (bit 15), which Render_Sprites adds to the object's art_tile
def piece_high(piece):
    return bool(piece[2] & 0x80)


def piece_box(piece):
    dy, size, _, _, xhi, xlo = piece
    x = xhi << 8 | xlo
    return (x - 65536 if x >= 32768 else x, dy - 256 if dy >= 128 else dy, ((size >> 2) & 3) * 8 + 8, (size & 3) * 8 + 8)


# a native pose whose pieces mix priority bits (Map - Monkey Dude.asm frames 0-2) splits into its low pieces & a
# sibling '<kind>-high' kind marked highPiecesOf, which native_draw.py draws in its high pass at the same row's slot
# * exact only while no high piece overlaps a low one (the VDP's earlier piece would win), & the parts compose whole
def split_high_pieces(kind, frame, art, pieces, line, target):
    high = [piece for piece in pieces if piece_high(piece)]
    if not high or target != TARGET_OBJECTS:
        return None
    if len(high) == len(pieces):
        raise ValueError(f'{kind} frame {frame}: every mapping piece sets the priority bit; native_draw.py reads a whole pose priority from the object art_tile (HIGH_KINDS)')
    low = [piece for piece in pieces if not piece_high(piece)]
    for a in map(piece_box, high):
        for b in map(piece_box, low):
            if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                raise ValueError(f'{kind} frame {frame}: a high mapping piece overlaps a low one, which a pass split cannot order')
    width, height, whole, pivot = lib.render_mapping(art, pieces, line)
    composed = bytearray(width * height)
    for part in [low, high]:
        w, h, pixels, origin = lib.render_mapping(art, part, line)
        left, top = pivot['x'] - origin['x'], pivot['y'] - origin['y']
        for y in range(h):
            for x in range(w):
                if pixels[y * w + x]:
                    composed[(top + y) * width + left + x] = pixels[y * w + x]
    assert bytes(composed) == bytes(whole), (kind, frame, 'high and low pieces do not compose to the whole mapping')
    return low, high


# the conditions one native pose is recorded under: its act, where it can meet the water line & how it is coloured
@dataclass(frozen=True)
class PoseContext:
    # the act whose palette pair & water band the pose uses
    act: int
    # reach entries (minY, maxY, waterEnabled, flipY, ...) saying where the pose can meet the water line
    exposures: Sequence = ()
    # the media target whose costume budget holds the pose's images
    target: str = TARGET_OBJECTS
    # (dry, wet) palettes replacing the act's pair
    palette: tuple[bytes, bytes] | None = None
    # extra (name, dry, wet) palette states beside 'normal'
    palette_states: list[tuple[str, bytes, bytes]] | None = None


def add_frame(kind, frame, art, pieces, line, context, **metadata):
    split = split_high_pieces(kind, frame, art, pieces, line, context.target)
    if split:
        low, high = split
        add_mapped_pose(kind, frame, art, low, line, context, **metadata)
        before = len(INDEXED_FRAMES)
        add_mapped_pose(kind + '-high', frame, art, high, line, context, **metadata)
        assert len(INDEXED_FRAMES) == before + 1, (kind, frame, 'empty high pieces')
        INDEXED_FRAMES[-1]['descriptor']['highPiecesOf'] = kind
        return
    add_mapped_pose(kind, frame, art, pieces, line, context, **metadata)


# renders a mapping's pieces from art on a palette line & records the pose, without any priority split
def add_mapped_pose(kind, frame, art, pieces, line, context, **metadata):
    width, height, pixels, pivot = lib.render_mapping(art, pieces, line)
    add_rendered(kind, frame, width, height, pixels, pivot, context, **metadata)


# one indexed pose (a rendered mapping, or advance art indexed on its own palette) cropped, coloured & recorded
def add_rendered(kind, frame, width, height, pixels, pivot, context, **metadata):
    act, exposures, target, palette, palette_states = context.act, context.exposures, context.target, context.palette, context.palette_states
    box = lib.crop_box(pixels, width, height)
    if box is None:
        EXCLUSIONS.append({'kind': kind, 'frame': frame, 'act': act, 'reason': 'empty source mapping pose'})
        return
    original_box = {'width': width, 'height': height, 'pivot': pivot, 'crop': list(box)}
    pixels = lib.crop(pixels, width, box)
    pivot = {'x': pivot['x'] - box[0], 'y': pivot['y'] - box[1]}
    width, height = box[2] - box[0], box[3] - box[1]
    dry, wet = palette or palette_pair(act)
    states = [('normal', dry, wet), *(palette_states or [])]
    patch_pixels = water_pixels(pixels, act, palette is not None, states, wet)
    descriptor = {'kind': kind, 'frame': frame, 'act': act, 'width': width, 'height': height, 'pivot': pivot, 'sourceBox': original_box, 'target': target, 'indexedSha256': lib.sha(pixels), 'exposure': list(exposures), **metadata}
    INDEXED_FRAMES.append({'descriptor': descriptor, 'indexed': pixels, 'waterPixels': patch_pixels, 'customPalette': palette is not None, 'paletteStates': states})


# which of a mapping kind's frames to record & how: their reach, palette line & colouring
@dataclass(frozen=True)
class KindOptions:
    # layout object id whose placements give every frame a fixed reach when exposures is unset
    object_id: int | None = None
    # mapping frames to record; None records them all
    frames: Iterable[int] | None = None
    # byte offset into the decompressed art
    offset: int = 0
    # frame -> reach entries, replacing the object_id placements
    exposures: Callable[[int], Sequence] | None = None
    # the media target whose costume budget holds the images
    target: str = TARGET_OBJECTS
    # named mapping table inside a shared mapping file
    table: str | None = None
    # frame -> palette line, for frames cut on another line than the kind's
    frame_lines: dict[int, int] | None = None
    # (dry, wet) palettes replacing the act's pair
    palette: tuple[bytes, bytes] | None = None
    # frame -> (dry, wet) palettes replacing palette for that one frame (dplc_kind)
    frame_palettes: dict[int, tuple[bytes, bytes]] | None = None
    # extra (name, dry, wet) palette states beside 'normal'
    palette_states: list[tuple[str, bytes, bytes]] | None = None


def mapping_kind(kind, art_source, mapping, line, act, options=KindOptions(), **metadata):
    art = level_tiles(act) if art_source == 'level' else lib.decompress(art_source)[options.offset:]
    mappings, _ = lib.mapping_frames(mapping, table=options.table)
    selected = list(range(len(mappings))) if options.frames is None else list(options.frames)
    excluded = sorted(set(range(len(mappings))) - set(selected))
    if excluded:
        EXCLUSIONS.append({'kind': kind, 'act': act, 'frames': excluded, 'sourceMapping': mapping, 'reason': 'the selected Sonic-route source routine or placed subtype does not reference these mapping frames'})
    for frame in selected:
        reach = options.exposures(frame) if options.exposures else static_exposure(act, rows_for(act, options.object_id)) if options.object_id is not None else []
        context = PoseContext(act, reach, options.target, options.palette, options.palette_states)
        add_frame(kind, frame, art, mappings[frame], (options.frame_lines or {}).get(frame, line), context, sourceArt=art_source, sourceMapping=mapping, artByteOffset=options.offset, **metadata)


# the layout object id whose placements pick each shared kind's frames
COMMON_OBJECT_IDS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'COMMON_OBJECT_IDS', dict)
# kinds whose mapping file differs from lib.COMMON_SPECS
COMMON_MAPPINGS = {'monitor': f'{COMMON}/Monitors/Map - Monitor.asm', 'explosion': f'{COMMON}/Enemy Misc/Map - Explosion.asm'}
# the frames each spring direction shows, the frames every monitor shows & why a starpost frame is left out
SPRING_FRAMES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'SPRING_FRAMES', dict)
MONITOR_FRAMES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'MONITOR_FRAMES', list)
STARPOST_UNUSED = lib.read_original('zones/angel-island/intake/intake_objects.py', 'STARPOST_UNUSED', str)


# the shared kinds' art; the monitor's icons continue past the monitor bank with the life icon
def common_art(kind, art_source, offset):
    art = lib.decompress(art_source)[offset or 0:]
    if kind == 'monitor':
        art = art.ljust(25088, b'\0') + lib.decompress(f'{COMMON}/HUD Icon/Sonic Life Icon.nem')
    return art


# the placed rows of a shared kind (the monitor's include the cutscene object 128)
def common_source_rows(kind, act):
    source_rows = rows_for(act, COMMON_OBJECT_IDS[kind])
    if kind == 'monitor':
        source_rows += rows_for(act, 128)
    return source_rows


# mapping frame -> the placed rows whose subtype selects it, for the kinds whose subtype picks frames
def common_selections(kind, source_rows):
    selections = {}
    if kind == 'spring':
        for row in source_rows:
            direction = row['subtype'] >> 4
            selected = SPRING_FRAMES[direction]
            for frame in selected:
                selections.setdefault(frame + (11 if row['subtype'] & 2 else 0), []).append(row)
    elif kind == 'spikes':
        for row in source_rows:
            selections.setdefault(row['subtype'] >> 4, []).append(row)
    elif kind == 'monitor':
        for row in source_rows:
            for frame in [*MONITOR_FRAMES, row['subtype'] + 1]:
                selections.setdefault(frame, []).append(row)
    return selections


# why a shared kind's mapping frame is left out, or None when it is recorded
def common_exclusion(kind, frame, selections):
    if kind == 'checkpoint' and frame == 3:
        return STARPOST_UNUSED
    if selections and frame not in selections:
        return 'no Sonic-route placed subtype selects this mapping or animation frame'
    return None


# the checkpoint star's activation orbit: its sine swing sampled every 16 phases around placement y-20
def checkpoint_orbit_reach(act, source_rows):
    sine = struct.unpack('>256h', lib.source('Levels/Misc/sine.bin')[:512])
    shifts = sorted({-20 + ((sine[(phase - 64) % 256] * 0xC00) >> 16) for phase in range(0, 256, 16)})
    return [{**entry, 'flipY': False, 'source': 'sonic3k.asm:sub_2D028 / loc_2D12E; exact 12px activation orbit around placement y-20'} for row in source_rows for shift in shifts for entry in static_exposure(act, [{**row, 'y': row['y'] + shift}])]


# where a shared kind's frame can meet the water line: a fixed envelope for the free-moving kinds, else its placed rows
def common_reach(kind, frame, act, source_rows, selections):
    if kind == 'ring':
        # placed rings stay fixed; the shared spill pool can cross the line after damage in water
        return [{'minY': 0, 'maxY': 3072, 'source': 'engine/objects/runtime.py: ring-spill pool follows the hurt player', 'waterEnabled': True}]
    if kind == 'explosion':
        return [{'minY': 0, 'maxY': 3072, 'source': 'sonic3k.asm: enemy defeat explosion at the defeated enemy', 'waterEnabled': True}]
    if kind == 'monitor':
        return [{'minY': 0, 'maxY': 3072, 'source': 'sonic3k.asm:Obj_MonitorFall / Obj_MonitorFallUpsideDown; collision-dependent body movement gets the complete local-cut envelope', 'waterEnabled': True, 'flipY': row.get('flipY', False), 'placement': row['index'], 'x': row['x']} for row in selections.get(frame, source_rows)]
    if kind == 'checkpoint' and frame == 2:
        return checkpoint_orbit_reach(act, source_rows)
    rows = selections.get(frame, source_rows)
    reach = static_exposure(act, rows)
    if kind == 'spring':
        for row, entry in zip(rows, reach):
            if row['subtype'] >> 4 == 2:
                entry['flipY'] = True
    return reach


# the monitor's falling icons: the first static mapping piece of each frame a placed subtype shows
def monitor_contents(act, art, frames, source_rows, art_source, mapping):
    for frame in sorted({row['subtype'] + 1 for row in source_rows}):
        reach = [{'minY': 0, 'maxY': 3072, 'source': 'sonic3k.asm:Obj_MonitorContents / loc_1D7FC; static first-piece icon rises from the current falling monitor position', 'waterEnabled': True, 'flipY': row.get('flipY', False), 'placement': row['index'], 'x': row['x']} for row in source_rows if row['subtype'] + 1 == frame]
        add_frame('monitor-content', frame, art, [frames[frame][0]], 0, PoseContext(act, reach), sourceArt=art_source, sourceMapping=mapping, sourceMappingFrame=frame, sourcePiece=0, sourceRoutine='sonic3k.asm:loc_1D7FC advances the mapping pointer to its first static piece')


# the starpost's three bonus-star variants, each over the retained starpost bank
def checkpoint_stars(act, art, art_source, offset, source_rows):
    star_map = f'{COMMON}/Starpost/Map - Starpost Stars.asm'
    star_frames, _ = lib.mapping_frames(star_map)
    for variant in [1, 2, 3]:
        source = f'{COMMON}/Starpost/Starpost Stars {variant}.kosm'
        payload = lib.decompress(source)
        assert len(payload) == 96
        # the pinned headers upload only three tiles; the other referenced tiles retain the starpost bank
        combined = bytearray(art)
        combined[:len(payload)] = payload
        for frame in range(3):
            reach = [{'minY': 0, 'maxY': 3072, 'source': 'sonic3k.asm:sub_2D3C8 / loc_2D50A; bonus-star child movement uses the full local-cut envelope', 'waterEnabled': True, 'placement': row['index'], 'x': row['x']} for row in source_rows]
            add_frame(f'checkpoint-bonus-star-{variant}', frame, bytes(combined), star_frames[frame], 0, PoseContext(act, reach), sourceArt=[art_source, source], sourceMapping=star_map, sourceRoutine='sonic3k.asm:sub_2D3C8 queues three tiles at ArtTile_StarPost+8; loc_2D58C selects frames 0/1/2', uploadedTiles=3, retainedArt=art_source, retainedArtByteOffset=offset)


def common_objects(act):
    for kind in ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']:
        _, art_source, mapping, line, offset = lib.COMMON_SPECS[kind]
        mapping = COMMON_MAPPINGS.get(kind, mapping)
        art = common_art(kind, art_source, offset)
        frames, _ = lib.mapping_frames(mapping)
        source_rows = common_source_rows(kind, act)
        selections = common_selections(kind, source_rows)
        for frame, pieces in enumerate(frames):
            reason = common_exclusion(kind, frame, selections)
            if reason:
                EXCLUSIONS.append({'kind': kind, 'frame': frame, 'act': act, 'reason': reason})
                continue
            reach = common_reach(kind, frame, act, source_rows, selections)
            add_frame(kind, frame, lib.common_frame_art(kind, frame, art), pieces, line, PoseContext(act, reach), sourceArt=art_source, sourceMapping=mapping, sourceRoutine=f'sonic3k.asm:Obj_{kind}')
        if kind == 'monitor':
            monitor_contents(act, art, frames, source_rows, art_source, mapping)
        if kind == 'checkpoint':
            checkpoint_stars(act, art, art_source, offset, source_rows)


# floating platform movement -> px it reaches above its row, & plant subtype -> parallax shift
PLATFORM_TRAVEL = lib.read_original('zones/angel-island/intake/intake_objects.py', 'PLATFORM_TRAVEL', dict)
PLANT_SHIFTS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'PLANT_SHIFTS', dict)


def zone_objects(act):
    misc1, misc2 = f'{LEVEL}/Nemesis Art/Misc Art 1.nem', f'{LEVEL}/Nemesis Art/Misc Art 2.nem'
    mapping_kind('collapsing-platform', 'level', f'{MISC}/Map - Collapsing Platform{" 2" if act == 2 else ""}.asm', 2, act, KindOptions(object_id=4, frames=[0]))
    rocks = rows_for(act, 5)
    rock_frames = sorted({row['subtype'] >> 4 & 7 for row in rocks})
    mapping_kind('rock', misc1 if act == 1 else misc2, f'{MISC}/Map - Rock{" 2" if act == 2 else ""}.asm', 1 if act == 1 else 2, act, KindOptions(object_id=5, frames=rock_frames, exposures=lambda frame: static_exposure(act, [row for row in rocks if row['subtype'] >> 4 & 7 == frame])))
    platform_reach = []
    for row in rows_for(act, 81):
        movement = row['subtype'] & 15
        above = PLATFORM_TRAVEL[movement]
        platform_reach.extend(interval_exposure(act, [row], above, 4 if movement == 0 else 0, 'sonic3k.asm:FloatingPlatformIndex / Platform_Vertical64 / Platform_Vertical128'))
    mapping_kind('floating-platform', f'{LEVEL}/Nemesis Art/Cork Floor {act}.nem', f'{MISC}/Map - Floating Platform.asm', 2, act, KindOptions(object_id=81, frames=[0], exposures=lambda _: platform_reach))
    mapping_kind('cork-floor', 'level', f'{MISC}/Map - Cork Floor{" 2" if act == 2 else ""}.asm', 2, act, KindOptions(object_id=42, frames=[0]))
    mapping_kind('falling-log', f'{LEVEL}/Nemesis Art/Falling Log.nem' if act == 1 else misc2, f'{MISC}/Map - Falling Log{" 2" if act == 2 else ""}.asm', 2, act, KindOptions(frames=[0], exposures=lambda _: [{'minY': row['y'], 'maxY': 1284 if act == 1 else 1560, 'source': 'sonic3k.asm:loc_2B6A0 advances one pixel until Water_level', 'waterEnabled': True} for row in rows_for(act, 45)]))
    mapping_kind('falling-log-splash', f'{LEVEL}/Nemesis Art/Falling Log.nem' if act == 1 else misc2, f'{MISC}/Map - Falling Log Splash{" 2" if act == 2 else ""}.asm', 2 if act == 1 else 3, act, KindOptions(exposures=lambda _: [{'minY': row['y'], 'maxY': 1284 if act == 1 else 1560, 'source': 'sonic3k.asm:loc_2B72C follows its falling-log parent', 'waterEnabled': True} for row in rows_for(act, 45)]))
    if act == 1:
        mapping_kind('foreground-tree', 'level', f'{MISC}/Map - Act 1 Tree.asm', 2, act, KindOptions(object_id=9))
        mapping_kind('zipline-peg', f'{LEVEL}/Nemesis Art/Zip Vine.nem', f'{MISC}/Map - Act 1 Zipline Peg.asm', 2, act, KindOptions(object_id=10))
        plant_mapping = f'{MISC}/Map - Foreground Plant.asm'
        plant_frames, _ = lib.mapping_frames(plant_mapping)
        plant_art = lib.decompress(misc1)
        def plant_exposure(frame):
            width, height, indexed, pivot = lib.render_mapping(plant_art, plant_frames[frame], 2)
            box = lib.crop_box(indexed, width, height)
            shifts = PLANT_SHIFTS
            result = []
            for row in rows_for(act, 53):
                if row['subtype'] & 15 != frame:
                    continue
                shift = shifts[row['subtype'] >> 4]
                offsets = {0} if shift is None else {(distance - 112) >> shift for distance in range(-1024, 1025) if distance + ((distance - 112) >> shift) - pivot['y'] + box[3] > -68 and distance + ((distance - 112) >> shift) - pivot['y'] + box[1] < 292}
                assert offsets
                result.extend([{**entry, 'source': 'sonic3k.asm:off_2C24E; exact parallax equation bounded by opaque visibility in the640x360 view'} for offset in sorted(offsets) for entry in static_exposure(act, [{**row, 'y': row['y'] + offset}])])
            return result
        mapping_kind('foreground-plant', misc1, plant_mapping, 2, act, KindOptions(object_id=53, exposures=plant_exposure))
    else:
        wall_rows = rows_for(act, 13)
        mapping_kind('breakable-wall', 'level', f'{MISC}/Map - Breakable Wall.asm', 2, act, KindOptions(object_id=13, frames=sorted({row['subtype'] & 0xE for row in wall_rows}), exposures=lambda frame: [{**reach, 'waterHeights': [1320, 1320], 'source': 'sonic3k.asm:Obj_BreakableWall subtype bit7 deletes the wall when the water latch sets'} for reach in static_exposure(act, [row for row in wall_rows if row['subtype'] & 0xE == frame])]))
        mapping_kind('disappearing-floor', 'level', f'{MISC}/Map - Disappearing Floor.asm', 2, act, KindOptions(object_id=41, table='Map_AIZDisappearingFloor_'))
        mapping_kind('disappearing-floor-splash', misc2, f'{MISC}/Map - Disappearing Floor.asm', 3, act, KindOptions(object_id=41, table='Map_AIZDisappearingFloor2_'))
        for kind, file, high_bit in [('collapsing-log-bridge', 'Collapsing Log Bridge', False), ('drawbridge-fire', 'Draw Bridge Fire', True)]:
            bridge_rows = [row for row in rows_for(act, 44) if bool(row['subtype'] & 0x80) == high_bit]
            def bridge_exposure(frame, bridge_rows=bridge_rows, high_bit=high_bit):
                if high_bit:
                    return [{**reach, 'waterEnabled': row['x'] == 16736 and frame < 3, 'source': 'sonic3k.asm:loc_2AEE2; first bridge frames 0..2 may appear submerged before ship clear; falling fire frames 3..7 begins after boss trigger with water off'} for row in bridge_rows for reach in static_exposure(act, [row])]
                return static_exposure(act, bridge_rows) if frame == 0 else interval_exposure(act, bridge_rows, 0, 512, 'sonic3k.asm:sub_2AFFE child segments retain their initial y, then MoveSprite adds gravity until offscreen')
            mapping_kind(kind, misc2, f'{MISC}/Map - {file}.asm', 2, act, KindOptions(exposures=bridge_exposure))
        flip_rows = rows_for(act, 43)
        mapping_kind('flipping-bridge', misc2, f'{MISC}/Map - Flipping Bridge.asm', 2, act, KindOptions(frames=range(18), exposures=lambda _: [entry for row in flip_rows for segment in range(8) for entry in static_exposure(act, [{**row, 'y': row['y'] + (16 - segment * 4 if row['subtype'] & 0x80 else 32 - segment * 8)}])]))
        mapping_kind('drawbridge', misc2, f'{MISC}/Map - Drawbridge.asm', 2, act, KindOptions(object_id=50, exposures=lambda _: [{**reach, 'waterEnabled': False, 'source': 'sonic3k.asm:AIZ2SE_ShipRefresh; earliest drawbridge pixel 17344 cannot enter the 640px view before water clear'} for reach in interval_exposure(act, rows_for(act, 50), 208, 208, 'sonic3k.asm:sub_2B386 twelve 16px segments rotate about their source pivot')]))
        sine = struct.unpack('>256h', lib.source('Levels/Misc/sine.bin')[:512])
        spike_ys = sorted({sine[angle] >> 5 for angle in range(0, 65, 4)})
        mapping_kind('spiked-log', misc2, f'{MISC}/Map - Spiked Log.asm', 2, act, KindOptions(object_id=46, exposures=lambda _: [entry for row in rows_for(act, 46) for shift in spike_ys for entry in static_exposure(act, [{**row, 'y': row['y'] + shift}])]), sourceRoutine='sonic3k.asm:Obj_AIZSpikedLog / loc_2B81A; angle 0..0x40 step 4, source sine>>5')
        for frame in sorted({row['subtype'] for row in rows_for(act, 47)}):
            mapping_kind('still-sprite', 'level' if frame in [3, 4] else misc2, 'Levels/Misc/Map - Still Sprites.asm', 3 if frame == 4 else 2, act, KindOptions(frames=[frame], exposures=lambda _, frame=frame: static_exposure(act, rows_for(act, 47, frame, lambda row: row['subtype']))))
        mapping_kind('animated-still-sprite', misc2, 'Levels/Misc/Map - Animated Still Sprites.asm', 3, act, KindOptions(object_id=48, frames=range(9), exposures=lambda frame: static_exposure(act, [row for row in rows_for(act, 48) if row['subtype'] == (0 if frame < 5 else 1)])))
        mapping_kind('button', f'{COMMON}/Buttons/Gray Button.nem', f'{COMMON}/Buttons/Map - Button.asm', 0, act, KindOptions(object_id=51, frames=[0, 1]))
        mapping_kind('cutscene-button', f'{COMMON}/Buttons/Gray Button.nem', f'{COMMON}/Buttons/Map - Button.asm', 0, act, KindOptions(object_id=131, frames=[0, 1]))


@functools.cache
def caterkiller_vertical_cycle():
    routine, velocity, cap, flag, count, y = initial = (4, 128, 128, 0, 3, 0)
    offsets = {0}
    for tick in range(1, 513):
        turn = False
        if not flag:
            velocity -= 8
            if velocity <= -cap:
                flag, turn = 1, True
        if flag:
            velocity += 8
            if velocity >= cap:
                flag, velocity, turn = 0, velocity - 8, True
        move = True
        if turn:
            if routine == 4:
                count -= 1
                if count < 0:
                    routine, velocity, cap, flag, move = 6, 256, 256, 0, False
            elif routine == 6:
                routine = 8
            else:
                routine, velocity, cap, flag, count, move = 4, 128, 128, 0, 3, False
        if move:
            y += velocity
        offsets.add(y // 256)
        if (routine, velocity, cap, flag, count, y) == initial:
            assert tick == 252 and min(offsets) == -16 and max(offsets) == 15
            return {'periodTicks': tick, 'integerYOffsets': tuple(sorted(offsets))}
    raise AssertionError('Caterkiller source vertical cycle did not close')


def badniks(act):
    for kind, directory, object_id in [('bloominator', 'Bloominator', 140), ('monkey-dude', 'Monkey Dude', 142), ('caterkiller-jr', 'Caterkiller Jr', 143)]:
        if not rows_for(act, object_id):
            continue
        source = f'{COMMON}/{directory}/{directory}.kosm'
        if kind == 'bloominator':
            mapping_kind(kind, source, f'{COMMON}/{directory}/Map - {directory}.asm', 1, act, KindOptions(object_id=object_id, exposures=lambda frame: static_exposure(act, rows_for(act, 140)) if frame < 4 else [{'minY': 0, 'maxY': 3072, 'source': 'sonic3k.asm:ChildObjDat_86E2A; projectile starts at parent y-16, vy=-0x500 and gravity0x38; full-cut conservative reach', 'waterEnabled': True}]))
        elif kind == 'caterkiller-jr':
            cycle = caterkiller_vertical_cycle()
            mapping_kind(kind, source, f'{COMMON}/{directory}/Map - {directory}.asm', 1, act, KindOptions(object_id=object_id, exposures=lambda _: interval_exposure(act, rows_for(act, 143), -min(cycle['integerYOffsets']), max(cycle['integerYOffsets']), 'sonic3k.asm:loc_87702 / loc_87728 / loc_87758 / loc_8777A; exact252-tick vertical cycle')))
        else:
            # adaptation: departs from the source on purpose: loc_8744C's hand draws frame 6 (the held coconut) w/ the
            # body's line 1, so the rom's coconut changes colour the tick ChildObjDat_8769C throws it on line 0; frame 6
            # is cut on line 0 here (Sonic 3 A.I.R.'s fix), and frames 3 & 4 keep line 1
            mapping_kind(kind, source, f'{COMMON}/{directory}/Map - {directory}.asm', 1, act, KindOptions(object_id=object_id, frame_lines={6: 0}, exposures=lambda _, object_id=object_id: interval_exposure(act, rows_for(act, object_id), 64, 64, f'sonic3k.asm:Obj_{directory.replace(" ", "")} source child motion')))
    monkey_art, monkey_map = f'{COMMON}/Monkey Dude/Monkey Dude.kosm', f'{COMMON}/Monkey Dude/Map - Monkey Dude.asm'
    mapping_kind('monkey-coconut', monkey_art, monkey_map, 0, act, KindOptions(frames=[6], exposures=lambda _: interval_exposure(act, rows_for(act, 142), 80, 512, 'sonic3k.asm:ChildObjDat_8769C / ObjDat3_87674 uses palette 0 and MoveSprite_LightGravity')))
    mapping_kind('caterkiller-tail', monkey_art, monkey_map, 1, act, KindOptions(frames=[3], exposures=lambda _: interval_exposure(act, rows_for(act, 143), 16, 15, 'sonic3k.asm:ObjDat3_87886 uses MonkeyDude frame 3 and the exact Caterkiller vertical cycle')))
    art_source, mapping = f'{COMMON}/Rhinobot/Rhinobot.unc', f'{COMMON}/Rhinobot/Map - Rhinobot.asm'
    dplc = f'{COMMON}/Rhinobot/DPLC - Rhinobot.asm'
    art, (frames, _), loads = lib.source(art_source), lib.mapping_frames(mapping), lib.dplc_frames(dplc, object_format=True)
    for frame in range(4):
        add_frame('rhinobot', frame, lib.dplc_art(art, loads[frame], object_format=True), frames[frame], 1, PoseContext(act, interval_exposure(act, rows_for(act, 141), 64, 128, 'sonic3k.asm:Obj_Rhinobot ground-following patrol and charge')), sourceArt=art_source, sourceMapping=mapping, sourceDplc=dplc)
    # dust has its own slot upload and shares the body's dplc pointer; act 2 deletes this child immediately
    if act == 1:
        for frame in range(4, len(frames)):
            add_frame('rhinobot-dust', frame, lib.dplc_art(art, loads[frame], object_format=True), frames[frame], 0, PoseContext(act, static_exposure(act, rows_for(act, 141))), sourceArt=art_source, sourceMapping=mapping, sourceDplc=dplc, sourceRoutine='sonic3k.asm:loc_86EFC / ObjSlot_87110 / byte_8713A / byte_8714A')
    else:
        EXCLUSIONS.append({'kind': 'rhinobot-dust', 'frames': list(range(4, len(frames))), 'act': act, 'reason': 'sonic3k.asm:loc_86EFC deletes the dust child when Current_zone_and_act is AIZ2'})
    defeated = [row for row in placements(act) if row['id'] in [140, 141, 142, 143]]
    animal_reach = interval_exposure(act, defeated, 128, 512, 'sonic3k.asm:Obj_Animal releases at defeated badnik, falls and then hops until offscreen')
    for animal in ['Blue Flicky', 'Chicken']:
        mapping_kind('animal-' + animal.lower().replace(' ', '-'), f'{COMMON}/Animals/{animal}.nem', f'{COMMON}/Animals/Map - Animals 1.asm', 0, act, KindOptions(exposures=lambda _: animal_reach), sourceRoutine='sonic3k.asm:PLC_Animals_AIZ / byte_2C7BA / Obj_Animal')
    mapping_kind('enemy-score', f'{COMMON}/Enemy Misc/EnemyPtsStarpost.nem', f'{COMMON}/Enemy Misc/Map - Enemy Points.asm', 0, act, KindOptions(exposures=lambda _: interval_exposure(act, defeated, 50, 0, 'sonic3k.asm:Obj_EnemyScore starts at -0x300 velocity, adds 0x18 until upward motion ends')))


def dplc_kind(kind, art_source, mapping, dplc, line, act, options=KindOptions()):
    art, (poses, _), loads = lib.source(art_source), lib.mapping_frames(mapping), lib.dplc_frames(dplc, object_format=True)
    selected = list(range(len(poses))) if options.frames is None else list(options.frames)
    excluded = sorted(set(range(len(poses))) - set(selected))
    if excluded:
        EXCLUSIONS.append({'kind': kind, 'act': act, 'frames': excluded, 'sourceMapping': mapping, 'reason': 'the Sonic-route source animation does not reference these DPLC poses'})
    for frame in selected:
        palette = (options.frame_palettes or {}).get(frame, options.palette)
        context = PoseContext(act, options.exposures(frame) if options.exposures else [], options.target, palette)
        add_frame(kind, frame, lib.dplc_art(art, loads[frame], object_format=True), poses[frame], line, context, sourceArt=art_source, sourceMapping=mapping, sourceDplc=dplc)


def giant_rings(act):
    reaches = interval_exposure(act, rows_for(act, 133), 0, 0, 'sonic3k.asm:Obj_SSEntryRing fixed layout position')
    for kind, stem, dplc in [('giant-ring', 'Entry Ring', 'Special Stage Entry Ring'), ('giant-ring-flash', 'Entry Flash', 'Special Stage Entry Flash')]:
        dplc_kind(kind, f'{COMMON}/SS Entry/{stem}.unc', f'{COMMON}/SS Entry/Map - {stem}.asm', f'{COMMON}/SS Entry/DPLC - {dplc}.asm', 1, act, KindOptions(target=TARGET_RINGS, exposures=lambda _: reaches))


# the breakable wall's broken mapping frames
WALL_FRAGMENTS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'WALL_FRAGMENTS', list)


def vines_and_fragments(act):
    vine_rows = rows_for(act, 6) + rows_for(act, 12)
    # act 1's six zipline children and giant vines can reach every angle during their release; act 2's lone low
    # giant vine uses the source's narrower 19-frame swing while the higher vines remain dry
    reaches = collections.defaultdict(list)
    sine = struct.unpack('>256h', lib.source('Levels/Misc/sine.bin')[:512])
    signed = lambda value: (value + 32768) % 65536 - 32768
    for row in vine_rows:
        if row['id'] == 6:
            distance = (row['subtype'] & 0x7F) * 4
            for frame in range(34):
                reaches[frame].extend(interval_exposure(act, [row], 80, distance + 80, 'sonic3k.asm:Obj_AIZRideVine advances 8x2 pixels before release; five 16px segments'))
        else:
            cases = collections.defaultdict(set)
            segments = row['subtype'] & 15
            for phase in range(256):
                angle = signed(sine[phase] * 44)
                step, y = angle >> 3, row['y']
                for segment in range(segments):
                    own = signed(angle + segment * step)
                    frame = (((own >> 8) + 4) & 255) >> 3
                    cases[frame].add(y)
                    rounded = (((own >> 8) + 4) & 0xF8)
                    y += (sine[(rounded + 64) % 256] + 8) >> 4
                cases[32].add(y)
            cases[33].add(row['y'])
            for frame, ys in cases.items():
                for y in sorted(ys):
                    reaches[frame].extend([{**entry, 'source': 'sonic3k.asm:Obj_AIZGiantRideVine / sub_2254A; exact source sine phase, segment frame and integer y'} for entry in static_exposure(act, [{**row, 'y': y}])])
    mapping_kind('ride-vine', f'{LEVEL}/Nemesis Art/Swing Vine.nem', f'{MISC}/Map - (&MHZ) Ride Vine.asm', 0, act, KindOptions(frames=sorted(reaches), exposures=lambda frame: reaches[frame]), sourceRoutine='sonic3k.asm:Obj_AIZRideVine / Obj_AIZGiantRideVine')
    misc = f'{LEVEL}/Nemesis Art/Misc Art {act}.nem'
    mapping_kind('rock-debris', misc, f'{MISC}/Map - Rock{" 2" if act == 2 else ""}.asm', 1 if act == 1 else 2, act, KindOptions(frames=range(3, 7), exposures=lambda _: interval_exposure(act, rows_for(act, 5), 80, 512, 'sonic3k.asm:loc_1FC24 / sub_2011E; gravity debris frames 3..6 until offscreen')))
    for kind, mapping, object_id, selected in [
        ('collapse-fragment', f'{MISC}/Map - Collapsing Platform{" 2" if act == 2 else ""}.asm', 4, [2]),
        ('cork-fragment', f'{MISC}/Map - Cork Floor{" 2" if act == 2 else ""}.asm', 42, [1]),
        *([('wall-fragment', f'{MISC}/Map - Breakable Wall.asm', 13, WALL_FRAGMENTS)] if act == 2 else []),
    ]:
        mappings, _ = lib.mapping_frames(mapping)
        for source_frame in selected:
            for piece, part in enumerate(mappings[source_frame]):
                add_frame(kind, source_frame * 100 + piece, level_tiles(act), [part], 2, PoseContext(act, interval_exposure(act, rows_for(act, object_id), 80, 512, 'sonic3k.asm:BreakObjectToPieces / ObjPlatformCollapse_CreateFragments; gravity until offscreen')), sourceArt='level VRAM plus source PLCs', sourceMapping=mapping, sourceMappingFrame=source_frame, sourcePiece=piece, sourcePieceFlip={'x': bool(part[2] & 8), 'y': bool(part[2] & 16)})


def palette_line(base, source, line=1, first=0):
    data = bytearray(base)
    replacement = lib.genesis_rgb(lib.source(source))
    at = line * 48 + first * 3
    data[at:at + len(replacement)] = replacement
    return bytes(data)


def flash_palette(base, indices, words, line=1):
    data = bytearray(base)
    for index, word in zip(indices, words):
        at = (line * 16 + index) * 3
        data[at:at + 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(data)


# word_68FE6's line 2 colour indices, then word_68FEE's even & odd flash tick words
MINIBOSS_FLASH = lib.read_original('zones/angel-island/intake/intake_objects.py', 'MINIBOSS_FLASH', tuple)


# loc_68F62's line 2 words: the even flash ticks write word_68FEE's second row, the odd ones its first, which differs from
# Pal_AIZMiniboss in only one colour, so the line keeps that after the first hit until the palette reloads
def miniboss_palette_states(miniboss):
    return flash_palette(miniboss, MINIBOSS_FLASH[0], MINIBOSS_FLASH[1]), flash_palette(miniboss, MINIBOSS_FLASH[0], MINIBOSS_FLASH[2])


# Obj_AIZPlaneIntro's sonic in advance 3 art: Map_Sonic's standing frame, the ball's spin phases & Map_SuperSonic's
# super flight; sub_679B8's line 1 colours go on the super body ramp
# detail: zones/angel-island/docs/NOTES.md#ADVANCE_SONIC
ADVANCE_SONIC = lib.read_original('zones/angel-island/intake/intake_objects.py', 'ADVANCE_SONIC', tuple)
ADVANCE_SUPER = lib.read_original('zones/angel-island/intake/intake_objects.py', 'ADVANCE_SUPER', tuple)
# the sheets' crop rects (x0, y0, x1, y1): the shared idle stand (mirrored to face right), the spin dash's four phases &
# the super sheet's flight cells
INTRO_STAND = lib.read_original('zones/angel-island/intake/intake_objects.py', 'INTRO_STAND', tuple)
INTRO_BALL = lib.read_original('zones/angel-island/intake/intake_objects.py', 'INTRO_BALL', list)
INTRO_SUPER = lib.read_original('zones/angel-island/intake/intake_objects.py', 'INTRO_SUPER', dict)
# the super sheet's key colour, the body ramp the cycle recolours & the source cycle rows it takes
SUPER_BACKGROUND = lib.read_original('zones/angel-island/intake/intake_objects.py', 'SUPER_BACKGROUND', tuple)
SUPER_RAMP = lib.read_original('zones/angel-island/intake/intake_objects.py', 'SUPER_RAMP', list)
SUPER_CYCLE_ROWS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'SUPER_CYCLE_ROWS', list)


def advance_sheet(path, digest, key=None):
    data = (lib.PROJECT / path).read_bytes()
    assert lib.sha(data) == digest, path
    width, height, pixels = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py').read_png(lib.PROJECT / path)
    if key:
        opaque = bytes(key) + b'\xff'
        pixels = b''.join(b'\0\0\0\0' if pixels[at:at + 4] == opaque else pixels[at:at + 4] for at in range(0, len(pixels), 4))
    return width, height, pixels


# a sheet cell's opaque pixels, tight, as rows of rgba tuples (mirror flips it to face right)
def advance_cell(sheet, box, mirror=False):
    width, _, pixels = sheet
    x0, y0, x1, y1 = box
    rows = [[tuple(pixels[(y * width + x) * 4:(y * width + x) * 4 + 4]) for x in range(x0, x1)] for y in range(y0, y1)]
    rows = [row[::-1] for row in rows] if mirror else rows
    filled = [(x, y) for y, row in enumerate(rows) for x, value in enumerate(row) if value[3]]
    left, top, right, bottom = min(x for x, _ in filled), min(y for _, y in filled), max(x for x, _ in filled) + 1, max(y for _, y in filled) + 1
    return [row[left:right] for row in rows[top:bottom]]


# a2's placement on a1: the offset w/ the most identical opaque pixels within 4 px, so the flight loop holds the body still
def advance_offset(a, b):
    scores = []
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            score = sum(1 for y, row in enumerate(b) for x, value in enumerate(row) if value[3] and 0 <= y + dy < len(a) and 0 <= x + dx < len(a[0]) and a[y + dy][x + dx] == value)
            scores.append((score, -abs(dx) - abs(dy), dx, dy))
    _, _, dx, dy = max(scores)
    return dx, dy


def intro_sonic():
    stand_sheet, super_sheet = advance_sheet(*ADVANCE_SONIC), advance_sheet(*ADVANCE_SUPER, key=SUPER_BACKGROUND)
    text = lib.source('sonic3k.asm').decode('latin-1')
    body = text.split('PalCycle_SuperSonic:', 1)[1].split('PalCycle_SuperSonicUnderwaterAIZICZ:', 1)[0]
    words = [tuple(lib.asm_number(word) for word in line.split('dc.w', 1)[1].split(';', 1)[0].split(',')) for line in body.splitlines() if 'dc.w' in line]
    assert words[6:9] == SUPER_CYCLE_ROWS, 'sub_679B8 shows PalCycle_SuperSonic rows 6-8'
    rows = [[tuple(lib.genesis_rgb(struct.pack('>3H', *row))[i * 3:i * 3 + 3]) for i in range(3)] for row in words[6:9]]
    a1, a2 = advance_cell(super_sheet, INTRO_SUPER['A1']), advance_cell(super_sheet, INTRO_SUPER['A2'])
    dx, dy = advance_offset(a1, a2)
    a1_pivot = {'x': len(a1[0]) / 2 + 3, 'y': len(a1) / 2 + 1}
    poses = [(advance_cell(stand_sheet, INTRO_STAND, mirror=True), None, ADVANCE_SONIC, 'Map_Sonic $BA'),
             *[(advance_cell(stand_sheet, box), None, ADVANCE_SONIC, 'Map_Sonic $96-$9A (byte_67A84)') for box in INTRO_BALL]]
    for row in rows:
        for cell, pivot in [(a1, a1_pivot), (a2, {'x': a1_pivot['x'] - dx, 'y': a1_pivot['y'] - dy})]:
            swap = dict(zip(SUPER_RAMP, row))
            poses.append(([[(*swap.get(value[:3], value[:3]), value[3]) for value in line] for line in cell], pivot, ADVANCE_SUPER, 'Map_SuperSonic $21/$22 (sub_679B8)'))
    colours = list(dict.fromkeys(value[:3] for cell, *_ in poses for line in cell for value in line if value[3]))
    assert len(colours) < 64, 'intro-sonic needs one 64-entry palette'
    palette = bytes(channel for colour in [(0, 0, 0), *colours] for channel in colour).ljust(192, b'\0')
    index = {colour: at + 1 for at, colour in enumerate(colours)}
    for frame, (cell, pivot, (path, digest), routine) in enumerate(poses):
        width, height = len(cell[0]), len(cell)
        pixels = bytes(index[value[:3]] if value[3] else 0 for line in cell for value in line)
        pivot = pivot or ({'x': width / 2, 'y': height - 20} if frame == 0 else {'x': width / 2, 'y': height / 2})
        add_rendered('intro-sonic', frame, width, height, pixels, pivot, PoseContext(1, target=TARGET_STORY, palette=(palette, palette)), sourceArt=path, sourceSha256=digest, sourceRoutine='sonic3k.asm:Obj_AIZPlaneIntro ' + routine)


# the tails crop's boxes, each (x0, y0, x1, y1) w/ exclusive ends, in px of the rendered 112x64 frame unless noted
class PlaneTails(TypedDict):
    # the genesis tails cleared from the body
    erase: tuple[int, int, int, int]
    # the seated tails' rect on the advance 3 sheet
    cell: tuple[int, int, int, int]
    # (x, y) of the pasted cell's top left
    at: tuple[int, int]
    # the head & shoulders, the only part of the cell pasted (& only into pixels the cleared body leaves empty)
    keep: tuple[int, int, int, int]


# the plane's tails in advance 3 art: Map - Intro Plane.asm frame 0 bakes the genesis tails into the body, so PLANE_TAILS
# clears that box & copies the advance 3 seated tails in behind the rim & strut
# detail: zones/angel-island/docs/NOTES.md#PLANE_TAILS
ADVANCE_TAILS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'ADVANCE_TAILS', tuple)
PLANE_TAILS: PlaneTails = lib.read_original('zones/angel-island/intake/intake_objects.py', 'PLANE_TAILS', dict)


def intro_plane(intro):
    art_source, mapping = f'{LEVEL}/KosinskiM Art/Intro Plane.kosm', f'{MISC}/Map - Intro Plane.asm'
    routine = 'sonic3k.asm:loc_6777A / byte_67A8F / byte_67A97'
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping)
    EXCLUSIONS.append({'kind': 'intro-plane', 'act': 1, 'frames': list(range(7, len(mappings))), 'sourceMapping': mapping, 'reason': 'the selected Sonic-route source routine or placed subtype does not reference these mapping frames'})
    width, height, pixels, pivot = lib.render_mapping(art, mappings[0], 0)
    assert (width, height) == (112, 64) and max(pixels) < 16, 'intro plane frame 0 is the 112x64 body on palette line 0'
    body = bytearray(pixels)
    x0, y0, x1, y1 = PLANE_TAILS['erase']
    for y in range(y0, y1):
        body[y * width + x0:y * width + x1] = bytes(x1 - x0)
    cell = advance_cell(advance_sheet(*ADVANCE_TAILS), PLANE_TAILS['cell'], mirror=True)
    assert (len(cell[0]), len(cell)) == (37, 24), 'the seated tails cell is its tight sheet rect'
    (ax, ay), (kx0, ky0, kx1, ky1) = PLANE_TAILS['at'], PLANE_TAILS['keep']
    composed, colours = bytearray(body), {}
    for cy, line in enumerate(cell):
        for cx, value in enumerate(line):
            x, y = ax + cx, ay + cy
            if value[3] and kx0 <= x < kx1 and ky0 <= y < ky1 and not body[y * width + x]:
                composed[y * width + x] = colours.setdefault(value[:3], 16 + len(colours))
    assert colours and len(colours) <= 48, 'the advance tails colours fit after palette line 0'
    palette = bytearray(intro)
    for colour, index in colours.items():
        palette[index * 3:index * 3 + 3] = bytes(colour)
    palette = bytes(palette)
    path, digest = ADVANCE_TAILS
    add_rendered('intro-plane', 0, width, height, bytes(composed), pivot, PoseContext(1, target=TARGET_STORY, palette=(palette, palette)), sourceArt=art_source, sourceMapping=mapping, artByteOffset=0, sourceRoutine=routine, advanceComposite={'sourceArt': path, 'sourceSha256': digest, 'curationClip': 'tails-curated-sa3-row0143-f11-20 f1', 'cleared': list(PLANE_TAILS['erase']), 'cell': list(PLANE_TAILS['cell']), 'mirrored': True, 'at': list(PLANE_TAILS['at']), 'kept': list(PLANE_TAILS['keep'])})
    for frame in range(1, 7):
        add_frame('intro-plane', frame, art, mappings[frame], 0, PoseContext(1, [], target=TARGET_STORY, palette=(intro, intro)), sourceArt=art_source, sourceMapping=mapping, artByteOffset=0, sourceRoutine=routine)


# CutsceneKnux_AIZ1 & CutsceneKnux_AIZ2 in advance 3 art: each native frame number keeps its role w/ an advance 3 crop,
# so the scripts' bytes stay the source's; ground poses sit KNUCKLES_Y_RADIUS above y
# detail: zones/angel-island/docs/NOTES.md#ADVANCE_KNUCKLES
ADVANCE_KNUCKLES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'ADVANCE_KNUCKLES', tuple)
KNUCKLES_Y_RADIUS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'KNUCKLES_Y_RADIUS', int)
# the sheet rects (x, y, w, h) by pose, & the native frames each act shows (the bridge's before & after its walk)
KNUCKLES_RECTS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'KNUCKLES_RECTS', dict)
KNUCKLES_ACTS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'KNUCKLES_ACTS', dict)
# native frame: (sheet rect, mirror, pivot rule, curation clip & frame)
KNUCKLES_FRAMES = {
    1: (KNUCKLES_RECTS['stride'], True, 'run', 'sa3-bank-04-09-16 f2'),
    **{frame: (KNUCKLES_RECTS['ball'][0], True, 'ball', 'sa3-bank-07-01-02 f1') for frame in range(4, 8)},
    8: (KNUCKLES_RECTS['ball'][1], True, 'ball', 'sa3-bank-07-01-02 f2'),
    **{0xA + n: (rect, True, 'run', f'sa3-bank-05-03-10 f{n + 1}') for n, rect in enumerate(KNUCKLES_RECTS['walk'])},
    **{0x12 + n: (rect, True, 'run', f'sa3-bank-04-09-16 f{2 * n + 1}') for n, rect in enumerate(KNUCKLES_RECTS['run'])},
    0x16: (KNUCKLES_RECTS['stand'], False, 'still', 'sa3-bank-01-07-15 f1'),
    0x1C: (KNUCKLES_RECTS['laugh'][0], False, 'still', 'sa3-bank-26-09-16 f7'),
    0x1D: (KNUCKLES_RECTS['laugh'][1], False, 'still', 'sa3-bank-26-09-16 f8'),
    0x1E: (KNUCKLES_RECTS['laugh'][2], False, 'still', 'sa3-bank-26-09-16 f1'),
    0x1F: (KNUCKLES_RECTS['laugh'][3], False, 'still', 'sa3-bank-26-09-16 f2'),
}


def cutscene_knuckles(acts):
    sheet = advance_sheet(*ADVANCE_KNUCKLES)
    cells = {frame: advance_cell(sheet, (x, y, x + w, y + h), mirror) for frame, ((x, y, w, h), mirror, _, _) in KNUCKLES_FRAMES.items()}
    colours = list(dict.fromkeys(value[:3] for cell in cells.values() for line in cell for value in line if value[3]))
    assert len(colours) < 64, 'cutscene-knuckles needs one 64-entry palette'
    palette = bytes(channel for colour in [(0, 0, 0), *colours] for channel in colour).ljust(192, b'\0')
    index = {colour: at + 1 for at, colour in enumerate(colours)}
    path, digest = ADVANCE_KNUCKLES
    for act, frames in acts:
        for frame in frames:
            cell, (_, _, rule, clip) = cells[frame], KNUCKLES_FRAMES[frame]
            width, height = len(cell[0]), len(cell)
            if rule == 'ball':
                pivot = {'x': width / 2, 'y': height / 2}
            elif rule == 'run':
                pivot = {'x': width / 2, 'y': height - KNUCKLES_Y_RADIUS}
            else:
                feet = [x for line in cell[-3:] for x, value in enumerate(line) if value[3]]
                pivot = {'x': (min(feet) + max(feet) + 1) / 2, 'y': height - KNUCKLES_Y_RADIUS}
            pixels = bytes(index[value[:3]] if value[3] else 0 for line in cell for value in line)
            add_rendered('cutscene-knuckles', frame, width, height, pixels, pivot, PoseContext(act, target=TARGET_STORY, palette=(palette, palette)), sourceArt=path, sourceSha256=digest, curationClip='knuckles-curated-' + clip, sourceRoutine=f'sonic3k.asm:{"CutsceneKnux_AIZ1" if act == 1 else "CutsceneKnux_AIZ2"} Map_CutsceneKnux ${frame:X}')


# the miniboss mapping frames cut on line 0, & word_69C6A's colour indices w/ word_69C78's restored & flash words
MINIBOSS_LINE_0 = lib.read_original('zones/angel-island/intake/intake_objects.py', 'MINIBOSS_LINE_0', list)
END_BOSS_FLASH = lib.read_original('zones/angel-island/intake/intake_objects.py', 'END_BOSS_FLASH', tuple)
# the flying capsule's y-flipped frames, its animals' frames & why the story actors need no water art
CAPSULE_FLIPPED = lib.read_original('zones/angel-island/intake/intake_objects.py', 'CAPSULE_FLIPPED', list)
CAPSULE_ANIMAL_FRAMES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'CAPSULE_ANIMAL_FRAMES', list)
STORY_WATER = lib.read_original('zones/angel-island/intake/intake_objects.py', 'STORY_WATER', str)


# the opening and ship actors render in their existing story slots; ordinary boss rows remain on the objects target
def story_objects():
    intro = lib.palettes(f'{LEVEL}/Palettes/Intro.bin')[0]
    intro_plane(intro)
    mapping_kind('intro-waves', f'{LEVEL}/Nemesis Art/Intro Waves.nem', f'{MISC}/Map - Intro Waves.asm', 0, 1, KindOptions(target=TARGET_STORY, palette=(intro, intro)), sourceRoutine='sonic3k.asm:loc_678A0 / byte_67A9B')
    emeralds = palette_line(intro, f'{LEVEL}/Palettes/Intro Emeralds.bin', 3)
    mapping_kind('intro-emeralds', f'{LEVEL}/KosinskiM Art/Intro Emeralds.kosm', f'{MISC}/Map - Intro Emeralds.asm', 3, 1, KindOptions(target=TARGET_STORY, palette=(emeralds, emeralds)), sourceRoutine='sonic3k.asm:loc_67900 / ObjDat3_67A4E')
    # act 2's CutsceneKnux_AIZ2 also shows ObjSlot_CutsceneKnux's standing frame through its wait (loc_61FC2)
    cutscene_knuckles([(1, KNUCKLES_ACTS['opening']), (2, [*KNUCKLES_ACTS['bridge'][0], *range(0xA, 0x12), *KNUCKLES_ACTS['bridge'][1]])])
    lines = {frame: 0 for frame in MINIBOSS_LINE_0}
    # the encounter's dropped bombs (loc_688B0, loc_68D1C) fall v-flipped; they never reach the water (story-water below)
    bomb_drop = [{'minY': 0, 'maxY': 0, 'flipY': True, 'waterEnabled': False, 'source': 'sonic3k.asm:loc_688B0 / loc_68D1C bset #1,render_flags; the drop starts above the locked screen'}]
    for act in [1, 2]:
        miniboss = palette_line(palette_pair(act)[0], f'{LEVEL}/Palettes/Miniboss.bin')
        flash, after_hit = miniboss_palette_states(miniboss)
        mapping_kind('aiz-miniboss', f'{LEVEL}/Nemesis Art/Miniboss.nem', f'{MISC}/Map - Miniboss.asm', 1, act, KindOptions(frame_lines=lines, exposures=lambda frame: bomb_drop if act == 1 and frame in [0xC, 0xD] else [], palette=(miniboss, miniboss), palette_states=[('boss-flash', flash, flash), ('boss-post-hit', after_hit, after_hit)]), sourceRoutine='sonic3k.asm:ObjDat_AIZMiniboss / word_6900A / word_68FE6 / word_68FEE')
        mapping_kind('aiz-miniboss-flame', f'{LEVEL}/Nemesis Art/Miniboss Fire.nem', f'{MISC}/Map - Miniboss Flame.asm', 0, act, KindOptions(palette=(miniboss, miniboss)), sourceRoutine='sonic3k.asm:ObjDat_AIZMiniboss_Flame / byte_6915F / byte_6916F')
    # the encounter's background craft draw on line 2 while Pal_AIZMiniboss holds it (loc_6853A loads it as they spawn;
    # Pal_AfterMiniboss_AIZ only comes w/ AfterBoss_AIZ2 after the fight), so they flash w/ the body; they ride the
    # objects target's aiz-piece pool beside the encounter (kinds/act1_story.py)
    miniboss = palette_line(palette_pair(1)[0], f'{LEVEL}/Palettes/Miniboss.bin')
    flash, after_hit = miniboss_palette_states(miniboss)
    mapping_kind('aiz-miniboss-small', f'{LEVEL}/Nemesis Art/Miniboss Small.nem', f'{MISC}/Map - Miniboss Small.asm', 1, 1, KindOptions(palette=(miniboss, miniboss), palette_states=[('boss-flash', flash, flash), ('boss-post-hit', after_hit, after_hit)]), sourceRoutine='sonic3k.asm:ObjDat3_6904A / loc_68DFA')
    boss = palette_line(lib.palettes(f'{LEVEL}/Palettes/Boss.bin')[0], f'{LEVEL}/Palettes/End Boss.bin')
    restored = flash_palette(boss, END_BOSS_FLASH[0], END_BOSS_FLASH[1])
    flash = flash_palette(restored, END_BOSS_FLASH[0], END_BOSS_FLASH[2])
    mapping_kind('aiz-end-boss', f'{LEVEL}/KosinskiM Art/End Boss.kosm', f'{MISC}/Map - End Boss.asm', 1, 2, KindOptions(frame_lines={frame: 0 for frame in range(0x21, 0x32)}, palette=(restored, restored), palette_states=[('boss-flash', flash, flash)]), sourceRoutine='sonic3k.asm:ObjDat_AIZEndBoss / sub_69C5C / word_69C6A / word_69C78')
    mapping_kind('robotnik-ship', f'{COMMON}/Robotnik/Ship.nem', f'{COMMON}/Robotnik/Map - Robotnik Ship.asm', 0, 2, KindOptions(frames=range(10), palette=(restored, restored)), sourceRoutine='sonic3k.asm:Child1_MakeRoboShip / Child1_MakeRoboHead')
    # loc_694AA's flying capsule is y-flipped (render_flags bit 1) & so is its button (loc_8675C); the body & the button
    # draw that way above the arena, dry (AIZ2SE_ShipRefresh cleared Water_flag)
    capsule_flip = [{'minY': 0, 'maxY': 0, 'flipY': True, 'waterEnabled': False, 'source': 'sonic3k.asm:loc_694AA / loc_8675C bset #1,render_flags; the flying capsule & its button'}]
    mapping_kind('egg-capsule', f'{COMMON}/Egg Capsule/Egg Capsule.nem', f'{COMMON}/Egg Capsule/Map - Egg Capsule.asm', 0, 2, KindOptions(frames=range(12), exposures=lambda frame: capsule_flip if frame in CAPSULE_FLIPPED else [], palette=(restored, restored)), sourceRoutine='sonic3k.asm:loc_694AA sets flying capsule; Obj_EggCapsule / ChildObjDat_86B6C / ChildObjDat_86B7A')
    EXCLUSIONS.append({'kind': 'egg-capsule', 'frame': 12, 'act': 2, 'reason': 'sonic3k.asm:loc_694AA selects flying capsule; mapping frame 12 is the ground-only pressed button'})
    for animal in ['Blue Flicky', 'Chicken']:
        # word_86B50 holds one frame through loc_8689C's wait under the flying capsule, then loc_86888 flaps the others
        mapping_kind('capsule-animal-' + animal.lower().replace(' ', '-'), f'{COMMON}/Animals/{animal}.nem', f'{COMMON}/Animals/Map - Animals 1.asm', 0, 2, KindOptions(frames=CAPSULE_ANIMAL_FRAMES, palette=(restored, restored)), sourceRoutine='sonic3k.asm:ChildObjDat_86B9A / sub_86A7A / word_86B50; source water already disabled')
    sign_palette = palette_pair(2)[0]
    # every Map_EndSigns face; frame 2 is knuckles' (sonic3k.asm AniRaw_EndSigns2, FrameArray_EndSign's Player_mode 3
    # face, one of LATE_POSES), cut on Pal_Knuckles as line 0, the palette a knuckles game shows his sign on
    knuckles_palette = palette_line(sign_palette, 'General/Sprites/Knuckles/Palettes/Main.bin', 0)
    dplc_kind('signpost', f'{COMMON}/Signpost/End Signs.unc', f'{COMMON}/Signpost/Map - End Signs.asm', f'{COMMON}/Signpost/DPLC - End Signs.asm', 0, 2, KindOptions(palette=(sign_palette, sign_palette), frame_palettes={2: (knuckles_palette, knuckles_palette)}))
    mapping_kind('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, 2, KindOptions(frames=[0], palette=(sign_palette, sign_palette)), sourceRoutine='sonic3k.asm:Child1_EndSignStub; dry miniboss arena')
    mapping_kind('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem', f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, 1, sourceRoutine='sonic3k.asm:Obj_BossExplosionSpecial')
    ship = lib.palettes(f'{LEVEL}/Palettes/Boss.bin')[0]
    ship_art = f'{LEVEL}/Tiles/Act 2 Bombership 2.kosm'
    for kind, file in [('ship-propeller', 'Act 2 Ship Propeller'), ('ship-bomb-explosion', 'Act 2 Bomb Explosion'), ('ship-small-boss', 'Act 2 Boss Small')]:
        palette = palette_line(ship, f'{LEVEL}/Palettes/Boss Small.bin', first=1) if kind == 'ship-small-boss' else ship
        mapping_kind(kind, ship_art, f'{MISC}/Map - {file}.asm', 0, 2, KindOptions(target=TARGET_STORY, palette=(palette, palette)), sourceRoutine='sonic3k.asm:AIZ2SE_ShipRefresh clears Water_flag')
    mapping_kind('ship-background-tree', f'{LEVEL}/Nemesis Art/BG Tree.nem', f'{MISC}/Map - Act 2 Background Tree.asm', 0, 2, KindOptions(target=TARGET_STORY, palette=(ship, ship)), sourceRoutine='sonic3k.asm:Obj_AIZ2BGTree')
    intro_sonic()
    EXCLUSIONS.append({'kind': 'source-sonic', 'reason': 'the approved opening draws Advance 3 Sonic and Super Sonic art (intro-sonic) instead of the original Sonic / Super Sonic mapping art'})
    EXCLUSIONS.append({'kind': 'source-cutscene-knuckles', 'reason': 'the approved opening and act 2 bridge draw Advance 3 Knuckles art (cutscene-knuckles) instead of the original Map_CutsceneKnux art, and the plane carries Advance 3 Tails in place of its genesis tails pixels'})
    EXCLUSIONS.append({'kind': 'story-water', 'reason': STORY_WATER})


# a pose's pivot after the physical vertical flip, which mirrors it about the image's height
def oriented_pivot(descriptor, flipped):
    pivot = descriptor['pivot']
    return {**pivot, 'y': descriptor['height'] - pivot['y']} if flipped else pivot


# the poses that also draw with their vertical flip, because a placement of theirs is flipped
def pose_orientations(descriptor):
    return [False, True] if any(reach.get('flipY', False) for reach in descriptor['exposure']) else [False]


# every opaque layer one palette configuration draws: the static component, then each animated bank frame's component
def dry_layers(indexed, config, world):
    active = set().union(*(set(bank['indices']) for bank in config['banks']))
    layers = [(bytes(index if index not in active else 0 for index in indexed), config['palette'])]
    for bank in config['banks']:
        component = bytes(index if index in bank['indices'] else 0 for index in indexed)
        if not any(component):
            continue
        for frame in bank['frames']:
            palette = world.palette_words(config['palette'], bank['indices'], frame)
            layers.append((component, palette))
    return layers


# records the canonical image key & byte size of every dry layer of one pose under each scene palette configuration
def measure_dry_images(entry, world, by_target, all_images):
    descriptor, indexed = entry['descriptor'], entry['indexed']
    act, width, height = descriptor['act'], descriptor['width'], descriptor['height']
    configs = [{'name': name, 'palette': dry, 'banks': []} for name, dry, _ in entry['paletteStates']]
    if not entry['customPalette']:
        configs.extend(scene_palette_configurations(act))
    source_flip = descriptor.get('sourcePieceFlip', {})
    orientations = pose_orientations(descriptor)
    for config in configs:
        for pixels, palette in dry_layers(indexed, config, world):
            for flipped in orientations:
                oriented = lib.flip(pixels, width, height, False, flipped)
                shape = canonical_shape(width, height, lib.rgba_bytes(oriented, palette), oriented_pivot(descriptor, flipped), source_flip.get('x', False), False)
                if shape is not None:
                    key = lib.sha(shape['rgba']), shape['width'], shape['height'], shape['pivot']['x'], shape['pivot']['y']
                    by_target[descriptor['target']].add(key)
                    all_images[key] = shape['width'] * shape['height'] * 4


# the level-vram tiles a native pose's mapping pieces read (tile 0 is the blank, so ids start at 1)
def level_tile_reads(descriptor):
    table = 'Map_AIZDisappearingFloor_' if descriptor['kind'] == 'disappearing-floor' else None
    mappings, _ = lib.mapping_frames(descriptor['sourceMapping'], table=table)
    parts = mappings[descriptor.get('sourceMappingFrame', descriptor['frame'])]
    if 'sourcePiece' in descriptor:
        parts = [parts[descriptor['sourcePiece']]]
    tiles = set()
    for part in parts:
        first = ((part[2] << 8 | part[3]) & 2047) + 1
        count = (((part[1] >> 2) & 3) + 1) * ((part[1] & 3) + 1)
        tiles.update(range(first, first + count))
    return tiles


# the scene states whose level art replaces a tile the pose reads, so the base-art draw would be wrong there
def changed_tile_reads(descriptor, tiles, world):
    act = descriptor['act']
    changed = []
    base = level_tiles(act)
    for state in world.state_specs(act):
        art = world.decoded_art(act, state, 'tiles')
        # the source native plcs retain their slots while level art swaps only its declared source ranges
        loads = world.level(act).get('artSets', {}).get(state['art'], {}).get('loads', [])
        if state['art'] == 'intro':
            loads = [{'kind': 'tiles', 'offset': 0, 'count': len(art) // 32}]
        for load in loads:
            if load['kind'] == 'tiles':
                start, end = max(1, load['offset']), load['offset'] + load['count']
                for tile in tiles & set(range(start, end)):
                    source_at, local_at = tile * 32, (tile - 1) * 32
                    if base[local_at:local_at + 32] != art[source_at:source_at + 32]:
                        changed.append({'act': act, 'kind': descriptor['kind'], 'frame': descriptor['frame'], 'state': state['name'], 'tile': tile})
    return changed


def measure_dry_library():
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    by_target, all_images = collections.defaultdict(set), {}
    tile_reads, animated_hits, changed_scene_tiles = [], [], []
    for entry in INDEXED_FRAMES:
        measure_dry_images(entry, world, by_target, all_images)
        descriptor = entry['descriptor']
        if descriptor.get('sourceArt') not in ['level', 'level VRAM plus source PLCs']:
            continue
        act = descriptor['act']
        tiles = level_tile_reads(descriptor)
        tile_reads.append({'act': act, 'kind': descriptor['kind'], 'frame': descriptor['frame'], 'tiles': sorted(tiles)})
        for bank in world.tile_banks(act):
            overlap = sorted(tiles & set(range(bank['tileStart'], bank['tileStart'] + bank['tileCount'])))
            if overlap:
                animated_hits.append({'act': act, 'kind': descriptor['kind'], 'frame': descriptor['frame'], 'bank': bank['bank'], 'tiles': overlap})
        changed_scene_tiles.extend(changed_tile_reads(descriptor, tiles, world))
    targets = [{'name': target, 'subsystem': 'native-dry-library', 'costumes': len(images), 'reservedCostumes': RENDER_RESERVATIONS, 'textureBytes': sum(all_images[key] for key in images)} for target, images in by_target.items()]
    return {'complete': not animated_hits and not changed_scene_tiles, 'scope': 'all inventoried native frames; conservative scene bases plus independent source AnPal components, excluding all wet media',
            'targets': targets, 'scenePaletteStates': {str(act): [config['name'] for config in scene_palette_configurations(act)] for act in [1, 2]},
            'sourceChecks': {'allAnPalBankFramesIncluded': True, 'paletteCrossProductsRequired': False, 'physicalVerticalOrientationsCounted': True, 'virtualVerticalFlipsUsed': False, 'levelVramFramesChecked': len(tile_reads), 'animatedTileReadHits': animated_hits, 'changedSceneTileReadHits': changed_scene_tiles},
            'requiredRuntime': 'source static component then selected independent AnPal components, all contiguous within this object slot; water patch follows last',
            'notIncluded': ['wet overlays and fully submerged viewport media', 'unresolved source reach correlations'],
            'provesTargetLimitExceeded': False}


# independent scalar h-int reference checking water.mixed_rgba's row-table composition
def scalar_mixed_rgba(descriptor, indexed, dry, wet, cut):
    width, height = descriptor['width'], descriptor['height']
    scalar = bytearray()
    offsets = water.transition_offsets(descriptor['act'])
    for y in range(height):
        palette = bytearray(dry)
        for offset in offsets[:max(0, min(len(offsets), y - cut + 1))]:
            start = offset // 2 * 3
            palette[start:start + 9] = wet[start:start + 9]
        for index in indexed[y * width:(y + 1) * width]:
            scalar.extend((*palette[index * 3:index * 3 + 3], 255) if index else (0, 0, 0, 0))
    return bytes(scalar)


# the two still placements' (x, y, subtype) & the mapping frames they show
STILL_ROWS = lib.read_original('zones/angel-island/intake/intake_objects.py', 'STILL_ROWS', set)
STILL_FRAMES = lib.read_original('zones/angel-island/intake/intake_objects.py', 'STILL_FRAMES', set)


# the two animated still placements exercise a cycling palette across the waterline
def check_animated_stills():
    rows = [row for row in rows_for(2, 48) if row['index'] in (455, 460)]
    assert {(row['x'], row['y'], row['subtype']) for row in rows} == STILL_ROWS
    poses = [entry for entry in INDEXED_FRAMES if entry['descriptor']['act'] == 2
             and entry['descriptor']['kind'] == 'animated-still-sprite' and entry['descriptor']['frame'] in range(5, 9)]
    assert {entry['descriptor']['frame'] for entry in poses} == STILL_FRAMES
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    animated = {index for bank in world.palette_banks(2, 'normal') for index in bank['indices']}
    assert animated & set().union(*(entry['indexed'] for entry in poses)) == {59}
    dry, wet = palette_pair(2)
    for palette in {bytes(world.palette_at(2, tick, dry)) for tick in range(48)}:
        for entry in poses:
            descriptor, indexed = entry['descriptor'], entry['indexed']
            width, height = descriptor['width'], descriptor['height']
            for cut in (0, 1, height - 1):
                rgba = water.mixed_rgba(indexed, width, height, palette, wet, 2, cut)
                assert scalar_mixed_rgba(descriptor, indexed, palette, wet, cut) == rgba


def verify_overlay_composition():
    checks = 0
    check_animated_stills()
    for entry in INDEXED_FRAMES:
        descriptor, indexed = entry['descriptor'], entry['indexed']
        width, height, act = descriptor['width'], descriptor['height'], descriptor['act']
        for _, dry, wet in entry['paletteStates']:
            base = lib.rgba_bytes(indexed, dry)
            for cut in [1 - len(water.transition_offsets(act)), 0, height - 1]:
                patch = water.wet_overlay_rgba(entry['waterPixels'], width, height, wet, act, cut)
                composed = bytearray(width * height * 4)
                for layer in [base, patch]:
                    source_flip = descriptor.get('sourcePieceFlip', {})
                    shape = canonical_shape(width, height, layer, descriptor['pivot'], source_flip.get('x', False), False)
                    if shape is None:
                        continue
                    left = shape['sourceLocalOffset']['x'] + descriptor['pivot']['x'] - shape['pivot']['x']
                    top = shape['sourceLocalOffset']['y'] + descriptor['pivot']['y'] - shape['pivot']['y']
                    assert left == int(left) and top == int(top)
                    displayed = flip_rgba(shape['rgba'], shape['width'], shape['height'], shape['stampFlipX'], shape['stampFlipY'])
                    for y in range(shape['height']):
                        for x in range(shape['width']):
                            at = (y * shape['width'] + x) * 4
                            if displayed[at + 3]:
                                destination = ((int(top) + y) * width + int(left) + x) * 4
                                composed[destination:destination + 4] = displayed[at:at + 4]
                assert bytes(composed) == water.mixed_rgba(indexed, width, height, dry, wet, act, cut), (descriptor['kind'], descriptor['frame'], act, cut)
                checks += 1
    return checks


def is_late(descriptor):
    return f"{descriptor['act']}:{descriptor['kind']}:{descriptor['frame']}" in LATE_POSES


# collects every indexed native pose, validates source invariants & measures the dry library w/o emitting media
def collect_objects():
    global INDEXED_FRAMES, EXCLUSIONS
    INDEXED_FRAMES, EXCLUSIONS = [], []
    for act in [1, 2]:
        unknown = sorted({row['id'] for row in placements(act)} - KNOWN_IDS)
        if unknown:
            raise ValueError(f'Angel Island act {act} has unknown object ids {unknown}')
        common_objects(act)
        zone_objects(act)
        badniks(act)
        giant_rings(act)
        vines_and_fragments(act)
    story_objects()
    INDEXED_FRAMES.sort(key=lambda entry: is_late(entry['descriptor']))
    source_checks = {
        'unknownPlacedIds': [],
        'exactBoundaryComposition': True,
        'completeReachProof': 'not needed: complete local-cut media envelope',
        'completePaletteAndTileAnimationStates': True,
        'storyWaterExclusion': 'verified source camera bounds and Water_flag lifecycle',
        'giantVineFramesAndY': 'source sine and integer child translation evaluated for every phase',
        'subtypeFrameOwnership': 'actual placed spring, spike, monitor and animated-still subtypes only',
        'wetPatchCompositionOracleCases': verify_overlay_composition(),
        'caterkillerVerticalCycle': caterkiller_vertical_cycle(),
        'sourcePieceFlipFactoring': 'horizontal only; vertical sprite orientations are physical images',
        'noopWaterPixelsOmitted': 'only indices equal to wet RGB across every scene base and AnPal entry',
        'monitorContentsAndFallingBodies': 'pinned S3K map; separate first-piece icons; full local-cut motion envelope',
        'checkpointChildren': 'exact activation orbit; all three bonus-star uploads; source three-tile header bug preserves retained starpost tiles',
        'explosionMapping': 'AIZ-only pinned S3K Map - Explosion.asm uses palette line 0',
        'allLocalCutsIncluded': True,
        'fixedArtPagesPreserveSlotOrder': True,
        'physicalVerticalOrientationsCounted': True,
    }
    return {'sourceChecks': source_checks, 'dryLibrary': measure_dry_library()}


def dry_configurations(entry):
    configs = {name: {'name': name, 'palette': dry, 'banks': []} for name, dry, _ in entry['paletteStates']}
    if not entry['customPalette']:
        for config in scene_palette_configurations(entry['descriptor']['act']):
            if config['name'] in configs:
                configs['source-' + config['name']] = {**configs[config['name']], 'name': 'source-' + config['name']}
            configs[config['name']] = config
    return list(configs.values())


# emits one source pose image under a palette & orientation; the name is left blank because the page layout names it later
def emit_native_image(descriptor, pixels, palette, flipped, role, metadata):
    width, height = descriptor['width'], descriptor['height']
    oriented = lib.flip(pixels, width, height, False, flipped)
    return emit_image('', width, height, lib.rgba_bytes(oriented, palette), oriented_pivot(descriptor, flipped), descriptor['target'], descriptor['act'],
                      role=role, sourceKind=descriptor['kind'], sourceFrame=descriptor['frame'],
                      wholeObjectFlipYApplied=flipped, **metadata)


# the dry component stack of one pose under one palette configuration, per orientation: the static base, then each AnPal bank's frames
def native_dry_scene(entry, config, metadata, world):
    descriptor = entry['descriptor']
    active = set().union(*(set(bank['indices']) for bank in config['banks']))
    static = bytes(index if index not in active else 0 for index in entry['indexed'])
    scene = {}
    for flipped in pose_orientations(descriptor):
        banks = []
        base = emit_native_image(descriptor, static, config['palette'], flipped, 'native-object-dry-component', metadata)
        for bank in config['banks']:
            component = bytes(index if index in bank['indices'] else 0 for index in entry['indexed'])
            if not any(component):
                continue
            banks.append({'bank': bank['bank'], 'durationsTicks': bank['durationsTicks'], 'periodTicks': bank['periodTicks'],
                          'frames': [emit_native_image(descriptor, component, world.palette_words(config['palette'], bank['indices'], frame), flipped, 'native-object-dry-component', metadata) for frame in bank['frames']]})
        scene['flipped' if flipped else 'normal'] = {'base': base, 'banks': banks}
    return scene


# every source pose with its dry scenes filled in & its water entry left for the wet passes
def native_dry_poses(world, entries):
    poses = []
    for entry in entries:
        descriptor = entry['descriptor']
        act = descriptor['act']
        pose = {key: descriptor[key] for key in ['kind', 'frame', 'act', 'width', 'height', 'pivot', 'target', 'sourceBox', 'indexedSha256', 'highPiecesOf'] if key in descriptor}
        pose.update(key=f"{act}:{descriptor['kind']}:{descriptor['frame']}", dry={}, water={'enabled': any(reach.get('waterEnabled', True) for reach in descriptor['exposure']), 'bandRows': len(water.transition_offsets(act)), 'orientations': {}})
        metadata = {key: descriptor[key] for key in ['sourcePieceFlip', 'sourceArt', 'sourceMapping', 'sourceMappingFrame', 'sourcePiece'] if key in descriptor}
        for config in dry_configurations(entry):
            pose['dry'][config['name']] = native_dry_scene(entry, config, metadata, world)
        poses.append(pose)
    return poses


# raw wet sprites share the dry pages where possible; only the final overlays need the later boundary pages
def add_full_screen_wet(entries, poses):
    for entry, pose in zip(entries, poses):
        if not pose['water']['enabled']:
            continue
        descriptor = entry['descriptor']
        metadata = {'sourcePieceFlip': descriptor.get('sourcePieceFlip', {})}
        for state, wet in {name: wet for name, _, wet in entry['paletteStates']}.items():
            for flipped in [False, True] if 'flipped' in next(iter(pose['dry'].values())) else [False]:
                ref = emit_native_image(descriptor, entry['indexed'], wet, flipped, 'native-object-full-screen-wet', metadata)
                pose['water']['orientations'].setdefault(state, {})['flipped' if flipped else 'normal'] = {'fullScreenWet': ref, 'firstCut': 1 - pose['water']['bandRows'], 'patches': []}


# one exact wet patch per local cut, from the first cut the transition band reaches down to the last row
def add_wet_patches(entries, poses):
    for entry, pose in zip(entries, poses):
        descriptor = entry['descriptor']
        width, height, act = descriptor['width'], descriptor['height'], descriptor['act']
        for state, _, wet in entry['paletteStates']:
            for orientation, variants in pose['water']['orientations'].get(state, {}).items():
                flipped = orientation == 'flipped'
                pixels = lib.flip(entry['waterPixels'], width, height, False, flipped)
                pivot = oriented_pivot(descriptor, flipped)
                for cut in range(variants['firstCut'], height):
                    ref = emit_image('', width, height, water.wet_overlay_rgba(pixels, width, height, wet, act, cut), pivot, descriptor['target'], act,
                                     role='native-object-wet-patch', sourceKind=descriptor['kind'], sourceFrame=descriptor['frame'],
                                     wholeObjectFlipYApplied=flipped, sourcePieceFlip=descriptor.get('sourcePieceFlip', {}))
                    variants['patches'].append(ref)


# splits each media target's images into fixed-capacity costume pages; returns the pages, an (target, image) -> page slot map & the budget rows
def paginate_native_images():
    pages, locations, targets = [], {}, []
    for target in [TARGET_OBJECTS, TARGET_RINGS, TARGET_STORY]:
        keys = [key for key in IMAGES if key in TARGET_IMAGES[target]]
        for start in range(0, len(keys), 2048 - RENDER_RESERVATIONS):
            selected = keys[start:start + 2048 - RENDER_RESERVATIONS]
            page_id = len(pages) + 1
            page_name = target + ' page ' + str(start // (2048 - RENDER_RESERVATIONS) + 1)
            images = [IMAGES[key]['name'] for key in selected]
            pages.append({'id': page_id, 'name': page_name, 'target': target, 'images': images})
            for index, image in enumerate(images, 1):
                locations[target, image] = {'page': page_id, 'costume': index}
            targets.append({'name': page_name, 'subsystem': 'native-objects' if target == TARGET_OBJECTS else 'giant-rings' if target == TARGET_RINGS else 'source-story',
                            'costumes': len(selected), 'reservedCostumes': RENDER_RESERVATIONS,
                            'textureBytes': sum(key[1] * key[2] * 4 for key in selected)})
    return pages, locations, targets


# stamps each image reference under value with its page & costume slot
def locate_images(value, target, locations):
    if isinstance(value, dict):
        if 'image' in value:
            value.update(locations[target, value['image']])
        else:
            for item in value.values():
                locate_images(item, target, locations)
    elif isinstance(value, list):
        for item in value:
            locate_images(item, target, locations)


# each source slot owns its complete dry component stack and its last wet patch, regardless of art page
def build_native_library(emit=False):
    global EMIT_MEDIA, IMAGES, TARGET_IMAGES, NATIVE_LIBRARY
    collected = collect_objects()
    dry_audit = collected['dryLibrary']
    if not dry_audit['complete']:
        raise ValueError('native level-vram reads need additional source art states before emission')
    IMAGES, TARGET_IMAGES = {}, collections.defaultdict(set)
    EMIT_MEDIA = emit
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    try:
        poses = []
        # the poses in collect_objects' order, then LATE_POSES' (sorted last), each batch's wet art after its dry art
        split = len(INDEXED_FRAMES) - sum(is_late(entry['descriptor']) for entry in INDEXED_FRAMES)
        for entries in [INDEXED_FRAMES[:split], INDEXED_FRAMES[split:]]:
            batch = native_dry_poses(world, entries)
            add_full_screen_wet(entries, batch)
            add_wet_patches(entries, batch)
            poses += batch
        pages, locations, targets = paginate_native_images()
        assert len({pose['key'] for pose in poses}) == len(poses), 'duplicate native source pose key'
        for pose in poses:
            locate_images(pose, pose['target'], locations)
        library = {'schemaVersion': 1, 'representation': 'ordered source slot: static dry component, independent AnPal components, exact whole wet patch last',
                   'coordinates': 'native source pixels; positive x right and positive y down; source object origins retained',
                   'pageCapacity': 2048 - RENDER_RESERVATIONS, 'reservationsPerPage': RENDER_RESERVATIONS,
                   'pages': pages, 'poses': poses, 'latePoses': sorted(LATE_POSES), 'excludedFrames': EXCLUSIONS}
        NATIVE_LIBRARY = library
        audit = {'complete': True, 'sourceFrames': len(poses), 'uniqueImages': len(IMAGES), 'targets': targets,
                 'allTargetsWithinLimit': all(target['costumes'] + target['reservedCostumes'] <= 2048 for target in targets),
                 'representation': library['representation'], 'envelope': 'all local integer cuts for every exposed inventoried source pose; no player reach pruning',
                 'sourceChecks': collected['sourceChecks'],
                 'dryLibrary': dry_audit, 'excludedFrames': EXCLUSIONS, 'gameplayAcceptance': False,
                 'status': 'complete conservative native source-art library; fixture renderer and compiled archive still require validation'}
        if emit:
            lib.CATALOG['nativeObjects'] = library
            lib.CATALOG['objectMediaExclusions'] = EXCLUSIONS
            lib.CATALOG['objectMediaBudget'] = audit
        return audit
    finally:
        EMIT_MEDIA = True


def measure_objects():
    return build_native_library()


def prepare_objects():
    return build_native_library(emit=True)


# the fixture oracle composes original indexed source art directly, without reading art pages or canonical aliases
def source_slot_rgba(slot):
    key = f"{slot['act']}:{slot['kind']}:{slot['frame']}"
    entry = next((entry for entry in INDEXED_FRAMES if f"{entry['descriptor']['act']}:{entry['descriptor']['kind']}:{entry['descriptor']['frame']}" == key), None)
    if entry is None:
        raise ValueError('unknown native fixture pose ' + key)
    descriptor = entry['descriptor']
    state = slot.get('paletteState', 'normal')
    scene = state if state != 'normal' else slot.get('scene', 'normal')
    config = next((config for config in dry_configurations(entry) if config['name'] == scene), None)
    if config is None:
        raise ValueError('unknown native fixture palette scene ' + scene + ' for ' + key)
    palette = config['palette']
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    tick = slot.get('tick', 0)
    for bank in config['banks']:
        phase = tick % bank['periodTicks']
        for index, duration in enumerate(bank['durationsTicks']):
            if phase < duration:
                palette = world.palette_words(palette, bank['indices'], bank['frames'][index])
                break
            phase -= duration
    width, height = descriptor['width'], descriptor['height']
    flip_x, flip_y = slot.get('flipX', False), slot.get('flipY', False)
    pixels = lib.flip(entry['indexed'], width, height, False, flip_y)
    pivot = {'x': width - descriptor['pivot']['x'] if flip_x else descriptor['pivot']['x'],
             'y': height - descriptor['pivot']['y'] if flip_y else descriptor['pivot']['y']}
    water_state = slot.get('water', {})
    wet = dict((name, wet) for name, _, wet in entry['paletteStates']).get(state)
    if wet is None:
        raise ValueError('unknown native fixture palette state ' + state)
    if water_state.get('enabled', False):
        if not any(reach.get('waterEnabled', True) for reach in descriptor['exposure']):
            raise ValueError('water-enabled fixture uses source-dry-only pose ' + key)
        if water_state.get('fullScreenWet', False):
            rgba = lib.rgba_bytes(pixels, wet)
        else:
            cut = water_state['level'] - slot['sourceY'] + pivot['y']
            if cut != int(cut):
                raise ValueError('source scanline cut must be an integer')
            rgba = water.mixed_rgba(pixels, width, height, palette, wet, slot['act'], int(cut))
    else:
        rgba = lib.rgba_bytes(pixels, palette)
    rgba = flip_rgba(rgba, width, height, flip_x, False)
    return {'width': width, 'height': height, 'rgba': rgba, 'left': slot['sourceX'] - pivot['x'], 'top': slot['sourceY'] - pivot['y']}


def render_fixture_rgba(slots, width, height, camera_x=0, camera_y=0, scale=1, background=(0, 0, 0, 0)):
    import math
    output_width, output_height = round(width * scale), round(height * scale)
    output = bytearray(bytes(background) * (output_width * output_height))
    for slot in slots:
        art = source_slot_rgba(slot)
        left, top = art['left'] - camera_x + width / 2, art['top'] - camera_y + height / 2
        for y in range(max(0, math.ceil(top * scale - 0.5)), min(output_height, math.ceil((top + art['height']) * scale - 0.5))):
            source_y = math.floor((y + 0.5) / scale - top)
            for x in range(max(0, math.ceil(left * scale - 0.5)), min(output_width, math.ceil((left + art['width']) * scale - 0.5))):
                source_x = math.floor((x + 0.5) / scale - left)
                at = (source_y * art['width'] + source_x) * 4
                if art['rgba'][at + 3]:
                    destination = (y * output_width + x) * 4
                    output[destination:destination + 4] = art['rgba'][at:at + 4]
    return bytes(output)


class OracleFixture(TypedDict):
    # the image name's stem
    id: str
    # {x, y}: the view centre in source px
    camera: dict[str, float]
    # each as object_render.py resolveObjectSlot takes it
    slots: list[dict]


class OracleRecipe(TypedDict):
    # the view's size in px at scale 1
    width: int
    height: int
    # read when no output_directory is passed
    outputDirectory: NotRequired[str]
    fixtures: list[OracleFixture]


# no intake pass calls this: a script that sets s3k_assets.ZONE (as tools/media/prepare-assets.py does) passes the recipe. a
# relative output directory is the repo's & the receipt names its images by file name beside it, so no host path is
# recorded
def write_fixture_oracles(recipe: OracleRecipe, output_directory=None):
    output = lib.PROJECT / (output_directory or recipe['outputDirectory'])
    output.mkdir(parents=True, exist_ok=True)
    if not INDEXED_FRAMES:
        collect_objects()
    images = []
    for fixture in recipe['fixtures']:
        for scale in [1, 1.25]:
            rgba = render_fixture_rgba(fixture['slots'], recipe['width'], recipe['height'], fixture['camera']['x'], fixture['camera']['y'], scale, (0, 0, 0, 255))
            path = output / (fixture['id'] + '-' + str(scale) + '.png')
            payload = water.rgba_png_bytes(round(recipe['width'] * scale), round(recipe['height'] * scale), rgba)
            lib.write_atomic(path, payload)
            images.append({'fixture': fixture['id'], 'scale': scale, 'path': path.name, 'sha256': lib.sha(payload), 'rgbaSha256': lib.sha(rgba)})
    receipt = {'schemaVersion': 1, 'oracle': 'original source-indexed mappings and palette timelines; no canonical aliases, page refs or generated pngs read',
               'sourceOwnerSha256': lib.sha(Path(__file__).read_bytes()), 'recipeSha256': lib.sha(json.dumps(recipe, sort_keys=True).encode()),
               'images': images, 'gameplayAcceptance': False}
    lib.write_atomic(output / 'source-oracles.json', (json.dumps(receipt, indent=2) + '\n').encode())
    return receipt
