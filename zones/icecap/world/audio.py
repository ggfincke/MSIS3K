# zones/icecap/world/audio.py
# select icecap's music by the shown act and register its object cues

from engine.core.acts import for_act
from engine.world.air import wet_acts
from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, create_audio
from engine.core.blocks import V
from zones.icecap.manifest import manifest

TRACKS = {1: 'icecap-act1', 2: 'icecap-act2'}
ZONE_EFFECTS = {
    'sfx_boss_hit': 'boss-hit',
    'sfx_boss_explosion': 'explode',
    'sfx_signpost': 'signpost',
    'sfx_ground_slide': 'knuckles-ground-slide',
    'sfx_collapse': 'collapse',
    'sfx_frost_puff': 'frost-puff',
    'sfx_mecha_land': 'mecha-land',
    'sfx_floor_thump': 'floor-thump',
    'sfx_ice_spikes': 'ice-spikes',
    'sfx_slide_skid_quiet': 'slide-skid-quiet',
    'sfx_crash': 'crash',
    'sfx_rumble_2': 'rumble-2',
    'sfx_boss_rotate': 'boss-rotate',
    'sfx_tunnel_booster': 'tunnel-booster',
    'sfx_level_projectile': 'level-projectile',
}


def _streamed_tracks(has):
    return ['act-complete', *([TRACKS[2], 'end-boss-intro', 'end-boss'] if has(2) else [])]


def _boss_music_start(*, acts, **_):
    miniboss = [V.s3k_music_name.set('miniboss'), V.s3k_music_intro.set('miniboss-intro')]
    end_boss = [V.s3k_music_name.set('end-boss'), V.s3k_music_intro.set('end-boss-intro')]
    return for_act(acts, 1, miniboss, end_boss, variable_id='s3k_act_shown')


ZONE = {
    'effectNames': {**ENGINE_EFFECTS, **ZONE_EFFECTS},
    'actEffects': {1: [
        'sfx_signpost', 'sfx_ground_slide', 'sfx_floor_thump', 'sfx_crash', 'sfx_rumble_2',
    ]},
    'tracks': TRACKS,
    'streamedTracks': _streamed_tracks,
    'bossTrack': BOSS_MUSIC['bossTrack'],
    'bossMusicStart': _boss_music_start,
    'intros': {'end-boss': 'end-boss-intro'},
    'apparentAct': True,
    'wetActs': wet_acts(manifest),
}


def create_icz_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
