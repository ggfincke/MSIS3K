# scratch_edition/actors/zones/icecap_avalanche_and_cave_gate.py
# the icecap avalanche and cave gate sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, change, elif_, else_, eq, floor, go_to, gt, hide, if_, item, lt, not_, num, repeat, set_, show,
    stamp, switch_costume, var,
)

actor = Sprite('IceCap avalanche and cave gate', layer=48, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'snow left': 0,
    'snow top': 0,
    'snow row': 0,
    'snow column': 0,
    'snow image': 0,
    'snow layer': 0,
    'cached 1 7': 0,
}
actor.lists = {
    'snow low': actor_data.baked_list('zones.icecap_avalanche_and_cave_gate', 'snow low'),
    'snow high': actor_data.baked_list('zones.icecap_avalanche_and_cave_gate', 'snow high'),
}
actor.costumes = actor_data.costumes('zones.icecap_avalanche_and_cave_gate')

# the avalanche plane's left & top in the level
AVALANCHE_LEFT, AVALANCHE_TOP = actor_data.baked_list('zones.icecap_avalanche_and_cave_gate', 'avalanche plane origin')
# the cave gate's x, then its four segments' y from the bottom up
GATE_X, *GATE_Y = actor_data.baked_list('zones.icecap_avalanche_and_cave_gate', 'cave gate position')


@actor.define('stamp avalanche chunk', at=(0, 430))
def stamp_avalanche_chunk():
    set_('cached 1 7', var('snow row') % 4 * 28 + var('snow column') + 1)
    with if_(eq(var('snow layer'), num(0))):
        with if_(lt(var('snow row'), 0)):
            set_('snow image', num(12))
        with elif_(and_(not_(lt(var('snow column'), 0)), lt(var('snow column'), 28))):
            set_('snow image', item('snow low', var('cached 1 7')))
        with else_():
            set_('snow image', num(4))
    with elif_(and_(not_(lt(var('snow column'), 0)), lt(var('snow column'), 28))):
        set_('snow image', item('snow high', var('cached 1 7')))
    with else_():
        set_('snow image', num(0))
    with if_(gt(var('snow image'), 0)):
        switch_costume(num('15'))
        go_to(var('snow column') * 256 - (var('snow left') + 112), var('snow top') - var('snow row') * 256 + 52)
        switch_costume(var('snow image'))
        stamp()


@actor.define('stamp IceCap avalanche plane', at=(0, 640))
def stamp_icecap_avalanche_plane():
    set_('snow left', var('camera_x') - AVALANCHE_LEFT)
    set_('snow top', 0 - var('camera_y') - AVALANCHE_TOP + var('icz_entry_snow_offset'))
    set_('snow row', floor(var('snow top') / 256))
    show()
    with repeat(3):
        set_('snow column', floor(var('snow left') / 256))
        with repeat(3):
            call('stamp avalanche chunk')
            change('snow column', 1)
        change('snow row', 1)
    hide()


@actor.when_received('background_render', at=(0, 650))
def on_background_render():
    with if_(and_(eq(var('icz route avalanche'), num(1)), not_(eq(var('opt_detail'), num(1))))):
        set_('snow layer', num(0))
        call('stamp IceCap avalanche plane')


@actor.when_received('zone_mid_render', at=(0, 730))
def on_zone_mid_render():
    with if_(and_(eq(var('icz route avalanche'), num(1)), not_(eq(var('opt_detail'), num(1))))):
        set_('snow layer', num('1'))
        call('stamp IceCap avalanche plane')


@actor.when_received('objects_render', at=(0, 1080))
def on_objects_render():
    with if_(
        and_(
            eq(var('campaign act index'), num(9)),
            and_(
                eq(var('icz route gate opened'), num(0)),
                and_(lt(var('camera_x'), 14968), gt(var('camera_x'), 14408)),
            ),
        ),
    ):
        show()
        switch_costume(num('15'))
        go_to(GATE_X - var('camera_x'), GATE_Y[0] - var('camera_y'))
        switch_costume(num('14'))
        stamp()
        switch_costume(num('15'))
        go_to(GATE_X - var('camera_x'), GATE_Y[1] - var('camera_y'))
        switch_costume(num('14'))
        stamp()
        switch_costume(num('15'))
        go_to(GATE_X - var('camera_x'), GATE_Y[2] - var('camera_y'))
        switch_costume(num('14'))
        stamp()
        switch_costume(num('15'))
        go_to(GATE_X - var('camera_x'), GATE_Y[3] - var('camera_y'))
        switch_costume(num('13'))
        stamp()
        hide()
