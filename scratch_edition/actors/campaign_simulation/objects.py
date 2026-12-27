# scratch_edition/actors/campaign_simulation/objects.py
# campaign simulation custom blocks: shared object, platform, path and route behavior

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, broadcast, call, ceiling, change, clear, contains, cos, div, elif_, else_, eq,
    floor, gt, if_, index_of, integer, item, length, lt, mod, mul, not_, Note, note, num, or_, remove, repeat,
    repeat_until, replace, round_, set_, sin, sqrt, stop, sub, text, var, whole,
)

# Hydrocity 1's two large fans' home y and two water walls' home x & y, in the order the reset writes them
FAN_1_Y, WALL_1_X, WALL_1_Y, FAN_2_Y, WALL_2_X, WALL_2_Y = actor_data.baked_list(
    'campaign_simulation.objects', 'Hydrocity machinery home',
)
# the cooldown ticks at which a spring's launch changes frame
SPRING_FIRST, SPRING_HIGH, SPRING_LOW = actor_data.baked_list('campaign_simulation.objects', 'spring launch ticks')
# the x span of Hydrocity 2's first current
TUNNEL_LEFT, TUNNEL_RIGHT = actor_data.baked_list('campaign_simulation.objects', 'act 2 current span')


# the engine's over_top for the platform row in hand: its left edge holds sonic & its right edge doesn't
def _over_platform_top(reach):
    return and_(
        not_(lt(var('player_x'), item('obj_x', var('obj_platform_row')) - reach())),
        lt(var('player_x'), item('obj_x', var('obj_platform_row')) + reach()),
    )


# most tops reach 8 px past the row's width on both sides
def _wide_top():
    return item('obj_width', var('obj_platform_row')) + 8


@actor.define('s3k machinery reset', at=(12603, 165636))
def s3k_machinery_reset():
    replace('scene registers', 134, 0)
    set_('obj_controlled', 0)
    set_('aiz_tumble', num(0))
    replace('scene registers', 135, 0)
    replace('scene registers', 127, 0)
    replace('scene registers', 128, 0)
    replace('scene registers', 129, 0)
    set_('obj_geyser', 0)
    with if_(eq(var('campaign act index'), num(3))):
        replace('obj_state', integer(151), 0)
        replace('obj_timer', integer(151), 0)
        replace('obj_y', integer(151), FAN_1_Y)
        replace('obj_visible', integer(151), 0)
        replace('obj_frame', integer(151), 0)
        replace('obj_state', integer(171), 0)
        replace('obj_active', integer(171), 1)
        replace('obj_x', integer(171), WALL_1_X)
        replace('obj_y', integer(171), WALL_1_Y)
        replace('obj_state', integer(296), 0)
        replace('obj_timer', integer(296), 0)
        replace('obj_y', integer(296), FAN_2_Y)
        replace('obj_visible', integer(296), 0)
        replace('obj_frame', integer(296), 0)
        replace('obj_state', integer(316), 0)
        replace('obj_active', integer(316), 1)
        replace('obj_x', integer(316), WALL_2_X)
        replace('obj_y', integer(316), WALL_2_Y)
    call('run code at %s', 147856)


@actor.define('s3k object delta', at=(24936, 165636))
def s3k_object_delta():
    replace('scene registers', 84, item('obj_kind', var('obj_i')))
    replace('scene registers', 85, item('obj_kind_id', var('obj_i')))
    set_('cached 1', item('obj_x', var('obj_i')) - var('player_x'))
    replace('scene registers', 86, var('cached 1'))
    set_('obj_player_dy', item('obj_y', var('obj_i')) - var('player_y'))
    with if_(eq(var('campaign wrap'), num(1))):
        set_(
            'obj_player_dy',
            var('obj_player_dy') - var('s3k_wrap_px') * round_(var('obj_player_dy') / var('s3k_wrap_px')),
        )
        replace('simulation registers', 14, var('player_y') + var('obj_player_dy'))
    with else_():
        replace('simulation registers', 14, item('obj_y', var('obj_i')))
    replace('scene registers', 87, var('cached 1') * var('cached 1') + var('obj_player_dy') * var('obj_player_dy'))


@actor.define('s3k shield object motion', at=(27224, 165636))
def s3k_shield_object_motion():
    with if_(eq(item('scene registers', 84), 'ring')):
        with if_(eq(var('obj_shield'), 6)):
            with if_(lt(abs_(item('scene registers', 86)), text(64))):
                with if_(lt(abs_(var('obj_player_dy')), text(64))):
                    replace('obj_state', var('obj_i'), 1)
        with if_(eq(item('obj_state', var('obj_i')), 1)):
            set_('obj_ax', 0.1875 * (1 - 2 * gt(item('scene registers', 86), text(0))))
            replace('scene registers', 88, 0.1875 * (1 - 2 * gt(var('obj_player_dy'), text(0))))
            with if_(lt(item('obj_vx', var('obj_i')) * var('obj_ax'), text(0))):
                set_('obj_ax', var('obj_ax') * 4)
            with if_(lt(item('obj_vy', var('obj_i')) * item('scene registers', 88), text(0))):
                replace('scene registers', 88, item('scene registers', 88) * 4)
            replace('obj_vx', var('obj_i'), item('obj_vx', var('obj_i')) + var('obj_ax'))
            replace('obj_vy', var('obj_i'), item('obj_vy', var('obj_i')) + item('scene registers', 88))
            call('hcz boss2 motion / obj_x 2 %s', var('obj_i'))
            with if_(not_(eq(var('obj_shield'), 6))):
                call('s3k attracted ring drop')
        with if_(not_(eq(var('obj_shield'), 6))):
            replace('obj_state', var('obj_i'), 0)
            replace('obj_vx', var('obj_i'), 0)
            replace('obj_vy', var('obj_i'), 0)


@actor.define('s3k directional face', at=(64, 169085))
def s3k_directional_face():  # noqa: PLR0915
    set_('campaign face y', item('obj_y', var('obj_face_row')))
    with if_(eq(var('campaign wrap'), num(1))):
        set_(
            'campaign face y',
            sub(
                var('campaign face y'),
                var('s3k_wrap_px') * round_((var('campaign face y') - var('player_y')) / var('s3k_wrap_px')),
            ),
        )
    set_('obj_face_result', 0)
    set_('obj_face_best', 2)
    replace('scene registers', 117, 1)
    set_('cached 3', item('obj_x', var('obj_face_row')))
    set_('obj_face_dx', var('player_x') - var('cached 3'))
    set_('obj_face_dy', var('player_y') - var('campaign face y'))
    set_('obj_face_step_x', var('player_x') - var('previous_x'))
    set_('obj_face_step_y', var('player_y') - var('previous_y'))
    set_('obj_face_half_x', item('obj_width', var('obj_face_row')) + var('collision_radius'))
    set_('obj_face_top_x', item('obj_width', var('obj_face_row')))
    set_('cached 4', item('obj_kind', var('obj_face_row')))
    with if_(eq(var('cached 4'), 'button')):
        set_('obj_face_top_x', var('obj_face_half_x'))
    set_('cached 1', item('obj_top', var('obj_face_row')) + var('collision_radius'))
    set_('obj_face_top', var('campaign face y') + var('cached 1'))
    set_('obj_face_bottom', var('campaign face y') - var('cached 1'))
    set_('cached 5', item('obj_flip', var('obj_face_row')))
    set_('cached 1', var('obj_face_dx') * var('cached 5'))
    set_('cached 2', item('obj_state', var('obj_face_row')))
    with if_(eq(var('cached 4'), 'spring')):
        with if_(eq(var('cached 2'), 1)):
            replace('scene registers', 117, 2)
            with if_(eq(var('cached 5'), -1)):
                replace('scene registers', 117, 4)
        with if_(or_(eq(var('cached 2'), 2), eq(var('cached 2'), 4))):
            replace('scene registers', 117, 3)
        with if_(or_(eq(var('cached 2'), 3), eq(var('cached 2'), 4))):
            set_('obj_face_index', floor((var('cached 1') + 27) / 2) + 1)
            with if_(lt(var('obj_face_index'), text(1))):
                set_('obj_face_index', 1)
            with if_(gt(var('obj_face_index'), text(28))):
                set_('obj_face_index', 28)
            with if_(eq(var('cached 2'), 3)):
                set_(
                    'obj_face_top',
                    add(
                        var('campaign face y'),
                        item('obj_spring_up_profile', var('obj_face_index')) + var('collision_radius'),
                    ),
                )
            with else_():
                set_(
                    'obj_face_bottom',
                    sub(
                        var('campaign face y') + item('obj_spring_down_profile', var('obj_face_index')),
                        var('collision_radius'),
                    ),
                )
    with if_(eq(var('cached 4'), 'spikes')):
        with if_(not_(lt(item('obj_frame', var('obj_face_row')), text(4)))):
            replace('scene registers', 117, 4)
            with if_(eq(var('cached 5'), -1)):
                replace('scene registers', 117, 2)
        with if_(eq(item('obj_flip_y', var('obj_face_row')), -1)):
            replace('scene registers', 117, 3)
    call('use Marble Garden wheel slope')
    with if_(lt(var('obj_face_step_y'), text(0))):
        with if_(not_(lt(var('previous_y'), var('obj_face_top')))):
            with if_(not_(gt(var('player_y'), var('obj_face_top')))):
                call(
                    's3k directional face / obj_face_time %s %s %s',
                    var('obj_face_top'),
                    var('obj_face_top_x'),
                    text(1),
                )
    with if_(gt(var('obj_face_step_y'), text(0))):
        with if_(not_(gt(var('previous_y'), var('obj_face_bottom')))):
            with if_(not_(lt(var('player_y'), var('obj_face_bottom')))):
                call(
                    's3k directional face / obj_face_time %s %s %s',
                    var('obj_face_bottom'),
                    var('obj_face_half_x'),
                    text(3),
                )
    with if_(gt(var('obj_face_step_x'), text(0))):
        with if_(not_(gt(var('previous_x'), var('cached 3') - var('obj_face_half_x')))):
            with if_(not_(lt(var('player_x'), var('cached 3') - var('obj_face_half_x')))):
                set_(
                    'obj_face_time',
                    (var('cached 3') - var('obj_face_half_x') - var('previous_x')) / var('obj_face_step_x'),
                )
                call('s3k directional face / obj_face_x %s', text(4))
    with if_(lt(var('obj_face_step_x'), text(0))):
        with if_(not_(lt(var('previous_x'), var('cached 3') + var('obj_face_half_x')))):
            with if_(not_(gt(var('player_x'), var('cached 3') + var('obj_face_half_x')))):
                set_(
                    'obj_face_time',
                    (var('cached 3') + var('obj_face_half_x') - var('previous_x')) / var('obj_face_step_x'),
                )
                call('s3k directional face / obj_face_x %s', text(2))
    set_('read mathop in s3k directional face', abs_(var('obj_face_dx')))
    with if_(eq(var('obj_face_result'), 0)):
        with if_(lt(var('read mathop in s3k directional face'), var('obj_face_half_x') + 1)):
            with if_(gt(var('player_y'), var('obj_face_bottom') - 1)):
                with if_(lt(var('player_y'), var('obj_face_top') + 1)):
                    set_('obj_face_ox', var('obj_face_half_x') + 1 - var('read mathop in s3k directional face'))
                    set_('obj_face_oy', var('obj_face_top') - var('player_y') + 1)
                    with if_(lt(var('player_y') - var('obj_face_bottom'), var('obj_face_top') - var('player_y'))):
                        set_('obj_face_oy', var('player_y') - var('obj_face_bottom') + 1)
                    with if_(or_(not_(gt(var('obj_face_oy'), text(5))), lt(var('obj_face_oy'), var('obj_face_ox')))):
                        with if_(
                            lt(var('obj_face_top') - var('player_y'), var('player_y') - var('obj_face_bottom')),
                        ):
                            with if_(not_(gt(var('obj_face_step_y'), text(0)))):
                                with if_(lt(var('read mathop in s3k directional face'), var('obj_face_top_x'))):
                                    set_('obj_face_result', 1)
                        with elif_(not_(lt(var('obj_face_step_y'), text(0)))):
                            set_('obj_face_result', 3)
                    with else_():
                        set_('obj_face_result', 4)
                        with if_(gt(var('obj_face_dx'), text(0))):
                            set_('obj_face_result', 2)
    with if_(eq(var('obj_face_result'), 0)):
        with if_(eq(var('cached 4'), 'spring')):
            with if_(lt(var('cached 2'), text(3))):
                with if_(
                    and_(
                        not_(lt(var('obj_face_dx'), 0 - var('obj_face_top_x'))),
                        lt(var('obj_face_dx'), var('obj_face_top_x')),
                    ),
                ):
                    with if_(not_(lt(var('player_y'), var('obj_face_top') + 1))):
                        with if_(not_(gt(var('player_y'), var('obj_face_top') + 4))):
                            with if_(not_(gt(var('vy'), text(0)))):
                                set_('obj_face_result', 1)
    call('ride Marble Garden wheel slope')
    with if_(gt(var('obj_face_result'), text(0))):
        with if_(eq(item('obj_contact_face', var('obj_face_row')), 0)):
            replace('obj_contact_face', var('obj_face_row'), var('obj_face_result'))
            replace('obj_contact_tick', var('obj_face_row'), var('stage_ticks'))
            with if_(and_(eq(var('cached 4'), 'spikes'), eq(var('obj_face_result'), item('scene registers', 117)))):
                set_('spike hit', var('obj_face_row'))
            with if_(eq(var('cached 4'), 'spring')):
                with if_(eq(var('cached 2'), 3)):
                    with if_(eq(var('obj_face_result'), 1)):
                        with if_(not_(gt(var('cached 1'), text(-4)))):
                            replace('obj_contact_face', var('obj_face_row'), 5)


