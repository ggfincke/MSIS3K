# zones/launch-base/objects/corkey.py
# patrol with corkey, spin its turret and fire its three laser beams

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, declare, floor, list_, procedure, when
from engine.objects.rows import all_, by_act, damage, get, hit_request, put, touch

KIND = 'corkey'
WAIT_FOR_VIEW, RESTORE, INITIALIZE, PATROL, FIRING, RELEASED = range(6)
NEW_TURRET, TRACK, SPIN, COOL = range(4)
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_laser': 'lbz-corkey-laser'}

# byte_8C92E: each wrap shortens the next pair until both last one tick
WIND_UP = [3] * 8
for hold in range(7, 0, -1):
    WIND_UP.extend([1] * hold + [3] * hold)
# the last wrap shows the cooldown pose on that same tick
SPIN_FRAMES = WIND_UP + [1, 3] * 15
SHOT_TICKS = tuple(len(WIND_UP) + 2 * wrap - 1 for wrap in (4, 5, 6))

# Animate_RawMultiDelay skips the first pair on entry. $F4 queues deletion and draws the last frame once more
BEAM_SCRIPTS = read_table('zones/launch-base/assets/tables/objects-corkey.json', 'BEAM_TIMINGS', tuple, 3)
BEAM_FRAMES = []
BEAM_STARTS = []
for script in BEAM_SCRIPTS:
    BEAM_STARTS.append(len(BEAM_FRAMES) + 1)
    for frame, delay in script[1:]:
        BEAM_FRAMES.extend([frame] * (delay + 1))
    BEAM_FRAMES.extend([script[-1][0], 0])


def _init_row(row, placement, act, **_):
    if row['kind'] == KIND:
        row.update(visible=0, width=8, top=8)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] != KIND:
        return
    body = len(rows)
    child = {**row, 'active': 0, 'enemy': 0, 'flip': 1, 'flip_y': 1}
    rows.append({**child, 'parent': body, 'subtype': 0, 'frame': 1, 'width': 8, 'top': 4})
    for shot, start in enumerate(BEAM_STARTS, 1):
        rows.append({**child, 'parent': body + 1, 'subtype': shot, 'range': start, 'width': 4, 'top': 40})


def _hide_children():
    # every body is immediately followed by its own turret and its three beam slots
    return [put('active', 0, V.obj_i + offset) for offset in range(1, 5)]


def _home(c):
    return [when(c['rowIs'](KIND), [
        put('visible', 0), put('is_target', 0), when(get('parent') > 0, [put('active', 0)]),
    ])]


def _respawn(c):
    def reset_body(row, number):
        if row['kind'] == KIND and not row['parent']:
            return when(get('active', number).eq(1), [
                V.obj_i.set(number), call('s3k_object_home'), *_hide_children(),
            ])
        return []

    return by_act(c['rows'], c['rowRanges'], reset_body)


def _choose_wait():
    return [call('s3k_random_number'), put('timer', V.s3k_rng_word % 64),
            when(get('timer') < 16, [put('timer', get('timer') + 48)])]


def _start_patrol():
    turret = V.obj_i + 1
    return [
        put('visible', 1), put('is_target', 1), put('state', PATROL),
        put('vx', 0 - get('flip')), put('range', get('subtype')),
        put('active', 1, turret), put('visible', 1, turret), put('state', NEW_TURRET, turret),
        put('x', get('x'), turret), put('y', get('y') - 12, turret), put('flip', 1, turret),
        put('flip_y', 1, turret), put('frame', 1, turret), call('lbz_choose_corkey_wait'),
    ]


def _patrol():
    return [put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', FIRING)], else_=[
        put('x', get('x') + get('vx')), put('range', get('range') - 1),
        when(get('range') < 0, [put('vx', 0 - get('vx')), put('range', (2 * get('subtype')) % 256)]),
    ])]


def _body():
    # the waiting sprite is 32 px wider on each edge. its render flag is consumed on the following object tick
    phase = V.lbz_corkey_phase
    dx = floor(get('x')) - floor(V.camera_native_x)
    dy = floor(0 - get('y')) - floor(0 - V.camera_native_y)
    in_view = all_(~(dx < -192), dx < 192, ~(dy < -144), dy < 144)
    column = floor(get('x') / 128) - floor((V.camera_native_x - 160 - 128) / 128)
    return [
        phase.set(get('state')),
        when(phase.eq(WAIT_FOR_VIEW) & in_view, [put('state', RESTORE)]),
        when(phase.eq(RESTORE), [put('state', INITIALIZE)]),
        when(phase.eq(INITIALIZE), _start_patrol()), when(phase.eq(PATROL), _patrol()),
        when(phase.eq(RELEASED), [call('lbz_choose_corkey_wait'), put('state', PATROL)]),
        when((phase > RESTORE) & ((column < 0) | (column > 5)), [
            call('s3k_object_home'), *_hide_children(),
        ]),
    ]


