# zones/doomsday/index.py
# assemble the earned chase and its terminal ending in the campaign

from pathlib import Path

from engine.core.maps import zone_maps
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.collision import create_player_physics
from engine.presentation.audio import create_sk_audio
from engine.presentation.endings import ending_story
from engine.presentation.stage import create_presentation
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.doomsday.game import create_ddz_game
from zones.doomsday.manifest import manifest
from zones.doomsday.objects import create_ddz_objects
from zones.doomsday.world import collision_data, create_world

ROOT = Path(__file__).resolve().parent
_PINNED = object()
water = None


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label=manifest['label'], gzip=True)


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None,  # noqa: PLR0913
            standalone=False, pin=_PINNED):
    zone_id = manifest['id']
    if list(acts) != [entry['act'] for entry in zone_maps(zone_id)]:
        raise ValueError('Doomsday has a single internal map')
    if pin is _PINNED:
        pin = read_row_pin(ROOT / 'rows.pin.json')
    decoded = read_acts(manifest, acts, collision_data)
    objects = create_ddz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    stage = {
        'id': zone_id, 'titleCardName': 'THE DOOMSDAY', 'titleCard': True, 'playerHold': True,
        # no selectable preview. the title backdrop can reuse the fixed star band
        'menuShot': lambda act: str(ROOT.parents[1] / catalog['background'][0]['path']),
        'world': lambda c: create_world(c, decoded), 'story': ending_story,
    }
    presentation = create_presentation(zone=stage, catalog=catalog, view=view, acts=acts, tier=tier,
                                       ui_root=ui_root, donor=donor, donor_names=donor_names, multi=multi)
    audio = create_sk_audio(zone_id=zone_id, sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_ddz_game(view=view, acts=acts, row_ranges=objects['metadata']['rowRanges'], standalone=standalone,
                           rows_fill=objects['rowsFill'], received=received, multi=multi)
    physics = create_player_physics(zone={}, manifest=manifest, acts=acts, collision=act_collision(decoded), view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
