# scratch_edition/actors/zones/hydrocity_water_surface.py
# the hydrocity water surface sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, change, eq, floor, go_to, gt, if_, item, lt, not_, repeat, set_, stamp, switch_costume, text, var,
    whole,
)

actor = Sprite('Hydrocity Water Surface', layer=20, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    's3k surface column': 0,
    's3k surface frame': 0,
}
actor.lists = actor_data.lists('zones.hydrocity_water_surface')
actor.costumes = actor_data.costumes('zones.hydrocity_water_surface')


@actor.define('s3k surface render warp', at=(0, 272))
def s3k_surface_render_warp():
    with if_(
        and_(
            and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1))),
            and_(
                gt(var('s3k_water_visual_y') - var('camera_y'), text(-196)),
                lt(var('s3k_water_visual_y') - var('camera_y'), text(196)),
            ),
        ),
    ):
        set_('s3k surface frame', item('s3k_surface_right', floor(var('stage_ticks') / 1) % 30 + 1))
        set_('s3k surface column', floor((var('camera_x') - 240) / 192))
        with repeat(whole(4)):
            switch_costume(0)
            go_to(
                (var('s3k surface column') + 0.5) * 192 - var('camera_x'),
                var('s3k_water_visual_y') - var('camera_y'),
            )
            switch_costume(var('s3k surface frame'))
            stamp()
            change('s3k surface column', 1)


@actor.when_received('water_surface_render', at=(0, 0))
def on_water_surface_render():
    call('s3k surface render warp')
