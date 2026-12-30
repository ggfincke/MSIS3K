# tools/media/prepare-engine-assets.py
# decode the zone-independent engine media (the hud life icon, the air countdown's art & sounds, the jingles & the shared tracks) into assets/engine/ & assets/engine-catalog.json
import argparse
from functools import cache
import json
import os
import re
import subprocess
import wave
import zipfile

import s3k_assets as lib

ENGINE = lib.PROJECT / 'assets/engine'
ART, SOUNDS = ENGINE / 'art', ENGINE / 'sounds'
CATALOG = lib.PROJECT / 'assets/engine-catalog.json'
ICON_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'ICON_ART', str)
HUD_MAP = lib.read_original('tools/media/prepare-engine-assets.py', 'HUD_MAP', str)
# the hud maps the icon at tile $10A from ArtTile_Ring+$E, which is ArtTile_PlayerLifeIcon ($7D4), where the plc loads it
ICON_TILE = lib.read_original('tools/media/prepare-engine-assets.py', 'ICON_TILE', int)
# the jingles every zone plays once & the tracks both zones play, each cut from the lock-on rom's render
# (reference/s3k/music-rom, s&k versions): a once track plays through, an -intro once before its track, a loop is one
# driver pass; mus_Drowning plays once (Obj_AirCountdown at 12 s of air left) & ends before sonic drowns
MUSIC = lib.read_original('tools/media/prepare-engine-assets.py', 'MUSIC', list)
# Obj_AirCountdown's own rips (ids from sonic3k.constants.asm): sfx_AirDing's warning chime & sfx_Drown
SFX = lib.read_original('tools/media/prepare-engine-assets.py', 'SFX', dict)
# knuckles' moves (characters builds only, engine/presentation/audio.py CHARACTER_EFFECTS): Knuckles_Gliding_HitWall's sfx_Grab,
# Knuckles_Fall_From_Glide's sfx_GlideLand & Knuckles_Sliding's sfx_GroundSlide
CHARACTER_SFX = lib.read_original('tools/media/prepare-engine-assets.py', 'CHARACTER_SFX', dict)
BUBBLES_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLES_ART', str)
COUNTDOWN_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'COUNTDOWN_ART', str)
BUBBLER_MAP = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLER_MAP', str)
# the Map_Bubbler frames Ani_AirCountdown shows: the breathing bubbles on ArtNem_Bubbles at ArtTile_Bubbles, and the
# countdown's, whose six tiles AirCountdown_Load_Art copies from ArtUnc_AirCountdown into ArtTile_DashDust ($384
# tiles past ArtTile_Bubbles, where those frames map) for the frame shown; the flash's empty off frame is left out
BUBBLE_FRAMES = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLE_FRAMES', list)
AIR_FRAMES = [*BUBBLE_FRAMES, *range(9, 0x13)]
COUNTDOWN_TILE = 0x7E0 - 0x45C
COUNTDOWN_FRAME_BYTES = 6 * 32


# sonic3k.constants.asm sound test ids. stage ids come from MusicList in engine/maps.json
SK_SONGS = {
    'miniboss': '2e', 'end-boss': '19', 'knuckles': '1f', 'invincibility': '2c', 'final-boss': '30',
    'act-complete': '29', 'emerald': '2b', '1-up': '2a', 'game-over': '27', 'drowning': '31', 'credits': 'dc',
}
ONCE = {'act-complete', 'emerald', '1-up', 'game-over', 'drowning', 'credits'}
SK_MAPS = {zone['id']: zone['maps'] for zone in json.loads((lib.PROJECT / 'engine/maps.json').read_bytes())['zones']
           if zone['issuer'] >= 6}
# refresh needs the same non-map tracks even when an entire cue has disappeared from the catalog
SK_EXTRA = {
    'mushroom-hill': ('knuckles',), 'lava-reef': ('knuckles',), 'hidden-palace': ('knuckles',),
    'sky-sanctuary': ('final-boss', 'doomsday-act1', 'credits'),
    'death-egg': ('final-boss', 'credits'), 'doomsday': ('credits',),
}
for maps in SK_MAPS.values():
    for entry in maps:
        if SK_SONGS.setdefault(entry['audio'], entry['musicId']) != entry['musicId']:
            raise ValueError(f"Conflicting music id for {entry['audio']}")


def check_format(path, codec):
    """Check the original stream before a decoder has a chance to resample or upmix it."""
    probe = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries',
                                     'stream=codec_name,sample_rate,channels', '-of', 'json', str(path)])
    if json.loads(probe)['streams'] != [{'codec_name': codec, 'sample_rate': '44100', 'channels': 2}]:
        raise ValueError(f'{lib.rel(path)} must be a stereo 44100 Hz {codec} recording')


def _recording_absent(doc, name):
    # an orphan intro, a renamed song or a file without metadata still requires normal verification
    if name == 'knuckles' or name in MUSIC or name.startswith('mushroom-hill-'):
        return False
    names = {name, name + '-intro'}
    files = {piece + '.flac' for piece in names}
    for row in [*doc['songs'], *doc['pieces']]:
        if (row['name'].lower() in names or row['songId'].lower().removeprefix('$') == SK_SONGS[name]
                or row.get('path', '').lower() in files):
            return False
    return not any(path.name.lower() in files for path in lib.MUSIC_ROM.iterdir())


