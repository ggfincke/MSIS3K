# tools/media/decode-level.py
# decode one zone act from the disassembly's sonic3k.asm tables into reference/<zone>/decoded/act<N>/
import argparse
import hashlib
import importlib.util
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import NotRequired, Required, TypedDict

from s3k_assets import read_original
from skdisasm_source import COMMIT, REPOSITORY, blobs, matches_blob, revision

ROOT = Path(__file__).resolve().parents[2]
# not resolved: the worktrees symlink skdisasm, and inventory paths stay relative to the zone's reference dir
SOURCE = ROOT / 'reference/s3k/skdisasm'
GAME = 'Sonic the Hedgehog 3 & Knuckles (Genesis)'
STATUS = 'reference decoded; not integrated or gameplay verified'

SPEC = importlib.util.spec_from_file_location('s3k_codec', Path(__file__).with_name('s3k_codec.py'))
CODEC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CODEC)

# where a set's mid-act loads land, in load order & the kind's units
LOAD_OFFSETS = read_original('tools/media/decode-level.py', 'LOAD_OFFSETS', dict)
INTRO_START = read_original('tools/media/decode-level.py', 'INTRO_START', dict)
DEATH_EGG_TRIGGER = read_original('tools/media/decode-level.py', 'DEATH_EGG_TRIGGER', str)

# the tables live in sonic3k.asm; the s3 zones' art, layout, collision & mapping labels only in the lock-on half it
# includes when Sonic3_Complete
TABLES = ['sonic3k.asm', 'Lockon S3/LockOn Data.asm']


# art a resize routine loads mid-act: another LevelLoadBlock row, or loads over the act's art w/ the palette it loads
class ArtSet(TypedDict, total=False):
    # provenance: the routine & camera position that load it
    trigger: Required[str]
    row: int
    # (label, kind, offset) per Queue_Kos / Queue_Kos_Module write, the offset in the kind's units
    loads: list[tuple[str, str, int]]
    # a PalID_* the set loads
    palette: str


# an act's art when it is not only its own row: the row it loads instead & its mid-act sets
class ActArt(TypedDict, total=False):
    row: int
    trigger: str
    sets: dict[str, ArtSet]


# a start the code hard-codes, w/ its provenance
class IntroStart(TypedDict):
    x: int
    y: int
    source: str


# only what the rom decides in code rather than tables
class ZoneDecode(TypedDict):
    code: str
    index: int
    # by act: CheckLevelForWater & the act's palette load; an act w/o one is dry
    waterPalettes: dict[int, str]
    # by act: the boss palettes
    extraPalettes: dict[int, list[str]]
    # the General/Sprites folders the inventory keeps
    inventorySprites: list[str]
    # the enemy art banks act 1 decodes
    enemies: NotRequired[list[str]]
    # by act
    artSets: NotRequired[dict[int, ActArt]]
    # by act
    introStart: NotRequired[dict[int, IntroStart]]
    # the global sonic3k.asm tables the zone's own code reads at compose
    tables: NotRequired[list[str]]


