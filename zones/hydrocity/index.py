# zones/hydrocity/index.py
# the zone's entry for engine/compose.py: its manifest, catalogs & composed factories

from pathlib import Path

from engine.player.collision import create_player_physics
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.hydrocity.world.audio import create_hydro_audio
from zones.hydrocity.game import WATER, create_hydro_game
from zones.hydrocity.manifest import manifest
from zones.hydrocity.objects.registry import HYDRO_PLAYER, create_hydro_objects
from zones.hydrocity.world.physics import slide
from zones.hydrocity.world.presentation import create_hydro_presentation

# the water table per act (engine/world/water.py's schema), for the tools that read the zone's water w/o composing it
# (tools/replay/reach-check.mjs, the gate's water32 class)
water = WATER


# an act's collision data, for the same tools
def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='HCZ', act=act)


# the shared player catalog plus the zone's own poses, water surface & knuckles (polish-assets.json), and act 2's music
# & effects after act 1's in one sound list (engine/zone_entry.py)
def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Hydrocity')


# the row pin compose takes by default (pin): every compose of a build holding both acts checks its rows against it, and
# engine/compose.py --write-pin composes w/ pin null & rewrites it
ROW_PIN = Path(__file__).parent / 'rows.pin.json'
# compose's pin when the caller passes none: the zone's row pin, read afresh each compose as the js default does (None
# is an explicit unpinned compose)
_ROW_PIN_DEFAULT = object()


# objects come first: the game reads its row ranges & the presentation its knuckles row; tier, multi & standalone pass
# through to the engine (engine/game.py create_game, engine/presentation/stage.py); the engine & tools call it by these
# keywords, so the signature stays flat (noqa PLR0913)
def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names,  # noqa: PLR0913
            multi=None, standalone=False, pin=_ROW_PIN_DEFAULT):
    if pin is _ROW_PIN_DEFAULT:
        pin = read_row_pin(ROW_PIN)
    decoded = read_acts(manifest, acts, collision_data)
    collision = act_collision(decoded)
    objects = create_hydro_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin, tier=tier,
                                   ui_root=ui_root)
    presentation = create_hydro_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                             donor=donor, donor_names=donor_names, knux_row=objects['knuxRow'],
                                             collision=collision, multi=multi, standalone=standalone)
    audio = create_hydro_audio(sounds=sounds, acts=acts, view=view)
    return {
        'objects': objects,
        # act 2's water slides run in each substep after ground contact; sonic runs on water (Obj_HCZWaterSplash, which
        # s3k spawns only in Current_zone 1); the objects' throw assist & holds
        'physics': create_player_physics(zone={'substep': slide, 'waterRun': True, **HYDRO_PLAYER}, manifest=manifest,
                                         acts=acts, collision=collision, view=view),
        # ? the game sends every render slot but the zone_ ones: received_messages (engine/game.py) would drop the
        # wall, knuckles & sparks slots nothing receives in the scratch archives, changing their bytes
        'game': create_hydro_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                                  rows_fill=objects['rowsFill'], knux_row=objects['knuxRow'], multi=multi,
                                  standalone=standalone),
        'presentation': presentation,
        'audio': audio,
    }
