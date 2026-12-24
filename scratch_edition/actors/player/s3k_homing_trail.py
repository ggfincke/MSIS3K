# scratch_edition/actors/player/s3k_homing_trail.py
# the s3k homing trail sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, atan, ceiling, change, elif_, else_, eq, go_to, gt, if_, lt, mul, not_, Note, or_,
    point_in_direction, set_, set_effect, sqrt, stamp, sub, switch_costume, text, var,
)

actor = Sprite('S3K Homing Trail', layer=24, visible=False, size=200)
actor.variables = {
    's3k trail art': 0,
    's3k trail length': 0,
    's3k trail x': 0,
    's3k trail y': 0,
    's3k trail fade': 0,
    's3k trail scale': 0,
    's3k trail max index': 0,
    's3k trail ghost base': 0,
    's3k trail index': 0,
}
actor.costumes = actor_data.costumes('player.s3k_homing_trail')


@actor.when_received('media fresh stage', at=(600, 0))
def on_media_fresh_stage():
    set_('s3k_homing_fx_tick', -1)
    set_('s3k_homing_fx_homing', 0)
    set_('s3k_homing_fx_dashing', 0)
    set_('s3k_homing_fx_hit_age', 99)


@actor.when_received(
    'trail_render',
    at=(0, 0),
    note=Note(
        'Pruned 6 unreachable costumes (trail 5-8, dash 3-4), replaced media lookup lists with base offset 0/4, '
        'collapsed atan sign branches, and gated render setup on active trail/dash/hit fade.',
        at=(0, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def on_trail_render():  # noqa: PLR0915
    with if_(and_(eq(var('mode'), 'play'), not_(eq(var('s3k_homing_fx_tick'), var('stage_ticks'))))):
        set_('s3k_homing_fx_tick', var('stage_ticks'))
        with if_(lt(var('s3k_homing_fx_hit_age'), text(99))):
            change('s3k_homing_fx_hit_age', text(2))
        with if_(eq(var('homing_active'), 1)):
            with if_(not_(eq(var('s3k_homing_fx_homing'), 1))):
                set_('s3k_homing_fx_homing', 1)
                set_('s3k_homing_fx_launch_x', var('sonic_body_x'))
                set_('s3k_homing_fx_launch_y', var('sonic_body_y'))
            set_('s3k_homing_fx_target_x', var('target_x'))
            set_('s3k_homing_fx_target_y', var('target_y'))
            set_('s3k_homing_fx_dir', text(90) + text(180) * lt(var('vx'), text(0)) - atan(var('vy') / var('vx')))
        with else_():
            with if_(eq(var('s3k_homing_fx_homing'), 1)):
                set_('s3k_homing_fx_homing', 0)
                set_('s3k trail x', var('player_x') - var('s3k_homing_fx_target_x'))
                set_('s3k trail y', var('player_y') - var('s3k_homing_fx_target_y'))
                with if_(
                    lt(
                        var('s3k trail x') * var('s3k trail x') + var('s3k trail y') * var('s3k trail y'),
                        text(1600),
                    ),
                ):
                    set_('s3k_homing_fx_hit_age', 0)
            with if_(or_(gt(var('air_dash_ticks'), text(0)), gt(var('dash_recovery_ticks'), text(0)))):
                with if_(not_(eq(var('s3k_homing_fx_dashing'), 1))):
                    set_('s3k_homing_fx_dashing', 1)
                    set_('s3k_homing_fx_launch_x', var('sonic_body_x'))
                    set_('s3k_homing_fx_launch_y', var('sonic_body_y'))
                set_('s3k trail x', var('sonic_body_x') - var('s3k_homing_fx_launch_x'))
                set_('s3k trail y', var('sonic_body_y') - var('s3k_homing_fx_launch_y'))
                with if_(not_(and_(eq(var('s3k trail x'), 0), eq(var('s3k trail y'), 0)))):
                    set_(
                        's3k_homing_fx_dir',
                        sub(
                            text(90) + text(180) * lt(var('s3k trail x'), text(0)),
                            atan(var('s3k trail y') / var('s3k trail x')),
                        ),
                    )
            with else_():
                set_('s3k_homing_fx_dashing', 0)
    with if_(
        and_(
            and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1))),
            or_(
                or_(eq(var('s3k_homing_fx_homing'), 1), eq(var('s3k_homing_fx_dashing'), 1)),
                lt(var('s3k_homing_fx_hit_age'), text(8)),
            ),
        ),
    ):
        set_('s3k trail fade', 0)
        set_('s3k trail art', 0)
        set_('s3k trail scale', 32)
        set_('s3k trail max index', 4)
        set_('s3k trail ghost base', 0)
        with if_(eq(var('s3k_homing_fx_homing'), 1)):
            set_('s3k trail x', var('sonic_body_x'))
            set_('s3k trail y', var('sonic_body_y'))
        with elif_(eq(var('s3k_homing_fx_dashing'), 1)):
            set_('s3k trail x', var('sonic_body_x'))
            set_('s3k trail y', var('sonic_body_y'))
            set_('s3k trail art', 4)
            set_('s3k trail scale', 22.4)
            set_('s3k trail max index', 2)
            set_('s3k trail ghost base', 20)
            with if_(eq(var('air_dash_ticks'), 0)):
                set_('s3k trail fade', (text(8) - var('dash_recovery_ticks')) / text(8))
        with else_():
            set_('s3k trail x', var('s3k_homing_fx_target_x'))
            set_('s3k trail y', var('s3k_homing_fx_target_y'))
            set_('s3k trail fade', var('s3k_homing_fx_hit_age') / text(8))
        set_(
            's3k trail length',
            mul(
                sqrt(
                    add(
                        mul(
                            var('s3k trail x') - var('s3k_homing_fx_launch_x'),
                            var('s3k trail x') - var('s3k_homing_fx_launch_x'),
                        ),
                        mul(
                            var('s3k trail y') - var('s3k_homing_fx_launch_y'),
                            var('s3k trail y') - var('s3k_homing_fx_launch_y'),
                        ),
                    ),
                ),
                text(1) - var('s3k trail fade'),
            ),
        )
        with if_(gt(var('s3k trail length'), text(4))):
            set_('s3k trail index', ceiling(var('s3k trail length') / var('s3k trail scale')))
            with if_(gt(var('s3k trail index'), var('s3k trail max index'))):
                set_('s3k trail index', var('s3k trail max index'))
            point_in_direction(var('s3k_homing_fx_dir'))
            set_effect(
                'GHOST',
                var('s3k trail ghost base') + var('s3k trail fade') * (text(100) - var('s3k trail ghost base')),
            )
            switch_costume(0)
            go_to(var('s3k trail x') - var('camera_x'), var('s3k trail y') - var('camera_y'))
            switch_costume(var('s3k trail art') + var('s3k trail index'))
            stamp()
