# zones/flying-battery/intake/intake_audio.py
# admit flying battery recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '49': 'thump', '4A': 'grab', '4F': 'flamethrower-quiet', '53': 'charging',
    '54': 'boss-laser', '55': 'block-conveyor', '59': 'collapse', '5D': 'floor-thump',
    '5F': 'crash', '62': 'sk-jump', '67': 'level-projectile', '76': 'trap-door',
    '7C': 'chain-tension', '81': 'tube-launcher', '86': 'alarm', '8F': 'door-open',
    '96': 'mecha-land', '9E': 'clank', 'A2': 'floor-launcher', 'BD': 'large-ship',
    'C0': 'fan-large', 'C1': 'fan-small', 'C2': 'flamethrower-loud', 'C9': 'spike-balls',
    'CB': 'rumble', 'D4': 'turbine-hum', 'D7': 'conveyor-platform', 'D9': 'magnetic-spike',
}


def prepare(_pals):
    audio.prepare_sk_audio('flying-battery', SFX)
