# engine/presentation/audio.py
# route a zone's sonic 3 effects & music loops and modern sonic's unleashed move sounds & voice

from collections.abc import Callable
import hashlib
import io
import json
import os
from pathlib import Path
import re
from typing import Required, TypedDict
import wave

from engine.core.acts import act_shown, dispatch_act, for_act
from engine.core.maps import zone_maps
from engine.core.blocks import V, block, broadcast, call, floor, join, procedure, receive, scalar, stop, until, when
from engine.player.characters import CHAR, characters_live
from engine.core.js_compat import coalesce, js_truthy
from engine.presentation.menus import VOLUME_DEFAULTS

from engine.core.audio_targets import MUSIC_TARGET, EFFECTS_TARGET, BOOST_LOOP_TARGET, VOICE_TARGET


def play(name):
    return block('sound_play', {'SOUND_MENU': name})


def play_until_done(name):
    return block('sound_playuntildone', {'SOUND_MENU': name})


def volume(value):
    return block('sound_setvolumeto', {'VOLUME': value})


def live():
    return V.mode.eq('play')


# the results card is up: Obj_LevelResultsWait's mus_GotThroughAct is the last music until the results end, so no track
# starts or restarts under the tally (the act's own plays on until the jingle)
def results():
    return V.s3k_transition_state.eq(2)


def stop_workers():
    return stop('other scripts in sprite')


# every sound on every sprite; only audio_stop runs it here, and engine/game.py's fresh loads run their own
def stop_all():
    return block('sound_stopallsounds')


def hide():
    return block('looks_hide')


# the cues the engine itself sends (moves, shields, water, rings, monitors, springs, checkpoints, moving spikes, the
# shot pool & the results tally) w/ hydrocity's sounds; a zone's effectNames maps each, or passes this map as is.
# modern sonic's moves take day sonic's unleashed sounds; the world, objects & sonic 3 abilities keep their rips
ENGINE_EFFECTS = {
    'sfx_ring': 'ring', 'sfx_hit': 'break', 'sfx_spring': 'spring', 'sfx_checkpoint': 'checkpoint',
    'sfx_jump': 'unleashed-jump', 'sfx_boost': 'unleashed-boost', 'sfx_homing': 'unleashed-homing', 'sfx_dash': 'dash',
    'sfx_brake': 'skid', 'sfx_splash': 'splash', 'sfx_projectile': 'projectile', 'sfx_switch': 'switch',
    'sfx_water_skid': 'water-skid', 'sfx_fire_shield': 'fire-shield', 'sfx_bubble_shield': 'bubble-shield',
    'sfx_lightning_shield': 'lightning-shield', 'sfx_fire_attack': 'fire-attack', 'sfx_bubble_attack': 'bubble-attack',
    'sfx_electric_attack': 'electric-attack', 'sfx_register': 'register', 'sfx_big_ring': 'big-ring',
    'sfx_spike_move': 'spike-move',
}
# the cues the engine owns outright, w/ no zone mapping: the 1-up jingle as an effect over the act-complete tally, which
# the music sprite plays from its own jingle record, since scratch-audio decodes & keeps every record separately
OWNED_EFFECTS = {'sfx_one_up': '1-up'}
ENDING_EFFECTS = {'s3k_ending_wind': 'wind-quiet', 's3k_ending_land': 'mecha-land'}
# the engine catalog's one-shot jingles, which every build's music sprite holds for music_once
JINGLES = ['1-up', 'game-over', 'emerald']
# private edge events keep playback outside the receiver restarted by each audio tick; a hit that drops no rings (a
# shield's, or a zone's hurtGuard knockback) plays HurtCharacter's sfx_Death w/o the death line (s3k_watch_hit)
WATCHED_EFFECTS = {
    's3k_watch_death': 'death', 's3k_watch_ring_loss': 'ring-loss', 's3k_watch_hit': 'death', 's3k_watch_roll': 'roll',
    's3k_watch_spindash': 'spindash', 's3k_watch_stomp': 'unleashed-stomp',
    's3k_watch_stomp_land': 'unleashed-stomp-land',
}
BOOST_LOOP = 'unleashed-boost-loop'
# unleashed's walk steps: water while running on the surface, metal plate on an object, concrete on the ground, none submerged
STEP_SURFACES = ['conc', 'mtlp', 'watr']
STEP_TAKES = 5
STEP_NAMES = [f'unleashed-step-{surface}-{take}' for surface in STEP_SURFACES for take in range(1, STEP_TAKES + 1)]

# sonic's air underwater (engine/world/air.py) in a zone w/ water (wetActs): its warning chime cue, the drown's sound (the
# death watch's, by s3k_death_cause) & mus_Drowning, which plays once & ends before he drowns
AIR_EFFECTS = {'sfx_air_ding': 'air-ding'}
AIR_WATCHED = {'s3k_watch_drown': 'drown'}
# a characters build's own cues (turbowarp only, engine/player/characters.py characters_live): tails' Tails_Move_FlySwim
# sfx_Flying & sfx_FlyTired (assets/characters-catalog.json, apart from marble garden's own flying) & knuckles'
# Knuckles_Gliding_HitWall sfx_Grab, Knuckles_Fall_From_Glide sfx_GlideLand & Knuckles_Sliding sfx_GroundSlide
CHARACTER_EFFECTS = {'sfx_char_fly': 'char-flying', 'sfx_char_fly_tired': 'char-fly-tired',
                     'sfx_char_grab': 'knuckles-grab', 'sfx_char_glide_land': 'knuckles-glide-land',
                     'sfx_char_slide': 'knuckles-ground-slide'}
DROWNING = 'drowning'

# the engine catalog's shared tracks that open w/ an intro (the driver's loop starts after it): each plays its intro once,
# then loops one driver pass, wherever a zone requests the track
ENGINE_INTROS = {'miniboss': 'miniboss-intro', 'invincibility': 'invincibility-intro'}


# continuous sfx ids from sonic3k.constants.asm (sfx__FirstContinuous $BC..$DB) plus tails' flight loop, stopped on
# &k death & act changes via stop_workers on S3K SFX
SK_CONTINUOUS_MIN = 0xBC
SK_CONTINUOUS_MAX = 0xDB
SK_CONTINUOUS_EXTRA = frozenset({'char-flying', 'char-fly-tired'})


def _is_sk_continuous(sound):
    if sound is None:
        return False
    if sound['name'] in SK_CONTINUOUS_EXTRA:
        return True
    ident = sound.get('soundTestId')
    return isinstance(ident, str) and bool(re.fullmatch('[0-9a-fA-F]{2}', ident)) and SK_CONTINUOUS_MIN <= int(ident, 16) <= SK_CONTINUOUS_MAX


# a sound's name, or None for no sound (js's sound?.name)
def _name_of(sound):
    return None if sound is None else sound['name']


# the boss music hydrocity & marble garden share, spread into a zone's descriptor (opt-in: an engine default would give
# a zone w/o the arena loop the miniboss track): act 1's miniboss arena plays mus_Miniboss's intro once before its loop,
# and act 2's end boss the end boss intro once before its loop
def _boss_track(has, by_name):
    return by_name.get('miniboss') if has(1) else None


def _boss_music_start(*, acts, has, music, boss_music=None):
    boss_name = _name_of(boss_music)
    return [
        [V.s3k_music_name.set(music['name'] if boss_name is None else boss_name),
         V.s3k_music_intro.set(ENGINE_INTROS.get(boss_name, ''))] if has(1) else [],
        for_act(acts, 2, [V.s3k_music_name.set('end-boss'), V.s3k_music_intro.set('end-boss-intro')]),
    ]


BOSS_MUSIC = {'bossTrack': _boss_track, 'bossMusicStart': _boss_music_start}

# MusicList selects the loaded map. arena events subsequently replace it, including the crane and giant robot
SK_BOSSES = {
    'mushroom-hill': ('miniboss', 'end-boss'),
    'flying-battery': ('miniboss', 'end-boss'),
    'sandopolis': ('miniboss', 'end-boss'),
    'lava-reef': ('miniboss', 'end-boss', 'end-boss'),
    'hidden-palace': ('knuckles',),
    'sky-sanctuary': ('end-boss', 'end-boss'),
    'death-egg': ('miniboss', 'end-boss', 'final-boss'),
    'doomsday': ('doomsday-act1',),
}
# fbz2's laser, the hpz/ssz scenes and the mecha sonic phases can change tracks without a map change
SK_PHASES = {
    'flying-battery': ('miniboss',),
    'lava-reef': ('knuckles', 'lava-reef-act2'),
    'hidden-palace': ('miniboss', 'end-boss'),
    'sky-sanctuary': ('final-boss', 'doomsday-act1', 'credits'),
    'death-egg': ('credits',),
    'doomsday': ('credits',),
}
SK_MUSIC_IDS = {
    'miniboss': '2e', 'end-boss': '19', 'knuckles': '1f', 'invincibility': '2c', 'final-boss': '30',
    'act-complete': '29', 'emerald': '2b', '1-up': '2a', 'game-over': '27', 'credits': 'dc',
}
for zone_id in SK_BOSSES:
    for entry in zone_maps(zone_id):
        if SK_MUSIC_IDS.setdefault(entry['audio'], entry['musicId']) != entry['musicId']:
            raise ValueError(f"Conflicting map audio for {entry['audio']}")


