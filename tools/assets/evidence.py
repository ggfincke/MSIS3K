# tools/assets/evidence.py
# check lock-on map inventories and the selected private candidate inputs against their owners

import ast
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import wave

if __package__:
    from . import catalog
else:
    import catalog
    # use the validator's own codecs even when checking a different stage or a candidate overlay
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

COMMIT = '044fa46725c71187399e13f5ddb70e11d32dc024'
REPOSITORY = 'https://github.com/sonicretro/skdisasm'
DECODER = ('engine/maps.json', 'tools/media/decode-level.py', 'tools/media/skdisasm_source.py', 'tools/media/s3k_codec.py')
SK_RECORDS = 'scratch_edition/sk/records/'
SK_MEDIA = 'scratch_edition/sk/media/'
ENDING_OWNER = 'tools/media/prepare-endings.py'
AUDIO_SPEC_PATH = 'engine/presentation/audio.py'
ENGINE_CATALOG = 'assets/engine-catalog.json'
MUSIC_ROM_PATH = 'reference/s3k/music-rom/music-rom.json'
MHZ_AUDIO_TABLE = 'reference/regeneration/zones/mushroom-hill/intake/intake_audio.py.json'
AUDIO_CONSTANTS = (
    'JINGLES', 'DROWNING', 'ENGINE_INTROS', 'CHARACTER_EFFECTS',
    'SK_BOSSES', 'SK_PHASES', 'SK_MUSIC_IDS', 'SK_ROM_DIGEST', 'SK_ENGINE_MUSIC',
    'SK_UNAVAILABLE', 'KNUCKLES_PIECES', 'MHZ_RECORDINGS', 'RELEASED_RECORDINGS', 'SK_EFFECT_PINS',
)
ADMITTED_CUT_FIELDS = (
    'part', 'songId', 'songLabel', 'sourcePath', 'sourceSha256', 'sourceProvenance',
    'sampleCount', 'renderStartSample', 'renderEndSample', 'hasIntro', 'pcmSha256',
)
TERMINAL = ('sky-sanctuary', 'death-egg', 'doomsday')
ENDING_FRAMES = {
    'sonic', 'tails', 'knuckles', 'emerald', 'plane', 'pilot-tails', 'pilot-sonic', 'coast', 'sea', 'island', 'stars',
    'pose-sonic', 'pose-super-sonic', 'pose-tails', 'pose-knuckles', 'end', 'retry', 'knuckles-complete',
    *(f'{name}-{i}' for name, indices in (('prop', range(2, 6)), ('pelican', (2, 3)), ('credit', range(23)),
                                         ('eggman', (0, 1)), ('egg-robo', (0, 1))) for i in indices),
}
# sorted path -> [bytes, sha256] for the 43 native ending inputs, including the shared SSZ2 landscape
ENDING_PIN = 'ada04074d08c3e686eca6aad6892cd74e79a96bebe9f12ecb6b3b661eb3e85be'
# sha256 of the complete ordered source records for each source row at COMMIT, including both assembly tables
SOURCE_PINS = {
    8: 'bff47ef63aa586abd9ba601d5e70678e34e233f680ee281fe12347ca41103ec4',
    9: '84cebf749da0130da1a9c11ee04a95f93e9d74c80653d59a3daa9be40ef0243d',
    14: '1ba290ddcd4ba5c12e24387134631b68e71337b40477918bc84c755d7e262c3a',
    15: '1ba290ddcd4ba5c12e24387134631b68e71337b40477918bc84c755d7e262c3a',
    16: '8933f9b67430b4c2fad78d102673b0623055847552d101805734f453ba48878b',
    17: 'ab5be329cc7e32852a43ea846b415bb2f6ad36412f7c8c1018107ce053fe1054',
    18: 'f3adefacbac7646f55ceb7dbfcdb8b5aa49adc158c9daf92381fe51cebde9727',
    19: '9e62e8fd83090a1fd86d8fe635a802038c52bce0df83c1d58ee43103da97bcfa',
    20: '81f57831e721ff82ee341809b205a8c3f2ca2b5b70c1db7adaa523d55f85889b',
    21: '832bd913a27ae09cd66712c3232a9df64d3e392294970c4c9089ceb2ccc318b6',
    22: '3696a3fa6dbf2ad529531ba22afce12553f1d5d1a451325ec80178507e32687a',
    23: '99f7181e551f1c81e38172678d713a39ae37a9ecb7456d3542441dda55aca691',
    24: 'e681dd666cd4b38baef2e94abb953436f578fbbff31f002a699fcdb3f8ccdb25',
    27: '1f241a2999444f5fa5d07c8d6762674506e9603bc4a9833c358da78cc4b0cc04',
    44: '0b0645d642b29d4fe9ecc17c74db9e7759c5823b9ffa42c06415a66559ba1515',
    45: 'b2ddf0d3ea7bb385696c1cf64f1057eb6af51a536f19f80bbe619993f74513e8',
    46: '555dda750b5c8652cb6be7af13234321835d06c7289f55dda0775d112a058544',
}
# sorted output paths relative to each act from the pinned decode, including optional palettes and art banks
DECODED_PATH_PINS = {
    8: '7b7e2482b413e65685eadf199be740c3ffd3d6c05c2a63d71a0832616daf8d6a',
    9: 'a8166369300e99fc3ebe6d46db33a9d86b5879de75d1212d63a463da54e4adda',
    14: 'f272279736afd4afba5aa00b6d19f71eb5791ae4f23cf64db4ff5f4c7054f5ce',
    15: '59c5545ee2f1e6cfb08454a387fbccc9a5327f2b4e53ecb314232077bcb4316f',
    16: '744ec49f7144e30a86788dcf7f9fdbc826043290066b276c7dc66874c984343f',
    17: '365ac718715ba55c2b116e1eabd39b0730194204fa8e3324164f782b7bbec9fc',
    18: 'c7bf25eecd0e2104f8b55c2a620eebec7ed226dc215dbaf570e447cd1757541b',
    19: '7868b60d81e7839c56a94ad7d20c0fee7ad94cede9fe46f440c062578beac255',
    20: '07341fc1283f4826bf1aa73c4a4ecaddb552ba0bdc67d5f70de07e8815e2fd08',
    21: 'de3f7076860e202777a7c2aa402750d96e34e63ac53fed2198116a1a713e555f',
    22: '6b835c7699f1762b6a03f2c9c5e8acc538cbb58b0320f322095248644ad265d1',
    23: '85e2a82be232e02bef850c0edfe1445eb9dba7a37fec6896920fc08b82731ab7',
    24: 'e581067f4bdee6e8db121657126f81aca093e77e9afa3d6240164e9ba1a47aaa',
    27: '315f2044127aa7a073024448b080357695464f28524ad17589938de185156ad3',
    44: 'a7428160959ea263342c51ff292f28d8b402b56cc6992c1047d3487fffdd42a4',
    45: '92608ede3b05b06f079524a6ecc860ffc17162da377164a0b826d62dbf8c2fb1',
    46: '19cca6ec225599525ee184bcd8b99ee03889889b2fa2088e39f524c246b78419',
}
# sorted source paths read by the art intakes, including banks without individual catalog references
INTAKE_PATH_PINS = {
    'mushroom-hill': '64f388a66dac108ae3f2f472b4b573c89e994d1a3d5e21629bae3b4590f9c7a5',
    'flying-battery': '54e169a4fc504426e1a7e64180e00e983d16d1c4940ee05d665c48fe76842077',
    'sandopolis': 'b83e62f16ad9d8b9a6a44eccdaba3409f8def1b5ea1275af5e5a8fc7bb2f66f1',
    'lava-reef': '746ac33c5e61a3bbaea41081d279ff2f691426544d225666a82589f8f723d04e',
    'hidden-palace': '9230aacb797e7f74fadfd73268a5a3779e4b0d3e334c2e176a58296c8607f547',
    'sky-sanctuary': 'e25284e1d9bb88a63790313e687e6bf6845e5f666b21e8ac4ad022e07e4e996e',
    'death-egg': '5d3b4a0dafdc4a30a04986c443603323632bebcf5107c5bce87ee8652956fa0d',
    'doomsday': '45a64b52b80820064384b76b347b49bfc039493f3e38f3219d2ab3f51bc65d16',
}
BIRD_SOURCES = {
    'sourceArt': 'General/Sprites/Tails/Art/Super Tails birds.kosm',
    'sourceMapping': 'General/Sprites/Tails/Map - Super Tails birds.asm',
    'sourcePalette': 'General/Sprites/Sonic/Palettes/SonicAndTails.bin',
}
# two mapped poses followed by their vertical flips in death egg
BIRD_RGBA = (
    '0ccffdc13d9d003f805dd6c0ebe24318fb208a61b02d9e3f3f1e2bca33731b1d',
    '2c55802dc73e27d254fba8f62fdba3ff4ae30b238b401b8c47781c7f3e63e043',
    '096cb7cdf915f401247bd91171acce98e82de49801a71bd155b77bc43438a961',
    'd5edfdb5ddcc5bcec249b60e3f8e4cdf4e0ea4feee5b40f16ea97f90f237762f',
)
# pin the indexed files emitted by s3k_assets as well as their declared rgba identities
BIRD_PNG = (
    '0086064834e0726ad29b2708530bc103687be86c7c430865b0465ccc5b281c4d',
    '5d6cb304c551712e7690d8d7d2e0e0e1d59f0294ae22dbe5e2cd7618905aa18a',
    '95516f997ad778408dab7a916b263f84d7b3ed853529d1238a121f6adfd07c8e',
    '34ce3e619553d6e7023d7cee96cec62896d6eb58e14660e6bf40378bd11b0e66',
)
# the reviewed module reads originalPath via readFile(resolve(root, originalPath)) before extracting the frames
SPINDASH_PIN = 'f41c74563b87801be4efb1735264fd8a59658591976f7067550f73285b02ddf2'
# shared mappings, animals and dynamic sprite banks, including the three inputs shared by all bird intakes
INTAKE_PINS = {
    'General/Sprites/Dash Dust/Dash Dust.unc': (5952, '0f5941c307d92aff3efd443754f3e77389178c40805d3fba38c3477c15adce07'),
    'General/Sprites/Dash Dust/DPLC - Dash Dust.asm': (2061, '29885a9ef1c90e919cf729dede0b643b34214aec6c8ee74a3486ab68ef07c7b9'),
    'General/Sprites/Dash Dust/Map - Dash Dust.asm': (2226, '039e2b31f8ecb5f13c055e405f7e07db02f1805a8fa7c9438c1a683963224311'),
    BIRD_SOURCES['sourceArt']: (338, '3bc8c28722eb5ad2276e8afe2088ab0543d3f8a1886325f447638bfc3763c1f5'),
    BIRD_SOURCES['sourceMapping']: (311, '9a56e1f5e2d848b962fdac2eb7f1052250c40a4ec7d2840d1940dc42d6995650'),
    BIRD_SOURCES['sourcePalette']: (64, '8d7d244bd1652e4f39806575a6a35f99ae2c533b325eed8441c95c9c79336db1'),
    'General/Sprites/Animals/Blue Flicky.nem': (306, 'e3e4572be9a6e7ac699b606a0f75705bca16bf976b1eda75d2e1151b90022863'),
    'General/Sprites/Animals/Chicken.nem': (334, '608d69d11e77557dd9984669a98db7cb18346dedbe25e45b05ba6eafaefc65ee'),
    'General/Sprites/Animals/Map - Animals 1.asm': (279, 'aa3184a7b4c2432987fc4449c44057acda7f7114bc4ffacffb118b84b3836315'),
    'General/Sprites/Animals/Map - Animals 2.asm': (279, '676cfa7bece84136c125f6a9f39b0573c1f167cdc8d8df446a005b2ce929f9b0'),
    'General/Sprites/Animals/Map - Animals 3.asm': (279, '7fe2dc393aaedd6f91baa2f3e1f27fb25738961a95b299f13011486fa950fc77'),
    'General/Sprites/Animals/Map - Animals 4.asm': (279, '63d1ebc0fc0ace65c811a77782579fc77aac79bf237dc404992171b625e96c70'),
    'General/Sprites/Animals/Map - Animals 5.asm': (279, '412975e9953d1a679574c317106867eae078c366bc0998a9d62d361064a2b988'),
    'General/Sprites/Animals/Penguin.nem': (338, '6cb62cd19b1e53b096aadcc04a43626816d7a964799cc42a6d95dd6a605b4b52'),
    'General/Sprites/Animals/Pig.nem': (332, '548339e657387388a6c92e0f0c8686cd6740dce3d0e7ad492836df3694acebbe'),
    'General/Sprites/Animals/Rabbit.nem': (340, '418210a3481e3338b856b67c91d694e593a3ca7931b6928f21b9670d13c9feea'),
    'General/Sprites/Animals/Seal.nem': (284, 'c0fa5d208c18a573e6eda93339e72215c450bf842f7d82494069b44761e67fb8'),
    'General/Sprites/Animals/Squirrel.nem': (350, 'a50fb5ab5d28c52af0373f6adaca7a9b56b99c86f24268e6c69f5992ec328378'),
    'General/Sprites/Blaster/Map - Blaster.asm': (1323, '7a880017f57be7719f32582cb6d539cc28b83d020bda4b14347f8bf27d09c156'),
    'General/Sprites/Chainspike/Map - Chainspike.asm': (1330, '9d8bd5bb4777cb8f94ee40519fdd3e10dbf88e31b2086f2c5f5be288f1e16154'),
    'General/Sprites/Fireworm/DPLC - Fireworm.asm': (276, '326403c69f66e50c164897027125669ab929d065254cec88581f5405a5c5f496'),
    'General/Sprites/Fireworm/Fireworm.unc': (896, '1d188612756977e7d4c77f1218f752cf3b0c8bf81650c888d350783817a90c86'),
    'General/Sprites/Fireworm/Map - Fireworm Segments.asm': (754, '8a08f49815e3b248b7200db72034748f34beea61c5ff1f6bb83ef6b5aefc6494'),
    'General/Sprites/Fireworm/Map - Fireworm.asm': (367, '3c46c0c794a80818c09dba7ff8d5c7ff219f69a6b59fb7d6e5451e83d92344f1'),
    'General/Sprites/Iwamodoki/Map - Iwamodoki.asm': (1276, 'e388eb760c888db6c1d00a8742bf07735aaf7caac5e3c39ae69758efe76624b4'),
    'General/Sprites/Mecha Sonic/DPLC - Mecha Sonic.asm': (2420, 'f96c1f74607f59525f0eadbae3153165b056e24bddd323e79a544bb3ebdd15a3'),
    'General/Sprites/Mecha Sonic/Map - Mecha Sonic Extra.asm': (4455, 'd22006446217e893d3c21b7fd6673fe98c1fab07febf417bc1d5044fe1e33eea'),
    'General/Sprites/Mecha Sonic/Map - Mecha Sonic Head.asm': (152, 'f8a872cc3a4ad475bd3862f1d0a3d59f31128eadfd09c50b7fe2bc45dffd7925'),
    'General/Sprites/Mecha Sonic/Map - Mecha Sonic Pieces.asm': (1559, '2333bc7bb2331e20af46e91bbb16015b52a205b7bc337c4b6c2485e448ed2cff'),
    'General/Sprites/Mecha Sonic/Map - Mecha Sonic.asm': (4557, '37ca3246a2d150ecd16cc7b46dc36c4d994a7d305533596ea541fcbb8494f9eb'),
    'General/Sprites/Mecha Sonic/Mecha Sonic Extra Art.kosm': (1410, 'e8fe6b8d0e1b8c3842679827309dd8db81218cd7cc3c7362ba25fd8fbea671ce'),
    'General/Sprites/Mecha Sonic/Mecha Sonic Head.kosm': (290, '1ecbf56612699c748ee3caa21c654e79830168425fcf42a9a5cb96844d58586d'),
    'General/Sprites/Mecha Sonic/Mecha Sonic.unc': (22240, '3597dd17c1f67018710145b52acaf8a9e19cdaa92aa04daae342a367718c5513'),
    'General/Sprites/Mecha Sonic/Palettes/Flash 1.bin': (32, '37cf6d3daf81ceebbd8785d27e8a085ae1fd7c2583ade305d21c9d16bffe5ec9'),
    'General/Sprites/Mecha Sonic/Palettes/Flash 2.bin': (32, 'd91d09f7988771da7e2462f3a6fe4b5a64940ee44c142212ba01a973832ff5e5'),
    'General/Sprites/Mecha Sonic/Palettes/Flash 3.bin': (32, '52c2b75f8d238a25965a1a8c3471f363f899f76114b64fa2ef0498331f099e49'),
    'General/Sprites/Mecha Sonic/Palettes/Main.bin': (32, '0df1288e9fe2f669fbb349bc462d38513008fbb4a0e093408b4bb71b530b50e5'),
    'General/Sprites/Mecha Sonic/Palettes/Super 1.bin': (32, 'a55cae6f8b6db0d0c34d9421cc89a55d3bca06a32f9f41eb084115fea0720100'),
    'General/Sprites/Mecha Sonic/Palettes/Super 2.bin': (32, 'd916a4c552147bd1c42fb6d60ae461b3bbc87f1b23a49d1645edce6add08f20d'),
    'General/Sprites/Mecha Sonic/Palettes/Super 3.bin': (32, 'ea2987eb8415c673032c32be2fe2c22941365f9cb56f84e2a366345274fdd29c'),
    "General/Sprites/Rockn/Map - Rock'n.asm": (437, '3e78697b0a2aaf9bc213b69444f3fc4f0a11d9789cff46dc1a96a242e900b848'),
    'General/Sprites/SOZ Ghosts/DPLC - SOZ Ghosts.asm': (1257, '2588235ca42b40da80d459d42692b2f304312bfbd5dfcc14c955e7319bcd18dc'),
    'General/Sprites/SOZ Ghosts/Map - SOZ Ghosts.asm': (1802, 'b67efee1e4929b9364bd75da2e9cfd23cef48d7d3168ce332a2f373154a899fd'),
    'General/Sprites/SOZ Ghosts/SOZ Ghosts.unc': (5792, '57ae30d59eb84e70f009cac39d218db013a10d9972fac6a25a7540230b44a8f2'),
    'General/Sprites/SS Entry/DPLC - Special Stage Entry Flash.asm': (435, '95c3078683d1f7e002ed7d1f6e9277aa77dacd6372798c544412cab353580b6f'),
    'General/Sprites/SS Entry/DPLC - Special Stage Entry Ring.asm': (1056, '1010bd923160f6d2225442dfc136f52f618d0c66f49073b63e29ae02460fd31e'),
    'General/Sprites/SS Entry/Entry Flash.unc': (1440, '1d99ba127adad2ab497f0b25cb88acc9e271acc7c590b4190bb101c7e51406c9'),
    'General/Sprites/SS Entry/Entry Ring.unc': (9984, 'b834ebfe8bd1537f231f4d8563196455c4727573b18387b4189e8bae7fdbed7d'),
    'General/Sprites/SS Entry/Map - Entry Flash.asm': (1432, 'aaedd2320e31b5e5e511f2fa279371f587859f5ebfec26d9bf15daa124176ff0'),
    'General/Sprites/SS Entry/Map - Entry Ring.asm': (1739, '918049bcdd61127fd77f0b9e7f1b3ff1a3afa6b031be221d5e5878aa4f8a6dca'),
    'General/Sprites/SSZ Master Emerald/Map - Master Emerald.asm': (1014, '4c6c4f0f9a1e8095211caf40d2b70201a82df316faab3098a5c0f638b40ae5a2'),
    'General/Sprites/SSZ Master Emerald/Master Emerald.kosm': (978, '3a040691b1fff768b5d6540300b0e87e9418f89160672a2f20bc8fa1fa969dc2'),
    'General/Sprites/Sandworm/Map - Sandworm.asm': (845, '60fd8d4c76a7c48bb79769995137f8289d59820da81c2d04720189680b83c62a'),
    'General/Sprites/Skorp/Map - Skorp.asm': (1019, '02dea5008bb8762f523677b971241c50c687457fb1af15d3cf468a6cf58c0705'),
    'General/Sprites/Spikebonker/Map - Spikebonker.asm': (450, 'cd06e588f9080bbb4d87b95d7158c959395210d02456d89e31e4343c044385cf'),
    'General/Sprites/Technosqueek/Map - Technosqueek.asm': (963, '053d1ec7827848c2c8df924889fe33436df71c347f089eb499a6c7a54d4bdaa6'),
    'General/Sprites/Teleporter/Map - Teleporter.asm': (3040, '0a538f8e0ed0fe06584c3e5a3aa9c73d3de21293aba9957beca5abe29976b56e'),
    'General/Sprites/Teleporter/Teleporter.kosm': (290, '4ca666a9ac29aa2fa6dc1df9dba0a74c62ce9fc2fb719a94fa800a368df37126'),
    'General/Sprites/Toxomister/Map - Toxomister.asm': (848, 'f4a4e4480f56eb22b64937d4263c20bdec2764809bd223fff899b23235f1879a'),
    'Levels/AIZ/Misc Object Data/Map - (&MHZ) Ride Vine.asm': (3295, 'c84a1c0a56acab1adbe58ccb93b8ba2771dec6b6aca8b455d7de21a526ac02e9'),
    'Levels/CNZ/Misc Object Data/Map - (&SOZ) Breakable Wall.asm': (1953, 'a3a998a718c47210836c82aac4c3f088f657e191295df94a157ba74bd8be872f'),
    'Levels/DEZ/KosinskiM Art/Final Boss Master Emerald.kosm': (754, '76c494db5a969ddf6f7aea62fc236b1bdf0e80146c3faa75d6605f60e1958cc9'),
    'Levels/DEZ/Misc Object Data/Map - Final Boss Master Emerald.asm': (407, 'cf6f4b9a4cac35200ffa63a35ab062fe024380c404f69196c8cc8c1a5a0dee63'),
    'Levels/DEZ/Uncompressed Art/Final Boss Laser.unc': (256, 'ad2e8b9a6c4b66c9e5bd1cd2409fd1a438376a5c8bba1d0d552361da93b742d5'),
    'Levels/FBZ/Misc Object Data/Map - DEZ Player Launcher.asm': (301, 'fd776116a3b3b0e3264343edfea75b41288c1823cb6a7c35de422166fbf87b9b'),
    'Levels/HCZ/Misc Object Data/Map - (&CNZ &DEZ) Door.asm': (558, '7b775dcf9aa8986dd261d9e91da258fbb5018637369f7b3ed0fadfc60ecdc67f'),
    'Levels/HPZ/Misc Object Data/Map - Collapsing Bridge.asm': (1324, '2266a7464059a278c8513dacdc147f247b005399d9c23d8f8429d4b9f3871d8c'),
    'Levels/HPZ/Tiles/Primary.kosm': (3474, 'bff7c53e3be6d71d25355d628aa986a60217eee6048decfe6cb8714dee84f3bb'),
    'Levels/LRZ/Misc Object Data/Map - Act 3 Platform.asm': (4425, 'a72d030956544715a5c5279253c50c8ec76834828252e49bde68c6ff687ca481'),
}


