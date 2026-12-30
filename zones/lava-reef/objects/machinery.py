# zones/lava-reef/objects/machinery.py
# carry riders on the moving solids, open latched doors and write the crusher cuts

import struct

from engine.constants import ROOT
from engine.core.blocks import L, V, abs_, broadcast, call, floor, list_, math, named, repeat, sin, when
from engine.core.tables import read_table
from engine.objects.rows import damage, get, hit_request, near, on_screen, put, touch
from engine.player import knuckles, sidekick
from engine.player.characters import characters_live
from zones.lava_reef.manifest import manifest
from zones.lava_reef.world.world import CUTS, patch

TICK = V.stage_ticks
# LevelLoop increments the counter before Process_Sprites and runs OscillateNumDo afterwards
FRAME = TICK + 1
X, Y = get('home_x'), get('home_y')
SUB, TIMER, STATE = get('subtype'), get('timer'), get('state')
FLIP, INDEX = get('flip'), get('range')
STOOD = (V.grounded & V.obj_standing.eq(V.obj_i)) | (
    sidekick.passing() & V.s3k_p2_grounded & V.s3k_p2_obj_standing.eq(V.obj_i)
)
POWER = (floor(V.lrz_switches / INDEX) % 2).eq(1)
WALL_POWER = V.s3k_char.eq(2) | (V.s3k_p2_pass.eq(0) & V.s3k_super_active)
BREAKERS = ('rock', 'wall', 'crystal')
# whole px a side break or simultaneous rolling p2 contact moves this player to on the final substep
PUSH_TO = V.lrz_break_x
# breaker row owning PUSH_TO so platforms before it still see the unpushed move
BREAK_ROW = V.lrz_break_row
# 1: pending rock/crystal push drops glide when applied; 2: awaiting afterMotion or a later solid side
BREAK_FALL = V.lrz_break_fall


def tables(c):
    data = (ROOT / manifest['decoded'] / 'act1/Levels/Misc/sine.bin').read_bytes()
    tables = [list_('lrz_sine', list(struct.unpack('>320h', data)))]
    # RawAni_43196 compresses the smashing platform over 20 ticks after impact
    if c['live']('press'):
        frames = read_table('zones/lava-reef/assets/tables/objects-machinery.json', 'PRESS_FRAMES', list, 20)
        tables.append(list_('lrz_press_frames', frames))
    if c['live']('block'):
        tables.extend([named('lrz_osc', 0), named('lrz_osc_armed', 0)])
    if c['chars'] and any(c['live'](kind) for kind in BREAKERS):
        tables.append(list_('lrz_broken', []))
    return tables


def _clear_pending():
    return [PUSH_TO.set(0), BREAK_ROW.set(0), BREAK_FALL.set(0)]


def _dispose_broken(chars, *, note=None):
    row = V.obj_i
    body = when(L.lrz_broken.length > 0, [
        V.obj_n.set(1), repeat(L.lrz_broken.length, [
            row.set(L.lrz_broken[V.obj_n]),
            put('active', 0, row), put('state', 0, row),
            _drop_rider(V.obj_standing, V.grounded),
            when(V.s3k_sidekick > 0, [
                _drop_rider(V.s3k_p2_obj_standing, V.s3k_p2_grounded),
            ]) if chars else [],
            V.obj_n.change(1),
        ]),
        L.lrz_broken.clear(),
    ])
    if note is not None:
        text, alias = note
        body = body.note(text, alias=alias)
    return [body]


def settle_breaks(c):
    # afterPlayers disposes rows p1 broke from the side once p2 has resolved SolidObjectFull against them
    if not (characters_live(c['view']) and (c['has'](1) or c['has'](2))):
        return []
    return _dispose_broken(True, note=(
        'Keep rocks, crystals and walls Player 1 broke active until Player 2 finishes solid checks, '
        'then retire them and drop any standing riders before drawing.',
        'lrz-break-settle',
    ))


def reset(c):
    blocks = [V.lrz_osc.set(0), V.lrz_osc_armed.set(0)] if c['live']('block') else []
    if any(c['live'](kind) for kind in BREAKERS):
        blocks.extend(_clear_pending())
        if c['chars']:
            blocks.append(L.lrz_broken.clear())
    return blocks


