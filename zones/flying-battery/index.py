# zones/flying-battery/index.py
# assemble the two dry airship maps with the shared physics, object and presentation generators

from pathlib import Path

from engine.core.acts import act_names
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.characters import characters_live
from engine.player.collision import create_player_physics
from engine.presentation.stage import create_presentation
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.flying_battery.game import create_fbz_game
from zones.flying_battery.manifest import manifest
from zones.flying_battery.objects.machinery import FORCED_ROLL, clear_up_spring, free_arrival
from zones.flying_battery.objects.registry import create_fbz_objects
from zones.flying_battery.world.audio import create_fbz_audio
from zones.flying_battery.world.world import collision_data, create_world, details, physics as physics_hooks

ROOT = Path(__file__).resolve().parent
_PINNED = object()
water = None


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Flying Battery', gzip=True)


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None,  # noqa: PLR0913
            standalone=False, pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(ROOT / 'rows.pin.json')
    decoded = read_acts(manifest, acts, collision_data, extra=details)
    objects = create_fbz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    stage = {
        'id': manifest['id'], 'titleCardName': 'FLYING BATTERY', 'titleCard': True, 'playerHold': True,
        'menuShot': lambda act: str(ROOT / act_names(act)['menuShot']),
        'world': lambda c: create_world(c, decoded),
    }
    presentation = create_presentation(zone=stage, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                       donor=donor, donor_names=donor_names, multi=multi)
    audio = create_fbz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_fbz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts, decoded=decoded,
                           standalone=standalone, rows_fill=objects['rowsFill'], received=received, multi=multi)
    hooks = physics_hooks(acts, view)
    releases = hooks.get('releases', {})
    sensors = {**hooks, 'shared': ['fbz_bg_x', 'fbz_bg_y'],
               'state': {FORCED_ROLL: 0}, 'forcedRoll': {'flag': FORCED_ROLL},
               'releases': {**releases, 'spring': [*releases.get('spring', []), *clear_up_spring()]},
               'sampleInput': [*hooks.get('sampleInput', []), *free_arrival(characters_live(view))]}
    physics = create_player_physics(zone=sensors, manifest=manifest, acts=acts, collision=act_collision(decoded),
                                    view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
