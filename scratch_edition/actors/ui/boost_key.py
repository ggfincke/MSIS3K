# scratch_edition/actors/ui/boost_key.py
# the boost key sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import and_, else_, eq, go_to, gt, hide, if_, not_, num, show, switch_costume, var

actor = Sprite('Boost key', layer=9, visible=False, x=-220, y=-142, rotation_style="don't rotate")
actor.costumes = actor_data.costumes('ui.boost_key')


@actor.when_received('media front HUD', at=(64, 64))
def on_media_front_hud():
    with if_(
        and_(
            and_(eq(var('mode_active'), num(1)), gt(var('s3k_level_started'), 0)),
            and_(
                and_(and_(eq(var('mode'), 'play'), eq(var('campaign phase'), 'play')), eq(var('s3k_over'), num(0))),
                not_(eq(var('s3k_transition_state'), num(2))),
            ),
        ),
    ):
        switch_costume(var('opt_keys'))
        go_to(-220, -142)
        show()
    with else_():
        hide()


@actor.when_received('stage_load', at=(64, 1051))
def on_stage_load():
    hide()


@actor.when_received('presentation_init', at=(64, 829))
def on_presentation_init():
    hide()
