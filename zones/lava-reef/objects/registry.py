# zones/lava-reef/objects/registry.py
# bind the lock-on placements and allocate moving parts next to their owning object

from engine.core.blocks import V, call, list_, when
from engine.objects.end_sign import end_sign, hidden_monitors
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects
from zones.lava_reef.bosses import encounters
from zones.lava_reef.manifest import manifest
from zones.lava_reef.objects import hazards, machinery, rides
from zones.lava_reef.world.world import TARGETS

KINDS = {
    0: 'ring', 1: 'monitor', 2: 'path', 5: 'rock', 7: 'spring', 8: 'spikes', 13: 'wall', 14: 'ramp',
    15: 'bridge', 21: 'corkscrew', 22: 'ride', 23: 'sink', 24: 'stalactite', 25: 'door', 26: 'gate',
    27: 'launcher', 28: 'switch', 29: 'trigger', 30: 'elevator', 31: 'waterfall', 32: 'pendulum',
    33: 'press', 34: 'ball', 36: 'tunnel', 37: 'chain', 40: 'invisible-block', 41: 'burner',
    43: 'orbit-x', 44: 'orbit-y', 45: 'block', 47: 'still-sprite', 48: 'scenery', 49: 'crust',
    50: 'turbine', 51: 'button', 52: 'checkpoint', 55: 'cannon', 107: 'hurt-v', 108: 'plank',
    110: 'lava', 128: 'monitor', 133: 'special-ring', 153: 'fireworm', 154: 'iwamodoki',
    155: 'toxomister', 156: 'crusher', 157: 'hand', 158: 'missile', 173: 'raft', 174: 'boulder', 179: 'exit',
}
ALTERNATES = {5: 'crystal', 25: 'cold-door', 28: 'cold-switch', 32: 'cold-pendulum', 51: 'cold-button'}
SOLIDS = {
    'rock': (16, 16), 'crystal': (16, 32), 'wall': (16, 32), 'door': (16, 40), 'cold-door': (16, 32),
    'gate': (48, 64), 'elevator': (32, 8), 'block': (32, 32), 'press': (64, 32), 'iwamodoki': (12, 12),
    'switch': (6, 15), 'cold-switch': (6, 15), 'stalactite': (8, 16), 'sink': (16, 16), 'chain': (24, 24),
    'burner': (24, 16), 'cannon': (16, 4), 'hand': (40, 4), 'capsule': (32, 24), 'capsule-button': (16, 5),
}
TOPS = {
    'plank': (8, 8), 'bridge': (32, 24), 'escape-bridge': (32, 24),
    'crust': (64, 28), 'button': (16, 5), 'cold-button': (16, 5), 'raft': (24, 16),
    'ferry': (24, 16), 'crusher-bridge': (64, 28), 'magma': (640, 128),
    'current': (384, 16),
}
BOXES = {**SOLIDS, **TOPS}
FIRST_FRAME = {'cold-door': 1, 'cold-switch': 2, 'cold-pendulum': 2, 'crystal': 11, 'crust': 8,
               'hand': 1, 'burner': 6, 'launcher': 2, 'cannon': 3}
HIDDEN = hidden_monitors(rows=lambda c: [n for n, r in enumerate(c['rows'], 1)
                                         if r['kind'] == 'monitor' and r.get('range') == 2])
SIGN = end_sign(prefix='lrz', sign_x=lambda c: 0x2CA0, shift=(manifest['actShift']['x'], 0),
                falling=HIDDEN['falling'], landed=HIDDEN['landed'])


def _kind(o, act, state):
    if o['id'] == 139 and o['label'] == 'Obj_SpriteMask':
        return None
    if act == 3 and o['id'] == 15:
        return 'escape-bridge'
    return ALTERNATES[o['id']] if act == 2 and o['id'] in ALTERNATES else KINDS[o['id']]


