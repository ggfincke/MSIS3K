# zones/icecap/objects/freezer.py
# freezer mist, capture, and frozen player shells

from engine.core.tables import read_table
from engine.player.assist import CARRY
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, when
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.rows import abs_, all_, any_, damage, get, on_screen, put, touch
from zones.icecap.objects.terrain import object_sensor

FREEZE_TICKS = 128
ESCAPE_PRESSES = 3
WAKE_RANGE = 64
OFFSCREEN = -2
EXHALE_START = 2
EXHALE_END = EXHALE_START + 65
CYCLE_END = EXHALE_END + 64
CAPTURE_START = EXHALE_START + 34
CAPTURE_LINGER = 32
MIST = 'freezer-mist'
SHELL = 'freeze-shell'
SHARD = 'freeze-shell-shard'
PLUME_ART = 'frost-plume'
BOSS_KIND = 'icz-end-boss'
BOSS_SHELL_SOURCE = -8
DRAW_ALIAS = {MIST: 'freezer-puff'}

# byte_8A97A gives the mist offsets, source frames $16-$19, and jitter masks
MIST_Y = read_table('zones/icecap/assets/tables/objects-freezer.json', 'MIST_Y', tuple, 18)
MIST_FRAME = read_table('zones/icecap/assets/tables/objects-freezer.json', 'MIST_FRAME', tuple, 18)
MIST_SPREAD = read_table('zones/icecap/assets/tables/objects-freezer.json', 'MIST_SPREAD', tuple, 18)
MIST_SLOTS = 26
SHARD_X_SPEED = read_table('zones/icecap/assets/tables/objects-freezer.json', 'SHARD_X_SPEED', tuple, 12)
SHARD_Y_SPEED = read_table('zones/icecap/assets/tables/objects-freezer.json', 'SHARD_Y_SPEED', tuple, 12)
GRAVITY = 56 / 256
SHELL_RADIUS = 16


def _init_row(row, placement, act, **_):
    if row['kind'] == 'freezer':
        row.update(width=16, top=12, visible=0)


def _child_rows(row, placement, act, *, rows, **_):
    if row['kind'] != 'freezer':
        return
    parent = len(rows)
    hidden = {**row, 'visible': 0, 'enemy': 0, 'source': -1}
    for player in range(2):
        rows.append({**hidden, 'kind': SHELL, 'parent': parent, 'subtype': player,
                     'width': 20, 'top': SHELL_RADIUS, 'frame': 0})
    for slot in range(MIST_SLOTS):
        rows.append({**hidden, 'kind': MIST, 'parent': parent, 'subtype': slot, 'width': 12, 'top': 12})
    for player in range(2):
        for shard in range(12):
            rows.append({**hidden, 'kind': SHARD, 'parent': parent + 1 + player, 'subtype': shard,
                         'width': 4, 'top': 4})


def arena_shell_rows(c):
    for parent, boss_row in enumerate(c['rows'], 1):
        if boss_row['kind'] == BOSS_KIND:
            first = len(c['rows']) + 1
            shell = {**boss_row, 'kind': SHELL, 'parent': parent, 'visible': 0, 'active': 1,
                     'enemy': 0, 'width': 20, 'top': SHELL_RADIUS, 'frame': 0, 'source': BOSS_SHELL_SOURCE}
            return [
                *[{**shell, 'subtype': player} for player in range(2)],
                *[{**shell, 'kind': SHARD, 'parent': first + player, 'subtype': shard, 'width': 4, 'top': 4}
                  for player in range(2) for shard in range(12)],
            ]
    return []


def _emitting(timer):
    return all_(timer > EXHALE_START - 1, timer < EXHALE_END)


