# scratch_edition/actors/ui/s3k_pause.py
# the s3k pause sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, broadcast, call, change, elif_, else_, eq, go_to, go_to_layer, gt, hide, if_, item, key_pressed, lt, not_,
    Note, num, repeat, replace, set_, show, switch_costume, var,
)

actor = Sprite('S3K Pause', layer=64, visible=False)
actor.variables = {
    'key i': 0,
    'key down': 0,
    'costume': 0,
}
actor.lists = actor_data.lists('ui.s3k_pause')
actor.costumes = actor_data.costumes('ui.s3k_pause')


@actor.define('toggle pause music', at=(100, 80))
def toggle_pause_music():
    with if_(gt(var('music_volume'), 0)):
        set_('opt_music_last', var('music_volume'))
        set_('music_volume', num(0))
    with else_():
        set_('music_volume', var('opt_music_last'))
    broadcast('pause switch')


@actor.define('poll pause keys', at=(100, 1044))
def poll_pause_keys():
    set_('key i', num(1))
    with repeat(9):
        set_('key down', key_pressed(item('keys', var('key i'))))
        replace(
            'edge',
            var('key i'),
            0 + and_(eq(var('key down'), num(1)), not_(eq(item('prev', var('key i')), num(1)))),
        )
        replace('prev', var('key i'), var('key down'))
        change('key i', 1)
    set_('enter_prev', item('prev', 1))


@actor.define('draw pause overlay', at=(100, 2756))
def draw_pause_overlay():
    with if_(eq(var('pause_screen'), num(1))):
        set_('costume', 10 + var('opt_keys'))
    with else_():
        set_('costume', var('pause_row') + 5 * lt(var('music_volume'), 1))
    switch_costume(var('costume'))
    go_to(0, 0)
    show()
    go_to_layer('front')


@actor.when_received('presentation_init', at=(100, 4196))
def on_presentation_init():
    hide()
    set_('pause_action', num(0))
    set_('enter_prev', num(0))


@actor.when_received('stage_load', at=(100, 4888))
def on_stage_load():
    hide()


@actor.when_received(
    'pause open',
    at=(100, 5444),
    note=Note(
        'Sample held keys when opening the menu so only a fresh press can select an action.',
        at=(660, 5444),
        size=(320, 84),
        minimized=True,
    ),
)
def on_pause_open():
    set_('pause_action', num(0))
    call('poll pause keys')
    call('draw pause overlay')


@actor.when_received('pause tick', at=(100, 6136))
def on_pause_tick():
    with if_(eq(var('campaign phase'), 'paused')):
        call('poll pause keys')
        with if_(lt(var('pause_action'), 1)):
            with if_(eq(var('pause_screen'), num(1))):
                with if_(gt(item('edge', 4) + item('edge', 5), 0)):
                    set_('opt_keys', (var('opt_keys') + item('edge', 4)) % 3 + 1)
                    set_('pause_action', num(-1))
                    broadcast('pause switch')
                with if_(gt(item('edge', 6) + item('edge', 7) + item('edge', 1) + item('edge', 9), 0)):
                    set_('pause_screen', num(0))
            with elif_(gt(item('edge', 1), 0)):
                set_('pause_action', num(1))
            with elif_(gt(item('edge', 8), 0)):
                set_('pause_action', num(2))
            with elif_(gt(item('edge', 9), 0)):
                set_('pause_screen', num(1))
            with elif_(gt(item('edge', 6) + item('edge', 7), 0)):
                with if_(lt(var('pause_row'), 3)):
                    set_('pause_action', var('pause_row'))
                with elif_(eq(var('pause_row'), num(3))):
                    set_('pause_screen', num(1))
                with elif_(eq(var('pause_row'), num(5))):
                    set_('pause_action', num(3))
                with else_():
                    call('toggle pause music')
            with else_():
                with if_(gt(item('edge', 2) + item('edge', 3), 0)):
                    set_('pause_row', (var('pause_row') + 3 * item('edge', 2)) % 5 + 1)
                with if_(and_(eq(var('pause_row'), num(4)), gt(item('edge', 4) + item('edge', 5), 0))):
                    call('toggle pause music')
        with if_(gt(var('pause_action'), 0)):
            hide()
        with else_():
            call('draw pause overlay')
    with else_():
        hide()
