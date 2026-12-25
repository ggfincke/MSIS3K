# zones/angel-island/intake/intake_audio.py
# prepare angel island's rom-rendered music pieces & original in-place sound effect rips
import json
from pathlib import Path

from s3k_assets import read_original

# each track's piece of the lock-on rom render (reference/s3k/music-rom) & the act whose sounds hold it: both act tracks
# loop from their first driver tick, so neither has an intro; knuckles' theme is the s&k version, its intro played once
TRACKS = (
    ('angel-island-act1', 1),
    ('angel-island-act2', 2),
    ('knuckles-intro', 1),
    ('knuckles', 1),
)

# native engine cues, watched player edges & the source aiz objects; modern move effects stay in the player catalog
# ids are the phase $33 enumeration in sonic3k.constants.asm; a later admission goes last, where intake.refresh appends it
# each id gives its catalog name & the source symbol
SFX_NAMES = read_original('zones/angel-island/intake/intake_audio.py', 'SFX_NAMES', dict)


# a rip referenced in place
def sfx_record(lib, sound_id):
    name, symbol = SFX_NAMES[sound_id]
    rip = lib.SFX / f'S3K_{sound_id}.wav'
    return lib.sound_record(name, rip, rip, {
        'soundTestId': sound_id,
        'sourceSymbol': symbol,
        'sourceRoutine': f'sonic3k.constants.asm:{symbol}',
        'transformation': 'original rip referenced in place',
    })


# each track's rom piece decoded & checked against its recorded pcm hash (lib.rom_music_record)
def prepare_audio(lib):
    target = lib.ZONE / 'assets/sounds'
    target.mkdir(parents=True, exist_ok=True)
    records = []
    for name, act in TRACKS:
        record = lib.rom_music_record(name, target / f'{name}.wav')
        assert record['sampleRate'] == 44100 and record['channels'] == 2, name
        catalog = lib.CATALOG if act == 1 else lib.CATALOG.setdefault('act2', {})
        catalog.setdefault('sounds', []).append(record)
        records.append(record)
    for sound_id in SFX_NAMES:
        record = sfx_record(lib, sound_id)
        lib.CATALOG.setdefault('sounds', []).append(record)
        records.append(record)
    return records


# the audio receipt, rewritten by every full pass & refresh (intake.finish) after validate_catalog rechecked each sound's
# hash & wav header: every track & effect present once, each track its rom piece's exact samples, each effect its
# original rip in place
def validate_audio(lib):
    sounds = lib.CATALOG['sounds'] + lib.CATALOG['act2']['sounds']
    assert sorted(record['name'] for record in sounds) == sorted([name for name, _ in TRACKS] + [name for name, _ in SFX_NAMES.values()])
    records = {record['name']: record for record in sounds}
    for name, act in TRACKS:
        record, piece = records[name], lib.rom_music_piece(name)
        flac = lib.MUSIC_ROM / piece['path']
        looping = piece['part'] == 'loop'
        assert record in (lib.CATALOG if act == 1 else lib.CATALOG['act2'])['sounds'], name
        assert (record['sourcePath'], record['sourceSha256']) == (lib.rel(flac), piece['flacSha256']), name
        assert (record['songId'], record['part'], record['renderStartSample'], record['renderEndSample']) == (piece['songId'], piece['part'], piece['renderStartSample'], piece['renderEndSample']), name
        assert (record['sampleCount'], record['sampleRate'], record['channels'], record['loop']) == (piece['sampleCount'], 44100, 2, looping), name
        assert (record['loopStartSample'], record['loopEndSample']) == ((0, piece['sampleCount']) if looping else (None, None)), name
    for sound_id, (name, symbol) in SFX_NAMES.items():
        record, rip = records[name], lib.SFX / f'S3K_{sound_id}.wav'
        assert record['path'] == record['sourcePath'] == lib.rel(rip) and record['sourceSymbol'] == symbol, name
        assert record['sha256'] == record['sourceSha256'] == lib.sha(rip.read_bytes()), name
    receipt = {'status': 'pass', 'gameplayAcceptance': False, 'sourceOwnerSha256': lib.sha(Path(__file__).read_bytes()), 'musicAndEffects': sounds, 'sfxProvenance': lib.sfx_provenance(sounds)}
    lib.write_atomic(lib.ZONE / 'audio-validation.json', (json.dumps(receipt, indent=2) + '\n').encode())
