# scratch_edition/actors/player/sonic.py
# the sonic sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, arg, broadcast, call, ceiling, change, cos, direction, div, elif_, else_, eq, floor, go_to, gt,
    if_, item, lt, mod, mul, not_, Note, note, num, or_, point_in_direction, set_, set_effect, sin, stamp, sub,
    switch_costume, text, var, x_position, y_position,
)

actor = Sprite('sonic', layer=5, visible=False, size=212.5, current_costume=128)
actor.variables = {
    'sonic_render_angle': 0,
    'sonic_run_phase': 0,
    'sonic_run_rate': 0,
    'sonic_idle_tick': 0,
    'sonic_charge_ticks': 0,
    'sonic_previous_charge': 0,
    'sonic_body_lift': 0,
    'sonic_drawn': 0,
    'sonic_step': 0,
    'sonic_step_last': 0,
    'sonic_flash_shown': -1,
    'Sonic paired frame': 0,
    'Sonic dash pose frame': 0,
    'Sonic public costume': 1,
    'player frame': 1,
    'body screen x': 0,
    'body screen y': 0,
    'row distance': 0,
}
actor.lists = actor_data.lists('player.sonic')
actor.costumes = actor_data.costumes('player.sonic')


@actor.define('sonic run reset warp', at=(0, 0))
def sonic_run_reset_warp():
    set_('sonic_run_phase', 0)
    set_('sonic_charge_ticks', 0)
    set_('sonic_previous_charge', 0)
    set_('sonic_flash_shown', -1)


@actor.define('move Sonic to %s %s', 'x', 'y', at=(0, 240))
def move_sonic_to():
    set_('s3k_fence_costume', var('Sonic public costume'))
    switch_costume(add(422, 0))
    go_to(arg('x'), arg('y'))


@actor.define('place Sonic at upright feet', at=(0, 480))
def place_sonic_at_upright_feet():
    call('move Sonic to %s %s', var('player_x') - var('camera_x'), var('player_y') - var('camera_y') - 11)
    point_in_direction(90)


@actor.define(
    'wear original Sonic pose %s',
    'pose',
    at=(5300, 4200),
    note=Note(
        'Wet costumes start 434 slots after their dry poses. Island vine grips use a separate palette at +862.',
        at=(5830, 4200),
        size=(360, 140),
    ),
)
def wear_original_sonic_pose():
    set_('Sonic public costume', arg('pose') + 0)


@actor.define(
    'cycle tick %s every %s for %s facing %s pose offset %s',
    'tick',
    'ticks per frame',
    'frame count',
    'direction',
    'pose offset',
    defaults=('', '', '', '', '0'),
    at=(0, 1060),
)
def cycle_tick_every_for_facing_pose_offset():
    set_(
        'Sonic paired frame',
        floor(arg('tick') / arg('ticks per frame')) % arg('frame count') * 2 + 1 + lt(arg('direction'), text(0)),
    )
    with if_(gt(arg('pose offset'), text(0))):
        call('wear original Sonic pose %s', arg('pose offset') + var('Sonic paired frame'))


# the cycle period can be a literal or a spin-charge expression
def _cycle_pose(tick, *, every, frames, facing, offset):
    call(
        'cycle tick %s every %s for %s facing %s pose offset %s',
        tick,
        every,
        text(frames),
        facing,
        text(offset),
    )


@actor.define('check Sonic visibility', at=(0, 1260))
def check_sonic_visibility():
    with if_(
        or_(
            and_(
                and_(gt(var('invulnerable_ticks'), text(0)), lt(var('invulnerable_ticks') % 8, text(4))),
                not_(eq(var('hurt_active'), 1)),
            ),
            not_(and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2)))),
        ),
    ):
        set_('sonic_drawn', 0)
    with else_():
        set_('sonic_drawn', '1')


