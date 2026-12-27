# scratch_edition/actors/campaign_simulation/player.py
# campaign simulation custom blocks: player physics, sensors, damage and state

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, broadcast, call, ceiling, change, contains, cos, div, elif_, else_, eq, floor, gt,
    if_, integer, item, key_pressed, length, lt, menu, mod, mul, not_, note, num, or_, repeat, replace, round_,
    set_, sin, sqrt, sub, text, var, whole,
)


@actor.define('physics sample input', at=(7169, 139362))
def physics_sample_input():
    set_('input_axis', 0)
    with if_(eq(item('scene registers', 76), 1)):
        change('input_axis', 1)
    with if_(eq(item('scene registers', 75), 1)):
        change('input_axis', -1)
    replace('scene registers', 10, and_(eq(var('s3k_held_jump'), 1), not_(eq(item('scene registers', 1), 1))))
    set_('edge_x', and_(eq(var('s3k_held_boost'), 1), not_(eq(item('scene registers', 2), 1))))
    set_('edge_down', and_(eq(var('s3k_held_down'), 1), not_(eq(item('scene registers', 3), 1))))
    replace('scene registers', 89, var('facing'))
    with if_(
        not_(
            or_(
                or_(eq(var('input_axis'), 0), eq(var('homing_active'), 1)),
                or_(and_(eq(var('grounded'), 1), gt(var('move_lock'), text(0))), eq(var('s3k_transition_lock'), 1)),
            ),
        ),
    ):
        set_('facing', var('input_axis'))
    with if_(gt(var('Island forced roll'), 0)):
        call('run code at %s', text(99200))
    with if_(not_(eq(var('s3k_held_boost'), 1))):
        replace('scene registers', 31, 0)
    with if_(gt(item('scene registers', 35), text(0))):
        replace('scene registers', 35, item('scene registers', 35) + -1)
        with if_(eq(var('input_axis'), 0)):
            set_('input_axis', item('scene registers', 36))
            with if_(not_(eq(var('homing_active'), 1))):
                set_('facing', item('scene registers', 36))
    replace('scene registers', 15, var('input_axis'))
    replace('scene registers', 89, var('facing'))
    with if_(
        and_(
            or_(
                and_(
                    and_(
                        eq(var('grounded'), 1),
                        and_(eq(var('s3k_held_boost'), 1), not_(eq(item('scene registers', 31), 1))),
                    ),
                    and_(gt(var('boost'), text(0)), eq(var('spin_charge'), 0)),
                ),
                or_(
                    gt(var('air_boost_ticks'), text(0)),
                    and_(
                        and_(
                            and_(not_(eq(var('grounded'), 1)), eq(var('edge_x'), 1)),
                            and_(eq(item('scene registers', 4), 0), not_(lt(var('boost'), text(20)))),
                        ),
                        not_(or_(eq(var('hurt_active'), 1), eq(var('edge_down'), 1))),
                    ),
                ),
            ),
            not_(eq(var('s3k_transition_lock'), 1)),
        ),
    ):
        with if_(eq(var('s3k_boost_direction'), 0)):
            set_('s3k_boost_direction', var('facing'))
            with if_(not_(eq(var('input_axis'), 0))):
                set_('s3k_boost_direction', var('input_axis'))
        set_('facing', var('s3k_boost_direction'))
    with else_():
        set_('s3k_boost_direction', 0)
    with if_(gt(var('Island forced roll'), 0)):
        call('run code at %s', text(99217))
    replace('scene registers', 17, var('player_x') + var('facing'))
    with if_(eq(var('hurt_active'), 1)):
        set_('facing', var('s3k_hurt_facing'))


@actor.define('physics record input', at=(12905, 139362))
def physics_record_input():
    replace('scene registers', 1, var('s3k_held_jump'))
    replace('scene registers', 2, var('s3k_held_boost'))
    replace('scene registers', 3, var('s3k_held_down'))


@actor.define('physics update water', at=(14318, 139362))
def physics_update_water():
    set_('water_next_index', 0)
    set_('water_search_index', 1)
    with repeat(length('water_left')):
        set_('water_check_surface', item('water_surface', var('water_search_index')) - 2)
        with if_(eq(var('water_index'), var('water_search_index'))):
            change('water_check_surface', 4)
        with if_(
            and_(
                eq(var('water_next_index'), 0),
                not_(
                    or_(
                        or_(
                            lt(var('player_x'), item('water_left', var('water_search_index'))),
                            gt(var('player_x'), item('water_right', var('water_search_index'))),
                        ),
                        or_(
                            lt(var('player_y'), item('water_bottom', var('water_search_index'))),
                            gt(var('player_y'), var('water_check_surface')),
                        ),
                    ),
                ),
            ),
        ):
            set_('water_next_index', var('water_search_index'))
        change('water_search_index', 1)
    with if_(and_(eq(var('water_index'), 0), gt(var('water_next_index'), text(0)))):
        set_('water_surface_y', item('water_surface', var('water_next_index')))
        set_('water_splash_x', var('player_x'))
        set_('water_splash_y', var('water_surface_y'))
        with if_(not_(eq(var('obj_controlled'), 1))):
            call('physics air input / vx %s %s', var('vx') * 0.5, var('vy') * 0.25)
            with if_(not_(eq(var('vy'), 0))):
                set_('water_splash_ticks', 12)
        with if_(contains('match obj_shield choices', var('obj_shield'))):
            set_('obj_shield', 0)
            set_('s3k_shield_action', 0)
            set_('s3k_shield_ticks', 0)
            broadcast('sfx_splash')
    with if_(and_(gt(var('water_index'), text(0)), eq(var('water_next_index'), 0))):
        set_('water_splash_ticks', 12)
        set_('water_splash_x', var('player_x'))
        set_('water_splash_y', var('water_surface_y'))
        with if_(
            not_(
                or_(
                    or_(eq(var('hurt_active'), 1), eq(var('obj_controlled'), 1)),
                    or_(eq(var('grounded'), 1), eq(var('homing_active'), 1)),
                ),
            ),
        ):
            with if_(not_(gt(var('vy'), text(4.5)))):
                with if_(gt(var('vy'), text(0))):
                    set_('vy', var('vy') * 1.7777777777777777)
                with else_():
                    set_('vy', var('vy') * 2)
            with if_(gt(var('vy'), text(16))):
                set_('vy', 16)
            replace('scene registers', 6, item('scene registers', 18))
    set_('water_index', var('water_next_index'))
    set_('in_water', gt(var('water_index'), text(0)))
    set_('environment_gravity', 1)
    set_('environment_speed', 1)
    with if_(eq(var('in_water'), 1)):
        set_('environment_gravity', 0.5)
        set_('environment_speed', 0.75)
        set_('water_surface_y', item('water_surface', var('water_index')))
        with if_(not_(or_(eq(var('homing_active'), 1), eq(var('stomp_active'), 1)))):
            with if_(lt(var('vy'), text(-12))):
                set_('vy', -12)
        with if_(contains('match obj_shield choices', var('obj_shield'))):
            set_('obj_shield', 0)
            set_('s3k_shield_action', 0)
            set_('s3k_shield_ticks', 0)
            broadcast('sfx_splash')
    with if_(and_(eq(var('homing_active'), 1), eq(var('in_water'), 1))):
        set_('s3k_homing_scale', 0.5)
    call('clamp fall speed')


@actor.define('s3k kill clear', at=(18393, 139362))
def s3k_kill_clear():
    call('reset player combat state')
    replace('scene registers', 123, 0)
    set_('obj_grab', 0)
    set_('obj_geyser', 0)
    set_('obj_controlled', 0)
    note(
        'Release guarded LBZ elevator control immediately on player death.',
        at=(19320, 139694),
        size=(300, 72),
        minimized=True,
    )
    call('run code at %s and read the elevator rider', text(143166))
    call('run 2 stored routines %s %s', text(141024), text(136742))
    set_('hurt_active', 0)
    set_('s3k_hurt_ticks', 0)
    replace('scene registers', 18, 0)
    with if_(gt(var('s3k_ring_hold'), text(0))):
        replace('obj_active', var('s3k_ring_row'), 0)
        set_('s3k_ring_hold', 0)
    call('s3k machinery reset')
    with if_(and_(eq(var('campaign zone'), num(1)), gt(item('simulation registers', 77), 0))):
        replace('obj_state', item('simulation registers', 77), num(0))
        replace('simulation registers', 77, num(0))
    set_('vx', 0)
    set_('ground_speed', 0)
    set_('grounded', 0)
    set_('rolling', 0)
    set_('spin_charge', 0)
    set_('boost_active', 0)
    set_('skid_active', 0)
    set_('skid_ticks', 0)
    set_('s3k_slide_active', num(0))
    set_('icz_slide_active', num(0))
    set_('obj_standing', 0)
    set_('obj_shield', 0)
    set_('invulnerable_ticks', 0)
    set_('target_valid', 0)
    set_('s3k_water_running', 0)
    with if_(eq(var('campaign zone'), num(1))):
        replace('obj_state', item('simulation registers', 77), num(0))
        call('run 2 stored routines %s %s', text(8430), text(18143))
    with if_(gt(var('campaign zone'), 1)):
        call('run code at %s', 93050)


@actor.define('physics respawn', at=(19761, 139362))
def physics_respawn():
    with if_(eq(var('s3k_dead'), 0)):
        set_('s3k_death_cause', 'damage')
        with if_(lt(var('player_y'), item('scene registers', 37))):
            set_('s3k_death_cause', 'fall')
            with if_(lt(var('player_y'), var('camera_y') - 181)):
                set_('player_y', var('camera_y') - 181)
        change('deaths', 1)
        call('s3k kill clear')
        set_('s3k_dead', 1)
        set_('vy', 7)
        replace('scene registers', 103, 1)
        set_('player_pose', 'death')


@actor.define('s3k dead tick', warp=False, at=(21208, 139362))
def s3k_dead_tick():
    set_('player_pose', 'death')
    with if_(gt(var('water_splash_ticks'), text(0))):
        change('water_splash_ticks', -1)
    with if_(eq(var('s3k_dead'), 1)):
        with if_(lt(var('player_y'), var('camera_y') - 212)):
            set_('s3k_dead', 2)
            set_('s3k_dead_ticks', 60)
            change('lives', -1)
            with if_(lt(var('lives'), text(1))):
                set_('lives', 0)
                replace('scene registers', 69, 0)
                set_('s3k_over', 1)
                call('s3k over start')
            with elif_(eq(item('scene registers', 69), 1)):
                set_('s3k_over', 2)
                call('s3k over start')
        change('player_y', var('vy'))
        change('vy', -0.21875)
    with elif_(eq(var('s3k_over'), 0)):
        change('s3k_dead_ticks', -1)
        with if_(lt(var('s3k_dead_ticks'), text(1))):
            call('s3k dead respawn')
    call('physics record input')


@actor.define('physics damage', at=(22632, 139362))
def physics_damage():
    with if_(
        and_(and_(eq(var('invulnerable_ticks'), 0), eq(var('obj_invincibility_ticks'), 0)), eq(var('s3k_dead'), 0)),
    ):
        set_('s3k_water_running', 0)
        with if_(
            or_(
                gt(var('obj_shield'), text(0)),
                and_(eq(var('campaign zone'), num(3)), gt(item('scene registers', 255), 0)),
            ),
        ):
            with if_(not_(and_(eq(var('campaign zone'), num(3)), gt(item('scene registers', 255), 0)))):
                set_('obj_shield', 0)
            set_('invulnerable_ticks', 120)
            call('physics damage / branch')
        with elif_(gt(var('rings'), text(0))):
            set_('ring_loss', var('rings'))
            set_('rings', 0)
            replace('scene registers', 11, 0)
            set_('invulnerable_ticks', 120)
            call('s3k scatter rings')
            call('physics damage / branch')
        with else_():
            call('physics respawn')


@actor.define('physics launch', at=(24675, 139362))
def physics_launch():
    call('s3k cancel air moves')
    set_('obj_boss_controlled', 0)
    set_('s3k_shield_used', 0)
    replace('scene registers', 18, 0)
    set_('hurt_active', 0)
    replace('scene registers', 35, 0)
    set_('s3k_water_running', 0)
    with if_(not_(eq(item('scene registers', 9), 1))):
        set_('vx', var('launch_vx') * var('environment_speed'))
    replace('scene registers', 9, 0)
    set_('vy', item('scene registers', 8) * var('environment_speed'))
    set_('grounded', 0)
    set_('homing_active', 0)
    set_('stomp_active', 0)
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    replace('scene registers', 6, 0)
    set_('rolling', 1)
    set_('player_pose', 'jump')
    call('physics air input / air_dash_ticks')
    set_('skid_active', 0)
    set_('skid_ticks', 0)
    set_('spin_charge', 0)
    set_('coyote_ticks', 0)
    replace('scene registers', 5, 0)


