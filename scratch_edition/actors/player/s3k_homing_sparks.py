# scratch_edition/actors/player/s3k_homing_sparks.py
# the s3k homing sparks sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, change, eq, floor, go_to, if_, item, lt, not_, Note, repeat, replace, set_, set_effect, stamp,
    sub, switch_costume, text, var,
)

actor = Sprite('S3K Homing Sparks', layer=26, visible=False, rotation_style="don't rotate")
actor.variables = {
    's3k_spark_slot': 0,
    's3k_spark_tick': 0,
    's3k_spark_cur_age': 0,
}
actor.lists = actor_data.lists('player.s3k_homing_sparks')
actor.costumes = actor_data.costumes('player.s3k_homing_sparks')


@actor.define('s3k homing sparks reset warp', at=(560, 0))
def s3k_homing_sparks_reset_warp():
    set_('s3k_spark_slot', 1)
    with repeat(text(12)):
        replace('s3k_spark_age', var('s3k_spark_slot'), 12)
        change('s3k_spark_slot', text(1))
    set_('s3k_spark_tick', -1)


@actor.define(
    's3k homing sparks render warp',
    at=(0, 0),
    note=Note(
        'Uses 1-based s3k_spark_slot (removing 21 slot+1 additions), caches s3k_spark_cur_age once per slot, and '
        'switches costume directly via floor(age/3)+1.',
        at=(400, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def s3k_homing_sparks_render_warp():
    with if_(and_(eq(var('mode'), 'play'), not_(eq(var('s3k_spark_tick'), var('stage_ticks'))))):
        set_('s3k_spark_tick', var('stage_ticks'))
        set_('s3k_spark_slot', 1)
        with repeat(text(12)):
            set_('s3k_spark_cur_age', item('s3k_spark_age', var('s3k_spark_slot')))
            with if_(lt(var('s3k_spark_cur_age'), text(12))):
                replace('s3k_spark_age', var('s3k_spark_slot'), var('s3k_spark_cur_age') + text(2))
            change('s3k_spark_slot', text(1))
        with if_(eq(var('homing_active'), 1)):
            set_('s3k_spark_slot', var('stage_ticks') % text(12) + text(1))
            replace(
                's3k_spark_x',
                var('s3k_spark_slot'),
                var('sonic_body_x') + item('s3k_spark_jitter_x', var('s3k_spark_slot')),
            )
            replace(
                's3k_spark_y',
                var('s3k_spark_slot'),
                var('sonic_body_y') + item('s3k_spark_jitter_y', var('s3k_spark_slot')),
            )
            replace(
                's3k_spark_vx',
                var('s3k_spark_slot'),
                item('s3k_spark_drift_x', var('s3k_spark_slot')) - var('vx') * text(0.03),
            )
            replace(
                's3k_spark_vy',
                var('s3k_spark_slot'),
                item('s3k_spark_drift_y', var('s3k_spark_slot')) - var('vy') * text(0.03),
            )
            replace('s3k_spark_age', var('s3k_spark_slot'), 0)
    with if_(and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1)))):
        set_('s3k_spark_slot', 1)
        with repeat(text(12)):
            set_('s3k_spark_cur_age', item('s3k_spark_age', var('s3k_spark_slot')))
            with if_(lt(var('s3k_spark_cur_age'), text(12))):
                switch_costume(0)
                go_to(
                    sub(
                        add(
                            item('s3k_spark_x', var('s3k_spark_slot')),
                            item('s3k_spark_vx', var('s3k_spark_slot')) * var('s3k_spark_cur_age'),
                        ),
                        var('camera_x'),
                    ),
                    sub(
                        sub(
                            add(
                                item('s3k_spark_y', var('s3k_spark_slot')),
                                item('s3k_spark_vy', var('s3k_spark_slot')) * var('s3k_spark_cur_age'),
                            ),
                            text(0.03) * (var('s3k_spark_cur_age') * var('s3k_spark_cur_age')),
                        ),
                        var('camera_y'),
                    ),
                )
                switch_costume(floor(var('s3k_spark_cur_age') / text(3)) + text(1))
                set_effect('GHOST', var('s3k_spark_cur_age') * text(8.333333333333334))
                stamp()
            change('s3k_spark_slot', text(1))


@actor.when_received('media fresh stage', at=(560, 220))
def on_media_fresh_stage():
    call('s3k homing sparks reset warp')


@actor.when_received('sparks_render', at=(560, 340))
def on_sparks_render():
    call('s3k homing sparks render warp')