# a freezer first waits for the screen, as Obj_WaitOffscreen: timer is -2 until on screen, -1 on the restore tick
# & 0 from init on
def _freezer_cycle(c):
    timer = get('timer')
    nearby = all_(abs_(V.obj_player_dx) < WAKE_RANGE, V.s3k_dead.eq(0))
    if characters_live(c['view']):
        partner_live = V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)
        nearby = nearby | (partner_live & (abs_(get('x') - P2.player_x) < WAKE_RANGE))
    return procedure('icz_freezer_cycle', [
        when(get('range') > 0, [put('range', get('range') - 1)]),
        when(timer < 0, [
            when((timer > OFFSCREEN) | on_screen(c, 32, 32), [put('timer', timer + 1)]),
            when(timer.eq(0), [put('visible', 1)]),
        ], else_=[when(nearby, [
            when(timer.eq(0), [broadcast('sfx_frost_puff')]),
            when(timer.eq(CYCLE_END), [put('timer', EXHALE_START)], else_=[put('timer', timer + 1)]),
            when(_emitting(timer) & (timer % 2).eq(0), [put('state', (get('state') + 1) % MIST_SLOTS)]),
            when(timer.eq(EXHALE_END), [put('range', CAPTURE_LINGER)]),
        ], else_=[
            when(_emitting(timer), [put('range', CAPTURE_LINGER)]),
            put('timer', 0),
        ])]),
    ], label='run the freezer cycle',
       comment='The timer waits at -2 until the freezer comes on screen, then counts to 0. While a player is close it '
               'runs on. Frost blows from 2 to 66, and 131 goes back to 2. obj_range counts down the frost that lingers.')


def _mist_motion():
    parent = get('parent')
    timer = get('timer', parent)
    emit = all_(_emitting(timer), (timer % 2).eq(0), get('subtype').eq(get('state', parent)))
    age = get('timer') - 1
    phase = floor(age / 3) + 1
    spread = L.icz_mist_spread[phase]
    return procedure('icz_freezer_mist', [
        when(emit, [put('timer', 1)], else_=[when(get('timer') > 0, [put('timer', get('timer') + 1)])]),
        when(age > (len(MIST_Y) - 1) * 3 - 1, [put('timer', 0)]),
        when(get('timer') > 0, [
            when(age.eq(0), [put('x', get('x', parent)),
                             put('y', get('y', parent) - 12 * get('flip_y', parent))]),
            when(all_(age > 0, (age % 3).eq(0)), [
                call('s3k_random_number'),
                put('x', get('x', parent) + V.s3k_rng_word % spread - spread / 2 + 1),
                put('y', get('y', parent) - L.icz_mist_y[phase] * get('flip_y', parent)
                    - (V.s3k_rng_seed % 65536) % spread + spread / 2 - 1),
            ]),
            put('frame', L.icz_mist_frame[phase]),
        ]),
        put('visible', 1 * all_(get('timer') > 0, (age % 3).eq(0))),
    ], label='move the freezer mist')


def _shard_motion():
    shell = get('parent')
    stamp = get('timer', shell)
    shard = get('subtype')
    age = get('timer')
    return procedure('icz_freezer_shard', [
        when(all_(stamp > get('state'), V.stage_ticks - stamp < 2), [
            put('state', stamp), put('timer', 0), put('visible', 1),
            put('x', get('x', shell) + (shard % 4) * 8 - 12),
            put('y', get('y', shell) + 8 - floor(shard / 4) * 8),
            put('vx', L.icz_shard_vx[shard + 1]), put('vy', L.icz_shard_vy[shard + 1]),
            call('s3k_random_number'), put('range', V.s3k_rng_word % 4),
        ]),
        when((get('state') > 0) & (age < 25), [
            put('visible', ((age + get('range')) % 2).eq(1)),
            put('frame', shard_frame(shard, age + get('range'))),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            put('vy', get('vy') - GRAVITY), put('timer', age + 1),
            when(age > 24, [put('visible', 0)]),
        ]),
    ], label='move the shattered ice')


def shard_frame(shard, age):
    return (floor(age / 2) % 4) * (shard < 8) + (4 + floor(age / 2) % 3) * (shard > 7)


def _declarations(c):
    result = []
    if c['live']('freezer'):
        result.extend([list_('icz_mist_y', MIST_Y), list_('icz_mist_frame', MIST_FRAME),
                       list_('icz_mist_spread', MIST_SPREAD)])
    if c['live']('freezer') or c['live']('segment-column'):
        result.extend([list_('icz_shard_vx', SHARD_X_SPEED), list_('icz_shard_vy', SHARD_Y_SPEED)])
    return result


def _cycle_procedures(c):
    return [_freezer_cycle(c), _mist_motion(), _shard_motion()] if c['live']('freezer') else []


def _tick_freezer(c):
    return [
        c['onKind']('freezer', [call('icz_freezer_cycle')]),
        c['onKind'](MIST, [call('icz_freezer_mist')]),
        c['onKind'](SHARD, [call('icz_freezer_shard')]),
    ]


