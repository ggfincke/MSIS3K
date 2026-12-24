# scratch_edition/actors/audio/s3k_boost_loop.py
# the s3k boost loop sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, broadcast, else_, eq, hide, if_, menu, not_, play_sound_until_done, repeat_until, set_, set_volume, stop,
    var,
)

actor = Sprite('S3K Boost Loop', layer=43, visible=False, volume=0)
actor.variables = {
    's3k_boost_loop_on': 0,
}
actor.costumes = actor_data.costumes('audio.s3k_boost_loop')
actor.sounds = actor_data.sounds('audio.s3k_boost_loop')


@actor.when_received('media initialize', at=(0, 10))
def on_media_initialize():
    hide()
    set_('s3k_boost_loop_on', 0)
    set_volume(0)


@actor.when_received('audio_update', at=(0, 50))
def on_audio_update():
    with if_(and_(eq(var('mode'), 'play'), eq(var('boost_active'), 1))):
        with if_(not_(eq(var('s3k_boost_loop_on'), 1))):
            set_('s3k_boost_loop_on', '1')
            broadcast('s3k_boost_loop_worker')
        set_volume(var('sfx_volume'))
    with else_():
        stop('other scripts in sprite')
        set_('s3k_boost_loop_on', 0)
        set_volume(0)


@actor.when_received('s3k_boost_loop_worker', at=(0, 180))
def on_s3k_boost_loop_worker():
    with repeat_until(not_(eq(var('s3k_boost_loop_on'), 1))):
        play_sound_until_done(menu('unleashed-boost-loop'))


@actor.when_received('audio_stop', at=(2300, 80))
def on_audio_stop():
    stop('other scripts in sprite')
    set_('s3k_boost_loop_on', 0)
    set_volume(0)