# runtime stages carry the engine catalog's provenance digest but omit music-rom.json.
# only these cues have neither a song nor a piece in that specific recording set.
SK_ROM_DIGEST = 'f385cb5e732edaa4afca67ba379b431bccc49cba822ab589495abaab71c97408'
SK_ENGINE_MUSIC = {*JINGLES, DROWNING, 'act-complete', 'end-boss', 'end-boss-intro',
                   *ENGINE_INTROS, *ENGINE_INTROS.values()}
SK_UNAVAILABLE = {
    'flying-battery-act1', 'flying-battery-act2', 'sandopolis-act1', 'sandopolis-act2',
    'lava-reef-act1', 'lava-reef-act2', 'sky-sanctuary-act1', 'death-egg-act1', 'death-egg-act2',
    'doomsday-act1', 'final-boss', 'credits',
}
# the two pieces shared by mushroom hill, lava reef and hidden palace, from the supplied flacs and decoded wavs
KNUCKLES_PIECES = {
    'intro': ('c057105f140144d1b9e84e45a35b2ae9c43247531ea5023030f4efaea7d003bb',
              '9e871a3aed1f00ef6dcdc5412bcd15c517c183b3258464a4433ab60b85dcddb8', 844, 9675,
              '6f85a7a5669487db87ac0291d56ef2dc63aa5ade5df942f9d417ddc5147560e4'),
    'loop': ('7b85da2da44f3587841738d1b99e5b0e1f7e9ec13e706991cc22e67875e10c39',
             '8c7d62d247e5e675739c172d713d68bf8a2486ef5e33fd326bb871282e341c35', 2044570, 2723114,
             '9b9cc368bce2bebaeb2b55cda8c72af2c83c07735d4598219709633b52c82c15'),
}
# the intake's mp3, decoded samples, loop start & period, then the admitted intro & loop wavs and their pcm hashes
MHZ_RECORDINGS = {
    'mushroom-hill-act1': (
        'mus_MHZ1', '3edcb91d003189acd7d14869f9d81d4920aeddd4d12224a17d983c69189fd411',
        'dd539fa1d074f314d37664fff98ff262e6664eafa0f05249d904ec73592efdfb', 171865, 1815449,
        '5e5fb45fe62c7137b5460473845e36c42de251f63eb2474e9bf28a2abb2dac55',
        'ee24ec591eb9240bb4ee91ef2944c8a5f18530150bbaa32334d0af8f30a45db5',
        'd71dd99e9c7f82f48b826d2d4a052d9d2d06ccb9e505d7b67d36827465bc7bc2',
        '801e6bb6420972d8d3abb5d7bfccef9af9683bd846c7ba7f4b0e07863c353929'),
    'mushroom-hill-act2': (
        'mus_MHZ2', 'b59bc692a7a65f47bba983a8e2660ae0b07cc60a7ec037e88a066d35987fab57',
        '9dd4d07854c4ad430ac6d320c3ba2ba3e999af55808579e7a6cd7a4c2e63a536', 119622, 1736804,
        '10cef17150f326eff38b5bf59ddb3aa97dc0842f5656363cfa9dd4781cf0bb8a',
        '7c486597e251f5c8505981b54874ed46efe30c2237060b2accd134bff255d937',
        '5df9e7b9eb74006b3cc9b0952c9d76b296f251bbc5325423cf702470e8307d5e',
        '37d17dc51b19f0cc728f31573018190df6c9097d1aefa22ea1cee1f7647b432f'),
}
# non-knuckles released v3 flacs: piece -> (flac sha, wav sha, decoded pcm sha), for staged builds without s3 zones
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
# runtime stages omit intake modules. pin the reviewed name/id pairs together with their verified rip identities.
SK_EFFECT_PINS = {
    'mushroom-hill': '6ff0df04968f275956e30b05a936cbb226224c732d0997d1f92a191d9e3486ef',
    'flying-battery': '576d797ec47549968b7dcd5a32af83663f44b39e4cfac1229e1dcddd120a53dc',
    'sandopolis': 'a8117b0803f13097a439af397a00f2c874393f9fe5552e5b80e0303177dd89eb',
    'lava-reef': '25d5f91b575c3c722c9cd5c9ae489ebc7544ed0f875b3506e382502162b2486a',
    'hidden-palace': 'b60ca4be141e83f13a7a6d8fd278a3cf011c34b7da3bbe5254b681a9431631a9',
    'sky-sanctuary': '413032e8265dbd2191478aacd8dc9eae2a6b32789b10313af5164b0688811f7e',
    'death-egg': 'f1795986bb15ce57d00d391ca852bf08dfcdfa643d665b766a942c7b9c4f21ae',
    'doomsday': 'bc716c9abcd02b4445c18bedb8a6f2057dc3e287ec7a3ee524eb406c3a4722b2',
}


def sk_sound_index(sounds, *, catalog=None):
    """Keep the first record the archive imports, rejecting conflicting copies before flattening."""
    by_name = {}
    for sound in sounds:
        name = sound['name']
        previous = by_name.setdefault(name, sound)
        if previous is not sound and json.dumps(previous, sort_keys=True) != json.dumps(sound, sort_keys=True):
            raise ValueError(f'Conflicting sound records for {name}')
        if 'missingMusic' in sound and (name != 'ring' or not sound['missingMusic']
                                        or os.environ.get('MSIS3_SK_INCOMPLETE_AUDIO') != '1'):
            raise ValueError(f'Invalid missing music marker on {name}')
    if catalog is not None:
        ring = by_name.get('ring', {})
        absent = object()
        if catalog.get('missingMusic', absent) != ring.get('missingMusic', absent):
            raise ValueError('Catalog and ring disagree on missing music')
        if any('missingMusic' in group for key, group in catalog.items() if re.fullmatch(r'act\d+', key)):
            raise ValueError('Unexpected per-map missing music marker')
    return by_name


def _check_sk_source(sound, name, part, start, end):
    piece = name + '-intro' if part == 'intro' else name
    if name in MHZ_RECORDINGS:
        label, mp3, pcm, seam, period, intro, loop, _, _ = MHZ_RECORDINGS[name]
        source = f'reference/mushroom-hill/audio/{name}-drive.mp3'
        cut = (0, seam, intro) if part == 'intro' else (seam, seam + period, loop)
        if ('renderStartSample' in sound or 'renderEndSample' in sound
                or sound.get('sourcePath') != source or sound.get('sourceSha256') != mp3
                or sound.get('path') != f'zones/mushroom-hill/assets/sounds/{piece}.wav'
                or sound.get('songLabel') != label or sound.get('recordingPcmSha256') != pcm
                or (start, end, sound['sha256']) != cut):
            raise ValueError(f'Wrong recording for {piece}')
        return
    if (sound.get('sourcePath') != f'reference/s3k/music-rom/{piece}.flac'
            or sound.get('sourceProvenance') != 'reference/s3k/music-rom/music-rom.json'
            or any(key in sound for key in ('recordingPcmSha256', 'recordingStartSample', 'recordingEndSample'))):
        raise ValueError(f'Wrong recording for {piece}')
    if name == 'knuckles':
        *expected, pcm = KNUCKLES_PIECES[part]
        identity = (sound['sourceSha256'], sound['sha256'], start, end)
        paths = {f'zones/{zone}/assets/sounds/{piece}.wav' for zone in ('mushroom-hill', 'lava-reef', 'hidden-palace')}
        if (identity != tuple(expected) or sound.get('songLabel') != 'mus_Knuckles'
                or sound.get('path') not in paths or sound.get('hasIntro', True) is not True
                or ('pcmSha256' in sound and sound['pcmSha256'] != pcm)):
            raise ValueError(f'Changed recording for {piece}')


def _check_sk_piece(sound, name, part):
    count = sound.get('sampleCount')
    for key in ('sha256', 'sourceSha256'):
        if not isinstance(sound.get(key), str) or not re.fullmatch('[a-f0-9]{64}', sound[key]):
            raise ValueError(f'Unverified {key} for {name} {part}')
    if (not isinstance(sound.get('songId'), str) or sound['songId'].lower().removeprefix('$') != SK_MUSIC_IDS[name]
            or sound.get('part') != part
            or sound.get('sampleRate') != 44100 or sound.get('channels') != 2 or type(count) is not int or count < 1):
        raise ValueError(f'Invalid recording metadata for {name} {part}')
    if part == 'loop':
        if sound.get('loop') is not True or sound.get('loopStartSample') != 0 or sound.get('loopEndSample') != count:
            raise ValueError(f'Unverified loop boundaries for {name}')
    elif sound.get('loop') or sound.get('loopStartSample') is not None or sound.get('loopEndSample') is not None:
        raise ValueError(f'Unexpected loop for {name} {part}')
    prefix = 'recording' if 'recordingPcmSha256' in sound else 'render'
    start, end = sound.get(prefix + 'StartSample'), sound.get(prefix + 'EndSample')
    if type(start) is not int or type(end) is not int or start < 0 or end - start != count:
        raise ValueError(f'Unmeasured cut for {name} {part}')
    _check_sk_source(sound, name, part, start, end)


def _sk_tracks(names, by_name):
    tracks, intros = [], {}
    for name in dict.fromkeys(names):
        if name not in by_name:
            raise ValueError(f'Missing required recording for {name}')
        sound = by_name[name]
        once = name in (*JINGLES, 'act-complete', 'credits')
        _check_sk_piece(sound, name, 'once' if once else 'loop')
        intro = name + '-intro'
        if intro in by_name:
            if once or sound.get('hasIntro') is False:
                raise ValueError(f'Unexpected intro for {name}')
            _check_sk_piece(by_name[intro], name, 'intro')
            intros[name] = intro
            tracks.append(intro)
        elif not once and (name in {'knuckles', 'miniboss', 'end-boss', 'invincibility'}
                           or name.startswith('mushroom-hill-') or sound.get('hasIntro') is not False):
            raise ValueError(f'Missing intro or verified loop-only recording for {name}')
        tracks.append(name)
    return tracks, intros