def shell_row(c, parent, *, sidekick=False):
    offset = 1 if sidekick else V.s3k_p2_pass if characters_live(c['view']) else 0
    first = parent + 1
    arena_first = next((index for index, row in enumerate(c['rows'], 1)
                        if row.get('source') == BOSS_SHELL_SOURCE), 0)
    if arena_first:
        first = first + (arena_first - first) * c['rowIs'](BOSS_KIND, index=parent)
    return first + offset


def shell_shown(c, row):
    parent = get('parent', row)
    first = parent.eq(V.icz_frozen_row) & get('subtype', row).eq(0)
    if not characters_live(c['view']):
        return first
    second = parent.eq(P2.icz_frozen_row) & get('subtype', row).eq(1) & (V.s3k_sidekick > 0)
    return any_(first, second)


def freeze_contact(c, source, *, emitter_x=None):
    if emitter_x is None:
        emitter_x = get('x', source)
    vulnerable = all_(
        V.icz_freeze_grace.eq(0), V.icz_frozen_row.eq(0), ~V.obj_controlled, ~V.obj_boss_controlled,
        ~V.hurt_active, V.s3k_dead.eq(0), V.invulnerable_ticks.eq(0), V.obj_invincibility_ticks.eq(0),
        ~V.obj_shield.eq(5), ~(V.air_boost_ticks > 0), ~V.boost_active,
    )
    shell = shell_row(c, source)
    return when(vulnerable, [
        call('s3k_char_clear') if characters_live(c['view']) else [],
        V.rolling.set(0), V.homing_active.set(0), V.stomp_active.set(0), V.hit_request.set(0),
        V.icz_frozen_row.set(source), V.icz_thaw_timer.set(FREEZE_TICKS),
        V.icz_escape_taps.set(0), V.obj_controlled.set(1), V.obj_standing.set(0),
        V.grounded.set(0),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.spin_charge.set(0),
        put('visible', 1, shell), put('x', V.player_x, shell), put('y', V.player_y, shell),
        put('flip', V.facing, shell), put('state', 0, shell),
        put('vx', 2 - 4 * (V.player_x < emitter_x), shell),
        put('vy', 4, shell),
    ])


# the body hurts like any harmful sprite ($9A, 12 x 12), before the frost can take the player. object_control $81 skips
# TouchResponse for a frozen one
def capture(c):
    timer = get('timer')
    body = all_(get('visible').eq(1), V.icz_frozen_row.eq(0), touch(12, 12))
    active = (_emitting(timer) & (timer > CAPTURE_START - 1)) | (get('range') > 0)
    dy = c['wdy'](V.obj_player_dy - 48 * get('flip_y'))
    cloud = all_(V.obj_player_dx > -16, ~(V.obj_player_dx > 16), ~(dy < -40), dy < 40)
    return c['onKind']('freezer', [when(body, damage()), when(active & cloud, [freeze_contact(c, V.obj_i)])])


def move_shell(c):
    shell = shell_row(c, V.icz_frozen_row)
    vx, vy = get('vx', shell), get('vy', shell)
    x, y = get('x', shell), get('y', shell)
    limit = x - V.camera_x
    knuckles = V.s3k_char.eq(CHAR['knuckles'])
    move = [
        when(any_(all_(vx > 0, limit > c['view']['halfWidth'] - 24),
                  all_(vx < 0, limit < 32 - c['view']['halfWidth'])), [put('vx', 0, shell)]),
        put('x', x + vx, shell), put('y', y + vy, shell), put('vy', vy - GRAVITY, shell),
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y - SHELL_RADIUS),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('y', y - V.s3k_sensor_distance, shell), put('state', 1, shell),
        ]),
    ]
    return [
        when(get('state', shell).eq(0), move),
        V.player_x.set(x - 4 * get('flip', shell) * knuckles), V.player_y.set(y - 2 * knuckles),
    ]


def _retained(row, _rows):
    return row['kind'] == SHELL


def _home_resets(c):
    return [
        when(c['rowIs']('freezer'), [put('timer', OFFSCREEN), put('range', 0), put('visible', 0)]),
        when(c['rowIs'](SHELL, MIST, SHARD), [put('visible', 0)]),
    ]


family = {
    'kinds': {178: 'freezer'},
    'initRow': _init_row,
    'childRows': _child_rows,
    'rowEach': _tick_freezer,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterEffects': _cycle_procedures,
    'machineryContact': capture,
    'homeResets': _home_resets,
    'retained': _retained,
}
