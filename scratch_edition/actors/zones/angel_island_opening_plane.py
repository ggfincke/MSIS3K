# scratch_edition/actors/zones/angel_island_opening_plane.py
# the angel island opening plane sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, change, eq, floor, go_to, gt, if_, item, lt, menu, Note, note, or_, repeat, repeat_until, set_,
    stamp, switch_costume, text, var,
)

actor = Sprite('Angel Island opening plane', layer=56, visible=False, size=200)
actor.variables = {
    'opening plane source': 0,
    'opening book': 0,
    'opening row': 0,
    'opening end': 0,
    'opening top': 0,
    'opening bottom': 0,
    'opening scroll': 0,
    'opening column': 0,
    'opening slot': 0,
    'opening x': 0,
    'opening y': 0,
    'opening first': 0,
    'opening width': 0,
}
actor.lists = actor_data.lists('zones.angel_island_opening_plane')
actor.costumes = actor_data.costumes('zones.angel_island_opening_plane')


@actor.define(
    'draw opening parallax band',
    at=(640, 40),
    note=Note(
        'Each panel is a centered 512px strip; opening panel stores the 1-based costume index directly with no '
        'atlas shift or color-cycle pass.',
        at=(1140, -60),
        size=(360, 90),
    ),
)
def draw_opening_parallax_band():
    set_(
        'opening scroll',
        floor(
            add(
                var('opening plane source') * item('opening rate', var('opening row')),
                item('opening offset', var('opening row')),
            ),
        ),
    )
    with if_(gt(var('opening scroll'), var('opening plane source'))):
        set_('opening scroll', var('opening plane source'))
    set_('opening column', floor((var('opening scroll') - 80) / 512))
    set_('opening x', var('opening column') * 512 - var('opening scroll') + 96)
    set_('opening y', floor(0 - var('camera_y')) - (var('opening top') + var('opening bottom')) / 2)
    with repeat(2):
        set_('opening slot', var('opening column'))
        with if_(lt(var('opening slot'), text(0))):
            set_('opening slot', 0)
        set_('opening slot', var('opening slot') - var('opening first'))
        with if_(
            and_(
                and_(gt(var('opening slot'), text(-1)), lt(var('opening slot'), var('opening width'))),
                lt(var('opening x'), text(496)),
            ),
        ):
            note(
                'Switch to 2048x2048 hydro-fence before go-to so off-stage x positions (|x|>240) are not clamped '
                'by Scratch fencing.',
                at=(1860, 924),
                size=(360, 90),
            )
            switch_costume(menu('hydro-fence'))
            go_to(var('opening x'), var('opening y'))
            switch_costume(item('opening panel', item('opening grid', var('opening row')) + var('opening slot')))
            stamp()
        change('opening column', 1)
        change('opening x', 512)


@actor.define(
    'draw source opening plane',
    at=(40, 1580),
    note=Note(
        actor_data.baked_text('zones.angel_island_opening_plane', 'opening plane note'),
        at=(640, 1580),
        size=(460, 150),
    ),
)
def draw_source_opening_plane():
    set_('opening plane source', var('camera_x') - 160)
    with if_(lt(var('aiz_fg1'), text(0))):
        set_('opening plane source', var('aiz_fg1'))
    set_('opening plane source', floor(var('opening plane source') / 2))
    set_('opening book', '1')
    with if_(gt(var('opening plane source'), text(1407))):
        set_('opening book', 2)
    with if_(gt(var('opening plane source'), text(1551))):
        set_('opening book', 3)
    with if_(gt(var('aiz_world_state'), text(2))):
        set_('opening book', 4)
    set_('opening row', item('opening first row', var('opening book')))
    set_('opening end', item('opening end row', var('opening book')))
    set_('opening first', item('opening left column', var('opening book')))
    set_('opening width', item('opening book width', var('opening book')))
    with repeat_until(gt(var('opening row'), var('opening end'))):
        set_('opening top', item('opening row top', var('opening row')))
        set_('opening bottom', item('opening row bottom', var('opening row')))
        with if_(eq(var('opening top'), 0)):
            set_('opening top', floor((0 - var('camera_y') - 180) / 128) * 128)
            with if_(lt(var('opening top'), text(0))):
                set_('opening top', 0)
            set_('opening bottom', var('opening top') + 128)
        with repeat_until(
            or_(
                gt(var('opening bottom'), item('opening row bottom', var('opening row'))),
                gt(var('opening top'), 0 - var('camera_y') + 180),
            ),
        ):
            with if_(gt(var('opening bottom'), 0 - var('camera_y') - 180)):
                call('draw opening parallax band')
            set_('opening top', var('opening bottom'))
            change('opening bottom', 128)
        change('opening row', 1)


@actor.when_received('background_render', at=(40, 40))
def on_background_render():
    with if_(
        and_(
            and_(
                and_(and_(eq(var('campaign act index'), 1), eq(var('BG cue act'), 1)), eq(var('BG cue scene'), -1)),
                eq(var('aiz_intro_bg'), 1),
            ),
            eq(var('opt_detail'), 0),
        ),
    ):
        call('draw source opening plane')