def _check_admitted_cut(root, zone_id, piece, sound, cut):
    # only the decoded wav ships with the zone. its pcm must match the independent engine intake.
    path = f'zones/{zone_id}/assets/sounds/{piece}.wav'
    fields = ('part', 'songId', 'songLabel', 'sourcePath', 'sourceSha256', 'sourceProvenance', 'sampleCount',
              'renderStartSample', 'renderEndSample', 'hasIntro', 'pcmSha256')
    if (sound.get('path') != path or any(key not in cut or key not in sound
                                         or type(sound[key]) is not type(cut[key]) or sound[key] != cut[key]
                                         for key in fields)):
        raise ValueError(f'Unverified recording for {piece}')
    payload = (root / path).read_bytes()
    if hashlib.sha256(payload).hexdigest() != sound.get('sha256'):
        raise ValueError(f'Changed recording for {piece}')
    with wave.open(io.BytesIO(payload), 'rb') as audio:
        if ((audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getnframes())
                != (44100, 2, 2, cut['sampleCount'])
                or hashlib.sha256(audio.readframes(audio.getnframes())).hexdigest() != cut['pcmSha256']):
            raise ValueError(f'Wrong decoded samples for {piece}')


def _wav_pcm_digest(path, expected_sha=None):
    payload = path.read_bytes()
    if expected_sha is not None and hashlib.sha256(payload).hexdigest() != expected_sha:
        raise ValueError(f'Changed recording for {path.stem}')
    with wave.open(io.BytesIO(payload), 'rb') as wav:
        return hashlib.sha256(wav.readframes(wav.getnframes())).hexdigest()


def _known_recording_owners(root, engine, counts):
    # a staged build omits s3 zones and music-rom.json. seed all released sources and decoded samples.
    sources = {entry[0]: ('knuckles-intro' if part == 'intro' else 'knuckles')
               for part, entry in KNUCKLES_PIECES.items()}
    samples = {entry[4]: ('knuckles-intro' if part == 'intro' else 'knuckles')
               for part, entry in KNUCKLES_PIECES.items()}
    for name, (flac_sha, _wav_sha, pcm_sha) in RELEASED_RECORDINGS.items():
        sources[flac_sha] = name
        samples[pcm_sha] = name
    for mhz, (_, mp3, full_pcm, *_, intro_pcm, loop_pcm) in MHZ_RECORDINGS.items():
        sources[mp3] = mhz
        samples[full_pcm] = mhz
        samples[intro_pcm] = mhz + '-intro'
        samples[loop_pcm] = mhz
    songs = [record for record in engine['sounds'] if 'songId' in record]
    if len(songs) != len(SK_ENGINE_MUSIC) or {record['name'] for record in songs} != SK_ENGINE_MUSIC:
        raise ValueError('Unexpected engine recording inventory')
    for record in songs:
        name = record['name']
        flac, wav, pcm = RELEASED_RECORDINGS[name]
        if (record.get('sourceSha256'), record.get('sha256'), record.get('pcmSha256', pcm)) != (flac, wav, pcm):
            raise ValueError(f'Changed engine recording for {name}')
        if record.get('path') != f'assets/engine/sounds/{name}.wav':
            raise ValueError(f'Wrong engine recording path for {name}')
        if sources.setdefault(record.get('sourceSha256'), name) != name:
            raise ValueError(f'{name} reuses an existing recording')
        # older engine records lack pcm hashes. only equal lengths can match after a re-encode.
        if record.get('sampleCount') in counts:
            digest = _wav_pcm_digest(root / record['path'], record.get('sha256'))
            if samples.setdefault(digest, name) != name:
                raise ValueError(f'{name} reuses existing decoded samples')
    return sources, samples


def _check_admitted_entry(piece, cut, admitted):
    base = piece.removesuffix('-intro')
    if not isinstance(cut, dict) or base not in SK_UNAVAILABLE or piece == 'credits-intro':
        raise ValueError(f'Unexpected recording for {piece}')
    is_intro = piece.endswith('-intro')
    expected_part = 'intro' if is_intro else ('once' if piece == 'credits' else 'loop')
    has_intro = cut.get('hasIntro')
    if (cut.get('part') != expected_part or type(has_intro) is not bool
            or cut.get('sourcePath') != f'reference/s3k/music-rom/{piece}.flac'
            or cut.get('sourceProvenance') != 'reference/s3k/music-rom/music-rom.json'
            or not isinstance(cut.get('songId'), str)
            or cut['songId'].lower().removeprefix('$') != SK_MUSIC_IDS[base]
            or not isinstance(cut.get('songLabel'), str) or not cut['songLabel']):
        raise ValueError(f'Invalid admitted metadata for {piece}')
    start, end, count = cut.get('renderStartSample'), cut.get('renderEndSample'), cut.get('sampleCount')
    if any(type(n) is not int for n in (start, end, count)) or start < 0 or count < 1 or end - start != count:
        raise ValueError(f'Invalid admitted span for {piece}')
    if is_intro:
        if base not in admitted:
            raise ValueError(f'Intro without a recording for {base}')
        main = admitted[base]
        if (not isinstance(main, dict) or not has_intro or main.get('hasIntro') is not True
                or cut['songId'] != main.get('songId') or cut['songLabel'] != main.get('songLabel')
                or type(main.get('renderStartSample')) is not int or main['renderStartSample'] < end):
            raise ValueError(f'Inconsistent intro metadata for {piece}')
    elif has_intro != (piece + '-intro' in admitted):
        raise ValueError(f'Inconsistent intro inventory for {piece}')


def _check_recording_owners(root, engine, admitted):
    for piece, cut in admitted.items():
        _check_admitted_entry(piece, cut, admitted)
    counts = {cut.get('sampleCount') for cut in admitted.values()}
    sources, samples = _known_recording_owners(root, engine, counts)
    for piece, cut in admitted.items():
        for owners, key in ((sources, 'sourceSha256'), (samples, 'pcmSha256')):
            digest = cut.get(key)
            if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError(f'Unverified {key} for {piece}')
            if owners.setdefault(digest, piece) != piece:
                raise ValueError(f'{piece} reuses the recording for {owners[digest]}')


def _admitted_cuts(root, engine):
    sources = [source for source in engine['sources'] if source['id'] == 'rom-music']
    if len(sources) != 1:
        raise ValueError('Expected one recording inventory')
    source = sources[0]
    if source.get('sha256') == SK_ROM_DIGEST:
        if 'skPieces' in source:
            raise ValueError('Unexpected additions to the pinned recording inventory')
        _check_recording_owners(root, engine, {})
        return {}
    admitted = source.get('skPieces')
    if (not isinstance(admitted, dict) or not admitted or not re.fullmatch('[a-f0-9]{64}', source.get('sha256', ''))
            or source.get('path') != 'reference/s3k/music-rom/music-rom.json'
            or source.get('rom', {}).get('skdisasmCommit') != '044fa46725c71187399e13f5ddb70e11d32dc024'):
        raise ValueError('Unrecognized recording inventory')
    _check_recording_owners(root, engine, admitted)
    return admitted


def _shared_recording_digests(engine):
    shared = {record['sha256'] for record in engine['sounds'] if 'songId' in record}
    shared.update(entry[1] for entry in KNUCKLES_PIECES.values())
    shared.update(entry[1] for entry in RELEASED_RECORDINGS.values())
    for *_, intro, loop, _, _ in MHZ_RECORDINGS.values():
        shared.update((intro, loop))
    return shared


def _check_zone_admitted(root, zone_id, required, admitted, by_name, engine):
    shared = _shared_recording_digests(engine)
    for name in required:
        for piece in (name, name + '-intro'):
            if (piece in admitted) != (piece in by_name):
                raise ValueError(f'Inconsistent recording for {piece}')
            if piece in admitted:
                if by_name[piece].get('sha256') in shared:
                    raise ValueError(f'{piece} reuses a shared recording')
                _check_admitted_cut(root, zone_id, piece, by_name[piece], admitted[piece])


def _check_sk_inventory(zone_id, names, missing, by_name):
    root = Path(__file__).resolve().parents[2]
    engine = json.loads((root / 'assets/engine-catalog.json').read_bytes())
    required = names & SK_UNAVAILABLE
    admitted = _admitted_cuts(root, engine)
    admitted_bases = {piece.removesuffix('-intro') for piece in admitted}
    if missing != sorted(required - admitted_bases):
        raise ValueError(f'Recordings disagree with the admitted inventory for {zone_id}')
    expected = SK_ENGINE_MUSIC | names.difference(missing)
    expected.update(name + '-intro' for name in names if name in MHZ_RECORDINGS or name == 'knuckles')
    expected.update(piece for piece in admitted if piece.removesuffix('-intro') in required)
    actual = {name for name, record in by_name.items()
              if name.removesuffix('-intro') in SK_MUSIC_IDS or name in RELEASED_RECORDINGS
              or 'songId' in record or 'sourceProvenance' in record or 'recordingPcmSha256' in record}
    if actual != expected:
        raise ValueError(f'Missing or unexpected recordings for {zone_id}: {sorted(actual ^ expected)}')
    if 'knuckles' in names:
        for piece in ('knuckles-intro', 'knuckles'):
            if by_name.get(piece, {}).get('path') != f'zones/{zone_id}/assets/sounds/{piece}.wav':
                raise ValueError(f'Missing or misplaced {piece} for {zone_id}')
    _check_zone_admitted(root, zone_id, required, admitted, by_name, engine)
    for record in engine['sounds']:
        if 'songId' in record and record['name'] in by_name and by_name[record['name']] != record:
            raise ValueError(f"Changed engine recording for {record['name']}")
    # mushroom hill has its own effect routing, so it doesn't request the generated cue map
    if zone_id == 'mushroom-hill':
        _sk_effects(zone_id, by_name)
    if missing:
        _check_development_music(root, zone_id, missing, by_name)


