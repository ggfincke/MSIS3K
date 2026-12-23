# zones/hydrocity/bosses/big_shaker.py
# big shaker: dive & propeller cycles, whirlpool capture, bubbles, contacts and reset over the shared object table

from engine.core.tables import read_table
from typing import TypedDict

from engine.core.animate import flicker
from engine.core.blocks import L, V, broadcast, call, declare, eq, floor, list_, math, procedure, repeat, scalar, when
from engine.objects.end_sign import song_fade
from engine.objects.rows import abs_, all_, any_, damage, get, near, put
from engine.objects.runtime import define_block, is_site, number_param
from engine.player.physics import boss_hit, carried_tick
from zones.hydrocity.game import SIGN

BOSS_TWIST = read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'BOSS_TWIST', list, 128)
# a rocket's & its flame's mapping frame, and the flame's byte_48A5C offset, by the rocket's sixteenth of a turn (vy/16)
# * the frames are strings because turbowarp keeps a literal that names a costume (boostgauge's '0'-'131') a string,
# so the frame literals these tables replaced wrote strings & the row traces stay identical
TWIST_TABLES = {
    'hcz_boss_frame_rocket': [str(n) for n in read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'ROCKET_FRAMES', list, 16)],
    'hcz_boss_frame_flame': [str(n) for n in read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'FLAME_FRAMES', list, 16)],
    'hcz_boss_offset': read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'FLAME_OFFSETS', list, 16),
}
# big shaker's eight dives: how many floor sweeps each takes, and the dives that start on the left at 14016 (the rest
# start on the right at 14208)
DIVE_COUNTS = read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'DIVE_COUNTS', list, 8)
LEFT_DIVES = read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'LEFT_DIVES', list, 4)


def _sin(n):
    return math('sin', n)


def _cos(n):
    return math('cos', n)


def _boss_state(state, timer=0):
    return [put('state', state), put('timer', timer)]


# sub_48874's sway: outside the |dx| <= 3 centre band the pull turns a carried object back to the centre (+$40 left of
# it, -$40 right); inside it pushes on through, +$40 while x_vel >= 0 & -$40 while it is negative, so each pass swings
# wider until |dx| > $70 zeroes x_vel; true where the step is +$40
def _sway_right(dx, vx):
    return (dx < -3) | (~(abs_(dx) > 3) & ~(vx < 0))


# a rocket hurts while it fires (loc_6A384's collision $8B, its states 3 & 4); row None is the current row
def rocket_fires(row=None):
    return any_(get('state', row).eq(3), get('state', row).eq(4))


# a bubble pool slot's column, the slot hcz_boss_bubble_row names
def _bubble_get(name):
    return get(name, V.hcz_boss_bubble_row)


def _bubble_put(name, value):
    return put(name, value, V.hcz_boss_bubble_row)


class BossRows(TypedDict):
    """The row numbers big shaker's procedures name, 0 where a build holds no such row."""

    body: int
    # the rockets, flames, engine, propeller & debris
    children: list[int]
    # the propeller the bubble pool circles
    propeller: int
    first_bubble: int


