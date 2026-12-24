# scratch_edition/actors/ui/campaign_menu.py
# the campaign menu sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, elif_, else_, eq, floor, go_to_layer, hide, if_, item, not_, Note, num, or_, repeat_until, set_,
    show, switch_costume, var,
)

actor = Sprite('Campaign Menu', layer=65, visible=False, size=200)
actor.variables = {
    'menu scanning': 0,
    'title sprint ticks': 9,
}
actor.lists = actor_data.lists('ui.campaign_menu')
actor.costumes = actor_data.costumes('ui.campaign_menu')


@actor.define(
    'render campaign menu',
    at=(100, 80),
    note=Note(
        'Draws title (1..3) or 6-zone selector (4..15 Q TITLE, 16..27 Q RESUME) at front unless an optical archive '
        'sheet is scanning.',
        at=(660, 80),
        size=(320, 92),
        minimized=True,
    ),
)
def render_campaign_menu():
    with if_(
        and_(
            eq(var('menu scanning'), num(0)),
            or_(
                eq(var('campaign phase'), 'title'),
                or_(eq(var('campaign phase'), 'select'), eq(var('campaign phase'), 'code')),
            ),
        ),
    ):
        with if_(eq(var('campaign phase'), 'title')):
            switch_costume(
                var('title_row') + item('title costume offsets', floor(var('title sprint ticks') / 3) + 1),
            )
        with elif_(eq(var('campaign phase'), 'select')):
            with if_(eq(var('mode'), 'title')):
                switch_costume(3 + var('campaign menu pick'))
            with else_():
                switch_costume(15 + var('campaign menu pick'))
        show()
        go_to_layer('front')
    with else_():
        hide()


@actor.when_flag(at=(100, 2336))
def when_flag_clicked():
    set_('menu scanning', num(0))
    set_('title sprint ticks', num(9))
    hide()


@actor.when_received(
    'refresh campaign menu',
    at=(100, 2960),
    note=Note(
        'Only the title runs this loop. Two ticks per redraw, three ticks per pose. The row picks one of three '
        'cards for that pose.',
        at=(440, 2960),
        size=(320, 88),
        minimized=True,
    ),
)
def on_refresh_campaign_menu():
    call('render campaign menu')
    with repeat_until(not_(eq(var('campaign phase'), 'title'))):
        set_('title sprint ticks', (var('title sprint ticks') + 2) % 24)
        call('render campaign menu')


@actor.when_received('show level data page', at=(100, 4236))
def on_show_level_data_page():
    set_('menu scanning', num('1'))
    hide()


@actor.when_received('hide level data page', at=(100, 4860))
def on_hide_level_data_page():
    set_('menu scanning', num(0))
    call('render campaign menu')


@actor.when_received('stage_load', at=(100, 5484))
def on_stage_load():
    set_('menu scanning', num(0))
    hide()
