# zones/angel-island/index.py
# the zone's entry for engine/compose.py: its manifest, catalogs & composed factories

from pathlib import Path

from engine.player.collision import create_player_physics
from engine.game import received_messages
from engine.core.js_compat import js_loads
from engine.objects.runtime import read_row_pin
from engine.player.tiles import read_collision_data
from engine.zone_entry import act_collision, load_zone_catalog, read_acts
from zones.angel_island.world.audio import create_aiz_audio
from zones.angel_island.game import END_INPUT, LOOP_KINDS, WATER, create_aiz_game
from zones.angel_island.manifest import manifest
from zones.angel_island.objects.registry import create_aiz_objects
from zones.angel_island.world.presentation import create_aiz_presentation

__all__ = ['manifest', 'water', 'collision_data', 'load_catalog', 'compose']

ZONE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = ZONE_ROOT.parent.parent
# the water table the game runs, which tools/replay/reach-check.mjs & the gate's water32 class read through the entry
water = WATER


# an act's decoded collision data (engine/player/tiles.py read_collision_data)
def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='AIZ', act=act)


# the zone's gzipped media catalog w/ the shared player catalog plus its own poses, whose other sections
# (knuckles) ride along (engine/zone_entry.py); the root defaults to this folder for probes
def load_catalog(zone_root=ZONE_ROOT):
    return load_zone_catalog(zone_root, label='Angel Island', gzip=True)


# the row pin compose takes by default (pin): every compose of a build holding both acts checks its rows against it, and
# engine/compose.py --write-pin composes w/ pin null & rewrites it
ROW_PIN = ZONE_ROOT / 'rows.pin.json'
# pin's default, read afresh each compose (a passed None composes unpinned)
_PINNED = object()


# the [first, last] runs of the rows of the given kinds, as the engine's autoscroll takes them
def _runs_of(rows, kinds):
    runs = []
    for i, row in enumerate(rows):
        if row['kind'] not in kinds:
            continue
        if runs and runs[-1][1] == i:
            runs[-1][1] = i + 1
        else:
            runs.append([i + 1, i + 1])
    return runs


# each built act's decoded data w/ its layout, which the world reads
def _decoded(acts):
    def layout(act):
        path = REPO_ROOT / manifest['decoded'] / ('act' + str(act)) / 'layout.json'
        return {'layout': js_loads(path.read_text(encoding='utf-8'))}

    return read_acts(manifest, acts, collision_data, layout)


# the object pass's scratch sonic's substeps write (the collapse, cork & rock loops, the rock break's arguments & the
# debris pool's cursors), which a second player shares (engine/player/characters.py SHARED)
PLAYER_SHARED = ['aiz_ta_k', 'aiz_ta_w0', 'aiz_tb_row', 'aiz_tb_way', 'aiz_tb_k', 'aiz_piece_slot', 'aiz_piece_next',
                 'aiz_piece_live']


# objects come first: the game reads their row ranges; the game comes last, as it sends only the render slots the other
# targets receive; multi is the multi-zone project's opt-in (engine/game.py create_game & engine/presentation/stage.py)
# * standalone is engine/compose.py's for every zone; angel island's archives ignore it
# * engine/compose.py calls entry.compose w/ these keywords for every zone, so the signature stays (noqa PLR0913)
def compose(  # noqa: PLR0913
        *, view, acts, tier, catalog, sounds, ui_root, donor, donor_names, multi=None, standalone=False, pin=_PINNED):
    pin = read_row_pin(ROW_PIN) if pin is _PINNED else pin
    decoded = _decoded(acts)
    objects = create_aiz_objects(view=view, acts=acts, catalog=catalog, decoded=decoded, pin=pin)
    presentation = create_aiz_presentation(catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                           donor=donor, donor_names=donor_names, multi=multi)
    audio = create_aiz_audio(sounds=sounds, acts=acts, view=view)
    received = received_messages([*presentation['targets'], *objects['targets'], *audio['targets']])
    act2 = decoded.get('act2')
    return {
        'objects': objects,
        # the auto-spin trigger & vines force a roll (kinds/traversal_a.py writes the flag); act 2's end walks sonic &
        # holds up under Ctrl_1_locked (game.py END_INPUT)
        'physics': create_player_physics(zone={'forcedRoll': {'flag': 'aiz_forced_roll'}, 'sampleInput': END_INPUT,
                                               'shared': PLAYER_SHARED},
                                         manifest=manifest, acts=acts, collision=act_collision(decoded), view=view),
        # act 2's latch rewrites its layout & the ship's loop moves the LOOP_KINDS rows
        'game': create_aiz_game(view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                                rows_fill=objects['rowsFill'], received=received,
                                layout=act2['collision'] if act2 is not None else None,
                                loop_rows=_runs_of(objects['metadata']['rows'], LOOP_KINDS), multi=multi),
        'presentation': presentation, 'audio': audio,
    }