# objects.py builds the shared rows; the boss owns its state, its twist table and every hcz_boss_* procedure
# * the bubble pool & the shared boss state serve act 2's screw mobile too, so a build without act 1 keeps only those
def create_hydro_boss(*, rows, boss: BossRows, view, acts, attacking=None):
    boss_row, boss_children = boss['body'], boss['children']
    boss_propeller, first_boss_bubble = boss['propeller'], boss['first_bubble']
    big_shaker = 1 in acts
    declarations = [
        list_('hcz_boss_twist', BOSS_TWIST), *(list_(id, items) for id, items in TWIST_TABLES.items()),
    ] if big_shaker else []
    # * the bubble pool swirls around the anchor row, set on reset so each act's boss can own the pool
    declarations.append({**declare('hcz_boss_bubble_anchor', boss_propeller), 'name': 'hcz_boss_bubble_anchor'})
    # the engine declares the boss vocabulary (engine/objects/kinds.py BOSS_STATE) right before these
    shaker_scalars = ['hcz_boss_child_phase', 'hcz_boss_child_speed', 'hcz_boss_child_target', 'hcz_boss_offset_x',
                      'hcz_boss_offset_y'] if big_shaker else []
    declarations.extend(scalar(id) for id in [
        'obj_boss_hit', 'hcz_boss_player_vx', 'hcz_boss_cycle', 'hcz_boss_dives', 'hcz_boss_sweep', *shaker_scalars,
        'hcz_boss_bubble_row', 'hcz_boss_bubble_batch', 'hcz_boss_bubble_dx', 'hcz_boss_bubble_dy',
    ])
    # big shaker's hit points, which each objects_reset starts w/ (the boss slot's hp) as s3k_boss_reset does
    hp = 6
    procedures = []

    def proc(id, body):
        procedures.append(procedure(id, body))

    def boss_open():
        return any_(get('state', boss_row) < 11, get('state', boss_row) > 13)

    # the pool's thirty slots in turn, each step moving to the next
    def each_bubble(body):
        return [V.hcz_boss_bubble_row.set(first_boss_bubble),
                repeat(30, [*body, V.hcz_boss_bubble_row.change(1)])]

    proc('hcz_boss_bubble_reset', [
        V.hcz_boss_bubble_batch.set(0), *each_bubble([
            _bubble_put('active', 0), _bubble_put('visible', 0), _bubble_put('state', 0), _bubble_put('timer', 0),
            _bubble_put('frame', 22), _bubble_put('vx', 0), _bubble_put('vy', 0),
        ]),
    ])
    # deterministic offsets retain loc_484A0's signed-byte x and six-bit y ranges
    # the source is reference/s3k/skdisasm/s3.asm
    proc('hcz_boss_bubble_spawn', [
        V.hcz_boss_bubble_batch.set(1), *each_bubble([
            V.hcz_boss_bubble_dx.set(((V.hcz_boss_bubble_row - first_boss_bubble) * 73 + V.hcz_boss_cycle * 29) % 256
                                     - 128),
            V.hcz_boss_bubble_dy.set(((V.hcz_boss_bubble_row - first_boss_bubble) * 19 + V.hcz_boss_cycle * 7) % 64
                                     - 8),
            _bubble_put('x', get('x', V.hcz_boss_bubble_anchor) + V.hcz_boss_bubble_dx),
            _bubble_put('y', get('y', V.hcz_boss_bubble_anchor) - V.hcz_boss_bubble_dy),
            _bubble_put('subtype', V.hcz_boss_bubble_dy % 4), _bubble_put('frame', _bubble_get('subtype')),
            _bubble_put('state', 1), _bubble_put('timer', 32), _bubble_put('vx', 0), _bubble_put('vy', 0),
            _bubble_put('active', 1), _bubble_put('visible', 1),
        ]),
    ])
    proc('hcz_boss_bubble_fade', [
        V.hcz_boss_bubble_batch.set(0), *each_bubble([
            when(_bubble_get('active') > 0, [_bubble_put('state', 3), _bubble_put('timer', 32)]),
        ]),
    ])
    # sub_48874 in reference/s3k/skdisasm/s3.asm carries bubbles with the same pull as sonic; objects.py calls it for
    # bubble rows only
    fading = any_(get('state').eq(1), get('state').eq(3))
    proc('hcz_boss_bubble_motion', [
        when(any_(V.obj_boss_defeated, ~V.obj_boss_started), [put('active', 0), put('visible', 0)], else_=[
            V.hcz_boss_bubble_dx.set(get('x') - get('x', V.hcz_boss_bubble_anchor)),
            when(abs_(V.hcz_boss_bubble_dx) > 112, [put('vx', 0)]),
            when(_sway_right(V.hcz_boss_bubble_dx, get('vx')), [put('vx', get('vx') + 0.25)],
                 else_=[put('vx', get('vx') - 0.25)]),
            put('x', get('x') + get('vx')), V.hcz_boss_bubble_dy.set(get('y') - get('y', V.hcz_boss_bubble_anchor)),
            when(V.hcz_boss_bubble_dy > 16, [put('y', get('y') - 0.5)]),
            when(V.hcz_boss_bubble_dy < -16, [put('y', get('y') + 0.5)]),
            put('frame', get('subtype')),
            when(fading, [
                put('timer', get('timer') - 1), when(flicker(view, get('timer')).eq(1), [put('frame', 22)]),
                when(get('timer') < 1, [when(get('state').eq(1), [put('state', 2), put('frame', get('subtype'))],
                                             else_=[put('active', 0), put('visible', 0), put('state', 0),
                                                    put('frame', 22)])]),
            ]),
        ]),
    ])
    if big_shaker:
        proc('hcz_boss_release', [
            when(V.obj_boss_controlled, [
                V.obj_boss_controlled.set(0), V.obj_boss_capture_cooldown.set(32), V.player_pose.set('fall'),
                V.obj_player_pose.set(''), V.grounded.set(0), V.vx.set(V.hcz_boss_player_vx), V.vy.set(0),
            ]),
        ])

    # every boss row back at its home, the debris parked
    def reset_row(row, active):
        return [
            put('x', get('home_x', row), row), put('y', get('home_y', row), row),
            put('frame', get('home_frame', row), row), put('state', 0, row), put('timer', 0, row),
            put('cooldown', 0, row), put('vx', 0, row), put('vy', 0, row), put('visible', 0, row),
            put('active', active, row),
        ]

    home = None
    if big_shaker and is_site(view):
        home = define_block('hcz_reset_shaker_row',
                            ['reset shaker row', number_param('row', key='r'), 'active', number_param('active', key='a')],
                            reset_row)
        procedures.append(home)

    def row_home(row):
        active = 0 if rows[row - 1]['kind'] == 'boss-debris' else 1
        return home.call(row, active) if home else reset_row(row, active)

    # physics_reset's camera_reset ran under big shaker's arena lock, so a respawn that drops the lock takes the camera
    # back to sonic at once (the act switch clears the lock first); an act 2 build never sets it
    camera_unlock = (when(V.s3k_boss_camera_lock, [V.s3k_boss_camera_lock.set(0), call('camera_reset')]) if big_shaker
                     else V.s3k_boss_camera_lock.set(0))
    proc('s3k_boss_reset', [
        call('hcz_boss_bubble_reset'), V.hcz_boss_bubble_anchor.set(boss_propeller) if big_shaker else [],
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_hit.set(0), V.obj_boss_hp.set(6),
        V.obj_boss_phase.set(0), V.obj_boss_controlled.set(0), V.obj_boss_capture_cooldown.set(0),
        V.hcz_boss_cycle.set(0), V.hcz_boss_dives.set(0), V.hcz_boss_sweep.set(4),
        camera_unlock,
        [row_home(row) for row in ([boss_row, *boss_children] if big_shaker else [])],
    ])
    if not big_shaker:
        return {'declarations': declarations, 'procedures': procedures, 'hp': hp}

    # the source picks a fixed eight-entry dive pattern, then changes to the separate propeller cycle
    proc('hcz_boss_choose_dive', [
        [when((V.hcz_boss_cycle % 8).eq(i), [
            put('x', 14016 if i in LEFT_DIVES else 14208), V.hcz_boss_sweep.set(4 if i in LEFT_DIVES else -4),
            V.hcz_boss_dives.set(count),
        ]) for i, count in enumerate(DIVE_COUNTS)],
        V.hcz_boss_cycle.change(1), put('y', get('origin_y')), *_boss_state(6), broadcast('sfx_boss_roll'),
    ])
    procedures.append(procedure('hcz_boss_motion', [
        _big_shaker_motion(acts, rows, boss_children),
        _rocket_motion(view, boss_row, boss_open),
        _flame_motion(),
        _engine_motion(boss_row),
        _propeller_motion(boss_row),
        when(V.obj_current_kind.eq('boss-debris'), [
            put('timer', get('timer') - 1), put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            put('vy', get('vy') - 0.125), when(get('timer') < 1, [put('active', 0)]),
        ]),
    ]))
    proc('hcz_boss_player_tick', [
        # the capture dropped his moves & the whirlpool holds him in the water (in_water 1), so nothing is cleared & no
        # water test runs
        when(any_(V.hurt_active, V.obj_boss_defeated, ~get('state', boss_row).eq(12)), [call('hcz_boss_release')],
             else_=carried_tick([
                 V.previous_x.set(V.player_x), V.previous_y.set(V.player_y), V.obj_ax.set(V.player_x - 14112),
                 when(abs_(V.obj_ax) > 112, [V.hcz_boss_player_vx.set(0)]),
                 when(_sway_right(V.obj_ax, V.hcz_boss_player_vx), [V.hcz_boss_player_vx.change(0.25)],
                      else_=[V.hcz_boss_player_vx.change(-0.25)]),
                 V.player_x.change(V.hcz_boss_player_vx), when(V.player_y > -1720, [V.player_y.change(-0.5)]),
                 when(V.player_y < -1752, [V.player_y.change(0.5)]),
                 V.vx.set(V.hcz_boss_player_vx), V.vy.set(0), V.grounded.set(0), V.ground_speed.set(0),
                 V.player_pose.set('fall'), V.in_water.set(1),
                 when(~V.vx.eq(0), [V.facing.set(1 - 2 * (V.vx < 0))]),
             ], clear=False, water=False)),
    ])
    # hcz_boss_contacts calls it only on a touch while the body has collision
    proc('hcz_boss_contact', [
        when(attacking(), boss_hit(
            hit=[V.obj_boss_hp.change(-1), put('cooldown', 32), V.obj_boss_hit.set(1)],
            defeat=[V.obj_boss_defeated.set(1), V.score.change(1000), call('hcz_boss_bubble_reset'),
                    call('hcz_boss_release'), *_boss_state(17, 180), V.target_valid.set(0)],
        ), else_=damage()),
    ])

    # a rocket hurts while it fires (states 3 & 4); the engine always does, w/ a taller box
    def child_contact(row):
        engine = rows[row - 1]['kind'] == 'boss-engine'
        harmful = eq(1, 1) if engine else rocket_fires()
        return [
            V.obj_i.set(row), call('s3k_object_delta'),
            when(all_(~V.obj_boss_defeated, get('visible').eq(1), near(19, 27 if engine else 19), harmful), damage()),
        ]

    harmful_children = [row for row in boss_children if rows[row - 1]['kind'] in ('boss-rocket', 'boss-engine')]
    # Touch_Process takes one touch a frame, the first in the collision list, and the body sits ahead of its children:
    # a touch on the body while it has collision (out, no flash) is the frame's touch, so a hit's rebound is never
    # followed by a rocket's or the engine's hurt on the same tick
    body_touch = all_(get('state') > 1, get('cooldown').eq(0), near(35, 35) | V.hit_request.eq(boss_row))
    proc('hcz_boss_contacts', [
        when(V.obj_boss_started & ~V.obj_boss_defeated, [
            V.obj_i.set(boss_row), call('s3k_object_delta'),
            when(body_touch, [call('hcz_boss_contact')], else_=[child_contact(row) for row in harmful_children]),
        ]),
    ])
    return {'declarations': declarations, 'procedures': procedures, 'hp': hp}


