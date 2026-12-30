# zones/lava-reef/intake/intake_audio.py
# admit lava reef recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '48': 'blast', '51': 'missile-throw', '53': 'charging', '59': 'collapse',
    '5D': 'floor-thump', '5F': 'crash', '62': 'sk-jump', '67': 'level-projectile',
    '69': 'push-block', '70': 'lava-ball', '78': 'gravity-machine', '7A': 'boss-magma',
    '8F': 'door-open', '90': 'door-move', '94': 'chain-tick', '95': 'boss-hand',
    '96': 'mecha-land', '98': 'boss-projectile', '9B': 'thump-boss', '9C': 'super-emerald',
    '9D': 'targeting', '9E': 'clank', 'A0': 'missile-shoot', 'BE': 'robotnik-siren',
    'C0': 'fan-large', 'C2': 'flamethrower-loud', 'CB': 'rumble', 'CC': 'big-rumble',
    'D5': 'lava-fall', 'D7': 'conveyor-platform',
}


def prepare(_pals):
    audio.prepare_sk_audio('lava-reef', SFX, ['knuckles'])
