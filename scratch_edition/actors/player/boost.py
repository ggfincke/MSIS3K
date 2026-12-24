# scratch_edition/actors/player/boost.py
# the boost sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, arg, call, change, cos, else_, eq, floor, go_to, gt, if_, item, lt, not_, Note, or_,
    point_in_direction, repeat, set_, set_effect, sin, stamp, switch_costume, text, var,
)

actor = Sprite('boost', layer=6, visible=False, size=200)
actor.variables = {
    'boost effect angle': 0,
    's3k speed lines': 0,
    's3k speed lines dir': 1,
    's3k speed line stamp': 0,
    'boost ring dist': 0,
}
actor.lists = actor_data.lists('player.boost')
actor.costumes = actor_data.costumes('player.boost')


@actor.define('stamp boost costume %s at %s %s', 'costume', 'x', 'y', at=(640, 0))
def stamp_boost_costume_at():
    switch_costume(0)
    go_to(arg('x'), arg('y'))
    switch_costume(arg('costume'))
    stamp()


@actor.define(
    'stamp boost ring age %s step %s base %s',
    'age',
    'step',
    'base',
    at=(3020, 220),
    note=Note(
        'Parameterizes the 3 staggered boost rings (delays 0/3/6, steps 5/7/9).',
        at=(3660, 220),
        size=(320, 110),
        minimized=True,
    ),
)
def stamp_boost_ring_age_step_base():
    with if_(and_(not_(lt(arg('age'), text(0))), lt(arg('age'), text(14)))):
        set_('boost ring dist', var('facing') * (text(-8) - arg('age') * arg('step')))
        call(
            'stamp boost costume %s at %s %s',
            arg('base') + floor(arg('age') / text(2)),
            var('sonic_body_x') - var('camera_x') + var('boost ring dist') * cos(var('boost effect angle')),
            var('sonic_body_y') - var('camera_y') + var('boost ring dist') * sin(var('boost effect angle')),
        )


@actor.define(
    'boost effect behind warp',
    at=(0, 0),
    note=Note(
        'Pruned 6 unreachable costumes (boost/<boost/trail/<trail, speed-streak-9..10) and deduped '
        'hydro-jump-highlight-1 via exact 90-deg rotation. Unified 3 boost-ring passes and fence stamping; removed '
        'media lookup and rush-boost index tables.',
        at=(360, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def boost_effect_behind_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(not_(eq(var('mode'), 'pause'))):
            with if_(
                and_(
                    eq(var('mode'), 'play'),
                    or_(
                        or_(eq(var('boost_active'), 1), gt(var('air_boost_ticks'), text(0))),
                        not_(lt(abs_(var('vx')), text(12))),
                    ),
                ),
            ):
                change('s3k speed lines', text(0.25))
                with if_(gt(var('s3k speed lines'), text(1))):
                    set_('s3k speed lines', 1)
                with if_(not_(lt(abs_(var('vx')), text(1)))):
                    set_('s3k speed lines dir', text(1) - text(2) * lt(var('vx'), text(0)))
            with else_():
                change('s3k speed lines', text(-0.16666666666666666))
                with if_(lt(var('s3k speed lines'), text(0))):
                    set_('s3k speed lines', 0)
        with if_(
            and_(
                and_(not_(eq(var('opt_detail'), 1)), gt(var('s3k speed lines'), text(0))),
                lt(var('s3k_dead'), text(2)),
            ),
        ):
            point_in_direction(text(90) * var('s3k speed lines dir'))
            set_effect('GHOST', text(100) - text(50) * var('s3k speed lines'))
            set_('boost effect angle', floor(var('stage_ticks') / text(2)) % text(12) + text(1))
            set_('s3k speed line stamp', item('s3k_speed_line_first', var('boost effect angle')))
            with repeat(
                item('s3k_speed_line_first', var('boost effect angle') + text(1)) - var('s3k speed line stamp'),
            ):
                call(
                    'stamp boost costume %s at %s %s',
                    item('s3k_speed_line_costume', var('s3k speed line stamp')),
                    var('s3k speed lines dir') * item('s3k_speed_line_x', var('s3k speed line stamp')),
                    var('s3k speed lines dir') * item('s3k_speed_line_y', var('s3k speed line stamp')),
                )
                change('s3k speed line stamp', text(1))
        with if_(
            and_(
                and_(
                    not_(eq(var('opt_detail'), 1)),
                    and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2))),
                ),
                eq(var('obj_player_pose'), ''),
            ),
        ):
            set_('boost effect angle', eq(var('grounded'), 1) * var('surface_angle'))
            set_effect('GHOST', text(0))
            point_in_direction(text(90) - var('boost effect angle') + lt(var('facing'), text(0)) * text(180))
            call('stamp boost ring age %s step %s base %s', var('s3k_boost_fx_age'), text(5), text(11))
            call('stamp boost ring age %s step %s base %s', var('s3k_boost_fx_age') - text(3), text(7), text(18))
            call('stamp boost ring age %s step %s base %s', var('s3k_boost_fx_age') - text(6), text(9), text(25))


@actor.when_received(
    'boost_render',
    at=(1220, 0),
    note=Note(
        'Front pass: rush boost flame, 90-deg alternating jump highlight, and skid dust.',
        at=(1220, -100),
        size=(320, 110),
        minimized=True,
    ),
)
def on_boost_render():
    with if_(and_(eq(var('mode_active'), 1), and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2))))):
        set_('boost effect angle', eq(var('grounded'), 1) * var('surface_angle'))
        with if_(
            and_(
                or_(eq(var('boost_active'), 1), gt(var('air_boost_ticks'), text(0))),
                eq(var('obj_player_pose'), ''),
            ),
        ):
            point_in_direction(text(90) - var('boost effect angle'))
            set_effect('GHOST', text(30))
            call(
                'stamp boost costume %s at %s %s',
                text(4) + text(3) * lt(var('facing'), text(0)) + floor(var('stage_ticks') / text(3)) % text(3),
                var('sonic_body_x') - var('camera_x') + var('facing') * text(4) * cos(var('boost effect angle')),
                var('sonic_body_y') - var('camera_y') + var('facing') * text(4) * sin(var('boost effect angle')),
            )
        with else_():
            with if_(
                and_(
                    and_(and_(eq(var('grounded'), 0), eq(var('air_dash_ticks'), 0)), eq(var('obj_player_pose'), '')),
                    or_(eq(var('player_pose'), 'jump'), eq(var('player_pose'), 'homing')),
                ),
            ):
                point_in_direction(text(90) + text(90) * (floor(var('stage_ticks') / text(3)) % text(2)))
                set_effect('GHOST', text(0))
                call(
                    'stamp boost costume %s at %s %s',
                    text(10),
                    var('sonic_body_x') - var('camera_x'),
                    var('sonic_body_y') - var('camera_y'),
                )
            with if_(eq(var('skid_active'), 1)):
                point_in_direction(text(90) - var('boost effect angle'))
                set_effect('GHOST', text(20))
                call(
                    'stamp boost costume %s at %s %s',
                    text(1) + floor(var('skid_ticks') / text(4)) % text(3),
                    var('player_x') - var('camera_x') + sin(var('surface_angle')) * text(11),
                    var('player_y') - var('camera_y') - cos(var('surface_angle')) * text(11),
                )


@actor.when_received('media fresh stage', at=(640, 500))
def on_media_fresh_stage():
    set_('s3k speed lines', 0)


@actor.when_received('trail_render', at=(640, 620))
def on_trail_render():
    call('boost effect behind warp')
