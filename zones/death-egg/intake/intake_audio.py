# zones/death-egg/intake/intake_audio.py
# admit death egg recordings and sound test effects after the object intakes

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '46': 'whistle', '48': 'blast', '53': 'charging', '59': 'collapse',
    '72': 'hoverpad', '73': 'transporter', '74': 'tunnel-booster', '78': 'gravity-machine',
    '79': 'lightning', '7C': 'chain-tension', '87': 'mushroom-bounce', '8A': 'bouncy',
    '96': 'mecha-land', '9A': 'spring-latch', '9B': 'thump-boss', 'A2': 'floor-launcher',
    'A3': 'gravity-lift', 'A6': 'launch-grab', 'A7': 'launch-ready', 'A8': 'energy-zap',
    'AA': 'bumper', 'AD': 'launch-go', 'C0': 'fan-large', 'C3': 'gravity-tunnel',
    'C4': 'boss-panic', 'C6': 'wave-hover', 'CA': 'light-tunnel', 'CB': 'rumble',
    'CC': 'big-rumble', 'CE': 'wind-quiet', 'D0': 'rising', 'D4': 'turbine-hum',
    'D7': 'conveyor-platform', 'D9': 'magnetic-spike',
}


def prepare(_pals):
    audio.prepare_sk_audio('death-egg', SFX, ['final-boss', 'credits'])
