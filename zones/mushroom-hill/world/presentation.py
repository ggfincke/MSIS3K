# zones/mushroom-hill/world/presentation.py
# draw mushroom hill's terrain, parallax backgrounds, pollen, title cards and any zone polish poses

from pathlib import Path

from engine.core.acts import act_names
from engine.presentation.stage import create_presentation, object_pose_branch
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.world.world import create_world

ROOT = Path(__file__).resolve().parents[1]
# carried poses used by vines.py and mushrooms.py when present in polish-assets.json
CANDIDATE_POSES = ('hang', 'twirl', 'fan', 'mhzRampTumble')


def _game_flags():
    """Mirror optional game flags (apparentAct, levelStarted) declared by any Mushroom Hill game part."""
    try:
        from zones.mushroom_hill.game import PARTS
    except ImportError:
        return {}
    flags = {}
    for name in ('apparentAct', 'levelStarted'):
        if any(part.get(name) for part in PARTS.parts):
            flags[name] = True
    return flags


def create_mhz_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, decoded, multi=None):  # noqa: PLR0913
    animations = (catalog.get('polish') or {}).get('animations') or {}
    poses = [name for name in CANDIDATE_POSES if name in animations]
    zone = {
        'id': manifest['id'],
        'titleCardName': 'MUSHROOM HILL',
        'titleCard': True,
        'playerHold': True,
        **_game_flags(),
        'menuShot': lambda act: str(ROOT / act_names(act)['menuShot']),
        **({'objectPoses': poses,
            'poses': lambda polish, h: {'branches': [object_pose_branch(polish, h, name) for name in poses]}}
           if poses else {}),
        'world': lambda c: create_world(c, decoded),
    }
    return create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root,
                               donor=donor, donor_names=donor_names, multi=multi)