@actor.define('check Sonic visibility while held', at=(0, 1480))
def check_sonic_visibility_while_held():
    with if_(
        or_(
            and_(
                and_(gt(var('invulnerable_ticks'), text(0)), lt(var('invulnerable_ticks') % 8, text(4))),
                not_(eq(var('hurt_active'), 1)),
            ),
            not_(
                and_(and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2))), eq(var('s3k_player_hold'), 0)),
            ),
        ),
    ):
        set_('sonic_drawn', 0)
    with else_():
        set_('sonic_drawn', '1')


@actor.define('sonic pose warp', at=(600, 0))
def sonic_pose_warp():  # noqa: PLR0915
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('mode'), 'play')):
            with if_(gt(var('spin_charge'), text(0))):
                with if_(gt(var('spin_charge'), var('sonic_previous_charge'))):
                    set_('sonic_charge_ticks', 0)
                with else_():
                    change('sonic_charge_ticks', 2)
            set_('sonic_previous_charge', var('spin_charge'))
        set_('sonic_render_angle', 0)
        with if_(eq(var('grounded'), 1)):
            set_('sonic_render_angle', var('surface_angle'))
        set_('s3k_fence_costume', var('Sonic public costume'))
        switch_costume(add(422, 0))
        go_to(
            var('player_x') - var('camera_x') + sin(var('sonic_render_angle')) * 11,
            var('player_y') - var('camera_y') - cos(var('sonic_render_angle')) * 11,
        )
        point_in_direction(90 - var('sonic_render_angle'))
        call('wear fixed Sonic pose %s facing %s', text(1), var('facing'))
        set_('sonic_body_lift', '6.53125')
        with if_(eq(var('player_pose'), 'idle')):
            with if_(
                and_(
                    eq(var('s3k_transition_lock'), 1),
                    or_(
                        gt(var('s3k_transition_state'), text(2)),
                        and_(eq(var('s3k_transition_state'), 2), gt(var('s3k_transition_ticks'), text(70))),
                    ),
                ),
            ):
                with if_(and_(eq(var('s3k_transition_state'), 2), lt(var('s3k_transition_ticks') - 71, text(25)))):
                    _cycle_pose(var('s3k_transition_ticks') - 71, every=text(5), frames=6, facing=var('facing'), offset=170)
                with else_():
                    call('wear original Sonic pose %s', 181 + lt(var('facing'), text(0)))
                set_('sonic_body_lift', '8.921875')
            with elif_(eq(var('s3k_look_state'), 2)):
                with if_(lt(var('s3k_look_ticks'), text(9))):
                    _cycle_pose(var('s3k_look_ticks'), every=text(3), frames=4, facing=var('facing'), offset=182)
                with else_():
                    call('wear original Sonic pose %s', 189 + lt(var('facing'), text(0)))
                set_('sonic_body_lift', '3.609375')
            with elif_(eq(var('s3k_look_state'), 1)):
                with if_(lt(var('s3k_look_ticks'), text(12))):
                    _cycle_pose(var('s3k_look_ticks'), every=text(3), frames=5, facing=var('facing'), offset=190)
                with else_():
                    call('wear original Sonic pose %s', 199 + lt(var('facing'), text(0)))
                set_('sonic_body_lift', '8.125')
            with elif_(lt(var('s3k_idle_ticks'), text(300))):
                _cycle_pose(var('s3k_idle_ticks'), every=text(8), frames=6, facing=var('facing'), offset=200)
                set_('sonic_body_lift', '6.265625')
            with else_():
                set_('sonic_idle_tick', var('s3k_idle_ticks') - 300)
                with if_(not_(lt(var('sonic_idle_tick'), text(112)))):
                    set_('sonic_idle_tick', 112 + (var('sonic_idle_tick') - 112) % 120)
                _cycle_pose(var('sonic_idle_tick'), every=text(8), frames=29, facing=var('facing'), offset=0)
                call('wear original Sonic pose %s', item('idle wait facing frames', var('Sonic paired frame')))
                with if_(lt(var('sonic_idle_tick'), text(56))):
                    set_('sonic_body_lift', '4.9375')
                with else_():
                    set_('sonic_body_lift', '1.75')
        with elif_(eq(var('player_pose'), 'run')):
            set_('sonic_body_lift', '7.59375')
            set_('Sonic dash pose frame', abs_(var('ground_speed')))
            with if_(gt(var('Sonic dash pose frame'), text('10.5'))):
                set_('sonic_run_rate', var('Sonic dash pose frame') / 25)
                set_('Sonic paired frame', 142)
            with elif_(gt(var('Sonic dash pose frame'), text(5))):
                set_('sonic_run_rate', var('Sonic dash pose frame') / 20)
                with if_(gt(var('Sonic dash pose frame'), text('7.5'))):
                    set_('Sonic paired frame', 126)
                with else_():
                    set_('Sonic paired frame', 110)
            with else_():
                set_('sonic_run_rate', var('Sonic dash pose frame') / 10)
                with if_(gt(var('Sonic dash pose frame'), text(3))):
                    set_('Sonic paired frame', 94)
                with else_():
                    set_('Sonic paired frame', 78)
            with if_(or_(gt(var('Sonic dash pose frame'), text('14.5')), eq(var('boost_active'), 1))):
                _cycle_pose(var('stage_ticks'), every=text(2), frames=6, facing=var('facing'), offset=158)
            with else_():
                call(
                    'wear original Sonic pose %s',
                    add(
                        var('Sonic paired frame'),
                        floor(var('sonic_run_phase')) % 8 * 2 + 1 + lt(var('facing'), text(0)),
                    ),
                )
            with if_(eq(var('mode'), 'play')):
                set_('sonic_run_phase', (var('sonic_run_phase') + var('sonic_run_rate') * 2) % 56)
            set_('sonic_step', floor((floor(var('sonic_run_phase')) + 1) / 4) % 14)
            with if_(and_(eq(var('mode'), 'play'), not_(eq(var('sonic_step'), var('sonic_step_last'))))):
                with if_(
                    and_(
                        and_(
                            and_(eq(var('grounded'), 1), eq(var('obj_player_pose'), '')),
                            not_(eq(var('obj_controlled'), 1)),
                        ),
                        not_(or_(gt(var('Sonic dash pose frame'), text('14.5')), eq(var('boost_active'), 1))),
                    ),
                ):
                    broadcast('sfx_footstep')
            set_('sonic_step_last', var('sonic_step'))
            set_('Sonic dash pose frame', 0)
        with elif_(eq(var('player_pose'), 'push')):
            _cycle_pose(var('s3k_push_ticks') - 1, every=text(19), frames=7, facing=var('facing'), offset=212)
            set_('sonic_body_lift', '6.0')
        with if_(gt(var('spin_charge'), text(0))):
            _cycle_pose(
                var('sonic_charge_ticks'),
                every=3 - not_(lt(var('spin_charge'), text(20))),
                frames=4,
                facing=var('facing'),
                offset=226,
            )
            set_('sonic_body_lift', '-0.109375')
        with elif_(eq(var('player_pose'), 'roll')):
            _cycle_pose(var('stage_ticks'), every=text(2), frames=4, facing=var('facing'), offset=234)
            set_('sonic_body_lift', '3.875')
        with if_(or_(eq(var('player_pose'), 'jump'), eq(var('player_pose'), 'homing'))):
            _cycle_pose(var('stage_ticks'), every=text(2), frames=4, facing=var('facing'), offset=242)
            set_('sonic_body_lift', '2.8125')
        with if_(eq(var('player_pose'), 'fall')):
            call('wear fixed Sonic pose %s facing %s', text(3), var('facing'))
            set_('sonic_body_lift', '11.3125')
        with if_(gt(var('air_boost_ticks'), text(0))):
            _cycle_pose(var('stage_ticks'), every=text(2), frames=3, facing=var('facing'), offset=250)
            set_('sonic_body_lift', '12.90625')
        with if_(gt(var('air_dash_ticks'), text(0))):
            with if_(lt(var('air_dash_ticks'), text(17))):
                set_('Sonic dash pose frame', ceiling((29 - var('air_dash_ticks')) / 2) - 1)
                with if_(gt(var('Sonic dash pose frame'), text(13))):
                    set_('Sonic dash pose frame', 13)
                call('wear fixed Sonic pose %s facing %s', var('Sonic dash pose frame') * 2 - 1, var('facing'))
                set_('Sonic dash pose frame', 0)
            set_('sonic_body_lift', '4.40625')
        with if_(eq(var('player_pose'), 'stomp')):
            call('wear fixed Sonic pose %s facing %s', text(5), var('facing'))
            set_('sonic_body_lift', '9.1875')
        with if_(
            and_(
                and_(gt(var('s3k_drop_charge'), text(0)), eq(var('s3k_held_jump'), 1)),
                and_(
                    and_(not_(eq(var('homing_active'), 1)), eq(var('air_dash_ticks'), 0)),
                    and_(eq(var('dash_recovery_ticks'), 0), eq(var('air_boost_ticks'), 0)),
                ),
            ),
        ):
            with if_(eq(var('s3k_drop_ready'), 1)):
                _cycle_pose(var('stage_ticks'), every=text(2), frames=4, facing=var('facing'), offset=0)
            with else_():
                _cycle_pose(var('s3k_drop_charge'), every=text(4), frames=4, facing=var('facing'), offset=0)
            call('wear original Sonic pose %s', 256 + var('Sonic paired frame'))
            set_('sonic_body_lift', '1.75')
        with if_(eq(var('player_pose'), 'hurt')):
            with if_(lt(var('s3k_hurt_ticks'), text(20))):
                _cycle_pose(var('s3k_hurt_ticks'), every=text(5), frames=5, facing=var('s3k_hurt_facing'), offset=264)
                set_('sonic_body_lift', item('s3k_hurt_lift', floor(var('s3k_hurt_ticks') / 5) % 5 + 1))
            with else_():
                call('wear original Sonic pose %s', 273 + lt(var('s3k_hurt_facing'), text(0)))
                set_('sonic_body_lift', item('s3k_hurt_lift', 5))
        with if_(eq(var('skid_active'), 1)):
            with if_(gt(var('skid_ticks'), text(5))):
                call('wear fixed Sonic pose %s facing %s', text(9), var('skid_facing'))
            with else_():
                call('wear fixed Sonic pose %s facing %s', text(7), var('skid_facing'))
            set_('sonic_body_lift', '4.40625')
        with if_(eq(var('player_pose'), 'death')):
            call('wear original Sonic pose %s', 275 + lt(var('facing'), text(0)))
            set_('sonic_body_lift', '0.6875')
        set_('sonic_body_x', var('player_x') - sin(var('sonic_render_angle')) * var('sonic_body_lift'))
        set_('sonic_body_y', var('player_y') + cos(var('sonic_render_angle')) * var('sonic_body_lift'))
        with if_(and_(eq(var('s3k_dead'), 0), not_(eq(var('obj_player_pose'), '')))):
            with if_(
                or_(
                    or_(
                        and_(eq(var('campaign zone'), 1), eq(var('obj_player_pose'), 'vineGrip')),
                        and_(eq(var('campaign zone'), 2), eq(var('obj_player_pose'), 'conveyor')),
                    ),
                    and_(eq(var('campaign zone'), 3), eq(var('obj_player_pose'), 'hang')),
                ),
            ):
                call('align shifted upright Sonic body')
                set_('sonic_body_y', var('player_y') + '3.34375')
                _cycle_pose(
                    var('obj_player_pose_ticks'), every=text(6), frames=3, facing=var('obj_player_pose_facing'), offset=0,
                )
                call('wear original Sonic pose %s', var('Sonic paired frame'))
            with elif_(and_(eq(var('campaign zone'), 4), eq(var('obj_player_pose'), 'wireCage'))):
                call('align upright Sonic body')
                set_('sonic_body_y', var('player_y') + '0.6875')
                _cycle_pose(
                    var('obj_player_pose_ticks'), every=text(3), frames=12, facing=var('obj_player_pose_facing'), offset=0,
                )
                call(
                    'wear original Sonic pose %s',
                    item('pose hollowTree facing frames', var('Sonic paired frame')),
                )
            with elif_(
                and_(
                    or_(eq(var('campaign zone'), 2), eq(var('campaign zone'), 4)),
                    eq(var('obj_player_pose'), 'fan'),
                ),
            ):
                call('align upright Sonic body')
                set_('sonic_body_y', var('player_y') + '0.6875')
                _cycle_pose(
                    var('obj_player_pose_ticks'), every=text(8), frames=8, facing=var('obj_player_pose_facing'), offset=0,
                )
                call('wear original Sonic pose %s', item('pose fan facing frames', var('Sonic paired frame')))
            with elif_(
                or_(
                    and_(eq(var('campaign zone'), 2), eq(var('obj_player_pose'), 'column')),
                    and_(
                        or_(eq(var('campaign zone'), 3), eq(var('campaign zone'), 4)),
                        eq(var('obj_player_pose'), 'twirl'),
                    ),
                ),
            ):
                call('align upright Sonic body')
                set_('sonic_body_y', var('player_y') + '7.0625')
                call('wear original Sonic pose %s', 299 + floor(var('obj_player_pose_ticks') / 6) % 10)
            with elif_(
                and_(
                    or_(eq(var('campaign zone'), 3), eq(var('campaign zone'), 4)),
                    eq(var('obj_player_pose'), 'carried'),
                ),
            ):
                call('align shifted upright Sonic body')
                set_('sonic_body_y', var('player_y') + '-3.03125')
                _cycle_pose(
                    var('obj_player_pose_ticks'), every=text(12), frames=3, facing=var('obj_player_pose_facing'), offset=428,
                )
            with elif_(eq(var('campaign zone'), 1)):
                with if_(eq(var('obj_player_pose'), 'vineSpin')):
                    set_('sonic_render_angle', 0)
                    point_in_direction(90)
                    call(
                        'move Sonic to %s %s',
                        var('obj_player_anchor_x') - var('camera_x'),
                        var('obj_player_anchor_y') - var('camera_y'),
                    )
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y'))
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text('1'), frames=8,
                        facing=var('obj_player_pose_facing'), offset=282,
                    )
                with elif_(or_(eq(var('obj_player_pose'), 'rampTumble'), eq(var('obj_player_pose'), 'hollowTree'))):
                    set_('sonic_render_angle', 0)
                    note(
                        'Turn the centred ramp drawings a quarter turn for the tree. Reverse the turn when facing '
                        'left.',
                        at=(2000, 10820),
                        size=(290, 120),
                        minimized=True,
                    )
                    with if_(eq(var('obj_player_pose'), 'hollowTree')):
                        set_('sonic_render_angle', 90 * var('obj_player_pose_facing'))
                    point_in_direction(90 - var('sonic_render_angle'))
                    call(
                        'move Sonic to %s %s',
                        var('obj_player_anchor_x') - var('camera_x'),
                        var('obj_player_anchor_y') - var('camera_y'),
                    )
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y'))
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text('1'), frames=12,
                        facing=var('obj_player_pose_facing'), offset=54,
                    )
                with elif_(eq(var('obj_player_pose'), 'aizKnockout')):
                    call('align upright Sonic body')
                    set_(
                        'sonic_body_y',
                        var('player_y') + item('aiz_knockout_lift', floor(var('obj_player_pose_ticks')) % 28 + 1),
                    )
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text('1'), frames=28,
                        facing=var('obj_player_pose_facing'), offset=0,
                    )
                    call(
                        'wear original Sonic pose %s',
                        item('pose aizKnockout facing frames', var('Sonic paired frame')),
                    )
            with elif_(eq(var('campaign zone'), 2)):
                with if_(eq(var('obj_player_pose'), 'bar')):
                    set_('sonic_render_angle', 0)
                    set_('Sonic paired frame', floor(var('obj_player_pose_ticks') / 2) % 3 + 1)
                    with if_(lt(var('obj_player_pose_facing'), text(0))):
                        call(
                            'move Sonic to %s %s',
                            sub(
                                var('obj_player_anchor_x') - var('camera_x'),
                                item('hcz_bar_hand_left_x', var('Sonic paired frame')) * '1.0625',
                            ),
                            sub(
                                var('obj_player_anchor_y') - var('camera_y'),
                                item('hcz_bar_hand_left_y', var('Sonic paired frame')) * '1.0625',
                            ),
                        )
                    with else_():
                        call(
                            'move Sonic to %s %s',
                            sub(
                                var('obj_player_anchor_x') - var('camera_x'),
                                item('hcz_bar_hand_right_x', var('Sonic paired frame')) * '1.0625',
                            ),
                            sub(
                                var('obj_player_anchor_y') - var('camera_y'),
                                item('hcz_bar_hand_right_y', var('Sonic paired frame')) * '1.0625',
                            ),
                        )
                    point_in_direction(90 + var('obj_player_pose_facing') * 90)
                    set_('sonic_body_x', var('obj_player_anchor_x') + var('obj_player_pose_facing') * '-19.125')
                    set_('sonic_body_y', var('obj_player_anchor_y') - '-4.78125')
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text(2), frames=3,
                        facing=var('obj_player_pose_facing'), offset=276,
                    )
                with elif_(or_(eq(var('obj_player_pose'), 'current'), eq(var('obj_player_pose'), 'slide'))):
                    call('align upright Sonic body')
                    set_('sonic_body_y', var('player_y') + '0.6875')
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text(5), frames=4,
                        facing=var('obj_player_pose_facing'), offset=0,
                    )
                    call(
                        'wear original Sonic pose %s',
                        item('pose current facing frames', var('Sonic paired frame')),
                    )
                with elif_(eq(var('obj_player_pose'), 'hand')):
                    call('align upright Sonic body')
                    set_('sonic_body_y', var('player_y') + '7.59375')
                    _cycle_pose(var('stage_ticks'), every=text(2), frames=6, facing=var('facing'), offset=158)
                with elif_(eq(var('obj_player_pose'), 'boss-whirlpool')):
                    call('place Sonic at upright feet')
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y') + '0.6875')
                    _cycle_pose(var('obj_player_pose_ticks'), every=text(8), frames=8, facing=var('facing'), offset=0)
                    call('wear original Sonic pose %s', item('pose fan facing frames', var('Sonic paired frame')))
            with elif_(eq(var('campaign zone'), 4)):
                with if_(eq(var('obj_player_pose'), 'cnzCarried')):
                    call('align shifted upright Sonic body')
                    set_('sonic_body_y', var('player_y') + '-3.03125')
                    _cycle_pose(
                        var('obj_player_pose_ticks'), every=text(12), frames=16,
                        facing=var('obj_player_pose_facing'), offset=0,
                    )
                    call(
                        'wear original Sonic pose %s',
                        item('pose cnzCarried facing frames', var('Sonic paired frame')),
                    )
        with if_(eq(var('campaign zone'), 6)):
            with if_(
                and_(
                    and_(eq(var('s3k_dead'), 0), not_(eq(var('hurt_active'), 1))),
                    not_(or_(eq(var('player_pose'), 'death'), eq(var('player_pose'), 'hurt'))),
                ),
            ):
                with if_(
                    and_(
                        gt(item('media view lbz_drum_rider', 1), text(0)),
                        eq(var('obj_standing'), item('media view lbz_drum_rider', 1)),
                    ),
                ):
                    set_('sonic_render_angle', 0)
                    point_in_direction(90)
                    call(
                        'move Sonic to %s %s',
                        var('player_x') - var('camera_x'),
                        var('player_y') - var('camera_y') + -11,
                    )
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y') + '8.0')
                    call(
                        'wear original Sonic pose %s',
                        6 + (floor(item('media view lbz_drum_cell', 1) + 1) * 2 - 1 + lt(var('facing'), text(0))),
                    )
                with if_(gt(var('lbz_elevator_rider'), text(0))):
                    set_('sonic_render_angle', 0)
                    point_in_direction(90)
                    call(
                        'move Sonic to %s %s',
                        var('player_x') - var('camera_x'),
                        var('player_y') - var('camera_y') - 11,
                    )
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y') + '7.0625')
                    with if_(eq(var('media obj_kind at lbz_elevator_rider'), 'cup-elevator')):
                        call(
                            'wear original Sonic pose %s',
                            item(
                                'sonic_anim_pose_liftTurn_right',
                                floor((var('Launch Base lift angle') + 11) % 256 / 22) + 1,
                            ),
                        )
                    with else_():
                        call(
                            'wear original Sonic pose %s',
                            item(
                                'sonic_anim_pose_liftTurn_right',
                                floor(var('Launch Base lift angle') / 256) % 12 + 1,
                            ),
                        )
                with if_(gt(var('lbz_grapple_row'), text(0))):
                    set_('sonic_render_angle', 0)
                    point_in_direction(90)
                    call(
                        'move Sonic to %s %s',
                        var('player_x') - var('camera_x'),
                        var('player_y') - var('camera_y') - '11.9375',
                    )
                    set_('sonic_body_x', var('player_x'))
                    set_('sonic_body_y', var('player_y') + '2.40625')
                    with if_(eq(var('media obj_kind at lbz_grapple_row'), 'ride-grapple')):
                        call(
                            'wear original Sonic pose %s',
                            add(
                                add(
                                    mul(
                                        floor(
                                            item(
                                                'media view lbz_grapple_hang_cells',
                                                add(
                                                    floor(
                                                        div(
                                                            mod(
                                                                add(
                                                                    mul(
                                                                        floor(
                                                                            div(
                                                                                mod(
                                                                                    item(
                                                                                        'media view lbz_grapple_angle',
                                                                                        var(
                                                                                            'media obj_range at lbz_grapple_row',
                                                                                        ),
                                                                                    ),
                                                                                    65536,
                                                                                ),
                                                                                256,
                                                                            ),
                                                                        ),
                                                                        var('facing'),
                                                                    ),
                                                                    8,
                                                                ),
                                                                256,
                                                            ),
                                                            16,
                                                        ),
                                                    ),
                                                    1,
                                                ),
                                            ),
                                        ),
                                        2,
                                    ),
                                    1,
                                ),
                                lt(var('facing'), text(0)),
                            ),
                        )
                    with else_():
                        _cycle_pose(
                            var('obj_player_pose_ticks') - gt(var('obj_player_pose_ticks'), text(0)),
                            every=text(6), frames=3, facing=var('facing'), offset=0,
                        )
                        call('wear original Sonic pose %s', var('Sonic paired frame'))
        with if_(or_(eq(var('campaign zone'), 2), eq(var('campaign zone'), 3))):
            call('check Sonic visibility')
        with elif_(and_(gt(var('campaign zone'), text(0)), lt(var('campaign zone'), text(7)))):
            call('check Sonic visibility while held')
    with else_():
        set_('sonic_drawn', 0)


