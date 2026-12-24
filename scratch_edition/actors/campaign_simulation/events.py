# scratch_edition/actors/campaign_simulation/events.py
# campaign simulation hat scripts, in archive order since that order sets thread start order

from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    broadcast, broadcast_and_wait, call, change, contains, create_clone, elif_, else_, eq, forever, gt, hide, if_,
    item, key_pressed, menu, not_, Note, note, num, or_, say, set_, show, text, var, wait_until,
)


@actor.when_key(
    'm',
    at=(24120, 8792),
    note=Note(
        'M opens the 6-zone selector in play, complete, or title; paused is excluded so M cannot interrupt pause.',
        at=(24460, 8792),
        size=(300, 80),
        minimized=True,
    ),
)
def on_key_m():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(contains('match campaign phase choices', var('campaign phase'))):
            call('open campaign selector')


@actor.when_key('right arrow', at=(25693, 8792))
def on_key_right_arrow():
    with if_(eq(var('campaign active clone'), num(1))):
        call('move the campaign menu by %s', text(0))


@actor.when_key('left arrow', at=(27572, 8792))
def on_key_left_arrow():
    with if_(eq(var('campaign active clone'), num(1))):
        call('move the campaign menu by %s', text(-2))


@actor.when_key('z', at=(64, 139362))
def on_key_z():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(eq(var('campaign phase'), 'select')):
            set_('campaign entry request', var('campaign menu pick'))
            say('')
            hide()
            set_('campaign phase', 'enter')
            broadcast('refresh campaign menu')
        with if_(eq(var('campaign phase'), 'title')):
            with if_(eq(var('title_row'), num(1))):
                set_('campaign entry request', num('1'))
                set_('campaign phase', 'enter')
                broadcast('refresh campaign menu')
            with elif_(eq(var('title_row'), num(2))):
                call('open campaign selector')
                wait_until(not_(key_pressed(menu('z'))))
            with else_():
                call('prompt campaign code')


@actor.when_key('q', at=(1459, 139362))
def on_key_q():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(eq(var('campaign phase'), 'select')):
            with if_(eq(var('mode'), 'pause')):
                set_('s3k_music_override', var('mix_saved_override'))
                set_('mode', 'play')
                set_('campaign phase', 'play')
                say('')
                hide()
                broadcast('refresh campaign menu')
            with if_(eq(var('mode'), 'clear')):
                set_('campaign phase', 'complete')
                say(item('scene registers', 79))
                show()
                broadcast('refresh campaign menu')
            with if_(eq(var('mode'), 'title')):
                set_('title_row', num('1'))
                set_('campaign phase', 'title')
                broadcast('refresh campaign menu')


@actor.when_key('c', at=(2730, 139362))
def on_key_c():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(or_(eq(var('campaign phase'), 'select'), eq(var('campaign phase'), 'title'))):
            call('prompt campaign code')


@actor.when_received('campaign foreground', at=(4627, 140762))
def on_campaign_foreground():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(eq(var('campaign zone'), num(1))):
            with if_(not_(eq(item('scene registers', 103), num(1)))):
                broadcast('stamp Island low front')
                broadcast('zone_mid_render')
                broadcast('terrain_high_render')
                broadcast('stamp Island high back')
        with elif_(not_(eq(item('scene registers', 103), num(1)))):
            broadcast('terrain_high_render')
            broadcast('stamp Island high back')
        broadcast('zone_front_render')
        broadcast('stamp Island high front')
        with if_(eq(var('campaign zone'), num(2))):
            broadcast('water_render')
        broadcast('hud_render')
        broadcast('campaign draw finished')


@actor.when_received('campaign draw finished', at=(5898, 139362))
def on_campaign_draw_finished():
    with if_(eq(var('campaign active clone'), num(1))):
        call('media finish HUD and audio')
        call('ICZ board post render')
        call('route restore Hydrocity camera')
        change('campaign frame', 1)


@actor.when_flag(at=(64, 64))
def when_flag_clicked():
    hide()
    set_('campaign phase', 'enter')
    set_('campaign entry count', num(0))
    set_('campaign frame', num(0))
    set_('campaign entry request', num(0))
    call('run shared campaign simulation steps')
    create_clone(menu('_myself_'))


@actor.when_cloned(at=(1357, 64))
def when_cloned():
    set_('campaign active clone', num('1'))
    broadcast_and_wait('game_init')
    broadcast_and_wait('presentation_init')
    note(
        'Enter title phase before shared archive opens so Z/M/arrows respond immediately during startup.',
        at=(1920, 278),
        size=(300, 76),
        minimized=True,
    )
    set_('mode', 'title')
    set_('title_row', num('1'))
    set_('campaign menu pick', num('1'))
    set_('campaign phase', 'title')
    broadcast('refresh campaign menu')
    call('open shared game archive')
    note(
        'Wait for title Start, Act Select, or Code entry after archive opens and before initial act load.',
        at=(1920, 564),
        size=(300, 76),
        minimized=True,
    )
    with if_(eq(var('campaign entry request'), num(0))):
        broadcast('refresh campaign menu')
        wait_until(gt(var('campaign entry request'), 0))
    set_('campaign act index', var('campaign entry request'))
    set_('campaign entry request', num(0))
    call('enter selected campaign act')
    with forever():
        call('campaign clock frame')


@actor.when_key('up arrow', at=(51800, 3572))
def on_key_up_arrow():
    call('step campaign menu %s %s', '1', 9)


@actor.when_key('down arrow', at=(51800, 4128))
def on_key_down_arrow():
    call('step campaign menu %s %s', 0, '1')
