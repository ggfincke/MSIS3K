# zones/hidden-palace/objects/registry.py
# bind row 45 and keep each scripted child grouped with its source placement

from engine.core.blocks import L, V, abs_, broadcast, call, floor, list_, procedure, repeat, when
from engine.core.tables import read_table
from engine.objects.rows import damage, get, near, put
from engine.objects.runtime import create_objects, over_top
from engine.player.physics import boss_rebound
from zones.hidden_palace.bosses import duel
from zones.hidden_palace.events import teleporter, theft
from zones.hidden_palace.events.route import (
    DIZZY, DUEL, EXIT, FALL, GALLERY, KX, KY, PHASE, POSE, SHOCK, THEFT, TIME,
)
from zones.hidden_palace.manifest import manifest

KINDS = {
    1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 52: 'checkpoint',
    121: 'teleporter', 130: 'guardian', 176: 'master', 180: 'stone',
}
ALIASES = {'jaw': 'crane', 'cable': 'crane', 'head': 'ship', 'flame': 'ship', 'rubble': 'gate'}
SHIP_X, SHIP_Y, EXTEND = floor(theft.SHIP_X), 0 - floor(0 - theft.SHIP_Y), theft.EXTEND
CLAW_Y = SHIP_Y - 35 - EXTEND


def _init(row, placement, act, **context):
    kind = row['kind']
    if kind == 'teleporter':
        row.update(width=24, top=17, frame=10)
    if kind == 'guardian':
        row.update(width=16, top=19, frame=0xD8, visible=0, flip=-1)
    if kind == 'master':
        row.update(width=32, top=24, frame=11)
    if kind == 'stone':
        row.update(frame=30, range=1 << row['subtype'], visible=0)


def _children(row, placement, act, *, rows):
    parent = len(rows)

    def spawn(kind, frame, count=1, **fields):
        for index in range(count):
            rows.append({**row, 'kind': kind, 'frame': frame, 'range': index, 'source': -7,
                         'parent': parent, 'visible': 0, **fields})

    if row['kind'] == 'teleporter':
        # one multisprite beam per pad, reusing its first two strips during expansion
        spawn('beam', 2, 6)
    if row['kind'] == 'guardian':
        spawn('dust', 10)
        # byte_652DE offsets from the locked duel view's lower right (320, 192)
        bursts = read_table('zones/hidden-palace/assets/tables/objects-registry.json', 'BURSTS', tuple, 16)
        for index, (x, y) in enumerate(bursts):
            spawn('explosion', 0, x=0x1220 + x, y=-0x440 - y, range=index, flip=1)
        spawn('stars', 1)
        spawn('gate', 6, x=0x17F0, y=-0x660, width=16, top=32)
        spawn('rubble', 7, 32)
        spawn('boss-explosion', 0, 2)
    if row['kind'] == 'master':
        spawn('ship', 10, flip=-1)
        spawn('head', 0, flip=-1)
        spawn('flame', 6, flip=-1)
        spawn('cable', 4)
        spawn('crane', 0)
        spawn('jaw', 1)
        spawn('spark', 18, 15)
        spawn('shard', 24, 5)
        spawn('zap', 18, 2)


def _reach(row):
    if row['kind'] == 'guardian':
        return [0x10E0, 0x1A00]
    if row['kind'] == 'master':
        return [0x15A0, 0x1A00]
    return None


def _pad_top(c, ordinary, land):
    # SolidObjectTopSloped2 samples byte_466E8 every two pixels. the underside is open
    row = V.obj_platform_row
    x = get('x', row)
    index = floor((V.player_x - x + 35) / 2) + 1
    rider = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    gap = V.player_y - V.collision_radius - V.obj_platform_top
    descending = ~(V.vy > 0) & (gap > -13) & (gap < 4)
    return when(c['rowIs']('teleporter', index=row), [
        when(over_top(x, 35) & get('active', row).eq(1), [
            V.obj_platform_top.set(get('y', row) + L.hpz_pad_profile[index]),
            when(rider | descending, [land]),
        ]),
    ], else_=[ordinary])


def _show(visible, x, y, frame):
    return [
        put('visible', visible * 1),
        when(visible, [put('x', x), put('y', y), put('frame', frame)]),
    ]


def _sync_slot(c, row):
    # the motion walk already admitted visible rows. preserve their order unless the event changed visibility
    slot = L.obj_slots.index_of(row)
    visible = get('active', row).eq(1) & get('visible', row).eq(1)
    across = abs_(get('x', row) - V.camera_x) < c['view']['halfWidth'] + 80
    up = abs_(get('y', row) - V.camera_y) < c['view']['height'] / 2 + 70
    return when(visible & across & up, [
        when(slot.eq(0), [L.obj_slots.append(row)]),
    ], else_=[when(slot > 0, [L.obj_slots.remove(slot)])])


