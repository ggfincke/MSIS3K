# zones/mushroom-hill/intake/intake_audio.py
# cut both act tracks from their mp3 recordings and add the effects the engine plays in every zone

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
MODULE = 'zones/mushroom-hill/intake/intake_audio.py'
SOURCE = lib.PROJECT / 'reference/mushroom-hill/audio'
# each act's recording: its private file and hashes, where its loop starts, and the measured length of one pass
RECORDINGS = lib.read_original(MODULE, 'RECORDINGS', dict)
TRACKS = {1: 'mushroom-hill-act1', 2: 'mushroom-hill-act2'}
# sound test id -> the port's name for it and the source symbol
SFX = lib.read_original(MODULE, 'SFX', dict)
# both seams sit in rests, so this many stereo samples either side of a cut are exact silence
SEAM_SAMPLES = 64
TRANSFORMATIONS = [
    'Act music: mus_MHZ1 and mus_MHZ2 from the two MP3 recordings in the project owner\'s music library, decoded with '
    'the level unchanged. Each plays from its start to a rest after the opening bars, then repeats one pass whose '
    'length was measured between the recording\'s own two passes.',
    'Knuckles\' theme, the boss tracks and the jingles stay the lock-on ROM renders every zone shares.',
]


def _recording(name):
    recording = RECORDINGS[name]
    path = SOURCE / recording['file']
    if path.parent != SOURCE or path.resolve() != path or path.suffix.lower() != '.mp3':
        raise ValueError(f'Unexpected local recording path for {name}')
    if recording['songId'].lower().removeprefix('$') != audio.SK_SONGS[name]:
        raise ValueError(f'Wrong recording id for {name}')
    if not path.is_file():
        raise FileNotFoundError(f"{lib.rel(path)} is missing. Put the MP3 \"{recording['title']}\" "
                                f"({recording['bytes']} bytes) there")
    if path.stat().st_size != recording['bytes']:
        raise ValueError(f"{lib.rel(path)} is {path.stat().st_size} bytes, not {recording['bytes']}")
    return path, recording


def _check_seams(name, path, recording):
    audio.check_format(path, 'mp3')
    start, period, count = (recording[key] for key in ('loopStart', 'period', 'sampleCount'))
    if (not all(type(value) is int for value in (start, period, count))
            or start < SEAM_SAMPLES or period <= 0 or start + period + SEAM_SAMPLES > count):
        raise ValueError(f'Invalid loop boundaries for {name}')
    pcm = lib.recording_pcm(path, recording['sha256'], recording['pcmSha256'])
    if len(pcm) != recording['sampleCount'] * 4:
        raise ValueError(f'{name} does not decode to its measured length')
    for seam in (recording['loopStart'], recording['loopStart'] + recording['period']):
        if any(pcm[(seam - SEAM_SAMPLES) * 4:(seam + SEAM_SAMPLES) * 4]):
            raise ValueError(f'{name} is not silent at its loop seam, sample {seam}')


def music_records(act):
    """Write one act's intro and loop as WAVs and return their sound records."""
    name = TRACKS[act]
    path, recording = _recording(name)
    _check_seams(name, path, recording)
    start = recording['loopStart']
    pieces = [(f'{name}-intro', 'intro', 0, start), (name, 'loop', start, start + recording['period'])]
    song = {key: recording[key] for key in ('title', 'sha256', 'pcmSha256', 'songId', 'songLabel')}
    return [lib.recorded_music_record(piece, lib.ZONE / 'assets/sounds' / f'{piece}.wav', path,
                                      {**song, 'part': part, 'start': first, 'end': last})
            for piece, part, first, last in pieces]


# * this intake runs last, so a rip an object group already added keeps its record
def _effects():
    held = {sound['name']: sound for group in (lib.CATALOG, lib.CATALOG['act2']) for sound in group['sounds']}
    for ident, (name, symbol) in SFX.items():
        rip = lib.SFX / f'S3K_{ident}.wav'
        if name not in held:
            lib.CATALOG['sounds'].append(lib.sound_record(name, rip, rip, {'soundTestId': ident, 'sourceSymbol': symbol}))
        elif held[name]['sourcePath'] != lib.rel(rip):
            raise ValueError(f"two Mushroom Hill intakes name the sound {name}: {held[name]['sourcePath']} and {lib.rel(rip)}")


def _object_effects():
    folder = 'zones/mushroom-hill/intake/'
    mushrooms = lib.read_original(folder + 'intake_mushrooms.py', 'SFX', dict)
    boss = lib.read_original(folder + 'intake_end_boss.py', 'SFX', dict)
    mini = lib.read_original(folder + 'intake_miniboss.py', 'SFX', list)
    story = lib.read_original(folder + 'intake_story.py', 'STORY_SFX', tuple)
    return {**mushrooms, **boss, **{ident: name for ident, name, _ in [*mini, *story]}, '97': 'enemy-breath'}


def object_effect_ids():
    """Include cues normally registered by the art and boss intakes in an audio-only check."""
    return set(_object_effects())


def required_effects():
    # the end boss and the player both use $b6 under separate names
    return {**{name: ident for ident, (name, _) in SFX.items()},
            **{name: ident for ident, name in _object_effects().items()}, 'super-transform': '9F'}


def prepare(_pals):
    (lib.ZONE / 'assets/sounds').mkdir(parents=True, exist_ok=True)
    for act, group in ((1, lib.CATALOG), (2, lib.CATALOG['act2'])):
        group['sounds'].extend(music_records(act))
    _effects()
    held = audio.add_effects({'9F': 'super-transform'})
    audio.check_effects(held, required_effects())
