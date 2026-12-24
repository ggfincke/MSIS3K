# zones/marble-garden/world/audio.py
# marble garden's act tracks, boss music & object cues for engine/presentation/audio.py

from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, create_audio

# the zone's cues & the sonic 3 rips they play; the top's jump & skid, the spiker's shot &
# cap, the results register and the hidden monitor's pop (sfx_bubble_attack) are engine cues
ZONE_EFFECTS = {
    'sfx_collapse': 'collapse', 'sfx_crash': 'crash', 'sfx_boss_zoom': 'boss-zoom', 'sfx_boss_hit_floor': 'boss-hit-floor',
    'sfx_boss_hit': 'boss-hit', 'sfx_rumble_2': 'rumble-2', 'sfx_big_rumble': 'big-rumble', 'sfx_pulley_grab': 'pulley-grab',
    'sfx_small_bumpers': 'small-bumpers', 'sfx_level_projectile': 'level-projectile', 'sfx_spike_balls': 'spike-balls',
    'sfx_chain_tick': 'chain-tick', 'sfx_ground_slide': 'ground-slide',
    'sfx_signpost': 'signpost',
    # Obj_BossExplosion1 & Obj_BossExplosionOffset play sfx_Explode ($B4)
    'sfx_boss_explosion': 'explode', 'sfx_flying': 'flying', 'sfx_grab': 'grab',
}
# the cues only one act sends: act 1's end sign & hidden monitors, act 2's pulleys, moving spike and end boss & tails
ACT_EFFECTS = {
    1: ['sfx_signpost', 'sfx_ground_slide'],
    2: ['sfx_pulley_grab', 'sfx_boss_zoom', 'sfx_boss_hit_floor', 'sfx_big_rumble', 'sfx_flying', 'sfx_grab', 'sfx_spike_move'],
}

TRACKS = {1: 'marble-garden-act1', 2: 'marble-garden-act2'}


# either act's results play act-complete; act 1 holds the miniboss loop & its own track's intro, act 2 its own intro & loop
# & the end boss's intro & loop
# (act-complete, the miniboss & the end boss are the engine catalog's shared tracks)
def _streamed_tracks(has):
    act1 = ['miniboss', TRACKS[1] + '-intro'] if has(1) else []
    act2 = [TRACKS[2] + '-intro', TRACKS[2], 'end-boss-intro', 'end-boss'] if has(2) else []
    return ['act-complete', *act1, *act2]


ZONE = {
    'effectNames': {**ENGINE_EFFECTS, **ZONE_EFFECTS},
    'actEffects': ACT_EFFECTS, 'tracks': TRACKS,
    # act 1's miniboss takes the miniboss loop; act 2's drill (quake robotniks & end boss) plays the end boss intro once
    # before its loop
    **BOSS_MUSIC,
    'streamedTracks': _streamed_tracks,
    # each act track & the end boss's track start w/ their intro, then loop from the driver's loop point
    'intros': {TRACKS[1]: TRACKS[1] + '-intro', TRACKS[2]: TRACKS[2] + '-intro', 'end-boss': 'end-boss-intro'},
}


# acts lists the acts this build holds; a single-act build carries only that act's tracks & cues; view is the profile
def create_mgz_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