def respawn(c):
    # OscillateNumInit restarts global block phase on retry; respawn has no closing motion pass
    blocks = [V.lrz_osc.set(0), V.lrz_osc_armed.set(1)] if c['live']('block') else []
    if any(c['live'](kind) for kind in BREAKERS):
        blocks.extend(_clear_pending())
        if c['chars']:
            blocks.extend(_dispose_broken(True))
    return blocks


def after_window(c):
    if not c['live']('block'):
        return []
    # OscillateNumDo runs after Process_Sprites and pauses while Player_1 is dead (routine >= 6)
    return [when(V.lrz_osc_armed.eq(0), [V.lrz_osc_armed.set(1)], else_=[
        when(V.s3k_dead.eq(0), [V.lrz_osc.change(1)]),
    ])]


def sine(angle):
    return L.lrz_sine[angle % 256 + 1]


def _press(c):
    if not c['live']('press'):
        return []
    stop = Y - SUB * 8
    return [
        when(STATE.eq(0), [
            # loc_43128 keeps fractional fall distance but passes only whole pixels to SolidObjectFull
            put('timer', TIMER - get('vy')), put('vy', get('vy') - 0.25), put('y', Y - floor(TIMER)),
            when(~(get('y') > stop), [
                put('y', stop), put('vy', 0), put('state', 1), put('timer', 30 + TIMER % 1).note(
                    'Keep the fractional fall distance through the 30-tick pause and return. '
                    'Only the whole pixels reset on impact.',
                    alias='lrz-press-remainder',
                ), put('vx', 1),
                when(on_screen(c, 64, 32), [broadcast('sfx_crash')]),
            ]),
        ], else_=[
            when(~(TIMER < 1), [
                put('timer', TIMER - 1), put('frame', L.lrz_press_frames[get('vx')]),
                when(~get('frame').eq(0), [put('vx', get('vx') + 1)]),
            ], else_=[
                when(get('y') < Y, [
                    put('y', get('y') + 1),
                    put('frame', 8 * (1 - floor(get('frame') / 8))),
                    when((FRAME % 32).eq(0), [broadcast('sfx_blast')]),
                ], else_=[put('state', 0), put('frame', 0), put('y', Y)]),
            ]),
        ]),
        put('top', 32 - (get('frame') % 8)),
    ]


def _chain(c):
    # loc_4A6F4 / off_4A890 / off_4A914: start each group at its placement phase on stream-in and reload
    head = V.obj_i - INDEX
    half, phase = V.obj_distance, V.obj_phase
    across, down = V.obj_ax, V.obj_ay
    height = half - 24
    spacing = half / (2 + 2 * SUB.eq(130))
    return [
        when(get('state', head).eq(0), [put('state', TICK + 1, head)]),
        half.set(248 + (SUB % 16) * 128).note(
            'Each 32-pixel bend takes two 22-tick steps, adding 24 ticks per half. '
            'Rotate the path halfway around for the return trip.',
            alias='lrz-chain-turns',
        ),
        phase.set((TICK + 1 - get('state', head) + INDEX * spacing * FLIP) % (2 * half)),
        across.set(32), down.set(phase % half - 12),
        # sub_4A818 starts each diagonal with a subpixel remainder rounding away from its start
        when(down < 32, [
            when(down < 10, [
                across.set(down + 12), down.set(math('ceiling', across * 10 / 22)),
            ], else_=[across.set(22 + math('ceiling', (down - 10) * 10 / 22))]),
        ]),
        when(down > height - 32, [
            when(down > height - 10, [
                across.set(height + 12 - down), down.set(height - floor(across * 10 / 22)),
            ], else_=[across.set(22 + floor((height - 10 - down) * 10 / 22))]),
        ]),
        when(phase < half, [
            put('x', X - across * FLIP), put('y', Y - down),
        ], else_=[
            put('x', X + across * FLIP), put('y', Y - height + down),
        ]),
        when((FRAME % 16).eq(0) & on_screen(c, 24, 24), [broadcast('sfx_chain_tick')]),
        # a newly streamed row starts at the chain origin. don't carry either rider by its spawn offset
        when(TIMER.eq(0) | ~TIMER.eq(TICK), [
            V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
        ]),
        put('timer', TICK + 1),
    ]


