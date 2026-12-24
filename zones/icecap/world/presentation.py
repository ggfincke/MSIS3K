# zones/icecap/world/presentation.py
# draw icecap's terrain, character opening, title cards and underwater air display

from engine.core.tables import read_table
from pathlib import Path

from engine.core.acts import act_names
from engine.world.air import wet_acts
from engine.core.blocks import V, costume, floor, join, receive, stamp, when
from engine.presentation.stage import ART_SIZE, SONIC_DRY_LINE, create_presentation
from engine.world.terrain import active, sprite
from zones.icecap.manifest import manifest
from zones.icecap.world.opening_visuals import opening_media, opening_player_stamps, opening_targets
from zones.icecap.world.world import create_world

ROOT = Path(__file__).resolve().parents[1]
# line zero of the act 2 water palette recolours the shared Modern Sonic poses
WET_SONIC = {'prefix': 'icz-wet-', 'water': read_table('zones/icecap/assets/tables/world-presentation.json', 'WET_SONIC_WATER', list, 16)}
# pal_knuckles & loadwaterpalette patch line 0 colours 2-4 for knuckles
WET_KNUCKLES = {
    'prefix': 'icz-wet-',
    'dry': [*SONIC_DRY_LINE[:2], *read_table('zones/icecap/assets/tables/world-presentation.json', 'WET_KNUCKLES_DRY_PATCH', list, 3), *SONIC_DRY_LINE[5:]],
    'water': [*WET_SONIC['water'][:2], *read_table('zones/icecap/assets/tables/world-presentation.json', 'WET_KNUCKLES_WATER_PATCH', list, 3), *WET_SONIC['water'][5:]],
}


def _splash(c):
    if not c['has'](2):
        return []
    age = V.stage_ticks - V.icz_splash_started
    draw = when(active() & V.s3k_act.eq(2) & ~(age < 0) & (age < 36), [
        costume(join('icz-water-splash-', floor(age / 4) + 1)),
        c['place'](V.icz_splash_x - V.camera_x, V.s3k_water_visual_y - V.camera_y), stamp(),
    ])
    return [sprite('icz_water_splash', 'IceCap Water Splash', [], [
        receive('icz_water_splash_render', 'water_render', [draw]),
    ], [], {'size': ART_SIZE})]


def _media(c):
    effects = [{'targetName': 'IceCap Water Splash', 'entries': c['polish']['icecapWaterSplash'],
                'bitmapResolution': 2}] if c['has'](2) else []
    return {'story': opening_media(c), 'effects': effects}


def create_icz_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, decoded, multi=None):  # noqa: PLR0913
    zone = {
        'id': manifest['id'], 'titleCardName': 'ICECAP', 'apparentAct': True, 'titleCard': True,
        'menuShot': lambda act: str(ROOT / act_names(act)['menuShot']), 'wetActs': wet_acts(manifest),
        'wetSonic': WET_SONIC, 'wetCharacters': {'tails': WET_SONIC, 'knuckles': WET_KNUCKLES}, 'playerHold': True,
        'world': lambda c: create_world(c, decoded),
        'sprites': lambda c: {'story': opening_targets(c), 'water': _splash(c)}, 'media': _media,
    }
    presentation = create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                                       donor=donor, donor_names=donor_names, multi=multi)
    opening_player_stamps(presentation, catalog['polish'], acts, view)
    return presentation