# pinned cut identity for the shared knuckles theme, matching engine/presentation/audio.py
KNUCKLES_SONG = ('mus_Knuckles', 12, 844, 4, '7bed32c6e3eccc13bf5efbaa0278d7d6ff34df55979656363e72eab4215758b9')
KNUCKLES_PIECES = {
    'intro': ('c057105f140144d1b9e84e45a35b2ae9c43247531ea5023030f4efaea7d003bb',
              '9e871a3aed1f00ef6dcdc5412bcd15c517c183b3258464a4433ab60b85dcddb8', 844, 9675,
              '6f85a7a5669487db87ac0291d56ef2dc63aa5ade5df942f9d417ddc5147560e4'),
    'loop': ('7b85da2da44f3587841738d1b99e5b0e1f7e9ec13e706991cc22e67875e10c39',
             '8c7d62d247e5e675739c172d713d68bf8a2486ef5e33fd326bb871282e341c35', 2044570, 2723114,
             '9b9cc368bce2bebaeb2b55cda8c72af2c83c07735d4598219709633b52c82c15'),
}
# all 30 released v3 flac recordings: piece -> (flac sha, wav sha, decoded pcm sha)
RELEASED_RECORDINGS = {
    '1-up': ('7126f48e1aea84806d4fd77d8d458433874160bce06ff8c31cb52c5538569b5c',
             '16e4a2980af12d0d6f9b056da22011c2173070968ef103debdf4d58b69d43604',
             '76e338382e3652241896f8078efb35c725119362205e0d51cf4e6d590e3c695a'),
    'act-complete': ('7823297e35506073290fb91e89d7bf9397757a4fd43249a02fae198d9d1f0d84',
                     'cabfef96c63fe6a1fbcd2a3b239e0a4b771424116d9d859da05798d95ab6ea84',
                     '31280ccb96401211aa83cd38604559ae741371c9c05a0c55352121f2b5d282af'),
    'angel-island-act1': ('9fb0f847539880abcfc6239e02dfeef444e9cb61eb92a9ecd8bd4243682565bf',
                          '955f89e27cf7da221967d8f80801f01545144e7c1168b5614723726a49f71d92',
                          '4044d4e86f3ae1196fe9742c476155b09e05397aff672c55089915624fb51e08'),
    'angel-island-act2': ('b5a2b41586d1b16bf6cb7edc58bae065bc259ff829a862420218e9fbd31a762f',
                          '402ce7bb775fedcca103aef21d454ba1543577ba45378b037d4a3bbf3e6e490f',
                          '86be85d1198423a3d4e127c97e587a6c918f8ffae1bfc98d4e9438f16b0b795c'),
    'carnival-night-act1': ('148dfdd91351ae11edff1b0f5a17f3342957b8d8b4f13f6a8392ac103d4bfa60',
                            '2fdb66b952e78c555d1e830da3877e02753dd81ec7cda64d89bdbc5886433c60',
                            'd8ddcda40e92c267dedc2b2681f70da9d00bf802f550f93b35c020240fc7706e'),
    'carnival-night-act2': ('04d0512a17e15791cee422a42b3f4ea490660c607df8baae042688ba8720c351',
                            '1c4da03f216f837cf66350a94c59380e20f87ce8db7b0517dea60ab36e9f0cbe',
                            '6c1455eb62d154c4f9ddab3f1ef0d5cb13f9783267605b3bb267c03c50d24608'),
    'drowning': ('3ea82f049fcdc7e0878665d8f4d46bc7106fcaa739ce5710e782c495b8c68792',
                 '11223d00b277086c9c4cd21eadce1b87cd5d77c07675a30d75d5613c8844fa7d',
                 'eb32a26359cc933c6ef18420720a7bcf32980758ca995f3773faeff2ea7c678a'),
    'emerald': ('c5c1f86dd02cfee8d13a452f13f566bade4a73421dd0b4400f5f2c03da238339',
                'ffc060be20d476bf0014b9730c3c830811e255ce137f5f0a821e83fef06e5d2a',
                '07578c271c739b5820ba185d092a35a955bdecc0147c96c72e8178fe39bd1941'),
    'end-boss': ('cee88434d5831b7967023eae04b662fe2c51e845d49b07e45579fb8800ed71cb',
                 '0f8480a6b0b456b088113dbbc85b9b78e03813f9259782a6da80a63b246e777c',
                 '13ec405b26946c8f535065dea568f6077e4163cefb3ee1d22cb67e20a540dca0'),
    'end-boss-intro': ('e60bf8bb6bf5e0fbec575e0497ce05d6b252096dd6953044b457751d711929e5',
                       'dab898ea747d131989a559d1ec50d943f23df116442648a8e56ebb51069aa609',
                       '53b412211db1ba716db80a1c9cf6f78f7f79c78234ebc527b70ff53e34317645'),
    'game-over': ('3b280cb591738035b15c2ccdc512dd1ae33b4f84d78678b523f23438d6c12c98',
                  'e22ad7164608e962a7997f39f25687d76f631afb85b0153807ce6fbfc2187491',
                  'd83e0267b52eaf4b266ade3bd0089d0ec01e43cbc99ec60315efe332fb4204cb'),
    'hydrocity-act1': ('a73fed2f25ba9c0deb5a5c335fa34fdb2888feac279d56994fca94a831cee75c',
                       'c66ff30f3589b708e2c3132e1d3cfb76e34d90638172a52a42f4ff7b359354b8',
                       '46cc6b46688c3ffe148bdca8696ee80026e8157546eec60a279c7927eb5fd949'),
    'hydrocity-act2': ('35e2c502fb49813f66a46903859408f554cef1ccefdad447cf95d7404cf46242',
                       'c0293b62f931c2bdbc32112899bc252eec3054183c709f4bfffd3607fdc69622',
                       'f64e9f40f67e159d36a5bb98729b401f4f41ca6e24da65b24cffe04712573dbf'),
    'hydrocity-act2-intro': ('f5e92baa40804e1dac155d1b1ea2866e22b6061ce5bc08f50cba0501dedee459',
                             '62503d6e311bc4d986454943f0fa1a67ae0e7e286ab45fb66a54167f8ad9a465',
                             'cc5d2915e8fdd6d7e4f6336912e0a53d7539e73b63b1b280036b2a545bd86d3e'),
    'icecap-act1': ('faaf1b0c1080808bdc498a32c41302e2ce18dbda53a2efc97aa1928147cc9c8b',
                    '78c1bd48b4d350bb40f18d8f3a9ad83c405eb7ae93b9d02385c938c5af09b180',
                    '017d8592a4481f8f86505d9ff88a59e69fa607bc57b9bf21e4930582785ec675'),
    'icecap-act2': ('ba730d0e3229b239fd352da3b18445d92471b4f458333284654d3c1976d13fb3',
                    'e26bec1c8abc3d0c94329cd854dfb3c405226ce673a1f43d780a98eb06d36478',
                    '981859047a446d6abc3f68952ac5543db6ff25ffeec9f3b6142c11f9d4c89b7f'),
    'invincibility': ('7ec39d939543def0040f2e698e37a126e3d417651433cbc25c3efd42513465c0',
                      '678f2f9b391e969223ef21f810b94939dd5392f0b31d955d129351d9ffd4b90d',
                      'a0f0a48948aa007e629b4f607a3e7482731389e83b29e26e7aab19d8229ca565'),
    'invincibility-intro': ('08e7d83b3dfc7c4867b5a6801b2be8e5df941be4675c4d9af8971f10c56ac25c',
                            'ab8d1a5fe4fe0ad161faabe0be98e13a926a28dc1725ad92cadea17d96ee81e1',
                            '324a549199e880e3a19c977b278db013bb0cc821142621417c1f7d6efe9b8ef9'),
    'knuckles': (KNUCKLES_PIECES['loop'][0], KNUCKLES_PIECES['loop'][1], KNUCKLES_PIECES['loop'][4]),
    'knuckles-intro': (KNUCKLES_PIECES['intro'][0], KNUCKLES_PIECES['intro'][1], KNUCKLES_PIECES['intro'][4]),
    'launch-base-act1': ('a6b584dde216b3fb72ece5fa7822170691bdd227c1a5b86e851fbcd3bbadddea',
                         'fd3241657c57b0fa8f36ace3c7d4c74de2bcd1281c583f7cd937d3fa91e79879',
                         'a59f461ec0cf2513e6525d5cecebf11c45ebba194de87f2b0d07deb3b2de02f4'),
    'launch-base-act1-intro': ('1940edc033a9957f2d4315b709dc3267f4fdbd0626b89825673a30fbd99f9fa7',
                               '540c5ea6b327278ef19d839f70f549dac373def963ae46e2d3ea20d2280c67ec',
                               '02cd3cc2a91c8551ac0aabeecc485ba899c2a652bec43e254f0e85e054cad4b2'),
    'launch-base-act2': ('8439b9045af46eb67103b501d75d96dbdc71865abd6bed3ac2a3ca4a4fc4dd5d',
                         '88d93460ab6392e386ae12fe923b16599c397ac3236f96ab20f993aed6426923',
                         '345a75ae371d086bf982a8e2af3a907e0d8eac376a07055364756a1a17eee0e6'),
    'launch-base-act2-intro': ('8f6f736935c76acc0c44efd0491e6467c8854c02a3be4435b69137a75a005621',
                               '29e116c20db480125b525810bea01e3ec592cca31e09d507ea5439e1ce6f6718',
                               '1d34a0d54f46a00856b129bf223f5e72841a039e030c04b65904500c7e555617'),
    'marble-garden-act1': ('6cfa130da15c81c138c7a8c1feeb6a3e3bc9cab9dcf01ae3c1096440101c0382',
                           'e15f4466dedde2476687a0d77d33494d5bce3601d723aabc762a1f0241d67c93',
                           '766cf5c9a4c44e6a833c1a1143f3a95f31d998816ddd2f12200e7e02568211ed'),
    'marble-garden-act1-intro': ('37319a4a0a0a7671a28e633870ecb4cb1ccd8d519d635fdc190e3a27bc3b2061',
                                 '114f4fcc846fc98487ebce6231dcbf8fe4bf5c81ff44c7e94a282de6b7722eb7',
                                 '19bad52190634fe9282a2fcafc993c8699e8a9b52179f7a6cfbe3a52d583ae8e'),
    'marble-garden-act2': ('90e2e62ef2d7cfeae747aebcf709752a0742acb053ce691f555e183361fe3a4f',
                           'f690377e4e23706474ef067e45bf9d855e4d9d61bdc890eb6152512c8d282683',
                           '3adc480c8f9fd8330be0b45df73254db6a5a7366f2b02f627c4c89bbbc1bba38'),
    'marble-garden-act2-intro': ('f2c6390fa756a180ccbaa3ddd69328feb2de8380ed2deebe9d4fb7cf93180e80',
                                 'bef9fe7df26486c4f2dca41e8613292b0f91f3d3d63908b954c459f3a610e848',
                                 '1deedc2b348da6e618078aaab65d19843a6b382ad1769f645d59ac554d328cf9'),
    'miniboss': ('43bedee07ce70dfa1b3d3e0d5c389259a9bfe32cda8b3d12c43d892c921b268f',
                 '4fc34bbdcd04c7ddfdd38e65692b98e9742ea883b020adf501ded84ec8d8df26',
                 '1c91f892a0447fac9eea0b05c693020050e74f29a7a2538510b16e6a200b4aea'),
    'miniboss-intro': ('df6057bad26109c8de2f33e4c95c2bd7a50a48a6e96eab01f181a99c36659b77',
                       '2548ea7261a0912d9c30899a7589923cbf802bacc96c40a0706bbd03624414e7',
                       'b46c2f1093331f3d857474ba98afc3fda294155359698f831ec7a153f1b6b288'),
}
# mushroom hill's mp3 sources and decoded full/cut pcm digests
MHZ_RELEASED = {
    'mushroom-hill-act1': ('3edcb91d003189acd7d14869f9d81d4920aeddd4d12224a17d983c69189fd411',
                           'dd539fa1d074f314d37664fff98ff262e6664eafa0f05249d904ec73592efdfb',
                           'd71dd99e9c7f82f48b826d2d4a052d9d2d06ccb9e505d7b67d36827465bc7bc2',
                           '801e6bb6420972d8d3abb5d7bfccef9af9683bd846c7ba7f4b0e07863c353929'),
    'mushroom-hill-act2': ('b59bc692a7a65f47bba983a8e2660ae0b07cc60a7ec037e88a066d35987fab57',
                           '9dd4d07854c4ad430ac6d320c3ba2ba3e999af55808579e7a6cd7a4c2e63a536',
                           '5df9e7b9eb74006b3cc9b0952c9d76b296f251bbc5325423cf702470e8307d5e',
                           '37d17dc51b19f0cc728f31573018190df6c9097d1aefa22ea1cee1f7647b432f'),
}
RELEASED_RENDERS = {
    '8e20859b218bfbdfcab987300aabda87954582a254cb7849173de6c6b0e43e59': 'angel-island-act1',
    '5f8e90df908b4dc4959957e44979e40e74c7efa2a9cc4f7f3708936dd28815ab': 'angel-island-act2',
    '29eafa7c676d85d197722bb15a4dcaa17c14bec5e61b0cff2b67c6179bb8abad': 'hydrocity-act1',
    '170cbe691c1c4793517677a1a0251d534e9c99d6b8ccdf8a685556248520c0c2': 'hydrocity-act2',
    '0e91b33f1892871f0d72657c5666a4d41d77b23319a0a4245315528e56484f21': 'marble-garden-act1',
    '9c362dd1caf736f787074cb15dd7c3cb9e05c265d161b92eb8818657f5c1244e': 'marble-garden-act2',
    '8ce3f1ffa7a846149749508734e4cf7b862eb2df4f0c56a5d868bb5181b48a37': 'carnival-night-act1',
    '4de09474ac1eea221cc6dd4bc9ad8d5fee2ae635f909640d955f12cdc7216a6f': 'carnival-night-act2',
    '06a39bc0ad181a49ec7e15f0b22e4449930b168f6722b0774759d95c97af9fc0': 'end-boss',
    '7bed32c6e3eccc13bf5efbaa0278d7d6ff34df55979656363e72eab4215758b9': 'knuckles',
    '8af7aa01398d5b042c3956c2c4232bda6c20b071db210df9b17f8edd933373bd': 'miniboss',
    '14181c6192710993eef876bb68a5171c123ca390cd1b424f88b51e4c1667c6bd': 'invincibility',
    '9d2e73e70cf03ff9a91ba23205188f6890713b806ef38d2574ab1c17f7ab7f24': '1-up',
    '8fcd1bd441370e2547887ce3c0c54007369b31764f061cd2f83367002b1b5319': 'game-over',
    '8931c4832fb24dc93bc854d5be627c99e9c824b7f82e0546c4282662dea434e9': 'emerald',
    'ed997a1495d1a71400dbcf56a6815eb98fbda4e17dd45449fdbd3a3d12d6cac7': 'act-complete',
    'ec7bc8c04ebc626f7a2ca5aa33f493d8884bc3e664f043aff2e87a823e7b7126': 'drowning',
}
RELEASED_SOURCE_OWNERS = {
    **{entry[0]: name for name, entry in RELEASED_RECORDINGS.items()},
    **{entry[0]: name for name, entry in MHZ_RELEASED.items()},
}
RELEASED_PCM_OWNERS = {
    **{entry[2]: name for name, entry in RELEASED_RECORDINGS.items()},
    **{entry[1]: name for name, entry in MHZ_RELEASED.items()},
    **{entry[2]: name + '-intro' for name, entry in MHZ_RELEASED.items()},
    **{entry[3]: name for name, entry in MHZ_RELEASED.items()},
}
_FLAC_PCM_CACHE = {}


