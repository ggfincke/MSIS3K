# zones/mushroom-hill/world/audio.py
# mushroom hill's act tracks, cutscene theme, boss music and object cues for engine/presentation/audio.py

from engine.presentation.audio import BOSS_MUSIC, ENGINE_EFFECTS, create_audio
from zones.mushroom_hill.events import story
from zones.mushroom_hill.objects.registry import UNITS
from zones.mushroom_hill.world import world

TRACKS = {1: 'mushroom-hill-act1', 2: 'mushroom-hill-act2'}
# both recordings open w/ bars the loop leaves out, & knuckles' theme has an intro of its own
INTROS = {**{track: track + '-intro' for track in TRACKS.values()}, 'end-boss': 'end-boss-intro', **story.MUSIC_INTROS}
# each part names its cues in EFFECTS, & in ACT_EFFECTS the ones only one act sends
PARTS = [*UNITS, world]


def _effects():
    effects = dict(ENGINE_EFFECTS)
    for part in PARTS:
        for cue, sound in getattr(part, 'EFFECTS', {}).items():
            if effects.setdefault(cue, sound) != sound:
                raise ValueError(f'two Mushroom Hill parts give the cue {cue} different sounds')
    return effects


def _act_effects():
    return {act: [cue for part in PARTS for cue in getattr(part, 'ACT_EFFECTS', {}).get(act, [])] for act in TRACKS}


# knuckles' theme plays in both acts; act 1 adds the miniboss loop, act 2 the end boss
def _streamed_tracks(has):
    act1 = ['miniboss', INTROS[TRACKS[1]], TRACKS[1]] if has(1) else []
    act2 = [INTROS[TRACKS[2]], TRACKS[2], 'end-boss-intro', 'end-boss'] if has(2) else []
    return ['act-complete', *act1, *act2, *story.MUSIC_TRACKS]


# the engine checks each act's loop but not a zone's own intros & streamed tracks, which would stay silent
def _validate(by_name, has):
    if missing := [name for name in _streamed_tracks(has) if name not in by_name]:
        raise ValueError(f'Mushroom Hill music is missing from the sound catalog: {missing}')


ZONE = {
    'effectNames': _effects(),
    'tracks': TRACKS,
    'actEffects': _act_effects(),
    **BOSS_MUSIC,
    'streamedTracks': _streamed_tracks,
    'intros': INTROS,
    'validate': _validate,
    # act 1's track plays on past the early map handoff, as Apparent_zone_and_act changes only once the results end
    'apparentAct': True,
}


def create_mhz_audio(*, sounds, acts, view):
    return create_audio(zone=ZONE, sounds=sounds, acts=acts, view=view)