def path_digest(paths):
    return hashlib.sha256(json.dumps(sorted(paths)).encode()).hexdigest()


def check_sources(root, inventory, row):
    expected = {name: catalog.sha(catalog.safe(root, name)) for name in DECODER}
    if inventory['commit'] != COMMIT or inventory['repository'] != REPOSITORY or inventory['decoder'] != expected:
        raise ValueError('Stale level decoder or unpinned disassembly')
    sources = inventory['sources']
    digest = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
    if digest != SOURCE_PINS[row] or digest != inventory['sourcesSha256']:
        raise ValueError(f'Incomplete or changed source inventory for row {row}')
    return {item['path'].removeprefix('../s3k/skdisasm/'): (item['bytes'], item['sha256']) for item in sources}


def decoded_map(root, group, read, zone, act, expected):
    row, objects, rings = expected
    prefix = f'reference/{zone}/'
    folder = f'decoded/act{act}/'
    inventory = read(prefix + f'source-inventory-act{act}.json')
    native = check_sources(root, inventory, row)
    recorded = {}
    for item in inventory['decoded']:
        name = prefix + catalog.relative(item['path'])
        if not item['path'].startswith(folder) or name in recorded:
            raise ValueError('Unexpected decoded inventory entry: ' + name)
        relative = item['path'].removeprefix(folder)
        identity = catalog.number(item['bytes']), catalog.digest(item['sha256'])
        # mhz also copies two uncompressed banks under their decoded names
        if zone == 'mushroom-hill' and act == 1 and relative in ('enemies/Butterdroid.bin', 'enemies/Cluckoid.bin'):
            stem = Path(relative).stem
            if native.get(f'General/Sprites/{stem}/{stem}.unc') != identity:
                raise ValueError('Changed native copy: ' + name)
        elif relative in native and native[relative] != identity:
            raise ValueError('Changed native copy: ' + name)
        recorded[name] = list(identity)
    if path_digest(name.removeprefix(prefix + folder) for name in recorded) != DECODED_PATH_PINS[row]:
        raise ValueError('Incomplete or unexpected decoded paths: ' + prefix + folder)
    if recorded != {name: record for name, record in group.items() if name.startswith(prefix + folder)}:
        raise ValueError('Decoded bytes differ from inventory: ' + prefix + folder)
    level = read(prefix + folder + 'level.json')
    expected_listing = 'Sprite_Listing3' if zone == 'flying-battery' else 'Sprite_ListingK'
    if (level['zone'] != zone or level['row'] != row or level['act'] != act or inventory['act'] != act
            or level['commit'] != COMMIT or level['repository'] != REPOSITORY or level['collision']['format'] != 'interleaved'
            or level['objects']['ids']['label'] != expected_listing):
        raise ValueError('Wrong source row, placement set or collision format: ' + prefix + folder)
    required = {'level.json', 'layout.json', 'objects.json', 'rings.json', 'chunks/combined.bin', level['collision']['source']}
    if not required.issubset(level['buildInputs']):
        raise ValueError('Incomplete build inputs: ' + prefix + folder)
    for path in [*level['buildInputs'], level['start']['source'], level['knucklesStart']['source'],
                 level['palette']['source'], 'blocks/combined.bin', 'tiles/combined.bin']:
        if prefix + folder + catalog.relative(path) not in recorded:
            raise ValueError('Missing decoded input: ' + path)
    for key, count in (('objects', objects), ('rings', rings)):
        placements = read(prefix + folder + key + '.json')
        if (not isinstance(placements, list) or len(placements) != count
                or inventory[key] != count or level[key]['count'] != count):
            raise ValueError(f'Wrong {key} count: {zone}/{act}')
    return native


