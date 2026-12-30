# zones/sky-sanctuary/index.py
# assemble the ruins and crane arena with the shared physics, object and presentation generators

from pathlib import Path

from engine.core.acts import act_names
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.collision import create_player_physics
from engine.presentation.audio import create_sk_audio
from engine.presentation.endings import ending_story
from engine.presentation.stage import create_presentation
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.sky_sanctuary.game import create_ssz_game
from zones.sky_sanctuary.manifest import manifest
from zones.sky_sanctuary.objects.registry import create_ssz_objects
from zones.sky_sanctuary.world.world import collision_data, create_world, details

ROOT = Path(__file__).resolve().parent
_PINNED = object()
water = None


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Sky Sanctuary', gzip=True)


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None,  # noqa: PLR0913
            standalone=False, pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(ROOT / 'rows.pin.json')
    decoded = read_acts(manifest, acts, collision_data, extra=details)
    objects = create_ssz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    stage = {
        'id': manifest['id'], 'titleCardName': 'SKY SANCTUARY', 'titleCard': True, 'playerHold': True,
        'story': ending_story,
        'menuShot': lambda act: str(ROOT / act_names(1)['menuShot']),
        'world': lambda c: create_world(c, decoded),
    }
    presentation = create_presentation(zone=stage, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                       donor=donor, donor_names=donor_names, multi=multi)
    audio = create_sk_audio(zone_id=manifest['id'], sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_ssz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts, decoded=decoded,
                           standalone=standalone, rows_fill=objects['rowsFill'], received=received, multi=multi)
    physics = create_player_physics(zone={}, manifest=manifest, acts=acts, collision=act_collision(decoded),
                                    view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