@cache
def _released_flacs():
    # a refreshed inventory can drop the original row as well as rename its recording
    return {path: digest for path, digest in lib.pinned_hashes().items() if path.endswith('.flac')}


def _flac_sample_count(path):
    with path.open('rb') as stream:
        header = stream.read(42)
    if (len(header) < 42 or header[:4] != b'fLaC' or (header[4] & 0x7F) != 0
            or int.from_bytes(header[5:8], 'big') != 34):
        return None
    return int.from_bytes(header[18:26], 'big') & ((1 << 36) - 1)


def _released_flac_pcm(rel_path, flac_digest, sample_count):
    if flac_digest in _FLAC_PCM_CACHE:
        return _FLAC_PCM_CACHE[flac_digest]
    path = lib.PROJECT / rel_path
    if not path.is_file():
        return None
    # skip decoding unless the flac header reports an equal or unknown length
    count = _flac_sample_count(path)
    if count and count != sample_count:
        return None
    if lib.sha(path.read_bytes()) != flac_digest:
        return None
    pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 's16le', '-c:a', 'pcm_s16le', 'pipe:1'],
                         check=True, capture_output=True).stdout
    digest = lib.sha(pcm)
    _FLAC_PCM_CACHE[flac_digest] = digest
    return digest


def _check_released_reuse(name, row, released):
    flac_sha, pcm_sha = row['flacSha256'], row['pcmSha256']
    if name in RELEASED_RECORDINGS:
        exp_flac, _exp_wav, exp_pcm = RELEASED_RECORDINGS[name]
        if flac_sha != exp_flac or pcm_sha != exp_pcm:
            raise ValueError(f'Changed released recording for {name}')
    if (owner := RELEASED_SOURCE_OWNERS.get(flac_sha)) is not None and owner != name:
        raise ValueError(f'{name} reuses the released recording for {owner}')
    if (owner := RELEASED_PCM_OWNERS.get(pcm_sha)) is not None and owner != name:
        raise ValueError(f'{name} reuses the decoded samples for {owner}')
    expected = f'reference/s3k/music-rom/{name}.flac'
    if expected in released and released[expected] != flac_sha:
        raise ValueError(f'Changed released recording for {name}')
    for path, digest in released.items():
        if path == expected:
            continue
        if digest == flac_sha:
            raise ValueError(f'{name} reuses the released recording for {path}')
        if digest not in RELEASED_SOURCE_OWNERS and _released_flac_pcm(path, digest, row.get('sampleCount')) == pcm_sha:
            raise ValueError(f'{name} reuses the decoded samples for {path}')


