# zones/icecap/index.py
# compose the icecap archive using the shared player, object and presentation factories

from pathlib import Path

from engine.player.collision import create_player_physics
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.icecap.world import slides
from zones.icecap.world.audio import create_icz_audio
from zones.icecap.game import WATER, create_icz_game
from zones.icecap.objects.barriers import CONTACT_STATE, FORCED_ROLL
from zones.icecap.manifest import manifest
from zones.icecap.objects.registry import create_icz_objects
from zones.icecap.world.presentation import create_icz_presentation

water = WATER
_PINNED = object()
# cube contact can detach the other rider in its saved record, whichever player is live
CUBE_CONTACT_STATE = [
    *CONTACT_STATE, 's3k_p1_obj_standing', 's3k_p1_grounded', 's3k_p2_obj_standing', 's3k_p2_grounded',
]


def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='IceCap', gzip=True)


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='ICZ', act=act)


def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False,  # noqa: PLR0913
            pin=_PINNED):
    if pin is _PINNED:
        pin = read_row_pin(Path(__file__).with_name('rows.pin.json'))
    decoded = read_acts(manifest, acts, collision_data)
    objects = create_icz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin, tier=tier,
                                 ui_root=ui_root)
    presentation = create_icz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                           donor=donor, donor_names=donor_names, decoded=decoded, multi=multi)
    audio = create_icz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    game = create_icz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts, rows_fill=objects['rowsFill'],
                           received=received, rows=objects['metadata']['rows'], multi=multi)
    zone = {'shared': (*CUBE_CONTACT_STATE, 'icz_plank_offset', 'icz_plank_rise', 's3k_rng_seed', 's3k_rng_word'),
            'state': {FORCED_ROLL: 0}, 'forcedRoll': {'flag': FORCED_ROLL}}
    if 1 in acts:
        zone.update(state={**zone['state'], **slides.STATE}, afterMotion=slides.after_motion(),
                    releases={'reset': slides.reset(), 'kill': slides.reset()})
    physics = create_player_physics(manifest=manifest, acts=acts, collision=act_collision(decoded), view=view, zone=zone)
    return {'objects': objects, 'physics': physics, 'presentation': presentation, 'game': game, 'audio': audio}