def _block():
    # loc_258D0..loc_25960: moves 1/2/4/5 read Oscillating_table+$0A/$1E (period 360), 3/6/7/8 run sub_25974 per row
    move = SUB % 16
    local = move.eq(3) | (move > 5)
    horiz = (move < 4) | move.eq(7)
    t, s, step = V.obj_distance, V.obj_ax, V.obj_ay
    rate = 2 * (1 + (move.eq(2) | move.eq(5)))
    mid = 32 * (1 + (move.eq(2) | move.eq(5)))
    limit = 95 + 32 * (move > 6)
    # a death stops this tick's OscillateNumDo, which after_window already counted. UpdateHUD's time over comes after it
    stopped = ~V.s3k_dead.eq(0) & ~V.s3k_death_cause.eq('time')
    return [
        when(move > 0, [
            when(local, [
                V.obj_ax.set(1 * (STATE.eq(0) & TIMER.eq(0) & get('vy').eq(0))),
                when(STATE.eq(0), [
                    put('vy', get('vy') + 4 / 256), put('timer', TIMER + get('vy')),
                    when(~(floor(TIMER) < limit), [put('state', 1)]),
                ], else_=[
                    put('vy', get('vy') - 4 / 256), put('timer', TIMER + get('vy')),
                    when(floor(TIMER) < limit, [put('state', 0)]),
                ]),
                V.obj_phase.set(floor(TIMER)),
                when(FLIP.eq(-1), [V.obj_phase.set(limit - V.obj_phase)]),
                V.obj_phase.change(0 - limit - 1),
                when(horiz, [put('x', X + V.obj_phase)], else_=[put('y', Y - V.obj_phase)]),
                when(V.obj_ax.eq(1), [V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y'))]),
            ], else_=[
                t.set((V.lrz_osc - stopped) % 360),
                when(t < 180, [
                    when(~(t > 90), [step.set(t * (t + 1) / 2)],
                         else_=[step.set(8100 - (180 - t) * (179 - t) / 2)]),
                ], else_=[
                    s.set(360 - t),
                    when(~(s > 90), [step.set(s * (s - 1) / 2)],
                         else_=[step.set(8100 - (180 - s) * (181 - s) / 2)]),
                ]),
                V.obj_phase.set((floor((128 + rate * step) / 256) - mid) * FLIP),
                when(horiz, [put('x', X + V.obj_phase)], else_=[put('y', Y - V.obj_phase)]),
                when(TIMER.eq(0) | ~TIMER.eq(V.lrz_osc), [
                    V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
                ]),
                put('timer', V.lrz_osc + 1),
            ]),
        ]),
    ]


def _drop_rider(standing, grounded):
    return when(standing.eq(V.obj_i), [standing.set(0), grounded.set(0)])


def _collapse(c, kind):
    crust = kind in ('crust', 'crusher-bridge')
    release = [
        _drop_rider(V.obj_standing, V.grounded),
        when(sidekick.passing(), [
            _drop_rider(V.s3k_p2_obj_standing, V.s3k_p2_grounded),
        ]) if c['chars'] else [],
    ]
    # FragmentsDrawAndPlaySfx / loc_39E08 clear the layout respawn bit; keep active=1 so streaming out reloads.
    # crusher-bridge is dynamically spawned once (respawn_addr 0), so it retires permanently on active=0
    retire = ([put('active', 0), put('visible', 0), put('is_platform', 0)] if kind == 'crusher-bridge'
              else [put('state', 4), put('visible', 0), put('is_platform', 0)])
    done = (get('y') < Y - 256) | ~on_screen(c, 64, 64) if kind == 'crusher-bridge' else get('y') < Y - 256
    return [
        when(STATE.eq(2), [
            put('timer', TIMER - 1),
            when(TIMER.eq(0), [put('state', 3), put('is_platform', 0), *release]),
        ]),
        # loc_39CA8 / loc_2095E check for zero before decrementing
        when(STATE.eq(1), [
            when(TIMER.eq(0), [
                put('state', 2), put('timer', 42 if crust else 24).note(
                    'One costume stands in for the fragments. Drop it when the last piece falls. '
                    'On narrow bridges each rider loses support as their own column falls.',
                    alias='lrz-collapse-' + kind,
                ), broadcast('sfx_collapse'),
            ], else_=[put('timer', TIMER - 1)]),
        ]),
        when(STATE.eq(0) & get('visible'), [
            put('is_platform', 1),
            when(STOOD, [put('state', 1), put('timer', 8 + SUB % 16 * 16)]),
        ]),
        when(STATE.eq(3), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0.21875),
            when(done, retire),
        ]),
    ]


