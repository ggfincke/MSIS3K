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

from skdisasm_source import COMMIT, REPOSITORY, blobs, matches_blob, nemesis, revision

ROOT = Path(__file__).resolve().parents[2]
# not resolved: the worktrees symlink skdisasm, and inventory paths stay relative to the zone's reference dir
SOURCE = ROOT / 'reference/s3k/skdisasm'
GAME = 'Sonic the Hedgehog 3 & Knuckles (Genesis)'
STATUS = 'reference decoded; not integrated or gameplay verified'

SPEC = importlib.util.spec_from_file_location('s3k_codec', Path(__file__).with_name('s3k_codec.py'))
CODEC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CODEC)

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


# the six original zones need private regeneration tables independent of the lock-on maps
def original_zones() -> dict[str, ZoneDecode]:
    from s3k_assets import read_original

    # where a set's mid-act loads land, in load order & the kind's units
    LOAD_OFFSETS = read_original('tools/media/decode-level.py', 'LOAD_OFFSETS', dict)
    INTRO_START = read_original('tools/media/decode-level.py', 'INTRO_START', dict)
    DEATH_EGG_TRIGGER = read_original('tools/media/decode-level.py', 'DEATH_EGG_TRIGGER', str)
    return {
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


CAMPAIGN = {zone['id']: zone for zone in json.loads((ROOT / 'engine/maps.json').read_text())['zones']}
SK_SPRITES = ['Sonic', 'Tails', 'Knuckles', 'Signpost', 'Egg Capsule', 'Egg Robo', 'Robotnik',
              'Boss Explosion', 'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon', 'Buttons']


def lock_on_zone(code, palettes):
    return {'code': code, 'waterPalettes': {}, 'extraPalettes': palettes,
            'inventorySprites': SK_SPRITES, 'tables': ['SineTable']}


FBZ_BACKGROUND = ['Pal_FBZBGIndoors', 'Pal_FBZBGOutdoors', 'Pal_FBZCloud']
ZONES = {
    'mushroom-hill': {
        'code': 'MHZ',
        'waterPalettes': {},
        'extraPalettes': {1: ['Pal_MHZMiniboss'], 2: ['Pal_MHZ2Gold', 'Pal_MHZ2Ship', 'Pal_MHZ1', 'Pal_MHZEndBoss']},
        'inventorySprites': ['Sonic', 'Tails', 'Knuckles', 'Madmole', 'Mushmeanie', 'Dragonfly', 'Butterdroid',
                             'Cluckoid', 'Signpost', 'Egg Capsule', 'Egg Robo', 'Robotnik', 'Boss Explosion',
                             'Enemy Misc', 'Level Misc', 'Monitors', 'Ring', 'Starpost', 'HUD Icon', 'Buttons', 'SS Entry'],
        'tables': ['SineTable'],
    },
    'flying-battery': lock_on_zone('FBZ', {1: [*FBZ_BACKGROUND, 'Pal_FBZMiniboss'],
                                            2: [*FBZ_BACKGROUND, 'Pal_FBZ2Subboss', 'Pal_FBZEndBoss']}),
    'sandopolis': lock_on_zone('SOZ', {1: ['Pal_SOZ1_Clone', 'Pal_SOZMinibossFade', 'Pal_SOZMinibossMain'],
                                       2: ['Pal_SOZ2_Extra', 'Pal_SOZEndBoss1', 'Pal_SOZEndBoss2']}),
    'lava-reef': lock_on_zone('LRZ', {1: ['Pal_LRZMiniboss1', 'Pal_LRZMiniboss2', 'Pal_LRZMiniboss3'],
                                      2: ['Pal_LRZRockCrusher'], 3: ['Pal_LRZBossFire', 'Pal_LRZEndBoss']}),
    'hidden-palace': lock_on_zone('HPZ', {1: ['Pal_HPZ']}),
    'sky-sanctuary': lock_on_zone('SSZ', {1: ['Pal_SSZDeathEgg', 'Pal_SSZMTZOrbs'], 2: ['Pal_KnuxSSZEnd']}),
    'death-egg': lock_on_zone('DEZ', {1: ['Pal_DEZMiniboss1', 'Pal_DEZMiniboss2'], 2: ['Pal_DEZEndBoss']}),
    'doomsday': lock_on_zone('DDZ', {}),
    # loc_5ADCE reloads SSZ2 terrain for this scene. it has no issuer or selectable act
    'ending': lock_on_zone('SSZ', {1: ['Pal_Ending1', 'Pal_5B16E', 'Pal_SSZ2', 'Pal_EndingWater', 'Pal_EndingSmallPlane',
                                       'Pal_EndingMasterEmerald', 'Pal_EndingS3KLogo']}),
}


def source_row(zone, act):
    maps = [{'act': 1, 'sourceRow': 27}] if zone == 'ending' else CAMPAIGN[zone]['maps']
    for entry in maps:
        if entry['act'] == act:
            return entry['sourceRow']
    raise ValueError(f'Unknown internal map: {zone}/{act}')


LABEL = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$')

# consecutive queue writes in each event. read offsets from the code so byte and tile addresses stay distinct
EVENT_LOADS = {
    16: [('custom', 'loc_55B08', 2), ('transition', 'loc_55C4E', 2)],
    17: [('custom', 'loc_56550', 2)],
    18: [('transition', 'loc_56BD2', 3)],
    20: [('custom', 'loc_57360', 4)],
    22: [('transition', 'loc_593A8', 2)],
}
SPRITE_BANKS = {
    8: ['FBZMiniboss'], 9: ['FBZCloud', 'FBZBossPillar', 'FBZExitDoor', 'FBZExitHall'],
    16: ['SOZMiniboss', 'SOZSand'], 17: ['SOZEndBoss'],
    18: ['LRZMiniboss'], 19: ['LRZRockCrusher', 'LRZ2DeathEggBG', 'LRZKnuxBoulder'],
    44: ['LRZ3Autoscroll', 'LRZ3DeathEggFlash', 'LRZ3PlatformDebris', 'LRZEndBoss'],
    45: ['HPZKnuxDizzy', 'HPZSmallEmeralds'],
    20: ['SSZDeathEggSmall', 'SSZGHZMisc', 'SSZMTZOrbs', 'SSZSpiralRamp'],
    22: ['DEZMinibossMisc'], 23: ['DEZEndBoss'], 46: ['DEZFinalBossMisc', 'DEZFinalBossDebris'],
    24: ['DDZMisc'],
}
PALETTE_TABLES = {
    16: ['SOZ1'], 17: ['SOZ1', 'SOZ2_Light', 'SOZ2_Light_2'],
    18: ['LRZ12_1', 'LRZ12_2', 'LRZ1_3'], 19: ['LRZ12_1', 'LRZ12_2', 'LRZ2_3'],
    44: ['LRZ12_1', 'LRZ3'], 45: ['HPZ'],
    22: ['DEZ1', 'DEZ12_1', 'DEZ12_2'], 23: ['DEZ12_1', 'DEZ12_2'],
}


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
        self.row = source_row(zone, act)
        self.meta = ZONES[zone] if zone in ZONES else original_zones()[zone]
        self.code = self.meta['code']
        self.asm = Asm(*(self.read(name) for name in TABLES))
        # s3.asm gives only the s3-format zones' height & angle tables (see put_collision)
        self.s3 = Asm(self.read('s3.asm')) if zone not in ZONES else None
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

    def tile_index(self, token):
        if token.startswith('ArtTile_'):
            constants = self.read('sonic3k.constants.asm').decode('latin-1')
            token = re.search(rf'^{token}\s*=\s*(\$[\dA-Fa-f]+)', constants, re.M)[1]
        return number(token)

    def event_destination(self, operand):
        if operand.startswith('#tiles_to_bytes('):
            token = operand.removeprefix('#tiles_to_bytes(').removesuffix(')')
            return 'tiles', self.tile_index(token)
        match = re.fullmatch(r'\((Chunk|Block)_table\+(\$[\dA-Fa-f]+)\)\.[wl]', operand)
        if not match:
            raise ValueError(f'Unexpected terrain write: {operand}')
        kind = match[1].lower() + 's'
        offset, remainder = divmod(number(match[2]), SIZES[kind])
        if remainder:
            raise ValueError(f'Unaligned terrain write: {operand}')
        return kind, offset

    def event_art(self):
        sets = {}
        for name, routine, count in EVENT_LOADS.get(self.row, ()):
            start = self.asm.labels[routine]
            loads = []
            for index in range(start + 2, start + 40):
                label, body = self.asm.lines[index]
                if label:
                    break
                if split(body) not in [('jsr', ['(Queue_Kos).l']), ('jsr', ['(Queue_Kos_Module).l'])]:
                    continue
                source = split(self.asm.lines[index - 2][1])[1][0]
                destination = split(self.asm.lines[index - 1][1])[1][0]
                loads.append((source.removeprefix('(').removesuffix(').l'), *self.event_destination(destination)))
                if len(loads) == count:
                    break
            if len(loads) != count:
                raise ValueError(f'Incomplete terrain queue in {routine}')
            entry = {'trigger': f'sonic3k.asm:{routine}'}
            self.load_over_art(entry, name, {'loads': loads})
            if name == 'transition':
                entry['palette'] = self.pal(self.asm.table('LevelLoadBlock', 'levartptrs')[self.row + 1][2])
                if self.row == 22:
                    entry['palette'].update(offset=32, bytes=64, ram='Normal_palette_line_3')
                if self.row == 18:
                    entry['palette'].update(bytes=32)
                    entry['paletteTail'] = {'label': 'Pal_LRZMiniboss3', 'ram': 'Normal_palette_line_3', 'bytes': 64}
            elif self.row == 20:
                entry['palette'] = {'label': 'Pal_SSZDeathEgg', 'source': self.resolve('Pal_SSZDeathEgg'),
                                    'ram': 'Normal_palette_line_2', 'bytes': 32}
            sets[name] = entry
        return sets

    # loc_5528A replaces the layout but only overwrites part of each art bank. the ram offsets are
    # byte counts, while tiles_to_bytes already takes a tile index.
    def mhz_custom_art(self):
        rows = self.asm.rows('loc_5529C', 'move.l', 'dbf', 'lea', 'jsr', 'move.w')
        writes = [args[0] for op, args in rows if op in ('lea', 'move.w')]
        destinations = [
            ('chunks', '(Chunk_table+', ').l', SIZES['chunks']),
            ('blocks', '(Block_table+', ').w', SIZES['blocks']),
            ('tiles', '#tiles_to_bytes(', ')', 1),
        ]
        loads = []
        for source, destination, (kind, prefix, suffix, divisor) in zip(writes[::2], writes[1::2], destinations, strict=True):
            offset, remainder = divmod(number(destination.removeprefix(prefix).removesuffix(suffix)), divisor)
            if remainder:
                raise ValueError(f'Unaligned MHZ {kind} load at {destination}')
            loads.append((source.removeprefix('(').removesuffix(').l'), kind, offset))
        trigger = 'sonic3k.asm:MHZ2_BackgroundEvent_Index loc_5528A'
        entry = {'trigger': trigger}
        self.load_over_art(entry, 'custom', {'trigger': trigger, 'loads': loads})
        label = 'MHZ_Custom_Layout'
        path = 'art/custom/layout.json'
        self.put_layout(label, path)
        entry['layout'] = {'label': label, 'source': self.resolve(label), 'file': path}
        return entry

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
            if extra['source'] not in dict(self.outputs):
                self.put_file(extra['source'])
            if extra['label'] == 'Pal_DEZEndBoss':
                extra.update(trigger='sonic3k.asm:Obj_DEZEndBoss', ram='Normal_palette_line_2', offset=0, bytes=32,
                             artFile='sprites/DEZEndBoss.bin')
        if self.zone == 'ending':
            self.put_ending_palette(extras)
        return palette, extras

    # sub_5B11C patches the target palette. sub_5B116 also writes the same lines to the live palette.
    def put_ending_palette(self, extras):
        by_label = {entry['label']: entry for entry in extras}
        base = by_label['Pal_Ending1']
        base.update(self.pal('PalID_Ending1'), file='palettes/Pal_Ending1.bin')
        data = bytearray(self.read(base['source']))
        if len(data) != base['bytes']:
            raise ValueError('Invalid Pal_Ending1 length')
        for label, offset, line in [('Pal_5B16E', 0, 2), ('Pal_SSZ2', 0x20, 3)]:
            entry = by_label[label]
            entry.update(trigger='sonic3k.asm:loc_5B120', replaces=base['label'], offset=offset, bytes=0x20,
                         ram=f'Normal_palette_line_{line}', targetRam=f'Target_palette_line_{line}')
            patch = self.read(entry['source'])[offset:offset + entry['bytes']]
            if len(patch) != entry['bytes']:
                raise ValueError(f'Incomplete ending palette line: {label}')
            start = (line - 2) * 0x20
            data[start:start + len(patch)] = patch
        self.put(base['file'], bytes(data))

    # loc_1BE5E selects one of two tables of 4-byte start coordinates
    def put_start(self, table='Sonic_Start_Locations'):
        starts = self.asm.table(table, 'binclude')
        if table == 'Sonic_Start_Locations' and self.row >= len(starts):
            # the second act's label sits inside the contiguous table
            starts.extend(self.asm.table('SOZ2_Start', 'binclude'))
        start_source = starts[self.row][0].strip('"')
        data = self.put_file(start_source)
        assert len(data) == 4, start_source
        return start_source, list(struct.unpack('>2H', data))

    # queues the layout's chunk grids as layout.json & returns them
    def put_layout(self, layout_label, path='layout.json'):
        grids = layout_grids(self.read(self.resolve(layout_label)))
        self.put(path, json.dumps(grids, indent=2).encode())
        return grids

    # a5/a6 point into off-camera columns of the same plane, a1 points at each live rectangle
    def fbz_replacements(self, foreground):
        result = []
        ranges = self.asm.table(f'FBZ{self.act}_LayoutModRange', 'dc.w')
        for index, bounds in enumerate(ranges, 1):
            trigger = f'FBZ1SE_LayoutMod{index}' if self.act == 1 else 'FBZ2_LayoutMod1'
            start = self.asm.labels[trigger]
            pointers, widths, heights = [], [], []
            for _, line in self.asm.lines[start:start + 100]:
                op, args = split(line)
                if op == 'jmp' and args[0] == 'Refresh_PlaneScreenDirect(pc)':
                    break
                if op == 'movea.w' and args[0].endswith('(a3)'):
                    pointers.append([0, number(args[0][:-4] or '0') // 4])
                if pointers and op == 'lea' and args[0].endswith(f'({args[1]})'):
                    pointers[-1][0] = number(args[0][:-4])
                if op in ('subq.w', 'subi.w') and args[1] == 'd0':
                    widths.append(number(args[0][1:]))
                if op == 'moveq' and args[1] == 'd1' and args[0].endswith('-1'):
                    heights.append(number(args[0][1:-2]))
            count = len(widths)
            if not count or len(pointers) != 3 * count:
                raise ValueError(f'Invalid layout copies in {trigger}')
            copies = []
            for i, (width, height) in enumerate(zip(widths, heights, strict=True)):
                copy = {'destination': pointers[2 * count + i], 'width': width, 'height': height}
                for side, source in [('indoors', pointers[i]), ('outdoors', pointers[count + i])]:
                    x, y = source
                    rows = [row[x:x + width] for row in foreground['rows'][y:y + height]]
                    if len(rows) != height or any(len(row) != width for row in rows):
                        raise ValueError(f'Out-of-range layout copy in {trigger}')
                    copy[side] = {'source': source, 'rows': rows}
                copies.append(copy)
            result.append({'trigger': trigger, 'bounds': [number(value) for value in bounds], 'copies': copies})
        return result

    def custom_layout(self, grids, entry):
        # loc_56510 moves four background columns aside. loc_57360 writes the last three foreground columns
        changed = {plane: {**grid, 'rows': [row.copy() for row in grid['rows']]} for plane, grid in grids.items()}
        if self.row == 17:
            for row in changed['background']['rows'][:16]:
                row[4:8] = row[:4]
                row[:4] = [0] * 4
        else:
            start = self.asm.labels['loc_57360']
            end = self.asm.labels['loc_573E4']
            chunks = [number(args[0][1:]) for _, line in self.asm.lines[start:end]
                      for op, args in [split(line)] if op == 'move.b' and args[0].startswith('#')]
            if len(chunks) != 6:
                raise ValueError('Unexpected SSZ1 layout patch')
            for index in range(2):
                changed['foreground']['rows'][index][-3:] = chunks[index * 3:index * 3 + 3]
        path = 'art/custom/layout.json'
        self.put(path, json.dumps(changed, indent=2).encode())
        entry['layout'] = {'file': path, 'trigger': 'loc_56510' if self.row == 17 else 'loc_57360'}

    # returns objects.json's level.json record
    def put_objects(self):
        # loc_1B6A8 numbers ids through Sprite_Listing3 (SK Set 1) for zones 0 to 6 & $E to $15, else Sprite_ListingK
        # (SK Set 2); each placement keeps its id & the pointer label the id names
        index = self.row // 2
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

    def put_enemy_art(self):
        # LoadEnemyArt redirects zone $16 to $0D and $1700 to $0E00. regular acts share act 1's banks.
        row = {44: 26, 45: 27, 46: 28}.get(self.row, self.row)
        if self.act != 1 and row == self.row:
            return
        plc = self.asm.table('Offs_LoadEnemyArt', 'dc.w')[row][0].split('-')[0]
        loads = []
        for op, args in self.asm.rows(plc, 'plrlistheader', 'plreq'):
            if op != 'plreq':
                continue
            tile, label = args
            source = self.resolve(label)
            path = f'enemies/{Path(source).stem}.bin'
            self.put(path, self.unpack(label))
            if row != self.row:
                loads.append({'label': label, 'source': source, 'file': path, 'vramTile': self.tile_index(tile)})
        if row != self.row:
            return {'trigger': 'sonic3k.asm:LoadEnemyArt', 'row': row, 'label': plc, 'loads': loads}

    def put_lock_on_sprites(self):
        if self.code == 'MHZ':
            self.put_mhz_sprites()
            return
        if self.zone == 'ending':
            return
        remap = self.put_enemy_art()
        if self.act == 1:
            self.put(f'sprites/{self.code}TitleCard.bin', self.unpack(f'ArtKosM_{self.code}TitleCard'))
        for bank in SPRITE_BANKS.get(self.row, ()):
            self.put(f'sprites/{bank}.bin', self.unpack(f'ArtKosM_{bank}'))
        return remap

    def put_palette_cycles(self):
        records = []
        for code in PALETTE_TABLES.get(self.row, ()):
            label = 'AnPal_Pal' + code
            words = [number(value) for row in self.asm.table(label, 'dc.w') for value in row]
            if not words:
                raise ValueError(f'Empty palette table {label}')
            path = f'palettes/{label}.bin'
            self.put(path, struct.pack(f'>{len(words)}H', *words))
            records.append({'label': label, 'file': path, 'words': len(words)})
        return records

    # the shared enemy banks include both acts' plc requests, plus two uncompressed dplc sources.
    # resolving the labels keeps the arrow bank under cluckoid, alongside its main art.
    def put_mhz_sprites(self):
        if self.act == 1:
            for op, args in self.asm.rows('PLCKosM_MHZ2', 'plrlistheader', 'plreq'):
                if op == 'plreq':
                    label = args[1]
                    self.put(f'enemies/{Path(self.resolve(label)).stem}.bin', self.unpack(label))
            for label in ['ArtUnc_Butterdroid', 'ArtUnc_Cluckoid']:
                path = self.resolve(label)
                self.put(f'enemies/{Path(path).stem}.bin', self.read(path))
            for label in ['ArtNem_MHZMisc', 'ArtNem_GrayButton', 'ArtNem_DiagonalSpring']:
                path = self.resolve(label)
                self.put(f'sprites/{Path(path).stem}.bin', nemesis(self.read(path)))
            banks = ['ArtKosM_MHZMiniboss', 'ArtKosM_MHZMinibossLog', 'ArtKosM_MHZKnuxPeer', 'ArtKosM_MHZTitleCard']
        else:
            self.put_file(self.resolve('ArtUnc_MHZKnuxPress'))
            banks = ['ArtKosM_MHZEndBoss', 'ArtKosM_MHZEndBossPillar', 'ArtKosM_MHZEndBossSpikes',
                     'ArtKosM_MHZShipPropeller', 'ArtKosM_MHZKnuxSwitch']
        for label in banks:
            self.put(f'sprites/{Path(self.resolve(label)).stem}.bin', self.unpack(label))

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

    def background_tiles(self):
        if self.code == 'MHZ':
            return self.mhz_background_tiles()
        if self.row == 16:
            return [self.background_bank('ArtUnc_AniSOZ1_BG', 0x330, 'word_281B8'),
                    self.background_bank('ArtUnc_AniSOZ1_BG2', 0x33C)]
        if self.row == 17:
            return [self.background_bank('ArtUnc_AniSOZ2_BG', 0x6600 // SIZES['tiles'])]
        if self.code == 'LRZ':
            routine = 'AnimateTiles_LRZ' + str(self.act)
            tiles = [self.event_destination(args[0])[1] for args in self.asm.table(routine, 'move.w')]
            banks = [self.background_bank('ArtUnc_AniLRZ__BG', tiles[0], 'word_2834C')]
            if self.row != 44:
                banks.append(self.background_bank('ArtUnc_AniLRZ__BG2', tiles[1], 'word_283D2'))
            return banks
        return []

    def background_bank(self, label, tile, table=None):
        source = self.resolve(label)
        data = self.put_file(source)
        words = [number(row[0]) for row in self.asm.table(table, 'dc.w')] if table else [0x60, 0]
        pairs = list(zip(words[::2], words[1::2], strict=True))
        frame_bytes = sum(pairs[0]) * 2
        if len(data) % frame_bytes or any(sum(pair) * 2 != frame_bytes for pair in pairs):
            raise ValueError(f'Invalid background frame sizes for {label}')
        return {'art': label, 'source': source, 'vramTile': tile, 'frames': len(data) // frame_bytes,
                'tiles': frame_bytes // SIZES['tiles'], 'dmaWords': pairs}

    # AnimateTiles_MHZ scrolls two more banks outside the timed plc. each shift copies the tail
    # of a frame followed by its head, with the split specified in dma words.
    def mhz_background_tiles(self):
        start = self.asm.labels['AnimateTiles_MHZ']
        end = self.asm.labels['loc_28180']
        routine = [split(body) for _, body in self.asm.lines[start:end] if body]
        banks = []
        for label, splits in [('ArtUnc_AniMHZ__BG', 'word_28114'), ('ArtUnc_AniMHZ__BG2', 'word_28198')]:
            load = routine.index(('lea', [f'({label}).l', 'a0']))
            destination = routine[load + 1][1][0]
            vram_tile = number(destination.removeprefix('#tiles_to_bytes(').removesuffix(')'))
            banks.append(self.background_bank(label, vram_tile, splits))
        return banks

    # Offs_AniFunc & Offs_AniPLC label one interleaved list of AnimateTiles_* & AniPLC_* words, a pair per zone act
    def animated_tiles(self):
        offsets = self.asm.table('Offs_AniFunc', 'dc.w') + self.asm.table('Offs_AniPLC', 'dc.w')
        function, plc = [args[0].split('-')[0] for args in offsets[self.row * 2:self.row * 2 + 2]]
        declarations = []
        # null handlers and the two sandopolis routines never read the paired plc pointer
        if function in ('AnimateTiles_NULL', 'AnimateTiles_SOZ1', 'AnimateTiles_SOZ2'):
            return {'function': function, 'label': plc, 'declarations': []}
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
            if decl['art'] == 'ArtUnc_AniSSZ__2' and len(data) == 4 and decl['frames'] == 3:
                decl['unused'] = data.pop()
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
        art_sets.update(self.event_art())
        if self.code == 'MHZ' and self.act == 2:
            art_sets['custom'] = self.mhz_custom_art()
        solid, shared_tables = self.put_collision()
        water_label = self.meta['waterPalettes'].get(self.act)
        palette, extras = self.put_palettes(palette_id, art_sets, water_label)
        start_source, start = self.put_start()
        layout_label = self.asm.table('LevelPtrs', 'dc.l')[self.row][0]
        grids = self.put_layout(layout_label)
        if self.row in (17, 20):
            self.custom_layout(grids, art_sets['custom'])
        objects = self.put_objects()
        rings = self.put_rings()
        self.put_enemies()
        # OffsAnPal holds one palette cycle routine per zone act; AnPal_None means no cycle
        cycle = self.asm.table('OffsAnPal', 'dc.w')[self.row][0].split('-')[0]
        cycle_data = self.put_palette_cycles()
        water = self.water_record(water_label)
        animated = self.animated_tiles()
        if self.zone in ZONES:
            knuckles_source, knuckles = self.put_start('Knux_Start_Locations')
            enemy_remap = self.put_lock_on_sprites()
            for bank in animated['declarations']:
                if bank['source'] not in dict(self.outputs):
                    self.put_file(bank['source'])
            if background := self.background_tiles():
                animated['background'] = background
        provenance, sources = self.source_records(ROOT / 'reference' / self.zone)
        level = {
            'schemaVersion': 1, 'zone': self.zone, 'code': self.code, 'zoneIndex': self.row // 2, 'act': self.act, 'row': self.row,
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
        if cycle_data:
            level['paletteTables'] = cycle_data
        if self.code == 'FBZ':
            level['layoutReplacements'] = self.fbz_replacements(grids['foreground'])
        if self.zone in ZONES:
            level['knucklesStart'] = {'x': knuckles[0], 'y': knuckles[1], 'source': knuckles_source}
            level['collision']['format'] = 'interleaved'
            if enemy_remap:
                level['enemyArt'] = enemy_remap
                level['buildInputs'].extend(load['file'] for load in enemy_remap['loads'])
            for entry in extras:
                if 'trigger' in entry or 'file' in entry:
                    level['buildInputs'].extend(entry[key] for key in ('source', 'file', 'artFile') if key in entry)
            for entry in art_sets.values():
                if 'layout' in entry:
                    level['buildInputs'].append(entry['layout']['file'])
                if 'chunks' in entry['art']:
                    level['buildInputs'].append(entry['art']['chunks']['file'])
        if self.act in self.meta.get('introStart', {}):
            level['introStart'] = self.meta['introStart'][self.act]
        self.put('level.json', json.dumps(level, indent=2).encode())
        return self.outputs, self.inventory(level, start, provenance, sources), level

    # the decoded files' hashes & every source file the zone's decode reads
    def inventory(self, level, start, provenance, sources):
        decoded = [{'path': f'decoded/act{self.act}/{name}', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in self.outputs]
        fg, bg = level['dimensions']['foreground'], level['dimensions']['background']
        inventory = {'schemaVersion': 1, 'status': STATUS, **provenance, 'act': self.act, 'game': GAME, 'foregroundPixels': fg['pixels'], 'backgroundPixels': bg['pixels'], 'spawn': start, 'objects': level['objects']['count'], 'rings': level['rings']['count'], 'decoded': decoded, 'sources': sources}
        if self.zone in ZONES:
            tools = ['engine/maps.json', 'tools/media/decode-level.py', 'tools/media/skdisasm_source.py', 'tools/media/s3k_codec.py']
            inventory['decoder'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tools}
            inventory['sourcesSha256'] = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
        return inventory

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
            # keep the portable reference path even when --source points at an external checkout
            location = SOURCE / relative if self.zone in ZONES else path
            records.append({'path': Path(os.path.relpath(location, zone_dir)).as_posix(), 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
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
    parser.add_argument('--zone', required=True, choices=sorted({*CAMPAIGN, 'ending'}))
    parser.add_argument('--act', required=True, type=int, help='internal map number, including private boss maps')
    parser.add_argument('--check', action='store_true', help='compare in memory against the files on disk; write nothing')
    parser.add_argument('--source', type=Path, default=SOURCE, help='skdisasm checkout (default reference/s3k/skdisasm)')
    args = parser.parse_args()
    try:
        source_row(args.zone, args.act)
    except ValueError as error:
        parser.error(str(error))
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