def _check_development_music(root, zone_id, missing, by_name):
    if os.environ.get('MSIS3_SK_INCOMPLETE_AUDIO') != '1':
        raise ValueError(f'Incomplete music for {zone_id}: {missing}')
    omitted = {SK_MUSIC_IDS[name] for name in missing}
    for sound in by_name.values():
        if 'songId' in sound and (not isinstance(sound['songId'], str)
                                  or sound['songId'].lower().removeprefix('$') in omitted):
            raise ValueError(f'Unexpected recording for missing song: {sound["name"]}')
    for name in missing:
        for piece in (name, name + '-intro'):
            path = root / 'reference/s3k/music-rom' / (piece + '.flac')
            wav = root / 'zones' / zone_id / 'assets/sounds' / (piece + '.wav')
            if path.exists(follow_symlinks=False) or wav.exists(follow_symlinks=False):
                raise ValueError(f'Cannot omit supplied recording for {piece}')


def _sk_missing_music(zone_id, by_name, held):
    # check the whole intake, even if this build only holds an act with complete music
    ring = by_name.get('ring', {})
    missing = ring.get('missingMusic', [])
    names = {entry['audio'] for entry in zone_maps(zone_id)}
    names.update(SK_BOSSES[zone_id], SK_PHASES.get(zone_id, ()))
    if zone_id == 'mushroom-hill':
        names.add('knuckles')
    absent = names.difference(by_name)
    if missing != sorted(absent) or ('missingMusic' in ring and not missing):
        raise ValueError(f'Missing or inconsistent recordings for {zone_id}: {sorted(absent)}')
    _check_sk_inventory(zone_id, names, missing, by_name)
    for name in missing:
        if name + '-intro' in by_name:
            raise ValueError(f'Intro without a recording for {name}')
    _sk_tracks(sorted(names.difference(absent, held)), by_name)
    return missing


def _sk_effects(zone_id, by_name):
    inventory = by_name.get('ring', {}).get('requiredEffects')
    folder = 'reference/s3k/sonic3-sfx/Sonic 3K/'
    if zone_id == 'mushroom-hill':
        pairs = [(name, sound.get('soundTestId')) for name, sound in by_name.items()
                 if name not in CHARACTER_EFFECTS.values() and sound.get('path', '').startswith(folder)]
    else:
        if not isinstance(inventory, dict) or inventory.get('33') != 'ring':
            raise ValueError(f'Missing effect inventory for {zone_id}')
        pairs = [(name, ident) for ident, name in inventory.items()]
    identities = []
    for name, ident in pairs:
        sound = by_name.get(name, {})
        path = f'{folder}S3K_{ident}.wav'
        if (sound.get('soundTestId') != ident or sound.get('sampleRate') != 44100 or sound.get('channels') != 2
                or sound.get('path') != path or sound.get('sourcePath') != path
                or sound.get('sha256') != sound.get('sourceSha256')):
            raise ValueError(f'Missing or unverified effect {name} for {zone_id}')
        identities.append((name, ident, sound.get('sha256'), sound.get('sampleCount'), sound.get('bytes')))
    if hashlib.sha256(json.dumps(sorted(identities)).encode()).hexdigest() != SK_EFFECT_PINS[zone_id]:
        raise ValueError(f'Changed effect inventory or recording for {zone_id}')
    return {'sfx_' + name.replace('-', '_'): name for name, _ in pairs}


def create_sk_audio(*, zone_id, sounds, acts, view, effect_names=None):
    """Build a lock-on zone's music workers from internal maps, including non-selectable arenas."""
    tracks = {entry['act']: entry['audio'] for entry in zone_maps(zone_id)}
    bosses = SK_BOSSES[zone_id]
    by_name = sk_sound_index(sounds)
    names = [*(tracks[act] for act in acts), *(bosses[act - 1] for act in acts),
             *SK_PHASES.get(zone_id, ()), 'act-complete', 'invincibility', *JINGLES]
    missing = _sk_missing_music(zone_id, by_name, names)
    streamed, intros = _sk_tracks((name for name in names if name not in missing), by_name)
    effects = _sk_effects(zone_id, by_name)
    effects.update(ENGINE_EFFECTS)
    effects.update(effect_names or {})
    if zone_id == 'doomsday':
        # a repeated broadcast restarts its first receiver in place, even across death in a multi-tick frame
        for event in ('sfx_explode', 'sfx_boss_explosion'):
            effects[event + '_after_death'] = effects[event]

    def start_boss(**_):
        def pick(act):
            return [V.s3k_music_name.set(bosses[act - 1])]

        return [
            dispatch_act(acts, pick),
            when(~V.s3k_music_override.eq('') & ~V.s3k_music_override.eq('fade'),
                 [V.s3k_music_name.set(V.s3k_music_override)]),
        ]

    zone = {
        'skZone': zone_id, 'tracks': tracks, 'effectNames': effects, 'intros': intros,
        'bossTrack': lambda has, catalog: catalog.get(bosses[acts[0] - 1]),
        'bossMusicStart': start_boss, 'streamedTracks': lambda has: streamed,
    }
    return _AudioBuilder(zone, list(by_name.values()), acts, view, missing_music=missing).build()


# acts lists the acts this build holds; a single-act build carries only that act's tracks & cues; view is the build's
# profile, whose frame covers ticksPerFrame ticks (or the display-rate clock's count)
# every field an audio descriptor may set; create_audio throws on any other
AUDIO_FIELDS = ('effectNames', 'tracks', 'actEffects', 'bossTrack', 'streamedTracks', 'intros', 'validate', 'bossEffects',
                'bossMusicStart', 'voiceExtras', 'apparentAct', 'wetActs', 'skZone')


class AudioDescriptor(TypedDict, total=False):
    """A zone's audio descriptor (AUDIO_FIELDS; see zones/hydrocity/world/audio.py): act tracks & cues, the rest opt-in.

    by_name is the sounds by name (js's Map) & has(act) tests the held acts; the hooks get both as is.
    """

    # every cue -> its sound, in receiver order
    effectNames: Required[dict[str, str]]
    # act -> its loop
    tracks: Required[dict[int | str, str]]
    # act -> the cues only that act sends
    actEffects: dict[int | str, list[str]]
    # (has, by_name) -> the arena's loop sound, or None
    bossTrack: Callable[..., dict | None]
    # (has) -> the other tracks the build streams, in order (each held act's track must be the act music or one of them)
    streamedTracks: Callable[..., list[str] | None]
    # track -> the intro played once before it
    intros: dict[str, str]
    # (by_name, has): the zone's own checks, which raise
    validate: Callable[..., None]
    # (by_name) -> boss cues -> sounds
    bossEffects: Callable[..., dict[str, str] | None]
    # bossMusicStart(acts=, has=, music=, boss_music=) -> boss_music_start's track picks
    bossMusicStart: Callable[..., list | None]
    # (say) -> more voice lines
    voiceExtras: Callable[..., list | None]
    # the act track follows the shown act (engine/core/acts.py act_shown)
    apparentAct: bool
    # the acts w/ water (engine/world/air.py wet_acts), whose air's chime, drown & drowning track a build holding one carries
    wetActs: list[int]
    skZone: str


# zone.hook?.(...): a hook the zone leaves out gives None
def _call_hook(zone, name, *args, **kwargs):
    hook = zone.get(name)
    return None if hook is None else hook(*args, **kwargs)


# an act-keyed map (tracks, actEffects) by act number: a js object's keys are strings, so a twin may key acts 1 & 2 and
# a json case '1' & '2'; both read the same
def _by_act(mapping):
    return {int(act): value for act, value in mapping.items()}


# a value in a thrown message as js concatenates it: a missing one (None) reads 'undefined'
def _text(value):
    return 'undefined' if value is None else value


# a sound's own fields by name, leaving out any the record lacks (JSON.stringify drops an undefined value)
def _fields(sound, *names):
    return {name: sound[name] for name in names if name in sound}


# a sound's loop span for the mapping: a missing or null loop point is the whole recording
def _loop_span(sound):
    start, end = sound.get('loopStartSample'), sound.get('loopEndSample')
    span = {'loopStartSample': 0 if start is None else start}
    if end is not None:
        span['loopEndSample'] = end
    elif 'sampleCount' in sound:
        span['loopEndSample'] = sound['sampleCount']
    return span


# the voice option silences the lines but keeps their cooldowns & take counters running
def _say(name, cooldown):
    line = 'unleashed-voice-' + name if isinstance(name, str) else join('unleashed-voice-', name)
    return [when(V.opt_voice, [play(line)]), V.s3k_voice_cooldown.set(cooldown)]


