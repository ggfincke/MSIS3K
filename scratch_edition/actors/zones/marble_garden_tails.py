# scratch_edition/actors/zones/marble_garden_tails.py
# the marble garden tails sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, elif_, else_, eq, floor, go_to, gt, if_, item, lt, num, set_, stamp, sub, switch_costume, text,
    var,
)

actor = Sprite('Marble Garden Tails', layer=28, visible=False, size=212.5, rotation_style="don't rotate")
actor.variables = {
    'cached 1 5': 0,
    'cached 2 4': 0,
}
actor.lists = actor_data.lists('zones.marble_garden_tails')
actor.costumes = actor_data.costumes('zones.marble_garden_tails')


@actor.define('mgz tails render warp', at=(0, 272))
def mgz_tails_render_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('s3k_act'), 2)):
            with if_(gt(var('mgz_tails'), text(1))):
                set_('cached 1 5', floor(var('stage_ticks') / 5))
                set_('cached 2 4', var('cached 1 5') % 4 + 1)
                with if_(eq(var('mgz_tails'), 2)):
                    with if_(lt(var('flying Tails flip'), text(0))):
                        switch_costume(item('mgz_tails_rise_left', var('cached 2 4')))
                    with else_():
                        switch_costume(item('mgz_tails_rise_right', var('cached 2 4')))
                with elif_(eq(var('mgz_tails_carry'), 1)):
                    with if_(lt(var('flying Tails flip'), text(0))):
                        switch_costume(item('mgz_tails_fly_left', var('cached 1 5') % 11 + 1))
                    with else_():
                        switch_costume(item('mgz_tails_fly_right', var('cached 1 5') % 11 + 1))
                with elif_(lt(var('flying Tails flip'), text(0))):
                    switch_costume(item('mgz_tails_hover_left', var('cached 1 5') % 7 + 1))
                with else_():
                    switch_costume(item('mgz_tails_hover_right', var('cached 1 5') % 7 + 1))
                with if_(
                    and_(
                        and_(
                            and_(eq(var('mgz_tails_carry'), 1), eq(var('obj_boss_controlled'), 1)),
                            eq(var('obj_player_pose'), 'carried'),
                        ),
                        eq(var('s3k_char'), 0),
                    ),
                ):
                    with if_(eq(var('mgz_tails'), 2)):
                        go_to(
                            sub(
                                var('player_x') - var('camera_x'),
                                var('flying Tails flip') * item('mgz_rise_glove_x', var('cached 2 4')) * 1.0625,
                            ),
                            add(
                                var('player_y') - var('camera_y') - 11,
                                (25 - item('mgz_rise_glove_y', var('cached 2 4'))) * 1.0625,
                            ),
                        )
                    with else_():
                        go_to(
                            var('player_x') - var('camera_x') - var('flying Tails flip') * 6 * 1.0625,
                            var('player_y') - var('camera_y') - 11 + 41.96875,
                        )
                with else_():
                    go_to(var('flying Tails x') - var('camera_x'), var('flying Tails y') - var('camera_y'))
                stamp()


@actor.when_received('particles_render', at=(0, 0))
def on_particles_render():
    with if_(eq(var('campaign act index'), num(6))):
        call('mgz tails render warp')
