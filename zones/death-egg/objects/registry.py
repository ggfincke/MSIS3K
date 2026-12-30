# zones/death-egg/objects/registry.py
# bind the placement table and allocate linked parts with their source parents

from engine.core.blocks import L, V, call, list_, receive, repeat, when
from engine.objects.animals import animal_pass
from engine.objects.kinds import engine_kinds, zone_kinds
from engine.objects.rows import all_, get, put
from engine.objects.runtime import create_objects
from zones.death_egg.game import SIGN
from zones.death_egg.manifest import manifest
from zones.death_egg.objects import bosses, gravity, machinery, travel

KINDS = {
    0: 'ring', 1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 47: 'still-sprite',
    52: 'checkpoint', 60: 'door', 74: 'floating', 75: 'tilt', 76: 'carrier', 77: 'torpedo', 78: 'lift',
    79: 'stair', 80: 'belt', 82: 'lightning', 83: 'conveyor', 85: 'bridge', 86: 'curve', 87: 'tunnel',
    88: 'switch', 89: 'teleporter', 90: 'tube', 91: 'swap', 92: 'hub', 93: 'retractor', 94: 'hover',
    95: 'room', 96: 'bumper', 97: 'puzzle', 106: 'hurt-h', 107: 'hurt-v', 109: 'shock', 120: 'launcher',
    164: 'spikebonker', 165: 'chainspike', 166: 'red-eye', 167: 'gravity-boss',
}
INVISIBLE = ['belt', 'teleporter', 'tube', 'swap', 'hub', 'room', 'shock']
FLIP_Y_LABEL = 'flip-y'
FLIP_Y = ('spring', 'spikes', 'retractor', 'switch', 'mine', 'stair', 'lightning', 'conveyor', 'bridge',
          'tunnel', 'spikebonker', 'bonker', 'chainspike', 'spike-ball', 'still-sprite', 'monitor', 'door')
SOLID = {'floating': (32, 16), 'door': (16, 32), 'puzzle': (24, 48), 'switch': (16, 8),
         'conveyor': (64, 16), 'stair': (16, 16), 'tilt': (16, 16), 'bumper': (12, 32)}
# platform contact adds 8px to reach the half-widths in loc_47440, loc_4813c and loc_3b9ac
TOP = {'lift': (16, 9), 'retractor': (8, 9), 'launcher': (8, 3),
       'bridge': (64, 8), 'deck': (16, 16), 'rotor': (24, 12)}
BOXES = {**SOLID, **TOP, 'red-eye': (24, 24), 'gravity-boss': (0, 0), 'room': (640, 320)}
ALIASES = {
    'spikes': 'dez-spikes', 'spring': 'dez-spring',
    'satellite': 'hover', 'link': 'lift', 'lamp': 'puzzle', 'bonker': 'spikebonker',
    'spike-ball': 'chainspike', **bosses.ALIASES,
    **dict.fromkeys(gravity.PARTS, 'gravity-boss'),
}


def _init(row, placement, act, **context):
    kind, sub = row['kind'], row['subtype']
    if kind in BOXES:
        row['width'], row['top'] = BOXES[kind]
    if kind == 'shock':
        engine_kinds['hurt-h']['init'](row, placement)
    if kind == 'door':
        zone_kinds['door']['init'](row, placement)
    if kind == 'tube':
        radius = (sub & 63) * 8
        row.update(width=32 if sub >= 128 else radius, top=radius if sub >= 128 else 96 if sub & 64 else 32)
    if kind in ('bridge', 'curve'):
        row.update(range=128 << ((sub >> 2) & 3))
    if kind == 'tilt':
        row.update(range=-112)
    if kind == 'stair':
        row.update(range=3 if row['flip'] < 0 else 0)
    if kind == 'belt':
        row.update(width=sub * 8)
    if kind == 'bumper' and 0 < sub < 128:
        row.update(width=8, top=sub, visible=0)
    if kind == 'conveyor':
        row.update(frame=6 if sub else 1, **({'width': 128} if sub else {}))
    if kind == 'launcher':
        # Obj_FBZDEZPlayerLauncher switches to frame 1 in DEZ (Current_zone == $B)
        row.update(frame=1)
    if kind in ('red-eye', 'gravity-boss'):
        row.update(visible=0)
    if kind == 'tunnel':
        row.update(visible=0)