ZONES: dict[str, ZoneDecode] = {
    'angel-island': {
        'code': 'AIZ', 'index': 0,
        'waterPalettes': {1: 'Pal_AIZ_Water', 2: 'Pal_AIZ2_Water'},
        'extraPalettes': {},
        'inventorySprites': ['Sonic', 'Bloominator', 'Rhinobot', 'Monkey Dude', 'Caterkiller Jr', 'Buttons', 'Knuckles', 'SS Entry', 'Signpost', 'Robotnik', 'Egg Capsule', 'Boss Explosion', 'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon'],
        'artSets': {
            1: {
                'row': 0xD * 2, 'trigger': 'sonic3k.asm:LoadLevelLoadBlock / LoadLevelLoadBlock2, the $D00 row w/ a star post or for Tails & Knuckles; AIZ1_Resize loc_1C4D0 queues its sets over the intro\'s at camera x $1400',
                'sets': {
                    'intro': {'row': 0, 'trigger': 'sonic3k.asm:LoadLevelLoadBlock, the act row for Sonic w/o a star post (the intro)'},
                    'flames': {'loads': [('AIZ1_8x8_Flames_KosM', 'tiles', 0x500)], 'trigger': 'sonic3k.asm:AIZ1_Resize loc_1C5C6, camera x $2E00'},
                },
            },
            2: {
                'sets': {
                    'bombership': {
                        'loads': [('AIZ2_16x16_BomberShip_Kos', 'blocks', LOAD_OFFSETS['bombership'][0]),
                                  ('AIZ2_8x8_BomberShip_KosM', 'tiles', LOAD_OFFSETS['bombership'][1]),
                                  ('ArtKosM_AIZ2Bombership2_8x8', 'tiles', LOAD_OFFSETS['bombership'][2])],
                        'palette': 'PalID_AIZBoss', 'trigger': 'sonic3k.asm:AIZ2_SonicResize4, camera x $3C00',
                    },
                },
            },
        },
        'introStart': {1: {'x': INTRO_START['x'], 'y': INTRO_START['y'], 'source': 'sonic3k.asm:loc_1BE7A, Sonic or Sonic & Tails w/o a star post'}},
        'tables': ['SineTable'],
    },
    'hydrocity': {
        'code': 'HCZ', 'index': 1,
        'waterPalettes': {1: 'Pal_HCZ1_Water', 2: 'Pal_HCZ2_Water'},
        'extraPalettes': {2: ['Pal_HCZEndBoss']},
        'enemies': ['Blastoid', 'Turbo Spiker', 'Mega Chopper', 'Pointdexter', 'Jawz'],
        'inventorySprites': ['Sonic', 'Blastoid', 'Buggernaut', 'Turbo Spiker', 'Mega Chopper', 'Pointdexter', 'Jawz'],
    },
    'marble-garden': {
        'code': 'MGZ', 'index': 2,
        'waterPalettes': {},
        'extraPalettes': {2: ['Pal_MGZEndBoss']},
        'inventorySprites': ['Sonic', 'Spiker', 'Mantis', 'Bubbles Badnik', 'Signpost', 'Egg Capsule', 'Robotnik', 'Boss Explosion', 'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon'],
    },
    # act 2's lights-out flash (loc_62480) is Pal_CNZFlash, a palette the knuckles cutscene loads, not a level table
    'carnival-night': {
        'code': 'CNZ', 'index': 3,
        'waterPalettes': {2: 'Pal_CNZ_Water'},
        'extraPalettes': {1: ['Pal_CNZMiniboss'], 2: ['Pal_CNZEndBoss', 'Pal_CNZFlash']},
        'inventorySprites': ['Sonic', 'Clamer', 'Sparkle', 'Batbot', 'Signpost', 'Egg Capsule', 'Robotnik', 'Boss Explosion', 'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon', 'Knuckles', 'Buttons'],
        'tables': ['SineTable'],
    },
    'icecap': {
        'code': 'ICZ', 'index': 5,
        'waterPalettes': {2: 'Pal_ICZ2_Water'},
        'extraPalettes': {2: ['Pal_ICZMiniboss', 'Pal_AfterMiniboss_ICZ', 'Pal_ICZEndBoss']},
        'inventorySprites': ['Sonic', 'Snowboard', 'Tails', 'Knuckles', 'Teleporter', 'Penguinator',
                             'Star Pointer', 'Signpost', 'Egg Capsule', 'Robotnik', 'Boss Explosion',
                             'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon', 'Buttons'],
        'enemies': ['Star Pointer'],
        'tables': ['SineTable', 'ICZSnowboard_Slope1', 'ICZSnowboard_Slope2'],
        'artSets': {1: {'sets': {'transition': {
            'trigger': 'sonic3k.asm:ICZ1BGE_Normal, camera x $6900',
            'loads': [('ICZ2_128x128_Secondary_Kos', 'chunks', LOAD_OFFSETS['transition'][0]),
                      ('ICZ2_16x16_Secondary_Kos', 'blocks', LOAD_OFFSETS['transition'][1]),
                      ('ICZ2_8x8_Secondary_KosM', 'tiles', LOAD_OFFSETS['transition'][2])],
        }}}},
    },
    # act 1 is dry (CheckLevelForWater sets Water_flag for $601 only); act 1's LBZ1BGE_Normal queue is act 2's own art,
    # which the act switch loads whole, so only act 2's death egg load is a set
    'launch-base': {
        'code': 'LBZ', 'index': 6,
        'waterPalettes': {2: 'Pal_LBZ_Water'},
        'extraPalettes': {1: ['Pal_LBZMiniboss'], 2: ['Pal_LBZEndBoss', 'Pal_LBZFinalBoss1', 'Pal_LBZFinalBoss2']},
        'inventorySprites': ['Sonic', 'Tails', 'Knuckles', 'Snale Blaster', 'Ribot', 'Orbinaut', 'Corkey', 'Flybot767',
                             'Signpost', 'Egg Capsule', 'Egg Robo', 'Robotnik', 'Boss Explosion', 'Enemy Misc',
                             'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon', 'Buttons'],
        # PLCKosM_LBZ's KosM banks; Flybot767 loads its frames through a DPLC from uncompressed art
        'enemies': ['Snale Blaster', 'Orbinaut', 'Ribot', 'Corkey'],
        'tables': ['SineTable'],
        'artSets': {2: {'sets': {'death-egg': {
            'trigger': DEATH_EGG_TRIGGER,
            'loads': [('LBZ2_16x16_DeathEgg_Kos', 'blocks', LOAD_OFFSETS['death-egg'][0]),
                      ('LBZ2_128x128_DeathEgg_Kos', 'chunks', LOAD_OFFSETS['death-egg'][1]),
                      ('LBZ2_8x8_DeathEgg_KosM', 'tiles', LOAD_OFFSETS['death-egg'][2]),
                      ('ArtKosM_LBZ2DeathEgg2_8x8', 'tiles', LOAD_OFFSETS['death-egg'][3])],
        }}}},
    },
}