@actor.define('s3k directional solid', at=(2127, 169085))
def s3k_directional_solid():
    call('s3k directional face')
    with if_(
        not_(
            and_(
                eq(item('obj_kind', var('obj_face_row')), 'spring'),
                or_(
                    and_(
                        eq(item('obj_cooldown', var('obj_face_row')), 0),
                        or_(
                            and_(eq(var('homing_active'), 1), eq(var('target_index'), var('obj_face_row'))),
                            eq(item('scene registers', 7), var('obj_face_row')),
                        ),
                    ),
                    and_(
                        eq(item('obj_timer', var('obj_face_row')), 1),
                        and_(
                            gt(item('obj_cooldown', var('obj_face_row')), text(0)),
                            or_(
                                gt(var('vy'), text(0)),
                                and_(
                                    eq(item('obj_state', var('obj_face_row')), num(1)),
                                    gt(var('vx') * item('obj_flip', var('obj_face_row')), 0),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ):
        with if_(eq(var('obj_face_result'), 1)):
            set_('player_y', var('obj_face_top'))
            call('s3k directional solid / grounded %s', var('obj_face_row'))
        with if_(eq(var('obj_face_result'), 3)):
            set_('player_y', var('obj_face_bottom'))
            with if_(gt(var('vy'), text(0))):
                set_('vy', 0)
            set_('grounded', 0)
            set_('homing_active', 0)
        with if_(contains('match obj_state choices 2', var('obj_face_result'))):
            set_('obj_ax', item('obj_x', var('obj_face_row')) - var('obj_face_half_x'))
            with if_(eq(var('obj_face_result'), 2)):
                set_('obj_ax', item('obj_x', var('obj_face_row')) + var('obj_face_half_x'))
            set_('player_x', var('obj_ax'))
            with if_(
                or_(
                    and_(eq(var('obj_face_result'), 4), gt(var('vx'), text(0))),
                    and_(eq(var('obj_face_result'), 2), lt(var('vx'), text(0))),
                ),
            ):
                set_('vx', 0)
                set_('ground_speed', 0)
                replace('scene registers', 22, var('obj_face_result') - 3)
            set_('homing_active', 0)


@actor.define('s3k platform contact', at=(7028, 169085))
def s3k_platform_contact():  # noqa: PLR0915
    replace('scene registers', 98, 1)
    with repeat(length('obj_platforms')):
        set_('obj_platform_row', item('obj_platforms', item('scene registers', 98)))
        set_('campaign platform y', item('obj_y', var('obj_platform_row')))
        with if_(eq(var('campaign wrap'), num(1))):
            set_(
                'campaign platform y',
                sub(
                    var('campaign platform y'),
                    var('s3k_wrap_px') * round_((var('campaign platform y') - var('player_y')) / var('s3k_wrap_px')),
                ),
            )
        set_('obj_platform_top', var('campaign platform y') + item('obj_top', var('obj_platform_row')))
        with if_(
            and_(
                eq(var('campaign act index'), num(12)),
                eq(item('obj_kind', var('obj_platform_row')), 'spin-launcher'),
            ),
        ):
            call('run code at %s', 139395)
            set_('obj_platform_top', var('obj_ax'))
        call('run code at %s', 122233)
        with if_(eq(var('campaign zone'), num(1))):
            call('mark Angel Island cork underside')
            call('resolve Angel Island rock')
        with if_(
            and_(
                eq(var('campaign act index'), num(2)),
                eq(item('obj_kind', var('obj_platform_row')), 'flipping-bridge'),
            ),
        ):
            set_('flip seg', floor((var('player_x') - item('obj_x', var('obj_platform_row'))) / 32) + 5)
            with if_(lt(abs_(var('flip seg') - '4.5'), 4)):
                change('flip seg', var('obj_platform_row'))
                with if_(gt(item('obj_frame', var('flip seg')), 4)):
                    set_('obj_platform_top', item('obj_y', var('flip seg')) + 4)
            with if_(eq(var('obj_standing'), var('obj_platform_row'))):
                with if_(or_(lt(var('obj_platform_top'), -99999), gt(var('vy'), 0))):
                    set_('obj_standing', num(0))
                with else_():
                    call('s3k platform land')
        with if_(eq(var('campaign act index'), num(2))):
            with if_(eq(item('obj_kind', var('obj_platform_row')), 'collapsing-log-bridge')):
                with if_(
                    and_(
                        eq(item('obj_state', var('obj_platform_row')), num(1)),
                        not_(eq(var('obj_standing'), var('obj_platform_row'))),
                    ),
                ):
                    set_('obj_platform_top', num(-100000))
        with if_(eq(var('campaign act index'), num(4))):
            call('route check Hydrocity breakable wall')
        with if_(eq(var('campaign zone'), num(3))):
            call('route resolve breakable surfaces')
        with if_(eq(var('campaign zone'), num(4))):
            with if_(eq(item('obj_kind', var('obj_platform_row')), 'breakable-wall')):
                call('read route resolve breakable surfaces or')
                call(
                    'when %s = %s run code at %s',
                    var('result read route resolve breakable surfaces or'),
                    text('true'),
                    text(133305),
                )
            call(
                'when %s = %s run code at %s',
                item('obj_kind', var('obj_platform_row')),
                text('cork-floor'),
                text(133343),
            )
        with if_(eq(var('campaign zone'), num(5))):
            call('shape ice contact')
        note(
            'LBZ collapse-bridge per-column rider release and sub13 falling deck state-3/WAIT_EXIT guard.',
            at=(7600, 171953),
            size=(320, 84),
            minimized=True,
        )
        with if_(eq(var('campaign zone'), num(6))):
            set_('obj_ax', var('s3k_step_was_grounded'))
            call('run code at %s', 145017)
            with if_(gt(var('obj_ax'), 0)):
                with if_(eq(var('obj_ax'), num(2))):
                    call('s3k platform land')
                set_('obj_platform_top', num(-100000))
        with if_(eq(item('obj_is_face', var('obj_platform_row')), 1)):
            set_('obj_face_row', var('obj_platform_row'))
            with if_(
                lt(
                    abs_(var('previous_x') + var('player_x') - 2 * item('obj_x', var('obj_platform_row'))),
                    add(
                        abs_(var('previous_x') - var('player_x')),
                        2 * (item('obj_width', var('obj_platform_row')) + var('collision_radius') + 2),
                    ),
                ),
            ):
                call('s3k directional solid')
            call('check recessed horizontal spring')
        with elif_(
            not_(
                and_(
                    eq(item('obj_kind', var('obj_platform_row')), 'monitor'),
                    or_(
                        or_(eq(var('rolling'), 1), eq(var('homing_active'), 1)),
                        or_(
                            eq(var('stomp_active'), 1),
                            or_(eq(var('boost_active'), 1), gt(var('air_boost_ticks'), text(0))),
                        ),
                    ),
                ),
            ),
        ):
            with if_(gt(item('obj_active', var('obj_platform_row')), text(0))):
                note(
                    'A top holds Sonic at its exact left edge and lets go at its right edge, so tops that meet leave '
                    'no gap and never share him.',
                    at=(7600, 173600),
                    size=(320, 96),
                    minimized=True,
                )
                with if_(_over_platform_top(_wide_top)):
                    with if_(
                        not_(and_(gt(var('vy'), item('obj_dy', var('obj_platform_row'))), gt(var('vy'), text(0)))),
                    ):
                        with if_(gt(var('previous_y') - var('collision_radius'), var('obj_platform_top') - 4)):
                            with if_(lt(var('player_y') - var('collision_radius'), var('obj_platform_top') + 3)):
                                call('s3k platform land')
            with if_(gt(item('obj_active', var('obj_platform_row')), text(0))):
                with if_(eq(item('obj_is_solid', var('obj_platform_row')), 1)):
                    with if_(not_(eq(var('obj_standing'), var('obj_platform_row')))):
                        with if_(eq(var('s3k_dead'), 0)):
                            set_(
                                'obj_solid_ox',
                                sub(
                                    item('obj_width', var('obj_platform_row')) + var('collision_radius'),
                                    abs_(var('player_x') - item('obj_x', var('obj_platform_row'))),
                                ),
                            )
                            with if_(gt(var('obj_solid_ox'), text(0))):
                                set_('obj_solid_dy', var('player_y') - var('campaign platform y'))
                                set_('cached 1', item('obj_top', var('obj_platform_row')) + var('collision_radius'))
                                set_('obj_solid_oy', var('cached 1') + 4 - var('obj_solid_dy'))
                                with if_(lt(var('obj_solid_dy'), text(4))):
                                    set_('obj_solid_oy', var('cached 1') + var('obj_solid_dy'))
                                    with if_(eq(var('rolling'), 1)):
                                        change('obj_solid_oy', 5)
                                with if_(
                                    lt(
                                        abs_(var('obj_solid_dy')),
                                        item('obj_top', var('obj_platform_row')) + var('collision_radius'),
                                    ),
                                ):
                                    with if_(gt(var('obj_solid_oy'), text(4))):
                                        with if_(gt(var('obj_solid_ox'), var('obj_solid_oy'))):
                                            with if_(lt(var('obj_solid_dy'), text(4))):
                                                with if_(and_(eq(var('grounded'), 1), not_(gt(var('vy'), text(0))))):
                                                    set_('obj_solid_ox', var('obj_solid_ox') * eq(var('vy'), 0))
                                                    with if_(not_(lt(var('obj_solid_ox'), text(16)))):
                                                        replace(
                                                            'scene registers',
                                                            84,
                                                            item('obj_kind', var('obj_platform_row')),
                                                        )
                                                        replace(
                                                            'scene registers',
                                                            85,
                                                            item('obj_kind_id', var('obj_platform_row')),
                                                        )
                                                        call('physics respawn')
                                                        set_('s3k_death_cause', 'crush')
                                                        set_('obj_solid_ox', 0)
                                                        call('run code at %s', 122269)
                                                    call('run code at %s', 123742)
                                                    with if_(lt(var('vy'), 0)):
                                                        call('run code at %s', 102097)
                                                with else_():
                                                    set_(
                                                        'player_y',
                                                        sub(
                                                            var('campaign platform y'),
                                                            add(
                                                                item('obj_top', var('obj_platform_row')),
                                                                var('collision_radius'),
                                                            ),
                                                        ),
                                                    )
                                                    set_('vy', 0)
                                                    with if_(not_(eq(var('grounded'), 1))):
                                                        set_('ground_speed', 0)
                                                    set_('homing_active', 0)
                                                    set_('obj_solid_ox', 0)
                                                    call('run code at %s', 122269)
                                                    note(
                                                        'Apply Act 1 smashing-pillar spiked underside damage '
                                                        '(sub_24280).',
                                                        at=(8500, 175681),
                                                        size=(280, 72),
                                                        minimized=True,
                                                    )
                                                    call('run code at %s', 102097)
                                            with else_():
                                                with if_(lt(var('obj_solid_oy'), text(16))):
                                                    with if_(_over_platform_top(_wide_top)):
                                                        with if_(
                                                            not_(
                                                                and_(
                                                                    gt(
                                                                        var('vy'),
                                                                        item('obj_dy', var('obj_platform_row')),
                                                                    ),
                                                                    gt(var('vy'), text(0)),
                                                                ),
                                                            ),
                                                        ):
                                                            call('s3k platform land')
                                                set_('obj_solid_ox', 0)
                                        with if_(gt(var('obj_solid_ox'), 0)):
                                            call('run code at %s', 123748)
                                            with if_(eq(item('obj_active', var('obj_platform_row')), num(0))):
                                                set_('obj_solid_ox', num(0))
                                        with if_(gt(var('obj_solid_ox'), text(0))):
                                            with if_(eq(var('campaign zone'), num(5))):
                                                call('strike ice column')
                                            with if_(
                                                or_(
                                                    not_(eq(var('campaign zone'), num(5))),
                                                    gt(item('obj_active', var('obj_platform_row')), 0),
                                                ),
                                            ):
                                                set_(
                                                    'cached 4',
                                                    add(
                                                        item('obj_width', var('obj_platform_row')),
                                                        var('collision_radius'),
                                                    ),
                                                )
                                                with if_(
                                                    gt(var('player_x'), item('obj_x', var('obj_platform_row'))),
                                                ):
                                                    set_(
                                                        'obj_ax',
                                                        item('obj_x', var('obj_platform_row')) + var('cached 4'),
                                                    )
                                                    call(
                                                        'Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s',
                                                        var('obj_ax') - var('collision_radius') + -0.25,
                                                        var('player_y'),
                                                    )
                                                    call('read s3k ground contact mod')
                                                    with if_(
                                                        not_(
                                                            and_(
                                                                and_(
                                                                    eq(
                                                                        item('obj_kind', var('obj_platform_row')),
                                                                        'invisible-block',
                                                                    ),
                                                                    and_(
                                                                        eq(var('grounded'), 1),
                                                                        eq(item('scene registers', 20), 1),
                                                                    ),
                                                                ),
                                                                and_(
                                                                    and_(
                                                                        eq(
                                                                            var(
                                                                                'result read s3k ground contact mod',
                                                                            ),
                                                                            3,
                                                                        ),
                                                                        lt(
                                                                            abs_(
                                                                                sub(
                                                                                    var('s3k_ground_x'),
                                                                                    sub(
                                                                                        var('obj_ax'),
                                                                                        var('collision_radius'),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            text(2),
                                                                        ),
                                                                    ),
                                                                    and_(
                                                                        eq(var('s3k_probe_solid'), 1),
                                                                        gt(var('s3k_probe_solidity'), text(1)),
                                                                    ),
                                                                ),
                                                            ),
                                                        ),
                                                    ):
                                                        set_('player_x', var('obj_ax'))
                                                        with if_(not_(gt(var('vx'), text(0)))):
                                                            set_('vx', 0)
                                                            set_('ground_speed', 0)
                                                        set_('homing_active', 0)
                                                        replace('scene registers', 22, -1)
                                                        call('step Angel Island pushable rock')
                                                with else_():
                                                    set_(
                                                        'obj_ax',
                                                        item('obj_x', var('obj_platform_row')) - var('cached 4'),
                                                    )
                                                    call(
                                                        'Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s',
                                                        var('obj_ax') + var('collision_radius') + 0.25,
                                                        var('player_y'),
                                                    )
                                                    call('read s3k ground contact mod')
                                                    with if_(
                                                        not_(
                                                            and_(
                                                                and_(
                                                                    eq(
                                                                        item('obj_kind', var('obj_platform_row')),
                                                                        'invisible-block',
                                                                    ),
                                                                    and_(
                                                                        eq(var('grounded'), 1),
                                                                        eq(item('scene registers', 20), 1),
                                                                    ),
                                                                ),
                                                                and_(
                                                                    and_(
                                                                        eq(
                                                                            var(
                                                                                'result read s3k ground contact mod',
                                                                            ),
                                                                            1,
                                                                        ),
                                                                        lt(
                                                                            abs_(
                                                                                sub(
                                                                                    var('s3k_ground_x'),
                                                                                    add(
                                                                                        var('obj_ax'),
                                                                                        var('collision_radius'),
                                                                                    ),
                                                                                ),
                                                                            ),
                                                                            text(2),
                                                                        ),
                                                                    ),
                                                                    and_(
                                                                        eq(var('s3k_probe_solid'), 1),
                                                                        gt(var('s3k_probe_solidity'), text(1)),
                                                                    ),
                                                                ),
                                                            ),
                                                        ),
                                                    ):
                                                        set_('player_x', var('obj_ax'))
                                                        with if_(not_(lt(var('vx'), text(0)))):
                                                            set_('vx', 0)
                                                            set_('ground_speed', 0)
                                                        set_('homing_active', 0)
                                                        replace('scene registers', 22, 1)
        replace('scene registers', 98, item('scene registers', 98) + 1)


@actor.define('s3k platform land', at=(11770, 169085))
def s3k_platform_land():
    set_('cached 2', item('obj_kind', var('obj_platform_row')))
    with if_(
        or_(
            not_(and_(eq(var('campaign zone'), num(5)), eq(var('cached 2'), 'swing-deck-contact'))),
            or_(
                _over_platform_top(lambda: item('obj_width', var('obj_platform_row'))),
                eq(var('obj_standing'), var('obj_platform_row')),
            ),
        ),
    ):
        set_('icz shaft landing roll', var('rolling'))
        set_('player_y', var('obj_platform_top') + var('collision_radius'))
        call('s3k directional solid / grounded %s', var('obj_platform_row'))
        with if_(
            and_(
                eq(var('campaign zone'), num(5)),
                and_(eq(var('cached 2'), 'ice-cube'), eq(var('icz shaft landing roll'), num(1))),
            ),
        ):
            call('icz shatter the cube')
        with if_(and_(eq(var('campaign zone'), num(5)), eq(var('cached 2'), 'cork-floor'))):
            with if_(and_(eq(var('icz shaft landing roll'), num(1)), eq(var('s3k_collision_plane'), num(1)))):
                call('icz crumble cork')
            with else_():
                set_('s3k_collision_plane', num(0))


@actor.define('s3k target los', at=(15432, 169085))
def s3k_target_los():
    replace('scene registers', 93, 0)
    set_('obj_ray_count', ceiling(sqrt(item('scene registers', 87))))
    replace('scene registers', 92, 1)
    set_('obj_ray_empty', 0)
    set_('obj_ray_dx', item('scene registers', 86) / var('obj_ray_count'))
    set_('obj_ray_dy', var('obj_player_dy') / var('obj_ray_count'))
    with repeat(var('obj_ray_count') - 1):
        replace('scene registers', 23, var('player_x') + item('scene registers', 92) * var('obj_ray_dx'))
        replace('scene registers', 24, var('player_y') + item('scene registers', 92) * var('obj_ray_dy'))
        with if_(eq(var('obj_ray_empty'), 1)):
            with if_(
                and_(
                    eq(floor(item('scene registers', 23) / 16), var('s3k_tile_x')),
                    eq(floor((0 - item('scene registers', 24)) / 16), var('s3k_tile_y')),
                ),
            ):
                pass
            with else_():
                call('sample homing ray tile')
        with else_():
            call('sample homing ray tile')
        with if_(eq(var('s3k_probe_solid'), 1)):
            replace('scene registers', 93, 1)
            stop('this script')
        replace('scene registers', 92, item('scene registers', 92) + 1)


@actor.define('s3k path contact', at=(18022, 169085))
def s3k_path_contact():
    set_('cached 1', item('obj_x', var('obj_i')))
    set_('obj_path_side', not_(lt(var('player_x'), var('cached 1'))))
    set_('cached 2', item('obj_state', var('obj_i')))
    set_('cached 3', item('obj_y', var('obj_i')))
    with if_(eq(var('cached 2'), 1)):
        set_('obj_path_side', not_(gt(var('player_y'), var('cached 3'))))
    with if_(not_(eq(var('obj_path_side'), item('obj_timer', var('obj_i'))))):
        replace('obj_timer', var('obj_i'), var('obj_path_side'))
        set_('cached 4', item('obj_subtype', var('obj_i')))
        with if_(or_(lt(var('cached 4'), text(128)), eq(var('grounded'), 1))):
            set_('cached 5', abs_(var('cached 3') - var('player_y')))
            set_('cached 6', abs_(var('cached 1') - var('player_x')))
            with if_(
                or_(
                    and_(
                        eq(var('cached 2'), 0),
                        and_(lt(var('cached 5'), item('obj_range', var('obj_i'))), lt(var('cached 6'), text(64))),
                    ),
                    and_(
                        eq(var('cached 2'), 1),
                        and_(lt(var('cached 6'), item('obj_range', var('obj_i'))), lt(var('cached 5'), text(64))),
                    ),
                ),
            ):
                set_('obj_path_plane', var('s3k_collision_plane'))
                with if_(eq(var('obj_path_side'), 1)):
                    with if_(eq(item('obj_flip', var('obj_i')), 1)):
                        set_('s3k_collision_plane', floor(var('cached 4') / 8) % 2)
                    replace('scene registers', 103, floor(var('cached 4') / 32) % 2)
                with else_():
                    with if_(eq(item('obj_flip', var('obj_i')), 1)):
                        set_('s3k_collision_plane', floor(var('cached 4') / 16) % 2)
                    replace('scene registers', 103, floor(var('cached 4') / 64) % 2)
                with if_(not_(eq(var('obj_path_plane'), var('s3k_collision_plane')))):
                    set_('s3k_path_changed', 1)


@actor.define('s3k path tick', at=(23355, 169085))
def s3k_path_tick():
    set_('obj_path_saved_row', var('obj_i'))
    set_('obj_path_cursor', 1)
    set_('s3k_path_changed', 0)
    with repeat(length('obj_nearby_paths')):
        set_('obj_i', item('obj_nearby_paths', var('obj_path_cursor')))
        call('s3k path contact')
        change('obj_path_cursor', 1)
    set_('obj_i', var('obj_path_saved_row'))


@actor.define('s3k checkpoint save', at=(24834, 169085))
def s3k_checkpoint_save():
    replace('scene registers', 169, item('scene registers', 38))
    replace('scene registers', 170, item('scene registers', 39))
    set_('s3k_saved_shown', var('s3k_act_shown'))
    replace('scene registers', 171, item('scene registers', 56))
    replace('scene registers', 172, item('scene registers', 49))
    set_('s3k_saved_water_latch', item('scene registers', 167))
    set_('s3k_saved_timer', item('scene registers', 68))
    set_('s3k_saved_priority', item('scene registers', 104))
    set_('s3k_saved_number', item('scene registers', 105))


@actor.define('traversal move and ride', at=(10152, 179560))
def traversal_move_and_ride():  # noqa: PLR0915
    call('run code at %s', 8328)
    replace('simulation registers', 45, num('1'))
    with repeat(length('traversal near move')):
        call(
            'run stored %s count %s with %s %s %s %s',
            88879,
            '1',
            item('traversal near move', item('simulation registers', 45)),
            text(''),
            text(''),
            text(''),
        )
        with if_(
            and_(
                eq(
                    item('obj_kind_id', var('traversal obj i')),
                    item('traversal row expected kinds', item('simulation registers', 46)),
                ),
                eq(item('obj_active', var('traversal obj i')), num(1)),
            ),
        ):
            set_('cached 1', abs_(item('obj_x', var('traversal obj i')) - var('player_x')))
            with if_(
                and_(
                    lt(var('cached 1'), 1024),
                    or_(
                        not_(eq(var('campaign zone'), num(4))),
                        and_(
                            lt(var('cached 1'), 800),
                            lt(abs_(item('obj_y', var('traversal obj i')) - var('player_y')), 560),
                        ),
                    ),
                ),
            ):
                replace('simulation registers', 47, item('obj_x', var('traversal obj i')))
                replace('simulation registers', 48, item('obj_y', var('traversal obj i')))
                with if_(gt(item('obj_cooldown', var('traversal obj i')), 0)):
                    replace(
                        'obj_cooldown',
                        var('traversal obj i'),
                        item('obj_cooldown', var('traversal obj i')) - 1,
                    )
                with if_(eq(var('traversal tr family'), num(8))):
                    replace('simulation registers', 49, num(0))
                    set_('cached 2', item('obj_cooldown', var('traversal obj i')))
                    with if_(eq(var('cached 2'), num(SPRING_FIRST))):
                        replace('simulation registers', 49, num('1'))
                    with if_(and_(lt(var('cached 2'), SPRING_HIGH), gt(var('cached 2'), SPRING_LOW))):
                        replace('simulation registers', 49, num(2))
                    set_('cached 2', item('simulation registers', 49))
                    replace('obj_frame', var('traversal obj i'), var('cached 2'))
                    with if_(eq(item('obj_state', var('traversal obj i')), num(1))):
                        replace('obj_frame', var('traversal obj i'), 3 + var('cached 2'))
                    with if_(gt(item('obj_state', var('traversal obj i')), 2)):
                        replace('obj_frame', var('traversal obj i'), 7 + var('cached 2'))
                    with if_(eq(floor(item('obj_subtype', var('traversal obj i')) / 2) % 2, num(1))):
                        replace('obj_frame', var('traversal obj i'), item('obj_frame', var('traversal obj i')) + 11)
                with if_(eq(var('campaign zone'), num(1))):
                    with if_(eq(var('traversal tr family'), num(1))):
                        call('apply traversal row commands %s', text(1))
                        with if_(not_(eq(item('obj_state', var('traversal obj i')), num(6)))):
                            replace('simulation registers', 54, floor(item('obj_x', var('traversal obj i'))))
                            set_('traversal obj ay', floor(item('obj_y', var('traversal obj i'))))
                            replace('simulation registers', 49, item('simulation registers', 51))
                            replace('simulation registers', 55, var('traversal obj i') + 1)
                            with repeat(4):
                                call('apply traversal row commands %s', text(326))
                            call('apply traversal row commands %s', text(375))
                    with if_(eq(var('traversal tr family'), num(2))):
                        call('apply traversal row commands %s', text(412))
                        with repeat(item('simulation registers', 52)):
                            call('apply traversal row commands %s', text(442))
                        call('apply traversal row commands %s', text(491))
                with if_(eq(var('campaign zone'), num(2))):
                    with if_(eq(var('traversal tr family'), num(9))):
                        with if_(gt(item('obj_subtype', var('traversal obj i')), 127)):
                            replace(
                                'simulation registers',
                                54,
                                32 * (floor(item('obj_subtype', var('traversal obj i')) / 16) % 4),
                            )
                            with if_(not_(gt(var('player_y'), item('obj_origin_y', var('traversal obj i')) - 60))):
                                with if_(eq(item('obj_state', var('traversal obj i')), num(0))):
                                    replace('obj_state', var('traversal obj i'), num('1'))
                                    replace('obj_vx', var('traversal obj i'), num(0))
                                    broadcast('sfx_fan_latch')
                                call(
                                    'run stored %s count %s with %s %s %s %s',
                                    81479,
                                    2,
                                    var('traversal obj i'),
                                    8,
                                    text(''),
                                    text(''),
                                )
                            with if_(gt(var('player_y'), item('obj_origin_y', var('traversal obj i')) + 20)):
                                with if_(eq(item('obj_state', var('traversal obj i')), num(1))):
                                    replace('obj_state', var('traversal obj i'), num(0))
                                    replace('obj_vy', var('traversal obj i'), num(0))
                                    broadcast('sfx_fan_latch')
                                call('original ice motion / obj_timer %s', 8)
                            call('apply traversal row commands %s', text(528))
                        call('apply traversal row commands %s', text(545))
                    with if_(eq(var('traversal tr family'), num(12))):
                        set_(
                            'traversal obj ay',
                            item('obj_origin_y', var('traversal obj i')) - item('obj_y', var('traversal obj i')),
                        )
                        with if_(eq(item('obj_state', var('traversal obj i')), num(0))):
                            call('apply traversal row commands %s', text(629))
                        with elif_(eq(item('obj_state', var('traversal obj i')), num(1))):
                            with if_(gt(item('obj_timer', var('traversal obj i')), 0)):
                                call('original ice motion / obj_timer %s', '1')
                            with elif_(gt(var('traversal obj ay'), 0)):
                                change('traversal obj ay', -8)
                            with else_():
                                replace('obj_state', var('traversal obj i'), num(2))
                                replace('obj_timer', var('traversal obj i'), num(59))
                        with else_():
                            with if_(eq(item('obj_state', var('traversal obj i')), num(2))):
                                with if_(gt(item('obj_timer', var('traversal obj i')), 0)):
                                    call('original ice motion / obj_timer %s', '1')
                                with else_():
                                    replace('obj_state', var('traversal obj i'), num(3))
                            with if_(eq(item('obj_state', var('traversal obj i')), num(3))):
                                with if_(eq(var('traversal obj ay'), num(80))):
                                    replace('obj_state', var('traversal obj i'), num(0))
                                    broadcast('sfx_dash')
                                with else_():
                                    call('apply traversal row commands %s', text(654))
                        with if_(
                            and_(
                                gt(
                                    var('traversal obj ay'),
                                    sub(
                                        item('obj_origin_y', var('traversal obj i')),
                                        item('obj_y', var('traversal obj i')),
                                    ),
                                ),
                                and_(
                                    gt(var('traversal obj ay'), 24),
                                    eq(var('obj_standing'), var('traversal obj i')),
                                ),
                            ),
                        ):
                            set_('obj_standing', num(0))
                        replace(
                            'obj_y',
                            var('traversal obj i'),
                            item('obj_origin_y', var('traversal obj i')) - var('traversal obj ay'),
                        )
                    with if_(eq(var('traversal tr family'), num(14))):
                        call('apply traversal row commands %s', text(693))
                    with if_(eq(var('traversal tr family'), num(15))):
                        call('apply traversal row commands %s', text(761))
                with if_(eq(var('campaign zone'), num(3))):
                    with if_(eq(var('traversal tr family'), num(16))):
                        call('apply traversal row commands %s', text(814))
                    with if_(eq(var('traversal tr family'), num(19))):
                        set_(
                            'cached 2',
                            div(
                                mul(
                                    mod(
                                        add(
                                            item('obj_subtype', var('traversal obj i')),
                                            var('stage_ticks') * item('obj_flip', var('traversal obj i')),
                                        ),
                                        256,
                                    ),
                                    360,
                                ),
                                256,
                            ),
                        )
                        replace('simulation registers', 49, var('cached 2'))
                        replace('simulation registers', 54, cos(var('cached 2')))
                        set_('traversal obj ay', sin(var('cached 2')))
                        replace(
                            'obj_x',
                            var('traversal obj i'),
                            add(
                                item('obj_origin_x', var('traversal obj i')),
                                floor(80 * item('simulation registers', 54)),
                            ),
                        )
                        replace(
                            'obj_y',
                            var('traversal obj i'),
                            item('obj_origin_y', var('traversal obj i')) - floor(80 * var('traversal obj ay')),
                        )
                        call('traversal move and ride / obj_x %s %s %s %s', '1', 16, 2, 32)
                        call('traversal move and ride / obj_x %s %s %s %s', 3, 48, 4, 64)
                with if_(eq(var('campaign zone'), num(4))):
                    with if_(eq(var('traversal tr family'), num(22))):
                        with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(0))):
                            set_(
                                'cached 2',
                                add(
                                    0,
                                    or_(
                                        eq(var('traversal cnz cylinder'), var('traversal obj i')),
                                        eq(var('obj_standing'), var('traversal obj i')),
                                    ),
                                ),
                            )
                            replace('simulation registers', 60, var('cached 2'))
                            with if_(not_(eq(var('cached 2'), item('obj_state', var('traversal obj i'))))):
                                with if_(gt(var('cached 2'), item('obj_state', var('traversal obj i')))):
                                    set_('cached 3', floor(item('obj_timer', var('traversal obj i'))))
                                    with if_(
                                        and_(
                                            lt(abs_(item('obj_vy', var('traversal obj i'))), 2),
                                            and_(not_(lt(var('cached 3'), -64)), lt(var('cached 3'), 64)),
                                        ),
                                    ):
                                        replace(
                                            'obj_vy',
                                            var('traversal obj i'),
                                            item('obj_vy', var('traversal obj i')) + 4,
                                        )
                                        set_(
                                            'cached 4',
                                            item(
                                                'traversal cnz cylinder cap',
                                                floor(item('obj_subtype', var('traversal obj i')) / 16) % 8 + 1,
                                            ),
                                        )
                                        with if_(not_(gt(var('cached 4'), item('obj_vy', var('traversal obj i'))))):
                                            replace('obj_vy', var('traversal obj i'), var('cached 4'))
                                replace('obj_state', var('traversal obj i'), var('cached 2'))
                            replace(
                                'obj_timer',
                                var('traversal obj i'),
                                item('obj_timer', var('traversal obj i')) + item('obj_vy', var('traversal obj i')),
                            )
                            with if_(eq(floor(item('obj_timer', var('traversal obj i'))), num(0))):
                                with if_(
                                    and_(
                                        eq(var('traversal cnz cylinder'), var('traversal obj i')),
                                        eq(var('s3k_held_down'), num(1)),
                                    ),
                                ):
                                    replace(
                                        'obj_vy',
                                        var('traversal obj i'),
                                        item('obj_vy', var('traversal obj i')) + '0.125',
                                    )
                                with elif_(
                                    and_(
                                        eq(var('traversal cnz cylinder'), var('traversal obj i')),
                                        eq(item('scene registers', 77), num(1)),
                                    ),
                                ):
                                    call('traversal move and ride / obj_vy %s', '0.125')
                                with elif_(lt(abs_(item('obj_vy', var('traversal obj i'))), '0.5')):
                                    replace('obj_vy', var('traversal obj i'), num(0))
                            with elif_(lt(floor(item('obj_timer', var('traversal obj i'))), 0)):
                                with if_(
                                    gt(
                                        item(
                                            'traversal cnz cylinder cap',
                                            floor(item('obj_subtype', var('traversal obj i')) / 16) % 8 + 1,
                                        ),
                                        item('obj_vy', var('traversal obj i')),
                                    ),
                                ):
                                    replace(
                                        'obj_vy',
                                        var('traversal obj i'),
                                        item('obj_vy', var('traversal obj i')) + '0.125',
                                    )
                                    with if_(lt(item('obj_vy', var('traversal obj i')), 0)):
                                        replace(
                                            'obj_vy',
                                            var('traversal obj i'),
                                            item('obj_vy', var('traversal obj i')) + '0.0625',
                                        )
                                    with elif_(
                                        and_(
                                            eq(var('traversal cnz cylinder'), var('traversal obj i')),
                                            eq(var('s3k_held_down'), num(1)),
                                        ),
                                    ):
                                        replace(
                                            'obj_vy',
                                            var('traversal obj i'),
                                            item('obj_vy', var('traversal obj i')) + '0.125',
                                        )
                            with elif_(
                                lt(
                                    sub(
                                        0,
                                        item(
                                            'traversal cnz cylinder cap',
                                            floor(item('obj_subtype', var('traversal obj i')) / 16) % 8 + 1,
                                        ),
                                    ),
                                    item('obj_vy', var('traversal obj i')),
                                ),
                            ):
                                call('traversal move and ride / obj_vy %s', '0.125')
                                with if_(lt(item('obj_vy', var('traversal obj i')), 0)):
                                    with if_(
                                        and_(
                                            eq(var('traversal cnz cylinder'), var('traversal obj i')),
                                            eq(item('scene registers', 77), num(1)),
                                        ),
                                    ):
                                        call('traversal move and ride / obj_vy %s', '0.125')
                                with else_():
                                    call('traversal move and ride / obj_vy %s', '0.0625')
                            replace(
                                'obj_y',
                                var('traversal obj i'),
                                sub(
                                    item('obj_origin_y', var('traversal obj i')),
                                    floor(item('obj_timer', var('traversal obj i'))),
                                ),
                            )
                        with else_():
                            with if_(
                                and_(
                                    gt(item('obj_subtype', var('traversal obj i')) % 16, 0),
                                    lt(item('obj_subtype', var('traversal obj i')) % 16, 9),
                                ),
                            ):
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(1))):
                                    call('traversal move and ride / obj_x %s %s', '1', 8)
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(2))):
                                    call('traversal move and ride / obj_x %s %s', '1', 4)
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(3))):
                                    call('run shared traversal move and ride steps')
                                    replace(
                                        'obj_x',
                                        var('traversal obj i'),
                                        add(
                                            item('obj_origin_x', var('traversal obj i')),
                                            var('cached 2') + floor(var('cached 2') / 2),
                                        ),
                                    )
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(4))):
                                    call('traversal move and ride / obj_x %s %s', '1', 2)
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(5))):
                                    call('traversal move and ride / obj_y %s %s', '1', 8)
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(6))):
                                    call('traversal move and ride / obj_y %s %s', '1', 4)
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(7))):
                                    call('run shared traversal move and ride steps')
                                    replace(
                                        'obj_y',
                                        var('traversal obj i'),
                                        sub(
                                            item('obj_origin_y', var('traversal obj i')),
                                            var('cached 2') + floor(var('cached 2') / 2),
                                        ),
                                    )
                                with if_(eq(item('obj_subtype', var('traversal obj i')) % 16, num(8))):
                                    call('traversal move and ride / obj_y %s %s', '1', 2)
                                call('run code at %s', 86216)
                            with if_(gt(item('obj_subtype', var('traversal obj i')) % 16, 8)):
                                call('run code at %s', 86216)
                                with if_(lt(floor(item('obj_range', var('traversal obj i')) / 256), 128)):
                                    replace(
                                        'obj_range',
                                        var('traversal obj i'),
                                        item('obj_range', var('traversal obj i')) + 32768,
                                    )
                                    with if_(
                                        lt(
                                            mul(
                                                floor(item('obj_subtype', var('traversal obj i')) / 16) * 64,
                                                item('obj_flip', var('traversal obj i')),
                                            ),
                                            0,
                                        ),
                                    ):
                                        replace(
                                            'obj_state',
                                            var('traversal obj i'),
                                            (item('obj_state', var('traversal obj i')) + 3) % 4,
                                        )
                                    with else_():
                                        replace(
                                            'obj_state',
                                            var('traversal obj i'),
                                            (item('obj_state', var('traversal obj i')) + 1) % 4,
                                        )
                                with if_(eq(item('obj_state', var('traversal obj i')), num(0))):
                                    call('traversal move and ride / obj_x %s %s', 65, 8)
                                    replace(
                                        'obj_y',
                                        var('traversal obj i'),
                                        item('obj_origin_y', var('traversal obj i')) + 32,
                                    )
                                with if_(eq(item('obj_state', var('traversal obj i')), num(1))):
                                    call('traversal move and ride / obj_y %s %s', 65, 8)
                                    replace(
                                        'obj_x',
                                        var('traversal obj i'),
                                        item('obj_origin_x', var('traversal obj i')) + 32,
                                    )
                                set_(
                                    'cached 2',
                                    floor(
                                        div(
                                            item(
                                                'traversal cnz sine',
                                                floor(item('obj_range', var('traversal obj i')) / 256) % 256 + 65,
                                            ),
                                            8,
                                        ),
                                    ),
                                )
                                with if_(eq(item('obj_state', var('traversal obj i')), num(2))):
                                    replace(
                                        'obj_x',
                                        var('traversal obj i'),
                                        item('obj_origin_x', var('traversal obj i')) - var('cached 2'),
                                    )
                                    replace(
                                        'obj_y',
                                        var('traversal obj i'),
                                        item('obj_origin_y', var('traversal obj i')) - 32,
                                    )
                                with if_(eq(item('obj_state', var('traversal obj i')), num(3))):
                                    replace(
                                        'obj_y',
                                        var('traversal obj i'),
                                        item('obj_origin_y', var('traversal obj i')) + var('cached 2'),
                                    )
                                    replace(
                                        'obj_x',
                                        var('traversal obj i'),
                                        item('obj_origin_x', var('traversal obj i')) - 32,
                                    )
                        call('run 2 stored routines %s %s', text(88272), text(88525))
                        with if_(
                            and_(
                                and_(eq(var('obj_standing'), var('traversal obj i')), eq(var('grounded'), num(1))),
                                and_(
                                    eq(var('traversal cnz cylinder'), num(0)),
                                    and_(
                                        eq(var('obj_controlled'), num(0)),
                                        and_(
                                            eq(item('simulation registers', 513), 'true'),
                                            eq(item('simulation registers', 489), 'true'),
                                        ),
                                    ),
                                ),
                            ),
                        ):
                            set_('traversal cnz cylinder', var('traversal obj i'))
                            replace('simulation registers', 66, num('1'))
                            replace(
                                'simulation registers',
                                67,
                                128 * lt(var('player_x'), item('obj_x', var('traversal obj i'))),
                            )
                            replace(
                                'simulation registers',
                                68,
                                floor(abs_(var('player_x') - item('obj_x', var('traversal obj i')))) % 256,
                            )
                            set_('vx', num(0))
                            set_('vy', num(0))
                            set_('ground_speed', num(0))
                            set_('rolling', num(0))
                            replace('scene registers', 10, num(0))
                            replace('scene registers', 1, var('s3k_held_jump'))
                            with if_(
                                and_(
                                    eq(item('obj_subtype', var('traversal obj i')) % 16, num(0)),
                                    eq(item('simulation registers', 69), num(0)),
                                ),
                            ):
                                replace('simulation registers', 70, num(240))
                                replace('simulation registers', 69, num('1'))
                    with if_(eq(var('traversal tr family'), num(22))):
                        call('run code at %s', 88409)
                        set_(
                            'cached 2',
                            sub(
                                floor(item('obj_home_x', var('traversal obj i')) / 128) * 128,
                                item('simulation registers', 503),
                            ),
                        )
                        with if_(or_(lt(var('cached 2'), 0), gt(var('cached 2'), 800))):
                            replace('obj_frame', var('traversal obj i'), num(0))
                            replace('obj_cooldown', var('traversal obj i'), num(0))
                        with elif_(eq(item('obj_cooldown', var('traversal obj i')), num(0))):
                            replace(
                                'obj_frame',
                                var('traversal obj i'),
                                (item('obj_frame', var('traversal obj i')) + 1) % 4,
                            )
                            replace('obj_cooldown', var('traversal obj i'), num(2))
                with if_(eq(var('campaign zone'), num(5))):
                    with if_(eq(var('traversal tr family'), num(23))):
                        call('apply traversal row commands %s', text(1068))
                    with if_(eq(var('traversal tr family'), num(25))):
                        set_('ice lift stand', var('obj_standing'))
                        set_('ice lift timer', item('obj_timer', var('traversal obj i')))
                        call(
                            'when %s = %s run code at %s',
                            item('obj_state', var('traversal obj i')),
                            text(1),
                            text(8390),
                        )
                        call('apply traversal row commands %s', text(1125))
                        note(
                            actor_data.baked_text('campaign_simulation.objects', 'ice lift launch floor note'),
                            at=(11700, 194948),
                            size=(320, 96),
                            minimized=True,
                        )
                        with if_(
                            and_(
                                and_(
                                    eq(var('ice lift stand'), var('traversal obj i')),
                                    eq(var('obj_standing'), num(0)),
                                ),
                                lt(var('vy'), item('obj_range', var('traversal obj i'))),
                            ),
                        ):
                            set_('vy', item('obj_range', var('traversal obj i')))
                        with if_(
                            and_(
                                gt(item('obj_timer', var('traversal obj i')), var('ice lift timer')),
                                gt(item('obj_vy', var('traversal obj i')), -5),
                            ),
                        ):
                            replace('obj_vy', var('traversal obj i'), num(-5))
                with if_(eq(var('campaign zone'), num(6))):
                    with if_(eq(var('traversal tr family'), num(26))):
                        call('apply traversal row commands %s', text(1218))
                        with if_(eq(item('obj_subtype', var('traversal obj i')), num(13))):
                            with if_(not_(lt(item('obj_state', var('traversal obj i')), 0))):
                                with if_(lt(item('obj_state', var('traversal obj i')), 2)):
                                    call('apply traversal row commands %s', text(1393))
                                with else_():
                                    call('apply traversal row commands %s', text(1411))
                                    with if_(
                                        gt(
                                            0 - item('obj_y', var('traversal obj i')),
                                            0 - item('scene registers', 56) + 176,
                                        ),
                                    ):
                                        with if_(eq(var('obj_standing'), var('traversal obj i'))):
                                            set_('obj_standing', num(0))
                                            set_('grounded', num(0))
                                        call('run code at %s', 8427)
                                        replace('obj_state', var('traversal obj i'), num(-2))
                replace(
                    'obj_dx',
                    var('traversal obj i'),
                    item('obj_x', var('traversal obj i')) - item('simulation registers', 47),
                )
                replace(
                    'obj_dy',
                    var('traversal obj i'),
                    item('obj_y', var('traversal obj i')) - item('simulation registers', 48),
                )
                with if_(
                    and_(
                        eq(var('obj_standing'), var('traversal obj i')),
                        contains('match traversal tr family choices', var('traversal tr family')),
                    ),
                ):
                    with if_(
                        and_(
                            eq(var('grounded'), 1),
                            lt(
                                abs_(var('player_x') - item('obj_x', var('traversal obj i'))),
                                item('obj_width', var('traversal obj i')) + 12,
                            ),
                        ),
                    ):
                        change('player_x', item('obj_dx', var('traversal obj i')))
                        change('player_y', item('obj_dy', var('traversal obj i')))
                        replace('scene registers', 101, item('scene registers', 101) + 1)
                    with else_():
                        set_('obj_standing', num(0))
        replace('simulation registers', 45, item('simulation registers', 45) + 1)
    with if_(eq(var('campaign zone'), num(2))):
        replace('simulation registers', 73, item('simulation registers', 74))
        replace('simulation registers', 74, num(0))
        with if_(
            or_(
                gt(item('simulation registers', 75), 0),
                or_(gt(item('simulation registers', 58), 0), gt(item('simulation registers', 76), 0)),
            ),
        ):
            replace('scene registers', 156, num('1'))
            set_('obj_controlled', num('1'))
    with if_(
        or_(
            gt(item('simulation registers', 77), 0),
            or_(gt(var('traversal cnz cylinder'), 0), gt(item('simulation registers', 59), 0)),
        ),
    ):
        call('apply traversal row commands %s', text(1448))
        with if_(gt(var('traversal cnz cylinder'), 0)):
            set_('traversal obj i', var('traversal cnz cylinder'))
            with if_(eq(item('simulation registers', 66), num(1))):
                replace('simulation registers', 66, num(0))
                set_(
                    'player_y',
                    add(
                        item('obj_y', var('traversal obj i')) + item('obj_top', var('traversal obj i')),
                        var('collision_radius'),
                    ),
                )
            with elif_(eq(item('scene registers', 10), num(1))):
                call('apply traversal row commands %s', text(1619))
                broadcast('sfx_jump')
            with else_():
                call('apply traversal row commands %s', text(1636))
        call('apply traversal row commands %s', text(1667))


