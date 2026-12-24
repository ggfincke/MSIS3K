# scratch_edition/actors/ui/boostgauge.py
# the boostgauge sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, else_, eq, floor, go_to, gt, hide, if_, not_, num, set_, show, switch_costume, text, var,
)

actor = Sprite('boostgauge', layer=7, visible=False, rotation_style="don't rotate")
actor.variables = {
    'boost gauge frame': 0,
}
actor.costumes = actor_data.costumes('ui.boostgauge')


@actor.define('boost gauge render warp', at=(64, 288))
def boost_gauge_render_warp():
    with if_(gt(var('campaign zone'), 0)):
        with if_(
            and_(
                and_(eq(var('mode_active'), 1), gt(var('s3k_level_started'), text(0))),
                and_(
                    and_(
                        and_(eq(var('mode'), 'play'), eq(var('campaign phase'), 'play')),
                        eq(var('s3k_over'), num(0)),
                    ),
                    not_(eq(var('s3k_transition_state'), num(2))),
                ),
            ),
        ):
            set_('boost gauge frame', floor(var('boost') * text(131) / text(100)) % 132)
            switch_costume(1 + floor(var('boost gauge frame') / 2))
            go_to(-168, -337 + var('boost gauge frame') % 2 * 368)
            show()
        with else_():
            hide()


@actor.when_received('media front HUD', at=(64, 64))
def on_media_front_hud():
    call('boost gauge render warp')


@actor.when_received('stage_load', at=(64, 1106))
def on_stage_load():
    hide()