LABEL = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$')


def strip_comment(line):
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == ';' and not quoted:
            return line[:i]
    return line


def number(text):
    text = text.strip()
    sign = -1 if text.startswith('-') else 1
    text = text.lstrip('-')
    return sign * (int(text[1:], 16) if text.startswith('$') else int(text))


class Asm:
    """A line index over assembly files: labels, their bodies and the binclude each label points at."""

    def __init__(self, *tables):
        self.lines = []
        self.labels = {}
        self.files = {}
        # a label two files define (the cart ram equates) is unusable
        self.twice = set()
        for table in tables:
            pending = []
            for raw in table.decode('latin-1').splitlines():
                line = strip_comment(raw).rstrip()
                match = LABEL.match(line)
                label, body = (match.group(1), match.group(2).strip()) if match else (None, line.strip())
                if label:
                    if label in self.labels:
                        self.twice.add(label)
                    self.labels[label] = len(self.lines)
                    pending.append(label)
                self.lines.append((label, body))
                directive, args = split(body)
                # labels with no data of their own fall through to the next binclude, as their rom addresses do
                if directive == 'binclude':
                    for name in pending:
                        self.files[name] = args[0].strip('"')
                    pending = []
                elif body and directive != 'even':
                    pending = []
            # a file's last label does not fall into the next file
            self.lines.append((None, ';'))

    # (directive, args) from a label's own line onward, skipping blanks, until another label or another directive
    def rows(self, label, *directives):
        assert label not in self.twice, label
        start = self.labels[label]
        for i in range(start, len(self.lines)):
            name, body = self.lines[i]
            if name and i != start:
                return
            if not body:
                continue
            directive, args = split(body)
            if directive not in directives:
                return
            yield directive, args

    def table(self, label, directive):
        return [args for _, args in self.rows(label, directive)]


def split(body):
    if not body:
        return None, []
    parts = body.split(None, 1)
    return parts[0], [a.strip() for a in parts[1].split(',')] if len(parts) > 1 else []


