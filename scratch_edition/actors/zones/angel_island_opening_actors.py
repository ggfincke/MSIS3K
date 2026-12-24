# scratch_edition/actors/zones/angel_island_opening_actors.py
# the angel island opening actors sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, call, change, else_, eq, go_to, gt, hide, if_, item, loose, lt, mul, Note, num,
    point_in_direction, repeat, round_, set_, set_size, show, stamp, sub, switch_costume, var,
)

actor = Sprite('Angel Island opening actors', layer=4, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'opening draw cursor': 0,
    'opening draw row': 0,
    'opening draw index': 0,
    'opening draw x': 0,
    'opening draw y': 0,
    'opening draw costume': 0,
}
actor.lists = actor_data.lists('zones.angel_island_opening_actors')
actor.costumes = actor_data.costumes('zones.angel_island_opening_actors')


@actor.define(
    'stamp one opening actor',
    at=(0, 370),
    note=Note(
        'Uses hydro-fence plus abs(x)<320, abs(y)<260 culling to prevent offscreen edge slivers, and unscales '
        'screen rows 1-7 from 360/224 to 1x (mapping raised -51 to -32).',
        at=(460, 370),
        size=(340, 130),
        minimized=True,
    ),
)
def stamp_one_opening_actor():
    set_(
        'opening draw index',
        item('opening starts', var('opening draw row')) + item('opening obj_frame', var('opening draw row')),
    )
    set_('opening draw costume', item('opening costumes', var('opening draw index')))
    with if_(gt(var('opening draw costume'), 0)):
        set_(
            'opening draw x',
            add(
                item('opening obj_x', var('opening draw row')),
                item('opening dx', var('opening draw index')) * item('opening obj_flip', var('opening draw row')),
            ),
        )
        set_(
            'opening draw y',
            item('opening obj_y', var('opening draw row')) - item('opening dy', var('opening draw index')),
        )
        with if_(gt(var('opening draw row'), 7)):
            change('opening draw x', 0 - var('camera_x'))
            change('opening draw y', 0 - var('camera_y'))
        with else_():
            set_(
                'opening draw y',
                sub(
                    round_(
                        add(
                            item('opening obj_y', var('opening draw row')) * '0.62222222',
                            item('opening y bias', var('opening draw row')),
                        ),
                    ),
                    item('opening dy', var('opening draw index')),
                ),
            )
        point_in_direction(
            mul(
                90,
                mul(
                    item('opening obj_flip', var('opening draw row')),
                    item('opening directions', var('opening draw index')),
                ),
            ),
        )
        with if_(and_(lt(abs_(var('opening draw x')), 320), lt(abs_(var('opening draw y')), 260))):
            switch_costume(loose(num('45')))
            go_to(var('opening draw x'), var('opening draw y'))
            switch_costume(var('opening draw costume'))
            stamp()


@actor.define('draw original opening rows', at=(0, 540))
def draw_original_opening_rows():
    set_size(200)
    show()
    set_('opening draw cursor', num('1'))
    with repeat(16):
        set_('opening draw row', item('opening paint order', var('opening draw cursor')))
        with if_(
            and_(
                gt(item('opening obj_active', var('opening draw row')), 0),
                gt(item('opening obj_visible', var('opening draw row')), 0),
            ),
        ):
            call('stamp one opening actor')
        change('opening draw cursor', 1)
    hide()


@actor.when_received('objects_render', at=(0, 550))
def on_objects_render():
    with if_(eq(var('campaign act index'), num(1))):
        call('draw original opening rows')