@actor.define('sonic render tick warp', at=(0, 1720))
def sonic_render_tick_warp():
    with if_(
        and_(
            and_(
                eq(var('sonic_drawn'), 1),
                and_(gt(var('campaign zone'), text(0)), lt(var('campaign zone'), text(7))),
            ),
            not_(
                and_(
                    eq(var('campaign zone'), 6),
                    or_(gt(var('lbz_intro'), text(0)), gt(var('lbz_intro_pose'), text(0))),
                ),
            ),
        ),
    ):
        with if_(
            not_(
                eq(
                    var('sonic_flash_shown'),
                    and_(lt(var('s3k_boost_fx_age'), text(4)), not_(eq(var('opt_flash'), 1))),
                ),
            ),
        ):
            set_('sonic_flash_shown', and_(lt(var('s3k_boost_fx_age'), text(4)), not_(eq(var('opt_flash'), 1))))
            set_effect('BRIGHTNESS', var('sonic_flash_shown') * 100)
        with if_(
            and_(
                not_(or_(eq(var('campaign zone'), 3), eq(var('campaign zone'), 4))),
                lt(var('sonic_body_y'), var('s3k_water_visual_y')),
            ),
        ):
            with if_(and_(eq(var('campaign zone'), 1), lt(var('Sonic public costume'), text(7)))):
                set_('player frame', var('Sonic public costume') + 862)
            with else_():
                set_('player frame', var('Sonic public costume') + 434)
        with else_():
            set_('player frame', var('Sonic public costume'))
        call('stamp player frame')