# the label names the format (ArtKosM_FBZ, MGZ_8x8_Primary_KosM, SOZ_128x128_Kos); a .bin path can be kosinski too
def compression(label):
    if 'KosM' in label:
        return 'KosM'
    if 'Kos' in label:
        return 'Kos'
    raise SystemExit(f'{label}: no Kos/KosM marker')


# bytes per tile, block & chunk
SIZES = {'tiles': 32, 'blocks': 8, 'chunks': 128}


# the layout's chunk grids; each row entry holds a foreground & a background pointer word
def layout_grids(layout):
    fgw, bgw, fgh, bgh = struct.unpack('>4H', layout[:8])
    grids = {}
    for name, width, height, pointer_offset in [('foreground', fgw, fgh, 0), ('background', bgw, bgh, 2)]:
        rows = []
        for y in range(height):
            pointer = int.from_bytes(layout[8 + y * 4 + pointer_offset:10 + y * 4 + pointer_offset], 'big')
            rows.append(list(layout[pointer - 0x8000:pointer - 0x8000 + width]) if pointer else [0] * width)
        grids[name] = {'widthChunks': width, 'heightChunks': height, 'chunkSize': 128, 'rows': rows}
    return grids


# each placement keeps its id & the pointer label the id names, up to the 0xFFFF terminator
def object_placements(data, pointers):
    objects = []
    for i in range(0, len(data) - 5, 6):
        x, raw_y, object_id, subtype = struct.unpack('>HHBB', data[i:i + 6])
        if x == 0xFFFF:
            break
        objects.append({'index': len(objects), 'x': x, 'y': raw_y & 0xFFF, 'id': object_id, 'label': pointers[object_id], 'subtype': subtype, 'flipX': bool(raw_y & 0x2000), 'flipY': bool(raw_y & 0x4000), 'loadAtAnyY': bool(raw_y & 0x8000)})
    return objects


def ring_placements(data):
    rings = []
    for i in range(0, len(data) - 3, 4):
        x, y = struct.unpack('>HH', data[i:i + 4])
        if x == 0xFFFF:
            break
        if x or y:
            rings.append({'x': x, 'y': y})
    return rings


