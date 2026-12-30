# zones/flying-battery/objects/registry.py
# bind the lock-on object pointer sets and allocate children beside their placements

from engine.core.blocks import V, call, floor, list_, named, repeat, when
from engine.core.tables import read_table
from engine.objects.kinds import engine_kinds
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects
from zones.flying_battery.bosses import encounters
from zones.flying_battery.manifest import manifest
from zones.flying_battery.objects import cages, emitters, machinery, threats
from zones.flying_battery.transition import HIDDEN, SIGN
from zones.flying_battery.world.world import tile_layer

KINDS = {
    0: 'ring', 1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 15: 'bridge', 38: 'auto-spin',
    40: 'invisible-block', 42: 'cork', 47: 'still-sprite', 51: 'button', 52: 'checkpoint',
    61: 'retracting-spring', 106: 'hurt-h', 107: 'hurt-v', 111: 'cage', 112: 'cage-ride',
    113: 'floating', 114: 'chain', 115: 'magnet', 116: 'magnetic-platform', 117: 'snake',
    118: 'pipe', 119: 'rotor', 120: 'launcher', 121: 'disappearing', 122: 'screw-door', 123: 'pole',
    124: 'propeller', 125: 'piston', 126: 'blocks', 127: 'missile', 128: 'monitor', 133: 'special-ring',
    138: 'exit-hall', 168: 'blaster', 169: 'squeek', 170: 'gapsule', 171: 'laser',
    206: 'exit-door', 207: 'prison', 208: 'plunger', 224: 'wall-missile', 225: 'mine',
    226: 'elevator', 227: 'trap', 228: 'flame', 229: 'crane', 255: 'pendulum',
}
# cage and pole routines rotate the player inside scenery made of level tiles
INVISIBLE = ['cage', 'cage-ride', 'pole', 'auto-spin', 'deck']
SOLIDS = {
    'rotor': (12, 12), 'missile-barrier': (32, 8), 'flame': (16, 8),
    'pipe': (24, 16), 'blocks': (16, 16), 'screw-door': (8, 32), 'piston': (32, 32),
    'cork': (16, 16), 'prison': (32, 24), 'hatch': (16, 6), 'plunger': (16, 6),
    'retracting-spring': (16, 8), 'pillar': (32, 128), 'barrier': (8, 96),
    'gapsule': (24, 32), 'boss-button': (16, 8),
}
TOPS = {
    'bridge': (56, 16), 'launcher': (16, 3), 'disappearing': (16, 17), 'button': (16, 6),
    'trap': (19, 9), 'capsule': (32, 36), 'deck': (0x260, 17),
}
# machinery resolves all faces of these boxes in place of the engine's generic centered solid
OFFSET_SOLIDS = {'floating': (32, 12), 'magnetic-platform': (24, 8), 'elevator': (48, 16)}
SNAKE_SOLID = {'snake': (12, 12)}
BOXES = {**TOPS, **SOLIDS, **OFFSET_SOLIDS, **SNAKE_SOLID}
ALIASES = {
    'retracting-spring': 'spring', 'weight': 'gapsule', 'arm': 'gapsule', 'shell': 'gapsule',
    'barrier': 'laser', 'beam': 'laser', 'magnet-chain': 'magnetic-platform', 'wall-missile': 'missile',
    'plunger': 'prison', 'capsule': 'prison', 'hatch': 'prison', 'cargo': 'ring', 'mouse': 'squeek',
    'rocket': 'missile', 'missile-barrier': 'missile', 'jet': 'flame', 'nozzle': 'flame',
    'boss-button': 'prison', 'cable': 'crane', 'pendulum-link': 'pendulum',
    'swing-link': 'swing', 'claw': 'crane', 'pendulum-ball': 'pendulum',
}


def _kind(o, act, state):
    if o['id'] == 8 and o['subtype'] == 3:
        return 'push-spikes'
    return KINDS[o['id']]


