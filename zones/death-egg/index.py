# zones/death-egg/index.py
# compose the station and its private arena with the shared character, presentation and ending systems

from pathlib import Path

from engine.core.acts import act_names
from engine.core.blocks import V, when
from engine.core.maps import zone_maps
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.collision import create_player_physics
from engine.presentation.audio import create_sk_audio
from engine.presentation.endings import ending_story
from engine.presentation.stage import create_presentation
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.death_egg.game import create_dez_game
from zones.death_egg.manifest import manifest
from zones.death_egg.objects import travel
from zones.death_egg.objects.registry import create_dez_objects
from zones.death_egg.world import collision_data, create_world, details

ROOT = Path(__file__).resolve().parent
_PINNED = object()
water = None


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Death Egg', gzip=True)


def physics_hooks():
    return {
        'sampleInput': [when(V.dez_intro, [V.input_axis.set(1)])],
        **travel.room_gravity(),
        'releases': {
            'reset': [V.s3k_gravity.set(V.dez_saved_gravity), *travel.reset()],
            'kill': travel.reset(), 'hurt': travel.hurt(), 'launch': travel.reset(),
        },
    }


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None,  # noqa: PLR0913
            standalone=False, pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(ROOT / 'rows.pin.json')
    decoded = read_acts(manifest, acts, collision_data, extra=details)
    objects = create_dez_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    maps = zone_maps(manifest['id'])
    stage = {
        'id': manifest['id'], 'titleCardName': 'DEATH EGG', 'titleCard': True, 'playerHold': True,
        'menuShot': lambda act: str(ROOT / act_names(maps[act - 1]['preview'])['menuShot']),
        'world': lambda c: create_world(c, decoded), 'story': ending_story,
    }
    presentation = create_presentation(zone=stage, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                       donor=donor, donor_names=donor_names, multi=multi)
    audio = create_sk_audio(zone_id=manifest['id'], sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_dez_game(view=view, rows=objects['metadata']['rows'], row_ranges=objects['metadata']['rowRanges'],
                           acts=acts, decoded=decoded,
                           standalone=standalone, rows_fill=objects['rowsFill'], received=received, multi=multi)
    physics = create_player_physics(zone=physics_hooks(), manifest=manifest, acts=acts, collision=act_collision(decoded),
                                    view=view)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
