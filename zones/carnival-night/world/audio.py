# zones/carnival-night/world/audio.py
# carnival night's act tracks, boss music & object cues for engine/presentation/audio.py

from engine.world.air import wet_acts
from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, create_audio
from zones.carnival_night.manifest import manifest

# the zone's own cues: the sparkle's sfx_Lightning ($79, loc_89212; kinds/badniks.py), the tube's sfx_Roll, the door's
# sfx_FanLatch, the cannon's sfx_CannonTurn & the cage's sfx_WaveHover (kinds/carriers.py), the wall's & cork floor's
# sfx_Collapse (kinds/barriers.py) & the bouncers'; the giant ring, monitors, springs, spikes & posts are engine cues
ZONE_EFFECTS = {
    'sfx_lightning': 'lightning', 'sfx_roll': 'roll', 'sfx_fan_latch': 'fan-latch', 'sfx_cannon_turn': 'cannon-turn',
    'sfx_wave_hover': 'wave-hover', 'sfx_collapse': 'collapse',
    'sfx_bumper': 'bumper', 'sfx_small_bumpers': 'small-bumpers', 'sfx_balloon': 'balloon',
    'sfx_balloon_platform': 'balloon-platform', 'sfx_trap_door': 'trap-door', 'sfx_hoverpad': 'hoverpad',
    'sfx_tunnel_booster': 'tunnel-booster', 'sfx_transporter': 'transporter',
    # both bosses' sfx_BossHit & Obj_BossExplosion1's sfx_Explode ($B4); act 1's sign, its hidden monitors' inert cue
    # (sfx_GroundSlide) & tails' flap (sfx_Flying)
    'sfx_boss_hit': 'boss-hit', 'sfx_boss_explosion': 'explode', 'sfx_signpost': 'signpost',
    'sfx_ground_slide': 'knuckles-ground-slide', 'sfx_flying': 'flying',
    # the scenery actor reuses the jump asset without sending the player's voice event
    'sfx_cnz_tails_jump': 'unleashed-jump',
    # act 2's water buttons (sfx_Geyser), end boss (sfx_FloorThump, sfx_GravityMachine), capsule (sfx_Break) & a
    # breathed bubble (sfx_Bubble, as hydrocity's bubbler)
    'sfx_geyser': 'geyser', 'sfx_floor_thump': 'floor-thump', 'sfx_gravity_machine': 'gravity-machine',
    'sfx_break': 'break', 'sfx_air_bubble': 'bubble',
}
# the cues only one act sends: act 1's trap doors, sign, hidden monitors & tails, act 2's story, end boss & capsule
ACT_EFFECTS = {
    1: ['sfx_trap_door', 'sfx_signpost', 'sfx_ground_slide', 'sfx_flying', 'sfx_cnz_tails_jump'],
    2: ['sfx_geyser', 'sfx_floor_thump', 'sfx_gravity_machine', 'sfx_break', 'sfx_air_bubble'],
}

# mus_CNZ1 & mus_CNZ2 loop from their first sample (the rom render's loop pieces carry no intro)
TRACKS = {1: 'carnival-night-act1', 2: 'carnival-night-act2'}


# either act's results play act-complete; act 1 holds the miniboss loop, act 2 its own track, the knuckles cutscenes'
# intro & loop and the end boss's (act-complete, the miniboss, knuckles & the end boss are the engine catalog's tracks)
def _streamed_tracks(has):
    act1 = ['miniboss'] if has(1) else []
    act2 = [TRACKS[2], 'knuckles-intro', 'knuckles', 'end-boss-intro', 'end-boss'] if has(2) else []
    return ['act-complete', *act1, *act2]


ZONE = {
    'effectNames': {**ENGINE_EFFECTS, **ZONE_EFFECTS},
    'actEffects': ACT_EFFECTS, 'tracks': TRACKS,
    # act 1's miniboss (Obj_CNZMiniboss) takes the miniboss loop after its intro, act 2's end boss its own (intros)
    **BOSS_MUSIC,
    'streamedTracks': _streamed_tracks,
    # act 2's knuckles cutscenes (mus_Knuckles) & end boss each play their intro once before the loop
    'intros': {'knuckles': 'knuckles-intro', 'end-boss': 'end-boss-intro'},
    # act 2's water carries sonic's air (engine/world/air.py)
    'wetActs': wet_acts(manifest),
}


# acts lists the acts this build holds; a single-act build carries only that act's tracks & cues; view is the profile
def create_cnz_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
