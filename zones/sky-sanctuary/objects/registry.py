# zones/sky-sanctuary/objects/registry.py
# bind both lock-on placement rows and reserve actor parts beside their owners

from engine.core.blocks import V, call, procedure, repeat, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from engine.objects.runtime import _bird_declarations, _bird_reset, create_objects
from zones.sky_sanctuary.bosses import encounters
from zones.sky_sanctuary.manifest import manifest
from zones.sky_sanctuary.objects import machinery

KINDS = {
    0: 'ring', 1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 20: 'updraft',
    40: 'invisible-block', 52: 'checkpoint', 116: 'latch', 117: 'pivot', 118: 'rotor',
    119: 'drawbridge', 121: 'pad', 122: 'bar', 123: 'slope', 124: 'bridge', 125: 'cloud',
    126: 'column', 127: 'float', 160: 'robo', 175: 'button', 178: 'crane',
}
TOPS = {
    'latch': (24, 16), 'rotor': (8, 33), 'rotor-foot': (99, 17), 'carrier': (24, 8),
    'drawbridge': (24, 9), 'pad': (27, 9), 'slope': (64, 10), 'bridge': (32, 9),
    'cloud': (24, 0), 'column': (19, 33), 'float': (35, 17),
}
ALIASES = {
    'slope': 'bridge', 'drawbridge': 'bridge', 'plank': 'bridge', 'chip': 'column',
    'pivot': 'bar', 'link': 'carrier', 'puff': 'cloud', 'gun': 'robo', 'jet': 'robo',
    'ghz': 'ship', 'mtz': 'ship', 'crane': 'ship', 'chain': 'ball', 'stair': 'bridge',
}


def _islands(rows, reached):
    # word_5853E's cloud island tops have no placement. joining the rows by x keeps the camera window narrow
    tops = read_table('zones/sky-sanctuary/assets/tables/objects-islands.json', 'ISLAND_TOPS', tuple, 10)
    joined = sum(row['kind'] == 'island' for row in rows)
    for flip, x, y, half, flat in sorted(tops, key=lambda top: top[1])[joined:]:
        if x > reached:
            break
        rows.append({
            'kind': 'island', 'x': x, 'y': -y, 'origin_x': x, 'origin_y': -y, 'flip': 1 - 2 * flip, 'active': 1,
            'visible': 0, 'width': half - 8, 'top': machinery.ISLAND_TOP, 'range': flat, 'source': -7,
        })


def _init(row, placement, act, *, rows, **context):
    kind = row['kind']
    if act == 1:
        _islands(rows, row['x'])
    if kind in TOPS:
        row['width'], row['top'] = TOPS[kind]
    if kind in ('bridge', 'slope'):
        row['range'] = row['width'] // 8
        # platform contact adds eight pixels on each side
        row['width'] -= 8
    if kind == 'pivot':
        row['frame'] = 4 if row['subtype'] >= 128 else 1
    if kind == 'robo':
        row['range'] = 1 << (row['subtype'] >> 4)
        row['enemy'] = int(row['subtype'] % 16 != 0)
    if kind == 'pad':
        row['range'] = row['subtype'] & 63
        row['frame'] = 10 if act == 2 else 0
    row['frame'] = {'float': 1, 'column': 2, 'slope': 3, 'robo': 1, 'crane': 10}.get(kind, row['frame'])


def _stairs(child):
    # loc_5742C places ten right turns and nine left turns. each straight section sheds three steps
    for lap in range(10):
        rise = lap * 0x70
        child('ramp', 36, 10, 64, rise + 0xE4)
        if lap < 9:
            child('ramp', 36, 9, -72, rise + 0x11C)
        for i in range(3):
            child('stair', 44 - 8 * i, 8, -72 + 32 * i, rise + 0xB8 + 8 * i)
            if lap < 9:
                child('stair', 44 - 8 * i, 13, 72 - 32 * i, rise + 0xF0 + 8 * i)


