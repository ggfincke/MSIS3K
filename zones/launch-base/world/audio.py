# zones/launch-base/world/audio.py
# launch base's act tracks, boss music and object cues for engine/presentation/audio.py

from engine.world.air import wet_acts
from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, create_audio
from zones.launch_base.world import death_egg, water
from zones.launch_base.events import end, triggers as events
from zones.launch_base.bosses import end_boss, final_boss, miniboss
from zones.launch_base.events import act1_story
from zones.launch_base.objects import badniks, elevators, grapples, hazards, pipe_plug, platforms, transport
from zones.launch_base.objects import corkey
from zones.launch_base.events import tower_cutscene
from zones.launch_base.manifest import manifest

TRACKS = {1: 'launch-base-act1', 2: 'launch-base-act2'}
# the scaffold's cues; each wave unit adds its own through its module's EFFECTS (a cue two units name is an error)
SCAFFOLD_EFFECTS = {'sfx_collapse': 'collapse', 'sfx_sand_splash': 'sand-splash', 'sfx_boss_hit': 'boss-hit', 'sfx_boss_explosion': 'explode'}
UNIT_MODULES = [badniks, corkey, platforms, elevators, transport, grapples, hazards, act1_story, tower_cutscene, pipe_plug, events, miniboss,
                water, end_boss, death_egg, end, final_boss]


def _effects():
    effects = {**ENGINE_EFFECTS, **SCAFFOLD_EFFECTS}
    for module in UNIT_MODULES:
        for cue, sound in module.EFFECTS.items():
            if cue in effects and effects[cue] != sound:
                raise ValueError(f'two Launch Base parts name the cue {cue}')
            effects[cue] = sound
    return effects


# either act's results play act-complete; act 1 holds the miniboss loop & its intro, act 2 its own intro & loop & the
# end boss's intro & loop (act-complete, the miniboss & the end boss are the engine catalog's shared tracks)
def _streamed_tracks(has):
    act1 = ['miniboss', TRACKS[1] + '-intro'] if has(1) else []
    act2 = [TRACKS[2] + '-intro', TRACKS[2], 'end-boss-intro', 'end-boss'] if has(2) else []
    return ['act-complete', *act1, *act2, *tower_cutscene.MUSIC_TRACKS]


ZONE = {
    'effectNames': _effects(),
    'tracks': TRACKS,
    # act 1's miniboss takes the miniboss loop; act 2's end boss plays the end boss intro once before its loop
    **BOSS_MUSIC,
    'streamedTracks': _streamed_tracks,
    # mus_LBZ1 & mus_LBZ2 start at the song head (a 481-tick intro), then loop from the driver's loop point
    'intros': {TRACKS[1]: TRACKS[1] + '-intro', TRACKS[2]: TRACKS[2] + '-intro', 'end-boss': 'end-boss-intro',
               **tower_cutscene.MUSIC_INTROS},
    'actEffects': {1: ['sfx_missile_throw'], 2: ['sfx_lbz_rising', 'sfx_lbz_thump']},
    'wetActs': wet_acts(manifest),
}


def create_lbz_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