def _check_engine_reuse(name, row):
    if not CATALOG.is_file():
        return
    for record in json.loads(CATALOG.read_bytes())['sounds']:
        if 'songId' not in record:
            continue
        if record['name'] == name:
            if (record.get('sourceSha256') != row['flacSha256']
                    or record.get('renderStartSample') != row.get('renderStartSample')
                    or record.get('renderEndSample') != row.get('renderEndSample')
                    or record.get('sampleCount') != row.get('sampleCount')):
                raise ValueError(f'Changed engine recording cut for {name}')
            continue
        if record.get('sourceSha256') == row['flacSha256']:
            raise ValueError(f"{name} reuses the engine recording for {record['name']}")
        if record.get('sampleCount') == row['sampleCount']:
            path = lib.PROJECT / record['path']
            if path.is_file() and lib.sha(lib.wav_pcm(path)) == row['pcmSha256']:
                raise ValueError(f"{name} reuses the decoded samples for {record['name']}")


def _check_recording_owners(doc, song, rows):
    # maps sharing a cue reuse its one piece. different pieces must have distinct sources and samples.
    render = song.get('renderPcmSha256')
    if not isinstance(render, str) or not re.fullmatch('[a-f0-9]{64}', render):
        raise ValueError(f"Unverified render digest for {song['name']}")
    if (owner := RELEASED_RENDERS.get(render)) is not None and owner != song['name']:
        raise ValueError(f"{song['name']} reuses the rendered song for {owner}")
    for other in doc['songs']:
        if other['name'] != song['name'] and other.get('renderPcmSha256') == render:
            raise ValueError(f"{song['name']} reuses the rendered song for {other['name']}")
    released = _released_flacs()
    for row in rows:
        name = row['name']
        for key in ('flacSha256', 'pcmSha256'):
            digest = row.get(key)
            if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError(f'Unverified {key} for {name}')
        _check_released_reuse(name, row, released)
        _check_engine_reuse(name, row)
        for other in doc['pieces']:
            if other['name'] != name and (other['flacSha256'] == row['flacSha256']
                                          or other['pcmSha256'] == row['pcmSha256']):
                raise ValueError(f"{name} reuses the recording for {other['name']}")