def _bridge_threshold(row):
    # Check_CollapsePlayerRelease reads byte_20E85 at the mirrored 16 px column
    col = V.obj_ax
    return [
        col.set(floor(V.player_x) - get('home_x', row) + 32),
        when((col < 0) | ~(col < 64), [col.set(24)], else_=[
            when(get('flip', row).eq(-1), [col.set(64 - col)]),
            when(col.eq(64), [col.set(2)], else_=[col.set(floor(col / 16) * 6)]),
        ]),
    ]


def _bridge_contact():
    return [when(STATE.eq(2) & V.obj_standing.eq(V.obj_i), [
        *_bridge_threshold(V.obj_i),
        when(~(TIMER > V.obj_ax), [V.obj_standing.set(0), V.grounded.set(0)]),
    ])]


def top_contact(c, normal, land):
    row = V.obj_platform_row
    kinds = [kind for kind in ('bridge', 'escape-bridge') if c['live'](kind)]
    if kinds:
        # adjacent bridges meet at the exact 64 px edge. once one breaks only its current riders can stay
        riding = V.obj_standing.eq(row) & V.s3k_step_was_grounded
        supported = (get('state', row) < 2) | (riding & (get('timer', row) > V.obj_ax))
        normal = when(c['rowIs'](*kinds, index=row), [
            *_bridge_threshold(row),
            when((V.obj_ax < 24) & supported, [normal], else_=[
                when(V.obj_standing.eq(row), [V.obj_standing.set(0)]),
            ]),
        ], else_=[normal])
    if not any(c['live'](kind) for kind in BREAKERS):
        return normal
    # on early substeps keep player_x for slopes, let platforms before the breaker run unpushed,
    # allow later tops over the push and defer their solid_box. on the final substep apply the push
    # at the breaker's own row so earlier solids saw the unpushed move and later solids see the push
    pushed_off = ~(abs_(PUSH_TO + V.player_x % 1 - get('x', row)) < get('width', row) + V.collision_radius)
    after_break = (PUSH_TO > 0) & (V.step_index < V.step_count) & (row > BREAK_ROW)
    p1_broken = (
        V.s3k_p2_pass.eq(0) & c['rowIs'](*BREAKERS, index=row) & get('state', row).eq(1)
        if c['chars'] else None
    )
    return [
        when(PUSH_TO > 0, [
            when(V.step_index < V.step_count, [
                when(row.eq(BREAK_ROW), [row.set(0)], else_=[
                    when((row > BREAK_ROW) & pushed_off, [row.set(0)]),
                ]),
            ], else_=[
                when(~(row < BREAK_ROW), [
                    when(row.eq(BREAK_ROW), [row.set(0)]),
                    *_apply_push(c['chars']),
                ]),
            ]),
        ]).note(
            'Wait until the final substep and the breaker row to move a player who broke through a '
            'solid, so slopes and earlier solids still see the full move while later solids see the push.',
            alias='lrz-break-clear',
        ),
        *([when((row > 0) & p1_broken, [row.set(0)])] if p1_broken is not None else []),
        when(row > 0, [normal]),
        when(after_break, [row.set(0)]),
    ]


def _crusher():
    west = SUB.eq(2)
    return [
        when((west & V.lrz_west) | (~west & V.lrz_east), [put('active', 0)]),
        when(near(192, 144) & STATE.eq(0) & get('active'), [put('state', 1), broadcast('sfx_big_rumble')]),
        when(STATE.eq(1), [
            put('timer', TIMER + 1), V.lrz_shake.set(3),
            put('y', Y + 1 - 2 * (TIMER % 2)),
            when((TIMER % 16).eq(0), [broadcast('sfx_big_rumble')]),
            when(TIMER.eq(180), [
                when(west, [V.lrz_west.set(1), *patch(1, CUTS['west'])],
                     else_=[V.lrz_east.set(1), *patch(1, CUTS['east'])]),
                V.lrz_shake.set(0), broadcast('sfx_collapse'), put('active', 0),
            ]),
        ]),
    ]


