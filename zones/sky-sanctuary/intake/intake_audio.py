# zones/sky-sanctuary/intake/intake_audio.py
# admit sky sanctuary recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '49': 'thump', '4A': 'grab', '53': 'charging', '54': 'boss-laser',
    '59': 'collapse', '5C': 'mecha-spark', '5E': 'laser', '5F': 'crash',
    '62': 'sk-jump', '73': 'transporter', '77': 'balloon', '8A': 'bouncy',
    '8F': 'door-open', '96': 'mecha-land', '98': 'boss-projectile', '9A': 'spring-latch',
    'A0': 'missile-shoot', 'A4': 'mecha-transform', 'CC': 'big-rumble', 'CD': 'death-egg-rise-loud',
    'CE': 'wind-quiet', 'D3': 'death-egg-rise-quiet',
}


def prepare(_pals):
    audio.prepare_sk_audio('sky-sanctuary', SFX, ['final-boss', 'doomsday-act1', 'credits'])