def _check_knuckles_cut(song, piece, part):
    label, intro_ticks, onset, loop_pass, render_sha = KNUCKLES_SONG
    flac_sha, _wav_sha, start, end, pcm_sha = KNUCKLES_PIECES[part]
    song_meta = (song.get('label'), song.get('introTicks'), song.get('onsetSample'),
                 song.get('loopPass'), song.get('renderPcmSha256'))
    piece_meta = (piece.get('flacSha256'), piece.get('pcmSha256'),
                  piece.get('renderStartSample'), piece.get('renderEndSample'), piece.get('sampleCount'))
    if (song_meta != (label, intro_ticks, onset, loop_pass, render_sha)
            or any(type(song.get(key)) is not int for key in ('introTicks', 'onsetSample', 'loopPass'))
            or piece_meta != (flac_sha, pcm_sha, start, end, end - start)
            or any(type(piece.get(key)) is not int for key in ('renderStartSample', 'renderEndSample', 'sampleCount'))):
        raise ValueError(f"Changed Knuckles cut metadata for {piece['name']}")


def _check_piece_span(song, piece, name, part):
    start, end, count = piece.get('renderStartSample'), piece.get('renderEndSample'), piece.get('sampleCount')
    total = song.get('renderSamples')
    if (not all(type(n) is int for n in (start, end, count, total)) or end - start != count
            or not 0 <= start < end <= total):
        raise ValueError(f'Invalid recording span for {name}')
    onset = song.get('onsetSample')
    if type(onset) is not int or onset < 0:
        raise ValueError(f'Wrong onset for {name}')
    if part == 'loop':
        passes = song.get('passSamples')
        selected = song.get('loopPass')
        if (not isinstance(passes, dict) or type(selected) is not int or selected < 1
                or any(type(passes.get(str(i))) is not int or passes[str(i)] < 1 for i in range(1, selected + 1))
                or count != passes[str(selected)]):
            raise ValueError(f'Unmeasured loop for {name}')
        first = start - sum(passes[str(i)] for i in range(1, selected))
        if first != (lib.rom_music_piece(name + '-intro')['renderEndSample'] if song['introTicks'] else onset):
            raise ValueError(f'Wrong loop boundary for {name}')
    elif start != onset:
        raise ValueError(f'Wrong onset for {name}')


def _piece_metadata(song, name, part):
    piece = lib.rom_music_piece(name)
    if (piece['path'] != name + '.flac' or piece['part'] != part
            or piece['songId'] != song['songId'] or piece['label'] != song['label']):
        raise ValueError(f'Wrong recording identity for {name}')
    if song['name'] == 'knuckles':
        _check_knuckles_cut(song, piece, part)
    _check_piece_span(song, piece, name, part)
    return piece


def _song_parts(name, *, allow_absent=False):
    doc = lib.rom_music()
    if doc['rom']['skdisasmCommit'] != lib.COMMIT:
        raise ValueError('Music catalog references a different skdisasm revision')
    if allow_absent and _recording_absent(doc, name):
        return None, []
    kind = 'once' if name in ONCE else 'loop'
    song = lib.rom_music_song(doc, name, SK_SONGS[name], kind)
    parts = [(name, kind)]
    if kind == 'loop':
        if type(song['introTicks']) is not int or song['introTicks'] < 0:
            raise ValueError(f'Unknown intro for {name}')
        if song['introTicks']:
            parts.insert(0, (name + '-intro', 'intro'))
    names = {name, name + '-intro'}
    rows = [row for row in doc['pieces'] if row['name'].lower() in names
            or row['songId'].lower().removeprefix('$') == SK_SONGS[name]]
    if sorted(row['name'] for row in rows) != sorted(piece for piece, _ in parts):
        raise ValueError(f'Incomplete or conflicting pieces for {name}')
    _check_recording_owners(doc, song, [_piece_metadata(song, piece, part) for piece, part in parts])
    return song, parts


def _check_piece(song, name, part):
    piece = _piece_metadata(song, name, part)
    path = lib.MUSIC_ROM / piece['path']
    if path.resolve() != path:
        raise ValueError(f'Unexpected recording path for {name}')
    if path.stat().st_size != piece['flacBytes'] or lib.sha(path.read_bytes()) != piece['flacSha256']:
        raise ValueError(f'Changed source recording for {name}')
    check_format(path, 'flac')
    return piece


def _verified_record(name, output):
    song, parts = _song_parts(name.removesuffix('-intro'))
    part = dict(parts)[name]
    piece = _check_piece(song, name, part)
    path = output / (name + '.wav')
    record = lib.rom_music_record(name, path)
    pcm = lib.wav_pcm(path)
    if len(pcm) != piece['sampleCount'] * 4 or lib.sha(pcm) != piece['pcmSha256']:
        raise ValueError(f'Changed decoded length or samples for {name}')
    if record['sampleCount'] != piece['sampleCount'] or record['sampleRate'] != 44100:
        raise ValueError(f'Wrong output length or rate for {name}')
    if song['name'] == 'knuckles' and record['sha256'] != KNUCKLES_PIECES[part][1]:
        raise ValueError(f'Changed output recording for {name}')
    if output != SOUNDS and lib.ZONE.name != 'mushroom-hill':
        record['hasIntro'] = len(parts) > 1
        record['pcmSha256'] = piece['pcmSha256']
    return record


# the shared moves use the same recordings as the existing engine. character & unleashed sounds come from their catalogs
SK_EFFECTS = {
    '33': 'ring', '35': 'death', '36': 'skid', '39': 'splash', '3C': 'roll', '3D': 'break', '3E': 'fire-shield',
    '3F': 'bubble-shield', '41': 'lightning-shield', '43': 'fire-attack', '44': 'bubble-attack', '45': 'electric-attack',
    '4D': 'projectile', '4E': 'boss-explosion', '52': 'spike-move', '58': 'fan-latch', '5B': 'switch',
    '63': 'checkpoint', '6E': 'boss-hit', '6F': 'rumble-2', '7E': 'ground-slide',
    '9F': 'super-transform', 'AB': 'spindash', 'B0': 'register', 'B1': 'spring', 'B3': 'big-ring',
    'B4': 'explode', 'B6': 'dash', 'B8': 'signpost', 'B9': 'ring-loss', 'DB': 'water-skid',
}


