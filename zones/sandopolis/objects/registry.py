# zones/sandopolis/objects/registry.py
# resolve the lock-on placement table and allocate each assembly beside its controller

from engine.core.blocks import V, call, repeat, when
from engine.objects.rows import get, put
from engine.objects.runtime import bird_defeat, create_objects
from zones.sandopolis.bosses import encounters, repair
from zones.sandopolis.events.transition import HIDDEN, SIGN
from zones.sandopolis.manifest import manifest
from zones.sandopolis.objects import machinery, threats, traversal

KINDS = {
    0: 'ring', 1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 13: 'wall', 14: 'ramp', 15: 'bridge',
    38: 'auto-spin', 40: 'invisible-block', 47: 'still-sprite', 48: 'stream', 52: 'checkpoint', 56: 'quicksand',
    57: 'sand-block', 58: 'sand-path', 59: 'drop', 62: 'rock', 63: 'vine', 64: 'sand-wall', 65: 'light',
    66: 'pillar', 67: 'swing', 68: 'sand-rock', 69: 'switch', 70: 'door', 71: 'cork', 72: 'wire', 73: 'ledge',
    107: 'hurt-v', 128: 'monitor', 133: 'special-ring', 139: 'sprite-mask', 148: 'skorp', 149: 'sandworm',
    150: 'rockn', 152: 'egg-golem', 171: 'capsule-art', 172: 'capsule',
}
EXCLUSIONS = {
    139: 'Obj_SpriteMask hides hardware sprites beyond the boss wall. Scratch clips the stage at draw time.',
    171: 'set_SOZ_capsule_Hyudoro_cg swaps capsule and ghost patterns in VRAM. Both sheets stay resident.',
}
SOLIDS = {
    'wall': (16, 32), 'rock': (16, 12), 'sand-wall': (12, 52), 'pillar': (32, 64), 'sand-rock': (24, 16),
    'switch': (12, 16), 'door': (12, 64), 'ledge': (16, 24), 'capsule': (32, 32),
    'step': (32, 8), **encounters.GOLEM_SOLIDS,
}
TOPS = {
    'bridge': (32, 16), 'sand-block': (24, 12), 'swing': (32, 16), 'vine': (48, 0), 'button': (16, 8),
    'limb': (36, 16), 'exit-capsule': (32, 32), 'exit-button': (16, 8), 'shell': (24, 16),
    'armor-strip': (75, 8),
}
BOXES = {**SOLIDS, **TOPS}
ALIASES = {
    'light-base': 'light', 'vine-link': 'vine', 'swing-link': 'swing', 'hub': 'swing', 'housing': 'switch',
    'cable': 'wire', 'handle': 'wire', 'sand-pour': 'cork', 'step': 'ledge', 'tail': 'skorp',
    'segment': 'sandworm', 'spray': 'sandworm', 'ripple': 'sandworm', 'shell': 'sand-rock',
    'eyes': 'rockn', 'button': 'capsule', 'burst': 'ghost',
    'limb': 'egg-golem', 'beam': 'egg-golem', 'exit-button': 'capsule', 'exit-capsule': 'capsule',
}
POOL_ACT = {'guardian': 1, 'pyramid-door': 1, 'guardian-dust': 1, 'ghost': 2}


def _kind(o, act, state):
    if o['id'] in EXCLUSIONS:
        return None
    if o['id'] == 73 and o['subtype']:
        return 'step'
    return KINDS[o['id']]


def _box(row, kind, sub):
    row['width'], row['top'] = BOXES[kind]
    if kind == 'wall':
        row.update(frame=sub, top=48 if sub else 32)
    if kind in ('door', 'switch', 'step'):
        row['frame'] = int(kind != 'door' or sub > 15)
    if kind == 'door' and sub > 15:
        row.update(width=64, top=12)
    if kind == 'pillar':
        mode = sub & 15
        row.update(frame=sub >> 4, top=80 if sub & 0x30 else 64, range=32 << ((mode - 1) % 3) if mode else 0)
    if kind == 'swing':
        row.update(range=(sub & 15) * 16)
    if kind == 'sand-block':
        row.update(range=sub * 8)