def _sync_ship(c):
    def row(kind):
        return next(i for i, obj in enumerate(c['rows'], 1) if obj['kind'] == kind)

    def show(kind, blocks):
        return [V.obj_i.set(row(kind)), *blocks, call('hpz_ship_slot')]

    flying = (PHASE > THEFT - 1) & (PHASE < GALLERY)
    closed = (PHASE > THEFT) | (PHASE.eq(THEFT) & ~(TIME < theft.CLAW_CLOSE))
    # the head reads the ship's status before the guardian strikes, after the ship counts down its stun
    hurt = theft.SHIP_HURT & (V.hpz_ship_stun < theft.STUN)
    # loc_64F20 steps x directly. only the departure at loc_64FA0 gives the flame a nonzero x_vel
    flame = (PHASE.eq(SHOCK) & V.s3k_ctrl_locked) | PHASE.eq(FALL)
    zap = PHASE.eq(SHOCK) & (TIME < theft.DROP + 1)
    blinking = ~V.opt_flash & (get('cooldown') > 0) & (get('cooldown') % 2).eq(1)
    return procedure('hpz_sync_ship', [
        *show('master', [
            when(closed, [put('x', SHIP_X), put('y', CLAW_Y - 24)]),
            when(PHASE.eq(GALLERY), [put('visible', 0)]),
        ]),
        *show('ship', _show(flying & ~blinking, SHIP_X, SHIP_Y, 10)),
        *show('head', [
            *_show(flying, SHIP_X, SHIP_Y + 28, floor(TIME / 6) % 2),
            when(hurt, [put('frame', 2)]),
        ]),
        *show('flame', _show(flame, SHIP_X - 30, SHIP_Y, 6 + floor(TIME / 3) % 2)),
        *show('cable', _show(flying, SHIP_X, CLAW_Y + 48, 4 + floor(EXTEND / 16))),
        *show('crane', _show(flying, SHIP_X, CLAW_Y, closed * 2)),
        *show('jaw', _show(flying, SHIP_X, CLAW_Y, 1 + closed * 2)),
        V.obj_i.set(row('zap')), repeat(2, [
            *_show(zap, SHIP_X - 20 + get('range') * 32, SHIP_Y - 32,
                   18 + (floor(TIME / 3) % 4) * (1 - V.opt_flash)),
            call('hpz_ship_slot'), V.obj_i.change(1),
        ]),
    ], label='move the crane and its cargo')


def _debris(c):
    on = c['onKind']
    index = get('range')
    # debris runs before hpz_events advances the scene clock
    spark = TIME + 1 - theft.CLAW_CLOSE - index * 2
    shard = TIME + 1 - theft.CLAW_CLOSE - 32 - index * 16
    rubble = TIME - 144
    flash = TIME - 4 * index
    return [
        on('spark', _show(PHASE.eq(THEFT) & (spark > -1) & (spark < 18) & ~V.opt_flash,
                          0x1620 + index * 29 % 64, -0x340 + index * 19 % 48 + spark,
                          18 + floor(spark / 3))),
        on('shard', _show(PHASE.eq(THEFT) & (shard > -1) & (shard < 50),
                          0x1640 + (index - 2) * 5, -0x340 - shard * shard / 10, 28 - index)),
        on('rubble', _show(PHASE.eq(GALLERY) & (rubble > -1) & (rubble < 48),
                           0x17E0 + index % 4 * 8 + (index % 4 - 1.5) * rubble,
                           -0x640 - floor(index / 4) * 8 + rubble * (index % 3 + 1) - rubble * rubble / 10, 7)),
        on('boss-explosion', _show(PHASE.eq(FALL) & (flash > -1) & (flash < 24) & ~V.opt_flash,
                                   0x1860 + index * 48, -0x3D0, floor(flash / 4))),
    ]


def _guardian_effects(c):
    # the child numbers step by two. loc_652A2 multiplies each by four
    age = duel.AGE - theft.BURST_START - 8 * get('range')
    charging = PHASE.eq(DUEL) & duel.MOVE.eq(duel.WINDUP) & (duel.AGE > 15)
    bursting = PHASE.eq(DIZZY) & (age > -1) & (age < 35)
    return [
        c['onKind']('dust', [
            *_show(charging & ~V.opt_detail, KX, KY, 10 + floor((duel.AGE - 16) / 2) % 7),
            put('flip', V.hpz_face),
        ]),
        c['onKind']('explosion', [
            put('visible', (bursting & ~V.opt_detail & ~V.opt_flash) * 1),
            when(get('visible').eq(1), [put('frame', floor((age + 5) / 8))]),
            when(PHASE.eq(DIZZY) & age.eq(0), [broadcast('sfx_hit')]),
        ]),
    ]


def _guardian(row):
    shown = (PHASE > DUEL - 1) & ((PHASE < EXIT) | (PHASE.eq(EXIT) & ~(teleporter.BEAM > teleporter.RISE)))
    # byte_667BC shows him for two ticks, then hides him for two. loc_64310 never blinks on defeat
    blinking = ~V.opt_flash & PHASE.eq(DUEL) & duel.MOVE.eq(duel.HURT) & (duel.AGE > 2) & ((duel.AGE - 1) % 4 > 1)
    targetable = PHASE.eq(DUEL) & (duel.HP > 0) & duel.exposed()
    return [
        put('visible', (shown & ~blinking) * 1, row), put('flip', V.hpz_face, row), put('frame', POSE, row),
        put('is_target', targetable * 1, row),
    ]


