# zones/mushroom-hill/objects/carriers.py
# share player control between vines, parachutes and madmole's thrown mushrooms

from engine.core.blocks import V, call, procedure, when
from zones.mushroom_hill.objects import badniks, mushrooms, vines

# the parachute shares the vines' selector and movement tick
VINES = {
    's3k_machinery_controlled': ('mhz_vine_ride_select', 'check the vine hold'),
    's3k_controlled_tick': ('mhz_vine_ride', 'ride the vine'),
}


def _vine_procedures(entries):
    if missing := VINES.keys() - {entry['id'] for entry in entries}:
        raise ValueError(f'The vines leave out the carrier procedures {sorted(missing)}')
    renamed = []
    for entry in entries:
        # giant rings can release riders only if the reset writes player scalars without calling other procedures
        if entry['id'] == 's3k_machinery_reset':
            entry = procedure(entry['id'], [*entry['file']['body']['blocks'], *mushrooms.reset_rider()])
        elif entry['id'] in VINES:
            id, label = VINES[entry['id']]
            entry = procedure(id, entry['file']['body']['blocks'], label=label)
        renamed.append(entry)
    return renamed


def _rides(c):
    held = vines.machinery(c)
    if not c['live'](mushrooms.PARACHUTE):
        return held
    return {'declarations': held['declarations'], 'procedures': [
        *_vine_procedures(held['procedures']),
        procedure('mhz_chute_ride', mushrooms.controlled_tick(c), label='hang from the parachute'),
        procedure('s3k_machinery_controlled', [
            call('mhz_vine_ride_select'), *mushrooms.select_rider(c),
            V.obj_controlled.set((vines.ROW > 0) | mushrooms.riding()),
        ]),
        # the vines' tick also stands still for a story hold that neither ride owns
        procedure('s3k_controlled_tick', [
            when(mushrooms.riding(), [call('mhz_chute_ride')], else_=[call('mhz_vine_ride')]),
        ]),
    ]}


def machinery(c):
    return badniks.join_machinery(c, _rides(c))