def _init(row, placement, act, paths):
    kind, sub = row['kind'], row['subtype']
    if kind in BOXES:
        row['width'], row['top'] = BOXES[kind]
    if kind in FIRST_FRAME:
        row['frame'] = FIRST_FRAME[kind]
    if placement['id'] in (25, 28, 29, 51):
        row['range'] = 1 << (sub & 15)
    if placement['id'] == 128:
        row.update(range=2, active=0, visible=0)
    if kind == 'lava':
        row.update(width=(sub // 16 + 1) * 8, top=(sub % 16 + 1) * 8)
    if kind == 'burner' and sub & 128:
        row.update(frame=7, width=16, flip_y=row['flip'])
    if kind == 'waterfall':
        row['visible'] = 0
    if kind == 'tunnel':
        row['range'] = paths['ends' if sub & 128 else 'starts'][(sub & 31) - 21]
    if kind == 'plank':
        row['x'] -= (sub - 1) * 8
    if kind == 'rock':
        row.update(frame=4 + (sub >> 4), top=40 if sub < 80 else 16, width=16 if sub < 80 else 40)
    if kind == 'block':
        row['frame'] = sub >> 4
    if kind == 'scenery':
        row['frame'] = 9 if act == 1 else 11
    _encounter_row(row, kind, sub)


def _encounter_row(row, kind, sub):
    if kind == 'raft' and sub == 4:
        row.update(width=32, top=24, frame=4)
    if kind == 'crusher':
        row['range'] = 1 if sub else -1
    if kind in ('hand', 'boulder', 'missile') or (kind == 'raft' and sub != 4):
        row.update(visible=0)
    if kind == 'missile':
        row.update(x=TARGETS[0], y=-0x340, range=0)


def _children(row, placement, act, *, rows):
    parent, kind, sub = len(rows), row['kind'], row['subtype']

    def add(name, index, dx=0, dy=0, frame=0):
        width, top = BOXES.get(name, (8, 8))
        x, y = row['x'] + dx, row['y'] + dy
        rows.append({**row, 'kind': name, 'source': -7, 'parent': parent, 'range': index, 'enemy': 0,
                     'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'width': width, 'top': top, 'frame': frame})

    if kind == 'plank':
        for i in range(1, sub):
            add('plank', i, dx=16 * i)
    if kind == 'chain':
        for i in range(1, 8 if sub == 130 else 4):
            add('chain', i)
    if kind in ('pendulum', 'cold-pendulum'):
        for i in range(1, sub + 1):
            add(kind + '-link', i, frame=1 if act == 1 else 3)
    if kind == 'waterfall':
        for i in range(1, 6):
            add('waterfall', i)
    if kind == 'iwamodoki':
        for i, (dx, dy, _, _) in enumerate(hazards.FRAGMENTS):
            add('fragment', i, dx, dy, 7 if i < 2 else 6)
            rows[-1]['active'] = 0
    if kind in ('launcher', 'trigger', 'cannon', 'burner', 'toxomister'):
        add({'launcher': 'fireball', 'trigger': 'bolt', 'cannon': 'spike-shot',
             'burner': 'flame', 'toxomister': 'gas'}[kind], 0, dy=8 if kind == 'cannon' else 0)
    if kind == 'fireworm':
        # each flame follows the body segment four rows before it
        for i in range(1, 9):
            add('segment', i, frame=i if i < 5 else 3)
    _encounter_parts(row, add, rows)


def _encounter_parts(row, add, rows):
    kind, sub = row['kind'], row['subtype']
    if kind == 'crusher':
        for i, dx in enumerate((-28, 28, -36, 36) * 2):
            add('drill', i, dx=dx, dy=-28 if i < 4 else 36, frame=1 if i < 4 else 2)
        for x in ((0x540,) if sub else (0xF00, 0xF80)):
            add('crusher-bridge', 0, dx=x - row['x'], dy=-68, frame=8)
    if kind == 'hand':
        for side in (-1, 1):
            add('gun', side, dx=side * 128, dy=216, frame=6)
            for i in range(1, 12):
                add('gun-link', i, dx=side * 128, dy=216, frame=8)
            for i in range(12, 15):
                add('shot', i, dx=side * 128, dy=216, frame=9)
    if kind == 'boulder':
        add('rival', 0, 0x3A38 - row['x'], -0xEC - row['y'], 0x56)
    if kind == 'missile':
        for i, x in enumerate(TARGETS[1:], 1):
            add('missile', i, dx=x - TARGETS[0])
        # loc_794be creates this bridge when the starting floor breaks
        add('escape-bridge', 0, 0x60 - row['x'], -0x4D0 - row['y'])
        rows[-1].update(subtype=0, flip=1, visible=0, top=16)
    if kind == 'raft' and sub == 0:
        add('raft', 1, dy=-192)
        add('current', 0, dx=0xAA0 - row['x'], dy=-0x622 - row['y'])
        rows[-1]['visible'] = 0
        for i in range(4):
            add('ferry', i, dy=-576)
        add('submarine', 0, 144, -576)
        for i in range(4):
            add('mine', i, 144, -576, 4)
        add('capsule', 0, 416, -576)
        rows[-1]['flip_y'] = -1
        add('capsule-button', 0, 416, -612, 5)
        rows[-1]['flip_y'] = -1


def _home(c):
    return [
        when(c['rowIs']('monitor') & get('range').eq(2), [put('active', 0), put('visible', 0)]),
        when(c['rowIs']('fragment', *hazards.SHOTS), [put('active', 0)]),
        when(c['rowIs']('stalactite', 'current', 'ferry'), [put('is_platform', 0)]),
        when(c['rowIs']('hand', 'capsule', 'capsule-button'), [put('is_platform', 0), put('is_solid', 0), put('visible', 0)]),
        when(c['rowIs']('submarine', 'ferry', 'mine', 'gas', 'waterfall', 'fireworm', 'segment'),
             [put('visible', 0)]),
        when(c['rowIs']('raft'), [
            put('visible', 1 * get('subtype').eq(4)),
            put('is_platform', 1 * get('subtype').eq(4)),
            put('is_solid', 1 * get('subtype').eq(4)),
        ]),
        when(c['rowIs']('bridge', 'escape-bridge', 'crust', 'stalactite', 'crusher', 'rock', 'wall', 'crystal'),
             [put('visible', 1)]),
        when(c['rowIs']('escape-bridge') & get('home_x').eq(0x60), [put('visible', 0), put('is_platform', 0)]),
    ]


def _reach(row):
    distance = {'missile': 1040, 'raft': 1300, 'hand': 240, 'plank': 240, 'boulder': 640,
                'trigger': 240, 'launcher': 480, 'crusher': 384, 'block': 192, 'fireworm': 300,
                'pendulum': 160, 'cold-pendulum': 160, 'ball': 400}.get(row['kind'])
    if distance:
        return [row['home_x'] - distance, row['home_x'] + distance]
    return None


def _motion(c, common):
    return [
        common['spring']['motion'](c), common['checkpoint']['motion'](c),
        c['onKind']('escape-bridge', [
            when(get('home_x').eq(0x60) & V.lrz_phase.eq(1) & V.lrz_ticks.eq(-480),
                 [put('visible', 1), put('is_platform', 1)]),
        ]),
        *machinery.motion(c), *hazards.motion(c), *encounters.motion(c),
    ]


def _contact(c):
    return [*machinery.contact(c), *rides.contact(c), *hazards.contact(c), *encounters.contact(c)]


def _transfer(c):
    return [
        *machinery.reset(c),
        put('active', 1 * V.s3k_act.eq(1), c['firstScatteredRing'] + 32) if c['has'](1) else [],
        when(V.s3k_act.eq(3) & (V.lrz_shield > 0), [V.obj_shield.set(V.lrz_shield), V.lrz_shield.set(0)]),
    ]


def _pools(c):
    rows = []
    if c['has'](1):
        rows.append({'kind': 'magma', 'x': 0x1E80, 'y': -0x988, 'width': 640, 'top': 128,
                     'active': 0, 'visible': 0, 'source': -8})
    if c['has'](1) or c['has'](2):
        rows.extend({'kind': 'worn-gas', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'flip': 1,
                     'frame': 2, 'source': -8} for _ in range(2))
        rows.extend({'kind': 'projectile', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -8}
                    for _ in range(25))
    return rows


def _turned(*, c, row, **kwargs):
    borrowed = c['rowIs']('projectile', index=row()) & get('state', row()).eq(hazards.SHOTS['flame'])
    return [(c['rowIs']('burner', 'flame', 'toxomister', 'capsule', 'capsule-button', index=row()) | borrowed)
            & get('flip_y', row()).eq(-1)]


def _descriptor(paths):
    sign = SIGN['objects']
    return {
        **sign, 'kinds': KINDS, 'kindOf': _kind,
        'nonGameplay': lambda o, act: ('Obj_SpriteMask masks later hardware sprites without collision.'
                                       if o['id'] == 139 else None),
        'initRow': lambda row, o, act, **kw: _init(row, o, act, paths),
        'childRows': _children, 'pools': _pools,
        'invisible': ['tunnel', 'corkscrew', 'ride', 'lava', 'ramp', 'exit', 'magma', 'current'],
        'solidKinds': list(SOLIDS), 'platformKinds': [*TOPS, 'lava'], 'enemies': hazards.ENEMIES,
        'targetKinds': ['hand', 'gun', 'trigger', 'rock', 'wall', 'crystal'],
        'retained': lambda row, rows: row['kind'] in ('rock', 'wall', 'crystal', 'crusher', 'crusher-bridge', 'gun', 'gate')
        or (row['kind'] == 'escape-bridge' and row['x'] == 0x60)
        or (row['kind'] == 'monitor' and row['range'] == 2),
        'reach': _reach, 'homeResets': _home, 'machinery': rides.machinery, 'resetTail': _transfer,
        'platformContactHead': lambda c: [*hazards.contact_head(c), *encounters.lava_contact_head(c)],
        'platformBottomContact': hazards.bottom_contact,
        'platformSideContact': machinery.side_contact,
        'platformTopContact': lambda c, normal, land: encounters.lava_landing(
            c, machinery.top_contact(c, normal, land), land),
        'declarationsAfterSprings': lambda c: [
            *rides.tables(paths), *hazards.tables(c), *([list_('lrz_shots', [])] if c['has'](1) else []),
        ],
        'rowEach': lambda c: [*encounters.cutscene(c), *encounters.always(c), *hazards.fragments(c)],
        'machineryMotion': _motion, 'machineryContact': _contact,
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')],
        'enemyContact': hazards.enemies, 'birdTargets': encounters.birds,
        'projectileTail': lambda c: [sign['projectileTail'](c), *hazards.borrowed_shots(c)],
        'afterWindow': lambda c: [*hazards.release_missing(c), *machinery.after_window(c)],
        'proceduresAfterContacts': hazards.procedures,
        'afterContacts': hazards.after_contacts, 'afterContactsP2': hazards.after_contacts,
        'respawnTail': lambda c: [sign['respawnTail'](c), HIDDEN['reset'](c), encounters.respawn(c),
                                  hazards.reset(c), machinery.respawn(c)],
        'animals': [{'type': 5, 'art': 'animal-blue-flicky'}, {'type': 1, 'art': 'animal-chicken'}],
        'draw': {
            'drawAlias': {'orbit-x': 'orbit', 'orbit-y': 'orbit', 'pendulum-link': 'pendulum',
                          'cold-pendulum-link': 'cold-pendulum', 'bolt': 'trigger', 'spike-shot': 'cannon',
                          'gas': 'toxomister', 'worn-gas': 'toxomister', 'fragment': 'iwamodoki',
                          'gun': 'hand', 'gun-link': 'hand', 'shot': 'hand', 'ferry': 'raft',
                          'mine': 'submarine', 'crusher-bridge': 'crust', 'drill': 'crusher',
                          'capsule-button': 'capsule'},
            'turned': _turned, 'poolMaps': {'worn-gas': [1, 2]}, 'effectArt': ['signpost', 'signpost-stub'],
            'stateKinds': lambda has, acts: {**hazards.shot_art(has),
                                             **({10: 'signpost', 11: 'signpost-stub'} if has(1) else {})},
        },
    }


def create_lrz_objects(*, view, acts, catalog, decoded, pin):
    return create_objects(
        zone=_descriptor(catalog['tunnels']), manifest=manifest, view=view, acts=acts,
        placements={act: decoded[f'act{act}']['placements'] for act in acts},
        assets=catalog['objects'], pin=pin, oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