def _carrier_parts(sub, child):
    links = 6 + (sub & 3)
    for i in range(1, links + 1):
        child('link', i, 2)
    child('carrier', links, 3, dy=-12)


def _planks(row, child):
    kind = row['kind']
    count = row['range']
    for i in range(count):
        # keep the mapping pairs together and number their world positions from the left
        order = i + 1 if row['flip'] > 0 else count - i
        dx = i * 16 + 8 - count * 8
        child('plank', order, (4 if kind == 'slope' else 1) + i % 2,
              dx * row['flip'], 8 * (i // 2) - 16 if kind == 'slope' else 0)


def _pad_children(row, child):
    sub = row['subtype']
    child('beam', frame=4)
    if sub in (0xAA, 0xF6):
        child('ghz' if sub == 0xAA else 'mtz', frame=10)
        child('head')
        if sub == 0xAA:
            for i in range(1, 6):
                child('chain', i, 2)
            child('ball', 6)
        else:
            for i in range(7):
                child('orb', i)
    if (row['x'], row['y']) == machinery.ARENA_PAD and not sub:
        child('mecha')
        _stairs(child)


def _children(row, placement, act, *, rows):
    parent, kind, sub = len(rows), row['kind'], row['subtype']

    def child(name, number=0, frame=0, dx=0, dy=0):
        width, top = TOPS.get(name, (8, 8))
        rows.append({**row, 'kind': name, 'source': -7, 'parent': parent, 'enemy': 0, 'visible': 0,
                     'x': row['x'] + dx, 'y': row['y'] + dy, 'frame': frame, 'range': number,
                     'width': width, 'top': top})

    if kind == 'pivot':
        _carrier_parts(sub, child)
    if kind == 'rotor':
        # loc_45F10 adds an invisible rotating landing surface below the spindle
        child('rotor-foot', 96 + 64 * sub, dy=-48)
        rows[-1]['width'] = rows[-1]['range'] + 3
    if kind == 'cloud':
        for i in range(4):
            child('puff', i, 1)
    if kind == 'column':
        # word_46618 gives each fragment an independent delay
        delays = read_table('zones/sky-sanctuary/assets/tables/objects-registry.json', 'COLUMN_DELAYS', tuple, 8)
        for i, delay in enumerate(delays):
            child('chip', delay, 3 + i % 2 + 2 * (i >= 6), i % 2 * 16 - 8, 24 - i // 2 * 16)
    if kind in ('bridge', 'slope') and sub < 128:
        _planks(row, child)
    if kind == 'drawbridge':
        for side in (-1, 1):
            child('drawbridge', side, dx=64 * side)
    if kind == 'button':
        child('guide')
    if kind == 'robo' and sub % 16 != 0:
        child('gun', frame=2)
        child('jet', frame=6)
    if kind == 'pad':
        _pad_children(row, child)
    if kind == 'crane':
        child('claw')
        child('pilot', frame=1)
        child('mecha')
        child('charged')
        child('emerald')


def _home(c):
    hide_child = when((get('parent') > 0) & ~c['rowIs']('projectile'), [put('visible', 0)])
    if not c['has'](1):
        return [hide_child]
    return [
        hide_child,
        # act 1's climb starts 830 pixels under this pad, too far for the row's motion to begin on its own
        when(c['rowIs']('beam') & machinery.entry_pad() & (V.ssz_intro > 0), [put('y', V.player_y)]),
        when(c['rowIs']('bridge', 'slope'), [
            put('visible', 1), put('is_platform', 1), put('width', get('range') * 8 - 8),
        ]),
        when(c['rowIs']('pad') & machinery.arena_pad(), [put('visible', 1), put('is_platform', 0)]),
    ]


def _respawn(c):
    reset = c['rowIs']('column', 'bridge', 'slope', 'drawbridge', 'pad', 'crane', 'robo', 'bar', 'latch',
                       'cloud', 'pivot', 'rotor', 'float')
    return [
        V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(V.s3k_act.eq(2) | (get('parent') > 0) | reset, [call('s3k_object_home')]),
            # respawn relists the objects without running motion before the first climb step
            when(c['rowIs']('beam') & machinery.entry_pad() & (V.ssz_intro > 0), machinery.beam(respawn=True)),
            V.obj_i.change(1),
        ]),
    ]


def _motion(c, common):
    return [
        common['spring']['motion'](c), common['checkpoint']['motion'](c),
        machinery.motion(c), encounters.motion(c),
    ]


def _reach(row):
    travel = {'pivot': 152, 'pad': 240, 'crane': 440, 'robo': 128, 'drawbridge': 272, 'rotor': 176,
              'button': 480}.get(row['kind'])
    if travel:
        return [row['home_x'] - travel, row['home_x'] + travel]
    return None


def _ending_cleanup(c):
    # the shared ending releases the flock on map 2. an isolated crane arena holds no flight or attack scripts
    if c['has'](2) and not c['has'](1):
        return {'declarations': _bird_declarations(),
                'procedures': [procedure('s3k_birds_clear', _bird_reset(), label='send the birds away')]}
    return None


def _projectile_sfx(c):
    # robo, mtz and super mecha sonic each emit their own shot cue when spawning projectiles
    excluded = [kind for kind in ('robo', 'mtz', 'charged') if c['live'](kind)]
    return ~c['rowIs'](*excluded) if excluded else None


def create_ssz_objects(*, view, acts, catalog, decoded, pin):
    assets = [entry for entry in catalog['objects'] if entry.get('kind') != 'ending']
    if 1 in acts:
        shot = next(entry for entry in assets if entry['name'] == 'robo-7' and not entry.get('wet'))
        assets.append({**shot, 'kind': 'bolt', 'name': 'bolt-7'})
    if 2 in acts:
        # only the first seated pose crosses into the crane arena. share its pixels with the badnik
        pilot = next(entry for entry in assets if entry['name'] == 'robo-1' and not entry.get('wet'))
        assets.append({**pilot, 'kind': 'pilot', 'name': 'pilot-1', 'frame': 1})
    zone = {
        'kinds': KINDS, 'initRow': _init, 'childRows': _children, 'invisible': ['updraft', 'rotor-foot', 'island'],
        'platformKinds': [*TOPS], 'platformContactHead': machinery.slope,
        'platformTopContact': machinery.top_contact, 'rowEach': machinery.partner_solids,
        'afterWindow': machinery.after_window,
        'retained': lambda row, rows: row['kind'] == 'island',
        'enemies': ['robo'], 'enemyContact': machinery.enemy, 'machineryMotion': _motion,
        'machineryContact': lambda c: [machinery.contact(c), encounters.contact(c)],
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')],
        'machinery': machinery.carrier, 'reach': _reach, 'respawnTail': _respawn, 'story': _ending_cleanup,
        'homeResets': _home, 'projectileSfx': _projectile_sfx,
        'targetKinds': ['ghz', 'mtz', 'mecha'], 'birdTargets': encounters.bird_targets,
        'targetExclusions': lambda c: [get('visible').eq(1), ~c['rowIs']('ghz', 'mtz', 'mecha') | V.ssz_open],
        'recheckTargetExclusions': True,
        'animals': [{'type': 0, 'art': 'animal-rabbit'}, {'type': 5, 'art': 'animal-chicken'}],
        'draw': {'drawAlias': ALIASES, 'defaultShot': 'energy', 'defaultShotMaps': [2], 'effectArt': ['energy'],
                 'stateKinds': lambda has, acts: {1: 'bolt'} if has(1) else {}},
    }
    return create_objects(
        zone=zone, manifest=manifest, view=view, acts=acts, pin=pin,
        placements={act: decoded[f'act{act}']['placements'] for act in acts},
        assets=assets,
        act2_assets=catalog['act2']['objects'], oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
