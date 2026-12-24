# scratch_edition/actors/zones/lbz_breakables_stamper.py
# the lbz breakables stamper sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    arg, call, change, eq, floor, go_to, if_, item, length, menu, Note, num, point_in_direction, repeat, set_,
    stamp, switch_costume, var,
)

actor = Sprite('LBZ breakables stamper', layer=67, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'lbz stamp i': 0,
    'lbz stamp code': 0,
}
actor.costumes = actor_data.costumes('zones.lbz_breakables_stamper')


@actor.define(
    'stamp LBZ breakables %s',
    'layer',
    at=(100, 80),
    note=Note(
        '200% scale matches bitmapResolution=2 at 1 source px per screen px. Fence before move avoids stage '
        'clipping.',
        at=(660, 80),
        size=(320, 76),
        minimized=True,
    ),
)
def stamp_lbz_breakables():
    set_('lbz stamp i', num('1'))
    with repeat(length('lbz breakables stamp code')):
        set_('lbz stamp code', item('lbz breakables stamp code', var('lbz stamp i')))
        with if_(eq(floor(var('lbz stamp code') / 100), arg('layer'))):
            point_in_direction(item('lbz breakables stamp dir', var('lbz stamp i')))
            switch_costume(menu('fence'))
            go_to(
                item('lbz breakables stamp x', var('lbz stamp i')),
                item('lbz breakables stamp y', var('lbz stamp i')),
            )
            switch_costume(var('lbz stamp code') % 100)
            stamp()
        change('lbz stamp i', 1)


@actor.when_received('zone_mid_render', at=(100, 2132))
def on_zone_mid_render():
    with if_(eq(var('campaign act index'), num(12))):
        call('stamp LBZ breakables %s', 0)


@actor.when_received('objects_render', at=(100, 2824))
def on_objects_render():
    with if_(eq(var('campaign zone'), num(6))):
        call('stamp LBZ breakables %s', '1')


@actor.when_received('zone_front_render', at=(100, 3516))
def on_zone_front_render():
    with if_(eq(var('campaign zone'), num(6))):
        call('stamp LBZ breakables %s', 2)
