# scratch_edition/actors/audio/s3k_music.py
# the s3k music sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, broadcast, call, contains, elif_, else_, eq, gt, hide, if_, index_of, item, join, menu, not_, num, or_,
    play_sound_until_done, repeat_until, set_, set_volume, stop, stop_all_sounds, text, var,
)

actor = Sprite('S3K Music', layer=41, visible=False, volume=0)
actor.variables = {
    's3k_music_active': 0,
    's3k_music_name': 0,
    's3k_music_requested': 0,
    's3k_music_intro': 0,
    's3k_music_once': 0,
    's3k_music_boss': 0,
    's3k_music_drown': 0,
    'cached 1 6': 0,
}
actor.lists = actor_data.lists('audio.s3k_music')
actor.costumes = actor_data.costumes('audio.s3k_music')
actor.sounds = actor_data.sounds('audio.s3k_music')


@actor.define('s3k music watch', at=(0, 3020))
def s3k_music_watch():
    with if_(
        and_(
            contains('music zone numbers', var('campaign zone')),
            and_(
                and_(
                    and_(
                        eq(var('mode'), 'play'),
                        not_(
                            or_(
                                or_(
                                    or_(eq(var('obj_boss_started'), 1), eq(var('s3k_transition_state'), 2)),
                                    eq(var('s3k_music_once'), 1),
                                ),
                                eq(var('s3k_music_override'), 'fade'),
                            ),
                        ),
                    ),
                    eq(var('s3k_over'), 0),
                ),
                or_(eq(var('campaign zone'), 3), not_(eq(var('s3k_music_drown'), 1))),
            ),
        ),
    ):
        call('choose requested music')
        with if_(not_(and_(eq(var('s3k_music_active'), 1), eq(var('s3k_music_requested'), var('s3k_music_name'))))):
            call('set track and intro')
            set_('s3k_music_active', '1')
            broadcast('s3k_music_switch')


@actor.when_received('media initialize', at=(0, 3030))
def on_media_initialize():
    hide()
    set_('s3k_music_active', 0)
    with if_(gt(index_of('music zone numbers', var('campaign zone')), 0)):
        set_('s3k_music_name', item('act one music', index_of('music zone numbers', var('campaign zone'))))
        set_('s3k_music_intro', '')
        set_('s3k_music_once', 0)
        set_('s3k_music_boss', 0)
        with if_(not_(eq(var('campaign zone'), 3))):
            set_('s3k_music_drown', 0)
    set_volume(0)


@actor.when_received('music_start', at=(0, 3480))
def on_music_start():
    stop('other scripts in sprite')
    with if_(contains('music zone numbers', var('campaign zone'))):
        call('choose requested music')
        call('set track and intro')
        set_('s3k_music_once', 0)
        set_('s3k_music_boss', 0)
        with if_(not_(eq(var('campaign zone'), 3))):
            set_('s3k_music_drown', 0)
    set_('s3k_music_active', '1')
    set_volume(var('music_volume'))
    broadcast('s3k_music_worker')


@actor.when_received('boss_music_fade', at=(0, 5290))
def on_boss_music_fade():
    stop('other scripts in sprite')
    set_('s3k_music_active', 0)
    set_('s3k_music_once', 0)
    set_('s3k_music_boss', 0)
    with if_(contains('zones with drowning sound', var('campaign zone'))):
        set_('s3k_music_drown', 0)
    set_volume(0)


@actor.when_received('boss_music_start', at=(0, 5460))
def on_boss_music_start():
    stop('other scripts in sprite')
    with if_(eq(var('campaign zone'), num(1))):
        with if_(eq(var('s3k_act_shown'), 2)):
            set_('s3k_music_name', 'end-boss')
            set_('s3k_music_intro', 'end-boss-intro')
        with else_():
            set_('s3k_music_name', 'miniboss')
            set_('s3k_music_intro', 'miniboss-intro')
        set_('s3k_music_once', 0)
        set_('s3k_music_boss', '1')
        set_('s3k_music_drown', 0)
    with if_(contains('zones with shared boss music', var('campaign zone'))):
        call('select boss music track')
        set_('s3k_music_drown', 0)
    with if_(eq(var('campaign zone'), num(3))):
        call('select boss music track')
    with if_(eq(var('campaign zone'), num(5))):
        with if_(eq(var('s3k_act_shown'), 1)):
            set_('s3k_music_name', 'miniboss')
            set_('s3k_music_intro', 'miniboss-intro')
        with else_():
            set_('s3k_music_name', 'end-boss')
            set_('s3k_music_intro', 'end-boss-intro')
        set_('s3k_music_once', 0)
        set_('s3k_music_boss', '1')
        set_('s3k_music_drown', 0)
    set_('s3k_music_active', '1')
    set_volume(var('music_volume'))
    broadcast('s3k_music_worker')