def verify_rips(ids):
    pinned = lib.pinned_hashes()
    archive = lib.REF / 'sonic3-sfx-mr-lange-396157.zip'
    missing = [ident for ident in ids if lib.rel(lib.SFX / f'S3K_{ident}.wav') not in pinned]
    if missing:
        if not archive.is_file() or lib.sha(archive.read_bytes()) != lib.SFX_ARCHIVE_SHA256:
            raise ValueError(f'No verified source for sound effects {missing}')
        with zipfile.ZipFile(archive) as source:
            for ident in missing:
                file = f'S3K_{ident}.wav'
                pinned[lib.rel(lib.SFX / file)] = lib.sha(source.read('Sonic 3K/' + file))
    for ident in ids:
        path = lib.SFX / f'S3K_{ident}.wav'
        if lib.sha(path.read_bytes()) != pinned[lib.rel(path)]:
            raise ValueError(f'Changed effect recording for {ident}')
        with wave.open(str(path), 'rb') as audio:
            frames = audio.getnframes()
            if ((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (44100, 2, 2)
                    or not frames or len(audio.readframes(frames)) != frames * 4):
                raise ValueError(f'Invalid sample format or length for {ident}')


def _sk_sounds(groups):
    held = {}
    for group in groups:
        if group is not lib.CATALOG and 'missingMusic' in group:
            raise ValueError('Unexpected per-map missing music marker')
        for sound in group['sounds']:
            name = sound['name']
            previous = held.setdefault(name, sound)
            if previous is not sound and json.dumps(previous, sort_keys=True) != json.dumps(sound, sort_keys=True):
                raise ValueError(f'Conflicting sound records for {name}')
            if name != 'ring' and 'missingMusic' in sound:
                raise ValueError(f'Unexpected missing music marker on {name}')
    return held


def _check_markers(held, missing):
    for record in (lib.CATALOG, held.get('ring', {})):
        if ('missingMusic' in record) != bool(missing) or record.get('missingMusic', []) != missing:
            raise ValueError(f'Inconsistent missing music for {lib.ZONE.name}: expected {missing}')


def _check_effect(record, ident):
    path = lib.SFX / f'S3K_{ident}.wav'
    expected = lib.sound_record(record['name'], path, path, {'soundTestId': ident})
    if any(record.get(key) != value for key, value in expected.items()):
        raise ValueError(f"Conflicting recording for {record['name']}")


def check_effects(held, effects):
    """Check each intake name separately, including two names for the same rip."""
    if missing := effects.keys() - held.keys():
        raise ValueError(f'Missing effects for {lib.ZONE.name}: {sorted(missing)}')
    verify_rips(set(effects.values()))
    for name, ident in effects.items():
        _check_effect(held[name], ident)


def add_effects(effects):
    verify_rips(effects)
    held = _sk_sounds(lib.map_catalogs())
    _check_markers(held, [])
    for ident, name in effects.items():
        if name in held:
            _check_effect(held[name], ident)
            continue
        path = lib.SFX / f'S3K_{ident}.wav'
        held[name] = lib.sound_record(name, path, path, {'soundTestId': ident})
        lib.CATALOG['sounds'].append(held[name])
    return held


def _sk_plan(zone_id):
    tracks = {name: 1 for name in SK_EXTRA.get(zone_id, ())}
    for entry in SK_MAPS[zone_id]:
        if entry['audio'] not in MUSIC and zone_id != 'mushroom-hill':
            tracks.setdefault(entry['audio'], entry['act'])
    allow_absent = zone_id != 'mushroom-hill' and os.environ.get('MSIS3_SK_INCOMPLETE_AUDIO') == '1'
    pieces, missing = {}, []
    for name, act in tracks.items():
        song, parts = _song_parts(name, allow_absent=allow_absent)
        if not parts:
            for piece in (name, name + '-intro'):
                if (lib.ZONE / 'assets/sounds' / (piece + '.wav')).exists(follow_symlinks=False):
                    raise ValueError(f'Unexpected decoded recording for {piece}')
            missing.append(name)
        for piece, part in parts:
            pieces[piece] = (act, song, part, len(parts) > 1)
    if missing:
        sources = json.loads(CATALOG.read_bytes())['sources']
        pinned = [source['sha256'] for source in sources if source['id'] == 'rom-music']
        if pinned != [lib.rom_music_provenance()['sha256']]:
            raise ValueError('Development music inventory differs from the supplied recordings')
    return pieces, sorted(missing)


def _check_music_names(held, expected):
    actual = {name for name, sound in held.items() if name.removesuffix('-intro') in SK_SONGS
              or 'songId' in sound or 'sourceProvenance' in sound or 'recordingPcmSha256' in sound}
    if actual != set(expected):
        raise ValueError(f'Missing or unexpected music records: {sorted(actual ^ set(expected))}')


def _check_cut(record, expected):
    name = record['name']
    conflicting = (('renderStartSample', 'renderEndSample') if 'recordingPcmSha256' in expected else
                   ('recordingPcmSha256', 'recordingStartSample', 'recordingEndSample'))
    if any(key in record for key in conflicting):
        raise ValueError(f'Conflicting recording spans for {name}')
    loop = expected['part'] == 'loop'
    count = expected['sampleCount']
    fields = {
        **expected, 'path': lib.rel(lib.ZONE / 'assets/sounds' / (name + '.wav')),
        'sampleRate': 44100, 'channels': 2, 'loop': loop,
        'loopStartSample': 0 if loop else None, 'loopEndSample': count if loop else None,
    }
    for key, value in fields.items():
        if key not in record or type(record[key]) is not type(value) or record[key] != value:
            raise ValueError(f'Changed {key} for {name}')


def _check_mhz_cuts(held, recordings):
    pieces = set()
    for entry in SK_MAPS['mushroom-hill']:
        name = entry['audio']
        recording = recordings[name]
        start = recording['loopStart']
        for piece, part, first, count in ((name + '-intro', 'intro', 0, start), (name, 'loop', start, recording['period'])):
            if piece not in held:
                raise ValueError(f'Missing recording for {piece}')
            _check_cut(held[piece], {
                'part': part, 'songId': recording['songId'], 'songLabel': recording['songLabel'],
                'sourcePath': 'reference/mushroom-hill/audio/' + recording['file'], 'sourceSha256': recording['sha256'],
                'recordingPcmSha256': recording['pcmSha256'], 'sampleCount': count,
                'recordingStartSample': first, 'recordingEndSample': first + count,
            })
            pieces.add(piece)
    return pieces


def _rom_cut(piece, has_intro):
    return {
        'part': piece['part'], 'songId': piece['songId'], 'songLabel': piece['label'],
        'sourcePath': lib.rel(lib.MUSIC_ROM / piece['path']), 'sourceSha256': piece['flacSha256'],
        'sourceProvenance': lib.rel(lib.MUSIC_ROM / 'music-rom.json'), 'sampleCount': piece['sampleCount'],
        'renderStartSample': piece['renderStartSample'], 'renderEndSample': piece['renderEndSample'],
        'hasIntro': has_intro, 'pcmSha256': piece['pcmSha256'],
    }


def _engine_music_source():
    # carry the verified cuts for newly supplied songs into stages without music-rom.json
    source = lib.rom_music_provenance()
    _song_parts('knuckles')
    pieces = {}
    for name in sorted(SK_SONGS):
        if name in MUSIC or name == 'knuckles' or name.startswith('mushroom-hill-'):
            continue
        song, parts = _song_parts(name, allow_absent=True)
        for piece, part in parts:
            metadata = _check_piece(song, piece, part)
            _check_decoded(metadata)
            pieces[piece] = _rom_cut(metadata, len(parts) > 1)
    if pieces:
        source['skPieces'] = pieces
    return source


def check_sk_refresh(groups):
    """Rebuild the expected inventory from the supplied recordings before refreshing any receipts."""
    zone_id = lib.ZONE.name
    held = _sk_sounds(groups)
    if zone_id == 'mushroom-hill' or os.environ.get('MSIS3_SK_INCOMPLETE_AUDIO') != '1':
        _check_markers(held, [])
    pieces, missing = _sk_plan(zone_id)
    _check_markers(held, missing)
    module = lib.load_module(lib.ZONE / 'intake/intake_audio.py')
    if zone_id == 'mushroom-hill':
        check_effects(held, module.required_effects())
        recorded = _check_mhz_cuts(held, module.RECORDINGS)
    else:
        recorded = set()
        effects = {**SK_EFFECTS, **module.SFX}
        if held.get('ring', {}).get('requiredEffects') != effects:
            raise ValueError(f'Missing or inconsistent effect inventory for {zone_id}')
        check_effects(held, {name: ident for ident, name in effects.items()})
    _check_music_names(held, pieces.keys() | recorded)
    for name, (_, song, part, has_intro) in pieces.items():
        piece = _check_piece(song, name, part)
        _check_decoded(piece)
        expected = _rom_cut(piece, has_intro)
        if song['name'] == 'knuckles':
            expected['sha256'] = KNUCKLES_PIECES[part][1]
        if zone_id == 'mushroom-hill':
            # the original catalog omits both fields. reject contradictions when they're present.
            for key in ('hasIntro', 'pcmSha256'):
                if key not in held[name]:
                    del expected[key]
        _check_cut(held[name], expected)


def prepare_sk_audio(zone_id, effects, extra=()):
    """Admit each distinct recording once, including tracks reached by cutscene or boss events."""
    if lib.ZONE.name != zone_id or tuple(extra) != SK_EXTRA.get(zone_id, ()):
        raise ValueError(f'Wrong intake or extra music for {zone_id}')
    groups = lib.map_catalogs()
    held = _sk_sounds(groups)
    _check_markers(held, [])
    _check_music_names(held, ())
    pieces, missing = _sk_plan(zone_id)
    output = lib.ZONE / 'assets/sounds'
    output.mkdir(parents=True, exist_ok=True)
    for piece, (act, *_) in pieces.items():
        groups[act - 1]['sounds'].append(_verified_record(piece, output))
    # composition receives only the flattened sounds. ring ($33) is verified even with no act music
    inventory = {**SK_EFFECTS, **effects}
    add_effects(inventory)
    if missing:
        lib.CATALOG['missingMusic'] = missing
    for group in groups:
        for sound in group['sounds']:
            if sound['name'] == 'ring':
                sound['requiredEffects'] = inventory
                if missing:
                    sound['missingMusic'] = missing


# the 2x2-tile lives piece of the hud's first frame decoded from art on palette's line 0 w/ index 0 transparent: its
# png & the piece's index in the frame (tools/media/prepare-knuckles-assets.py decodes his icon through it too)
def lives_piece(art_path, palette_path):
    frames, _ = lib.mapping_frames(HUD_MAP)
    pieces = [piece for piece in frames[0] if (piece[2] << 8 | piece[3]) & 0x7FF == ICON_TILE]
    assert len(pieces) == 1 and pieces[0][1] == 5 and not pieces[0][2] & 0x60, pieces
    art = bytes(ICON_TILE * 32) + lib.decompress(art_path)
    width, height, pixels, _ = lib.render_mapping(art, pieces)
    assert (width, height) == (16, 16) and max(pixels) < 16
    return lib.png_bytes(width, height, pixels, lib.genesis_rgb(lib.source(palette_path)[:32])), frames[0].index(pieces[0])


# a character's life icon on Pal_SonicTails line 0 as (width, height, png bytes, the piece's index in the frame), for
# tools/media/prepare-tails-assets.py
def render_life_icon(icon_art):
    payload, piece = lives_piece(icon_art, lib.SONIC_PALETTE)
    return 16, 16, payload, piece


# sonic's life icon, on SonicAndTails.bin's line 0
def life_icon(catalog):
    payload, piece = lives_piece(ICON_ART, lib.SONIC_PALETTE)
    width = height = 16
    path = ART / 'hydro-life-icon.png'
    lib.write_atomic(path, payload)
    catalog['hud'].append({'name': 'hydro-life-icon', 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': {'x': width // 2, 'y': height // 2}, 'sha256': lib.sha(payload), 'bytes': len(payload), 'kind': 'life-icon', 'paletteLine': 0, 'sourceArt': ICON_ART, 'sourceMapping': HUD_MAP, 'sourceMappingFrame': 0, 'sourcePiece': piece, 'sourcePalette': lib.SONIC_PALETTE, 'sourceRoutine': 'sonic3k.asm:ArtTile_PlayerLifeIcon (ArtTile_Ring+$E+$10A) / PLC ArtNem_SonicLifeIcon', 'transformation': 'nemesis decode; the hud lives piece (2x2 tiles, column-major) on palette line 0 of SonicAndTails.bin; index 0 transparent; native 16x16'})


# Obj_AirCountdown's mapping frames (Map_Bubbler, sonic's palette line 0 as every zone loads it), dry: a zone w/ water
# recolours them by its water line 0 (engine/presentation/stage.py wet_recolour), which maps each line 0 colour exactly
def air_countdown(catalog):
    frames, _ = lib.mapping_frames(BUBBLER_MAP, 'Map_Bubbler_')
    bubbles, countdown = lib.decompress(BUBBLES_ART), lib.source(COUNTDOWN_ART)
    assert len(countdown) == 10 * COUNTDOWN_FRAME_BYTES and len(bubbles) <= COUNTDOWN_TILE * 32
    palette = lib.genesis_rgb(lib.source(lib.SONIC_PALETTE)[:32])
    for frame in AIR_FRAMES:
        art, source = bubbles, BUBBLES_ART
        if frame >= 9:
            loaded = countdown[(frame - 9) * COUNTDOWN_FRAME_BYTES:(frame - 8) * COUNTDOWN_FRAME_BYTES]
            art, source = bubbles + bytes(COUNTDOWN_TILE * 32 - len(bubbles)) + loaded, COUNTDOWN_ART
        width, height, pixels, pivot = lib.render_mapping(art, frames[frame])
        assert max(pixels) < 16
        payload = lib.png_bytes(width, height, pixels, palette)
        name = f'air-countdown-{frame}'
        path = ART / (name + '.png')
        lib.write_atomic(path, payload)
        catalog['air'].append({'name': name, 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': pivot, 'sha256': lib.sha(payload), 'bytes': len(payload), 'kind': 'air-countdown', 'frame': frame, 'paletteLine': 0, 'sourceArt': source, 'sourceMapping': BUBBLER_MAP, 'sourceMappingFrame': frame, 'sourcePalette': lib.SONIC_PALETTE, 'sourceRoutine': 'sonic3k.asm:Obj_AirCountdown / Ani_AirCountdown' + (' / AirCountdown_Load_Art (ArtUnc_AirCountdown frame ' + str(frame - 9) + ' at ArtTile_DashDust)' if frame >= 9 else ''), 'transformation': 'nemesis decode' + (' plus the uncompressed countdown frame\'s six tiles at tile $384' if frame >= 9 else '') + '; Map_Bubbler frame on palette line 0 of SonicAndTails.bin; index 0 transparent; native size'})


def sfx_record(sound_id, name):
    original, out = lib.SFX / f'S3K_{sound_id}.wav', SOUNDS / f'{name}.wav'
    lib.write_atomic(out, original.read_bytes())
    return lib.sound_record(name, out, original, {'soundTestId': sound_id, 'transformation': 'byte-identical copy of original rip'})


def main():
    catalog = {'schemaVersion': 1, 'hud': [], 'air': [], 'sounds': [], 'sources': []}
    # checked before a rip is copied into the game's assets
    effects = {**SFX, **CHARACTER_SFX}
    verify_rips(effects)
    rips = lib.sfx_provenance([{'sourcePath': lib.rel(lib.SFX / f'S3K_{sound_id}.wav')} for sound_id in effects])
    life_icon(catalog)
    air_countdown(catalog)
    catalog['sounds'] = [_verified_record(name, SOUNDS) for name in MUSIC]
    catalog['sounds'] += [sfx_record(sound_id, name) for sound_id, name in effects.items()]
    catalog['sources'] = [{'id': 'skdisasm', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT, 'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors', 'records': list(lib.SOURCES.values())}, {'id': 'rom-music', **_engine_music_source(), 'credit': 'SEGA / Sonic Team / Sega Technical Institute; rendered from the lock-on ROM'}, {'id': 'sonic3-sfx', **rips, 'credit': 'SEGA / Sonic Team; ripped by Mr Lange'}]
    names = [record['name'] for record in catalog['hud'] + catalog['air'] + catalog['sounds']]
    assert len(set(names)) == len(names)
    catalog['toolVersions'] = lib.tool_versions()
    lib.write_atomic(CATALOG, (json.dumps(catalog, indent=2) + '\n').encode())
    print({'hud': len(catalog['hud']), 'air': len(catalog['air']), 'sounds': {record['name']: record['sampleCount'] for record in catalog['sounds']}})


def _check_decoded(piece):
    pcm = lib.rom_music_pcm(piece)
    if len(pcm) != piece['sampleCount'] * 4 or lib.sha(pcm) != piece['pcmSha256']:
        raise ValueError(f"Changed decoded recording for {piece['name']}")


def check_sk_audio():
    """Verify source recordings and measured cuts without writing any assets."""
    missing = []
    effects = {*SK_EFFECTS, *CHARACTER_SFX, 'BA', 'BB'}
    for zone in SK_MAPS:
        module = lib.load_module(lib.PROJECT / 'zones' / zone / 'intake/intake_audio.py')
        effects.update(module.SFX)
        if zone == 'mushroom-hill':
            effects.update(module.object_effect_ids())
            for name in module.TRACKS.values():
                try:
                    path, recording = module._recording(name)
                    module._check_seams(name, path, recording)
                except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
                    missing.append(f'{name}: {error}')
    verify_rips(effects)
    for name in SK_SONGS:
        if name.startswith('mushroom-hill-') or name == 'drowning':
            continue
        try:
            song, parts = _song_parts(name)
            for piece, part in parts:
                _check_decoded(_check_piece(song, piece, part))
        except (AssertionError, KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
            missing.append(f'{name}: {error}')
    if missing:
        raise SystemExit('Blocked lock-on recordings:\n' + '\n'.join(missing))
    print(f'Checked {len(SK_SONGS) - 1} lock-on songs and {len(effects)} effects. Audible seams need playback review.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-sk-audio', action='store_true', help='verify local lock-on source audio without writing')
    if parser.parse_args().check_sk_audio:
        check_sk_audio()
    else:
        main()
