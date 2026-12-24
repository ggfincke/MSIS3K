# zones/launch-base/world/presentation.py
# draw launch base's terrain, title cards and underwater air display, plus each wave unit's own sprites

from engine.core.tables import read_table
from pathlib import Path

from engine.core.acts import act_names
from engine.world.air import wet_acts
from engine.presentation.stage import create_presentation
from zones.launch_base.world import launch_art
from zones.launch_base.manifest import manifest
from zones.launch_base.world.rider_render import SONIC_ROLES, character_riders, sonic_poses
from zones.launch_base.world.world import create_world

ROOT = Path(__file__).resolve().parents[1]
# line zero of Pal_LBZ_Water (Levels/LBZ/Palettes/Act 2 Water.bin) recolours the shared Modern Sonic poses
WET_SONIC = {'prefix': 'lbz-wet-', 'water': read_table('zones/launch-base/assets/tables/world-presentation.json', 'WET_SONIC_WATER', list, 16)}


def create_lbz_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, decoded, multi=None):  # noqa: PLR0913
    zone = {
        'id': manifest['id'], 'titleCardName': 'LAUNCH BASE', 'titleCard': True, 'playerHold': True, 'apparentAct': True,
        'menuShot': lambda act: str(ROOT / act_names(act)['menuShot']), 'wetActs': wet_acts(manifest),
        'wetSonic': WET_SONIC, 'objectPoses': SONIC_ROLES, 'poses': sonic_poses,
        'characterRiders': character_riders,
        **({'bodyReplaced': launch_art.body_replaced, 'story': launch_art.story} if 1 in acts else {}),
        'world': lambda c: create_world(c, decoded),
    }
    return create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                               donor=donor, donor_names=donor_names, multi=multi)