@actor.define('physics enemy hit', at=(26199, 139362))
def physics_enemy_hit():
    set_('s3k_shield_action', 0)
    set_('s3k_shield_ticks', 0)
    replace('scene registers', 32, 0)
    with if_(
        and_(eq(var('grounded'), 1), and_(not_(eq(var('homing_active'), 1)), eq(item('scene registers', 7), 0))),
    ):
        change('boost', 20)
        with if_(gt(var('boost'), text(100))):
            set_('boost', 100)
        replace('scene registers', 18, 0)
    with else_():
        set_('s3k_water_running', 0)
        replace('scene registers', 18, 0)
        replace('scene registers', 34, 4.5)
        with if_(eq(var('in_water'), 1)):
            replace('scene registers', 34, 2.5)
        set_('s3k_shield_used', 0)
        replace('scene registers', 32, 0)
        with if_(or_(eq(var('homing_active'), 1), gt(item('scene registers', 7), text(0)))):
            set_('vx', 0)
            set_('ground_speed', 0)
        set_('homing_active', 0)
        set_('target_valid', 0)
        set_('air_action_used', 0)
        replace('scene registers', 4, 0)
        call('physics air input / air_dash_ticks')
        set_('stomp_active', 0)
        set_('grounded', 0)
        set_('vy', item('scene registers', 34))
        replace('scene registers', 6, 0)
        change('boost', 20)
        with if_(lt(var('boost'), text(0))):
            set_('boost', 0)
        with if_(gt(var('boost'), text(100))):
            set_('boost', 100)
        set_('rolling', 1)
        set_('player_pose', 'jump')
        set_('spin_charge', 0)
        set_('coyote_ticks', 0)
        replace('scene registers', 5, 0)


@actor.define('physics jump', at=(64, 143736))
def physics_jump():
    set_('s3k_water_running', 0)
    replace('scene registers', 18, 1)
    set_('s3k_jump_impulse', 6.875)
    with if_(eq(var('in_water'), 1)):
        set_('s3k_jump_impulse', 4.5)
    call(
        'physics air input / vx %s %s',
        cos(var('surface_angle')) * var('ground_speed') - sin(var('surface_angle')) * var('s3k_jump_impulse'),
        sin(var('surface_angle')) * var('ground_speed') + cos(var('surface_angle')) * var('s3k_jump_impulse'),
    )
    set_('s3k_jump_nudge_x', sin(var('surface_angle')) * -0.6)
    change('player_x', var('s3k_jump_nudge_x'))
    change('player_y', cos(var('surface_angle')) * 0.6)
    set_('grounded', 0)
    replace('scene registers', 5, 0)
    set_('coyote_ticks', 0)
    set_('rolling', 1)
    set_('spin_charge', 0)
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    replace('scene registers', 6, 1)
    set_('homing_active', 0)
    set_('stomp_active', 0)
    set_('player_pose', 'jump')
    broadcast('sfx_jump')


@actor.define('physics ground input', at=(3050, 143736))
def physics_ground_input():  # noqa: PLR0915
    set_('s3k_ground_friction', 0.16)
    with if_(eq(var('s3k_water_running'), 1)):
        set_('s3k_ground_friction', 0.046875)
    with if_(eq(var('s3k_slide_active'), 1)):
        set_('s3k_ground_friction', 0)
    with if_(not_(eq(var('s3k_boost_direction'), 0))):
        set_('input_axis', var('s3k_boost_direction'))
    set_('coyote_ticks', 6)
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    set_('stomp_active', 0)
    set_('homing_active', 0)
    with if_(
        and_(
            and_(eq(var('s3k_held_down'), 1), lt(abs_(var('ground_speed')), text(1))),
            eq(var('Island forced roll'), num(0)),
        ),
    ):
        with if_(eq(item('scene registers', 10), 1)):
            with if_(eq(var('spin_charge'), 0)):
                set_('spin_charge', 8)
            with else_():
                change('spin_charge', 2)
            with if_(lt(var('spin_charge'), text(0))):
                set_('spin_charge', 0)
            with if_(gt(var('spin_charge'), text(20))):
                set_('spin_charge', 20)
            replace('scene registers', 5, 0)
    with if_(and_(not_(eq(var('s3k_held_down'), 1)), gt(var('spin_charge'), text(0)))):
        set_('ground_speed', var('facing') * var('spin_charge') * var('environment_speed'))
        set_('spin_charge', 0)
        set_('rolling', 1)
        replace('scene registers', 5, 0)
    with if_(and_(eq(var('s3k_held_down'), 1), gt(abs_(var('ground_speed')), text(0.7)))):
        set_('rolling', 1)
    with if_(and_(lt(abs_(var('ground_speed')), text(0.5)), eq(var('Island forced roll'), num(0)))):
        set_('rolling', 0)
    with if_(gt(var('spin_charge'), text(0))):
        set_('ground_speed', 0)
        set_('vx', 0)
        set_('vy', 0)
        set_('player_pose', 'roll')
    with else_():
        replace('scene registers', 89, var('ground_speed'))
        with if_(eq(var('rolling'), 1)):
            with if_(
                and_(
                    and_(not_(eq(var('input_axis'), 0)), lt(var('input_axis') * var('ground_speed'), text(0))),
                    eq(var('move_lock'), 0),
                ),
            ):
                change('ground_speed', var('input_axis') * 0.35)
            with if_(gt(abs_(var('ground_speed')), 0.06 * var('s3k_speed_mul'))):
                change(
                    'ground_speed',
                    var('ground_speed') / abs_(var('ground_speed')) * (-0.06 * var('s3k_speed_mul')),
                )
            with else_():
                set_('ground_speed', 0)
        with elif_(eq(var('input_axis'), 0)):
            with if_(gt(abs_(var('ground_speed')), 0.16 * var('s3k_speed_mul'))):
                change(
                    'ground_speed',
                    mul(
                        var('ground_speed') / abs_(var('ground_speed')),
                        0 - var('s3k_ground_friction') * var('s3k_speed_mul'),
                    ),
                )
            with else_():
                set_('ground_speed', 0)
        with elif_(eq(var('move_lock'), 0)):
            with if_(lt(var('input_axis') * var('ground_speed'), text(0))):
                change('ground_speed', var('input_axis') * 0.5)
            with elif_(lt(abs_(var('ground_speed')), 6.5 * var('s3k_speed_mul') * var('environment_speed'))):
                change('ground_speed', var('input_axis') * (0.12 * var('s3k_speed_mul')) * var('environment_speed'))
        with if_(gt(var('Island forced roll'), 0)):
            call('run code at %s', text(99230))
        change('ground_speed', sin(var('surface_angle')) * -0.32 * var('environment_gravity'))
        with if_(
            and_(
                and_(eq(var('input_axis'), 0), not_(eq(var('rolling'), 1))),
                lt(abs_(var('ground_speed')), text(0.16)),
            ),
        ):
            set_('ground_speed', 0)
        with if_(gt(var('move_lock'), text(0))):
            change('move_lock', -1)
        with elif_(
            and_(not_(lt(abs_(var('surface_angle')), text(33.75))), lt(abs_(var('ground_speed')), text(2.5))),
        ):
            set_('move_lock', 30)
            with if_(lt(abs_(var('surface_angle')), text(67.5))):
                with if_(gt(sin(var('surface_angle')), text(0))):
                    change('ground_speed', -0.5)
                with else_():
                    change('ground_speed', 0.5)
        with if_(
            and_(
                and_(
                    and_(eq(var('s3k_held_boost'), 1), not_(eq(item('scene registers', 31), 1))),
                    gt(var('boost'), text(0)),
                ),
                eq(var('Island forced roll'), num(0)),
            ),
        ):
            set_('boost_active', 1)
            with if_(eq(var('edge_x'), 1)):
                broadcast('sfx_boost')
            with if_(lt(var('facing') * var('ground_speed'), 14 * var('environment_speed'))):
                set_('ground_speed', var('facing') * 14 * var('environment_speed'))
            change('boost', div(-12, 60))
            with if_(lt(var('boost'), text(0))):
                set_('boost', 0)
            with if_(gt(var('boost'), text(100))):
                set_('boost', 100)
            set_('rolling', 0)
            with if_(lt(var('boost'), text(1e-06))):
                set_('boost', 0)
        with if_(lt(var('ground_speed'), text(-48))):
            set_('ground_speed', -48)
        with if_(gt(var('ground_speed'), text(48))):
            set_('ground_speed', 48)
        call('s3k attach ceiling / vx')
        with if_(gt(var('Island forced roll'), 0)):
            replace('scene registers', 5, num(0))
            set_('coyote_ticks', num(0))
        with if_(
            and_(
                gt(item('scene registers', 5), text(0)),
                not_(and_(eq(var('s3k_held_down'), 1), lt(abs_(var('ground_speed')), text(1)))),
            ),
        ):
            call('physics jump')
    set_('input_axis', item('scene registers', 15))


@actor.define('physics begin skid', at=(5332, 143736))
def physics_begin_skid():
    with if_(
        and_(
            and_(and_(eq(var('grounded'), 1), eq(var('move_lock'), 0)), not_(eq(var('rolling'), 1))),
            and_(
                eq(var('spin_charge'), 0),
                not_(
                    or_(eq(var('s3k_held_down'), 1), and_(eq(var('s3k_held_boost'), 1), gt(var('boost'), text(0)))),
                ),
            ),
        ),
    ):
        with if_(
            and_(lt(var('input_axis') * var('ground_speed'), text(0)), not_(lt(abs_(var('ground_speed')), text(3)))),
        ):
            with if_(not_(eq(var('skid_active'), 1))):
                set_('skid_active', 1)
                set_('skid_ticks', 0)
                set_('skid_facing', var('ground_speed') / abs_(var('ground_speed')))
                broadcast('sfx_brake')


@actor.define('physics finish skid', at=(8590, 143736))
def physics_finish_skid():
    with if_(
        and_(
            eq(var('skid_active'), 1),
            and_(
                and_(eq(var('grounded'), 1), not_(eq(var('rolling'), 1))),
                and_(
                    and_(not_(eq(var('boost_active'), 1)), eq(var('spin_charge'), 0)),
                    and_(
                        gt(abs_(var('ground_speed')), text(0.5)),
                        lt(var('input_axis') * var('ground_speed'), text(0)),
                    ),
                ),
            ),
        ),
    ):
        change('skid_ticks', 1)
    with else_():
        set_('skid_active', 0)
        set_('skid_ticks', 0)


