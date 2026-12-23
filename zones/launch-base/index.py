# zones/launch-base/index.py
# compose the launch base archive using the shared player, object and presentation factories

from pathlib import Path

from engine.core.acts import for_act
from engine.core.blocks import call
from engine.player.collision import create_player_physics
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.launch_base.world import act2_layout
from zones.launch_base.events import triggers as events
from zones.launch_base.objects.platforms import PHYSICS_SHARED
from zones.launch_base.world.audio import create_lbz_audio
from zones.launch_base.game import WATER, create_lbz_game
from zones.launch_base.manifest import manifest
from zones.launch_base.objects.registry import create_lbz_objects
from zones.launch_base.world.presentation import create_lbz_presentation

water = WATER
_PINNED = object()


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Launch Base', gzip=True)


def collision_data(act):
    fresh = read_collision_data(decoded=manifest['decoded'], code='LBZ', act=act)
    rotated = events.rotated_collision(fresh)
    return act2_layout.adjust_foreground(rotated) if act == 2 else rotated


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False,  # noqa: PLR0913
            pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(Path(__file__).with_name('rows.pin.json'))
    decoded = read_acts(manifest, acts, collision_data)
    objects = create_lbz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    presentation = create_lbz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                           donor=donor, donor_names=donor_names, decoded=decoded, multi=multi)
    audio = create_lbz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_lbz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                           rows_fill=objects['rowsFill'], received=received, multi=multi)
    physics_zone = {**events.physics_reset(acts), 'shared': PHYSICS_SHARED}
    physics_zone['releases']['reset'].append(for_act(acts, 2, [call('lbz_egg_respawn'), call('lbz2_close_passage')]))
    physics = create_player_physics(zone=physics_zone, manifest=manifest, acts=acts,
                                    collision=act_collision(decoded), view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