def _sync_guardian(c):
    row, = (i for i, obj in enumerate(c['rows'], 1) if obj['kind'] == 'guardian')
    return procedure('hpz_sync_guardian', [
        when(PHASE < THEFT, [put('x', KX, row), put('y', KY, row)], else_=[
            put('x', floor(KX), row), put('y', 0 - floor(0 - KY), row),
        ]),
        *_guardian(row), _sync_slot(c, row),
        when(V.target_valid & V.target_index.eq(row), [
            V.target_valid.set(get('is_target', row)), V.target_x.set(KX), V.target_y.set(KY),
        ]),
    ], label='show the guardian',
        comment='The players aimed before Knuckles moved. Draw him and the lock-on ring where he finished the tick.')


def _each(c):
    on = c['onKind']
    # loc_643C6 spawns dizzy stars w/ subtype $FF -> loc_65692 holds frame 5 for 12 ticks at STAND
    dizzy_end = PHASE.eq(DIZZY) & (duel.AGE > theft.STAND - 1) & (duel.AGE < theft.STAND + 12)
    dizzy = dizzy_end | (PHASE.eq(GALLERY) & (TIME < 96))
    star_frame = 5 * PHASE.eq(DIZZY) + (1 + floor(TIME / 5) % 5) * PHASE.eq(GALLERY)
    closed = (PHASE.eq(FALL) & V.hpz_open) | (PHASE.eq(GALLERY) & (TIME < 144))
    return [
        on('guardian', _guardian(V.obj_i)),
        on('master', [
            put('visible', (PHASE < GALLERY) * 1),
            when(PHASE < THEFT, [put('x', get('home_x')), put('y', get('home_y'))]),
        ]),
        *_guardian_effects(c), on('stars', _show(dizzy, KX, KY + 25, star_frame)),
        on('gate', [put('visible', closed * 1), put('is_platform', closed * 1), put('is_solid', closed * 1)]),
        # loc_907A2 omits uncollected stones. only the grey display state exists on this campaign map
        on('stone', [put('visible', floor(V.s3k_emeralds / get('range')) % 2)]),
        teleporter.beam(c), *_debris(c),
    ]


def _contact(c):
    return [
        duel.contact(c), when(V.s3k_p2_pass.eq(0), [teleporter.contact(c)]),
        c['onKind']('ship', [
            when(PHASE.eq(SHOCK) & ~V.s3k_ctrl_locked & get('cooldown').eq(0) & near(28, 28), [
                when(c['attacking'](), [put('cooldown', 32), *boss_rebound()], else_=damage()),
            ]),
        ]),
    ]


def _reset(c):
    return [
        V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(c['rowIs']('guardian', 'master', 'teleporter', 'beam', 'gate') | (get('parent') > 0), [
                call('s3k_object_home'), put('visible', c['rowIs']('master', 'teleporter') * 1),
                when(c['rowIs']('gate'), [put('is_platform', 0), put('is_solid', 0)]),
                when(c['rowIs']('guardian'), [put('is_target', 0)]),
            ]),
            V.obj_i.change(1),
        ]),
    ]


def create_hpz_objects(*, view, acts, catalog, decoded, pin):
    zone = {
        'kinds': KINDS, 'initRow': _init, 'childRows': _children, 'reach': _reach,
        'platformKinds': ['teleporter'], 'solidKinds': ['gate'],
        'declarationsAfterSprings': lambda c: [list_(
            'hpz_pad_profile',
            read_table('zones/hidden-palace/assets/tables/objects-registry.json', 'PAD_PROFILE', list, 36),
        ), *duel.declarations()],
        'platformTopContact': _pad_top,
        'positions': {'guardian': lambda c: (KX, KY)},
        'targetKinds': ['guardian'], 'birdTargets': duel.bird_targets,
        'targetExclusions': lambda c: [get('visible').eq(1), get('is_target').eq(1)],
        'recheckTargetExclusions': True,
        'rowEach': _each, 'machineryContact': _contact,
        'proceduresAfterContacts': lambda c: [
            *duel.touch_procedures(c), _sync_guardian(c), _sync_ship(c),
            procedure('hpz_ship_slot', [_sync_slot(c, V.obj_i)], label='update the ship draw list'),
        ],
        'machineryContactP2': lambda c: [call('s3k_machinery_contact')],
        'respawnTail': _reset, 'draw': {'drawAlias': ALIASES},
    }
    return create_objects(
        zone=zone, manifest=manifest, view=view, acts=acts, placements={1: decoded['act1']['placements']},
        assets=catalog['objects'], oneup=(catalog.get('polish') or {}).get('oneUp'), pin=pin,
    )