@actor.define('physics air input', at=(12118, 143736))
def physics_air_input():  # noqa: PLR0915
    with if_(not_(eq(var('s3k_boost_direction'), 0))):
        set_('input_axis', var('s3k_boost_direction'))
    with if_(eq(var('hurt_active'), 1)):
        change('s3k_hurt_ticks', 1)
        with if_(eq(var('in_water'), 1)):
            change('vy', -0.0625)
        with else_():
            change('vy', -0.1875)
        call('physics air input / vx')
        with if_(and_(eq(var('in_water'), 1), lt(var('vy'), text(-12)))):
            set_('vy', -12)
    with else_():
        set_('s3k_dash_scale', 1)
        with if_(eq(var('in_water'), 1)):
            set_('s3k_dash_scale', 0.5)
        set_('s3k_homing_was_active', var('homing_active'))
        set_('s3k_jump_cutoff', 4)
        with if_(eq(var('in_water'), 1)):
            set_('s3k_jump_cutoff', 2.5)
        replace('scene registers', 16, -0.21875)
        with if_(eq(var('in_water'), 1)):
            replace('scene registers', 16, -0.0625)
        set_('air_action_taken', 0)
        with if_(and_(eq(var('edge_down'), 1), not_(eq(var('hurt_active'), 1)))):
            replace('scene registers', 32, 0)
            with if_(
                and_(
                    and_(eq(var('obj_shield'), 7), not_(eq(var('s3k_shield_used'), 1))),
                    eq(var('obj_invincibility_ticks'), 0),
                ),
            ):
                call('s3k cancel air moves')
                set_('s3k_shield_used', 1)
                set_('s3k_shield_action', 7)
                set_('s3k_shield_ticks', 12)
                set_('air_action_taken', 1)
                set_('air_action_used', 1)
                set_('stomp_active', 1)
                set_('vx', 0)
                set_('ground_speed', 0)
                set_('vy', -8)
                set_('rolling', 1)
                broadcast('sfx_bubble_attack')
            with else_():
                set_('s3k_shield_action', 0)
                set_('s3k_shield_ticks', 0)
                set_('stomp_active', 1)
                set_('air_action_taken', 1)
                set_('homing_active', 0)
                replace('scene registers', 6, 0)
                call('physics air input / vx %s %s', var('vx') * 0.25, -12 * var('environment_speed'))
                call('physics air input / air_dash_ticks')
        with if_(
            and_(
                and_(
                    and_(eq(var('edge_x'), 1), eq(item('scene registers', 4), 0)),
                    not_(lt(var('boost'), text(20))),
                ),
                and_(eq(var('air_action_taken'), 0), not_(eq(var('hurt_active'), 1))),
            ),
        ):
            set_('s3k_shield_action', 0)
            set_('s3k_shield_ticks', 0)
            replace('scene registers', 32, 0)
            broadcast('sfx_boost')
            set_('air_action_taken', 1)
            change('boost', -20)
            replace('scene registers', 4, 1)
            set_('homing_active', 0)
            set_('stomp_active', 0)
            replace('scene registers', 6, 0)
            set_('air_boost_ticks', 12)
            set_('air_dash_ticks', 0)
            set_('dash_recovery_ticks', 0)
            call('clear drop dash charge')
            with if_(lt(var('vx') * var('facing'), 14 * var('environment_speed'))):
                set_('vx', var('facing') * 14 * var('environment_speed'))
            with if_(lt(var('vy'), text(0))):
                set_('vy', 0)
        call('s3k shield air input')
        with if_(
            and_(
                and_(gt(item('scene registers', 5), text(0)), gt(var('coyote_ticks'), text(0))),
                eq(var('air_action_taken'), 0),
            ),
        ):
            call('physics jump')
            set_('air_dash_ticks', 0)
            set_('dash_recovery_ticks', 0)
            change('vy', 0 - item('scene registers', 16))
        with elif_(
            and_(
                and_(eq(item('scene registers', 10), 1), eq(var('air_action_used'), 0)),
                eq(var('air_action_taken'), 0),
            ),
        ):
            set_('s3k_shield_action', 0)
            set_('s3k_shield_ticks', 0)
            replace('scene registers', 32, 0)
            broadcast('sfx_homing')
            set_('air_action_used', 1)
            replace('scene registers', 5, 0)
            replace('scene registers', 6, 0)
            set_('stomp_active', 0)
            call('physics air input / air_dash_ticks')
            with if_(eq(var('target_valid'), 1)):
                set_('homing_active', 1)
            with else_():
                set_('homing_active', 0)
                set_('air_dash_ticks', 16)
                set_('dash_direction', var('facing'))
                with if_(eq(var('input_axis'), 0)):
                    with if_(gt(abs_(var('vx')), text(0.25))):
                        set_('dash_direction', var('vx') / abs_(var('vx')))
                with else_():
                    set_('dash_direction', var('input_axis'))
                set_('facing', var('dash_direction'))
                set_('rolling', 1)
            set_('player_pose', 'homing')
            set_('s3k_drop_armed', 1)
            set_('s3k_drop_charge', 0)
            set_('s3k_drop_ready', 0)
        with if_(eq(var('homing_active'), 1)):
            with if_(not_(eq(var('s3k_homing_was_active'), 1))):
                set_('s3k_homing_scale', 1)
                with if_(eq(var('in_water'), 1)):
                    set_('s3k_homing_scale', 0.5)
            with if_(eq(var('in_water'), 1)):
                set_('s3k_homing_scale', 0.5)
        with if_(eq(var('homing_active'), 1)):
            with if_(eq(var('target_valid'), 1)):
                set_('homing_dx', var('target_x') - var('player_x'))
                set_('homing_dy', var('target_y') - var('player_y'))
                set_(
                    'homing_distance',
                    sqrt(var('homing_dx') * var('homing_dx') + var('homing_dy') * var('homing_dy')),
                )
                with if_(gt(var('homing_distance'), text(0.01))):
                    call(
                        'physics air input / vx %s %s',
                        var('homing_dx') / var('homing_distance') * (16 * var('s3k_homing_scale')),
                        var('homing_dy') / var('homing_distance') * (16 * var('s3k_homing_scale')),
                    )
            with else_():
                set_('homing_active', 0)
                set_('vx', 0)
                set_('ground_speed', 0)
        with else_():
            with if_(or_(gt(var('air_dash_ticks'), text(0)), gt(var('dash_recovery_ticks'), text(0)))):
                with if_(gt(var('air_dash_ticks'), text(0))):
                    set_('facing', var('dash_direction'))
                with if_(and_(gt(var('air_dash_ticks'), text(8)), eq(var('air_dash_ticks') % 2, 0))):
                    call(
                        'physics air input / vx %s %s',
                        var('dash_direction') * 6.5 * var('s3k_dash_scale'),
                        1.25 * var('s3k_dash_scale'),
                    )
                with if_(eq(var('input_axis'), 0)):
                    set_('vx', var('vx') * 0.9949874371)
                with else_():
                    change('vx', var('input_axis') / 6 * var('s3k_dash_scale'))
                call(
                    'physics air input / vx %s %s',
                    var('vx') * 0.9949874371,
                    (var('vy') - 0.25 * var('environment_gravity')) * 0.9949874371,
                )
            with else_():
                with if_(not_(eq(var('stomp_active'), 1))):
                    with if_(
                        and_(
                            not_(eq(var('input_axis'), 0)),
                            lt(var('vx') * var('input_axis'), var('s3k_air_cap') * var('environment_speed')),
                        ),
                    ):
                        change('vx', var('input_axis') * (0.09 * var('s3k_speed_mul')) * var('environment_speed'))
                change('vy', item('scene registers', 16))
            with if_(and_(eq(item('scene registers', 6), 1), not_(eq(var('s3k_held_jump'), 1)))):
                with if_(gt(var('vy'), var('s3k_jump_cutoff'))):
                    set_('vy', var('s3k_jump_cutoff'))
                replace('scene registers', 6, 0)
        with if_(
            and_(
                and_(gt(var('vy'), text(0)), not_(gt(var('vy'), text(4)))),
                and_(
                    not_(or_(eq(var('homing_active'), 1), eq(var('stomp_active'), 1))),
                    and_(
                        and_(eq(var('air_dash_ticks'), 0), eq(var('dash_recovery_ticks'), 0)),
                        eq(var('air_boost_ticks'), 0),
                    ),
                ),
            ),
        ):
            change('vx', 0 - var('vx') / 32)
        call('physics air input / vx')
        with if_(and_(eq(var('in_water'), 1), not_(or_(eq(var('homing_active'), 1), eq(var('stomp_active'), 1))))):
            with if_(lt(var('vy'), text(-12))):
                set_('vy', -12)
        call('clamp fall speed')
        with if_(eq(var('air_action_taken'), 1)):
            replace('scene registers', 18, 0)
        call('s3k drop tick')
    set_('input_axis', item('scene registers', 15))


@actor.define('physics tick', at=(15457, 143736))
def physics_tick():  # noqa: PLR0915
    with if_(eq(var('mode'), 'play')):
        set_('s3k_speed_mul', 1 + gt(item('scene registers', 13), text(0)))
        set_('s3k_air_cap', 8)
        with if_(gt(item('scene registers', 13), text(0))):
            set_('s3k_air_cap', 13)
        with if_(gt(var('s3k_drop_release_ticks'), text(0))):
            change('s3k_drop_release_ticks', -1)
        with if_(gt(var('s3k_shield_ticks'), text(0))):
            change('s3k_shield_ticks', -1)
        with if_(gt(item('scene registers', 13), text(0))):
            replace('scene registers', 13, item('scene registers', 13) + -1)
        with if_(and_(eq(var('s3k_shield_ticks'), 0), not_(eq(var('s3k_shield_action'), 7)))):
            set_('s3k_shield_action', 0)
        set_('boost_active', 0)
        call('physics update water')
        with if_(gt(var('water_splash_ticks'), text(0))):
            change('water_splash_ticks', -1)
        with if_(gt(var('air_boost_ticks'), text(0))):
            change('air_boost_ticks', -1)
        with if_(gt(var('dash_recovery_ticks'), text(0))):
            change('dash_recovery_ticks', -1)
            with if_(eq(var('dash_recovery_ticks'), 4)):
                set_('vx', var('vx') * 0.5)
        with if_(gt(var('air_dash_ticks'), text(0))):
            change('air_dash_ticks', -1)
            with if_(eq(var('air_dash_ticks'), 0)):
                set_('vx', var('vx') * 0.5)
                set_('dash_recovery_ticks', 8)
                set_('rolling', 0)
        with if_(and_(gt(var('invulnerable_ticks'), text(0)), not_(eq(var('hurt_active'), 1)))):
            change('invulnerable_ticks', -1)
        with if_(gt(item('scene registers', 5), text(0))):
            replace('scene registers', 5, item('scene registers', 5) + -1)
        with if_(gt(var('coyote_ticks'), text(0))):
            change('coyote_ticks', -1)
        with if_(eq(item('scene registers', 10), 1)):
            replace('scene registers', 5, 6)
        call('physics begin skid')
        with if_(eq(var('grounded'), 1)):
            call('physics ground input')
        with else_():
            call('physics air input')
        call('s3k water run tick')
        replace('scene registers', 22, 0)
        call('read physics tick mathop')
        set_('step_count', ceiling(var('result read physics tick mathop') / 4))
        with if_(lt(var('step_count'), text(1))):
            set_('step_count', 1)
        set_('step_index', 0)
        with repeat(var('step_count')):
            change('step_index', 1)
            call('physics substep')
        call('physics finish skid')
        call('read physics tick mathop')
        with if_(gt(var('result read physics tick mathop'), var('peak_speed'))):
            call('read physics tick mathop')
            set_('peak_speed', var('result read physics tick mathop'))
        with if_(and_(eq(var('grounded'), 1), gt(abs_(var('surface_angle')), var('ground_angle_abs_peak')))):
            set_('ground_angle_abs_peak', abs_(var('surface_angle')))
        with if_(eq(var('s3k_dead'), 0)):
            with if_(eq(var('grounded'), 1)):
                with if_(or_(eq(var('rolling'), 1), gt(var('spin_charge'), text(0)))):
                    set_('player_pose', 'roll')
                with elif_(eq(var('skid_active'), 1)):
                    set_('player_pose', 'skid')
                with elif_(
                    and_(
                        and_(
                            not_(eq(item('scene registers', 22), 0)),
                            eq(var('input_axis'), item('scene registers', 22)),
                        ),
                        eq(var('ground_speed'), 0),
                    ),
                ):
                    set_('player_pose', 'push')
                with elif_(gt(abs_(var('ground_speed')), text(0.4))):
                    set_('player_pose', 'run')
                with else_():
                    set_('player_pose', 'idle')
            with elif_(eq(var('stomp_active'), 1)):
                set_('player_pose', 'stomp')
            with elif_(eq(var('homing_active'), 1)):
                set_('player_pose', 'homing')
            with elif_(eq(var('hurt_active'), 1)):
                set_('player_pose', 'hurt')
            with elif_(eq(var('rolling'), 1)):
                set_('player_pose', 'jump')
            with else_():
                set_('player_pose', 'fall')
            note(
                'ICZ1 signed slides (sub_71E4): 10 chunks (+/-8, +/-12) & skid pose/dust cues via VM, move_lock 5 '
                'exit.',
                at=(17020, 149220),
                size=(360, 110),
                minimized=True,
            )
            with if_(eq(var('campaign act index'), num(9))):
                call('run code at %s', 96633)
                with if_(eq(var('obj_j'), num(0))):
                    with if_(eq(var('icz_slide_active'), num(1))):
                        set_('icz_slide_active', num(0))
                        call('run code at %s', 96772)
                with else_():
                    set_('icz_slide_active', num('1'))
            with if_(eq(var('hurt_active'), 1)):
                set_('player_pose', 'hurt')
        with if_(eq(var('player_pose'), 'push')):
            change('s3k_push_ticks', 1)
        with else_():
            set_('s3k_push_ticks', 0)
        with if_(lt(var('player_y'), item('scene registers', 37))):
            call('physics respawn')
        with if_(not_(and_(eq(var('campaign zone'), num(1)), eq(item('scene registers', 71), num(1))))):
            call('physics record input')