def _init(row, placement, act, **context):
    kind, sub = row['kind'], row['subtype']
    if kind == 'push-spikes':
        engine_kinds['spikes']['init'](row, {**placement, 'subtype': 0}, act)
        row['kind'] = 'spikes'
    if kind in BOXES:
        row['width'], row['top'] = BOXES[kind]
    if kind == 'pole' or (kind == 'cage' and sub >= 128):
        row['contactHeight'] = (sub & 127) * 8
    if kind in ('screw-door', 'button'):
        row.update(range=1 << (sub & 15))
    if kind == 'button':
        # Obj_Button lowers the anchor four pixels and clears layout flips (act 2 #300)
        row.update(y=row['y'] - 4, flip=1, flip_y=1)
    if kind == 'blaster' and row.get('flip_y') == -1:
        # Obj_Blaster clears flip_y and flags magnetic ceiling lift in $3C
        row.update(flip_y=1, range=1)
    if kind in ('mine', 'cork'):
        # the maps hold 32 and 28 mines. each act starts with a fresh mask
        row.update(range=1 << (sum(r['kind'] == kind for r in context['rows']) % 32))
    if kind == 'rotor':
        row.update(range=92 if sub == 0 else 68, frame=int(sub == 12))
    if kind == 'chain':
        row.update(visible=int(sub < 128))
    if placement['id'] == 128:
        row.update(range=2, active=0, visible=0)
    if kind == 'pipe':
        row.update(frame=sub, width=16 if sub == 1 else 24, top=8 if sub == 1 else 16)
    if kind == 'screw-door' and sub >= 32:
        row.update(width=32 if sub < 64 else 64, top=8, frame=4 if sub < 64 else 8)
    if kind == 'blocks':
        row.update(frame=sub >> 4, width=32 if sub >> 4 else 16)
    _initial_pose(row, kind, sub)


def _initial_pose(row, kind, sub):
    if kind == 'wall-missile':
        row.update(frame=4)
    if kind == 'flame':
        row.update(frame=3 if sub >= 128 else 1)
    if kind == 'crane':
        row.update(frame=10)
    if kind == 'pendulum':
        row.update(frame=sub >> 7, state=-128 + (sub >> 7) * 64)
    if kind == 'plunger':
        row.update(frame=5)
    if kind == 'trap':
        row.update(frame=2)
    if kind == 'magnet':
        row.update(frame={128: 1, 129: 5}.get(sub, 0))
    if kind == 'squeek' and sub == 2:
        row.update(flip_y=-1)
    if kind == 'exit-hall':
        row.update(frame=int(sub == 4))


HIDDEN_CHILDREN = ('mouse', 'cargo', 'beam', 'jet', 'rocket', 'claw', 'cable', 'arm', 'weight')


def _children(row, placement, act, *, rows):
    parent, kind = len(rows), row['kind']

    def child(name, number, dx=0, dy=0, frame=0):
        width, top = BOXES.get(name, (8, 8))
        rows.append({**row, 'kind': name, 'parent': parent, 'source': -7, 'range': number,
                     'x': row['x'] + dx, 'y': row['y'] + dy, 'frame': frame, 'enemy': int(name == 'mouse'),
                     'width': width, 'top': top, 'visible': int(name not in HIDDEN_CHILDREN)})

    _platform_children(kind, row['subtype'], child)
    _emitter_children(kind, row['subtype'], child)
    _encounter_children(kind, row['subtype'], child)