def _fire_beam(shot, offset):
    beam = V.obj_i + shot
    return [put('x', get('x') + offset, beam), put('y', get('y') - 84, beam),
            put('visible', 1, beam), put('active', 1, beam), put('timer', get('range', beam), beam),
            broadcast('sfx_laser')]


def _spin():
    tick = get('timer')
    return [put('timer', tick + 1), when(tick > len(SPIN_FRAMES), [
        put('state', COOL), put('timer', 7), put('frame', 2),
    ], else_=[
        put('frame', L.lbz_corkey_spin_frames[tick]),
        *[when(tick.eq(at), _fire_beam(shot, offset))
          for shot, (at, offset) in enumerate(zip(SHOT_TICKS, read_table('zones/launch-base/assets/tables/objects-corkey.json', 'BEAM_OFFSETS', tuple, 3), strict=True), 1)],
    ])]


def _turret():
    body = get('parent')
    phase = V.lbz_corkey_phase
    return [
        phase.set(get('state')),
        when(phase.eq(NEW_TURRET), [put('state', TRACK)]),
        when(phase.eq(TRACK), [
            put('x', get('x', body)), put('y', get('y', body) - 12 * get('flip_y', body)),
            put('flip', get('flip', body)), put('flip_y', get('flip_y', body)),
            when(get('state', body).eq(FIRING), [put('state', SPIN), put('timer', 0)]),
        ]),
        when(phase.eq(SPIN), [call('lbz_spin_corkey_turret')]),
        when(phase.eq(COOL), [put('timer', get('timer') - 1), when(get('timer') < 0, [
            put('state', TRACK), put('frame', 1), put('state', RELEASED, body),
        ])]),
    ]


def _beam():
    return [put('frame', L.lbz_corkey_beam_frames[get('timer')]), put('timer', get('timer') + 1),
            when(get('frame').eq(0), [put('active', 0), put('visible', 0)])]


def _step(c):
    parent = get('parent')
    return c['onKind'](KIND, [when(parent.eq(0), [call('lbz_corkey_patrol')], else_=[
        when(get('active', parent).eq(1) & get('visible', parent).eq(1), [
            when(get('subtype').eq(0), [call('lbz_aim_corkey_turret')], else_=[call('lbz_flash_corkey_beam')]),
        ], else_=[put('active', 0), put('visible', 0)]),
    ])])


def _contact(c):
    return c['onKind'](KIND, [when(get('active').eq(1) & get('visible').eq(1), [
        when(get('parent').eq(0), [when(touch(8, 8) | hit_request(), [
            when(c['attacking'](), [*_hide_children(), call('s3k_object_defeat')], else_=damage()),
        ])], else_=[when((get('subtype') > 0) & touch(4, 40), damage())]),
    ])])


def _declarations(_c):
    return [declare('lbz_corkey_phase'), {**list_('lbz_corkey_spin_frames', SPIN_FRAMES), 'name': 'Corkey turret frames'},
            {**list_('lbz_corkey_beam_frames', BEAM_FRAMES), 'name': 'Corkey beam frames'}]


def _procedures(_c):
    return [
        procedure('lbz_corkey_patrol', _body(), label='patrol with Corkey',
                  comment='Wait for the native camera before starting the patrol. Firing pauses the reversal timer.'),
        procedure('lbz_choose_corkey_wait', _choose_wait(), label='time the next laser',
                  comment='Use one draw from the shared random sequence. Values below 16 become 48 through 63.'),
        procedure('lbz_aim_corkey_turret', _turret(), label='follow Corkey and aim',
                  comment='The turret follows until signalled, then holds position until its eight-tick cooldown ends.'),
        procedure('lbz_spin_corkey_turret', _spin(), label='spin the laser turret',
                  comment='The turret accelerates, then fires on full-speed turns four, five and six.'),
        procedure('lbz_flash_corkey_beam', _beam(), label='flash the laser beam',
                  comment='Frame 7 is transparent and can still hurt. Zero marks the end of the beam.'),
    ]


family = {
    'kinds': {193: KIND}, 'enemies': [KIND], 'initRow': _init_row, 'childRows': _children, 'homeResets': _home,
    'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
    'rowEach': _step, 'enemyContact': _contact, 'respawnTail': _respawn,
}
