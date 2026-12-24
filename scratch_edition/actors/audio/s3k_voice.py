# scratch_edition/actors/audio/s3k_voice.py
# the s3k voice sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, arg, broadcast, call, change, else_, eq, gt, hide, if_, index_of, item, lt, not_, Note, num, or_,
    play_sound, play_sound_until_done, set_, set_volume, stop, text, var,
)

actor = Sprite('S3K Voice', layer=44, visible=False, volume=0)
actor.variables = {
    's3k_voice_cooldown': 0,
    's3k_voice_jumps': 0,
    's3k_voice_boosts': 0,
    's3k_voice_cheers': 0,
    's3k_voice_hurts': 0,
    's3k_voice_defeats': 0,
    's3k_voice_streak': 0,
    's3k_voice_streak_tick': 0,
    's3k_voice_boss': 0,
    's3k_voice_lock': 0,
    's3k_voice_started': 0,
}
actor.lists = actor_data.lists('audio.s3k_voice')
actor.costumes = actor_data.costumes('audio.s3k_voice')
actor.sounds = actor_data.sounds('audio.s3k_voice')


@actor.when_received('media initialize', at=(0, 10))
def on_media_initialize():
    hide()
    set_volume(0)
    set_('s3k_voice_jumps', num(0))
    set_('s3k_voice_boosts', num(0))
    set_('s3k_voice_cheers', num(0))
    set_('s3k_voice_hurts', num(0))
    set_('s3k_voice_started', num(1))
    call('reset voice')


@actor.when_received('media fresh stage', at=(0, 150))
def on_media_fresh_stage():
    stop('other scripts in sprite')
    call('reset voice')
    set_('s3k_voice_started', or_(gt(var('stage_ticks'), 9), not_(eq(var('s3k_transition_state'), num(0)))))


@actor.when_received('audio_update', at=(0, 280))
def on_audio_update():
    with if_(eq(var('mode'), 'play')):
        with if_(gt(var('s3k_voice_cooldown'), 0)):
            change('s3k_voice_cooldown', -2)
        with if_(and_(not_(eq(var('s3k_voice_started'), num(1))), gt(var('stage_ticks'), text(6)))):
            set_('s3k_voice_started', num(1))
            set_('s3k_voice_cooldown', num(90))
            broadcast('s3k_voice_opening')
        with if_(gt(var('obj_enemy_defeats'), var('s3k_voice_defeats'))):
            with if_(gt(var('stage_ticks') - var('s3k_voice_streak_tick'), 120)):
                set_('s3k_voice_streak', num(0))
            set_('s3k_voice_streak_tick', var('stage_ticks'))
            with if_(lt(var('s3k_voice_streak'), 3)):
                change('s3k_voice_streak', var('obj_enemy_defeats') - var('s3k_voice_defeats'))
                with if_(gt(var('s3k_voice_streak'), 2)):
                    call('say %s for %s', 20, 60)
            with if_(eq(var('s3k_voice_cooldown'), num(0))):
                call('say %s for %s', var('s3k_voice_cheers') % 3 + 6, 20)
                change('s3k_voice_cheers', 1)
        with if_(and_(eq(var('obj_boss_defeated'), num(1)), not_(eq(var('s3k_voice_boss'), num(1))))):
            call('say %s for %s', 15, 40)
        with if_(eq(var('campaign zone'), num(2))):
            with if_(and_(eq(var('s3k_voice_lock'), num(2)), eq(var('s3k_transition_lock'), num(0)))):
                call('say %s for %s', 3, 40)
    set_('s3k_voice_defeats', var('obj_enemy_defeats'))
    set_('s3k_voice_boss', var('obj_boss_defeated'))
    set_('s3k_voice_lock', var('s3k_transition_lock'))
    with if_(eq(var('mode'), 'play')):
        set_volume(var('voice_volume'))
    with else_():
        set_volume(0)


@actor.when_received('s3k_voice_opening', at=(0, 1060))
def on_s3k_voice_opening():
    with if_(eq(var('opt_voice'), num(1))):
        play_sound_until_done(1)
        play_sound(2)


@actor.when_received('sfx_jump', at=(0, 1130))
def on_sfx_jump():
    with if_(eq(var('mode'), 'play')):
        change('s3k_voice_jumps', 1)
        with if_(and_(eq(var('s3k_voice_jumps') % 2, num(1)), eq(var('s3k_voice_cooldown'), num(0)))):
            call('say %s for %s', (var('s3k_voice_jumps') % 4 + 7) / 2, 20)


@actor.when_received('sfx_boost', at=(0, 1330))
def on_sfx_boost():
    with if_(and_(eq(var('mode'), 'play'), eq(var('s3k_voice_cooldown'), num(0)))):
        call('say %s for %s', var('s3k_voice_boosts') % 2 + 9, 20)
        change('s3k_voice_boosts', 1)


@actor.when_received('s3k_watch_ring_loss', at=(0, 1480))
def on_s3k_watch_ring_loss():
    call('play hurt response')


@actor.when_received('s3k_watch_hit', at=(0, 1610))
def on_s3k_watch_hit():
    call('play hurt response')


@actor.when_received('s3k_watch_death', at=(0, 1740))
def on_s3k_watch_death():
    call('say %s for %s', 14, 60)


@actor.when_received('s3k_watch_drown', at=(0, 1820))
def on_s3k_watch_drown():
    call('say %s for %s', 14, 60)


@actor.when_received('sfx_register', at=(0, 2000))
def on_sfx_register():
    call(
        'say %s for %s',
        item('ranked result voices', 1 + index_of('voice result ranks', var('s3k_results_rank'))),
        60,
    )


@actor.when_received('media play voice', at=(1400, 20))
def on_media_play_voice():
    play_sound(var('media voice key'))


@actor.define('play hurt response', at=(1400, 1480))
def play_hurt_response():
    with if_(eq(var('mode'), 'play')):
        call('say %s for %s', var('s3k_voice_hurts') % 3 + 11, 30)
        change('s3k_voice_hurts', 1)


@actor.define(
    'say %s for %s',
    'line',
    'cooldown',
    at=(1400, 600),
    note=Note(
        'Shared voice helper: guards play mode & opt_voice, plays 1-based voice sound index, and sets cooldown.',
        at=(1820, 600),
        size=(260, 96),
        minimized=True,
    ),
)
def say_for_script():
    with if_(eq(var('mode'), 'play')):
        with if_(eq(var('opt_voice'), num(1))):
            play_sound(arg('line'))
        set_('s3k_voice_cooldown', arg('cooldown'))


@actor.define('reset voice', at=(360, 300))
def reset_voice():
    set_('s3k_voice_streak', num(0))
    set_('s3k_voice_streak_tick', num(-999))
    set_('s3k_voice_defeats', var('obj_enemy_defeats'))
    set_('s3k_voice_boss', var('obj_boss_defeated'))
    set_('s3k_voice_lock', var('s3k_transition_lock'))
    set_('s3k_voice_cooldown', num(0))