def _elevator():
    # loc_42F78 accumulates both riders' spin-dash push into vy, clamps at both stops, then ticks art and sfx
    travel = (SUB % 128) * 8
    top = Y + travel * FLIP.eq(-1)
    return [
        when(TIMER.eq(0), [
            put('timer', 1), put('y', Y - 32 * (SUB > 127) * FLIP), V.obj_new_y.set(get('y')),
        ]),
        when(~sidekick.passing(), [put('vx', 0)]),
        when(~get('vy').eq(0), [
            put('y', get('y') + get('vy')),
            when(get('y') > top, [put('y', top), put('vy', 0)]),
            when(~(get('y') > top - travel), [put('y', top - travel), put('vy', 0)]),
            when(~get('vy').eq(0), [
                when((FRAME % 4).eq(0), [put('frame', (get('frame') + 1 + (get('vy') < 0)) % 3)]),
                when((FRAME % 16).eq(0), [broadcast('sfx_conveyor_platform')]),
            ]),
            put('vy', 0),
        ]),
    ]


def _gate():
    # loc_42A68 triggers on Player_1 at x >= home_x + 80 and y_down - home_y_down in [64, 192)
    return [
        when(STATE.eq(0) & ~(V.player_x < X + 80) & ~(V.player_y > Y - 64) & (V.player_y > Y - 192), [
            put('state', 1), broadcast('sfx_big_rumble'),
        ]),
        when(STATE.eq(1) & (TIMER < 64), [
            put('timer', TIMER + 1),
            put('y', Y - floor(sine(TIMER) / 2)),
            when((FRAME % 16).eq(0), [broadcast('sfx_big_rumble')]),
            when(TIMER.eq(64), [V.lrz_shake.set(0)], else_=[V.lrz_shake.set(2)]),
        ]),
    ]


def _plank():
    # Obj_TensionBridge: parent tracks the rider plank and sag depth (0..64 by +-4), children mirror byte_38E2A
    parent = V.obj_i - INDEX
    p1_on = V.grounded & ~(V.obj_standing < V.obj_i) & (V.obj_standing < V.obj_i + SUB)
    p2_on = (sidekick.passing() & V.s3k_p2_grounded & ~(V.s3k_p2_obj_standing < V.obj_i)
             & (V.s3k_p2_obj_standing < V.obj_i + SUB))
    rider = get('state', parent)
    partner = V.s3k_p2_obj_standing - V.obj_i
    dip = V.obj_ax
    shape = V.obj_ay
    # BridgeBendData samples a quarter turn with an 8.8 step, ending at $FF. sub_38CC2 adds one
    def bend(distance, length):
        return shape.set(sine(floor(distance * floor(16384 / length) / 256)) + 1)

    return [
        when(INDEX.eq(0), [
            when(p1_on, [put('state', V.obj_standing - V.obj_i)]),
            when(p2_on, [
                put('state', STATE + (STATE < partner) - (STATE > partner)),
            ]),
            when(p1_on | p2_on, [
                when(TIMER < 64, [put('timer', TIMER + 4)]),
            ], else_=[when(TIMER > 0, [put('timer', TIMER - 4)])]),
        ]),
        when(get('timer', parent) > 0, [
            when(rider < SUB / 2, [dip.set(2 * (rider + 1))], else_=[dip.set(2 * (SUB - rider))]),
            when(INDEX.eq(rider), [shape.set(256)], else_=[
                when(INDEX < rider, [bend(INDEX + 1, rider + 1)], else_=[bend(SUB - INDEX, SUB - rider)]),
            ]),
            put('y', Y - floor(dip * shape * sine(get('timer', parent)) / 65536)),
        ], else_=[put('y', Y)]),
    ]


def _momentary(held, off_frame, on_frame, clear_flag=None):
    return [
        when(held, [
            when(STATE.eq(0), [
                put('state', 1), when(~POWER, [V.lrz_switches.change(INDEX), broadcast('sfx_switch')]),
            ]),
            put('frame', on_frame),
            *([put(clear_flag, 0)] if clear_flag else []),
        ], else_=[
            when(STATE.eq(1), [
                put('state', 0), when(POWER, [V.lrz_switches.change(0 - INDEX)]),
            ]),
            put('frame', off_frame),
        ]),
    ]