@actor.define('route resolve breakable surfaces', at=(15767, 179560))
def route_resolve_breakable_surfaces():
    with if_(eq(item('obj_kind', var('obj_platform_row')), 'breakable-wall')):
        call('read route resolve breakable surfaces or')
        set_('cached 1', item('obj_range', var('obj_platform_row')))
        with if_(
            and_(
                and_(gt(item('obj_active', var('obj_platform_row')), 0), gt(var('cached 1'), 0)),
                and_(
                    lt(
                        abs_(var('player_x') - item('obj_x', var('obj_platform_row'))),
                        item('obj_width', var('obj_platform_row')) + var('collision_radius') + 1,
                    ),
                    and_(
                        lt(
                            abs_(
                                sub(
                                    var('player_y'),
                                    var('obj_platform_top') - item('obj_top', var('obj_platform_row')),
                                ),
                            ),
                            item('obj_top', var('obj_platform_row')) + var('collision_radius'),
                        ),
                        or_(
                            and_(
                                eq(var('cached 1'), num(1)),
                                eq(var('result read route resolve breakable surfaces or'), 'true'),
                            ),
                            and_(
                                eq(var('cached 1'), num(2)),
                                or_(
                                    or_(eq(var('boost_active'), num(1)), gt(var('air_boost_ticks'), 0)),
                                    or_(
                                        eq(var('homing_active'), num(1)),
                                        or_(eq(var('stomp_active'), num(1)), eq(var('s3k_shield_action'), num(5))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ):
            replace(
                'obj_vx',
                var('obj_platform_row'),
                20 * lt(item('obj_x', var('obj_platform_row')), var('player_x')),
            )
            call('break Angel Island cork floors / obj_active %s', var('obj_platform_row'))
            call('run code at %s', text(113530))
            broadcast('sfx_collapse')
    with if_(eq(item('obj_kind', var('obj_platform_row')), 'bridge')):
        with if_(
            and_(
                and_(
                    eq(item('obj_frame', var('obj_platform_row')), num(6)),
                    and_(eq(item('obj_state', var('obj_platform_row')), num(0)), eq(var('stomp_active'), num(1))),
                ),
                and_(
                    _over_platform_top(_wide_top),
                    and_(
                        gt(var('previous_y') - var('collision_radius'), var('obj_platform_top') - 4),
                        lt(var('player_y') - var('collision_radius'), var('obj_platform_top') + 3),
                    ),
                ),
            ),
        ):
            replace('obj_x', var('obj_platform_row'), item('obj_home_x', var('obj_platform_row')) + 100000)
            replace('obj_state', var('obj_platform_row'), num(3))
            call('run code at %s', text(113650))
            broadcast('sfx_collapse')


@actor.define('s3k directional sweep', at=(26020, 179560))
def s3k_directional_sweep():
    replace('scene registers', 118, 1)
    with repeat(length('obj_nearby')):
        set_('obj_face_row', item('obj_nearby', item('scene registers', 118)))
        with if_(gt(item('obj_active', var('obj_face_row')), text(0))):
            with if_(eq(item('obj_is_face', var('obj_face_row')), 1)):
                with if_(
                    lt(
                        abs_(var('previous_x') + var('player_x') - 2 * item('obj_x', var('obj_face_row'))),
                        add(
                            abs_(var('previous_x') - var('player_x')),
                            2 * (item('obj_width', var('obj_face_row')) + var('collision_radius') + 2),
                        ),
                    ),
                ):
                    call('s3k directional face')
        replace('scene registers', 118, item('scene registers', 118) + 1)


@actor.define('enc patrol', at=(17785, 199339))
def enc_patrol():
    set_('cached 1', item('scene registers', 264) + 1)
    replace('scene registers', 264, var('cached 1'))
    set_('cached 3', item('scene registers', 278))
    set_('enc cue index', index_of('enc cue kind', var('cached 3')))
    with if_(
        and_(
            gt(var('enc cue index'), 0),
            eq(var('cached 1') % item('enc cue period', var('enc cue index')), num(1)),
        ),
    ):
        broadcast(item('enc cue sound', var('enc cue index')))
    set_('cached 2', item('scene registers', 280) + item('scene registers', 283) * sin(var('cached 1') * 2))
    replace('scene registers', 265, var('cached 2'))
    replace(
        'scene registers',
        266,
        item('scene registers', 281) + item('scene registers', 284) * cos(var('cached 1') * 3),
    )
    set_('cached 4', item('scene registers', 282))
    with if_(contains('match enc attack choices 3', var('cached 3'))):
        replace(
            'scene registers',
            266,
            var('cached 4') + (22 + abs_(item('scene registers', 284) * sin(var('cached 1') * '2.5'))),
        )
    set_('cached 5', item('scene registers', 266))
    with if_(contains('match enc attack choices 2', var('cached 3'))):
        replace('scene registers', 268, num('1'))
        replace('scene registers', 269, var('cached 2') + 38 * cos(var('cached 1') * 5))
        replace('scene registers', 270, var('cached 5') + 30 * sin(var('cached 1') * 5))
    with if_(contains('match enc attack choices', var('cached 3'))):
        with if_(eq(var('cached 1') % 100, num(1))):
            replace('scene registers', 268, num('1'))
            replace('scene registers', 269, var('cached 2'))
            replace('scene registers', 270, var('cached 5'))
            set_('enc shot dx', num('1.5'))
            with if_(lt(var('player_x'), var('cached 2'))):
                set_('enc shot dx', num('-1.5'))
        with if_(gt(item('scene registers', 268), 0)):
            replace('scene registers', 268, item('scene registers', 268) + 1)
            replace('scene registers', 270, item('scene registers', 270) + -2)
            replace('scene registers', 269, item('scene registers', 269) + var('enc shot dx'))
            with if_(lt(item('scene registers', 270), var('cached 4') + 8)):
                replace('scene registers', 270, var('cached 4') + 8)
            with if_(gt(item('scene registers', 268), 75)):
                replace('scene registers', 268, num(0))
    with if_(gt(item('scene registers', 271), 0)):
        replace('scene registers', 271, item('scene registers', 271) + -1)
    with if_(
        and_(
            and_(contains('match enc attack choices 4', var('cached 3')), lt(var('cached 1') % 128, 48)),
            and_(lt(abs_(var('player_x') - var('cached 2')), 128), lt(abs_(var('player_y') - var('cached 5')), 100)),
        ),
    ):
        change('vx', (var('cached 2') - var('player_x')) / 190)
    call('when %s = %s run code at %s', item('scene registers', 278), text('top'), text(15768))
    call('when %s = %s run code at %s', item('scene registers', 277), text(13), text(15853))
    replace('obj_x', item('scene registers', 267), item('scene registers', 265))
    replace('obj_y', item('scene registers', 267), item('scene registers', 266))


@actor.define(
    'traversal move and ride / obj_x %s %s %s %s',
    'value',
    'value 2',
    'value 3',
    'value 4',
    at=(22097, 219591),
)
def traversal_move_and_ride_obj_x():
    call(
        'run stored %s count %s with %s %s %s %s',
        81023,
        4,
        arg('value'),
        arg('value 2'),
        arg('value 3'),
        arg('value 4'),
    )


@actor.define('traversal move and ride / obj_vy %s', 'value 2', at=(27350, 219591))
def traversal_move_and_ride_obj_vy():
    call(
        'run stored %s count %s with %s %s %s %s',
        81653,
        2,
        var('traversal obj i'),
        arg('value 2'),
        text(''),
        text(''),
    )


@actor.define('traversal move and ride / obj_x %s %s', 'value', 'value 2', at=(1905, 221295))
def traversal_move_and_ride_obj_x_2():
    call('run stored %s count %s with %s %s %s %s', 82626, 2, arg('value'), arg('value 2'), text(''), text(''))


@actor.define('traversal move and ride / obj_y %s %s', 'value', 'value 2', at=(3255, 221295))
def traversal_move_and_ride_obj_y():
    call('run stored %s count %s with %s %s %s %s', 82645, 2, arg('value'), arg('value 2'), text(''), text(''))


@actor.define('s3k directional solid / grounded %s', 'value', at=(7799, 221295))
def s3k_directional_solid_grounded():
    set_('grounded', 1)
    set_('surface_angle', 0)
    set_('ground_speed', var('vx'))
    set_('vy', 0)
    set_('obj_standing', arg('value'))
    set_('air_action_used', 0)
    replace('scene registers', 4, 0)
    set_('stomp_active', 0)
    set_('homing_active', 0)
    with if_(not_(eq(var('s3k_step_was_grounded'), 1))):
        set_('rolling', and_(eq(var('s3k_held_down'), 1), gt(abs_(var('ground_speed')), text(0.7))))
    replace('scene registers', 6, 0)
    set_('air_dash_ticks', 0)
    set_('dash_recovery_ticks', 0)
    set_('air_boost_ticks', 0)


@actor.define('s3k directional face / obj_face_time %s %s %s', 'value', 'value 2', 'value 3', at=(12839, 221295))
def s3k_directional_face_obj_face_time():
    set_('obj_face_time', (arg('value') - var('previous_y')) / var('obj_face_step_y'))
    call('update directional face position')
    with if_(lt(var('obj_face_time'), var('obj_face_best'))):
        note(
            'Face 1 is the top. Its exact left edge holds Sonic too. The underside takes neither edge.',
            at=(13900, 221500),
            size=(300, 80),
            minimized=True,
        )
        with if_(
            or_(
                lt(abs_(var('obj_face_x') - item('obj_x', var('obj_face_row'))), arg('value 2')),
                and_(
                    eq(arg('value 3'), num(1)),
                    eq(var('obj_face_x'), item('obj_x', var('obj_face_row')) - arg('value 2')),
                ),
            ),
        ):
            set_('obj_face_best', var('obj_face_time'))
            set_('obj_face_result', arg('value 3'))


@actor.define('s3k directional face / obj_face_x %s', 'value', at=(17480, 221295))
def s3k_directional_face_obj_face_x():
    call('update directional face position')
    with if_(lt(var('obj_face_time'), var('obj_face_best'))):
        with if_(gt(var('obj_face_y'), var('obj_face_bottom') + 4)):
            with if_(lt(var('obj_face_y'), var('obj_face_top') - 4)):
                set_('obj_face_best', var('obj_face_time'))
                set_('obj_face_result', arg('value'))


@actor.define('read route resolve breakable surfaces or', at=(4639, 222636))
def read_route_resolve_breakable_surfaces_or():
    set_(
        'result read route resolve breakable surfaces or',
        or_(
            or_(
                eq(var('boost_active'), num(1)),
                or_(gt(var('air_boost_ticks'), 0), eq(var('homing_active'), num(1))),
            ),
            or_(
                eq(var('stomp_active'), num(1)),
                or_(
                    eq(var('s3k_shield_action'), num(5)),
                    and_(
                        eq(var('rolling'), num(1)),
                        and_(
                            not_(lt(abs_(var('vx')), '4.5')),
                            or_(eq(var('grounded'), num(1)), eq(var('obj_shield'), num(5))),
                        ),
                    ),
                ),
            ),
        ),
    )


@actor.define(
    'route step active currents by x',
    at=(14616, 224928),
    note=Note(
        'Hero X-bucket filter (width 128) for HCZ current rows. Preserves original row order, overlaps, fan/intro '
        'checks, and ends on the final act row (15 / 17) so hcz_route_current and Ride VM temporary registers '
        'match a full scan.',
        at=(15718, 224928),
        size=(420, 130),
        minimized=True,
    ),
)
def route_step_active_currents_by_x():
    with if_(eq(var('s3k_act'), 1)):
        set_('hcz current bucket count', num(0))
        note(
            'Act 1 rows span [896, 12144). Outside or in empty 128px gaps, only row 15 runs to preserve '
            'hcz_route_current and Ride VM scratch state.',
            at=(15718, 225124),
            size=(420, 130),
            minimized=True,
        )
        with if_(and_(lt(var('player_x'), text(12144)), not_(lt(var('player_x'), text(896))))):
            set_('hcz current bucket', floor(var('player_x') / 128) + 1)
            set_('hcz current bucket count', item('hcz current bucket counts', var('hcz current bucket')))
        with if_(gt(var('hcz current bucket count'), text(0))):
            set_('hcz current bucket cursor', item('hcz current bucket starts', var('hcz current bucket')))
            note(
                'Walk precomputed candidate rows for this 128px X bucket in original ascending order. Each slice '
                'ends on row 15 without duplicating it.',
                at=(15718, 225468),
                size=(420, 130),
                minimized=True,
            )
            with repeat(var('hcz current bucket count')):
                replace(
                    'simulation registers',
                    142,
                    item('hcz current bucket rows', var('hcz current bucket cursor')),
                )
                call('apply traversal row commands %s', text(2896))
                change('hcz current bucket cursor', 1)
        with else_():
            replace('simulation registers', 142, num(15))
            call('apply traversal row commands %s', text(2896))
    note(
        actor_data.baked_text('campaign_simulation.objects', 'act 2 current span note'),
        at=(15718, 225892),
        size=(420, 130),
        minimized=True,
    )
    with elif_(and_(lt(var('player_x'), text(TUNNEL_RIGHT)), not_(lt(var('player_x'), text(TUNNEL_LEFT))))):
        replace('simulation registers', 142, num(16))
        with repeat(whole(2)):
            call('apply traversal row commands %s', text(2896))
    with else_():
        replace('simulation registers', 142, num(17))
        call('apply traversal row commands %s', text(2896))


@actor.define('check target eligibility', at=(6003, 8792))
def check_target_eligibility():
    with if_(eq(item('obj_is_target', item('obj_nearby', item('scene registers', 83))), num(1))):
        change('program counter', 6)
    with else_():
        change('program counter', 238)


@actor.define('advance targeting row', at=(7988, 8792))
def advance_targeting_row():
    replace('scene registers', 83, item('scene registers', 83) + 1)
    call('step counted loop jump %s', text(-238))


@actor.define(
    'check a moving platform for drawing',
    at=(9759, 8792),
    note=Note(
        'Each load indexes both machinery tables. Recheck activity and visibility in nearby order. Families 1 to 7 '
        'belong to Hydrocity and 8 to 20 to Marble Garden. Continue stored drawing at the first match.',
        at=(11359, 8792),
        size=(360, 160),
        minimized=True,
    ),
)
def check_a_moving_platform_for_drawing():
    with repeat_until(gt(var('program counter'), 90847)):
        set_('cached 1', item('campaign nearby rows', item('simulation registers', 551)))
        replace('simulation registers', 552, var('cached 1'))
        with if_(
            and_(eq(item('obj_active', var('cached 1')), num(1)), eq(item('obj_visible', var('cached 1')), num(1))),
        ):
            with if_(eq(var('campaign zone'), num(2))):
                set_('lookup scan index', item('Hydrocity machinery by row', var('cached 1')))
                with if_(gt(var('lookup scan index'), 0)):
                    replace('simulation registers', 554, var('lookup scan index'))
                with else_():
                    replace('simulation registers', 554, num(0))
                    set_('lookup scan index', num(8))
            with else_():
                set_('lookup scan index', item('Marble machinery by row', var('cached 1')))
                with if_(gt(var('lookup scan index'), 0)):
                    replace('simulation registers', 554, var('lookup scan index') + 7)
                with else_():
                    replace('simulation registers', 554, num(0))
                    set_('lookup scan index', num(14))
            with if_(
                and_(
                    gt(
                        item('simulation registers', 554),
                        item('procedure argument frames', length('procedure argument frames') - 4),
                    ),
                    not_(
                        gt(
                            item('simulation registers', 554),
                            item('procedure argument frames', length('procedure argument frames') - 3),
                        ),
                    ),
                ),
            ):
                set_('simulation dictionary index', item('command indices', 90887))
                call('read stored opcode and field')
                change('program counter', 41)
            with else_():
                replace('simulation registers', 553, num(0))
                set_('simulation dictionary index', item('command indices', 90961))
                call('read stored opcode and field')
        with if_(eq(var('program counter'), num(90847))):
            change('program counter', 115)
            call('advance platform drawing row')


@actor.define('advance platform drawing row', at=(11842, 8792))
def advance_platform_drawing_row():
    replace('simulation registers', 551, item('simulation registers', 551) + 1)
    call('step counted loop jump %s', text(-115))


@actor.define('check a nearby rider', at=(13613, 8792))
def check_a_nearby_rider():
    set_('obj_i', item('campaign nearby rows', item('simulation registers', 116)))
    with if_(eq(item('obj_active', var('obj_i')), num(1))):
        change('program counter', 8)
    with else_():
        change('program counter', 202)


@actor.define('advance rider row', at=(15311, 8792))
def advance_rider_row():
    replace('simulation registers', 116, item('simulation registers', 116) + 1)
    call('step counted loop jump %s', text(-202))


@actor.define('check enemy cooldown', at=(17082, 8792))
def check_enemy_cooldown():
    set_('obj_i', item('enemy working object rows', item('simulation registers', 319)))
    with if_(gt(item('obj_cooldown', var('obj_i')), 0)):
        change('program counter', 8)
    with else_():
        change('program counter', 36)


@actor.define('check active enemy', at=(18821, 8792))
def check_active_enemy():
    with if_(gt(item('obj_active', var('obj_i')), 0)):
        change('program counter', 5)
    with else_():
        change('program counter', 134)


@actor.define(
    'sync ride control',
    at=(40300, 3784),
    note=Note(
        actor_data.baked_text('campaign_simulation.objects', 'sync ride control note'),
        at=(40840, 3784),
        size=(360, 100),
        minimized=True,
    ),
)
def sync_ride_control():
    with if_(
        and_(eq(var('s3k_dead'), num(0)), and_(gt(var('campaign zone'), 1), not_(eq(var('campaign zone'), num(5))))),
    ):
        with if_(eq(var('ride control owned'), num(1))):
            call('physics record input')
            with if_(eq(item('scene registers', 127), num(0))):
                call('s3k path tick')
        with if_(eq(var('hurt_active'), num(0))):
            with if_(
                or_(
                    and_(not_(eq(var('campaign zone'), num(4))), eq(var('obj_controlled'), num(1))),
                    gt(
                        add(
                            var('traversal cnz cylinder') + item('simulation registers', 65),
                            item('scene registers', 123),
                        ),
                        0,
                    ),
                ),
            ):
                call('s3k cancel air moves')
                set_('air_action_used', num(0))
                replace('scene registers', 4, num(0))
                set_('s3k_shield_used', num(0))
                with if_(gt(item('simulation registers', 59), 0)):
                    set_('player_pose', 'fall')


@actor.define('update directional face position', at=(46900, 3264))
def update_directional_face_position():
    set_('obj_face_x', var('previous_x') + var('obj_face_step_x') * var('obj_face_time'))
    set_('obj_face_y', var('previous_y') + var('obj_face_step_y') * var('obj_face_time'))


@actor.define(
    'sync nearby platform rows',
    at=(54200, 80),
    note=Note(
        'Collect moving and newly active platforms. The next pass removes duplicates and selects the platforms '
        'within reach.',
        at=(54760, 80),
        size=(390, 130),
    ),
)
def sync_nearby_platform_rows():
    set_('platform sync cursor', num('1'))
    with repeat(length('campaign nearby rows')):
        set_('platform sync row', item('campaign nearby rows', var('platform sync cursor')))
        with if_(eq(item('obj_is_face', var('platform sync row')), num(1))):
            replace('obj_contact_face', var('platform sync row'), num(0))
            replace('obj_contact_tick', var('platform sync row'), num(-1))
        with if_(eq(item('obj_is_platform', var('platform sync row')), num(1))):
            with if_(not_(contains('campaign solid rows', var('platform sync row')))):
                append('campaign solid rows', var('platform sync row'))
        change('platform sync cursor', 1)


@actor.define(
    'init path sides',
    at=(54200, 4616),
    note=Note(
        'Seed every path switcher side from player_x/player_y so entry, swap and checkpoint respawn never '
        'spuriously flip planes.',
        at=(54760, 4616),
        size=(320, 96),
    ),
)
def init_path_sides():
    call('run code at %s', 93495)


@actor.define(
    'prepare contact platforms',
    at=(64200, 1384),
    note=Note(
        'Check the solid rows in placement order. The vertical test wraps across the seam. After this loop the '
        'rider check releases lost support.',
        at=(64760, 1384),
        size=(330, 135),
        minimized=True,
    ),
)
def prepare_contact_platforms():
    clear('obj_platforms')
    set_('platform sync cursor', num('1'))
    set_('platform sync row', item('scene registers', 162))
    with repeat(length('campaign solid rows')):
        set_('platform sync row', item('campaign solid rows', var('platform sync cursor')))
        with if_(eq(item('obj_is_face', var('platform sync row')), num(1))):
            replace('obj_contact_face', var('platform sync row'), num(0))
            replace('obj_contact_tick', var('platform sync row'), num(-1))
        with if_(
            and_(
                eq(item('obj_is_platform', var('platform sync row')), num(1)),
                eq(index_of('campaign solid rows', var('platform sync row')), var('platform sync cursor')),
            ),
        ):
            with if_(gt(item('obj_active', var('platform sync row')), 0)):
                with if_(lt(abs_(item('obj_x', var('platform sync row')) - var('player_x')), 800)):
                    with if_(
                        lt(
                            (item('obj_y', var('platform sync row')) - var('player_y') + 560) % var('s3k_wrap_px'),
                            1120,
                        ),
                    ):
                        append('obj_platforms', var('platform sync row'))
            change('platform sync cursor', 1)
        with else_():
            remove('campaign solid rows', var('platform sync cursor'))
    replace('simulation registers', 6, var('platform sync cursor'))
    replace('scene registers', 162, var('platform sync row'))