@actor.when_received('s3k_music_worker', at=(0, 5980))
def on_s3k_music_worker():
    with if_(not_(eq(var('s3k_music_intro'), ''))):
        play_sound_until_done(var('s3k_music_intro'))
    with repeat_until(not_(eq(var('s3k_music_active'), 1))):
        play_sound_until_done(var('s3k_music_name'))


@actor.when_received('music_once', at=(0, 6090))
def on_music_once():
    stop('other scripts in sprite')
    set_('s3k_music_once', '1')
    with if_(contains('zones with drowning sound', var('campaign zone'))):
        set_('s3k_music_drown', 0)
    set_volume(var('music_volume'))
    play_sound_until_done(var('s3k_music_once_name'))
    set_('s3k_music_once', 0)
    with if_(and_(eq(var('s3k_over'), 0), not_(eq(var('s3k_transition_state'), 2)))):
        with if_(eq(var('s3k_music_boss'), 1)):
            broadcast('boss_music_start')
        with elif_(and_(eq(var('s3k_music_active'), 1), eq(var('obj_boss_started'), 1))):
            broadcast('music_start')
    set_('s3k_music_active', 0)


@actor.when_received('s3k_music_switch', at=(0, 6410))
def on_s3k_music_switch():
    stop('other scripts in sprite')
    set_('s3k_music_active', '1')
    set_volume(var('music_volume'))
    broadcast('s3k_music_worker')


@actor.when_received('audio_update', at=(0, 6460))
def on_audio_update():
    call('s3k music watch')
    with if_(eq(var('mode'), 'play')):
        set_volume(var('music_volume'))
    with else_():
        set_volume(0)


@actor.when_received('audio_stop', at=(0, 6520))
def on_audio_stop():
    stop('other scripts in sprite')
    set_('s3k_music_override', '')
    set_('s3k_music_active', 0)
    set_('s3k_music_once', 0)
    set_('s3k_music_boss', 0)
    with if_(contains('zones with drowning sound', var('campaign zone'))):
        set_('s3k_music_drown', 0)
    stop_all_sounds()
    set_volume(0)


@actor.when_received('music_drowning', at=(0, 6700))
def on_music_drowning():
    with if_(contains('zones with drowning sound', var('campaign zone'))):
        stop('other scripts in sprite')
        set_('s3k_music_drown', '1')
        set_('s3k_music_once', 0)
        set_volume(var('music_volume'))
        play_sound_until_done(menu('drowning'))


@actor.when_received('music_air_restore', at=(0, 6870))
def on_music_air_restore():
    with if_(contains('zones with drowning sound', var('campaign zone'))):
        with if_(eq(var('s3k_music_drown'), 1)):
            set_('s3k_music_drown', 0)
            with if_(eq(var('s3k_music_boss'), 1)):
                broadcast('boss_music_start')
            with else_():
                broadcast('music_start')


@actor.when_received('sfx_one_up', at=(0, 7050))
def on_sfx_one_up():
    with if_(eq(var('mode'), 'play')):
        set_volume(var('music_volume'))
        play_sound_until_done(menu('1-up'))


@actor.define('choose requested music', at=(3400, 3000))
def choose_requested_music():
    with if_(eq(var('s3k_music_override'), '')):
        with if_(gt(var('obj_invincibility_ticks'), text(0))):
            set_('s3k_music_requested', 'invincibility')
        with elif_(
            or_(
                and_(or_(eq(var('campaign zone'), 1), eq(var('campaign zone'), 5)), eq(var('s3k_act_shown'), 1)),
                and_(not_(or_(eq(var('campaign zone'), 1), eq(var('campaign zone'), 5))), eq(var('s3k_act'), 1)),
            ),
        ):
            set_('s3k_music_requested', item('act one music', index_of('music zone numbers', var('campaign zone'))))
        with else_():
            set_('s3k_music_requested', item('act two music', index_of('music zone numbers', var('campaign zone'))))
    with else_():
        set_('s3k_music_requested', var('s3k_music_override'))


@actor.define('set track and intro', at=(3400, 4800))
def set_track_and_intro():
    set_('s3k_music_name', var('s3k_music_requested'))
    set_('s3k_music_intro', '')
    set_('cached 1 6', join(join(index_of('music zone numbers', var('campaign zone')), '/'), var('s3k_music_name')))
    with if_(contains('zone and track with intro', var('cached 1 6'))):
        set_(
            's3k_music_intro',
            item('matching intro sound', index_of('zone and track with intro', var('cached 1 6'))),
        )


@actor.define('select boss music track', at=(5700, 80))
def select_boss_music_track():
    set_('s3k_music_name', 'miniboss')
    set_('s3k_music_intro', 'miniboss-intro')
    with if_(eq(var('s3k_act'), 2)):
        set_('s3k_music_name', 'end-boss')
        set_('s3k_music_intro', 'end-boss-intro')
    set_('s3k_music_once', 0)
    set_('s3k_music_boss', '1')