class Inputs:
    """Read the selected bytes from a materialized tree or a candidate's disk/bundle overlay."""

    def __init__(self, assets, entries, reader):
        self.assets = assets
        self.entries = entries
        self.reader = reader

    def data(self, key, name):
        expected = self.entries[key].get(name)
        if expected is None:
            raise ValueError(f'Missing from {key}: {name}')
        data = (self.reader.read_bytes(key, name, expected) if self.reader
                else catalog.safe(self.assets, name).read_bytes())
        if [len(data), hashlib.sha256(data).hexdigest()] != expected:
            raise ValueError('Stale evidence input: ' + name)
        return data

    def load(self, key):
        def read(name):
            data = self.data(key, name)
            if name.endswith('.gz'):
                data = gzip.decompress(data)
            return json.loads(data.decode('utf-8'), object_pairs_hook=catalog.unique)
        return read


def _eval_audio_seq(node, env):
    items = []
    for elem in node.elts:
        if isinstance(elem, ast.Starred):
            items.extend(_eval_audio_expr(elem.value, env))
        else:
            items.append(_eval_audio_expr(elem, env))
    if isinstance(node, ast.Tuple):
        return tuple(items)
    return set(items) if isinstance(node, ast.Set) else items


def _eval_audio_expr(node, env):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError('Unresolved audio constant: ' + node.id)
        return env[node.id]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return _eval_audio_seq(node, env)
    if isinstance(node, ast.Dict):
        result = {}
        for key, value in zip(node.keys, node.values, strict=True):
            if key is None:
                result.update(_eval_audio_expr(value, env))
            else:
                result[_eval_audio_expr(key, env)] = _eval_audio_expr(value, env)
        return result
    if (isinstance(node, ast.Call) and not node.args and not node.keywords
            and isinstance(node.func, ast.Attribute) and node.func.attr in ('keys', 'values')):
        target = _eval_audio_expr(node.func.value, env)
        if isinstance(target, dict):
            return getattr(target, node.func.attr)()
    raise ValueError('Unsupported audio constant expression: ' + ast.unparse(node))