@actor.when_received('media fresh stage', at=(0, 2120))
def on_media_fresh_stage():
    call('sonic run reset warp')


@actor.when_received('background_render', at=(0, 2260))
def on_background_render():
    call('sonic pose warp')


@actor.when_received('media native Sonic stamp', at=(0, 2400))
def on_media_native_sonic_stamp():
    with if_(
        and_(
            and_(
                or_(gt(var('campaign act index'), text(1)), eq(var('s3k_player_hold'), 0)),
                not_(and_(eq(var('campaign act index'), 12), eq(var('s3k_player_hold'), 1))),
            ),
            and_(
                not_(and_(eq(var('campaign act index'), 9), eq(var('icz_entry_phase'), 2))),
                and_(
                    and_(gt(var('campaign zone'), text(0)), lt(var('campaign zone'), text(7))),
                    not_(
                        and_(
                            eq(var('campaign zone'), 5),
                            and_(eq(var('s3k_act'), 1), eq(var('icz_entry_phase'), 2)),
                        ),
                    ),
                ),
            ),
        ),
    ):
        call('sonic render tick warp')


@actor.when_received('sonic_render', at=(0, 2640))
def on_sonic_render():
    broadcast('shield_rear_render')
    broadcast('trail_render')
    broadcast('media native Sonic stamp')
    broadcast('boost_render')
    broadcast('dust_render')
    broadcast('shield_front_render')
    broadcast('particles_render')
    broadcast('media air countdown')
    broadcast('impact_render')
    broadcast('sparks_render')