# big shaker itself: the wait & rise, the dive cycle's floor sweeps, the propeller cycle and the defeat
def _big_shaker_motion(acts, rows, boss_children):
    def phase(n):
        return V.obj_boss_phase.eq(n)

    def timed_out():
        return get('timer') < 1

    # big shaker only starts & moves in act 1
    shaker = V.obj_current_kind.eq('big-shaker')
    if len(acts) > 1:
        shaker = shaker & V.s3k_act.eq(1)
    # the 180-tick defeat: Child6_CreateBossExplosion's explosions every 3 ticks, and SIGN clearWait ticks in
    # (loc_6ACA6's Wait_FadeToLevelMusic) loc_6A22A throws ChildObjDat_6ADAA's debris & starts the act clear
    debris = [row for row in boss_children if rows[row - 1]['kind'] == 'boss-debris']

    def throw(j, row):
        dx = (12 if j % 2 else -12) if j < 4 else 0
        dy = (12 if j < 2 else -12) if j < 4 else -64
        return [
            put('active', 1, row), put('visible', 1, row), put('timer', 116, row), put('x', get('x') + dx, row),
            put('y', get('y') + dy, row), put('vx', read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'DEBRIS_VX', list, 9)[j], row),
            put('vy', read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'DEBRIS_VY', list, 9)[j], row),
        ]

    explosion = when((get('timer') > 83) & (get('timer') % 3).eq(0), [
        V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, [
            put('x', get('x') + 28 * _sin(get('timer') * 47), V.obj_projectile_slot),
            put('y', get('y') + 28 * _cos(get('timer') * 71), V.obj_projectile_slot),
        ]),
        broadcast('sfx_boss_explosion'),
    ])
    # the floor sweeps' last rise: back to the dive height, or past the last dive up to the propeller's height w/ a
    # throw toward the arena centre
    rise = when(~(V.hcz_boss_dives < 0), [
        when(~(get('y') < get('origin_y')), [put('y', get('origin_y')), *_boss_state(6), broadcast('sfx_boss_roll')]),
    ], else_=[
        when(~(get('y') < get('origin_y') - 264), [
            put('y', get('origin_y') - 264), put('vx', 1.5 * (1 - 2 * (V.hcz_boss_sweep < 0))), put('vy', 4),
            *_boss_state(9, 64),
        ]),
    ])
    return when(shaker, [
        V.obj_boss_phase.set(get('state')),
        when(V.obj_boss_capture_cooldown > 0, [V.obj_boss_capture_cooldown.change(-1)]),
        # loc_69F2C: cmd_FadeOut & Obj_Wait 2 s, then loc_69F64's mus_Miniboss & the fight
        when(get('state').eq(0) & all_(V.player_x > 13984, V.player_y < -1592), [
            V.obj_boss_started.set(1), V.s3k_boss_camera_lock.set(1), song_fade(lambda t: _boss_state(1, t), 2 * 60),
        ]),
        when(V.obj_boss_phase > 0, [put('timer', get('timer') - 1)]),
        when(phase(1), [when(timed_out(), [put('visible', 1), *_boss_state(2, 224), broadcast('boss_music_start')])]),
        when(phase(2), [put('y', get('y') - 1), when(timed_out(), _boss_state(3, 60))]),
        when(phase(3), [when(timed_out(), _boss_state(4, 56))]),
        when(phase(4), [put('y', get('y') + 4), when(timed_out(), [put('y', get('origin_y')), *_boss_state(5, 60)])]),
        when(phase(5), [when(timed_out(), [call('hcz_boss_choose_dive')])]),
        # the basin floor is at -1792; the original 40 px boss radius stops the body at -1752
        when(phase(6), [
            V.obj_new_y.set(get('y')), put('y', get('y') - 4),
            when((V.obj_new_y > V.s3k_water_y) & ~(get('y') > V.s3k_water_y), [broadcast('sfx_splash')]),
            when(~(get('y') > -1752), [put('y', -1752), *_boss_state(7, 48)]),
        ]),
        when(phase(7), [
            put('x', get('x') + V.hcz_boss_sweep), when(timed_out(), [
                V.hcz_boss_sweep.set(0 - V.hcz_boss_sweep), V.hcz_boss_dives.change(-1), *_boss_state(8),
            ]),
        ]),
        when(phase(8), [put('y', get('y') + 4), rise]),
        when(phase(9), [
            put('vy', get('vy') - 0.125), put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            when(timed_out(), [put('x', 14112), put('vx', 0), put('vy', 0), *_boss_state(11, 160),
                               broadcast('sfx_boss_close')]),
        ]),
        when(phase(11), [when(timed_out(), [*_boss_state(12, 384), broadcast('sfx_fan_large')])]),
        when(phase(12), [when(timed_out(), [call('hcz_boss_release'), *_boss_state(13, 128)])]),
        when(phase(13), [when(timed_out(), _boss_state(14, 64))]),
        when(phase(14), [when(timed_out(), _boss_state(15, 128))]),
        when(phase(15), [put('y', get('y') + 0.125), when(timed_out(), [*_boss_state(16), broadcast('sfx_boss_rise')])]),
        when(phase(16), [
            put('y', get('y') + 4),
            when(~(get('y') < get('origin_y')), [put('y', get('origin_y')), call('hcz_boss_choose_dive')]),
        ]),
        # the body stays drawn through the wait's explosions & goes as its debris is thrown
        when(phase(17), [
            explosion,
            when(get('timer').eq(180 - SIGN['clearWait']), [
                put('visible', 0), [throw(j, row) for j, row in enumerate(debris)],
                # the act clear keeps the arena lock
                call('s3k_act_clear'),
            ]),
            # state 18 is inert once the explosions are done
            when(timed_out(), _boss_state(18)),
        ]),
    ])


