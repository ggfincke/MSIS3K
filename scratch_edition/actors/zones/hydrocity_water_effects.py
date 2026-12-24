# scratch_edition/actors/zones/hydrocity_water_effects.py
# the hydrocity water effects sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, angle, call, costume_number, elif_, eq, floor, go_to, gt, if_, join, point_in_direction, set_,
    set_rotation_style, stamp, switch_costume, text, var,
)

actor = Sprite('Hydrocity Water Effects', layer=21, visible=False, size=200, rotation_style="don't rotate")
actor.costumes = actor_data.costumes('zones.hydrocity_water_effects')


@actor.define('s3k water effects render warp', at=(0, 272))
def s3k_water_effects_render_warp():
    with if_(and_(eq(var('mode_active'), 1), gt(var('water_splash_ticks'), text(0)))):
        switch_costume(join('water-splash-', floor((12 - var('water_splash_ticks')) / 3) % 4))
        point_in_direction(angle(90))
        set_('s3k_fence_costume', costume_number())
        switch_costume(0)
        go_to(var('water_splash_x') - var('camera_x'), var('water_splash_y') - var('camera_y'))
        switch_costume(var('s3k_fence_costume'))
        stamp()
    with elif_(and_(eq(var('mode_active'), 1), eq(var('s3k_water_running'), 1))):
        switch_costume(join('water-splash-2-', floor(var('stage_ticks') / 2) % 5))
        set_rotation_style('left-right')
        point_in_direction(90 * var('facing'))
        set_('s3k_fence_costume', costume_number())
        switch_costume(0)
        go_to(var('player_x') - var('camera_x'), var('s3k_water_visual_y') - var('camera_y'))
        switch_costume(var('s3k_fence_costume'))
        stamp()


@actor.when_received('water_render', at=(0, 0))
def on_water_render():
    call('s3k water effects render warp')