def motion(c):
    on = c['onKind']
    door = [
        when(STATE.eq(0) & POWER, [put('state', 1), broadcast('sfx_door_open')]),
        when(STATE.eq(1) & (TIMER < 64), [put('timer', TIMER + 1)]),
        put('y', Y + floor(sine(TIMER) / 4)),
    ]
    return [
        on('block', _block()), on('chain', _chain(c)), on('press', _press(c)), on('elevator', _elevator()),
        on('door', door), on('cold-door', door), on('gate', _gate()),
        *[on(kind, _momentary(STOOD, 0, 1)) for kind in ('button', 'cold-button')],
        on('switch', _momentary(get('contact_face').eq(1), 0, 1, 'contact_face')),
        on('cold-switch', _momentary(get('contact_face').eq(1), 2, 4, 'contact_face')),
        on('trigger', [when(POWER, [put('active', 0)])]),
        *[on(name, _collapse(c, name)) for name in ('bridge', 'crust', 'escape-bridge')],
        on('sink', [
            when(STOOD & (TIMER < 64), [put('timer', TIMER + 1)]),
            when(~STOOD & (TIMER > 0), [put('timer', TIMER - 1)]), put('y', Y - floor(sine(TIMER) / 8)),
        ]),
        on('plank', _plank()),
        on('crusher', _crusher()),
        on('drill', [
            put('visible', get('active', get('parent'))),
            put('y', Y + get('state', get('parent')) * 8 * sin(TICK * 24 + INDEX * 90)),
        ]),
        on('crusher-bridge', [
            put('visible', 1 * get('timer', get('parent')).eq(180)),
            put('is_platform', 1 * (get('visible') & (STATE < 3))),
            when(get('visible') & STATE.eq(0), [put('state', 1), put('timer', 8)]),
            *_collapse(c, 'crusher-bridge'),
        ]),
        on('scenery', [
            when(SUB.eq(3), [put('frame', 11 + floor(TICK / 5) % 3)],
                 else_=[put('frame', 9 + floor(TICK / 8) % 2)]),
        ]),
        on('turbine', [
            put('frame', 5 * SUB + floor(FRAME / 2) % 4),
            when(SUB.eq(0) & (FRAME % 16).eq(0) & on_screen(c, 16, 48), [broadcast('sfx_fan_large')]),
        ]),
    ]


def release_partner(standing, grounded):
    # sub_1FF1E frees the other player too. the swap only allows writes to their record outside physics_tick
    kind = get('kind', standing)
    breakable = kind.eq('rock') | kind.eq('crystal') | kind.eq('wall')
    return when((standing > 0) & get('active', standing).eq(0) & breakable, [standing.set(0), grounded.set(0)])


def _shatter(*, defer=False):
    dispose = [
        when(V.s3k_sidekick > 0, [
            when(V.s3k_p2_pass.eq(0), [put('state', 1)], else_=[put('active', 0)]),
            L.lrz_broken.append(V.obj_i),
        ], else_=[put('active', 0)]),
    ] if defer else [put('active', 0)]
    return [
        _drop_rider(V.obj_standing, V.grounded),
        *dispose, V.obj_effect_type.set(4), call('s3k_spawn_effect'), broadcast('sfx_collapse'),
        when(hit_request(), [V.hit_request.set(0), V.vy.set(4)]),
    ]


def _apply_push(chars):
    # sub_1FE34 / sub_2165A move whole pixels, so the fraction stays, and copy the pre-solid x_vel to ground_vel.
    # defer knuckles' rock/crystal glide-to-fall until afterMotion so a same-substep floor landing enters slide first
    keep = [when(BREAK_FALL.eq(1), [
        when(V.s3k_char.eq(2) & V.s3k_char_state.eq(1), [BREAK_FALL.set(2)], else_=[BREAK_FALL.set(0)]),
    ])] if chars else []
    return [
        V.player_x.set(PUSH_TO + V.player_x % 1), V.ground_speed.set(V.vx), V.s3k_push_side.set(0),
        PUSH_TO.set(0), BREAK_ROW.set(0), *keep,
    ]


