# zones/hidden-palace/intake/intake_audio.py
# admit hidden palace recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '53': 'charging', '54': 'boss-laser', '59': 'collapse', '5D': 'floor-thump', '62': 'sk-jump',
    '69': 'push-block', '73': 'transporter', '78': 'gravity-machine', '90': 'door-move', '9C': 'super-emerald',
    'A8': 'energy-zap', 'AF': 'enter-ss', 'CC': 'big-rumble', 'D3': 'death-egg-rise-quiet',
}


def prepare(_pals):
    audio.prepare_sk_audio('hidden-palace', SFX, ['knuckles'])
