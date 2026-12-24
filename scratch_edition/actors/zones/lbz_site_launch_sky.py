# scratch_edition/actors/zones/lbz_site_launch_sky.py
# the lbz site launch sky sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, call, change, eq, floor, go_to, gt, if_, item, lt, mod, mul, Note, num, repeat, set_, stamp,
    sub, switch_costume, var,
)

actor = Sprite('LBZ site launch sky', layer=54, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'sky horizon': 0,
    'sky row': 0,
    'sky y': 0,
}
actor.lists = actor_data.lists('zones.lbz_site_launch_sky')
actor.costumes = actor_data.costumes('zones.lbz_site_launch_sky')


@actor.when_received('background_render', at=(32, 24))
def on_background_render():
    with if_(and_(eq(var('campaign act index'), num(12)), eq(var('lbz_egg_swapped'), num(1)))):
        call('scroll the Death Egg sky')


@actor.define(
    'scroll the Death Egg sky',
    at=(2432, 80),
    note=Note(
        'The sky sinks as the ship climbs and rises as the platform falls. Cloud rows repeat every 256 pixels.',
        at=(2992, 80),
        size=(360, 130),
    ),
)
def scroll_the_death_egg_sky():
    set_('sky horizon', var('camera_y'))
    with if_(gt(var('lbz2_bg_mode'), 12)):
        set_('sky horizon', num('675.2593'))
    set_(
        'sky horizon',
        floor(
            mul(
                sub(
                    sub('36.7407', var('sky horizon')),
                    (item('scene registers', 366) + item('scene registers', 367)) / 65536,
                ),
                '0.421875',
            ),
        ),
    )
    with if_(lt(var('sky horizon'), 220)):
        set_('sky horizon', var('sky horizon') % 256)
    set_('sky row', num('1'))
    with repeat(35):
        set_('sky y', var('sky horizon') - item('sky top', var('sky row')))
        with if_(lt(abs_(var('sky y') - 56), 236)):
            switch_costume(num('1'))
            go_to(
                sub(
                    item('sky left', var('sky row')),
                    mod(
                        floor(
                            add(
                                item('sky speed', var('sky row')) * (var('camera_x') - 160),
                                item('sky drift', var('sky row')) * var('stage_ticks'),
                            ),
                        ),
                        512,
                    ),
                ),
                var('sky y') + item('sky above', var('sky row')),
            )
            switch_costume(item('sky sheet', var('sky row')))
            stamp()
        change('sky row', 1)