def _finish_break(chars):
    return [
        when(PUSH_TO > 0, _apply_push(chars)),
        when(V.grounded | ~V.ground_speed.eq(0), [V.ground_speed.set(V.vx)]),
        *([when(BREAK_FALL > 0, [knuckles.wall_break()])] if chars else []),
        BREAK_FALL.set(0),
    ]


def physics_zone(view):
    # one player's tick finishes before the other's starts, so the pushed spot needs no second copy
    return {
        'state': {'lrz_break_x': 0, 'lrz_break_row': 0, 'lrz_break_fall': 0},
        'shared': ['lrz_break_x', 'lrz_break_row', 'lrz_break_fall'],
        'releases': {'kill': _clear_pending(), 'reset': _clear_pending()},
        'afterMotion': [
            when((PUSH_TO > 0) | (BREAK_FALL > 0), _finish_break(characters_live(view))).note(
                'Breaking a rock or wall from the side leaves the player 4 pixels outside it. '
                'If Knuckles is still gliding after a rock or crystal break, drop him into a glide fall.',
                alias='lrz-break-push',
            ),
        ],
    }


def side_contact(c):
    # loc_215B2 / loc_1FD08 read pre-solid x velocity. only p1's fire shield skips pushing.
    # the solid runs after the whole move, so an early substep only marks the push for the final substep
    row = V.obj_platform_row
    pushing = V.grounded | (V.s3k_p2_pass.eq(0) & V.obj_shield.eq(5))
    into = (get('x', row) - V.player_x) * V.vx > 0
    roll = V.rolling & pushing & into & ~(abs_(V.vx) < 4.5)
    side = 2 * (V.player_x > get('x', row)) - 1
    edge = get('width', row) + V.collision_radius
    reach = edge + 4

    def burst(drops_glide):
        return [
            PUSH_TO.set(get('x', row) + side * reach), BREAK_ROW.set(row),
            *([BREAK_FALL.set(1)] if drops_glide and c['chars'] else []),
            when(~(V.step_index < V.step_count), _apply_push(c['chars'])),
            # the effect spawner reads obj_i, while the solid sweep walks obj_platform_row
            V.obj_phase.set(V.obj_i), V.obj_i.set(row), *_shatter(defer=c['chars']), V.obj_i.set(V.obj_phase),
            row.set(0),
        ]

    # loc_215F4 / loc_1FDA4: when p1 already broke this solid, a grounded rolling p2 keeps SolidObjectFull's
    # edge correction while restoring pre-solid x_vel and clearing Status_Push without shattering again
    p2_keep_roll = [
        PUSH_TO.set(get('x', row) + side * edge), BREAK_ROW.set(row),
        when(~(V.step_index < V.step_count), _apply_push(c['chars'])),
    ]
    intact = get('state', row).eq(0) if c['chars'] else None
    blocks = []
    if c['live']('switch') or c['live']('cold-switch'):
        blocks.append(when(c['rowIs']('switch', 'cold-switch', index=row), [put('contact_face', 1, row)]))
    breakers = [kind for kind in BREAKERS if c['live'](kind)]
    if c['chars'] and breakers:
        # loc_1E06E subtracts whole pixels even when p2 stops. airborne contacts clear Status_Push
        blocks.append(when(V.s3k_p2_pass.eq(1) & c['rowIs'](*breakers, index=row) & get('state', row).eq(1), [
            when(V.grounded & V.rolling, p2_keep_roll, else_=[
                when(~(side * V.vx > 0), [V.vx.set(0), V.ground_speed.set(0)]),
                V.s3k_push_side.set((0 - side) * V.grounded), V.homing_active.set(0),
                V.player_x.set(get('x', row) + side * edge + V.player_x % 1),
            ]),
            row.set(0),
        ]))
    if c['live']('wall'):
        # sub_2165A preserves knuckles' glide flag on lrz walls
        cond = c['rowIs']('wall', index=row) & (WALL_POWER | roll)
        blocks.append(when(intact & cond if intact is not None else cond, burst(False)))
    if c['live']('rock'):
        # sub_1FE34 drops knuckles out of glide on rocks and crystals
        cond = c['rowIs']('rock', index=row) & (get('subtype', row) % 16).eq(4) & (WALL_POWER | roll)
        blocks.append(when(intact & cond if intact is not None else cond, burst(True)))
    if c['live']('crystal'):
        cond = c['rowIs']('crystal', index=row) & V.s3k_char.eq(2)
        blocks.append(when(intact & cond if intact is not None else cond, burst(True)))
    if c['chars'] and breakers:
        # a later solid taking a side push after an airborne rock/crystal break sees the post-break fall
        blocks.append(when(
            BREAK_FALL.eq(2) & (get('active', row) > 0) & ~V.grounded,
            [knuckles.wall_break(), BREAK_FALL.set(0)],
        ))
    return blocks