# a rocket circles the body by its twist table, fires once the body opens, and falls away at the defeat, drawn on
# alternate frames (Child_DrawTouch_Sprite_FlickerMove's Obj_FlickerMove)
def _rocket_motion(view, boss_row, boss_open):
    def child_phase(n):
        return V.hcz_boss_child_phase.eq(n)

    def timed_out():
        return get('timer') < 1

    def in_state(a, b):
        return any_(get('state').eq(a), get('state').eq(b))

    def subtype_is(a, b):
        return any_(get('subtype').eq(a), get('subtype').eq(b))

    # each axis's speed folds onto 0..127 & reads the twist table into the body offset
    def twist(axis, offset):
        return [
            V.obj_phase.set(get(axis)), when(V.obj_phase > 127, [V.obj_phase.set(255 - V.obj_phase)]),
            V[offset].set(L.hcz_boss_twist[V.obj_phase + 1]),
        ]

    falling = [
        when(~get('state').eq(9), [
            put('state', 9), put('timer', 120), put('vx', 3 * (1 - 2 * (get('subtype') % 2).eq(0))), put('vy', 4),
        ]),
        put('visible', flicker(view, V.presentation_ticks)),
        put('timer', get('timer') - 1), put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('vy', get('vy') - 0.125), when(timed_out(), [put('active', 0)]),
    ]
    orbit = [
        when(child_phase(0) & ((get('state', boss_row) > 1) & boss_open()), [
            put('vx', 128 * subtype_is(1, 2)), put('vy', 128 * subtype_is(1, 3)), *_boss_state(1, 64),
        ]),
        when(V.hcz_boss_child_phase > 0, [put('timer', get('timer') - 1)]),
        when(child_phase(1) & timed_out(), _boss_state(2, 64)),
        when(child_phase(2) & timed_out(), _boss_state(3, 32)),
        when(child_phase(3) & timed_out(), [*_boss_state(4), broadcast('sfx_projectile')]),
        when(child_phase(4) & ~boss_open(), _boss_state(5)),
        V.hcz_boss_child_speed.set(0), when(in_state(1, 7), [V.hcz_boss_child_speed.set(1)]),
        when(in_state(3, 6), [V.hcz_boss_child_speed.set(2)]), when(in_state(4, 5), [V.hcz_boss_child_speed.set(4)]),
        put('vx', (get('vx') + V.hcz_boss_child_speed) % 256), put('vy', (get('vy') + V.hcz_boss_child_speed) % 256),
        [when(get('subtype').eq(j), [V.hcz_boss_child_target.set(target)]) for j, target in enumerate(read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'ROCKET_TARGETS', list, 4))],
        when(get('state').eq(5) & get('vx').eq(V.hcz_boss_child_target), _boss_state(6, 64)),
        when(child_phase(6) & timed_out(), _boss_state(7, 64)), when(child_phase(7) & timed_out(), _boss_state(0)),
        twist('vx', 'hcz_boss_offset_x'), twist('vy', 'hcz_boss_offset_y'),
        # vy wrapped to [0,256) above, so its sixteenth always has a table entry
        put('x', get('x', boss_row) + V.hcz_boss_offset_x), put('y', get('y', boss_row) - V.hcz_boss_offset_y),
        V.obj_ax.set(floor(get('vy') / 16)), put('frame', L.hcz_boss_frame_rocket[V.obj_ax + 1]),
    ]
    # an orbiting rocket shows w/ the body; a falling one flickers by itself while the body waits out its explosions
    return when(V.obj_current_kind.eq('boss-rocket'), [
        V.hcz_boss_child_phase.set(get('state')),
        when(V.obj_boss_defeated, falling, else_=[put('visible', get('visible', boss_row)), *orbit]),
    ])