# one decoded act: reads the tables in order, queues every output file & builds level.json and the inventory
class ActDecode:
    def __init__(self, zone, act, source):
        self.zone = zone
        self.act = act
        self.source = source
        self.inputs = {}
        self.meta = ZONES[zone]
        self.code = self.meta['code']
        self.row = self.meta['index'] * 2 + act - 1
        self.asm = Asm(*(self.read(name) for name in TABLES))
        # s3.asm gives only the s3-format zones' height & angle tables (see put_collision)
        self.s3 = Asm(self.read('s3.asm'))
        self.outputs = []
        # PalPoint includes the palette pointer table; palptr maps an id to its Pal_* label, RAM line & size
        self.palptr = self.read_palette_pointers()

    def read(self, rel):
        relative = Path(rel).as_posix()
        if relative not in self.inputs:
            self.inputs[relative] = (self.source / relative).read_bytes()
        return self.inputs[relative]

    def put(self, name, data):
        self.outputs.append((name, data))
        return data

    # queues a source file under its own path
    def put_file(self, rel):
        return self.put(rel, self.read(rel))

    def resolve(self, label, index=None):
        if index is None:
            index = self.asm
        if label not in index.files:
            raise SystemExit(f'{label}: no binclude')
        return index.files[label]

    def unpack(self, label):
        data = self.read(self.resolve(label))
        return CODEC.moduled(data) if compression(label) == 'KosM' else CODEC.kosinski(data)[0]

    def read_palette_pointers(self):
        pointers = Path(self.asm.table('PalPoint', 'include')[0][0].strip('"'))
        palptr = {}
        for raw in self.read(pointers).decode('latin-1').splitlines():
            match = re.match(r'^(PalID_\w+):\s*palptr\s+(.*)$', strip_comment(raw).strip())
            if match:
                label, ram, size = [a.strip() for a in match.group(2).split(',')]
                palptr[match.group(1)] = {'id': match.group(1), 'label': label, 'ram': ram, 'bytes': number(size)}
        return palptr

    def pal(self, palette_id):
        return dict(self.palptr[palette_id], source=self.resolve(self.palptr[palette_id]['label']))

    # LevelLoadBlock: plc1, plc2, palette id, then primary/secondary 8x8, 16x16 & 128x128 labels
    def decode_art(self, load, prefix=''):
        art = {}
        for kind, pair in zip(SIZES, [load[3:5], load[5:7], load[7:9]]):
            labels = pair[:1] if pair[0] == pair[1] else pair
            parts, files = [], []
            for label in labels:
                files.append(f'{prefix}{kind}/{Path(self.resolve(label)).stem}.bin')
                parts.append(self.put(files[-1], self.unpack(label)))
            combined = self.put(f'{prefix}{kind}/combined.bin', b''.join(parts))
            art[kind] = {'labels': labels, 'sources': [self.resolve(l) for l in labels], 'files': files, 'compression': compression(labels[0]), 'count': len(combined) // SIZES[kind]}
        return art

    # a set is another row's art or loads over the act's art at block & tile offsets, as Queue_Kos & Queue_Kos_Module
    # write them; each set's art decodes under art/<set>/
    def decode_art_sets(self, sets, rows):
        art_sets = {}
        for name, spec in sets.get('sets', {}).items():
            entry = {'trigger': spec['trigger']}
            if 'row' in spec:
                entry.update(row=spec['row'], palette=self.pal(rows[spec['row']][2]), art=self.decode_art(rows[spec['row']], f'art/{name}/'))
            else:
                self.load_over_art(entry, name, spec)
            art_sets[name] = entry
        return art_sets

    # fills entry w/ the loads stamped over the act's combined art & the images they make
    def load_over_art(self, entry, name, spec):
        images, entry['loads'], entry['art'] = {}, [], {}
        for label, kind, offset in spec['loads']:
            data, start = self.unpack(label), offset * SIZES[kind]
            image = images.setdefault(kind, bytearray(dict(self.outputs)[f'{kind}/combined.bin']))
            image.extend(bytes(max(0, start + len(data) - len(image))))
            image[start:start + len(data)] = data
            entry['loads'].append({'label': label, 'source': self.resolve(label), 'kind': kind, 'offset': offset, 'compression': compression(label), 'count': len(data) // SIZES[kind]})
        for kind, image in images.items():
            entry['art'][kind] = {'file': f'art/{name}/{kind}/combined.bin', 'count': len(image) // SIZES[kind]}
            self.put(entry['art'][kind]['file'], bytes(image))
        if spec.get('palette'):
            entry['palette'] = self.pal(spec['palette'])

    # returns the collision label & the shared table paths (act 1 only)
    def put_collision(self):
        # SolidIndexes marks s3 data (the word-per-block format, read a low byte at a time through Solid+1) w/
        # Noninterleaved_Solid_Flag; the S&K format interleaves both planes a byte each per block
        solid, *flags = self.asm.table('SolidIndexes', 'dc.l')[self.row][0].split('+')
        self.put_file(self.resolve(solid))
        shared_tables = []
        # the global collision arrays live with act 1, the readers' shared dir. sonic3k.asm reads Height Maps.bin for every
        # zone; an s3-format zone keeps s3.asm's tables, which match those on every shape an s3 index reaches (every index
        # is at most 255 & they differ only at the unused 241 to 243), so the shipped zones' collision lists stay as built
        if self.act == 1:
            tables = self.s3 if 'Noninterleaved_Solid_Flag' in flags else self.asm
            for label in ['HeightMaps', 'HeightMapsRot', 'AngleArray']:
                shared_tables.append(self.resolve(label, tables))
                self.put_file(shared_tables[-1])
            for label in self.meta.get('tables', []):
                shared_tables.append(self.resolve(label))
                self.put_file(shared_tables[-1])
        return solid, shared_tables

    # queues the act's palette, the art sets' palettes, the water palette, Pal_SonicTails & the boss extras in that
    # order (the decoded file order is hashed); returns the palette & the extras
    def put_palettes(self, palette_id, art_sets, water_label):
        palette = self.pal(palette_id)
        self.put_file(palette['source'])
        for entry in art_sets.values():
            if 'palette' in entry:
                self.put_file(entry['palette']['source'])
        if water_label:
            self.put_file(self.resolve(water_label))
        if self.act == 1:
            self.put_file(self.resolve('Pal_SonicTails'))
        extras = [{'label': label, 'source': self.resolve(label)} for label in self.meta['extraPalettes'].get(self.act, [])]
        for extra in extras:
            self.put_file(extra['source'])
        return palette, extras

    # Sonic_Start_Locations is one 4-byte binclude file a zone act; returns its path & the x, y pair
    def put_start(self):
        start_source = self.asm.table('Sonic_Start_Locations', 'binclude')[self.row][0].strip('"')
        data = self.put_file(start_source)
        assert len(data) == 4, start_source
        return start_source, list(struct.unpack('>2H', data))

    # queues the layout's chunk grids as layout.json & returns them
    def put_layout(self, layout_label):
        grids = layout_grids(self.read(self.resolve(layout_label)))
        self.put('layout.json', json.dumps(grids, indent=2).encode())
        return grids

    # returns objects.json's level.json record
    def put_objects(self):
        # loc_1B6A8 numbers ids through Sprite_Listing3 (SK Set 1) for zones 0 to 6 & $E to $15, else Sprite_ListingK
        # (SK Set 2); each placement keeps its id & the pointer label the id names
        index = self.meta['index']
        listing = 'Sprite_Listing3' if index < 7 or 0xE <= index < 0x16 else 'Sprite_ListingK'
        pointers_file = self.asm.table(listing, 'include')[0][0].strip('"')
        pointers = [strip_comment(raw).split()[1] for raw in self.read(pointers_file).decode('latin-1').splitlines() if strip_comment(raw).split()[:1] == ['dc.l']]
        label = self.asm.table('SpriteLocPtrs', 'dc.l')[self.row][0]
        objects = object_placements(self.read(self.resolve(label)), pointers)
        self.put('objects.json', json.dumps(objects, indent=2).encode())
        return {'label': label, 'source': self.resolve(label), 'file': 'objects.json', 'ids': {'label': listing, 'source': pointers_file}, 'count': len(objects)}

    # returns rings.json's level.json record
    def put_rings(self):
        label = self.asm.table('RingLocPtrs', 'dc.l')[self.row][0]
        rings = ring_placements(self.read(self.resolve(label)))
        self.put('rings.json', json.dumps(rings, indent=2).encode())
        return {'label': label, 'source': self.resolve(label), 'file': 'rings.json', 'count': len(rings)}

    # the enemy art banks are act-independent, so only the act 1 run writes them; a zone w/o an enemies list writes
    # none (marble garden's intake decodes its badnik art itself)
    def put_enemies(self):
        if self.act == 1:
            for enemy in self.meta.get('enemies', []):
                path = f'General/Sprites/{enemy}/{enemy}.kosm'
                assert path in self.asm.files.values(), path
                self.put(f'enemies/{enemy}.bin', CODEC.moduled(self.read(path)))

    # LevelSizes' x & y bounds for the act's row
    def level_sizes(self):
        xstart, xend, ystart, yend = [number(a) for a in self.asm.table('LevelSizes', 'dc.w')[self.row]]
        return {'xStart': xstart, 'xEnd': xend, 'yStart': ystart, 'yEnd': yend}

    # the act's starting water height & palette, or None for a dry act
    def water_record(self, water_label):
        if not water_label:
            return None
        heights = self.read(self.resolve('StartingWaterHeights'))
        return {'startHeight': int.from_bytes(heights[self.row * 2:self.row * 2 + 2], 'big'), 'palette': {'label': water_label, 'source': self.resolve(water_label)}}

    # Offs_AniFunc & Offs_AniPLC label one interleaved list of AnimateTiles_* & AniPLC_* words, a pair per zone act
    def animated_tiles(self):
        offsets = self.asm.table('Offs_AniFunc', 'dc.w') + self.asm.table('Offs_AniPLC', 'dc.w')
        function, plc = [args[0].split('-')[0] for args in offsets[self.row * 2:self.row * 2 + 2]]
        declarations = []
        for directive, args in self.asm.rows(plc, 'zoneanimstart', 'zoneanimdecl', 'dc.b', 'even'):
            if directive == 'zoneanimdecl':
                duration, label, vram, entries, tiles = args
                declarations.append({'duration': number(duration), 'art': label, 'source': self.resolve(label), 'vramTile': number(vram), 'frames': number(entries), 'tiles': number(tiles), 'data': []})
            elif directive == 'dc.b':
                declarations[-1]['data'].extend(number(a) for a in args)
        for decl in declarations:
            # a duration of -1 gives every frame its own (tile offset, duration) byte pair
            step = 2 if decl['duration'] == -1 else 1
            data = decl.pop('data')
            assert len(data) == decl['frames'] * step, decl
            decl['frameData'] = [data[i:i + step] if step == 2 else [data[i], decl['duration']] for i in range(0, len(data), step)]
        return {'function': function, 'label': plc, 'declarations': declarations}

    # queue order is the decoded file order, so the steps stay in the order the files are written
    def run(self):
        sets = self.meta.get('artSets', {}).get(self.act, {})
        rows = self.asm.table('LevelLoadBlock', 'levartptrs')
        art_row = sets.get('row', self.row)
        palette_id = rows[art_row][2]
        art = self.decode_art(rows[art_row])
        art_sets = self.decode_art_sets(sets, rows)
        solid, shared_tables = self.put_collision()
        water_label = self.meta['waterPalettes'].get(self.act)
        palette, extras = self.put_palettes(palette_id, art_sets, water_label)
        start_source, start = self.put_start()
        layout_label = self.asm.table('LevelPtrs', 'dc.l')[self.row][0]
        grids = self.put_layout(layout_label)
        objects = self.put_objects()
        rings = self.put_rings()
        self.put_enemies()
        # OffsAnPal holds one palette cycle routine per zone act; AnPal_None means no cycle
        cycle = self.asm.table('OffsAnPal', 'dc.w')[self.row][0].split('-')[0]
        water = self.water_record(water_label)
        animated = self.animated_tiles()
        provenance, sources = self.source_records(ROOT / 'reference' / self.zone)
        level = {
            'schemaVersion': 1, 'zone': self.zone, 'code': self.code, 'zoneIndex': self.meta['index'], 'act': self.act, 'row': self.row,
            **provenance, 'table': TABLES[0],
            'dimensions': {name: {'widthChunks': g['widthChunks'], 'heightChunks': g['heightChunks'], 'pixels': [g['widthChunks'] * 128, g['heightChunks'] * 128]} for name, g in grids.items()},
            'start': {'x': start[0], 'y': start[1], 'source': start_source},
            'levelSizes': self.level_sizes(),
            'water': water,
            'palette': palette,
            'extraPalettes': extras,
            'art': art,
            'collision': {'label': solid, 'source': self.resolve(solid)},
            'layout': {'label': layout_label, 'source': self.resolve(layout_label), 'file': 'layout.json'},
            'objects': objects,
            'rings': rings,
            'animatedTiles': animated,
            'paletteCycle': cycle,
            # the files of this act's directory a build reads (engine/player/tiles.py read_collision_data & engine/objects/runtime.py
            # read_placements; act 1's also the height, rotated & angle tables every act shares & the zone's tables), which
            # its input closure hashes in place of the whole tree
            'buildInputs': ['level.json', 'layout.json', 'chunks/combined.bin', self.resolve(solid), 'objects.json', 'rings.json', *shared_tables],
        }
        # only a zone that has them records art sets & a hard-coded start
        if art_row != self.row:
            level['artRow'] = art_row
        if art_sets:
            level['artSets'] = art_sets
        if self.act in self.meta.get('introStart', {}):
            level['introStart'] = self.meta['introStart'][self.act]
        self.put('level.json', json.dumps(level, indent=2).encode())
        return self.outputs, self.inventory(level, start, provenance, sources), level

    # the decoded files' hashes & every source file the zone's decode reads
    def inventory(self, level, start, provenance, sources):
        decoded = [{'path': f'decoded/act{self.act}/{name}', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in self.outputs]
        fg, bg = level['dimensions']['foreground'], level['dimensions']['background']
        return {'schemaVersion': 1, 'status': STATUS, **provenance, 'act': self.act, 'game': GAME, 'foregroundPixels': fg['pixels'], 'backgroundPixels': bg['pixels'], 'spawn': start, 'objects': level['objects']['count'], 'rings': level['rings']['count'], 'decoded': decoded, 'sources': sources}

    # every skdisasm file under the zone's code folder, Misc, Sound & the inventory's sprite folders
    def source_records(self, zone_dir):
        prefixes = [f'Levels/{self.code}', 'Levels/Misc', 'Sound',
                    *(f'General/Sprites/{name}' for name in self.meta['inventorySprites'])]
        paths = set(self.inputs)
        for prefix in prefixes:
            paths.update(path.relative_to(self.source).as_posix() for path in (self.source / prefix).rglob('*') if path.is_file())
        ordered = sorted(paths, key=Path)
        commit = revision(self.source)
        # a file the commit has & this copy lost makes it a modified one
        matches = commit is not None and all(name in paths for name in blobs(self.source, commit)
                                             if name.startswith(tuple(prefix + '/' for prefix in prefixes)))
        records = []
        for relative in ordered:
            path = self.source / relative
            data = self.inputs[relative] if relative in self.inputs else path.read_bytes()
            matches = matches and matches_blob(self.source, commit, relative, data)
            records.append({'path': Path(os.path.relpath(path, zone_dir)).as_posix(), 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
        # only the known upstream tree earns upstream links; a private edit keeps its own byte inventory
        repository = REPOSITORY if matches and commit == COMMIT else None
        if repository:
            for relative, record in zip(ordered, records, strict=True):
                record['sourceUrl'] = f'{repository}/blob/{commit}/' + relative.replace(' ', '%20')
        provenance = {'repository': repository, 'commit': commit if matches else None}
        if not matches:
            provenance['sourceState'] = 'modified working tree' if commit else 'unversioned files'
            if commit:
                provenance['checkoutCommit'] = commit
        return provenance, records


def decode(zone, act, source):
    return ActDecode(zone, act, source).run()


def main():
    parser = argparse.ArgumentParser(description='decode one zone act from skdisasm sonic3k.asm')
    parser.add_argument('--zone', required=True, choices=sorted(ZONES))
    parser.add_argument('--act', required=True, type=int, choices=[1, 2])
    parser.add_argument('--check', action='store_true', help='compare in memory against the files on disk; write nothing')
    parser.add_argument('--source', type=Path, default=SOURCE, help='skdisasm checkout (default reference/s3k/skdisasm)')
    args = parser.parse_args()
    source = args.source if args.source.is_absolute() else Path.cwd() / args.source
    outputs, inventory, level = decode(args.zone, args.act, source)
    zone_dir = ROOT / 'reference' / args.zone
    out = zone_dir / 'decoded' / f'act{args.act}'
    files = [(out / name, data) for name, data in outputs]
    files.append((zone_dir / f'source-inventory-act{args.act}.json', (json.dumps(inventory, indent=2) + '\n').encode()))
    if args.check:
        bad = 0
        for path, data in files:
            state = 'missing' if not path.is_file() else ('same' if path.read_bytes() == data else 'differs')
            bad += state != 'same'
            print(f'{state:8} {path.relative_to(ROOT)}')
        print(f'{len(files) - bad}/{len(files)} identical')
        sys.exit(1 if bad else 0)
    # unchanged files keep their bytes untouched, since the build hashes this tree as an input
    for path, data in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
    print(json.dumps({k: v for k, v in inventory.items() if k not in ['sources', 'decoded']}, indent=2))
    print(json.dumps({'start': level['start'], 'levelSizes': level['levelSizes'], 'water': level['water'], 'art': {k: v['count'] for k, v in level['art'].items()}}))
    print([(o['path'], o['bytes']) for o in inventory['decoded']])


if __name__ == '__main__':
    main()