@actor.define('s3k cancel air moves', at=(17910, 143736))
def s3k_cancel_air_moves():
    call('clear drop dash charge')
    replace('scene registers', 32, 0)
    set_('s3k_shield_action', 0)
    set_('s3k_shield_ticks', 0)
    set_('homing_active', 0)
    set_('stomp_active', 0)
    call('physics air input / air_dash_ticks')
    set_('boost_active', 0)
    set_('s3k_boost_direction', 0)
    replace('scene registers', 5, 0)
    replace('scene registers', 6, 0)


@actor.define('s3k shield air input', at=(19203, 143736))
def s3k_shield_air_input():
    with if_(
        and_(
            and_(
                and_(eq(item('scene registers', 10), 1), eq(item('scene registers', 77), 1)),
                not_(eq(var('s3k_shield_used'), 1)),
            ),
            and_(eq(var('air_action_taken'), 0), eq(var('obj_invincibility_ticks'), 0)),
        ),
    ):
        with if_(contains('match obj_shield choices', var('obj_shield'))):
            call('s3k cancel air moves')
            set_('air_action_taken', 1)
            set_('s3k_shield_used', 1)
            set_('s3k_shield_action', var('obj_shield'))
            set_('s3k_shield_ticks', 12)
            set_('air_action_used', 1)
            set_('rolling', 1)
            replace('scene registers', 18, 0)
            with if_(eq(var('obj_shield'), 5)):
                set_('vx', var('facing') * 8)
                set_('ground_speed', var('vx'))
                set_('vy', 0)
                broadcast('sfx_fire_attack')
            with else_():
                set_('vy', 5.5)
                broadcast('sfx_electric_attack')


@actor.define('s3k drop tick', at=(22279, 143736))
def s3k_drop_tick():
    with if_(or_(eq(var('edge_down'), 1), or_(eq(var('hurt_active'), 1), gt(var('s3k_shield_action'), text(0))))):
        call('clear drop dash charge')
    with if_(and_(eq(var('s3k_drop_ready'), 1), not_(eq(var('s3k_held_jump'), 1)))):
        call('clear drop dash charge')
    with if_(and_(eq(var('s3k_drop_armed'), 1), eq(var('s3k_held_jump'), 1))):
        with if_(lt(var('s3k_drop_charge'), text(20))):
            change('s3k_drop_charge', 1)
        with if_(eq(var('s3k_drop_charge'), 20)):
            with if_(not_(eq(var('s3k_drop_ready'), 1))):
                broadcast('s3k_watch_spindash')
            set_('s3k_drop_ready', 1)
            set_('rolling', 1)


@actor.define('s3k air landing', at=(24121, 143736))
def s3k_air_landing():
    replace('scene registers', 35, 0)
    replace('scene registers', 14, 0)
    with if_(eq(item('scene registers', 32), 1)):
        call('s3k air landing / facing %s', var('ground_speed'))
        replace('scene registers', 32, 0)
    set_('s3k_shield_used', 0)
    with if_(and_(eq(var('s3k_shield_action'), 7), eq(var('obj_shield'), 7))):
        set_('s3k_shield_action', 0)
        set_('s3k_shield_ticks', 12)
        set_('s3k_jump_impulse', 7.5)
        with if_(eq(var('in_water'), 1)):
            set_('s3k_jump_impulse', 4)
        call(
            'physics air input / vx %s %s',
            var('vx') - sin(var('surface_angle')) * var('s3k_jump_impulse'),
            var('vy') + cos(var('surface_angle')) * var('s3k_jump_impulse'),
        )
        set_('grounded', 0)
        set_('obj_standing', 0)
        set_('stomp_active', 0)
        set_('rolling', 1)
        replace('scene registers', 18, 1)
        replace('scene registers', 6, 0)
        broadcast('sfx_bubble_attack')
    with else_():
        with if_(
            and_(eq(var('s3k_drop_ready'), 1), and_(eq(var('s3k_held_jump'), 1), not_(eq(var('hurt_active'), 1)))),
        ):
            set_('s3k_drop_direction', var('facing'))
            with if_(not_(eq(var('input_axis'), 0))):
                set_('s3k_drop_direction', var('input_axis'))
            set_('facing', var('s3k_drop_direction'))
            set_('s3k_drop_base', 12)
            set_('s3k_drop_cap', 16)
            with if_(eq(var('in_water'), 1)):
                set_('s3k_drop_base', 6)
                set_('s3k_drop_cap', 8)
            with if_(lt(var('vx') * var('s3k_drop_direction'), text(0))):
                with if_(eq(var('surface_angle'), 0)):
                    set_('ground_speed', var('s3k_drop_direction') * var('s3k_drop_base'))
                with else_():
                    set_('ground_speed', var('s3k_drop_direction') * var('s3k_drop_base') + var('ground_speed') / 2)
            with else_():
                set_('ground_speed', var('s3k_drop_direction') * var('s3k_drop_base') + var('ground_speed') / 4)
                with if_(lt(var('ground_speed'), 0 - var('s3k_drop_cap'))):
                    set_('ground_speed', 0 - var('s3k_drop_cap'))
                with if_(gt(var('ground_speed'), var('s3k_drop_cap'))):
                    set_('ground_speed', var('s3k_drop_cap'))
            call('s3k attach ceiling / vx')
            set_('rolling', 1)
            set_('homing_active', 0)
            set_('stomp_active', 0)
            call('physics air input / air_dash_ticks')
            set_('s3k_drop_release_ticks', 16)
            broadcast('sfx_dash')
        set_('s3k_shield_action', 0)
    call('clear drop dash charge')


@actor.define('physics spring launch', at=(26323, 143736))
def physics_spring_launch():
    set_('s3k_spring_keeps_boost', and_(eq(item('scene registers', 33), 1), eq(var('boost_active'), 1)))
    replace('scene registers', 35, 0)
    replace('scene registers', 31, and_(eq(var('s3k_held_boost'), 1), not_(eq(var('s3k_spring_keeps_boost'), 1))))
    set_('s3k_boost_direction', 0)
    set_('boost_active', 0)
    set_('air_boost_ticks', 0)
    with if_(eq(item('scene registers', 33), 1)):
        call('s3k cancel air moves')
        set_('s3k_shield_used', 0)
        set_('hurt_active', 0)
        replace('scene registers', 18, 0)
        set_('vx', var('launch_vx') * var('environment_speed'))
        set_('ground_speed', var('vx'))
        set_('facing', 1 - 2 * lt(var('vx'), text(0)))
        set_('move_lock', 15)
        set_('air_action_used', 0)
        replace('scene registers', 4, 0)
        set_('spin_charge', 0)
        set_('obj_standing', 0)
    with else_():
        call('physics launch')
        replace('scene registers', 32, lt(item('scene registers', 8), text(0)))
    replace('scene registers', 33, 0)
    with if_(eq(var('s3k_spring_keeps_boost'), 1)):
        set_('boost_active', 1)
        set_('s3k_boost_direction', var('facing'))


@actor.define('s3k water run tick', at=(64, 154115))
def s3k_water_run_tick():
    with if_(eq(var('s3k_water_running'), 1)):
        with if_(
            or_(
                or_(not_(eq(var('grounded'), 1)), gt(abs_(var('vy')), text(0.001))),
                or_(
                    lt(abs_(var('vx')), text(7)),
                    gt(var('player_y'), item('water_surface', integer(1)) + var('collision_radius') + 2),
                ),
            ),
        ):
            set_('s3k_water_running', 0)
    with elif_(
        and_(
            and_(eq(var('grounded'), 1), not_(eq(var('in_water'), 1))),
            and_(
                and_(lt(abs_(var('vy')), text(0.001)), not_(lt(abs_(var('vx')), text(7)))),
                not_(
                    gt(
                        abs_(var('player_y') - var('collision_radius') - (item('water_surface', integer(1)) + 1)),
                        text(1),
                    ),
                ),
            ),
        ),
    ):
        set_('s3k_water_running', 1)
    with if_(eq(var('s3k_water_running'), 1)):
        set_('surface_angle', 0)
        set_('vy', 0)
        set_('ground_speed', var('vx'))
        with if_(eq(var('stage_ticks') % 16, 14)):
            broadcast('sfx_water_skid')


@actor.define('s3k tile point', at=(3573, 154115))
def s3k_tile_point():
    set_('s3k_probe_solid', 0)
    set_('s3k_probe_solidity', 0)
    set_('s3k_probe_height', 0)
    set_('s3k_probe_rotated', 0)
    set_('s3k_probe_angle', 0)
    set_('s3k_probe_flat', 1)
    set_('s3k_tile_x', floor(item('scene registers', 23) / 16))
    set_('s3k_tile_y', floor((0 - item('scene registers', 24)) / 16))
    set_('campaign tile row', var('s3k_tile_y'))
    with if_(eq(var('campaign wrap'), num(1))):
        set_('campaign tile row', var('s3k_tile_y') % (var('s3k_height_px') / 16))
    with if_(
        not_(
            or_(
                or_(lt(var('s3k_tile_x'), text(0)), gt(var('s3k_tile_x'), var('s3k_width_px') / 16 - 1)),
                or_(
                    lt(var('campaign tile row'), text(0)),
                    gt(var('campaign tile row'), var('s3k_height_px') / 16 - 1),
                ),
            ),
        ),
    ):
        set_(
            's3k_tile_chunk',
            item(
                'act1_layout',
                floor(var('campaign tile row') / 8) * var('s3k_width_chunks') + floor(var('s3k_tile_x') / 8) + 1,
            ),
        )
        set_(
            'cached 1',
            item(
                'act1_chunk_tiles',
                var('s3k_tile_chunk') * 64 + (var('campaign tile row') % 8 * 8 + var('s3k_tile_x') % 8) + 1,
            ),
        )
        replace('scene registers', 25, var('cached 1'))
        set_(
            'cached 2',
            item('act1_collision_indices', var('cached 1') % 1024 + var('s3k_collision_plane') * 768 + 1),
        )
        replace('scene registers', 26, var('cached 2'))
        set_('s3k_probe_solidity', floor(var('cached 1') / 4096) % 4)
        with if_(eq(var('s3k_collision_plane'), 1)):
            set_('s3k_probe_solidity', floor(var('cached 1') / 16384) % 4)
        with if_(and_(gt(var('s3k_probe_solidity'), text(0)), gt(var('cached 2'), text(0)))):
            set_('s3k_tile_flip_x', floor(var('cached 1') / 1024) % 2)
            set_('s3k_tile_flip_y', floor(var('cached 1') / 2048) % 2)
            set_('s3k_tile_local_x', floor(item('scene registers', 23)) % 16)
            set_('s3k_tile_local_y', floor(0 - item('scene registers', 24)) % 16)
            with if_(eq(var('s3k_tile_flip_x'), 1)):
                set_('s3k_tile_local_x', 15 - var('s3k_tile_local_x'))
            with if_(eq(var('s3k_tile_flip_y'), 1)):
                set_('s3k_tile_local_y', 15 - var('s3k_tile_local_y'))
            set_('s3k_probe_height', item('s3k_heights', var('cached 2') * 16 + var('s3k_tile_local_x') + 1))
            set_(
                's3k_probe_rotated',
                item('s3k_rotated_heights', var('cached 2') * 16 + var('s3k_tile_local_y') + 1),
            )
            with if_(
                or_(
                    and_(
                        gt(var('s3k_probe_height'), text(0)),
                        not_(lt(var('s3k_tile_local_y'), 16 - var('s3k_probe_height'))),
                    ),
                    and_(
                        lt(var('s3k_probe_height'), text(0)),
                        lt(var('s3k_tile_local_y'), 0 - var('s3k_probe_height')),
                    ),
                ),
            ):
                set_('s3k_probe_solid', 1)
            with if_(eq(var('s3k_tile_flip_y'), 1)):
                set_('s3k_probe_height', 0 - var('s3k_probe_height'))
            with if_(eq(var('s3k_tile_flip_x'), 1)):
                set_('s3k_probe_rotated', 0 - var('s3k_probe_rotated'))
            set_('s3k_probe_angle', item('s3k_angles', var('cached 2') + 1))
            set_('s3k_probe_flat', eq(var('s3k_probe_angle'), 255))
            with if_(eq(var('s3k_tile_flip_x'), 1)):
                set_('s3k_probe_angle', 0 - var('s3k_probe_angle'))
            with if_(eq(var('s3k_tile_flip_y'), 1)):
                set_('s3k_probe_angle', 128 - var('s3k_probe_angle'))
            set_('s3k_probe_angle', (var('s3k_probe_angle') * -1.40625 + 180) % 360 - 180)


