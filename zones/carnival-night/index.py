# zones/carnival-night/index.py
# the zone's entry for engine/compose.py: its manifest, catalogs & composed factories

from pathlib import Path

from engine.player.collision import create_player_physics
from engine.game import received_messages
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.carnival_night.world.audio import create_cnz_audio
from zones.carnival_night.objects.carriers import STICK_FLAG
from zones.carnival_night.game import create_cnz_game, water as _water
from zones.carnival_night.events.intro import intro_input
from zones.carnival_night.manifest import manifest
from zones.carnival_night.objects.registry import create_cnz_objects
from zones.carnival_night.world.presentation import create_cnz_presentation
from zones.carnival_night.events.story import story_input

__all__ = ['manifest', 'load_catalog', 'water', 'collision_data', 'compose']


# the zone's gzipped media catalog w/ the shared player catalog plus its own poses (polish-assets.json; engine/zone_entry.py)
def load_catalog(zone_root):
    return load_zone_catalog(zone_root, label='Carnival Night', gzip=True)


# an act's decoded collision data (engine/player/tiles.py read_collision_data)
def _collision(act):
    return read_collision_data(decoded=manifest['decoded'], code='CNZ', act=act)


# act 2's water (the manifest's, game.py), and collision_data(act) is an act's decoded collision data: the tools reach
# a zone only through its entry
water = _water
collision_data = _collision

# the row pin compose takes by default (pin): every compose of a build holding both acts checks its rows against it, and
# engine/compose.py --write-pin composes w/ pin null & rewrites it
ROW_PIN = Path(__file__).resolve().parent / 'rows.pin.json'
# pin's default, read afresh each compose (a passed None composes unpinned)
_PINNED = object()


# the physics descriptor: the giant wheel's stick_to_convex (engine/player/collision.py stickToConvex, kinds/carriers.py)
# the object pass's scratch sonic's substeps write (the wall & cork pieces' loop & cursor), which a second player
# shares (engine/player/characters.py SHARED); compose adds act 1's opening input (intro.py intro_input) per view
PHYSICS = {'stickToConvex': {'flag': STICK_FLAG}, 'state': {STICK_FLAG: 0},
           'shared': ['cnz_piece_k', 'cnz_wall_next', 'cnz_cork_w']}


# objects come first: the game reads their row ranges; the game comes last, as it sends only the render slots the other
# targets receive; tier is the archive tier's levers & multi the multi-zone project's opt-in (engine/game.py
# create_game & engine/presentation/stage.py); the engine calls compose w/ these keywords, hence the noqa
# * standalone is engine/compose.py's for every zone; carnival night's archives ignore it
def compose(*, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False,  # noqa: PLR0913
            pin=_PINNED):
    pin = read_row_pin(ROW_PIN) if pin is _PINNED else pin
    decoded = read_acts(manifest, acts, _collision)
    objects = create_cnz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    presentation = create_cnz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root, donor=donor,
                                           donor_names=donor_names, decoded=decoded, multi=multi,
                                           rows=objects['metadata']['rows'])
    audio = create_cnz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    return {
        'objects': objects,
        'physics': create_player_physics(
            zone={**PHYSICS, 'sampleInput': [*intro_input(view, acts), *story_input(acts).get('sampleInput', [])]},
            manifest=manifest, acts=acts, collision=act_collision(decoded), view=view),
        'game': create_cnz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                                rows_fill=objects['rowsFill'], received=received, rows=objects['metadata']['rows'],
                                multi=multi),
        'presentation': presentation, 'audio': audio,
    }
