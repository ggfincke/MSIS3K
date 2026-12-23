# zones/marble-garden/world/presentation.py
# marble garden's presentation descriptor: sonic's carried poses, the story sprites & the world

from pathlib import Path

from engine.core.acts import act_names
from engine.core.js_compat import js_truthy
from engine.presentation.stage import create_presentation, object_pose_branch
from zones.marble_garden.manifest import manifest
from zones.marble_garden.events.story_sprites import knuckles_carry_grip, story_sprites
from zones.marble_garden.world.world import create_world

ZONE_ROOT = Path(__file__).resolve().parents[1]
# the carriers' poses: the pulley's hang, tails' carry & the twisting loop's twirl, from the zone polish catalog
# (polish-assets.json, merged by index.py's load_catalog), each the engine's carried pose (object_pose_branch); a top
# rider runs in sonic's own poses
CARRIER_POSES = ['hang', 'carried', 'twirl']


# tails_row is act 2's mgz-tails row from objects.py & decoded the entry's decoded acts, which world.py reads; the rest
# passes through to engine/presentation/stage.py
# ! mirrors create_presentation's keyword call from index.py compose, so its arg count stays (noqa PLR0913)
def create_mgz_presentation(  # noqa: PLR0913
        *, catalog, view, acts, tier, ui_root, donor, donor_names, tails_row, decoded, multi=None):
    for role in CARRIER_POSES:
        if not js_truthy(catalog['polish']['animations'].get(role)):
            raise ValueError('The Marble Garden polish catalog has no ' + role + ' animation')
    zone = {
        'id': manifest['id'], 'objectPoses': CARRIER_POSES,
        'poses': lambda polish, h: {'branches': [object_pose_branch(polish, h, name) for name in CARRIER_POSES]},
        'menuShot': lambda act: str(ZONE_ROOT / act_names(act)['menuShot']),
        'titleCardName': 'MARBLE GARDEN',
        'story': lambda c: story_sprites(c, tails_row=tails_row),
        'world': lambda c: create_world(c, decoded),
    }
    if 2 in acts:
        zone['knucklesCarryGrip'] = lambda place, polish: knuckles_carry_grip(place, polish, tails_row)
    return create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root, donor=donor,
                               donor_names=donor_names, multi=multi)
