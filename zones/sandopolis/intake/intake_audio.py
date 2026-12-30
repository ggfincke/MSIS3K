# zones/sandopolis/intake/intake_audio.py
# admit sandopolis recordings and sound test effects after the object intakes

import re

import s3k_assets as lib

audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
TRANSFORMATIONS = ['Verified stereo recordings with separate intros, exact loop passes and unmodified sound effects.']
SFX = {
    '47': 'sandwall-rise', '49': 'thump', '4A': 'grab', '4C': 'glide-land',
    '53': 'charging', '55': 'block-conveyor', '59': 'collapse', '5E': 'laser',
    '5F': 'crash', '61': 'boss-hit-floor', '62': 'sk-jump', '69': 'push-block',
    '7C': 'chain-tension', '82': 'sand-splash', '88': 'pulley-move', '8A': 'bouncy', '8F': 'door-open',
    '90': 'door-move', '91': 'door-close', '92': 'ghost-appear', '93': 'boss-recovery',
    '94': 'chain-tick', '9B': 'thump-boss', 'C8': 'slide-skid-quiet', 'CB': 'rumble',
    'CC': 'big-rumble',
}


def validate_sfx(effects):
    if not isinstance(effects, dict) or not effects:
        raise ValueError('Sandopolis SFX table must be a non-empty mapping')
    seen = set()
    for code, name in effects.items():
        if not isinstance(code, str) or not re.fullmatch(r'[0-9A-F]{2}', code):
            raise ValueError(f'invalid Sandopolis SFX id {code!r}')
        if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9-]+', name) or name in seen:
            raise ValueError(f'invalid or duplicate Sandopolis SFX name {name!r}')
        seen.add(name)


def prepare(_pals):
    validate_sfx(SFX)
    audio.prepare_sk_audio('sandopolis', SFX)
