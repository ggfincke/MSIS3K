# scratch_edition/actors/zones/lbz_site_launch_platform.py
# the lbz site launch platform sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, change_y, eq, go_to, gt, if_, item, note, num, stamp, switch_costume, var,
)

actor = Sprite('LBZ site launch platform', layer=55, visible=False, size=200, rotation_style="don't rotate")
actor.costumes = actor_data.costumes('zones.lbz_site_launch_platform')

PLATFORM_X, PLATFORM_Y = actor_data.baked_list('zones.lbz_site_launch_platform', 'platform position')


@actor.when_received('terrain_high_render', at=(32, 24))
def on_terrain_high_render():
    with if_(and_(eq(var('campaign act index'), num(12)), eq(var('lbz_egg_swapped'), num(1)))):
        note('The stand stays with the player. The hull lifts off and leaves.', at=(650, 164), size=(360, 130))
        with if_(eq(var('lbzf platform scene'), num(1))):
            go_to(PLATFORM_X - var('camera_x'), PLATFORM_Y - var('camera_y'))
            switch_costume(num('1'))
            stamp()
            with if_(gt(item('scene registers', 407), -98304)):
                change_y(
                    add(
                        item('scene registers', 364),
                        eq(var('lbz2_bg_mode'), num(20)) * (item('scene registers', 407) / -512 - 57),
                    ),
                )
                switch_costume(num('2'))
                stamp()
