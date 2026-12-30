# zones/lava-reef/index.py
# assemble the two acts and private arena with the shared physics, object and presentation generators

from pathlib import Path

from engine.core.acts import act_names
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.collision import create_player_physics
from engine.presentation.audio import create_sk_audio
from engine.presentation.stage import create_presentation
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.lava_reef.game import create_lrz_game
from zones.lava_reef.manifest import manifest
from zones.lava_reef.objects import machinery
from zones.lava_reef.objects.registry import create_lrz_objects
from zones.lava_reef.world.world import collision_data, create_world, details

ROOT = Path(__file__).resolve().parent
_PINNED = object()
water = None


def load_catalog(zone_root):
    loaded = load_zone_catalog(zone_root, label='Lava Reef', gzip=True)
    catalog = loaded['catalog']
    icons = [entry for entry in catalog['objects'] if entry.get('kind') == 'life-icon']
    catalog['objects'] = [entry for entry in catalog['objects'] if entry.get('kind') != 'life-icon']
    catalog['polish']['oneUp'] = {
        'images': icons, 'zones': {manifest['id']: {entry['character']: [entry['name']] for entry in icons}},
    }
    return loaded


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None,  # noqa: PLR0913
            standalone=False, pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(ROOT / 'rows.pin.json')
    decoded = read_acts(manifest, acts, collision_data, extra=details)
    objects = create_lrz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    stage = {
        'id': manifest['id'], 'titleCardName': 'LAVA REEF', 'titleCard': True,
        'menuShot': lambda act: str(ROOT / act_names(min(act, 2))['menuShot']),
        'world': lambda c: create_world(c, decoded),
    }
    presentation = create_presentation(zone=stage, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                       donor=donor, donor_names=donor_names, multi=multi, standalone=standalone)
    audio = create_sk_audio(zone_id=manifest['id'], sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_lrz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts, decoded=decoded,
                           rows_fill=objects['rowsFill'], received=received, multi=multi, standalone=standalone)
    physics = create_player_physics(zone=machinery.physics_zone(view), manifest=manifest, acts=acts,
                                    collision=act_collision(decoded), view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
