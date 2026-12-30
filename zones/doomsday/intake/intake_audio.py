# zones/doomsday/intake/intake_audio.py
# admit doomsday recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '46': 'whistle', '48': 'blast', '59': 'collapse', '81': 'tube-launcher',
    '96': 'mecha-land', '98': 'boss-projectile', '9B': 'thump-boss', 'A0': 'missile-shoot',
    'CE': 'wind-quiet',
}


def prepare(_pals):
    audio.prepare_sk_audio('doomsday', SFX, ['credits'])