def _press_switch(frame):
    return [
        when(STATE.eq(0), [
            put('state', 1), when(~POWER, [V.lrz_switches.change(INDEX), broadcast('sfx_switch')]),
        ]),
        put('frame', frame),
    ]


def _elevator_contact(engaged):
    # sub_4301C locks a player only when spin-dashing; rolling keeps the lock while decelerating toward 0
    speed = V.obj_phase
    engaged_now = V.grounded & V.obj_standing.eq(V.obj_i) & ((V.spin_charge > 0) | V.rolling)
    return [
        when(get(engaged).eq(0), [
            when(V.grounded & V.obj_standing.eq(V.obj_i) & (V.spin_charge > 0), [
                put(engaged, 1), V.player_x.set(get('x')),
            ]),
        ], else_=[
            when(engaged_now, [
                V.player_x.set(get('x')),
                when(abs_(V.ground_speed) < 0.25, [V.ground_speed.set(0)],
                     else_=[V.ground_speed.change(0.25 - 0.5 * (V.ground_speed > 0))]),
                speed.set(1),
                when(V.spin_charge > 8, [speed.set(V.spin_charge / 8)]),
                when(speed > 2, [speed.set(2)]),
                put('vy', get('vy') + V.facing * speed),
            ], else_=[put(engaged, 0), V.vx.set(0)]),
        ]),
    ]


def contact(c):
    on = c['onKind']
    dx, dy = V.obj_player_dx, V.obj_player_dy
    return [
        *[on(kind, [when(V.grounded & V.obj_standing.eq(V.obj_i), _press_switch(1))])
          for kind in ('button', 'cold-button')],
        on('switch', [when(get('contact_face').eq(1), _press_switch(1))]),
        on('cold-switch', [when(get('contact_face').eq(1), _press_switch(4))]),
        on('trigger', [when((touch(16, 16) & c['attacking']()) | hit_request(), [
            when(~POWER, [V.lrz_switches.change(INDEX)]),
            put('active', 0), V.vx.set(0 - V.vx), V.vy.set(0 - V.vy),
            V.obj_effect_type.set(4), call('s3k_spawn_effect'), broadcast('sfx_break'), V.hit_request.set(0),
        ])]),
        *[on(kind, _bridge_contact()) for kind in ('bridge', 'escape-bridge')],
        # sub & 15 == 0 rocks stay permanently solid; 4 breaks on side contact, 8 breaks from underneath (loc_1FF48)
        on('rock', [when(STATE.eq(0) & ((SUB % 16).eq(4) | (SUB % 16).eq(8)) & hit_request(), _shatter())]),
        on('crystal', [when(STATE.eq(0) & V.s3k_char.eq(2) & hit_request(), _shatter())]),
        on('wall', [when(STATE.eq(0) & WALL_POWER & hit_request(), _shatter())]),
        on('ramp', [when(
            V.grounded & V.obj_controlled.eq(0) & (dx > -16) & ~(dx > 16)
            & ~(dy < -20) & ~(dy > 32) & ~(V.vx * FLIP < 4), [
                V.vx.change(4 * FLIP), V.vy.set(7), V.grounded.set(0), V.s3k_ground_attached.set(0),
                V.obj_standing.set(0), V.ground_speed.set(1 / 256), V.rolling.set(0), V.s3k_jumping.set(0),
            ],
        )]),
        on('elevator', [when(V.s3k_p2_pass, _elevator_contact('vx'), else_=_elevator_contact('state'))]),
        on('turbine', [when(SUB.eq(1) & touch(4, 40), damage())]),
    ]