@actor.define('s3k sensor', at=(6606, 154115))
def s3k_sensor():
    replace('scene registers', 28, 0)
    set_('s3k_sensor_origin_inside', 0)
    set_('s3k_sensor_distance', 999)
    set_('s3k_sensor_dx', 0)
    set_('s3k_sensor_dy', -1)
    with if_(eq(var('s3k_sensor_direction'), 1)):
        set_('s3k_sensor_dx', 1)
        set_('s3k_sensor_dy', 0)
    with if_(eq(var('s3k_sensor_direction'), 2)):
        set_('s3k_sensor_dy', 1)
    with if_(eq(var('s3k_sensor_direction'), 3)):
        set_('s3k_sensor_dx', -1)
        set_('s3k_sensor_dy', 0)
    set_('cached 3', floor(item('scene registers', 29) / 16))
    set_('s3k_sensor_offset', var('cached 3') * 16)
    with repeat(floor(item('scene registers', 30) / 16) - var('cached 3') + 2):
        call(
            'Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s',
            var('s3k_sensor_x') + var('s3k_sensor_dx') * var('s3k_sensor_offset'),
            var('s3k_sensor_y') + var('s3k_sensor_dy') * var('s3k_sensor_offset'),
        )
        set_('s3k_sensor_allowed', floor(var('s3k_probe_solidity') / item('scene registers', 27)) % 2)
        with if_(eq(var('s3k_sensor_offset'), 0)):
            set_('s3k_sensor_origin_inside', and_(eq(var('s3k_probe_solid'), 1), eq(var('s3k_sensor_allowed'), 1)))
        with if_(eq(var('s3k_sensor_allowed'), 1)):
            set_('s3k_sensor_candidate', 999)
            set_('s3k_sensor_candidate_angle', var('s3k_probe_angle'))
            with if_(and_(eq(var('s3k_sensor_direction') % 2, 0), not_(eq(var('s3k_probe_height'), 0)))):
                with if_(eq(var('s3k_sensor_direction'), 0)):
                    set_('s3k_sensor_boundary', var('s3k_tile_y') * -16)
                    with if_(gt(var('s3k_probe_height'), text(0))):
                        change('s3k_sensor_boundary', var('s3k_probe_height') - 16)
                    set_('s3k_sensor_candidate', var('s3k_sensor_y') - var('s3k_sensor_boundary'))
                with else_():
                    set_('s3k_sensor_boundary', (var('s3k_tile_y') + 1) * -16)
                    with if_(lt(var('s3k_probe_height'), text(0))):
                        set_('s3k_sensor_boundary', var('s3k_tile_y') * -16 + var('s3k_probe_height'))
                    set_('s3k_sensor_candidate', var('s3k_sensor_boundary') - var('s3k_sensor_y'))
            with if_(and_(eq(var('s3k_sensor_direction') % 2, 1), not_(eq(var('s3k_probe_rotated'), 0)))):
                with if_(eq(var('s3k_sensor_direction'), 1)):
                    set_('s3k_sensor_boundary', var('s3k_tile_x') * 16)
                    with if_(gt(var('s3k_probe_rotated'), text(0))):
                        change('s3k_sensor_boundary', 16 - var('s3k_probe_rotated'))
                    set_('s3k_sensor_candidate', var('s3k_sensor_boundary') - var('s3k_sensor_x'))
                with else_():
                    set_('s3k_sensor_boundary', (var('s3k_tile_x') + 1) * 16)
                    with if_(lt(var('s3k_probe_rotated'), text(0))):
                        set_('s3k_sensor_boundary', var('s3k_tile_x') * 16 - var('s3k_probe_rotated'))
                    set_('s3k_sensor_candidate', var('s3k_sensor_x') - var('s3k_sensor_boundary'))
            with if_(
                or_(
                    eq(var('s3k_probe_flat'), 1),
                    gt(
                        abs_(
                            (var('s3k_sensor_candidate_angle') - var('s3k_sensor_direction') * 90 + 180) % 360 - 180,
                        ),
                        text(80),
                    ),
                ),
            ):
                set_('s3k_sensor_candidate_angle', (var('s3k_sensor_direction') * 90 + 180) % 360 - 180)
            with if_(
                and_(
                    not_(
                        or_(
                            lt(var('s3k_sensor_candidate'), item('scene registers', 29)),
                            gt(var('s3k_sensor_candidate'), item('scene registers', 30)),
                        ),
                    ),
                    lt(var('s3k_sensor_candidate'), var('s3k_sensor_distance')),
                ),
            ):
                set_('s3k_sensor_check_x', var('s3k_sensor_x') + var('s3k_sensor_dx') * var('s3k_sensor_candidate'))
                set_('s3k_sensor_check_y', var('s3k_sensor_y') + var('s3k_sensor_dy') * var('s3k_sensor_candidate'))
                call(
                    'Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s',
                    var('s3k_sensor_check_x') - var('s3k_sensor_dx') * 0.25,
                    var('s3k_sensor_check_y') - var('s3k_sensor_dy') * 0.25,
                )
                with if_(
                    not_(
                        and_(
                            eq(var('s3k_probe_solid'), 1),
                            eq(floor(var('s3k_probe_solidity') / item('scene registers', 27)) % 2, 1),
                        ),
                    ),
                ):
                    replace('scene registers', 28, 1)
                    set_('s3k_sensor_distance', var('s3k_sensor_candidate'))
                    set_('s3k_sensor_angle', var('s3k_sensor_candidate_angle'))
        change('s3k_sensor_offset', 16)


@actor.define('s3k ground contact', at=(9583, 154115))
def s3k_ground_contact():
    replace('scene registers', 20, 0)
    call('read s3k ground contact mod')
    set_('s3k_sensor_direction', var('result read s3k ground contact mod'))
    replace('scene registers', 21, var('s3k_sensor_direction'))
    set_('s3k_sensor_x', var('player_x') + sin(var('surface_angle')) * var('collision_radius'))
    set_('s3k_sensor_y', var('player_y') - cos(var('surface_angle')) * var('collision_radius'))
    replace('scene registers', 27, 1)
    replace('scene registers', 29, -6)
    with if_(eq(var('s3k_path_changed'), 1)):
        call('store ground probe register')
    set_('cached 4', item('simulation registers', 1060))
    note(
        'Feet reach 8 pixels for the ground, or 32 on a Carnival Night giant wheel. The wheel also skips the 65 '
        'degree limit between tiles and never drops him for being slow.',
        at=(11340, 154823),
        size=(320, 120),
        minimized=True,
    )
    replace('scene registers', 30, 8 + 24 * var('cached 4'))
    call('s3k ground contact / branch')
    with if_(
        and_(
            eq(item('scene registers', 28), 1),
            or_(
                lt(abs_((var('s3k_sensor_angle') - var('surface_angle') + 180) % 360 - 180), text(65)),
                eq(var('cached 4'), num(1)),
            ),
        ),
    ):
        call('snap player to surface')
        call('s3k attach ceiling / player_x')
        call('s3k attach ceiling / vx')
        replace('scene registers', 20, 1)
        with if_(
            and_(
                and_(not_(lt(abs_(var('surface_angle')), text(67.5))), lt(abs_(var('ground_speed')), text(2.5))),
                eq(var('cached 4'), num(0)),
            ),
        ):
            replace('scene registers', 20, 0)
            set_('coyote_ticks', 0)
    set_('grounded', item('scene registers', 20))


@actor.define('s3k water support', at=(11969, 154115))
def s3k_water_support():
    set_('cached 5', item('water_surface', integer(1)) + var('collision_radius') + 1)
    set_('player_y', var('cached 5'))
    set_('surface_angle', 0)
    set_('vy', 0)
    replace('scene registers', 21, 0)
    call('s3k ground contact')
    with if_(and_(eq(var('grounded'), 1), gt(var('s3k_ground_y'), item('water_surface', integer(1))))):
        set_('s3k_water_running', 0)
    with else_():
        set_('grounded', 1)
        set_('player_y', var('cached 5'))
        set_('surface_angle', 0)
        set_('vx', var('ground_speed'))
        set_('vy', 0)
        replace('scene registers', 21, 0)


@actor.define('s3k cancel inward', at=(13739, 154115))
def s3k_cancel_inward():
    set_('s3k_body_inward', var('vx') * var('s3k_body_normal_x') + var('vy') * var('s3k_body_normal_y'))
    with if_(lt(var('s3k_body_inward'), text(0))):
        with if_(eq(var('s3k_body_direction') % 2, 1)):
            replace('scene registers', 22, 0 - var('s3k_body_normal_x'))
        change('vx', var('s3k_body_normal_x') * (0 - var('s3k_body_inward')))
        change('vy', var('s3k_body_normal_y') * (0 - var('s3k_body_inward')))
        with if_(eq(var('grounded'), 1)):
            set_('ground_speed', var('vx') * cos(var('surface_angle')) + var('vy') * sin(var('surface_angle')))
        set_('homing_active', 0)
        call('physics air input / air_dash_ticks')


@actor.define('s3k attach ceiling', at=(15597, 154115))
def s3k_attach_ceiling():
    call('snap player to surface')
    set_('ground_speed', var('s3k_ceiling_attach_vy'))
    with if_(lt(var('surface_angle'), text(0))):
        set_('ground_speed', 0 - var('ground_speed'))
    call('s3k attach ceiling / player_x')
    set_('grounded', 1)
    call('read s3k ground contact mod')
    replace('scene registers', 21, var('result read s3k ground contact mod'))
    call('s3k attach ceiling / vx')
    call('s3k attach ceiling / jump_cut_possible')


@actor.define('s3k body contacts step', at=(17256, 154115))
def s3k_body_contacts_step():
    with if_(eq(var('step_index'), 1)):
        call('read s3k body contacts step and')
        set_('s3k_ceiling_movement_eligible', var('result read s3k body contacts step and'))
    call('read s3k body contacts step and')
    set_(
        's3k_ceiling_attach_eligible',
        and_(eq(var('s3k_ceiling_movement_eligible'), 1), eq(var('result read s3k body contacts step and'), 'true')),
    )
    call('s3k body probes')


