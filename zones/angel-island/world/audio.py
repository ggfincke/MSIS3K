# zones/angel-island/world/audio.py
# angel island's act tracks, boss music & object cues for engine/presentation/audio.py

from engine.world.air import wet_acts
from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, ENGINE_INTROS, create_audio
from engine.core.blocks import V, when
from zones.angel_island.manifest import manifest

# the zone's cues & the sonic 3 rips they play, all registered up front so no family edits
# audio; the projectile & switch cues are the engine's
ZONE_EFFECTS = {
    'sfx_blast': 'blast', 'sfx_grab': 'grab', 'sfx_waterfall_splash': 'waterfall-splash', 'sfx_boss_explosion': 'explode',
    'sfx_flamethrower': 'flamethrower', 'sfx_missile_throw': 'missile-throw', 'sfx_flip_bridge': 'flip-bridge',
    'sfx_collapse': 'collapse', 'sfx_boss_hit': 'boss-hit', 'sfx_bridge_collapse': 'bridge-collapse',
    'sfx_signpost': 'signpost', 'sfx_large_ship': 'large-ship', 'sfx_robotnik_siren': 'robotnik-siren',
    # the auto-spin trigger's forced roll (traversal-a) & the flipping bridge's segment step (traversal-b sub_2AA7E)
    'sfx_roll': 'roll', 'sfx_glide_land': 'glide-land',
    # the encounter's landed B bomb (loc_68D70, sfx_MissileExplode) & the hidden monitors the fight's sign sends inert
    # (Obj_HiddenMonitor, sfx_GroundSlide)
    'sfx_missile_explode': 'boss-explosion', 'sfx_ground_slide': 'ground-slide',
}
# the cues only one act sends: act 1's end sign, act 2's hidden monitors, bridges, bombership, waterfall boss & flames;
# both acts' bombs explode (the encounter's & the bombership's)
ACT_EFFECTS = {
    1: ['sfx_signpost'],
    2: ['sfx_ground_slide', 'sfx_glide_land', 'sfx_flip_bridge', 'sfx_bridge_collapse', 'sfx_large_ship',
        'sfx_robotnik_siren', 'sfx_waterfall_splash', 'sfx_flamethrower'],
}

TRACKS = {1: 'angel-island-act1', 2: 'angel-island-act2'}


# either act's results play act-complete; both act tracks loop from their first driver tick, so neither has an intro;
# act 2's end boss plays the engine catalog's end boss intro & loop
def _streamed_tracks(has):
    return ['act-complete', *([TRACKS[2], 'end-boss-intro', 'end-boss'] if has(2) else [])]


# the opening's knuckles theme (mus_Knuckles, game.py's override between its two fades) on act 1's map, its intro once
# before its loop
def _opening_tracks(has):
    return ['knuckles-intro', 'knuckles'] if has(1) else []


# the fire breath encounter (act 1's map) & fight (act 2's, shown as act 1) both start mus_Miniboss (sub_6859C), so
# the loaded act can't pick it as BOSS_MUSIC's bossMusicStart does; the shown act picks it, and on the shown act 2
# the end boss starts mus_EndBoss (Obj_AIZEndBossMusic), each its intro once before its loop
def _boss_music_start(*, music, boss_music=None, **_):
    boss_name = None if boss_music is None else boss_music['name']
    return [when(V.s3k_act_shown.eq(2), [V.s3k_music_name.set('end-boss'), V.s3k_music_intro.set('end-boss-intro')], else_=[
        V.s3k_music_name.set(music['name'] if boss_name is None else boss_name),
        V.s3k_music_intro.set(ENGINE_INTROS.get(boss_name, '')),
    ])]


_ZONE = {
    'effectNames': {**ENGINE_EFFECTS, **ZONE_EFFECTS},
    'actEffects': ACT_EFFECTS,
    'tracks': TRACKS,
    'streamedTracks': lambda has: [*_streamed_tracks(has), *_opening_tracks(has)],
    'intros': {'knuckles': 'knuckles-intro'},
    'bossTrack': BOSS_MUSIC['bossTrack'],
    'bossMusicStart': _boss_music_start,
    # the act track follows the shown act (Restore_LevelMusic reads Apparent_zone_and_act): act 1's on the burnt map
    'apparentAct': True,
    # both acts' water carries sonic's air (engine/world/air.py)
    'wetActs': wet_acts(manifest),
}


# acts lists the acts this build holds; view is the profile
def create_aiz_audio(*, sounds, acts, view):
    return create_audio(zone=_ZONE, sounds=sounds, acts=acts, view=view)