def _init(row, placement, act, **context):
    kind, sub = row['kind'], row['subtype']
    if kind in BOXES:
        _box(row, kind, sub)
    if placement['id'] == 128:
        row.update(range=2, active=0, visible=0)
    if kind == 'sand-path':
        row.update(range=32 << (sub & 3))
    if kind == 'quicksand':
        mode, size = sub >> 6, (sub & 63) * 8
        row.update(state=mode, range=size, width=(16, size, 32, size)[mode], top=(size, 16, size, 32)[mode])
        if mode == 3:
            row['y'] += 19
    if kind == 'cork':
        row.update(range=1 << sum(r['kind'] == kind for r in context['rows']))
    if kind == 'switch' and sub & 128:
        row['range'] = next(i for i, other in enumerate(context['rows'], 1)
                            if other['kind'] == 'rock' and other['subtype'] & 128)
    if kind == 'wire':
        row.update(frame=32, width=0, top=sub & 15)
    if kind == 'vine':
        row.update(visible=0, range=96)
    if kind == 'stream':
        row.update(frame=14 + (sub - 4) * 4)
    if kind == 'drop':
        row.update(range=sub * 16)
    if kind == 'egg-golem':
        row.update(frame=6, visible=0)
    if kind in ('rockn', 'sandworm'):
        row.update(visible=0)