@actor.define('s3k body probes', at=(19419, 154115))
def s3k_body_probes():
    set_('s3k_ceiling_attach_vy', var('vy'))
    set_('s3k_body_direction', 0)
    with repeat(whole(4)):
        set_('s3k_sensor_direction', var('s3k_body_direction'))
        set_('s3k_body_angle', var('s3k_body_direction') * 90)
        set_('s3k_body_normal_x', 0 - sin(var('s3k_body_angle')))
        set_('s3k_body_normal_y', cos(var('s3k_body_angle')))
        with if_(
            and_(
                not_(and_(eq(var('grounded'), 1), eq(var('s3k_body_direction'), item('scene registers', 21)))),
                lt(var('vx') * var('s3k_body_normal_x') + var('vy') * var('s3k_body_normal_y'), text(0.01)),
            ),
        ):
            set_('s3k_sensor_x', var('player_x') - var('s3k_body_normal_x') * var('collision_radius'))
            set_('s3k_sensor_y', var('player_y') - var('s3k_body_normal_y') * var('collision_radius'))
            replace('scene registers', 27, 2)
            with if_(eq(var('s3k_body_direction'), 0)):
                replace('scene registers', 27, 1)
            replace('scene registers', 29, -5)
            with if_(eq(var('s3k_path_changed'), 1)):
                call('store ground probe register')
            replace('scene registers', 30, 0.1)
            call('s3k ground contact / branch')
            with if_(eq(item('scene registers', 28), 1)):
                with if_(
                    and_(
                        not_(eq(var('obj_controlled'), 1)),
                        and_(
                            eq(var('grounded'), 0),
                            and_(eq(var('s3k_body_direction'), 0), lt(abs_(var('s3k_sensor_angle')), text(75))),
                        ),
                    ),
                ):
                    set_('s3k_ground_x', var('player_x'))
                    set_('s3k_ground_y', var('player_y') - var('collision_radius') - var('s3k_sensor_distance'))
                    set_(
                        'ground_speed',
                        var('vx') * cos(var('s3k_sensor_angle')) + var('vy') * sin(var('s3k_sensor_angle')),
                    )
                    set_('surface_angle', var('s3k_sensor_angle'))
                    set_('grounded', 1)
                    replace('scene registers', 21, 0)
                    call('s3k attach ceiling / player_x')
                    call('s3k attach ceiling / jump_cut_possible')
                    call('s3k attach ceiling / vx')
                with elif_(
                    and_(
                        eq(var('s3k_ceiling_attach_eligible'), 1),
                        and_(
                            eq(var('grounded'), 0),
                            or_(
                                and_(
                                    eq(var('s3k_body_direction'), 2),
                                    eq(
                                        mod(
                                            floor(
                                                div(
                                                    mod(
                                                        round_(var('s3k_sensor_angle') * -0.7111111111111111) + 32,
                                                        256,
                                                    ),
                                                    64,
                                                ),
                                            ),
                                            2,
                                        ),
                                        1,
                                    ),
                                ),
                                and_(
                                    eq(var('s3k_body_direction') % 2, 1),
                                    lt(
                                        mod(
                                            sub(
                                                round_(var('s3k_sensor_angle') * -0.7111111111111111) - 65,
                                                (3 - var('s3k_body_direction')) * 47.5,
                                            ),
                                            256,
                                        ),
                                        31 + (3 - var('s3k_body_direction')) / 2,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ):
                    call('s3k attach ceiling')
                with elif_(
                    or_(
                        not_(eq(var('grounded'), 1)),
                        gt(abs_((var('s3k_sensor_angle') - var('surface_angle') + 180) % 360 - 180), text(65)),
                    ),
                ):
                    change('player_x', var('s3k_sensor_dx') * var('s3k_sensor_distance'))
                    change('player_y', var('s3k_sensor_dy') * var('s3k_sensor_distance'))
                    call('s3k cancel inward')
                    with if_(eq(var('s3k_body_direction'), 2)):
                        replace('scene registers', 6, 0)
        change('s3k_body_direction', 1)


@actor.define('physics reset', at=(24906, 154115))
def physics_reset():  # noqa: PLR0915
    note('Let go of the Carnival Night cannons and wheels.', at=(25560, 154207), size=(320, 120), minimized=True)
    call('run code at %s', 151584)
    set_('player_x', item('scene registers', 38))
    set_('player_y', item('scene registers', 39))
    call('hcz boss2 motion / vx')
    set_('surface_angle', 0)
    set_('grounded', 0)
    set_('facing', var('checkpoint_facing'))
    set_('rings', 0)
    set_('boost', 100)
    set_('rolling', 0)
    set_('aiz_tumble', num(0))
    replace('simulation registers', 87, num(0))
    set_('Island forced roll', num(0))
    set_('spin_charge', 0)
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    replace('scene registers', 5, 0)
    set_('coyote_ticks', 0)
    replace('scene registers', 6, 0)
    set_('homing_active', 0)
    set_('target_valid', 0)
    replace('scene registers', 7, 0)
    set_('boost_active', 0)
    set_('air_boost_ticks', 0)
    set_('air_dash_ticks', 0)
    set_('dash_recovery_ticks', 0)
    set_('dash_direction', var('checkpoint_facing'))
    set_('stomp_active', 0)
    set_('invulnerable_ticks', 0)
    set_('ring_loss', 0)
    set_('player_pose', 'idle')
    set_('peak_speed', 0)
    set_('ground_angle_abs_peak', 0)
    set_('skid_active', 0)
    set_('skid_ticks', 0)
    set_('skid_facing', var('checkpoint_facing'))
    replace('scene registers', 9, 0)
    set_('in_water', 0)
    set_('water_index', 0)
    set_('water_splash_ticks', 0)
    set_('obj_shield', 0)
    call('physics update water')
    set_('water_splash_ticks', 0)
    call('physics record input')
    set_('previous_x', var('player_x'))
    set_('previous_y', var('player_y'))
    call('reset player combat state')
    set_('s3k_boost_direction', 0)
    replace('scene registers', 15, 0)
    replace('scene registers', 35, 0)
    set_('s3k_slide_active', 0)
    set_('icz_slide_active', num(0))
    set_('s3k_idle_ticks', 0)
    set_('s3k_homing_scale', 1)
    set_('s3k_homing_was_active', 0)
    set_('s3k_collision_plane', item('scene registers', 19))
    set_('s3k_path_changed', 0)
    set_('s3k_deep_recoveries', 0)
    set_('s3k_water_running', 0)
    set_('hurt_active', 0)
    set_('s3k_hurt_ticks', 0)
    replace('scene registers', 18, 0)
    set_('s3k_dead', 0)
    set_('s3k_dead_ticks', 0)
    replace('scene registers', 13, 0)
    set_('s3k_speed_mul', 1)
    set_('s3k_air_cap', 8)
    replace('scene registers', 14, 0)
    set_('surface_angle', 0)
    set_('grounded', 1)
    call('run 2 stored routines %s %s', text(141024), text(136678))
    call('run code at %s', 129855)
    call('s3k ground contact')
    call('camera reset')


@actor.define('physics substep', at=(26347, 154115))
def physics_substep():  # noqa: PLR0915
    set_('s3k_step_was_grounded', var('grounded'))
    with if_(eq(var('s3k_jump_nudge_x'), 0)):
        set_('previous_x', var('player_x'))
    with else_():
        set_('previous_x', var('player_x') - var('s3k_jump_nudge_x'))
        set_('s3k_jump_nudge_x', 0)
    set_('previous_y', var('player_y'))
    change('player_x', var('vx') / var('step_count'))
    change('player_y', var('vy') / var('step_count'))
    with if_(lt(var('player_x'), var('collision_radius'))):
        set_('player_x', var('collision_radius'))
        set_('vx', 0)
        set_('ground_speed', 0)
    with if_(gt(var('player_x'), var('stage_length') - var('collision_radius'))):
        set_('player_x', var('stage_length') - var('collision_radius'))
        set_('vx', 0)
        set_('ground_speed', 0)
    call('s3k path tick')
    with if_(eq(var('grounded'), 1)):
        with if_(eq(var('s3k_water_running'), 1)):
            call('s3k water support')
        with else_():
            call('s3k ground contact')
    note(
        'HCZ2 water slides (sub_717C): plane B 10-chunk slide check via VM, -0.25/tick push toward -8, move_lock 5 '
        'exit.',
        at=(27760, 155519),
        size=(360, 110),
        minimized=True,
    )
    with if_(eq(var('campaign act index'), num(4))):
        call('run code at %s', 96551)
        with if_(eq(var('obj_ax'), num(1))):
            with if_(gt(floor(var('ground_speed')), -8)):
                change('ground_speed', div('-0.25', var('step_count')))
            call('run code at %s', 96621)
            set_('s3k_slide_active', num('1'))
        with elif_(eq(var('s3k_slide_active'), num(1))):
            set_('s3k_slide_active', num(0))
            set_('move_lock', num(5))
    call('s3k body contacts step')
    call('s3k platform contact')
    with if_(eq(var('grounded'), 1)):
        replace('scene registers', 18, 0)
        with if_(eq(var('hurt_active'), 1)):
            set_('hurt_active', 0)
            call('hcz boss2 motion / vx')
            set_('rolling', 0)
            replace('scene registers', 5, 0)
            set_('invulnerable_ticks', 120)
            with if_(gt(var('Island forced roll'), 0)):
                replace('simulation registers', 87, num(0))
                set_('Island forced roll', num(0))
    with if_(and_(eq(var('grounded'), 1), not_(eq(var('s3k_step_was_grounded'), 1)))):
        call('s3k air landing')
    with if_(and_(gt(var('Island forced roll'), 0), and_(eq(var('grounded'), num(1)), eq(var('rolling'), num(0))))):
        with if_(eq(var('s3k_step_was_grounded'), num(1))):
            set_('rolling', num('1'))
        with else_():
            set_('Island forced roll', num(0))
            call('run code at %s', text(99251))
    call('physics update water')
    with if_(and_(eq(var('homing_active'), 1), eq(var('target_valid'), 1))):
        set_(
            'homing_distance',
            sqrt(
                add(
                    (var('target_x') - var('player_x')) * (var('target_x') - var('player_x')),
                    (var('target_y') - var('player_y')) * (var('target_y') - var('player_y')),
                ),
            ),
        )
        with if_(lt(var('homing_distance'), text(14))):
            replace('scene registers', 7, var('target_index'))
            set_('homing_active', 0)
            replace('scene registers', 18, 0)
            set_('air_action_used', 0)
            set_('vx', 0)
            set_('ground_speed', 0)
            set_('vy', 4.5)
            with if_(eq(var('in_water'), 1)):
                set_('vy', 2.5)
            replace('scene registers', 6, 0)


@actor.define('s3k keys apply', at=(22628, 158627))
def s3k_keys_apply():
    set_('read multiply in s3k keys apply', (var('opt_keys') - 1) * 6)
    set_('s3k_key_left', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 1))
    set_('s3k_key_right', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 2))
    set_('s3k_key_up', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 3))
    set_('s3k_key_down', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 4))
    set_('s3k_key_jump', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 5))
    set_('s3k_key_boost', item('s3k_key_layouts', var('read multiply in s3k keys apply') + 6))


@actor.define('s3k random number', at=(24366, 158627))
def s3k_random_number():
    with if_(eq(item('scene registers', 70) % 65536, 0)):
        replace('scene registers', 70, 711800411)
    set_('s3k_rng_word', item('scene registers', 70) * 41 % 4294967296)
    replace('scene registers', 70, var('s3k_rng_word') % 65536)
    set_('s3k_rng_word', (item('scene registers', 70) + floor(var('s3k_rng_word') / 65536)) % 65536)
    replace('scene registers', 70, var('s3k_rng_word') * 65536 + item('scene registers', 70))


@actor.define('s3k look tick', at=(64, 165636))
def s3k_look_tick():
    with if_(
        and_(
            and_(
                and_(
                    and_(
                        and_(
                            and_(
                                and_(
                                    and_(
                                        and_(eq(var('grounded'), 1), eq(var('obj_player_pose'), '')),
                                        lt(abs_(var('ground_speed')), text(0.1)),
                                    ),
                                    eq(var('input_axis'), 0),
                                ),
                                lt(abs_(var('surface_angle')), text(45)),
                            ),
                            not_(eq(var('rolling'), 1)),
                        ),
                        eq(var('spin_charge'), 0),
                    ),
                    not_(eq(var('hurt_active'), 1)),
                ),
                not_(eq(var('obj_controlled'), 1)),
            ),
            not_(eq(item('scene registers', 51), 1)),
        ),
    ):
        with if_(eq(var('s3k_held_down'), 1)):
            with if_(eq(var('s3k_look_state'), 2)):
                change('s3k_look_ticks', 1)
            with else_():
                set_('s3k_look_ticks', 0)
            set_('s3k_look_state', 2)
        with elif_(eq(item('scene registers', 77), 1)):
            with if_(eq(var('s3k_look_state'), 1)):
                change('s3k_look_ticks', 1)
            with else_():
                set_('s3k_look_ticks', 0)
            set_('s3k_look_state', 1)
        with else_():
            set_('s3k_look_state', 0)
            set_('s3k_look_ticks', 0)
    with else_():
        set_('s3k_look_state', 0)
        set_('s3k_look_ticks', 0)
    with if_(and_(gt(var('s3k_look_state'), text(0)), not_(lt(var('s3k_look_ticks'), text(60))))):
        with if_(eq(var('s3k_look_state'), 1)):
            change('s3k_look_offset', 2)
            with if_(gt(var('s3k_look_offset'), text(96))):
                set_('s3k_look_offset', 96)
        with else_():
            change('s3k_look_offset', -2)
            with if_(lt(var('s3k_look_offset'), text(-96))):
                set_('s3k_look_offset', -96)
    with elif_(gt(var('s3k_look_offset'), text(0))):
        change('s3k_look_offset', -2)
        with if_(lt(var('s3k_look_offset'), text(0))):
            set_('s3k_look_offset', 0)
    with elif_(lt(var('s3k_look_offset'), text(0))):
        change('s3k_look_offset', 2)
        with if_(gt(var('s3k_look_offset'), text(0))):
            set_('s3k_look_offset', 0)
    with if_(eq(item('scene registers', 51), 1)):
        set_('s3k_look_offset', 0)


