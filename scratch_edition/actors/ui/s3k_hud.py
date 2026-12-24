# scratch_edition/actors/ui/s3k_hud.py
# the s3k hud sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, arg, broadcast, broadcast_and_wait, call, change, else_, eq, floor, go_to, gt, if_, item, lt, menu, not_,
    Note, num, repeat_until, set_, stamp, switch_costume, var,
)

actor = Sprite('S3K HUD', layer=8, visible=False, rotation_style="don't rotate")
actor.variables = {
    'hud label': 0,
    'hud remaining': 0,
    'hud x': 0,
    'hud count': 0,
    'hud layout': 0,
}
actor.costumes = actor_data.costumes('ui.s3k_hud')


@actor.when_received('stage_load', at=(2669, 2429))
def on_stage_load():
    broadcast_and_wait('audio_stop')
    with if_(eq(var('campaign entry count'), num(0))):
        broadcast_and_wait('media initialize')
    broadcast_and_wait('media presentation init')
    broadcast_and_wait('media fresh stage')


@actor.when_received('campaign music', at=(64, 64))
def on_campaign_music():
    broadcast('music_start')


@actor.when_received('media front HUD', at=(64, 286))
def on_media_front_hud():
    call('draw s3k hud')


@actor.define(
    'draw s3k hud',
    at=(64, 510),
    note=Note(
        'Stamps S3K SCORE/TIME/RINGS top-left and lives badge bottom-right without clones.',
        at=(322, 510),
        size=(300, 96),
        minimized=True,
    ),
)
def draw_s3k_hud():
    with if_(eq(var('campaign phase'), 'play')):
        with if_(gt(var('s3k_over'), 0)):
            call('draw s3k over overlay')
        with else_():
            with if_(and_(eq(var('mode_active'), num(1)), gt(var('s3k_level_started'), 0))):
                set_('hud label', num(21))
                with if_(eq(floor(var('stage_ticks') / 8) % 2, num(0))):
                    with if_(eq(var('rings'), num(0))):
                        change('hud label', 1)
                    with if_(gt(var('s3k_timer_ticks'), 32399)):
                        change('hud label', 2)
                switch_costume(var('hud label'))
                go_to(-226, 170)
                stamp()
                call(
                    'stamp hud number %s right %s y %s min digits %s base %s',
                    item('scene registers', 61),
                    -126,
                    170,
                    '1',
                    '1',
                )
                call(
                    'stamp hud number %s right %s y %s min digits %s base %s',
                    floor(var('s3k_timer_ticks') / 60) % 60,
                    -126,
                    154,
                    2,
                    '1',
                )
                call(
                    'stamp hud number %s right %s y %s min digits %s base %s',
                    floor(var('s3k_timer_ticks') / 3600),
                    -150,
                    154,
                    '1',
                    '1',
                )
                call('stamp hud number %s right %s y %s min digits %s base %s', var('rings'), -126, 138, '1', '1')
                switch_costume(menu('hud-lives-badge'))
                go_to(180, -152)
                stamp()
                call('stamp hud number %s right %s y %s min digits %s base %s', var('lives'), 228, -160, '1', 11)
            with if_(
                and_(
                    and_(eq(var('s3k_transition_state'), num(2)), gt(var('s3k_transition_lock'), 0)),
                    eq(var('s3k_dead'), num(0)),
                ),
            ):
                call('draw s3k results overlay')


@actor.define('draw s3k results overlay', at=(2669, 1117))
def draw_s3k_results_overlay():
    with if_(eq(var('s3k_act_shown'), num(2))):
        switch_costume(menu('hud-results-2'))
    with else_():
        switch_costume(menu('hud-results-1'))
    go_to(0, 0)
    stamp()
    call('stamp hud number %s right %s y %s min digits %s base %s', var('s3k_results_time'), 108, 78, '1', '1')
    call('stamp hud number %s right %s y %s min digits %s base %s', var('s3k_results_ring'), 108, 52, '1', '1')
    call('stamp hud number %s right %s y %s min digits %s base %s', var('s3k_results_total'), 108, 26, '1', '1')
    with if_(and_(gt(var('s3k_results_rank'), 0), lt(var('s3k_results_rank'), 5))):
        switch_costume(menu('hud-rank-plate'))
        go_to(0, 0)
        stamp()
        switch_costume(28 + floor(var('s3k_results_rank')))
        go_to(36, -18)
        stamp()


@actor.define(
    'draw s3k over overlay',
    at=(2669, 64),
    note=Note(
        'TIME OVER retries the act (slots 35-37); GAME OVER returns to the campaign selector (slots 38-40).',
        at=(2989, 64),
        size=(300, 96),
        minimized=True,
    ),
)
def draw_s3k_over_overlay():
    set_('hud layout', floor(var('opt_keys')))
    with if_(lt(var('hud layout'), 1)):
        set_('hud layout', num('1'))
    with if_(gt(var('hud layout'), 3)):
        set_('hud layout', num(3))
    with if_(eq(var('s3k_over'), num(2))):
        switch_costume(menu('hud-over-time'))
        go_to(0, 0)
        stamp()
        switch_costume(34 + var('hud layout'))
    with else_():
        switch_costume(menu('hud-over-game'))
        go_to(0, 0)
        stamp()
        switch_costume(37 + var('hud layout'))
    go_to(0, 0)
    stamp()


@actor.define(
    'stamp hud number %s right %s y %s min digits %s base %s',
    'value',
    'right',
    'y',
    'min digits',
    'base',
    defaults=('0', '0', '0', '1', '1'),
    at=(1593, 1270),
)
def stamp_hud_number_right_y_min_digits_base():
    set_('hud remaining', floor(arg('value')))
    with if_(lt(var('hud remaining'), 0)):
        set_('hud remaining', num(0))
    set_('hud x', arg('right') - 8)
    set_('hud count', num(0))
    with repeat_until(and_(eq(var('hud remaining'), num(0)), not_(lt(var('hud count'), arg('min digits'))))):
        switch_costume(arg('base') + var('hud remaining') % 10)
        go_to(var('hud x'), arg('y'))
        stamp()
        set_('hud remaining', floor(var('hud remaining') / 10))
        change('hud x', -8)
        change('hud count', 1)