def _platform_children(kind, sub, child):
    if kind == 'snake':
        for i in range(1, 4):
            child('snake', i)
    if kind == 'elevator':
        for i in range(1, (sub + 11) // 12):
            child('elevator', i)
    if kind == 'rotor':
        for radius in ((68, 44, -44, -68, -92) if sub == 0 else (44,)):
            child('rotor', radius)
    if kind == 'magnetic-platform':
        for i in range(1, 9):
            child('magnet-chain', i, dy=-12, frame=1)
    if kind == 'crane':
        child('cable', 0, frame=1)
        child('claw', 1, frame=11)
    if kind == 'pendulum':
        for i in range(5):
            child('pendulum-link', 20 + i * 17, frame=2)
        child('pendulum-ball', 112, frame=3)


def _emitter_children(kind, sub, child):
    if kind == 'missile':
        for i in range((sub & 3) + 1):
            child('rocket', i, frame=2)
        if sub & 128:
            child('missile-barrier', 0, 48, 48, 6)
    if kind == 'flame':
        child('nozzle', 0, frame=17)
        for side in ((1,) if sub & 64 else (-1, 1)):
            child('nozzle', side, frame=0 if side > 0 else 16)
            for i in range(4):
                child('jet', side * (i + 1), dy=4, frame=12)


def _encounter_children(kind, sub, child):
    if kind == 'prison':
        child('hatch', 0, dy=36, frame=5)
        if sub == 1:
            for i in range(6):
                child('cargo', i)
        if sub == 2:
            for i in range(4):
                child('mouse', i)
    if kind == 'gapsule':
        for i, (x, y) in enumerate(((-16, 8), (16, 8), (0, 8), (0, 8)), 1):
            child('shell', i, x, y, 8 if i == 4 else i)
        child('boss-button', 0, dy=36, frame=5)
        for side in (-1, 1):
            # the fixed mounts wait on the shell until loc_6F1FA creates the chains
            child('shell', side, 40 * side, 26, 5)
            for i in range(2, 6):
                child('arm', side * i, 40 * side, 26, 6)
            child('weight', side, 100 * side, 86, 7)
    if kind == 'laser':
        for side in (-1, 1):
            child('barrier', side, side * 176, dy=-96, frame=4)
        child('beam', 0, frame=5)


def _home(c):
    is_row = c['rowIs']
    return [
        when(is_row('monitor') & get('range').eq(2), [put('active', 0), put('visible', 0)]),
        when(is_row(*HIDDEN_CHILDREN), [put('visible', 0)]),
        when(is_row('bridge', 'disappearing', 'hatch', 'flame', 'missile-barrier', 'boss-button'), [put('visible', 1)]),
        when(is_row('missile-barrier'), [put('is_platform', 1), put('is_solid', 1)]),
        when(is_row('chain'), [put('visible', (get('subtype') < 128) * 1)]),
        when(is_row('blaster', 'button'), [put('flip_y', 1)]),
        when(is_row('button'), [put('flip', 1)]),
        when(is_row('squeek') & get('subtype').eq(4), [put('flip_y', 1)]),
    ]


# reinitialize moving parts without reviving collected items or reopening prison payloads
RESET_MOTION = (
    'mine', 'cork', 'gapsule', 'laser', 'deck', 'pillar', 'swing', 'capsule', 'exit-door', 'bridge', 'chain',
    'button', 'screw-door', 'magnet', 'magnetic-platform', 'magnet-chain', 'launcher', 'snake', 'rotor', 'floating',
    'blocks', 'piston', 'trap', 'elevator', 'disappearing', 'retracting-spring', 'crane', 'claw', 'cable', 'pendulum',
    'pendulum-link', 'pendulum-ball', 'missile', 'missile-barrier', 'rocket', 'flame', 'jet', 'nozzle', 'boss-button',
    'arm', 'weight', 'shell', 'beam', 'barrier', 'projectile', 'spikes', 'auto-spin', 'wall-missile',
)


def _tables(c, catalog):
    tables = [
        named('fbz_missile_tick'),
        c['kindList']('fbz_reset_motion', RESET_MOTION),
        *(list_(name, values) for name, values in machinery.OSCILLATORS.items()),
    ]
    if c['has'](1):
        tables.append(list_('fbz_missile_drift', emitters.missile_drift()))
        tables.extend(list_('fbz_snake_' + key, values) for key, values in catalog['snakePaths'].items())
    if c['has'](2):
        tables.append(list_('fbz_elevator_height', read_table(
            'zones/flying-battery/assets/tables/objects-machinery.json', 'elevator', list, 60)))
    return tables


def _respawn(c):
    is_row = c['rowIs']
    return [
        SIGN['objects']['respawnTail'](c), HIDDEN['reset'](c),
        # respawns skip the initial objects_motion pass, so the next pass is already tick one
        V.fbz_missile_tick.set(1),
        V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(c['inKinds']('fbz_reset_motion', get('kind_id')), [call('s3k_object_home')]),
            when(is_row('mine'), [put('active', 1 - floor(V.fbz_mines / get('range')) % 2)]),
            when(is_row('cork'), [put('active', 1 - floor(V.fbz_cork / get('range')) % 2)]),
            when(is_row('button'), [put('frame', floor(V.fbz_switches / get('range')) % 2)]),
            when(is_row('screw-door'), [put('state', 128 * (floor(V.fbz_switches / get('range')) % 2))]),
            V.obj_i.change(1),
        ]),
    ]