# a flame shows behind its firing rocket at the rocket's turn
def _flame_motion():
    def parent(name):
        return get(name, get('parent'))

    return when(V.obj_current_kind.eq('boss-flame'), [
        put('visible', ~V.obj_boss_defeated & parent('state').eq(4)), put('flip', parent('flip')),
        V.obj_ax.set(floor(parent('vy') / 16)),
        # the source byte_48A5C table in reference/s3k/skdisasm/s3.asm offsets all sixteen flame orientations
        # * a defeated rocket's falling vy goes negative, which has no entry, so the flame then keeps its place & frame
        when(~(V.obj_ax < 0), [
            put('x', parent('x') + parent('flip') * L.hcz_boss_offset[V.obj_ax + 1]),
            put('y', parent('y') - L.hcz_boss_offset[V.obj_ax + 1]),
            put('frame', L.hcz_boss_frame_flame[V.obj_ax + 1]),
        ]),
    ])


def _engine_motion(boss_row):
    def state():
        return get('state', boss_row)

    return when(V.obj_current_kind.eq('boss-engine'), [
        put('visible', all_(~V.obj_boss_defeated, state() > 1, any_(state() < 6, state().eq(16)))),
        put('x', get('x', boss_row)), put('y', get('y', boss_row) - 36), put('frame', 21),
    ])


