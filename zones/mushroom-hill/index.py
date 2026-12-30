# zones/mushroom-hill/index.py
# compose the mushroom hill archive using the shared player, object and presentation factories

from pathlib import Path

from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.collision import create_player_physics
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.mushroom_hill.game import create_mhz_game
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.objects.registry import UNITS, create_mhz_objects
from zones.mushroom_hill.world import pollen, world
from zones.mushroom_hill.world.audio import create_mhz_audio
from zones.mushroom_hill.world.presentation import create_mhz_presentation

# both acts are dry
water = None
collision_data = world.collision_data
_PINNED = object()
# the physics fragments the units' blocks join in order
PHYSICS_FRAGMENTS = ('sampleInput', 'groundFriction', 'afterMotion')


def load_catalog(zone_root):
    result = load_zone_catalog(zone_root, label='Mushroom Hill', gzip=True)
    # the shared ramp sheet uses a foot pivot here and a centre pivot in angel island
    polish = result['catalog']['polish']
    ramp = polish['animations']['mhzRampTumble'] = polish['animations'].pop('rampTumble')
    names = {name: 'mhz-' + name for name in ramp['left'] + ramp['right']}
    for entry in polish['sonic']:
        if entry['name'] in names:
            entry['name'] = names[entry['name']]
    for side in ('left', 'right'):
        ramp[side] = [names[name] for name in ramp[side]]
    return result


def _physics_zone(acts):
    """Join what each unit adds to the player's physics; only one unit may own a field that cannot be joined."""
    shared, state, releases, zone = [], {}, {}, {}
    for unit in (*UNITS, pollen):
        shared += [name for name in getattr(unit, 'PHYSICS_SHARED', []) if name not in shared]
        reset = getattr(unit, 'physics_reset', None)
        for field, value in (reset(acts) if reset else {}).items():
            if field == 'releases':
                for event, blocks in value.items():
                    releases.setdefault(event, []).extend(blocks)
            elif field == 'shared':
                shared += [name for name in value if name not in shared]
            elif field in PHYSICS_FRAGMENTS:
                zone.setdefault(field, []).extend(value)
            elif field == 'state':
                if state.keys() & value.keys():
                    raise ValueError('Mushroom Hill units both declare a player scalar')
                state.update(value)
            elif field in zone:
                raise ValueError(f'Mushroom Hill units both set the physics field {field}')
            else:
                zone[field] = value
    return {**zone, 'shared': shared, 'state': state, 'releases': releases}


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False,  # noqa: PLR0913
            pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(Path(__file__).with_name('rows.pin.json'))
    decoded = read_acts(manifest, acts, collision_data)
    objects = create_mhz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    presentation = create_mhz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                           donor=donor, donor_names=donor_names, decoded=decoded, multi=multi)
    audio = create_mhz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_mhz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                           rows_fill=objects['rowsFill'], received=received, multi=multi)
    physics = create_player_physics(zone=_physics_zone(acts), manifest=manifest, acts=acts,
                                    collision=act_collision(decoded), view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