# audio_update comes once a drawn frame, so the cooldown counts down by the frame's ticks, stopping at 0
def _voice_cool_down(view):
    if view['interpolated']:
        frame_ticks = V.hfr_frame_ticks
        count_down = V.s3k_voice_cooldown.change(0 - frame_ticks)
    else:
        frame_ticks = view['ticksPerFrame']
        count_down = V.s3k_voice_cooldown.change(-frame_ticks)
    one_tick = not view['interpolated'] and frame_ticks == 1
    return when(V.s3k_voice_cooldown > 0, [
        count_down,
        [] if one_tick else when(V.s3k_voice_cooldown < 0, [V.s3k_voice_cooldown.set(0)]),
    ])


# defeats at most 2 s apart make a streak; its third defeat says "feeling good" once, over any cooldown, in place of
# that defeat's cheer
def _voice_streak(quiet):
    new_defeats = V.obj_enemy_defeats - V.s3k_voice_defeats
    return when(V.obj_enemy_defeats > V.s3k_voice_defeats, [
        when(V.stage_ticks - V.s3k_voice_streak_tick > 120, [V.s3k_voice_streak.set(0)]),
        V.s3k_voice_streak_tick.set(V.stage_ticks),
        when((V.s3k_voice_streak < 3) & ~(V.s3k_voice_streak + new_defeats < 3), [
            *_say('feeling-good', 60),
        ], else_=[when(quiet, [
            *_say(join('cheer-', V.s3k_voice_cheers % 3 + 1), 20), V.s3k_voice_cheers.change(1),
        ])]),
        V.s3k_voice_streak.change(new_defeats),
    ])


# sonic's render sends a step as each foot plants; the takes cycle in order, as the game has no randomness
def _footstep_script():
    return receive('s3k_audio_sfx_footstep', 'sfx_footstep', [when(live() & ~V.in_water, [
        V.s3k_audio_step.set(V.s3k_audio_step % STEP_TAKES + 1),
        when(V.s3k_water_running, [play(join('unleashed-step-watr-', V.s3k_audio_step))], else_=[
            when(V.obj_standing > 0, [play(join('unleashed-step-mtlp-', V.s3k_audio_step))],
                 else_=[play(join('unleashed-step-conc-', V.s3k_audio_step))]),
        ]),
    ])])


def _media_assignment(target_name, name):
    return {'targetName': target_name, 'sourceId': name, 'name': name}


def _track(sound, *extra, **fields):
    return {'name': sound['name'], 'targetName': MUSIC_TARGET, **_fields(sound, 'durationSeconds', *extra), **fields,
            **_loop_span(sound)}


# the mapping's prose, which describes how the sprites below behave
MAPPING_NOTES = {
    'pause': 'Music and effects mute; music playhead continues. M changes music_volume through the game clock.',
    'loop': 'The source begins at loop start; the non-waited worker restarts the exact loop recording when '
            'playback completes. Scratch scheduling may add a frame between repeats.',
    'lifecycle': 'Title is quiet; a fresh stage load (a new game, restart, zone entry or death respawn) cancels '
                 'every preceding sound, while any other music change stops only the music sprite\'s own '
                 'sounds, so effects, voice lines and the boost loop play on through it; invincibility replaces '
                 'the act loop until its timer expires outside the boss arena; the arena silences the current loop for the boss fade '
                 'wait (121 ticks, 91 for the Marble Garden act 1 miniboss) before starting the admitted miniboss '
                 'loop, which powerups cannot replace; audio_stop ends music and active effects. The act 1 clear '
                 'restores the act 1 track at the signpost, plays act-complete once through music_once, and act 2 '
                 'starts its own track at the act switch; an override track wins over invincibility and the act '
                 'track, and the override fade holds the music silent either side of the Knuckles cutscene theme. '
                 'The Knuckles theme, the boss tracks, invincibility and any act track whose song opens before its '
                 'loop play a separate intro once, then loop one driver pass.',
    'jinglesLifecycle': 'A jingle (act-complete, 1-up, emerald, game-over) arrives through music_once: it stops '
                        'the loop, plays once, and the watch then restarts the requested track from its loop '
                        'start, since Scratch cannot resume a sound mid-way; a boss track the jingle cut restarts '
                        'through boss_music_start, its intro included, and a level track cut inside the boss '
                        'arena, where the watch is shut, through music_start; the watch stays quiet while the '
                        'GAME / TIME OVER panel is up. Nothing follows act-complete: no track starts while the '
                        'results card is up, and the act switch or the next stage starts the next one. A 1-up '
                        'during an act clear plays as the effect sfx_one_up over act-complete instead of cutting '
                        'it, from the one 1-up record on the music sprite. The jingles are encoded as the tier '
                        'of the archive encodes music (tools/core/tiers.mjs).',
}