def _assembly(child, row):
    kind, sub = row['kind'], row['subtype']
    if kind == 'swing':
        child('hub', 0, frame=2)
        for i in range(16, row['range'], 16):
            child('swing-link', i, frame=1)
    if kind == 'vine':
        for i in range(8):
            offset = -40 + (i * 0xB504F >> 16)
            child('vine-link', i, dx=offset, dy=offset * row['flip'], visible=1)
    if kind == 'wire':
        for i in range(1, 17):
            child('cable', i, dy=(14 - i) * 16, visible=int(i >= 14))
        child('handle', 16, dy=-48, frame=33)
    if kind == 'sand-block':
        for i in range(1, (row['range'] * 2 + 63) // 64):
            child('sand-block', row['range'], state=i)
    if kind == 'switch':
        child('housing', 0, dx=16 * row['flip'])
    if kind == 'light':
        child('light-base', 0, frame=6)
    if kind == 'cork':
        for depth in range((sub & 127) * 16, 0, -256):
            child('sand-pour', depth, dy=144 - depth, frame=2)


def _children(row, placement, act, *, rows):
    parent, kind = len(rows), row['kind']

    def child(name, number, dx=0, dy=0, frame=0, **fields):
        width, top = BOXES.get(name, (8, 8))
        rows.append({**row, 'kind': name, 'source': -7, 'parent': parent, 'range': number, 'frame': frame,
                     'x': row['x'] + dx, 'y': row['y'] + dy, 'width': width, 'top': top, 'enemy': 0, **fields})

    _assembly(child, row)
    if kind == 'skorp':
        for i in range(1, 7):
            child('tail', i, frame=4 if i == 6 else 3)
    if kind == 'sandworm':
        # createchild6_simple numbers children by twos, and loc_8ebac triples that delay & adds six
        for i in range(1, 6):
            child('segment', i * 6, frame=1)
        for i in range(8):
            child('ripple', i, frame=3)
        for i in (-1, 0, 1):
            child('spray', i, frame=5)
    if kind == 'rockn':
        child('shell', 0, dy=8, visible=1)
        child('eyes', 0, frame=4)
    if kind == 'capsule':
        child('button', 0, dy=36, frame=5)
        for i in (-3, -2, -1, 1, 2, 3):
            child('burst', i, dx=8 * i, visible=0)
    if kind == 'egg-golem':
        child('ship', 0, dy=20, frame=10)
        child('golem-body', 0)
        for name in encounters.GOLEM_SOLIDS:
            child(name, 0)
        for i in range(6):
            child('limb', i, frame=i)
        for i in range(1, 17):
            child('beam', i, frame=7)
        child('exit-capsule', 0, x=0x5360, y=-0x720)
        child('exit-button', 0, x=0x5360, y=-0x6FC, frame=5, parent=len(rows))
        repair.children(child)


def _pools(c):
    entries = [('guardian', 0, 0), ('pyramid-door', 0, 1)]
    entries += [('guardian-dust', i, 0) for i in (-3, -2, -1, 1, 2, 3)]
    entries += [('ghost', i, 0) for i in range(3)]
    return [{'kind': name, 'x': 0, 'y': 0, 'source': -8, 'range': part, 'frame': frame, 'active': 0, 'visible': 0}
            for name, part, frame in entries if c['has'](POOL_ACT[name])]


def _activate(c):
    return [put('active', 0 + V.s3k_act.eq(POOL_ACT[row['kind']]), i)
            for i, row in enumerate(c['rows'], 1) if row['kind'] in POOL_ACT]


def _home(c):
    row = c['rowIs']
    return [
        when(row('monitor') & get('range').eq(2), [put('active', 0), put('visible', 0)]),
        when(row('wall', 'bridge', 'sand-rock', 'sand-wall', 'cork'), [put('visible', 1)]),
        when(row('bridge'), [put('is_platform', 1)]),
        when(row('sand-rock', 'sand-wall'), [put('is_solid', 1), put('is_platform', 1)]),
        when(row(*encounters.GOLEM_SOLIDS, 'armor-strip'), [put('is_solid', 0), put('is_platform', 0)]),
        when(row('wire'), [
            put('vy', 48), put('top', get('subtype') % 16), put('width', 0),
            put('contact_face', 0), put('contact_tick', 0), put('range', 0),
        ]),
        when(row('cable'), [put('visible', 0 + ~(get('range') < 14)), put('frame', 0)]),
        when(row('swing'), [put('vx', 16384), put('contact_face', 0), put('contact_tick', 64)]),
        when(row('vine'), [put('range', 96), put('contact_face', 0)]),
        when(row('sand-block'), [
            put('state', 0), put('is_platform', 0), put('visible', 0 + get('parent').eq(0)),
        ]),
        when(row('rockn', 'eyes', 'sandworm', 'segment', 'ripple', 'spray'), [put('visible', 0)]),
        when(row('shell'), threats.hide_shell()),
        when(row('door'), [put('state', machinery.GATE), machinery.door_offset()]),
        when(row('switch'), [machinery.switch_offset(), put('state', machinery.GATE)]),
        when(row(*POOL_ACT, 'egg-golem', 'golem-body', 'ship', 'limb', 'beam', 'exit-capsule', 'exit-button'),
             [put('visible', 0)]),
    ]


def _respawn(c):
    # restart a surviving badnik's whole group without reviving one already defeated
    live = c['rowIs']('skorp', 'sandworm', 'rockn') & get('active').eq(1)
    children = c['rowIs']('tail', 'shell', 'eyes') & get('active', get('parent')).eq(1)
    reset = c['rowIs'](*POOL_ACT, *encounters.GOLEM_SOLIDS, 'armor-strip', 'sand-path', 'wall', 'bridge', 'sand-rock',
                       'sand-wall', 'switch', 'door', 'rock', 'pillar', 'swing', 'sand-block', 'vine', 'quicksand',
                       'light', 'wire', 'cable', 'handle', 'cork', 'capsule', 'button', 'burst', 'sand-pour',
                       'segment', 'ripple', 'spray',
                       'egg-golem', 'ship', 'golem-body', 'limb', 'beam', 'exit-capsule', 'exit-button')
    return [
        SIGN['objects']['respawnTail'](c), HIDDEN['reset'](c),
        V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(reset | live | children, [call('s3k_object_home')]), V.obj_i.change(1),
        ]), _activate(c), *repair.reset(),
    ]


def _reach(row):
    extra = {'rock': 512, 'door': 128, 'swing': 128, 'sand-block': 192, 'pillar': 128,
             'skorp': 128, 'sandworm': 232, 'rockn': 240, 'egg-golem': 1024, 'wire': 1024}.get(row['kind'])
    if extra:
        return [row['x'] - extra - row['width'], row['x'] + extra + row['width']]
    return None