def _moving_parts(row, child, parent):
    kind = row['kind']
    if kind == 'tilt':
        row['state'] = parent
        for x in range(-80, 113, 32):
            child(kind, x)
    if kind == 'stair':
        # Obj_DEZStaircase flips render_flags.0 on (subtype & 7) >= 4 and on flip_y, after status.0 sets step order
        visual_flip = -row['flip'] if ((row['subtype'] & 7) >= 4) ^ (row['flip_y'] < 0) else row['flip']
        for i in range(1, 4):
            child(kind, row['range'] + row['flip'] * i, dx=32 * i, state=parent, flip=visual_flip)
        row.update(state=parent, flip=visual_flip)
    if kind == 'lift':
        # loc_4750a moves the 32px link to the main sprite and puts the outer link in its old slot
        for i in range(row['subtype'] % 16 + 1):
            child('link', i, frame=1 if i else 2)
    if kind == 'hover':
        child('satellite', 0, frame=2)
    if kind == 'puzzle':
        for i in range(6):
            child('lamp', i, dx=28 if i >= 3 else -28, subtype=1 << i, frame=1 + i // 3, visible=0)
    if kind == 'tunnel':
        for i in range(1, 7):
            child('halo', i, visible=0)


def _children(row, placement, act, *, rows):
    parent, kind = len(rows), row['kind']

    def child(name, n, *, dx=0, dy=0, frame=0, **extra):
        base = {**row, 'kind': name, 'source': -7, 'parent': parent, 'range': n, 'frame': frame, 'enemy': 0,
                'x': row['x'] + dx, 'y': row['y'] + dy}
        rows.append({**base, **extra})

    _moving_parts(row, child, parent)
    if kind == 'spikebonker':
        child('bonker', 1, frame=1)
    if kind == 'chainspike':
        for i in range(4):
            child('spike-ball', i, frame=2)
    if kind == 'red-eye':
        for i in range(8):
            child('orb', i, width=12, top=12, frame=21)
        child('beam', 0, width=12, top=56, frame=27)
        for i in range(2):
            child('rotor', i, width=24, top=12, frame=1)
            child('blade', i, width=24, top=4, frame=11)
    if kind == 'gravity-boss':
        gravity.children(child)


def _reach(row):
    x, kind = row['home_x'], row['kind']
    if kind == 'room':
        return [x, x + 1280]
    if kind == 'tunnel':
        return [x - 2304, x + 2304]
    if kind == 'conveyor' and not row['subtype']:
        # the second pad reaches the wall 832 pixels to the right of its start
        return [x - 640, x + 896]
    if kind in ('red-eye', 'gravity-boss', 'carrier', 'launcher', 'floating', 'tilt', 'lift', 'stair', 'chainspike'):
        return [x - 640, x + 640]
    return None


def _home(c):
    return [
        when(c['rowIs']('projectile'), [put('active', 0)]) if c['has'](2) else [],
        when(c['rowIs']('mine-spike'), [put('active', 0)]),
        when(c['rowIs'](*gravity.PARTS), [put('flip_y', 1)]),
        when(c['rowIs'](*gravity.PARTS, 'orb', 'beam', 'halo', 'red-eye', 'gravity-boss', 'lamp', 'rotor', 'blade'),
             [put('visible', 0)]),
        when(c['rowIs']('bonker', 'spike-ball', 'lightning', 'bridge', 'curve'), [put('visible', 1)]),
        when(c['rowIs']('bumper'), machinery.wall(c)),
    ]


def _respawn(c):
    return [
        SIGN['objects']['respawnTail'](c),
        V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(~c['rowIs']('ring', 'monitor', 'checkpoint', 'path'), [call('s3k_object_home')]),
            V.obj_i.change(1),
        ]),
        bosses.reset(c),
        gravity.reset(c),
    ]


def _turned(*, c, row, oneup, **_):
    half_turn = [c['rowIs']('shell-bumper', 'mine-spike', index=row()) & get('flip_y', row()).eq(-1)]
    if not oneup or not c['chars']:
        return half_turn
    # _oneup_face swaps monitor frame 2 to the shared upright character face on all monitor sheets
    return [*half_turn, all_(
        V.s3k_char > 0, c['rowIs']('monitor', index=row()), get('frame', row()).eq(2), get('flip_y', row()).eq(-1),
    )]


