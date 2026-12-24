# scratch_edition/actors/zones/carnival_night_story.py
# the carnival night story sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    call, change, go_to, gt, hide, if_, item, length, lt, Note, num, point_in_direction, repeat, set_, stamp,
    switch_costume, var,
)

actor = Sprite('Carnival Night story', layer=66, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'story draw i': 0,
    'story draw c': 0,
}
actor.costumes = actor_data.costumes('zones.carnival_night_story')


@actor.define(
    'draw CNZ2 story',
    at=(100, 80),
    note=Note(
        'CNZ2 story stamper (200% for bitmapResolution=2): 1=hydro-fence, 2..3=dry bulb, 4..5=wet bulb, 6..9=gray '
        'button, 10..27=CutsceneKnux.',
        at=(660, 80),
        size=(300, 84),
        minimized=True,
    ),
)
def draw_cnz2_story():
    set_('story draw i', num('1'))
    with repeat(length('cnz_story_draw') / 4):
        set_('story draw c', item('cnz_story_draw', var('story draw i')))
        with if_(lt(var('story draw c'), 4)):
            change('story draw c', 26 * gt(var('cnz_light_fx'), 0) + 28 * lt(var('cnz_light_fx'), 0))
        switch_costume('1')
        go_to(item('cnz_story_draw', var('story draw i') + 1), item('cnz_story_draw', var('story draw i') + 2))
        point_in_direction(item('cnz_story_draw', var('story draw i') + 3))
        switch_costume(var('story draw c'))
        stamp()
        change('story draw i', 4)
    hide()


@actor.when_received('objects_render', at=(100, 2472))
def on_objects_render():
    call('draw CNZ2 story')