@actor.define('s3k progress tick', at=(4886, 165636))
def s3k_progress_tick():
    with if_(gt(item('scene registers', 61), text(9999990))):
        replace('scene registers', 61, 9999990)
    with if_(not_(lt(item('scene registers', 61), var('s3k_next_life')))):
        change('s3k_next_life', 50000)
        call('s3k extra life')
    with if_(gt(var('rings'), text(999))):
        set_('rings', 999)
    with if_(not_(lt(var('rings'), text(100)))):
        with if_(lt(item('scene registers', 11) % 4, text(2))):
            replace('scene registers', 11, item('scene registers', 11) + 2)
            call('s3k extra life')
        with elif_(and_(not_(lt(var('rings'), text(200))), lt(item('scene registers', 11) % 8, text(4)))):
            replace('scene registers', 11, item('scene registers', 11) + 4)
            call('s3k extra life')


@actor.define('s3k extra life', at=(6750, 165636))
def s3k_extra_life():
    change('lives', 1)
    with if_(gt(var('lives'), text(99))):
        set_('lives', 99)
    with if_(gt(var('s3k_transition_state'), text(0))):
        broadcast('sfx_one_up')
    with else_():
        set_('s3k_music_once_name', '1-up')
        broadcast('music_once')


@actor.define('s3k over start', at=(8004, 165636))
def s3k_over_start():
    set_('s3k_over_ticks', 0)
    set_('s3k_music_once_name', 'game-over')
    broadcast('music_once')


@actor.define('s3k over tick', warp=False, at=(9270, 165636))
def s3k_over_tick():
    change('s3k_over_ticks', 1)
    with if_(
        and_(
            gt(var('s3k_over_ticks'), text(18)),
            or_(
                or_(
                    or_(eq(var('confirm_edge'), 1), and_(key_pressed(menu('x')), not_(eq(var('menu_x_prev'), 1)))),
                    and_(key_pressed(menu('enter')), not_(eq(var('enter_prev'), 1))),
                ),
                not_(lt(var('s3k_over_ticks'), text(498))),
            ),
        ),
    ):
        with if_(eq(var('s3k_over'), 1)):
            set_('mode', 'title')
            set_('title_row', 1)
            set_('s3k_transition_state', 0)
            set_('s3k_transition_lock', 0)
            broadcast('audio_stop')
            set_('s3k_over', 0)
            set_('s3k_dead', 0)
        with else_():
            replace('scene registers', 68, 0)
            note('Clear saved cross-act timer on TIME OVER (loc_2D680).', at=(9800, 166352), size=(300, 84), minimized=True)
            set_('s3k_saved_timer', num(0))
            replace('scene registers', 69, 0)
            set_('s3k_over', 0)
            call('s3k dead respawn')


@actor.define('s3k player pose update', at=(29200, 165636))
def s3k_player_pose_update():  # noqa: PLR0915
    set_('obj_previous_pose', var('obj_player_pose'))
    set_('obj_previous_pose_object', var('obj_player_pose_object'))
    call(
        's3k player pose update / obj_player_pose %s %s %s %s %s',
        text(''),
        text(0),
        var('facing'),
        var('player_x'),
        var('player_y'),
    )
    with if_(eq(var('s3k_slide_active'), 1)):
        set_('obj_player_pose', 'slide')
    with if_(gt(var('obj_fan'), text(0))):
        with if_(not_(eq(var('grounded'), 1))):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('fan'),
                var('obj_fan'),
                var('facing'),
                item('obj_x', var('obj_fan')),
                item('obj_y', var('obj_fan')),
            )
    with if_(gt(item('scene registers', 127), text(0))):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('fan'),
            item('scene registers', 129),
            var('facing'),
            var('player_x'),
            var('player_y'),
        )
        with if_(not_(eq(item('scene registers', 130), 0))):
            set_('obj_player_pose_facing', 2 * lt(item('scene registers', 130), text(0)) - 1)
        with if_(lt(abs_(var('vy')), text(1))):
            set_('obj_player_pose', 'current')
    with if_(gt(var('obj_geyser'), text(0))):
        with if_(eq(var('obj_previous_pose'), 'fan')):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('fan'),
                var('obj_previous_pose_object'),
                var('facing'),
                var('player_x'),
                var('player_y'),
            )
        with else_():
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('fan'),
                var('obj_geyser'),
                var('facing'),
                var('player_x'),
                var('player_y'),
            )
    with if_(eq(var('obj_boss_controlled'), 1)):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('boss-whirlpool'),
            text(388),
            var('facing'),
            var('player_x'),
            var('player_y'),
        )
    with if_(gt(item('scene registers', 126), text(0))):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('column'),
            item('scene registers', 126),
            var('facing'),
            var('player_x'),
            var('player_y'),
        )
    with if_(gt(var('obj_conveyor'), text(0))):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('conveyor'),
            var('obj_conveyor'),
            item('obj_flip', var('obj_conveyor')),
            var('player_x'),
            item('obj_y', var('obj_conveyor')),
        )
        with if_(not_(eq(var('input_axis'), 0))):
            set_('obj_player_pose_facing', var('input_axis'))
    with if_(gt(var('obj_grab'), text(0))):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('hand'),
            var('obj_grab'),
            item('obj_flip', var('obj_grab')),
            item('obj_x', var('obj_grab')) - 2 * item('obj_flip', var('obj_grab')),
            item('obj_y', var('obj_grab')) + item('obj_top', var('obj_grab')) + var('collision_radius'),
        )
    set_('cached 1', item('scene registers', 123))
    with if_(gt(var('cached 1'), text(0))):
        set_('obj_player_pose', 'bar')
        set_('obj_player_pose_object', var('cached 1'))
        set_('obj_player_pose_facing', item('scene registers', 124))
        set_('obj_player_anchor_x', item('obj_x', var('cached 1')))
        set_('obj_player_anchor_y', var('player_y'))
    call('pose Carnival Night riders')
    with if_(eq(var('campaign zone'), num(1))):
        set_('cached 1', item('simulation registers', 77))
        note(
            'Slot 77 holds the handle. The last link sets the angle. Timer zero means grip, otherwise spin. The '
            'clock adds one below.',
            at=(30640, 168256),
            size=(290, 120),
            minimized=True,
        )
        with if_(gt(var('cached 1'), 0)):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('vineGrip'),
                var('cached 1'),
                var('facing'),
                item('obj_x', var('cached 1')),
                item('obj_y', var('cached 1')),
            )
            set_(
                'obj_player_pose_ticks',
                floor(item('obj_vx', var('obj_player_pose_object') - 1) / 256) * var('facing'),
            )
            with if_(eq(item('obj_timer', var('obj_player_pose_object')), num(0))):
                set_(
                    'obj_player_pose_ticks',
                    item('Island vine grip ticks', floor((var('obj_player_pose_ticks') + 8) % 256 / 16) + 1),
                )
            with else_():
                set_('obj_player_pose', 'vineSpin')
                set_('obj_player_pose_ticks', floor((var('obj_player_pose_ticks') + 16) % 256 / 32))
            set_('obj_previous_pose', var('obj_player_pose'))
            set_('obj_previous_pose_object', var('obj_player_pose_object'))
            change('obj_player_pose_ticks', -1)
        note(
            'Tree frames 105 to 107 hold cell 0. 108 to 119 select cells 0 to 11. The clock adds one below.',
            at=(30640, 168984),
            size=(290, 120),
            minimized=True,
        )
        with if_(gt(item('simulation registers', 210), 0)):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('hollowTree'),
                item('simulation registers', 210),
                var('facing'),
                var('player_x'),
                var('player_y'),
            )
            set_('obj_previous_pose', 'hollowTree')
            set_('obj_previous_pose_object', var('obj_player_pose_object'))
            set_('obj_player_pose_ticks', item('simulation registers', 214) - 109)
            with if_(lt(var('obj_player_pose_ticks'), -1)):
                set_('obj_player_pose_ticks', num(-1))
        note(
            actor_data.baked_text('campaign_simulation.player', 'opening knockout note'),
            at=(30640, 169408),
            size=(290, 110),
            minimized=True,
        )
        with if_(and_(eq(var('campaign act index'), num(1)), gt(item('scene registers', 204), 0))):
            with if_(lt(item('scene registers', 178), item('scene registers', 204) + 27)):
                call(
                    's3k player pose update / obj_player_pose %s %s %s %s %s',
                    text('aizKnockout'),
                    0,
                    '1',
                    var('player_x'),
                    var('player_y'),
                )
    set_('lbz_grapple_row', item('simulation registers', 868))
    with if_(gt(var('lbz_grapple_row'), 0)):
        set_('obj_player_pose', 'hang')
        set_('obj_player_pose_object', var('lbz_grapple_row'))
    note(
        'The drum picks the twirl cell. The pose counter below adds back the 1.',
        at=(30640, 169912),
        size=(320, 120),
        minimized=True,
    )
    with if_(
        and_(gt(item('simulation registers', 923), 0), eq(item('simulation registers', 923), var('obj_standing'))),
    ):
        call(
            's3k player pose update / obj_player_pose %s %s %s %s %s',
            text('twirl'),
            var('obj_standing'),
            var('facing'),
            var('player_x'),
            var('player_y'),
        )
        set_('obj_previous_pose', 'twirl')
        set_('obj_previous_pose_object', var('obj_standing'))
        set_('obj_player_pose_ticks', item('simulation registers', 925) - 1)
    with if_(eq(var('obj_player_pose'), '')):
        set_('obj_player_pose_ticks', 0)
    with elif_(
        and_(
            eq(var('obj_player_pose'), var('obj_previous_pose')),
            eq(var('obj_player_pose_object'), var('obj_previous_pose_object')),
        ),
    ):
        change('obj_player_pose_ticks', 1)
    with else_():
        set_('obj_player_pose_ticks', 1)
    note(
        'rampTumble cells 0..11 via floor((aiz_tumble + 11) / 22), clamped at 11; obj_controlled == 0 preserves '
        'vine and hollowTree.',
        at=(30640, 170600),
        size=(320, 120),
        minimized=True,
    )
    with if_(
        and_(
            and_(gt(var('aiz_tumble'), 0), eq(var('player_pose'), 'fall')),
            eq(var('obj_controlled') + var('air_boost_ticks') + var('air_dash_ticks'), num(0)),
        ),
    ):
        set_('obj_player_pose', 'rampTumble')
        set_('obj_player_pose_ticks', floor((var('aiz_tumble') + 11) / 22) - gt(var('aiz_tumble'), 252))


@actor.define('s3k scattered ring reset', at=(17205, 165636))
def s3k_scattered_ring_reset():
    set_('obj_ring_ticks', 0)
    set_('obj_ring_accum', 0)
    set_('obj_ring_row', var('campaign first spill'))
    with repeat(whole(32)):
        replace('obj_active', var('obj_ring_row'), 0)
        replace('obj_timer', var('obj_ring_row'), 0)
        replace('obj_cooldown', var('obj_ring_row'), 0)
        change('obj_ring_row', 1)


@actor.define('s3k scatter rings', at=(18602, 165636))
def s3k_scatter_rings():
    call('s3k scattered ring reset')
    set_('obj_ring_count', var('ring_loss'))
    with if_(gt(var('obj_ring_count'), text(32))):
        set_('obj_ring_count', 32)
    set_('obj_ring_ticks', 255)
    set_('obj_ring_row', var('campaign first spill'))
    with repeat(var('obj_ring_count')):
        replace('obj_active', var('obj_ring_row'), 1)
        replace('obj_timer', var('obj_ring_row'), 255)
        replace('obj_cooldown', var('obj_ring_row'), 64)
        replace('obj_state', var('obj_ring_row'), 0)
        replace('obj_frame', var('obj_ring_row'), 0)
        replace('obj_x', var('obj_ring_row'), var('player_x'))
        replace('obj_y', var('obj_ring_row'), var('player_y'))
        set_('cached 1', var('obj_ring_row') - var('campaign first spill') + 1)
        call(
            'hcz boss2 motion / obj_vx %s %s %s',
            var('obj_ring_row'),
            item('obj_ring_launch_x', var('cached 1')),
            item('obj_ring_launch_y', var('cached 1')),
        )
        change('obj_ring_spawned', 1)
        change('obj_ring_row', 1)


