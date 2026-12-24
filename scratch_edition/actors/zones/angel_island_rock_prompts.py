# scratch_edition/actors/zones/angel_island_rock_prompts.py
# the angel island rock prompts sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import and_, else_, eq, gt, hide, if_, note, show, switch_costume, var

actor = Sprite('Angel Island rock prompts', layer=63, visible=False, y=-112, rotation_style="don't rotate")
actor.costumes = actor_data.costumes('zones.angel_island_rock_prompts')


@actor.when_received('media front HUD', at=(2300, 80))
def on_media_front_hud():
    note('Hide rock prompt outside play phase (paused/menus).', at=(3100, 152), size=(320, 84), minimized=True)
    with if_(and_(eq(var('campaign phase'), 'play'), gt(var('island rock prompt'), 0))):
        switch_costume(var('island rock prompt'))
        show()
    with else_():
        hide()


@actor.when_received('stage_load', at=(2300, 908))
def on_stage_load():
    hide()


@actor.when_received('presentation_init', at=(2300, 1416))
def on_presentation_init():
    hide()
