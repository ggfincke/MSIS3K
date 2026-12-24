# scratch_edition/actors/player/s3k_player_particles.py
# the s3k player particles sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, change, cos, costume_number, else_, eq, floor, go_to, gt, if_, item, lt, mod, not_, num,
    repeat, replace, set_, sin, stamp, switch_costume, text, var, whole,
)

actor = Sprite('S3K Player Particles', layer=14, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'particle slot': 1,
    'cached 1 3': 0,
}
actor.lists = actor_data.lists('player.s3k_player_particles')
actor.costumes = actor_data.costumes('player.s3k_player_particles')


@actor.when_received('particles_render', at=(0, 272))
def on_particles_render():
    call('s3k player particles render warp')


@actor.when_received('media fresh stage', at=(0, 0))
def on_media_fresh_stage():
    call('s3k player particles reset warp')


@actor.define('s3k player particles render warp', at=(0, 1744))
def s3k_player_particles_render_warp():
    set_('particle slot', num(1))
    with repeat(4):
        with if_(
            and_(eq(var('mode'), 'play'), not_(eq(item('particle tick', var('particle slot')), var('stage_ticks')))),
        ):
            replace('particle tick', var('particle slot'), var('stage_ticks'))
            with if_(not_(eq(item('particle deaths', var('particle slot')), var('deaths')))):
                replace('particle age', var('particle slot'), 20)
                replace('particle phase', var('particle slot'), 20)
            replace('particle deaths', var('particle slot'), var('deaths'))
            with if_(
                and_(
                    eq(var('s3k_shield_action'), 6),
                    not_(eq(item('particle previous action', var('particle slot')), 6)),
                ),
            ):
                replace('particle x', var('particle slot'), var('sonic_body_x'))
                replace('particle y', var('particle slot'), var('sonic_body_y'))
                replace('particle vy', var('particle slot'), item('launch speed', var('particle slot')))
                replace('particle age', var('particle slot'), 0)
            replace('particle previous action', var('particle slot'), var('s3k_shield_action'))
            replace('particle phase', var('particle slot'), item('particle age', var('particle slot')))
            with repeat(whole(2)):
                with if_(lt(item('particle age', var('particle slot')), text(20))):
                    replace(
                        'particle x',
                        var('particle slot'),
                        item('particle x', var('particle slot')) + item('side speed', var('particle slot')),
                    )
                    replace(
                        'particle y',
                        var('particle slot'),
                        item('particle y', var('particle slot')) + item('particle vy', var('particle slot')),
                    )
                    replace(
                        'particle vy',
                        var('particle slot'),
                        item('particle vy', var('particle slot')) - 0.09375,
                    )
                    replace('particle age', var('particle slot'), item('particle age', var('particle slot')) + 1)
        change('particle slot', 1)
    with if_(and_(not_(eq(var('opt_detail'), 1)), and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2))))):
        set_('particle slot', num(1))
        with repeat(4):
            with if_(eq(var('mode_active'), 1)):
                with if_(gt(var('obj_invincibility_ticks'), text(0))):
                    set_('s3k_fence_costume', costume_number())
                    switch_costume(0)
                    set_('cached 1 3', var('stage_ticks') * 9 + item('orbit angle', var('particle slot')))
                    go_to(
                        var('sonic_body_x') - var('camera_x') + 20 * sin(var('cached 1 3')),
                        var('sonic_body_y') - var('camera_y') + 16 * cos(var('cached 1 3')),
                    )
                    switch_costume(var('s3k_fence_costume'))
                    switch_costume(
                        item(
                            's3k_invincibility_right',
                            add(
                                mod(
                                    floor(
                                        (var('stage_ticks') + item('spark frame offset', var('particle slot'))) / 2,
                                    ),
                                    8,
                                ),
                                1,
                            ),
                        ),
                    )
                    stamp()
                with else_():
                    set_('cached 1 3', item('particle phase', var('particle slot')))
                    with if_(and_(lt(var('cached 1 3'), text(20)), lt(var('cached 1 3') % 3, text(2)))):
                        set_('s3k_fence_costume', costume_number())
                        switch_costume(0)
                        go_to(
                            item('particle x', var('particle slot')) - var('camera_x'),
                            item('particle y', var('particle slot')) - var('camera_y'),
                        )
                        switch_costume(var('s3k_fence_costume'))
                        switch_costume(item('s3k_lightning_spark_right', var('cached 1 3') % 3 + 1))
                        stamp()
            change('particle slot', 1)


@actor.define('s3k player particles reset warp', at=(0, 544))
def s3k_player_particles_reset_warp():
    set_('particle slot', num(1))
    with repeat(4):
        replace('particle age', var('particle slot'), 20)
        replace('particle phase', var('particle slot'), 20)
        replace('particle tick', var('particle slot'), -1)
        replace('particle previous action', var('particle slot'), 0)
        replace('particle deaths', var('particle slot'), var('deaths'))
        change('particle slot', 1)
