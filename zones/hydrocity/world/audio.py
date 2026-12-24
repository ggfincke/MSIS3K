# zones/hydrocity/world/audio.py
# hydrocity's act tracks, boss music & act cues for engine/presentation/audio.py

from engine.world.air import wet_acts
from engine.presentation.audio import BOSS_MUSIC, create_audio
from engine.core.blocks import V, when
from zones.hydrocity.manifest import manifest

# modern sonic's own moves take day sonic's sonic unleashed sounds; the world, objects & sonic 3 abilities keep their rips
EFFECT_NAMES = {
    'sfx_ring': 'ring', 'sfx_hit': 'break', 'sfx_spring': 'spring', 'sfx_checkpoint': 'checkpoint',
    'sfx_jump': 'unleashed-jump', 'sfx_boost': 'unleashed-boost', 'sfx_homing': 'unleashed-homing', 'sfx_dash': 'dash',
    'sfx_brake': 'skid', 'sfx_splash': 'splash', 'sfx_projectile': 'projectile', 'sfx_fan_latch': 'fan-latch',
    'sfx_switch': 'switch', 'sfx_fan_large': 'fan-large', 'sfx_fan_small': 'fan-small', 'sfx_water_skid': 'water-skid',
    'sfx_fire_shield': 'fire-shield', 'sfx_bubble_shield': 'bubble-shield', 'sfx_lightning_shield': 'lightning-shield',
    'sfx_fire_attack': 'fire-attack', 'sfx_bubble_attack': 'bubble-attack', 'sfx_electric_attack': 'electric-attack',
    'sfx_big_ring': 'big-ring',
    # act 2 cues; sfx_MissileExplode & sfx_FanBig reuse the act 1 boss-explosion & fan-large rips
    'sfx_rumble_2': 'rumble-2', 'sfx_crash': 'crash', 'sfx_collapse': 'collapse', 'sfx_signpost': 'signpost',
    'sfx_register': 'register', 'sfx_missile_explode': 'boss-explosion', 'sfx_fan_big': 'fan-large',
    'sfx_geyser': 'geyser',
    # act 1's moving spikes
    'sfx_spike_move': 'spike-move',
    # sfx_Bubble, sonic breathing a bubbler's full-size bubble (engine/objects/bubbler.py breathed)
    'sfx_air_bubble': 'bubble',
}
# act 2's tracks; each -intro plays once before its loop; the end boss's intro & loop and act-complete are the engine
# catalog's shared tracks, as are the miniboss & invincibility tracks
ACT2_MUSIC = ['hydrocity-act2-intro', 'hydrocity-act2', 'end-boss-intro', 'end-boss', 'knuckles-intro', 'knuckles',
              'act-complete']
# the cues only one act sends: act 1's end sign, big shaker & moving spikes, and act 2's wall chase, walls, bridge, end boss
# & geyser exit
# * act-complete & the register close either act's results
ACT_EFFECTS = {
    1: ['sfx_signpost', 'sfx_boss_close', 'sfx_boss_rise', 'sfx_spike_move'],
    2: ['sfx_rumble_2', 'sfx_crash', 'sfx_collapse', 'sfx_missile_explode', 'sfx_fan_big', 'sfx_geyser'],
}


# every boss explosion (Obj_BossExplosion1 & Obj_BossExplosionOffset) plays sfx_Explode ($B4); act 2's depth charges
# keep sfx_MissileExplode ($4E, sfx_missile_explode)
def _boss_effects(by_name):
    return {
        'sfx_boss_hit': 'boss-hit' if 'boss-hit' in by_name else 'break',
        'sfx_boss_explosion': 'explode' if 'explode' in by_name else 'break',
        'sfx_boss_roll': 'roll', 'sfx_boss_close': 'fan-latch', 'sfx_boss_rise': 'projectile',
    }


def _validate(by_name, has):
    for name in ACT2_MUSIC:
        if name not in by_name:
            raise ValueError('Hydrocity Act 2 music is missing: ' + name)


# a single-act build streams act 2's tracks only when it holds act 2; either act's results play act-complete
def _streamed_tracks(has):
    return [name for name in ACT2_MUSIC if has(2) or name == 'act-complete']


# the current lets go of sonic at the top of act 2
def _voice_extras(say):
    return [when(V.s3k_voice_lock.eq(2) & V.s3k_transition_lock.eq(0), say('lets-go', 40))]


ZONE = {
    'effectNames': EFFECT_NAMES, 'actEffects': ACT_EFFECTS,
    'tracks': {1: 'hydrocity-act1', 2: 'hydrocity-act2'},
    # big shaker takes the miniboss loop; act 2's end boss plays its intro once before the loop
    **BOSS_MUSIC,
    'bossEffects': _boss_effects,
    'validate': _validate,
    'streamedTracks': _streamed_tracks,
    # act 2's track & the knuckles theme start w/ their intro, then loop from the driver's loop point
    'intros': {'hydrocity-act2': 'hydrocity-act2-intro', 'knuckles': 'knuckles-intro'},
    'voiceExtras': _voice_extras,
    # both acts' water carries sonic's air (engine/world/air.py)
    'wetActs': wet_acts(manifest),
}


# acts lists the acts this build holds; a single-act build carries only that act's tracks & cues; view is the profile
def create_hydro_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