def _motion(c, common):
    return [
        common['spring']['motion'](c), common['checkpoint']['motion'](c),
        *machinery.motion(c), *cages.motion(c), *emitters.motion(c), *threats.motion(c), *encounters.motion(c),
    ]


def _descriptor(catalog):
    sign = SIGN['objects']
    return {
        **sign, 'kinds': KINDS, 'kindOf': _kind,
        'initRow': _init, 'childRows': _children, 'tailRows': encounters.tail,
        'machinery': cages.carrier,
        'invisible': INVISIBLE, 'solidKinds': list(SOLIDS), 'platformKinds': [*TOPS, *OFFSET_SOLIDS, *SNAKE_SOLID],
        'platformTopContact': machinery.top_contact,
        'proceduresAfterContacts': machinery.platform_procedures,
        'enemies': ['blaster', 'squeek'], 'targetKinds': ['swing', 'cork'],
        'reach': machinery.reach, 'birdTargets': encounters.bird_targets,
        'targetExclusions': lambda c: [get('visible').eq(1)], 'recheckTargetExclusions': True,
        'retained': lambda row, rows: row['kind'] in ('prison', 'cargo', 'mouse', 'hatch', 'cork', 'mine',
                                                     'pendulum', 'missile', 'missile-barrier')
        or (row['kind'] == 'monitor' and row['range'] == 2),
        'homeResets': _home, 'machineryMotion': _motion,
        'projectileHead': threats.projectile_motion,
        'projectileSfx': lambda c: ~c['is']('blaster', 'wall-missile'),
        'machineryContact': lambda c: [*machinery.contact(c), *emitters.contact(c),
                                       *threats.contact(c), *encounters.contact(c)],
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')],
        'enemyContact': threats.enemies,
        'rowEach': lambda c: [*encounters.position(c), *machinery.elevators(c), *machinery.snakes(c),
                              *machinery.auto_spins_loaded(c), *threats.launcher_away(c)],
        'positions': encounters.POSITIONS,
        'declarationsAfterSprings': lambda c: _tables(c, catalog),
        # Level_frame_counter advances through death and never inherits the machinery's checkpoint clock
        'resetTail': lambda c: [V.fbz_missile_tick.set(0)],
        'afterWindow': lambda c: [V.fbz_missile_tick.change(1)],
        'respawnTail': _respawn,
        'animals': [{'type': 6, 'art': 'animal-squirrel'}, {'type': 5, 'art': 'animal-blue-flicky'}],
        'draw': {'drawAlias': ALIASES, 'defaultShot': 'blaster', 'effectArt': ['signpost', 'signpost-stub'],
                 'stateKinds': lambda has, acts: {1: 'missile', 10: 'signpost', 11: 'signpost-stub'} if has(1) else {}},
    }


def create_fbz_objects(*, view, acts, catalog, decoded, pin):
    placements = {act: decoded[f'act{act}']['placements'] for act in acts}
    return create_objects(
        zone={**_descriptor(catalog), **tile_layer(acts)}, manifest=manifest, view=view, acts=acts, placements=placements,
        assets=[entry for entry in catalog['objects'] if entry.get('kind') != 'ending'],
        act2_assets=catalog['act2']['objects'], pin=pin,
        oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