def _motion(c, common):
    return [common['spring']['motion'](c), common['checkpoint']['motion'](c),
            *traversal.motion(c), *machinery.motion(c), *threats.motion(c)]


def _contacts(c):
    return [*traversal.contact(c), *machinery.contact(c), *threats.contact(c), *encounters.contact(c)]


def _targets(c):
    # aim at the breakable face above the lower damage box. its drawing stays on the parent row
    armor = c['is']('golem-armor') & V.obj_boss_phase.eq(2) & get('is_solid').eq(1)
    return [get('visible').eq(1) | armor, ~c['is']('sand-rock') | get('is_solid').eq(1)]


def _birds(c):
    # a bird can strike after the children moved. retire both before drawing the defeat frame
    return {
        **encounters.birds(c),
        'rockn': {
            'vulnerable': get('enemy').eq(1) & get('visible').eq(1) & get('is_target').eq(1),
            'hit': [*bird_defeat(), *threats.retire_rockn_children()],
        },
    }


def _declarations(c):
    return [*machinery.declarations(c), *repair.declarations()]


def _reset(c):
    return [_activate(c), *repair.reset()]


def _machinery(c):
    part = traversal.machinery(c)
    return {'declarations': part['declarations'], 'procedures': [*part['procedures'], *repair.procedures(c)]}


def descriptor():
    return {
        **SIGN['objects'], 'kinds': KINDS, 'kindOf': _kind, 'initRow': _init, 'childRows': _children,
        'nonGameplay': lambda o, act: EXCLUSIONS.get(o['id']), 'reach': _reach,
        'invisible': ['ramp', 'auto-spin', 'quicksand', 'drop', 'vine', 'sand-path', *encounters.GOLEM_SOLIDS,
                      'armor-strip'],
        'platformKinds': list(TOPS), 'solidKinds': list(SOLIDS),
        'enemies': ['skorp', 'sandworm', 'rockn'], 'targetKinds': ['guardian', 'golem-armor', 'ship', 'cork', 'sand-rock'],
        'targetExclusions': _targets, 'recheckTargetExclusions': True,
        'retained': lambda row, rows: row['kind'] in ('cork', 'rock', 'door', 'switch', 'capsule')
        or (row['kind'] == 'monitor' and row['range'] == 2),
        'declarationsAfterSprings': _declarations, 'homeResets': _home, 'pools': _pools,
        'resetTail': _reset, 'respawnTail': _respawn, 'machinery': _machinery,
        'poses': traversal.poses, 'afterContactsP2': traversal.poses_p2,
        'ringRelease': lambda c: traversal.release(), 'birdTargets': _birds,
        'machineryMotion': _motion, 'machineryContact': _contacts,
        'platformSideContact': machinery.side_contact, 'platformBottomContact': machinery.bottom_contact,
        'platformLanding': machinery.landing, 'platformTopContact': repair.platform_contact,
        'positions': {**encounters.GOLEM_POSITIONS, 'armor-strip': repair.position},
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')], 'enemyContact': threats.enemies,
        'rowEach': lambda c: [machinery.path_sides(c), *encounters.position(c),
                              c['onKind']('armor-strip', repair.enable()), *threats.position(c), *traversal.wire(c)],
        'animals': [{'type': 0, 'art': 'animal-rabbit'}, {'type': 1, 'art': 'animal-chicken'}],
        'draw': {'drawAlias': ALIASES, 'effectArt': ['signpost', 'signpost-stub'],
                 'poolMaps': {kind: [act] for kind, act in POOL_ACT.items()},
                 'stateKinds': lambda has, acts: {0: 'skorp', **({10: 'signpost', 11: 'signpost-stub'} if has(1) else {})}},
    }


def create_soz_objects(*, view, acts, catalog, decoded, pin):
    return create_objects(zone=descriptor(), manifest=manifest, view=view, acts=acts,
                          placements={act: decoded[f'act{act}']['placements'] for act in acts},
                          assets=catalog['objects'], act2_assets=catalog['act2']['objects'], pin=pin,
                          oneup=(catalog.get('polish') or {}).get('oneUp'))