@actor.define('s3k attracted ring drop', at=(21337, 165636))
def s3k_attracted_ring_drop():
    set_('obj_j', 0)
    set_('obj_ring_row', var('campaign first spill'))
    with repeat(whole(32)):
        with if_(gt(item('obj_active', var('obj_ring_row')), text(0))):
            replace('obj_timer', var('obj_ring_row'), 255)
        with elif_(eq(var('obj_j'), 0)):
            set_('obj_j', var('obj_ring_row'))
        change('obj_ring_row', 1)
    with if_(gt(var('obj_j'), text(0))):
        set_('obj_ring_ticks', 255)
        replace('obj_active', var('obj_j'), 1)
        replace('obj_timer', var('obj_j'), 255)
        replace('obj_cooldown', var('obj_j'), 0)
        replace('obj_state', var('obj_j'), 0)
        replace('obj_frame', var('obj_j'), floor(var('obj_ring_accum') / 512) % 4)
        replace('obj_x', var('obj_j'), item('obj_x', var('obj_i')))
        replace('obj_y', var('obj_j'), item('obj_y', var('obj_i')))
        replace('obj_vx', var('obj_j'), item('obj_vx', var('obj_i')))
        replace('obj_vy', var('obj_j'), item('obj_vy', var('obj_i')))
        with if_(lt(abs_(item('obj_x', var('obj_i')) - var('camera_x')), text(320))):
            with if_(lt(abs_(item('obj_y', var('obj_i')) - var('camera_y')), text(250))):
                append('obj_slots', var('obj_j'))
    replace('obj_active', var('obj_i'), 0)


@actor.define('s3k scattered ring motion', at=(23076, 165636))
def s3k_scattered_ring_motion():
    set_('obj_ring_saved_plane', var('s3k_collision_plane'))
    with if_(gt(var('obj_ring_ticks'), text(0))):
        note(
            'Dropped rings always land on the main path. Sonic gets his own path back after the loop.',
            at=(24300, 165700),
            size=(300, 80),
            minimized=True,
        )
        set_('s3k_collision_plane', 0)
        set_('obj_ring_accum', (var('obj_ring_accum') + var('obj_ring_ticks')) % 65536)
        change('obj_ring_ticks', -1)
        set_('obj_ring_row', var('campaign first spill'))
        with repeat(whole(32)):
            with if_(gt(item('obj_active', var('obj_ring_row')), text(0))):
                replace('obj_timer', var('obj_ring_row'), item('obj_timer', var('obj_ring_row')) - 1)
                set_('obj_ring_floor_y', item('obj_y', var('obj_ring_row')) - 8)
                set_('obj_ring_step_y', item('obj_vy', var('obj_ring_row')))
                call('hcz boss2 motion / obj_x 2 %s', var('obj_ring_row'))
                replace('obj_vy', var('obj_ring_row'), item('obj_vy', var('obj_ring_row')) - 0.09375)
                with if_(lt(var('obj_ring_step_y'), text(0))):
                    set_('s3k_sensor_x', item('obj_x', var('obj_ring_row')))
                    set_('s3k_sensor_y', var('obj_ring_floor_y'))
                    set_('s3k_sensor_direction', 0)
                    replace('scene registers', 27, 1)
                    replace('scene registers', 29, -16)
                    replace('scene registers', 30, 0 - var('obj_ring_step_y') + 0.25)
                    call('s3k sensor')
                    with if_(eq(item('scene registers', 28), 1)):
                        with if_(not_(gt(var('s3k_sensor_distance'), 0 - var('obj_ring_step_y')))):
                            replace(
                                'obj_y',
                                var('obj_ring_row'),
                                var('obj_ring_floor_y') - var('s3k_sensor_distance') + 8,
                            )
                            replace('obj_vy', var('obj_ring_row'), item('obj_vy', var('obj_ring_row')) * -0.75)
                replace('obj_frame', var('obj_ring_row'), floor(var('obj_ring_accum') / 512) % 4)
                with if_(lt(item('obj_timer', var('obj_ring_row')), text(1))):
                    replace('obj_active', var('obj_ring_row'), 0)
            change('obj_ring_row', 1)
    set_('s3k_collision_plane', var('obj_ring_saved_plane'))


@actor.define('s3k body contacts', at=(24481, 179560))
def s3k_body_contacts():
    call('read s3k body contacts step and')
    set_('s3k_ceiling_attach_eligible', var('result read s3k body contacts step and'))
    call('s3k body probes')


@actor.define('s3k arctan / s3k_arctan, s3k_arctan_ax', at=(25020, 219591))
def s3k_arctan_s3k_arctan_s3k_arctan_ax():
    with if_(and_(eq(var('s3k_arctan_x'), num(0)), eq(var('s3k_arctan_y'), num(0)))):
        replace('simulation registers', 171, num(64))
    with else_():
        set_('s3k_arctan_ax', abs_(var('s3k_arctan_x')))
        set_('s3k_arctan_ay', abs_(var('s3k_arctan_y')))
        with if_(lt(var('s3k_arctan_ay'), var('s3k_arctan_ax'))):
            replace(
                'simulation registers',
                171,
                item('s3k_arctan_table', floor(var('s3k_arctan_ay') * 256 / var('s3k_arctan_ax')) + 1),
            )
        with else_():
            replace(
                'simulation registers',
                171,
                64 - item('s3k_arctan_table', floor(var('s3k_arctan_ax') * 256 / var('s3k_arctan_ay')) + 1),
            )
        with if_(lt(var('s3k_arctan_x'), 0)):
            replace('simulation registers', 171, 128 - item('simulation registers', 171))
        with if_(lt(var('s3k_arctan_y'), 0)):
            replace('simulation registers', 171, 256 - item('simulation registers', 171))


@actor.define('s3k attach ceiling / vx', at=(9591, 221295))
def s3k_attach_ceiling_vx():
    call(
        'physics air input / vx %s %s',
        cos(var('surface_angle')) * var('ground_speed'),
        sin(var('surface_angle')) * var('ground_speed'),
    )


@actor.define('physics air input / air_dash_ticks', at=(16287, 221295))
def physics_air_input_air_dash_ticks():
    set_('air_dash_ticks', 0)
    set_('dash_recovery_ticks', 0)
    set_('air_boost_ticks', 0)


@actor.define('s3k attach ceiling / player_x', at=(19036, 221295))
def s3k_attach_ceiling_player_x():
    set_('player_x', var('s3k_ground_x') - sin(var('surface_angle')) * var('collision_radius'))
    set_('player_y', var('s3k_ground_y') + cos(var('surface_angle')) * var('collision_radius'))


@actor.define('s3k ground contact / branch', at=(22002, 221295))
def s3k_ground_contact_branch():
    call('s3k sensor')
    with if_(and_(not_(eq(item('scene registers', 28), 1)), eq(var('s3k_sensor_origin_inside'), 1))):
        call('store ground probe register')
        change('s3k_deep_recoveries', 1)
        call('s3k sensor')


@actor.define('physics air input / vx', at=(23878, 221295))
def physics_air_input_vx():
    with if_(lt(var('vx'), text(-48))):
        set_('vx', -48)
    with if_(gt(var('vx'), text(48))):
        set_('vx', 48)
    with if_(lt(var('vy'), text(-24))):
        set_('vy', -24)
    with if_(gt(var('vy'), text(24))):
        set_('vy', 24)


@actor.define('s3k air landing / facing %s', 'value', at=(24989, 221295))
def s3k_air_landing_facing():
    with if_(not_(eq(arg('value'), 0))):
        set_('facing', 1 - 2 * lt(arg('value'), text(0)))


@actor.define('s3k attach ceiling / jump_cut_possible', at=(1561, 222636))
def s3k_attach_ceiling_jump_cut_possible():
    replace('scene registers', 6, 0)
    set_('stomp_active', 0)
    set_('homing_active', 0)
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    call('physics air input / air_dash_ticks')
    set_('rolling', and_(eq(var('s3k_held_down'), 1), gt(abs_(var('ground_speed')), text(0.7))))
    with if_(gt(var('Island forced roll'), 0)):
        set_('rolling', num('1'))


@actor.define('physics damage / branch', at=(3336, 222636))
def physics_damage_branch():
    set_('grounded', 0)
    set_('homing_active', 0)
    set_('stomp_active', 0)
    set_('spin_charge', 0)
    set_('rolling', 0)
    call(
        'physics air input / vx %s %s',
        var('facing') * -4 * var('environment_speed'),
        4.5 * var('environment_speed'),
    )
    set_('air_action_used', 1)
    replace('scene registers', 6, 0)
    set_('player_pose', 'hurt')
    set_('air_dash_ticks', 0)
    set_('dash_recovery_ticks', 0)
    set_('air_boost_ticks', 0)
    set_('boost_active', 0)
    set_('skid_active', 0)
    set_('skid_ticks', 0)
    set_('coyote_ticks', 0)
    replace('scene registers', 5, 0)
    call('s3k cancel air moves')
    set_('obj_boss_controlled', 0)
    set_('hurt_active', 1)
    set_('s3k_hurt_ticks', 0)
    replace('scene registers', 18, 0)
    set_('s3k_hurt_facing', -1)
    with if_(lt(var('player_x'), item('scene registers', 17))):
        set_('s3k_hurt_facing', 1)
    call('physics air input / vx %s %s', var('s3k_hurt_facing') * -2, text(4))
    with if_(eq(var('in_water'), 1)):
        call('physics air input / vx %s %s', var('s3k_hurt_facing') * -1, text(2))
    set_('facing', var('s3k_hurt_facing'))
    replace('scene registers', 127, 0)
    set_('obj_controlled', 0)
    replace('scene registers', 123, 0)
    set_('obj_grab', 0)
    replace('scene registers', 35, 0)


@actor.define('read s3k body contacts step and', at=(8906, 222636))
def read_s3k_body_contacts_step_and():
    set_(
        'result read s3k body contacts step and',
        and_(
            not_(eq(var('obj_controlled'), 1)),
            and_(not_(eq(var('grounded'), 1)), and_(gt(var('vy'), text(0)), not_(lt(var('vy'), abs_(var('vx')))))),
        ),
    )


@actor.define('read physics tick mathop', at=(11596, 222636))
def read_physics_tick_mathop():
    set_('result read physics tick mathop', sqrt(var('vx') * var('vx') + var('vy') * var('vy')))


@actor.define('read s3k ground contact mod', at=(13255, 222636))
def read_s3k_ground_contact_mod():
    set_('result read s3k ground contact mod', floor((var('surface_angle') + 45) / 90) % 4)


@actor.define('physics air input / vx %s %s', 'value', 'value 2', at=(15053, 222636))
def physics_air_input_vx_2():
    set_('vx', arg('value'))
    set_('vy', arg('value 2'))


@actor.define(
    's3k player pose update / obj_player_pose %s %s %s %s %s',
    'value',
    'value 2',
    'value 3',
    'value 4',
    'value 5',
    at=(19230, 222636),
)
def s3k_player_pose_update_obj_player_pose():
    set_('obj_player_pose', arg('value'))
    set_('obj_player_pose_object', arg('value 2'))
    set_('obj_player_pose_facing', arg('value 3'))
    set_('obj_player_anchor_x', arg('value 4'))
    set_('obj_player_anchor_y', arg('value 5'))


@actor.define('clear drop dash charge', at=(44700, 4164))
def clear_drop_dash_charge():
    set_('s3k_drop_armed', 0)
    set_('s3k_drop_charge', 0)
    set_('s3k_drop_ready', 0)


@actor.define('sample homing ray tile', at=(44700, 4864))
def sample_homing_ray_tile():
    call('s3k tile point')
    set_('obj_ray_empty', 1)
    with if_(gt(var('s3k_probe_solidity'), text(0))):
        with if_(gt(item('scene registers', 26), text(0))):
            set_('obj_ray_empty', 0)


@actor.define('snap player to surface', at=(44700, 7668))
def snap_player_to_surface():
    set_('s3k_ground_x', var('s3k_sensor_x') + var('s3k_sensor_dx') * var('s3k_sensor_distance'))
    set_('s3k_ground_y', var('s3k_sensor_y') + var('s3k_sensor_dy') * var('s3k_sensor_distance'))
    set_('surface_angle', var('s3k_sensor_angle'))


@actor.define('reset player combat state', at=(44700, 8624))
def reset_player_combat_state():
    call('s3k cancel air moves')
    set_('obj_invincibility_ticks', 0)
    set_('obj_boss_controlled', 0)
    set_('move_lock', 0)
    replace('scene registers', 31, 0)
    set_('s3k_drop_release_ticks', 0)
    set_('s3k_shield_used', 0)


@actor.define('clamp fall speed', at=(46900, 844))
def clamp_fall_speed():
    with if_(and_(eq(var('in_water'), 1), eq(var('stomp_active'), 1))):
        with if_(lt(var('vy'), text(-9))):
            set_('vy', -9)


@actor.define('store ground probe register', at=(46900, 2500))
def store_ground_probe_register():
    replace('scene registers', 29, 0 - (var('collision_radius') * 2 + 4))