@actor.define('align upright Sonic body', at=(2900, 80))
def align_upright_sonic_body():
    set_('sonic_render_angle', 0)
    call('place Sonic at upright feet')
    set_('sonic_body_x', var('player_x'))


@actor.define('align shifted upright Sonic body', at=(2900, 780))
def align_shifted_upright_sonic_body():
    set_('sonic_render_angle', 0)
    call('place Sonic at upright feet')
    set_('sonic_body_x', var('player_x') + var('obj_player_pose_facing') * '-1.59375')


@actor.define(
    'stamp player frame',
    at=(5300, 80),
    note=Note(
        'Special moves and water frames share sheets. Rotate the row offset with the player before stamping. A '
        'zero offset can also refer to a single costume.',
        at=(5860, 80),
        size=(300, 132),
        minimized=True,
    ),
)
def stamp_player_frame():
    set_('body screen x', x_position())
    set_('body screen y', y_position())
    with if_(and_(lt(abs_(var('body screen x')), 320), lt(abs_(var('body screen y')), 260))):
        set_('row distance', item('player sheet row', var('player frame')) * '816.0')
        switch_costume(num('422'))
        go_to(
            var('body screen x') - var('row distance') * cos(direction()),
            var('body screen y') + var('row distance') * sin(direction()),
        )
        switch_costume(item('player sheet', var('player frame')))
        stamp()
        switch_costume(num('422'))
        go_to(var('body screen x'), var('body screen y'))


@actor.define(
    'wear fixed Sonic pose %s facing %s',
    'right pose',
    'direction',
    at=(5300, 2540),
    note=Note(
        'Each right-facing pose is followed by its left-facing copy.',
        at=(5860, 2540),
        size=(360, 150),
        minimized=True,
    ),
)
def wear_fixed_sonic_pose_facing():
    call(
        'wear original Sonic pose %s',
        item('fixed facing frames', arg('right pose') + lt(arg('direction'), text(0))),
    )
