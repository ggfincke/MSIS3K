# scratch_edition/actors/zones/hydrocity_moving_wall.py
# the hydrocity moving wall sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, call, eq, go_to, gt, hide, if_, loose, lt, num, set_, show, stamp, switch_costume, var,
)

actor = Sprite('Hydrocity moving wall', layer=50, visible=False, rotation_style="don't rotate")
actor.variables = {
    'cached 1 9': 0,
}
actor.costumes = actor_data.costumes('zones.hydrocity_moving_wall')

# the resting wall's x, then its top & bottom panels' y
WALL_X, TOP_Y, BOTTOM_Y = actor_data.baked_list('zones.hydrocity_moving_wall', 'wall panel position')


@actor.define('stamp both Hydrocity wall panels', at=(0, 430))
def stamp_both_hydrocity_wall_panels():
    set_('cached 1 9', WALL_X - var('s3k_wall_offset') - var('camera_x'))
    with if_(
        and_(
            and_(eq(var('campaign act index'), num(4)), eq(var('s3k_wall_mode'), num(1))),
            lt(abs_(var('cached 1 9')), 496),
        ),
    ):
        show()
        with if_(lt(abs_(TOP_Y - var('camera_y')), 308)):
            switch_costume(loose(num('0')))
            go_to(var('cached 1 9'), TOP_Y - var('camera_y'))
            switch_costume(1 + gt(var('s3k_water_visual_y'), '-1536.001'))
            stamp()
        with if_(lt(abs_(BOTTOM_Y - var('camera_y')), 308)):
            switch_costume(loose(num('0')))
            go_to(var('cached 1 9'), BOTTOM_Y - var('camera_y'))
            switch_costume(3 + gt(var('s3k_water_visual_y'), '-1792.001'))
            stamp()
        hide()


@actor.when_received('zone_mid_render', at=(0, 440))
def on_zone_mid_render():
    call('stamp both Hydrocity wall panels')