class _AudioBuilder:
    """The state create_audio's steps share while they validate the zone's descriptor & emit the audio targets.

    __init__ runs the checks in the order the descriptor errors surface; build then makes each sprite in the
    archive's order, so the zone's hooks run in a fixed sequence.
    """

    def __init__(self, zone: AudioDescriptor, sounds, acts, view, *, missing_music=()):
        self.zone, self.sounds, self.acts, self.view = zone, sounds, acts, view
        self.missing_music = missing_music
        self.sk_zone = zone.get('skZone')
        # mushroom hill owns its existing apparent-act timing, story hooks and per-act effects
        if zone.get('tracks', {}).get(1) == 'mushroom-hill-act1':
            self.sk_zone = 'mushroom-hill'
        self.ending = 'credits' in SK_PHASES.get(self.sk_zone, ())
        self.super_music = bool(self.sk_zone) and self.sk_zone != 'doomsday'
        self._check_descriptor()
        self._read_cues()
        self._find_music()
        self._check_act_tracks()
        self._check_catalog()
        self._derive_music_blocks()

    def has(self, act):
        return act in self.acts

    def _check_descriptor(self):
        for key in self.zone:
            if key not in AUDIO_FIELDS:
                raise ValueError('Unknown audio descriptor field ' + key)
        if not js_truthy(self.view):
            raise ValueError('createAudio needs the build profile (view) for its frame ticks')

    def _read_cues(self):
        zone = self.zone
        self.effect_names, self.tracks = zone['effectNames'], _by_act(zone['tracks'])
        if self.sk_zone:
            self.effect_names = {**self.effect_names, 'sfx_super_transform': 'super-transform'}
        if self.ending:
            self.effect_names.update(ENDING_EFFECTS)
        self.act_effects = {1: [], 2: [], **_by_act(coalesce(zone.get('actEffects'), {}))}
        for event in ENGINE_EFFECTS:
            if not js_truthy(self.effect_names.get(event)):
                raise ValueError('The zone maps no sound to the engine cue ' + event)

    # the act music, the boss & invincibility tracks, & the zone's own checks & streamed tracks
    def _find_music(self):
        zone, has = self.zone, self.has
        self.music_name = self.tracks.get(self.acts[0])
        self.music = next((sound for sound in self.sounds if sound['name'] == self.music_name), None)
        if self.music is None and self.music_name not in self.missing_music:
            raise ValueError('Act music has not been admitted to the sound catalog: ' + _text(self.music_name))
        if self.sk_zone == 'mushroom-hill':
            self.by_name = sk_sound_index(self.sounds)
            self.sounds = list(self.by_name.values())
            _sk_missing_music(self.sk_zone, self.by_name, ())
        else:
            self.by_name = {sound['name']: sound for sound in self.sounds}
        self.boss_music = _call_hook(zone, 'bossTrack', has, self.by_name)
        self.invincibility_music = self.by_name.get('invincibility')
        if self.invincibility_music is None:
            raise ValueError('Invincibility music has not been admitted to the sound catalog')
        _call_hook(zone, 'validate', self.by_name, has)
        self.live_music = coalesce(_call_hook(zone, 'streamedTracks', has), [])

    # each held act's track must be in the sound catalog & the music sprite (the act music, or a streamed track), or that
    # act would play silence
    def _check_act_tracks(self):
        for act in self.acts:
            track = self.tracks.get(act)
            if track in self.missing_music:
                continue
            if track not in self.by_name:
                raise ValueError(f'Act {act} music is missing: {_text(track)}')
            if track != self.music_name and track not in self.live_music:
                raise ValueError(f'Act {act} music is not in the music sprite: {_text(track)}')

    # every jingle, intro, air & effect sound the build plays must be in the catalog; then which cues the build holds
    def _check_catalog(self):
        zone, by_name = self.zone, self.by_name
        for name in JINGLES:
            if name not in by_name:
                raise ValueError('Jingle has not been admitted to the sound catalog: ' + name)
        boss_name, invincibility_name = _name_of(self.boss_music), self.invincibility_music['name']
        self.engine_intros = [intro for intro in (ENGINE_INTROS.get(name) for name in (boss_name, invincibility_name))
                              if intro]
        for name in self.engine_intros:
            if name not in by_name:
                raise ValueError('Track intro has not been admitted to the sound catalog: ' + name)
        # a build holding a wet act carries the air's sounds
        self.air = any(self.has(act) for act in coalesce(zone.get('wetActs'), []))
        self.air_watched = AIR_WATCHED if self.air else {}
        for name in [DROWNING, *AIR_EFFECTS.values(), *AIR_WATCHED.values()] if self.air else []:
            if name not in by_name:
                raise ValueError('Air sound has not been admitted to the sound catalog: ' + name)
        # only a turbowarp build carries the characters' sounds, so a scratch archive keeps its bytes
        # * sfx_char_jump is the cpu sidekick's jump: the zone's jump sound w/o sonic's jump line (s3k_voice_jump)
        cpu_jump = {'sfx_char_jump': self.effect_names['sfx_jump']}
        self.char_effects = {**CHARACTER_EFFECTS, **cpu_jump} if characters_live(self.view) else {}
        for name in self.char_effects.values():
            if name not in by_name:
                raise ValueError('Character sound has not been admitted to the sound catalog: ' + name)
        self.music_names = [self.music_name, boss_name, invincibility_name, *self.engine_intros,
                            *self.live_music, *JINGLES, *([DROWNING] if self.air else [])]
        if self.sk_zone == 'mushroom-hill':
            _sk_tracks([name for name in self.music_names if name and not name.endswith('-intro')], by_name)
        boss_effects = coalesce(_call_hook(zone, 'bossEffects', by_name), {})
        absent = {event for act in self.act_effects if not self.has(act) for event in self.act_effects[act]}
        self.all_effects = {event: name for event, name in {**self.effect_names, **boss_effects}.items()
                            if event not in absent}
        owned = [*self.effect_names.values(), *OWNED_EFFECTS.values(), *WATCHED_EFFECTS.values()]
        for name in [*dict.fromkeys(owned), BOOST_LOOP, *STEP_NAMES]:
            if name not in by_name:
                raise ValueError('Effect sound is missing: ' + name)

    # the track request, intro picks & drowning reset the music sprite's scripts share
    def _derive_music_blocks(self):
        variable = act_shown(self.zone.get('apparentAct'))
        act_track = dispatch_act(self.acts, lambda act: [V.s3k_music_requested.set(self.tracks[act])], variable)
        powered = V.obj_invincibility_ticks > 0
        if self.sk_zone == 'lava-reef':
            powered = powered & ~V.s3k_act.eq(3)
        if self.super_music:
            powered = powered | V.s3k_super_active
        normal = when(powered, [V.s3k_music_requested.set(self.invincibility_music['name'])], else_=[act_track])
        self.request_track = when(V.s3k_music_override.eq(''), act_track if self.sk_zone == 'doomsday' else [normal],
                                  else_=[V.s3k_music_requested.set(V.s3k_music_override)])
        # a track w/ an intro starts w/ it, then loops from the driver's loop point; the music sprite holds the intro of
        # every engine track it holds
        intros = {**ENGINE_INTROS, **coalesce(self.zone.get('intros'), {})}
        self.track_intro = [V.s3k_music_intro.set(''), *(when(V.s3k_music_name.eq(track), [V.s3k_music_intro.set(intro)])
                                                         for track, intro in intros.items())]
        # every other music start ends the drowning track's hold
        self.drown_ends = [V.s3k_music_drown.set(0)] if self.air else []

    def build(self):
        return {
            'targets': [self._music_sprite(), self._effects_sprite(), self._boost_loop_sprite(), self._voice_sprite()],
            'stageDeclarations': self._stage_declarations(),
            'mediaAssignments': self._media_assignments(),
            'mapping': self._mapping(),
        }

    def _music_sprite(self):
        return {
            'id': 's3k_audio_music', 'name': MUSIC_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar(id) for id in ['s3k_music_active', 's3k_music_name', 's3k_music_requested',
                                                   's3k_music_intro', 's3k_music_once', 's3k_music_boss',
                                                   *(['s3k_music_arena'] if self.super_music else []),
                                                   *(['s3k_music_drown'] if self.air else [])]],
            'procedures': [self._music_watch()],
            'scripts': self._music_scripts(),
        }

    # settle track state before volume can yield and the next tick restarts its receiver
    # * a one-shot jingle owns the music until it ends; the watch then restarts the requested track
    def _music_watch(self):
        arena_hold = V.obj_boss_started
        request = self.request_track
        if self.super_music:
            # a transformation interrupts a sounding boss phase. preserve its exact cue across the ring drain
            changing_form = V.s3k_super_active | V.s3k_music_name.eq('invincibility')
            arena_hold = arena_hold & ~(V.s3k_music_active & changing_form)
            request = when(V.obj_boss_started & V.s3k_music_boss, [
                when(V.s3k_super_active, [V.s3k_music_requested.set('invincibility')],
                     else_=[V.s3k_music_requested.set(V.s3k_music_arena)]),
            ], else_=[request])
        held = arena_hold | results() | V.s3k_music_once | V.s3k_music_override.eq('fade')
        watch_open = live() & ~held & V.s3k_over.eq(0)
        if self.air:
            watch_open = watch_open & ~V.s3k_music_drown
        return procedure('s3k_music_watch', [
            # the GAME / TIME OVER panel's jingle holds the music until the panel closes
            when(watch_open, [
                request,
                when(~V.s3k_music_active | ~V.s3k_music_requested.eq(V.s3k_music_name), [
                    V.s3k_music_name.set(V.s3k_music_requested), *self.track_intro, V.s3k_music_active.set(1),
                    broadcast('s3k_music_switch'),
                ]),
            ]),
        ])

    # Player_ResetAirTimer's restore once the countdown started: the boss's track where it was playing, else the level's
    # (invincibility's while it lasts), as music_start picks it; the drowning track's hold w/o a restore (a track already
    # replaced it) keeps that track
    def _air_scripts(self):
        if not self.air:
            return []
        return [
            receive('s3k_music_drowning', 'music_drowning', [
                stop_workers(), V.s3k_music_drown.set(1), V.s3k_music_once.set(0),
                volume(V.music_volume), play_until_done(DROWNING),
            ]),
            receive('s3k_music_air_restore', 'music_air_restore', [when(V.s3k_music_drown, [
                V.s3k_music_drown.set(0),
                when(V.s3k_music_boss, [broadcast('boss_music_start')], else_=[broadcast('music_start')]),
            ])]),
        ]

    def _music_scripts(self):
        drown_ends, track_intro, request_track = self.drown_ends, self.track_intro, self.request_track
        arena_clear = [V.s3k_music_arena.set('')] if self.super_music else []
        audible = live() | V.mode.eq('ending') if self.ending else live()
        resume = V.s3k_over.eq(0) & ~results()
        if self.ending:
            resume = resume & ~V.mode.eq('ending')
        if self.sk_zone:
            already_playing = V.s3k_music_active & ~V.s3k_music_once & V.s3k_music_name.eq(V.s3k_music_requested)
            if self.air:
                already_playing = already_playing & ~V.s3k_music_drown
            set_flags = [V.s3k_music_once.set(0), V.s3k_music_boss.set(1), *drown_ends, V.s3k_music_active.set(1)]
            boss_start = [
                V.s3k_music_requested.set(V.s3k_music_name),
                coalesce(_call_hook(self.zone, 'bossMusicStart', acts=self.acts, has=self.has, music=self.music,
                                    boss_music=self.boss_music), []),
                [V.s3k_music_arena.set(V.s3k_music_name),
                 when(V.obj_boss_started & V.s3k_super_active, [V.s3k_music_name.set('invincibility')])]
                if self.super_music else [],
                # set flags before volume, which yields, so a next-frame 1-up still restores the boss track
                # keep an already-sounding identical cue (e.g. lrz3 chase -> boss, or super entering a boss w/o fade)
                when(~already_playing, [
                    stop_workers(), *track_intro, *set_flags, volume(V.music_volume), broadcast('s3k_music_worker'),
                ], else_=set_flags),
            ]
        else:
            boss_start = [
                stop_workers(),
                coalesce(_call_hook(self.zone, 'bossMusicStart', acts=self.acts, has=self.has, music=self.music,
                                    boss_music=self.boss_music), []),
                V.s3k_music_once.set(0), V.s3k_music_boss.set(1), *drown_ends, V.s3k_music_active.set(1),
                volume(V.music_volume), broadcast('s3k_music_worker'),
            ]
        return [
            receive('s3k_music_init', 'game_init', [
                hide(), V.s3k_music_active.set(0), V.s3k_music_name.set(self.music_name), V.s3k_music_intro.set(''),
                V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *arena_clear, *drown_ends, volume(0),
            ]),
            # Restore_LevelMusic: the start of a stage or the signpost picks the same track the watch would
            # * a music change stops only the music sprite's waited sounds (stop_workers' STOP_FOR_TARGET), so effects,
            # voice & boost loop play on, unlike zStopAllSound; a fresh load (begin_stage, s3k_dead_respawn) stops all
            receive('s3k_music_start', 'music_start', [
                stop_workers(), request_track, V.s3k_music_name.set(V.s3k_music_requested), *track_intro,
                V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *arena_clear, *drown_ends, V.s3k_music_active.set(1),
                volume(V.music_volume), broadcast('s3k_music_worker'),
            ]),
            receive('s3k_boss_music_fade', 'boss_music_fade', [
                stop_workers(), V.s3k_music_active.set(0), V.s3k_music_once.set(0), V.s3k_music_boss.set(0),
                *arena_clear, *drown_ends, volume(0),
            ]),
            # the zone picks the boss track & its intro
            receive('s3k_boss_music_start', 'boss_music_start', boss_start),
            # this private event is never awaited by the simulation or rendering clock
            receive('s3k_music_loop', 's3k_music_worker', [
                # keep the logical cue active without spinning on a missing sound or falling through to another
                *(when(V.s3k_music_name.eq(name), [stop('this script')]) for name in self.missing_music
                  if name != 'credits'),
                when(~V.s3k_music_intro.eq(''), [play_until_done(V.s3k_music_intro)]),
                until(~V.s3k_music_active, [play_until_done(V.s3k_music_name)]),
            ]),
            # a jingle stops the loop & plays once; the track it cut then restarts from its loop start, as scratch can't
            # resume a sound (detail: engine/NOTES.md#s3k_music_once_play)
            # * s3k_music_active stays set through a jingle & mus_Drowning, so the jingle's end knows a track was cut
            receive('s3k_music_once_play', 'music_once', [
                stop_workers(), V.s3k_music_once.set(1), *drown_ends, volume(V.music_volume),
                when(~V.s3k_music_once_name.eq('credits'), [play_until_done(V.s3k_music_once_name)])
                if 'credits' in self.missing_music else play_until_done(V.s3k_music_once_name),
                V.s3k_music_once.set(0),
                when(resume, [
                    when(V.s3k_music_boss, [broadcast('boss_music_start')], else_=[
                        when(V.s3k_music_active & V.obj_boss_started, [broadcast('music_start')]),
                    ]),
                ]),
                V.s3k_music_active.set(0),
            ]),
            # track changes restart the music worker once; the tick receiver only queues them
            receive('s3k_music_switch', 's3k_music_switch', [
                stop_workers(), V.s3k_music_active.set(1), volume(V.music_volume),
                broadcast('s3k_music_worker'),
            ]),
            # the arena owns its silence through a fade
            receive('s3k_music_volume', 'audio_update', [
                call('s3k_music_watch'), when(audible, [volume(V.music_volume)], else_=[volume(0)]),
            ]),
            receive('s3k_music_stop', 'audio_stop', [
                stop_workers(), V.s3k_music_active.set(0), V.s3k_music_once.set(0), V.s3k_music_boss.set(0),
                *arena_clear, *drown_ends, volume(0), stop_all(),
            ]),
            *self._air_scripts(),
            # an owned effect plays over the music, not through music_once, so the jingle it plays over runs on; it waits
            # on its sound so the next music change's stop_workers ends it as it ends the track (the 1-up is music)
            *(receive('s3k_audio_' + event, event, [when(live(), [volume(V.music_volume), play_until_done(name)])])
              for event, name in OWNED_EFFECTS.items()),
        ]

    def _effects_sprite(self):
        return {
            'id': 's3k_audio_effects', 'name': EFFECTS_TARGET, 'properties': {'visible': False, 'volume': VOLUME_DEFAULTS['sfx_volume']},
            'declarations': [scalar(id) for id in ['s3k_audio_deaths', 's3k_audio_invulnerability', 's3k_audio_roll',
                                                   's3k_audio_charge', 's3k_audio_rings', 's3k_audio_stomp',
                                                   's3k_audio_step',
                                                   *(['s3k_audio_super'] if self.super_music else []),
                                                   *(['s3k_audio_act'] if self.sk_zone else [])]],
            'procedures': [self._effects_watch()],
            'scripts': self._effects_scripts(),
        }

    # detect each edge and cache it atomically before any sound primitive can yield
    def _effects_watch(self):
        rev = V.spin_charge > V.s3k_audio_charge
        if self.sk_zone == 'flying-battery':
            # the cage sends each rider's press directly, even at full charge
            rev = rev & V.fbz_cage_row.eq(0)
        doomsday = self.sk_zone == 'doomsday'
        act_changed = (V.s3k_audio_act > 0) & ~V.s3k_act.eq(V.s3k_audio_act)
        # a drown (engine/world/air.py) plays sfx_Drown in place of the kill's sfx_Death
        death_cue, watch_comment = broadcast('s3k_watch_death'), None
        if doomsday:
            # ddz_drop already requested the ring-out cue during simulation. still watch for timeouts
            death_cue = when(~V.s3k_death_cause.eq('rings'), [death_cue])
            watch_comment = ('Doomsday requests ring-out death before later same-tick explosions. Queue '
                             's3k_sfx_clear last so continuous sounds stop without cancelling pending SFX.')
        elif self.air:
            death_cue = when(V.s3k_death_cause.eq('drown'), [broadcast('s3k_watch_drown')], else_=[death_cue])
        return procedure('s3k_effects_watch', [
            when(live(), [
                # stop continuous effects across act switches that skip stage_load (s3k_act_swap, soz_enter)
                when(act_changed, [broadcast('s3k_sfx_clear')]) if self.sk_zone and not doomsday else [],
                # doomsday's scripted whistle replaces the normal transformation, including on same-map retries
                when(V.s3k_super_active & ~V.s3k_audio_super, [broadcast('sfx_super_transform')])
                if self.super_music else [],
                when(V.deaths > V.s3k_audio_deaths, [death_cue], else_=[
                    when((V.invulnerable_ticks > V.s3k_audio_invulnerability) & (V.invulnerable_ticks > 60), [
                        when(V.rings < V.s3k_audio_rings, [broadcast('s3k_watch_ring_loss')],
                             else_=[broadcast('s3k_watch_hit')]),
                    ]),
                ]),
                when(V.grounded & V.rolling & (~V.s3k_audio_roll & V.spin_charge.eq(0)), [broadcast('s3k_watch_roll')]),
                when(rev, [broadcast('s3k_watch_spindash')]),
                # the down stomp whooshes on its start and thuds where it lands; the bubble shield's bounce has its
                # own sound
                when(V.stomp_active & ~V.s3k_audio_stomp & ~V.s3k_shield_action.eq(7), [broadcast('s3k_watch_stomp')]),
                when(V.s3k_audio_stomp & (V.grounded & ~V.stomp_active), [broadcast('s3k_watch_stomp_land')]),
                # queue the continuous-sfx stop after same-tick death & explosion cues so stop_workers cannot drop them
                when(act_changed | (V.deaths > V.s3k_audio_deaths), [broadcast('s3k_sfx_clear')]) if doomsday else [],
            ]),
            V.s3k_audio_super.set(V.s3k_super_active) if self.super_music else [],
            V.s3k_audio_act.set(V.s3k_act) if self.sk_zone else [],
            V.s3k_audio_deaths.set(V.deaths), V.s3k_audio_invulnerability.set(V.invulnerable_ticks),
            V.s3k_audio_roll.set(V.rolling), V.s3k_audio_charge.set(V.spin_charge), V.s3k_audio_rings.set(V.rings),
            V.s3k_audio_stomp.set(V.stomp_active & ~V.s3k_shield_action.eq(7)),
        ], comment=watch_comment)

    def _effect_gate(self, event):
        if self.ending and event in ENDING_EFFECTS:
            return V.mode.eq('ending')
        return live()

    def _effect_action(self, event, name):
        if not self.sk_zone:
            return [play(name)]
        # continuous sfx wait in their own receivers so stop_workers ends them on death or act change w/o touching
        # music; doomsday broadcasts s3k_watch_death mid-tick before explosions, so s3k_effects_watch queues the clear
        if event in ('s3k_watch_death', 's3k_watch_drown'):
            return [play(name)] if self.sk_zone == 'doomsday' else [stop_workers(), play(name)]
        if _is_sk_continuous(self.by_name.get(name)):
            return [play_until_done(name)]
        return [play(name)]

    def _effects_scripts(self):
        air = self.air
        audible = live() | V.mode.eq('ending') if self.ending else live()
        return [
            receive('s3k_effects_init', 'game_init', [
                hide(), volume(V.sfx_volume), V.s3k_audio_deaths.set(0), V.s3k_audio_invulnerability.set(0),
                V.s3k_audio_roll.set(0), V.s3k_audio_charge.set(0), V.s3k_audio_rings.set(V.rings),
                V.s3k_audio_stomp.set(0), V.s3k_audio_super.set(0) if self.super_music else [],
                V.s3k_audio_act.set(0) if self.sk_zone else [],
            ]),
            receive('s3k_effects_reset', 'stage_load', [
                stop_workers() if self.sk_zone else [],
                V.s3k_audio_deaths.set(V.deaths), V.s3k_audio_invulnerability.set(V.invulnerable_ticks),
                V.s3k_audio_super.set(V.s3k_super_active) if self.super_music else [],
                V.s3k_audio_act.set(V.s3k_act) if self.sk_zone else [],
                V.s3k_audio_roll.set(0), V.s3k_audio_charge.set(0), V.s3k_audio_rings.set(V.rings),
                V.s3k_audio_stomp.set(0),
            ]),
            *([receive('s3k_effects_clear', 's3k_sfx_clear', [stop_workers()])] if self.sk_zone else []),
            receive('s3k_effects_update', 'audio_update', [
                call('s3k_effects_watch'), when(audible, [volume(V.sfx_volume)], else_=[volume(0)]),
            ]),
            # no receiver sets the volume before it plays: the block yields, so the same cue a step later would restart
            # the receiver before its sound (s3k_effects_update sets the sprite's volume every frame)
            *(receive('s3k_audio_' + event, event, [
                when(self._effect_gate(event), self._effect_action(event, name)),
            ]) for event, name in {**WATCHED_EFFECTS, **self.air_watched, **self.all_effects,
                                   **(AIR_EFFECTS if air else {}), **self.char_effects}.items()),
            _footstep_script(),
        ]

    # unleashed's jet roars on while the ground boost holds: its own sprite repeats the looped region and drops to
    # silence the tick the boost ends, so the cut never waits for the playing pass or touches the other effects
    def _boost_loop_sprite(self):
        boost_on = live() & V.boost_active
        return {
            'id': 's3k_audio_boost_loop', 'name': BOOST_LOOP_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar('s3k_boost_loop_on')], 'procedures': [],
            'scripts': [
                receive('s3k_boost_loop_init', 'game_init', [hide(), V.s3k_boost_loop_on.set(0), volume(0)]),
                receive('s3k_boost_loop_update', 'audio_update', [
                    when(boost_on, [
                        when(~V.s3k_boost_loop_on, [V.s3k_boost_loop_on.set(1), broadcast('s3k_boost_loop_worker')]),
                        volume(V.sfx_volume),
                    ], else_=[V.s3k_boost_loop_on.set(0), volume(0)]),
                ]),
                receive('s3k_boost_loop_play', 's3k_boost_loop_worker', [
                    until(~V.s3k_boost_loop_on, [play_until_done(BOOST_LOOP)]),
                ]),
            ],
        }

    # jason griffith's unleashed lines, kept sparing: act start, every other jump, each boost, enemy defeats, hurts, the
    # death, a beaten boss, the act 2 arrival & one results line by total. takes cycle in order (no randomness) & a
    # short cooldown keeps jump & defeat lines apart; hurt & death always speak
    def _voice_sprite(self):
        quiet = V.s3k_voice_cooldown.eq(0)
        # the lines are sonic's, so a characters build speaks only while he is player 1 (a receiver runs after the
        # sidekick's pass has swapped player 1 back in)
        speaks = live() & V.s3k_char.eq(CHAR['sonic']) if characters_live(self.view) else live()
        settle = [
            V.s3k_voice_streak.set(0), V.s3k_voice_streak_tick.set(-999), V.s3k_voice_defeats.set(V.obj_enemy_defeats),
            V.s3k_voice_boss.set(V.obj_boss_defeated), V.s3k_voice_lock.set(V.s3k_transition_lock),
            V.s3k_voice_cooldown.set(0),
        ]
        # a fresh act from the title or a restart arms the opening line; the act switch's load does not
        arm_start = V.s3k_voice_started.set((V.stage_ticks > 9) | ~V.s3k_transition_state.eq(0))
        return {
            'id': 's3k_audio_voice', 'name': VOICE_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar(id) for id in ['s3k_voice_cooldown', 's3k_voice_jumps', 's3k_voice_boosts',
                                                   's3k_voice_cheers', 's3k_voice_hurts', 's3k_voice_defeats',
                                                   's3k_voice_streak', 's3k_voice_streak_tick', 's3k_voice_boss',
                                                   's3k_voice_lock', 's3k_voice_started']],
            'procedures': [],
            'scripts': [
                receive('s3k_voice_init', 'game_init', [
                    hide(), volume(0), V.s3k_voice_jumps.set(0), V.s3k_voice_boosts.set(0), V.s3k_voice_cheers.set(0),
                    V.s3k_voice_hurts.set(0), V.s3k_voice_started.set(1), *settle,
                ]),
                # a load's stop-all ends the opening's waited half & its thread would go on to "go!", so the load,
                # sent in the same step, stops it first
                receive('s3k_voice_reset', 'stage_load', [stop_workers(), *settle, arm_start]),
                self._voice_update(quiet, speaks),
                *self._voice_lines(quiet, speaks),
            ],
        }

    # every check runs before the volume primitive, which can yield until the next frame restarts this receiver
    def _voice_update(self, quiet, speaks):
        return receive('s3k_voice_update', 'audio_update', [
            when(speaks, [
                _voice_cool_down(self.view),
                # a few ticks into a fresh act, well after its load's stop-all (engine/game.py begin_stage), so the
                # opening line plays whole
                when(~V.s3k_voice_started & (V.stage_ticks > 6), [
                    V.s3k_voice_started.set(1), V.s3k_voice_cooldown.set(90), broadcast('s3k_voice_opening'),
                ]),
                _voice_streak(quiet),
                when(V.obj_boss_defeated & ~V.s3k_voice_boss, _say('boss', 40)),
                coalesce(_call_hook(self.zone, 'voiceExtras', _say), []),
            ]),
            V.s3k_voice_defeats.set(V.obj_enemy_defeats), V.s3k_voice_boss.set(V.obj_boss_defeated),
            V.s3k_voice_lock.set(V.s3k_transition_lock),
            when(live(), [volume(V.voice_volume)], else_=[volume(0)]),
        ])

    def _voice_lines(self, quiet, speaks):
        return [
            receive('s3k_voice_opening_play', 's3k_voice_opening', [when(V.opt_voice, [
                play_until_done('unleashed-voice-here-we'), play('unleashed-voice-go'),
            ])]),
            receive('s3k_voice_jump', 'sfx_jump', [when(speaks, [
                V.s3k_voice_jumps.change(1),
                when((V.s3k_voice_jumps % 2).eq(1) & quiet,
                     _say(join('jump-', floor(V.s3k_voice_jumps / 2) % 2 + 1), 20)),
            ])]),
            # ground boost & air boost alternate their two shouts
            receive('s3k_voice_boost', 'sfx_boost', [when(speaks & quiet, [
                *_say(join('boost-', V.s3k_voice_boosts % 2 + 1), 20), V.s3k_voice_boosts.change(1),
            ])]),
            # every hit sonic lives through says a hurt line: the ring loss & the ringless one
            *(receive(id, event, [when(speaks, [
                *_say(join('hurt-', V.s3k_voice_hurts % 3 + 1), 30), V.s3k_voice_hurts.change(1),
            ])]) for id, event in [('s3k_voice_hurt', 's3k_watch_ring_loss'), ('s3k_voice_hit', 's3k_watch_hit')]),
            *(receive(id, event, [when(speaks, _say('death', 60))]) for id, event in [
                ('s3k_voice_death', 's3k_watch_death'), *([('s3k_voice_drown', 's3k_watch_drown')] if self.air else [])]),
            # unleashed's rank line for the results card's rank (1 S to 4 C), set as the tally empties
            receive('s3k_voice_result', 'sfx_register', [when(speaks, [
                when(V.s3k_results_rank.eq(1), _say('result-beautiful', 60), else_=[
                    when(V.s3k_results_rank.eq(2), _say('result-sweet', 60), else_=[
                        when(V.s3k_results_rank.eq(3), _say('result-not-bad', 60), else_=_say('result-no-problem', 60)),
                    ]),
                ]),
            ])]),
        ]

    # the engine & owned cues are declared even w/o a receiver (an act's cue a single-act build drops), so the
    # simulation can always send them
    def _stage_declarations(self):
        broadcasts = dict.fromkeys([
            's3k_music_worker', 's3k_music_switch', 's3k_boost_loop_worker', 's3k_voice_opening', 'boss_music_fade',
            'boss_music_start', 'music_once', 'sfx_footstep', *(['s3k_sfx_clear'] if self.sk_zone else []),
            *self.all_effects, *ENGINE_EFFECTS, *OWNED_EFFECTS, *WATCHED_EFFECTS, *self.air_watched, *self.char_effects,
        ])
        return [
            *({'id': id, 'kind': 'broadcast', 'name': id} for id in broadcasts),
            # the simulation names an override track or a one-shot jingle; '' means none
            *({'id': id, 'kind': 'variable', 'name': id, 'initialValue': ''}
              for id in ['s3k_music_override', 's3k_music_once_name']),
        ]

    # a sound joins the build only when a track or cue of its acts plays it; the 1-up is both a jingle & an owned effect,
    # both on the music sprite's one record
    def _media_assignments(self):
        effect_sounds = {*self.all_effects.values(), *WATCHED_EFFECTS.values(),
                         *(AIR_EFFECTS.values() if self.air else []), *self.air_watched.values(),
                         *self.char_effects.values()}

        def targets_of(name):
            return [*([MUSIC_TARGET] if name in self.music_names else []), *([EFFECTS_TARGET] if name in effect_sounds else [])]

        voice_names = [sound['name'] for sound in self.sounds if sound['name'].startswith('unleashed-voice-')]
        return [
            *(_media_assignment(target_name, sound['name']) for sound in self.sounds
              for target_name in targets_of(sound['name'])),
            _media_assignment(BOOST_LOOP_TARGET, BOOST_LOOP),
            *(_media_assignment(EFFECTS_TARGET, name) for name in STEP_NAMES),
            *(_media_assignment(VOICE_TARGET, name) for name in voice_names),
        ]

    def _streamed(self, name):
        sound = self.by_name[name]
        return _track(sound, loop=coalesce(sound.get('loop'), False))

    def _mapping(self):
        boss_music = self.boss_music
        return {
            'music': (_track(self.music, 'sampleRate', 'sampleCount') if self.music is not None else
                      {'name': self.music_name, 'targetName': MUSIC_TARGET}),
            **({'missingMusic': self.missing_music} if self.missing_music else {}),
            'bossMusic': None if boss_music is None else _track(boss_music),
            'invincibilityMusic': _track(self.invincibility_music),
            'act2Music': [self._streamed(name) for name in self.live_music],
            'jingles': [*JINGLES, 'credits'] if self.ending else JINGLES,
            'effects': self.all_effects,
            **MAPPING_NOTES,
            **({'maps': [{'act': entry['act'], 'stage': entry['stage'], 'track': entry['audio'],
                          'musicId': entry['musicId'], 'boss': SK_BOSSES[self.sk_zone][entry['act'] - 1]}
                         for entry in zone_maps(self.sk_zone) if self.has(entry['act'])],
                'phases': list(SK_PHASES.get(self.sk_zone, ())),
                'super': 'doomsday-act1' if self.sk_zone == 'doomsday' else 'invincibility',
                'lifecycle': ('Stage loads and audio_stop cancel playback. Boss fades hold silence. '
                              'Super interrupts an active boss and restores the latest phase when it ends. '
                              'Doomsday keeps its own theme.'),
                'pause': 'Scratch mutes during pause. The web player also freezes music playheads.'}
               if self.sk_zone else {}),
        }


# a build's audio for the zone's descriptor
def create_audio(*, zone: AudioDescriptor, sounds, acts, view):
    return _AudioBuilder(zone, sounds, acts, view).build()