# the propeller spins up through the boss's state 12, captures a sonic in reach, spawns the bubble batch & winds down
def _propeller_motion(boss_row):
    def boss_state():
        return get('state', boss_row)

    def wind_down():
        return 128 - get('timer', boss_row)

    captured = all_(
        V.obj_phase > 98, V.obj_boss_controlled.eq(0), V.obj_boss_capture_cooldown.eq(0), ~V.hurt_active,
        V.s3k_dead.eq(0), V.player_y < -1704, V.player_y > -1810, abs_(V.player_x - 14112) < 128,
    )
    spot_x, spot_y = read_table('zones/hydrocity/assets/tables/bosses-big_shaker.json', 'PROPELLER_AT', tuple, 2)
    return when(V.obj_current_kind.eq('boss-propeller'), [
        put('visible', V.obj_boss_started & ~V.obj_boss_defeated), put('x', spot_x), put('y', spot_y), put('frame', 22),
        when(boss_state().eq(12), [
            when(V.hcz_boss_bubble_batch.eq(0), [call('hcz_boss_bubble_spawn')]),
            V.obj_phase.set(384 - get('timer', boss_row)), V.obj_ax.set(floor(V.obj_phase / 2) % 3),
            when(V.obj_phase < 99, [V.obj_ax.set(floor(V.obj_phase / (8 - floor(V.obj_phase / 18))) % 3)]),
            put('frame', 22 + V.obj_ax),
            when(captured, [
                call('s3k_cancel_air_moves'), V.obj_boss_controlled.set(1), V.hcz_boss_player_vx.set(0), V.vx.set(0),
                V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0),
                V.skid_active.set(0), V.s3k_water_running.set(0), V.obj_standing.set(0), V.player_pose.set('fall'),
            ]),
        ]),
        when(~boss_state().eq(12) & V.hcz_boss_bubble_batch, [call('hcz_boss_bubble_fade')]),
        when(boss_state().eq(13), [put('frame', 22 + floor(wind_down() / (3 + floor(wind_down() / 18))) % 3)]),
    ])
