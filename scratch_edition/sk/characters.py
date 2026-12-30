# scratch_edition/sk/characters.py
# enable the &k roster and resolve its animation table against the assembled stock sprite


def configure_view(view):
    if view['runtimeTarget']['runtime'] != 'scratch-official':
        raise ValueError('The &K campaign needs the stock Scratch view')
    return {**view, 'mhzCharacters': True}


def adapt_project(project, assets):
    """Number both players' frames after media assembly, before the compact build shortens names."""
    sprite = next((target for target in project['targets'] if target['name'] == 'characters'), None)
    if sprite is None:
        raise ValueError('Missing &K characters sprite')
    frames = dict(sprite['lists'].values()).get('mhz_character_frames')
    if not frames:
        raise ValueError('Missing &K character animation table')
    numbers = {entry['name']: index for index, entry in enumerate(sprite['costumes'], 1)}
    for name in set(frames):
        if name not in numbers or sprite['costumes'][numbers[name] - 1]['md5ext'] not in assets:
            raise ValueError(f'Missing &K character frame {name}')
    frames[:] = [numbers[name] for name in frames]
