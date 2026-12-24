# scratch_edition/actors/zones/marble_garden_boss_fx.py
# the marble garden boss fx sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    angle, call, costume_number, else_, eq, go_to, gt, if_, integer, item, next_costume, num, point_in_direction,
    repeat, set_rotation_style, set_size, stamp, sub, switch_costume, text, var, whole,
)

actor = Sprite('Marble Garden Boss FX', layer=29, visible=False, size=200, rotation_style="don't rotate")
actor.lists = {
    'mgz_zoom_sizes': actor_data.baked_list('zones.marble_garden_boss_fx', 'mgz_zoom_sizes'),
}
actor.costumes = actor_data.costumes('zones.marble_garden_boss_fx')

# the collapse's first column x, the x the other nine count from & the level depth the fall heights add to
FIRST_COLUMN_X, COLUMNS_X, COLUMN_BASE = actor_data.baked_list('zones.marble_garden_boss_fx', 'collapse column position')


@actor.define('mgz boss fx back warp', at=(0, 816))
def mgz_boss_fx_back_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('s3k_act'), 2)):
            with if_(eq(var('mgz_zoom'), 1)):
                switch_costume('h2-mgz-end-boss-scaled')
                set_rotation_style('all around')
                point_in_direction(angle(90))
                set_size(2 * item('mgz_zoom_sizes', var('mgz_zoom_scale') + 1))
                go_to(
                    var('mgz_zoom_x') - 256 / (var('mgz_zoom_scale') + 4) - var('camera_x'),
                    var('mgz_zoom_y') + 256 / (var('mgz_zoom_scale') + 4) - var('camera_y'),
                )
                stamp()
                set_size(200)


@actor.define('mgz boss fx columns warp', at=(0, 1784))
def mgz_boss_fx_columns_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('s3k_act'), 2)):
            with if_(eq(var('mgz_collapse'), 2)):
                set_rotation_style('all around')
                point_in_direction(angle(90))
                switch_costume('h2-collapse-column-0')
                go_to(
                    FIRST_COLUMN_X - var('camera_x'),
                    0 - (COLUMN_BASE + item('visible Marble Garden collapse heights', integer(1))) - var('camera_y'),
                )
                stamp()
                with repeat(whole(9)):
                    next_costume()
                    go_to(
                        COLUMNS_X + (costume_number() - 2) * 32 - var('camera_x'),
                        sub(
                            0 - (COLUMN_BASE + item('visible Marble Garden collapse heights', costume_number())),
                            var('camera_y'),
                        ),
                    )
                    stamp()


@actor.define('mgz boss fx capsule warp', at=(0, 4448))
def mgz_boss_fx_capsule_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('s3k_act'), 2)):
            with if_(gt(var('mgz_capsule'), text(0))):
                set_rotation_style('all around')
                point_in_direction(angle(-90))
                with if_(eq(var('mgz_capsule_frame'), 1)):
                    switch_costume('h2-egg-capsule-1')
                with else_():
                    switch_costume('h2-egg-capsule-0')
                go_to(var('mgz_capsule_x') - var('camera_x'), var('mgz_capsule_y') - var('camera_y'))
                stamp()
                switch_costume('h2-egg-capsule-5')
                go_to(var('mgz_capsule_x') - var('camera_x'), var('mgz_button_y') - var('camera_y'))
                stamp()
                set_rotation_style('all around')
                point_in_direction(angle(90))


@actor.when_received('zone_back_render', at=(0, 0))
def on_zone_back_render():
    with if_(eq(var('campaign act index'), num(6))):
        call('mgz boss fx back warp')


@actor.when_received('zone_mid_render', at=(0, 272))
def on_zone_mid_render():
    with if_(eq(var('campaign act index'), num(6))):
        call('mgz boss fx columns warp')


@actor.when_received('zone_front_render', at=(0, 544))
def on_zone_front_render():
    with if_(eq(var('campaign act index'), num(6))):
        call('mgz boss fx capsule warp')