def _draw_passes(c):
    row = V.obj_row
    # Spring_Down sets status.1 in normal gravity (skipping it in reverse gravity); Spring_DownDiag always sets it
    spring_down = c['rowIs']('spring', index=row) & (
        (get('state', row).eq(2) & V.s3k_gravity.eq(1)) | get('state', row).eq(4)
    )
    rear_part = c['rowIs']('mine', 'mine-spike', index=row) if c['has'](2) else 0
    flipped = (get('flip_y', row).eq(-1) & c['inKinds']('dez_flip_y_art', get('kind_id', row))) | spring_down
    if c['has'](2):
        flipped = flipped & ~rear_part
    # the machine's explosions queue at priority 0, over its parts and both players
    blast = all_(V.s3k_act.eq(2), c['rowIs']('projectile', index=row), get('state', row).eq(5)) if c['has'](2) else 0
    # $280 mines & fragments stamp in back-to-front orientation runs (4..), interleaving flipped & upright mines
    pass_of = animal_pass() + 3 * flipped + 2 * blast
    if c['has'](2):
        pass_of = pass_of + rear_part * get('dx', row)
    rear_runs = [when(V.s3k_act.eq(2) & (V.dez_rear_end > 0), [
        V.obj_draw_pass.set(V.dez_rear_start),
        repeat(V.dez_rear_end - V.dez_rear_start + 1, [
            V.obj_palette_set.set(V.obj_draw_pass % 2),
            call('s3k_objects_draw'),
            V.obj_draw_pass.change(1),
        ]),
        V.obj_palette_set.set(0),
    ])] if c['has'](2) else []
    draw = V.obj_draw_pass.eq(pass_of)
    # the hull already contains the closed door. its collision sensor has no sprite
    if c['has'](3):
        draw = draw & ~c['rowIs']('cover', index=row)
    return {
        'condition': draw,
        'before': [receive('dez_objects_flipped', 'boss_bubble_rear_render', [
            V.obj_draw_pass.set(1), call('s3k_objects_draw'),
            V.obj_palette_set.set(1), V.obj_draw_pass.set(3), call('s3k_objects_draw'), V.obj_palette_set.set(0),
            *rear_runs,
        ])],
        'after': [receive('dez_objects_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


def _target_exclusions(c):
    visible = get('visible') > 0
    # the core stays on screen through the slide and descent after it stops accepting hits
    core = ~c['rowIs']('core') | bosses._vulnerable('core')
    if not c['has'](2):
        return [visible, core]
    # landing precedes contact registration. a falling mine can also land after the machine dies
    mine = c['rowIs']('mine')
    ready = all_(gravity.LIVE, get('state') > gravity.DROP, get('state') < gravity.FUSE, L.dez_touch.index_of(V.obj_i) > 0)
    return [mine | visible, ~mine | ready, core]


def _descriptor(catalog, acts):
    arena = bosses.pools({'has': acts.__contains__})
    oneup = (((catalog.get('polish') or {}).get('oneUp') or {}).get('zones') or {}).get(manifest['id'])
    return {
        **(SIGN['objects'] if 1 in acts else {}),
        'kinds': KINDS, 'initRow': _init, 'childRows': _children, 'pools': bosses.pools, 'tailRows': gravity.tail_rows,
        'homeResets': _home, 'resetTail': lambda c: [*bosses.reset(c), *gravity.reset(c)], 'respawnTail': _respawn, 'reach': _reach,
        'invisible': INVISIBLE, 'solidKinds': list(SOLID), 'platformKinds': list(TOP),
        'faceKinds': ['shock', 'bumper', 'puzzle'], 'platformBottomContact': machinery.bottom_contact,
        'enemies': ['spikebonker', 'chainspike'], 'targetKinds': [*bosses.WEAK, 'mine'],
        'birdTargets': bosses.bird_targets, 'recheckTargetExclusions': True,
        'targetExclusions': _target_exclusions,
        'machinery': travel.carrier,
        'machineryMotion': lambda c, common: [*machinery.motion(c, common), *bosses.motion(c), *gravity.motion(c)],
        'positions': {**bosses.POSITIONS, 'halo': machinery.halo, 'room': machinery.room_center},
        'rowEach': machinery.halo_visibility,
        'projectileHead': gravity.hold_blasts,
        'afterWindow': gravity.machine_turn,
        'proceduresAfterContacts': lambda c: [*machinery.support_procedures(c), *gravity.procedures(c)],
        'machineryContact': lambda c: [*travel.contact(c), *machinery.contact(c), *bosses.contact(c), *gravity.contact(c)],
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')], 'enemyContact': machinery.enemies,
        'declarationsAfterSprings': lambda c: [
            c['kindList']('dez_flip_y_art', FLIP_Y),
            *(gravity.declarations() if c['has'](2) else []),
            *[list_('dez_' + key, values) for key, values in catalog['tunnelPaths'].items()],
        ],
        'animals': [{'type': 6, 'art': 'animal-squirrel'}, {'type': 1, 'art': 'animal-chicken'}],
        'draw': {'drawAlias': ALIASES, 'paletteSets': [FLIP_Y_LABEL],
                 'turned': lambda **kw: _turned(oneup=oneup, **kw),
                 'flashRows': gravity.flash_rows, 'flashName': gravity.flash_name,
                 'poolMaps': {row['kind']: [3] for row in arena},
                 'defaultShot': 'torpedo', 'defaultShotMaps': [1, 2], 'effectArt': ['signpost', 'signpost-stub'],
                 'stateKinds': lambda has, acts: {10: 'signpost', 11: 'signpost-stub'} if has(1) else {}},
        'drawPasses': _draw_passes,
    }


def _deturn_assets(entries):
    # alias spikes and springs off the engine's built-in 180-degree turn so the palette supplies pure y-flips
    out = []
    for entry in entries:
        kind = entry.get('kind')
        if kind == 'ending':
            continue
        if kind in ('spikes', 'spring'):
            variants = entry.get('paletteVariants')
            entry = {**entry, 'kind': 'dez-' + kind, 'name': 'dez-' + entry['name'],
                     **({'paletteVariants': {k: 'dez-' + v for k, v in variants.items()}} if variants else {})}
        out.append(entry)
    return out


def create_dez_objects(*, view, acts, catalog, decoded, pin):
    return create_objects(
        zone=_descriptor(catalog, acts), manifest=manifest, view=view, acts=acts,
        placements={act: decoded[f'act{act}']['placements'] for act in acts},
        assets=_deturn_assets(catalog['objects']),
        act2_assets=_deturn_assets(catalog['act2']['objects']),
        pin=pin, oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