def _load_audio_spec(root, all_maps):
    # extract audio contracts from engine/presentation/audio.py w/o importing scratch_agent in stage
    tree = ast.parse(catalog.safe(root, AUDIO_SPEC_PATH).read_text(encoding='utf-8'))
    wanted, spec = set(AUDIO_CONSTANTS), {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if name in wanted:
            if name in spec:
                raise ValueError('Duplicate audio constant: ' + name)
            spec[name] = _eval_audio_expr(node.value, spec)
    if missing := sorted(wanted - spec.keys()):
        raise ValueError('Missing audio contract constant: ' + missing[0])
    # drowning is an engine cue outside the zone playlist (prepare-engine-assets.py)
    music_ids = {spec['DROWNING']: '31', **spec['SK_MUSIC_IDS']}
    for zone_id in spec['SK_BOSSES']:
        for entry in all_maps[zone_id]:
            if music_ids.setdefault(entry['audio'], entry['musicId']) != entry['musicId']:
                raise ValueError(f"Conflicting map audio for {entry['audio']}")
    spec['SK_MUSIC_IDS'] = music_ids
    return spec


def _wav_pcm_digest(payload, expected_sha, expected_frames=None, expected_bytes=None):
    if expected_bytes is not None and (type(expected_bytes) is not int or len(payload) != expected_bytes):
        raise ValueError('Changed recording byte length')
    if hashlib.sha256(payload).hexdigest() != catalog.digest(expected_sha):
        raise ValueError('Changed recording digest')
    try:
        with wave.open(io.BytesIO(payload), 'rb') as audio:
            frames = audio.getnframes()
            if ((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (44100, 2, 2)
                    or frames < 1 or (expected_frames is not None and frames != expected_frames)):
                raise ValueError('Wrong decoded audio format or length')
            pcm = audio.readframes(frames)
    except wave.Error as error:
        raise ValueError('Invalid WAV payload') from error
    if len(pcm) != frames * 4:
        raise ValueError('Truncated decoded audio payload')
    return hashlib.sha256(pcm).hexdigest()


def _seed_recording_owners(spec):
    sources = {entry[0]: ('knuckles-intro' if part == 'intro' else 'knuckles')
               for part, entry in spec['KNUCKLES_PIECES'].items()}
    samples = {entry[4]: ('knuckles-intro' if part == 'intro' else 'knuckles')
               for part, entry in spec['KNUCKLES_PIECES'].items()}
    for name, (flac_sha, _wav_sha, pcm_sha) in spec['RELEASED_RECORDINGS'].items():
        sources[flac_sha] = name
        samples[pcm_sha] = name
    for mhz, (_, mp3, full_pcm, *_, intro_pcm, loop_pcm) in spec['MHZ_RECORDINGS'].items():
        sources[mp3] = mhz
        samples[full_pcm] = mhz
        samples[intro_pcm] = mhz + '-intro'
        samples[loop_pcm] = mhz
    return sources, samples


def _is_music_record(record, spec):
    name = record.get('name', '')
    base = name.removesuffix('-intro')
    return (base in spec['SK_MUSIC_IDS'] or base in spec['RELEASED_RECORDINGS'] or name in spec['RELEASED_RECORDINGS']
            or 'songId' in record or 'sourceProvenance' in record or 'recordingPcmSha256' in record)


def _check_engine_song(inputs, record, spec, counts, owners):
    sources, samples = owners
    audio_entries = inputs.entries['audio']
    name = record['name']
    base = name.removesuffix('-intro')
    once = base in (*spec['JINGLES'], spec['DROWNING'], 'act-complete')
    part = 'intro' if name != base else ('once' if once else 'loop')
    _check_piece_header(record, base, part, spec)
    if 'hasIntro' in record and record['hasIntro'] is not (base + '-intro' in spec['SK_ENGINE_MUSIC']):
        raise ValueError(f'Contradictory intro metadata for {name}')
    flac, wav, pcm = spec['RELEASED_RECORDINGS'][name]
    path = f'assets/engine/sounds/{name}.wav'
    src_path = f'reference/s3k/music-rom/{name}.flac'
    if ((record.get('sourceSha256'), record.get('sha256'), record.get('pcmSha256', pcm)) != (flac, wav, pcm)
            or record.get('path') != path or record.get('sourcePath') != src_path
            or record.get('sourceProvenance') != MUSIC_ROM_PATH):
        raise ValueError(f'Changed engine recording for {name}')
    size = catalog.number(record.get('bytes'))
    if audio_entries.get(path) != [size, wav]:
        raise ValueError(f'Missing or changed engine WAV for {name}')
    if src_path in audio_entries and audio_entries[src_path][1] != flac:
        raise ValueError(f'Changed engine FLAC for {name}')
    if sources.setdefault(flac, name) != name:
        raise ValueError(f'{name} reuses an existing recording')
    if record.get('sampleCount') in counts:
        digest = _wav_pcm_digest(inputs.data('audio', path), wav, record.get('sampleCount'), size)
        if digest != pcm or samples.setdefault(digest, name) != name:
            raise ValueError(f'{name} reuses existing decoded samples')


def _known_audio_owners(inputs, engine, spec, counts):
    owners = _seed_recording_owners(spec)
    raw_sounds = engine.get('sounds')
    if not isinstance(raw_sounds, list) or not all(isinstance(record, dict) for record in raw_sounds):
        raise ValueError('Invalid engine sound inventory')
    songs = [record for record in raw_sounds if _is_music_record(record, spec)]
    if len(songs) != len(spec['SK_ENGINE_MUSIC']) or {record.get('name') for record in songs} != spec['SK_ENGINE_MUSIC']:
        raise ValueError('Unexpected engine recording inventory')
    for record in songs:
        _check_engine_song(inputs, record, spec, counts, owners)
    return owners


def _check_admitted_entry(piece, cut, admitted, spec):
    base = piece.removesuffix('-intro')
    if not isinstance(cut, dict) or base not in spec['SK_UNAVAILABLE'] or piece == 'credits-intro':
        raise ValueError(f'Unexpected recording for {piece}')
    is_intro = piece.endswith('-intro')
    expected_part = 'intro' if is_intro else ('once' if piece == 'credits' else 'loop')
    has_intro = cut.get('hasIntro')
    if (cut.get('part') != expected_part or type(has_intro) is not bool
            or cut.get('sourcePath') != f'reference/s3k/music-rom/{piece}.flac'
            or cut.get('sourceProvenance') != MUSIC_ROM_PATH
            or not isinstance(cut.get('songId'), str)
            or cut['songId'].lower().removeprefix('$') != spec['SK_MUSIC_IDS'][base]
            or not isinstance(cut.get('songLabel'), str) or not cut['songLabel']):
        raise ValueError(f'Invalid admitted metadata for {piece}')
    start, end, count = cut.get('renderStartSample'), cut.get('renderEndSample'), cut.get('sampleCount')
    if any(type(n) is not int for n in (start, end, count)) or start < 0 or count < 1 or end - start != count:
        raise ValueError(f'Invalid admitted span for {piece}')
    if is_intro:
        main = admitted.get(base)
        if (not isinstance(main, dict) or not has_intro or main.get('hasIntro') is not True
                or cut['songId'] != main.get('songId') or cut['songLabel'] != main.get('songLabel')
                or type(main.get('renderStartSample')) is not int or main['renderStartSample'] < end):
            raise ValueError(f'Inconsistent intro metadata for {piece}')
    elif has_intro != (piece + '-intro' in admitted):
        raise ValueError(f'Inconsistent intro inventory for {piece}')


def _index_rom_rows(rows, label):
    if not isinstance(rows, list):
        raise ValueError(f'Invalid {label} list in {MUSIC_ROM_PATH}')
    indexed = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name'] or row['name'] in indexed:
            raise ValueError(f'Invalid or duplicate {label} row in {MUSIC_ROM_PATH}')
        indexed[row['name']] = row
    return indexed


def _check_rom_admitted(songs, pieces, admitted, spec):
    sk_ids = {spec['SK_MUSIC_IDS'][name] for name in spec['SK_UNAVAILABLE']}
    names = {base + suffix for base in spec['SK_UNAVAILABLE'] for suffix in ('', '-intro')}
    files = {name + '.flac' for name in names}

    def relevant(name, row):
        return (name.lower() in names or str(row.get('path', '')).lower() in files
                or str(row.get('songId', '')).lower().removeprefix('$') in sk_ids)

    rom_pieces = {name: row for name, row in pieces.items() if relevant(name, row)}
    rom_songs = {name: row for name, row in songs.items() if relevant(name, row)}
    if rom_pieces.keys() != admitted.keys() or rom_songs.keys() != {p.removesuffix('-intro') for p in admitted}:
        raise ValueError('Admitted recordings disagree with music-rom.json')
    for piece, cut in admitted.items():
        base = piece.removesuffix('-intro')
        row, song = rom_pieces[piece], rom_songs[base]
        kind = 'once' if base == 'credits' else 'loop'
        if (row.get('path') != piece + '.flac' or row.get('part') != cut['part']
                or row.get('songId') != cut['songId'] or row.get('label') != cut['songLabel']
                or row.get('flacSha256') != cut['sourceSha256'] or row.get('pcmSha256') != cut['pcmSha256']
                or (row.get('sampleCount'), row.get('renderStartSample'), row.get('renderEndSample'))
                != (cut['sampleCount'], cut['renderStartSample'], cut['renderEndSample'])
                or song.get('songId') != cut['songId'] or song.get('label') != cut['songLabel']
                or song.get('kind') != kind):
            raise ValueError(f'Admitted cut disagrees with music-rom.json for {piece}')
        if kind == 'loop' and (type(song.get('introTicks')) is not int or song['introTicks'] < 0
                               or bool(song['introTicks']) != cut['hasIntro']):
            raise ValueError(f'Admitted intro disagrees with music-rom.json for {piece}')


def _check_music_rom_doc(inputs, rom_sha, admitted, spec):
    if inputs.entries['audio'][MUSIC_ROM_PATH][1] != rom_sha:
        raise ValueError('Engine catalog and music-rom.json disagree')
    doc = inputs.load('audio')(MUSIC_ROM_PATH)
    if not isinstance(doc, dict) or doc.get('rom', {}).get('skdisasmCommit') != COMMIT:
        raise ValueError('Invalid or unpinned music-rom.json')
    songs = _index_rom_rows(doc.get('songs'), 'song')
    pieces = _index_rom_rows(doc.get('pieces'), 'piece')
    for part, (flac_sha, _wav_sha, start, end, pcm_sha) in spec['KNUCKLES_PIECES'].items():
        piece = 'knuckles-intro' if part == 'intro' else 'knuckles'
        row = pieces.get(piece, {})
        if (row.get('path') != piece + '.flac' or row.get('part') != part
                or row.get('flacSha256') != flac_sha or row.get('pcmSha256') != pcm_sha
                or (row.get('renderStartSample'), row.get('renderEndSample'), row.get('sampleCount'))
                != (start, end, end - start)):
            raise ValueError(f'Changed Knuckles piece in {MUSIC_ROM_PATH}: {piece}')
    _check_rom_admitted(songs, pieces, admitted, spec)


def _check_mhz_intake_table(inputs, spec):
    table = typed_table(inputs.load('regeneration')(MHZ_AUDIO_TABLE), MHZ_AUDIO_TABLE)
    recordings = table.get('RECORDINGS')
    if not isinstance(recordings, dict) or recordings.keys() != spec['MHZ_RECORDINGS'].keys():
        raise ValueError('Changed Mushroom Hill audio intake table')
    for name, (label, mp3, full_pcm, seam, period, *_) in spec['MHZ_RECORDINGS'].items():
        rec = recordings[name]
        if (not isinstance(rec, dict) or rec.get('file') != f'{name}-drive.mp3'
                or rec.get('sha256') != mp3 or rec.get('pcmSha256') != full_pcm
                or not isinstance(rec.get('songId'), str)
                or rec['songId'].lower().removeprefix('$') != spec['SK_MUSIC_IDS'][name]
                or rec.get('songLabel') != label
                or rec.get('loopStart') != seam or rec.get('period') != period):
            raise ValueError(f'Mushroom Hill intake table disagrees with audio contract for {name}')


def _admitted_from_engine(engine, spec):
    if not isinstance(engine, dict) or not isinstance(engine.get('sources'), list):
        raise ValueError('Invalid engine catalog')
    sources = [src for src in engine['sources'] if isinstance(src, dict) and src.get('id') == 'rom-music']
    if len(sources) != 1:
        raise ValueError('Expected one recording inventory')
    source = sources[0]
    rom_sha = source.get('sha256')
    if rom_sha == spec['SK_ROM_DIGEST']:
        if 'skPieces' in source:
            raise ValueError('Unexpected additions to the pinned recording inventory')
        return rom_sha, {}
    admitted = source.get('skPieces')
    if (not isinstance(admitted, dict) or not admitted or not isinstance(rom_sha, str)
            or not re.fullmatch('[a-f0-9]{64}', rom_sha) or source.get('path') != MUSIC_ROM_PATH
            or source.get('rom', {}).get('skdisasmCommit') != COMMIT):
        raise ValueError('Unrecognized recording inventory')
    for piece, cut in admitted.items():
        _check_admitted_entry(piece, cut, admitted, spec)
    return rom_sha, admitted


def _shared_wav_digests(engine, spec):
    shared = {record['sha256'] for record in engine['sounds'] if 'songId' in record}
    shared.update(entry[1] for entry in spec['KNUCKLES_PIECES'].values())
    shared.update(entry[1] for entry in spec['RELEASED_RECORDINGS'].values())
    for *_, intro_wav, loop_wav, _, _ in spec['MHZ_RECORDINGS'].values():
        shared.update((intro_wav, loop_wav))
    return shared


def _load_audio_state(root, inputs, all_maps):
    if not {'shared', 'audio', 'characters'} <= inputs.entries.keys():
        raise ValueError('Missing shared, character or audio group for lock-on music validation')
    spec = _load_audio_spec(root, all_maps)
    engine = inputs.load('shared')(ENGINE_CATALOG)
    rom_sha, admitted = _admitted_from_engine(engine, spec)
    counts = {cut['sampleCount'] for cut in admitted.values()}
    owners_src, owners_pcm = _known_audio_owners(inputs, engine, spec, counts)
    audio_entries = inputs.entries['audio']
    for piece, cut in admitted.items():
        for owners, key in ((owners_src, 'sourceSha256'), (owners_pcm, 'pcmSha256')):
            checksum = catalog.digest(cut.get(key))
            if owners.setdefault(checksum, piece) != piece:
                raise ValueError(f'{piece} reuses the recording for {owners[checksum]}')
        if cut['sourcePath'] in audio_entries and audio_entries[cut['sourcePath']][1] != cut['sourceSha256']:
            raise ValueError(f'Changed source FLAC for {piece}')
    if MUSIC_ROM_PATH in audio_entries:
        _check_music_rom_doc(inputs, rom_sha, admitted, spec)
    if MHZ_AUDIO_TABLE in inputs.entries.get('regeneration', {}):
        _check_mhz_intake_table(inputs, spec)
    read = inputs.load('characters')
    player = read('assets/player-catalog.json')
    characters = read('assets/characters-catalog.json')
    return {'spec': spec, 'admitted': admitted, 'shared_wavs': _shared_wav_digests(engine, spec),
            'player': player['sounds'], 'characters': [characters[hero].get('sounds', []) for hero in ('tails', 'knuckles')]}


def _check_piece_header(sound, base, part, spec):
    count = sound.get('sampleCount')
    catalog.digest(sound.get('sha256'))
    catalog.digest(sound.get('sourceSha256'))
    if (not isinstance(sound.get('songId'), str)
            or sound['songId'].lower().removeprefix('$') != spec['SK_MUSIC_IDS'][base]
            or sound.get('part') != part or sound.get('sampleRate') != 44100
            or sound.get('channels') != 2 or type(count) is not int or count < 1):
        raise ValueError(f'Invalid recording metadata for {base} {part}')
    if part == 'loop':
        if sound.get('loop') is not True or sound.get('loopStartSample') != 0 or sound.get('loopEndSample') != count:
            raise ValueError(f'Unverified loop boundaries for {base}')
    elif sound.get('loop') is not False or sound.get('loopStartSample') is not None or sound.get('loopEndSample') is not None:
        raise ValueError(f'Unexpected loop for {base} {part}')
    prefix = 'recording' if base in spec['MHZ_RECORDINGS'] else 'render'
    start, end = sound.get(prefix + 'StartSample'), sound.get(prefix + 'EndSample')
    if type(start) is not int or type(end) is not int or start < 0 or end - start != count:
        raise ValueError(f'Unmeasured cut for {base} {part}')
    return count, start, end


def _expected_mhz_pcm(zone, piece, sound, span, spec):
    base = piece.removesuffix('-intro')
    part = 'intro' if piece.endswith('-intro') else 'loop'
    label, mp3, full_pcm, seam, period, intro_wav, loop_wav, intro_pcm, loop_pcm = spec['MHZ_RECORDINGS'][base]
    cut = (0, seam, intro_wav, intro_pcm) if part == 'intro' else (seam, seam + period, loop_wav, loop_pcm)
    path = f'zones/mushroom-hill/assets/sounds/{piece}.wav'
    if (zone != 'mushroom-hill' or any(k in sound for k in ('renderStartSample', 'renderEndSample', 'sourceProvenance'))
            or sound.get('sourcePath') != f'reference/mushroom-hill/audio/{base}-drive.mp3'
            or sound.get('sourceSha256') != mp3 or sound.get('path') != path
            or sound.get('songLabel') != label or sound.get('recordingPcmSha256') != full_pcm
            or sound.get('hasIntro', True) is not True
            or (*span, sound['sha256']) != cut[:3]):
        raise ValueError(f'Wrong recording for {piece}')
    return cut[3]


def _expected_knuckles_pcm(zone, piece, sound, span, inputs, spec):
    part = 'intro' if piece.endswith('-intro') else 'loop'
    flac_sha, wav_sha, exp_start, exp_end, expected_pcm = spec['KNUCKLES_PIECES'][part]
    src_path = f'reference/s3k/music-rom/{piece}.flac'
    path = f'zones/{zone}/assets/sounds/{piece}.wav'
    if (zone not in ('mushroom-hill', 'lava-reef', 'hidden-palace')
            or any(k in sound for k in ('recordingPcmSha256', 'recordingStartSample', 'recordingEndSample'))
            or sound.get('sourcePath') != src_path or sound.get('sourceProvenance') != MUSIC_ROM_PATH
            or sound.get('path') != path or sound.get('songLabel') != 'mus_Knuckles'
            or sound.get('hasIntro', zone == 'mushroom-hill') is not True
            or sound.get('pcmSha256', expected_pcm if zone == 'mushroom-hill' else None) != expected_pcm
            or (sound['sourceSha256'], sound['sha256'], *span) != (flac_sha, wav_sha, exp_start, exp_end)):
        raise ValueError(f'Changed recording for {piece}')
    if src_path in inputs.entries['audio'] and inputs.entries['audio'][src_path][1] != flac_sha:
        raise ValueError(f'Changed source FLAC for {piece}')
    return expected_pcm


def _expected_admitted_pcm(zone, piece, sound, audio):
    cut = audio['admitted'][piece]
    path = f'zones/{zone}/assets/sounds/{piece}.wav'
    if (any(k in sound for k in ('recordingPcmSha256', 'recordingStartSample', 'recordingEndSample'))
            or sound.get('path') != path or sound['sha256'] in audio['shared_wavs']
            or any(key not in sound or type(sound[key]) is not type(cut[key]) or sound[key] != cut[key]
                   for key in ADMITTED_CUT_FIELDS)):
        raise ValueError(f'Unverified recording for {piece}')
    return cut['pcmSha256']


def _check_piece_record(zone, piece, sound, inputs, audio):
    spec, admitted = audio['spec'], audio['admitted']
    base = piece.removesuffix('-intro')
    part = 'intro' if piece.endswith('-intro') else ('once' if base == 'credits' else 'loop')
    count, start, end = _check_piece_header(sound, base, part, spec)
    if base in spec['MHZ_RECORDINGS']:
        expected_pcm = _expected_mhz_pcm(zone, piece, sound, (start, end), spec)
    elif base == 'knuckles':
        expected_pcm = _expected_knuckles_pcm(zone, piece, sound, (start, end), inputs, spec)
    elif piece in admitted:
        expected_pcm = _expected_admitted_pcm(zone, piece, sound, audio)
    else:
        raise ValueError(f'Unadmitted recording for {zone}: {piece}')
    payload = inputs.data('zones/' + zone, f'zones/{zone}/assets/sounds/{piece}.wav')
    if _wav_pcm_digest(payload, sound['sha256'], count, catalog.number(sound.get('bytes'))) != expected_pcm:
        raise ValueError(f'Wrong decoded samples for {piece}')


def _check_sk_effects(zone, by_name, spec, inputs):
    folder = 'reference/s3k/sonic3-sfx/Sonic 3K/'
    if zone == 'mushroom-hill':
        char_sounds = set(spec['CHARACTER_EFFECTS'].values())
        pairs = [(name, sound.get('soundTestId')) for name, sound in by_name.items()
                 if name not in char_sounds and sound.get('path', '').startswith(folder)]
    else:
        inventory = by_name.get('ring', {}).get('requiredEffects')
        if not isinstance(inventory, dict) or inventory.get('33') != 'ring':
            raise ValueError(f'Missing effect inventory for {zone}')
        pairs = [(name, ident) for ident, name in inventory.items()]
    identities, audio_entries = [], inputs.entries['audio']
    for name, ident in pairs:
        sound = by_name.get(name, {})
        path = f'{folder}S3K_{ident}.wav'
        if (sound.get('soundTestId') != ident or sound.get('sampleRate') != 44100 or sound.get('channels') != 2
                or sound.get('path') != path or sound.get('sourcePath') != path
                or sound.get('sha256') != sound.get('sourceSha256')
                or audio_entries.get(path) != [catalog.number(sound.get('bytes')), catalog.digest(sound.get('sha256'))]):
            raise ValueError(f'Missing or unverified effect {name} for {zone}')
        identities.append((name, ident, sound['sha256'], sound.get('sampleCount'), sound['bytes']))
    if hashlib.sha256(json.dumps(sorted(identities)).encode()).hexdigest() != spec['SK_EFFECT_PINS'][zone]:
        raise ValueError(f'Changed effect inventory or recording for {zone}')


def _check_absent_recordings(zone, absent, by_name, spec, inputs):
    omitted_ids = {spec['SK_MUSIC_IDS'][name] for name in absent}
    for sound in by_name.values():
        if 'songId' in sound and (not isinstance(sound['songId'], str)
                                  or sound['songId'].lower().removeprefix('$') in omitted_ids):
            raise ValueError(f"Unexpected recording for missing song: {sound['name']}")
    zone_entries = {path.lower() for path in inputs.entries['zones/' + zone]}
    audio_entries = {path.lower() for path in inputs.entries['audio']}
    for name in absent:
        for piece in (name, name + '-intro'):
            if f'reference/s3k/music-rom/{piece}.flac' in audio_entries or f'zones/{zone}/assets/sounds/{piece}.wav' in zone_entries:
                raise ValueError(f'Cannot omit supplied recording for {piece}')


def _index_zone_sounds(zone, maps, document, inputs, audio):
    expected_acts = {f'act{i}' for i in range(2, len(maps) + 1)}
    actual_acts = {key for key in document if re.fullmatch(r'act\d+', key)}
    if actual_acts != expected_acts:
        raise ValueError(f'Unexpected act groups for {zone}')
    groups = [document, *(document[f'act{i}'] for i in range(2, len(maps) + 1))]
    # match engine/zone_entry.py's import order, including sounds appended after the last map
    polish = inputs.load('zones/' + zone)(f'zones/{zone}/polish-assets.json')
    lists = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError(f'Invalid sound inventory for {zone}')
        lists.append(group.get('sounds'))
    by_name = {}
    for sounds in (*lists, audio['player'], polish.get('sounds', []), *audio['characters']):
        if not isinstance(sounds, list):
            raise ValueError(f'Invalid sound inventory for {zone}')
        for sound in sounds:
            if not isinstance(sound, dict) or not isinstance(sound.get('name'), str) or not sound['name']:
                raise ValueError(f'Invalid sound record for {zone}')
            name = sound['name']
            previous = by_name.setdefault(name, sound)
            if previous is not sound and json.dumps(previous, sort_keys=True) != json.dumps(sound, sort_keys=True):
                raise ValueError(f'Conflicting sound record for {zone}: {name}')
    return groups, by_name


def _expected_zone_music(zone, maps, spec, admitted):
    names = {item['audio'] for item in maps}
    names.update(spec['SK_BOSSES'][zone], spec['SK_PHASES'].get(zone, ()))
    if zone == 'mushroom-hill':
        names.add('knuckles')
    required = names - spec['SK_ENGINE_MUSIC']
    unavailable = required & spec['SK_UNAVAILABLE']
    absent = sorted(unavailable - {piece.removesuffix('-intro') for piece in admitted})
    expected = set(required - set(absent))
    expected.update(name + '-intro' for name in required if name in spec['MHZ_RECORDINGS'] or name == 'knuckles')
    expected.update(piece for piece in admitted if piece.removesuffix('-intro') in unavailable)
    return expected, absent


def check_music_inventory(zone, maps, inputs, document, development, audio):
    groups, by_name = _index_zone_sounds(zone, maps, document, inputs, audio)
    spec, admitted = audio['spec'], audio['admitted']
    expected, absent = _expected_zone_music(zone, maps, spec, admitted)
    marked = [(name, sound['missingMusic']) for name, sound in by_name.items() if 'missingMusic' in sound]
    if (any('missingMusic' in group for group in groups[1:]) or document.get('missingMusic') != (absent or None)
            or marked != ([('ring', absent)] if absent else []) or ('missingMusic' in document) != bool(absent)):
        raise ValueError(f'Inconsistent missing recordings for {zone}')
    actual = {name for name, record in by_name.items() if _is_music_record(record, spec)}
    if actual != expected:
        raise ValueError(f'Missing or unexpected recordings for {zone}: {sorted(actual ^ expected)}')
    for piece in sorted(expected):
        _check_piece_record(zone, piece, by_name[piece], inputs, audio)
    _check_sk_effects(zone, by_name, spec, inputs)
    if not absent:
        return
    if (not development or os.environ.get('MSIS3_SK_INCOMPLETE_AUDIO') != '1'
            or zone == 'mushroom-hill' or 'knuckles' in absent):
        raise ValueError(f'Incomplete music inventory for {zone}: {absent}')
    _check_absent_recordings(zone, absent, by_name, spec, inputs)
    print(f'Incomplete gameplay candidate, missing music for {zone}: {absent}', file=sys.stderr)


def zone_inputs(root, zone, inputs, maps, sources, *, audio=None, development=False):
    key = 'zones/' + zone
    group, read = inputs.entries[key], inputs.load(key)
    prefix = key + '/'
    manifest = catalog.read(catalog.safe(root, prefix + 'manifest.json'))
    expected = catalog.SK_MAPS[zone]
    if (manifest['id'] != zone or set(manifest['acts']) != {str(i + 1) for i in range(len(expected))}
            or [(item['act'], item['sourceRow']) for item in maps] != [(i, row[0]) for i, row in enumerate(expected, 1)]):
        raise ValueError('Incomplete internal map inventory: ' + zone)
    native = {}
    for act, row in enumerate(expected, 1):
        native.update(decoded_map(root, group, read, zone, act, row))
    folders = tuple(f'reference/{zone}/decoded/act{i}/' for i in range(1, len(expected) + 1))
    if any(path.startswith(f'reference/{zone}/decoded/') and not path.startswith(folders) for path in group):
        raise ValueError('Unexpected decoded map: ' + zone)
    provenance = read(prefix + 'PROVENANCE.json')
    receipt = read(prefix + 'media-validation.json')
    media = provenance['catalog']
    check_owners(root, zone, provenance, receipt, sources)
    catalogs = set(manifest['catalogs']) & {'media-catalog.json', 'media-catalog.json.gz'}
    if (len(catalogs) != 1 or media['path'] != prefix + next(iter(catalogs))
            or group[media['path']][1] != media['sha256'] or receipt['catalogSha256'] != media['sha256']
            or provenance['commit'] != COMMIT or receipt['status'] != 'pass'
            or receipt['hashesAndDimensionsVerified'] is not True or receipt['terrainContractVerified'] is not True
            or receipt['animationReferencesAndTimingVerified'] is not True or receipt['requiredMappingGaps']):
        raise ValueError('Stale or incomplete media validation: ' + zone)
    document = read(media['path'])
    if audio is None:
        all_maps = {item['id']: item['maps'] for item in catalog.read(catalog.safe(root, 'engine/maps.json'))['zones']}
        audio = _load_audio_state(root, inputs, all_maps)
    check_music_inventory(zone, maps, inputs, document, development, audio)
    check_previews(inputs, key, document.get('menuShots', []), maps)
    for item in document['objects']:
        if item.get('kind') == 'super-tails-bird':
            inputs.data(key, item['path'])
    check_native(zone, provenance, native, document, group)


def check_previews(inputs, key, shots, maps):
    expected = {item['preview']: f"{key}/assets/menu/act{item['preview']}.png" for item in maps if item['selectable']}
    files = {name for name in inputs.entries[key] if name.startswith(key + '/assets/menu/') and name.endswith('.png')}
    if not isinstance(shots, list) or files != set(expected.values()) or len(shots) != len(expected):
        raise ValueError('Incomplete or unexpected menu previews: ' + key)
    for shot in shots:
        catalog.fields(shot, ('path', 'sha256', 'act'))
        path = expected.pop(catalog.number(shot['act']), None)
        if not path or path != shot['path'] or inputs.entries[key][path][1] != catalog.digest(shot['sha256']):
            raise ValueError('Incorrect or repeated menu preview: ' + key)
        inputs.data(key, path)


def native_references(item):
    for field in ('sourceArt', 'sourceMapping', 'sourcePalette', 'sourceDplc', 'sourceLayout'):
        paths = item.get(field, [])
        if isinstance(paths, str):
            paths = [paths]
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise ValueError('Invalid native source field: ' + field)
        for path in paths:
            if path == 'sonic3k.asm' or path.startswith(('Levels/', 'General/', 'Lockon S3/')):
                yield path
            elif item.get('kind') == 'ending':
                raise ValueError('Unexpected native ending input: ' + path)


def ending_sources(zone, document, group, seen):
    frames = [item for item in document['objects'] if item.get('kind') == 'ending']
    if zone not in TERMINAL:
        if frames:
            raise ValueError('Unexpected ending art: ' + zone)
        return set()
    if len(frames) != len(ENDING_FRAMES) or {item['name'] for item in frames} != {'ending-' + name for name in ENDING_FRAMES}:
        raise ValueError('Incomplete ending art: ' + zone)
    paths = set()
    for item in frames:
        name = item['name']
        path = f'zones/{zone}/assets/objects/{name}.png'
        if (item['path'] != path or not item.get('sourceArt') or not item.get('sourcePalette')
                or not (item.get('sourceMapping') or item.get('sourceLayout'))
                or group.get(path) != [catalog.number(item['bytes']), catalog.digest(item['sha256'])]):
            raise ValueError('Stale ending transformation: ' + name)
        paths.update(native_references(item))
    records = {path: seen.get(path) for path in paths}
    if hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest() != ENDING_PIN:
        raise ValueError('Incomplete or changed native ending sources: ' + zone)
    return paths


def check_birds(zone, groups, group):
    count = {'doomsday': 0, 'death-egg': 4}.get(zone, 2)
    frames = [item for item in groups[0]['objects'] if item.get('kind') == 'super-tails-bird']
    if (len(frames) != count or any(item.get('kind') == 'super-tails-bird'
                                   for data in groups[1:] for item in data['objects'])):
        raise ValueError('Unexpected Super Tails bird inventory: ' + zone)
    for frame, item in enumerate(frames):
        name = f'super-tails-bird-{frame}'
        path = f'zones/{zone}/assets/objects/{name}.png'
        if (item['name'] != name or item['path'] != path or catalog.number(item['frame']) != frame
                or catalog.number(item['sourceFrame']) != frame % 2 or item['wet'] is not False or item.get('paletteVariant')
                or any(item.get(field) != source for field, source in BIRD_SOURCES.items())
                or item['rgbaSha256'] != BIRD_RGBA[frame] or item['sha256'] != BIRD_PNG[frame]
                or (item['width'], item['height'], item['pivot']) != (16, 16, {'x': 8, 'y': 8})
                or group.get(path) != [catalog.number(item['bytes']), catalog.digest(item['sha256'])]):
            raise ValueError(f'Stale Super Tails bird frame for {zone}: {name}')


def check_native(zone, provenance, native, document, group):
    if provenance['repository'] != REPOSITORY or not isinstance(provenance['sources'], list) or not provenance['sources']:
        raise ValueError('Missing native source inventory: ' + zone)
    seen = {}
    prefix = 'reference/s3k/skdisasm/'
    for record in provenance['sources']:
        path = record['path'].removeprefix(prefix)
        url = f'{REPOSITORY}/blob/{COMMIT}/' + path.replace(' ', '%20')
        identity = catalog.number(record['bytes']), catalog.digest(record['sha256'])
        if record['path'] != prefix + path or record['url'] != url or path in seen:
            raise ValueError(f'Invalid native source for {zone}: {path}')
        seen[path] = identity
    ending = ending_sources(zone, document, group, seen)
    for path in seen.keys() - ending:
        if native.get(path, INTAKE_PINS.get(path)) != seen[path]:
            raise ValueError(f'Unpinned native source for {zone}: {path}')
    groups = [document, *(document[f'act{i}'] for i in range(2, len(catalog.SK_MAPS[zone]) + 1))]
    check_birds(zone, groups, group)
    for act, data in enumerate(groups, 1):
        count = sum(len(data[section]) for section in ('terrain', 'background', 'objects', 'sounds'))
        if provenance['outputCount' if act == 1 else f'act{act}OutputCount'] != count:
            raise ValueError(f'Stale media output count for {zone}/{act}')
    required = {path for section in ('terrain', 'background', 'objects') for data in groups
                for item in data[section] for path in native_references(item)}
    if missing := required - seen.keys():
        raise ValueError(f'Missing native source for {zone}: {min(missing)}')
    if path_digest(seen) != INTAKE_PATH_PINS[zone]:
        raise ValueError('Incomplete or unexpected native intake sources: ' + zone)


def check_ending_owner(root, provenance, modules):
    if ENDING_OWNER not in modules:
        raise ValueError('Missing shared ending intake owner')
    tree = ast.parse(catalog.safe(root, ENDING_OWNER).read_text())
    notes = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
             and any(isinstance(target, ast.Name) and target.id == 'TRANSFORMATIONS' for target in node.targets)]
    if len(notes) != 1 or not notes[0] or not set(notes[0]) <= set(provenance['transformations']):
        raise ValueError('Missing ending transformations')


def owner_modules(zone):
    # runtime stages omit the zone intakes, so their expected owners must be independent of both receipts
    parts = [] if zone == 'doomsday' else ['world', 'objects']
    if zone == 'mushroom-hill':
        parts.extend(['mushrooms', 'vines', 'badniks', 'story', 'miniboss', 'end_boss'])
    modules = [f'zones/{zone}/intake/intake_{part}.py' for part in parts]
    if zone in TERMINAL:
        modules.append(ENDING_OWNER)
    return [*modules, f'zones/{zone}/intake/intake_audio.py']


def check_owners(root, zone, provenance, receipt, sources):
    prefix = f'zones/{zone}/'
    media = provenance['catalog']
    refresh = receipt['metadataRefresh']
    owner = provenance['sourceOwner']
    if (owner['path'] != prefix + 'intake/intake.py' or refresh['sourceOwnerSha256'] != owner['sha256']
            or refresh.get('sourceOwnerModules', []) != provenance.get('sourceOwnerModules', [])
            or refresh['catalogSha256'] != media['sha256'] or refresh['nativeSourceHashesVerified'] is not True
            or catalog.number(refresh['nativeSourceCount']) != len(provenance['sources'])
            or refresh['mediaFilesRechecked'] != receipt['assetCount']):
        raise ValueError('Incomplete native source receipt: ' + zone)
    modules = [record['path'] for record in provenance.get('sourceOwnerModules', [])]
    if modules != owner_modules(zone):
        raise ValueError('Incomplete or unexpected media source owners: ' + zone)
    if zone in TERMINAL:
        check_ending_owner(root, provenance, modules)
    for record in [owner, *provenance.get('sourceOwnerModules', [])]:
        name = catalog.relative(record['path'])
        # released build stages omit intake code. candidate manifests carry its hash even in a minimal stage
        digest = catalog.digest(record['sha256'])
        if sources is not None and sources.get(name) != digest:
            raise ValueError('Stale media source owner: ' + name)
        path = catalog.safe(root, name)
        if path.parent.is_dir() and catalog.sha(path) != digest:
            raise ValueError('Stale media source owner: ' + name)


def scratch_records(read):
    directory = read(SK_RECORDS + 'directory.json')
    expected = [f'{zone}/{act}' for zone, act in catalog.SK_ACTS]
    if directory['acts'] != expected:
        raise ValueError('Incomplete scratch-sk internal map directory')
    paths = {SK_RECORDS + 'directory.json', *catalog.COMMANDS_SK}
    pages = {}
    for entry in directory['records']:
        if entry['kind'] not in ('geometry', 'shared geometry'):
            if 'source' in entry:
                raise ValueError('Unexpected scratch-sk record source')
            continue
        key = entry['act']
        if entry['kind'] == 'geometry' and key in expected:
            stem = 'geometry/' + key.replace('/', '-')
        elif entry['kind'] == 'shared geometry' and key is None:
            stem = 'tables/shared'
        else:
            raise ValueError('Unknown scratch-sk geometry group')
        pages[key] = pages.get(key, 0) + 1
        name = f'{stem}-{pages[key]}.json'
        if entry['source'] != name or read(SK_RECORDS + name)['act'] != key:
            raise ValueError('Wrong scratch-sk geometry page: ' + name)
        paths.add(SK_RECORDS + name)
    if list(pages) != [*expected, None]:
        raise ValueError('Missing or reordered scratch-sk geometry groups')
    return paths


def scratch_media(entries, read):
    media = read(SK_MEDIA + 'manifest.json')
    pins = read(SK_MEDIA + 'sheet-pins.json')
    stored = {name for name, entry in media['entries'].items() if entry['source'] == 'stored'}
    if not stored or not isinstance(pins, dict) or stored != pins.keys():
        raise ValueError('Stored scratch-sk media differ from sheet pins')
    allowed = {name: key for key in catalog.COMPACT_SK[:-1] for name in entries[key]}
    files = {}
    for entry in media['entries'].values():
        if entry['source'] == 'stored':
            continue
        path = catalog.relative(entry['path'])
        key = 'scratch-sk' if entry['source'] == 'extracted' else allowed.get(path)
        record = [catalog.number(entry['size']), catalog.digest(entry['sha256'])]
        if not key or entries[key].get(path) != record:
            raise ValueError('Missing or stale scratch-sk dependency: ' + path)
        files[path] = key
    return files


def check_sheets(root):
    # only the trusted codec parses private records. command streams stay passive throughout validation
    for path in catalog.COMMANDS_SK:
        catalog.check_content(catalog.safe(root, path))
    from scratch_edition.sk import content

    content.assets(root=root, media_dir=root / SK_MEDIA, records_dir=root / SK_RECORDS)


def scratch_inputs(inputs):
    read = inputs.load('scratch-sk')
    required = scratch_records(read) | {SK_MEDIA + 'manifest.json', SK_MEDIA + 'sheet-pins.json'}
    files = scratch_media(inputs.entries, read)
    required.update(path for path, key in files.items() if key == 'scratch-sk')
    actual = inputs.entries['scratch-sk'].keys()
    if required != actual:
        raise ValueError('Incomplete or unexpected scratch-sk inputs: ' + min(required ^ actual))
    if inputs.reader is None:
        check_sheets(inputs.assets)
        return
    # a candidate may use pinned bundle members in place of edited local files
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for name, key in (files | dict.fromkeys(required, 'scratch-sk')).items():
            path = catalog.safe(root, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(inputs.data(key, name))
        check_sheets(root)


def table_path(node, constants):
    # the audio pass also reads its sibling intakes via a literal folder + filename
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and len(constants.get(node.id, ())) == 1:
        return next(iter(constants[node.id]))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return table_path(node.left, constants) + table_path(node.right, constants)
    raise ValueError('Unresolved private table path: ' + ast.unparse(node))


def table_reads(name, source):
    # resolve the literal arguments used by engine.core.tables without importing any generators
    if name == 'engine/core/tables.py' or not any(reader in source for reader in ('read_original', 'read_table', 'read_frames')):
        return
    tree = ast.parse(source)
    constants = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants.setdefault(target.id, set()).add(node.value.value)
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        reader = getattr(call.func, 'attr', getattr(call.func, 'id', None))
        if reader not in ('read_original', 'read_table', 'read_frames'):
            continue
        if len(call.args) != (4 if reader == 'read_table' else 3) or call.keywords:
            raise ValueError('Unresolved table arguments in ' + name)
        file, field, *args = call.args
        path = table_path(file, constants)
        if not isinstance(field, ast.Constant) or not isinstance(field.value, str):
            raise ValueError('Unresolved table read in ' + name)
        if reader == 'read_original':
            if path != name and Path(path).parent != Path(name).parent:
                raise ValueError('Wrong private table owner: ' + path)
            path = f'reference/regeneration/{path}.json'
        kind = 'list' if reader == 'read_frames' else getattr(args[0], 'id', None)
        count = None if reader == 'read_original' else catalog.number(getattr(args[-1], 'value', None))
        yield path, field.value, kind, count, reader == 'read_frames'


def check_spindash(root, paths, entries, load):
    if catalog.SPINDASH not in paths or catalog.sha(catalog.safe(root, catalog.SPINDASH)) != SPINDASH_PIN:
        raise ValueError('Missing or changed advance spin-dash preparer')
    if 'characters' in entries:
        prepared = load('characters')('assets/advance-spindash.json')
        if prepared.get('sourceOwner') != {'path': catalog.SPINDASH, 'sha256': SPINDASH_PIN}:
            raise ValueError('Stale advance spin-dash owner')
    if 'regeneration' not in entries:
        return None
    path = f'reference/regeneration/{catalog.SPINDASH}.json'
    if path not in entries['regeneration']:
        raise ValueError('Missing private table for ' + catalog.SPINDASH)
    doc = load('regeneration')(path)
    catalog.digest(doc['sourceSha256'])
    catalog.digest(doc['catalogSha256'])
    if not isinstance(doc['catalog'], str) or not doc['catalog'] or not isinstance(doc['rects'], list) or len(doc['rects']) != 4:
        raise ValueError('Invalid advance spin-dash source catalog or crops')
    for rect in doc['rects']:
        catalog.number(rect['x'])
        catalog.number(rect['y'])
        if not catalog.number(rect['width']) or not catalog.number(rect['height']):
            raise ValueError('Empty advance spin-dash crop')
    if 'characters' in entries:
        selection = prepared['selection']
        if (doc['sourceSha256'] != prepared['source']['sha256'] or doc['catalog'] != selection['catalog']
                or doc['catalogSha256'] != selection['catalogSha256']
                or [frame['sourceCrop'] for frame in prepared['frames']] != [rect for rect in doc['rects'] for _ in range(2)]):
            raise ValueError('Stale advance spin-dash inputs')
    return path


def typed_table(value, path):
    from engine.core.tables import decode

    try:
        table = decode(value)
    except (TypeError, ValueError) as error:
        raise ValueError('Invalid private table: ' + path) from error
    if not isinstance(table, dict) or not all(isinstance(key, str) for key in table):
        raise ValueError('Invalid private table keys: ' + path)
    return table


def table_consumers(paths, entries):
    prefixes = ('engine/', *(key + '/' for key in entries if key.startswith('zones/')))
    for name in paths:
        if not name.endswith('.py'):
            continue
        if name.startswith('tools/media/') or '/intake/' in name:
            if 'regeneration' in entries:
                yield name
        elif 'shared' in entries and name.startswith(prefixes):
            yield name


def table_inputs(root, entries, load):
    paths = catalog.safe(root, 'tools/assets/source-allowlist.txt').read_text().splitlines()
    owners = {name: key for key, group in entries.items() for name in group
              if name.startswith('reference/regeneration/') or '/tables/' in name}
    tables = {}
    for name in table_consumers(paths, entries):
        source = catalog.safe(root, name).read_text()
        for path, field, kind, count, frames in table_reads(name, source):
            if path not in owners:
                raise ValueError(f'Missing private table for {name}: {path}')
            if path not in tables:
                tables[path] = typed_table(load(owners[path])(path), path)
            if field not in tables[path]:
                raise ValueError(f'Missing private table entry: {path} {field}')
            value = tables[path][field]
            if type(value).__name__ != kind or count is not None and len(value) != count:
                raise ValueError(f'Incorrect private table shape: {path} {field}')
            if frames and (not value or any(type(item) is not int or not 0 <= item < 128 for item in value)):
                raise ValueError(f'Invalid animation operand: {path} {field}')
    if 'regeneration' in entries or 'characters' in entries:
        spindash = check_spindash(root, paths, entries, load)
        if unused := entries.get('regeneration', {}).keys() - tables.keys() - {spindash}:
            raise ValueError('Regeneration file without a consumer: ' + min(unused))


def check(root, entries, sources=None, *, assets=None, reader=None, development=False):
    catalog.require_sk_inputs(entries)
    inputs = Inputs(assets or root, entries, reader)
    shared = entries.get('shared', {})
    if set(catalog.RUNTIME) <= entries.keys() or any(name.startswith('reference/ending/') for name in shared):
        decoded_map(root, shared, inputs.load('shared'), 'ending', 1, (27, 0, 0))
    maps = {item['id']: item['maps'] for item in catalog.read(catalog.safe(root, 'engine/maps.json'))['zones']}
    sk_zones = [zone for zone in catalog.ZONES_SK if 'zones/' + zone in entries]
    audio = _load_audio_state(root, inputs, maps) if sk_zones else None
    for zone in sk_zones:
        zone_inputs(root, zone, inputs, maps[zone], sources, audio=audio, development=development)
    if 'scratch-sk' in entries:
        scratch_inputs(inputs)
    if 'shared' in entries:
        constants = catalog.read(catalog.safe(root, 'engine/constants.json'))
        for name in constants['ENGINE_TABLES']:
            if name not in shared:
                raise ValueError('Missing shared engine table: ' + name)
    table_inputs(root, entries, inputs.load)
