# zones/marble-garden/index.py
# the zone's entry for engine/compose.py: its manifest, catalogs & composed factories

from pathlib import Path

from engine.player.collision import create_player_physics
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.marble_garden.world.audio import create_mgz_audio
from zones.marble_garden.game import create_mgz_game
from zones.marble_garden.objects.machinery import rider_hurt_guard
from zones.marble_garden.manifest import manifest
from zones.marble_garden.objects.registry import create_mgz_objects
from zones.marble_garden.world.presentation import create_mgz_presentation

__all__ = ['manifest', 'load_catalog', 'water', 'collision_data', 'compose']


# the shared player catalog plus the zone's own poses & tails clips (polish-assets.json; engine/zone_entry.py)
def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Marble Garden')


# an act's decoded collision data (engine/player/tiles.py read_collision_data)
def _collision(act):
    return read_collision_data(decoded=manifest['decoded'], code='MGZ', act=act)


# marble garden is dry, and collision_data(act) is an act's decoded collision data: the tools reach a zone only through
# its entry
water = None
collision_data = _collision

# the row pin compose takes by default (pin): every compose of a build holding both acts checks its rows against it, and
# engine/compose.py --write-pin composes w/ pin null & rewrites it
ROW_PIN = Path(__file__).resolve().parent / 'rows.pin.json'
# pin's default, read afresh each compose (a passed None composes unpinned)
_PINNED = object()


# the object pass's scratch sonic's substeps write (the gate burst's loop & the debris pool's cursors), which a second
# player shares (engine/player/characters.py SHARED)
PLAYER_SHARED = ['mgz_gate_k', 'mgz_piece_slot', 'mgz_piece_next', 'mgz_piece_live']


# objects come first: the game reads its row ranges & the presentation its tails row; the game comes last, as it sends
# only the render slots the other targets receive; tier is the archive tier's levers & multi the multi-zone project's
# opt-in (engine/game.py create_game & engine/presentation/stage.py)
# * standalone is engine/compose.py's for every zone; marble garden's archives ignore it
# ! the engine calls compose w/ these keywords (the zone contract), so its arg count stays (noqa PLR0913)
def compose(  # noqa: PLR0913
        *, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False, pin=_PINNED):
    pin = read_row_pin(ROW_PIN) if pin is _PINNED else pin
    decoded = read_acts(manifest, acts, _collision)
    objects = create_mgz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    presentation = create_mgz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root, donor=donor,
                                           donor_names=donor_names, tails_row=objects['tailsRow'], decoded=decoded,
                                           multi=multi)
    audio = create_mgz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    return {
        'objects': objects,
        # a top rider is only knocked back by a hit (no ring loss, shield loss or death), as HurtCharacter's riding branch
        'physics': create_player_physics(zone={'hurtGuard': rider_hurt_guard, 'shared': PLAYER_SHARED},
                                         manifest=manifest, acts=acts,
                                         collision=act_collision(decoded), view=view),
        'game': create_mgz_game(view=view, objects=objects, acts=acts, received=received, catalog=catalog,
                                multi=multi),
        'presentation': presentation, 'audio': audio,
    }
