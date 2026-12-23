# zones/angel-island/world/presentation.py
# angel island's presentation on the shared engine factory around its source world renderer

from engine.core.tables import read_table
from pathlib import Path

from engine.core.acts import act_names
from engine.world.air import wet_acts
from engine.core.blocks import L, V, costume, join, list_, when
from engine.presentation.menus import KEY_LAYOUTS, key_names
from engine.presentation.stage import create_presentation, object_pose_branch, point_in_direction
from zones.angel_island.events.opening import KNOCKOUT_POSE
from zones.angel_island.objects.traversal_a import player_poses
from zones.angel_island.objects.traversal_b import ROCK_CUE
from zones.angel_island.manifest import manifest
from zones.angel_island.objects.native_draw import native_pages
from zones.angel_island.world.world import create_world

ZONE_ROOT = Path(__file__).resolve().parents[1]
# the rock cue's key (engine/presentation/menus.py key_names) & action per kind (traversal_b's ROCK_CUE 1 side-break, 2 top-break): a
# side-break rock takes a fast roll, a top-break one a rolling landing, which a jump gives
ROCK_CUES = {'side': ('spin', 'SPIN DASH'), 'top': ('jump', 'JUMP TO BREAK')}


# the rock cue (the engine's key cue banner, one costume per kind & key layout) shows while sonic plays near the rock
def _menu_extras(*, cue_emit, show_cue):
    for kind, (key, action) in ROCK_CUES.items():
        for i, layout in enumerate(KEY_LAYOUTS):
            cue_emit('aiz-rock-cue-' + kind + '-' + str(i + 1), key_names(layout)[key], action)
    playing = (V.mode.eq('play') & V.s3k_dead.eq(0)) & (V.s3k_transition_state.eq(0) & (V[ROCK_CUE] > 0))
    return [
        when(playing, show_cue(when(V[ROCK_CUE].eq(1), [costume(join('aiz-rock-cue-side-', V.opt_keys))],
                                    else_=[costume(join('aiz-rock-cue-top-', V.opt_keys))]))),
    ]


# the opening's knocked-back Player_1 (kinds/opening.py holds the pose a tick at a time): the polish timeline's pose for
# each tick, its foot on the player & its body lifted by that pose's own centre, as the engine's hurt tumble lifts each
# of its poses (s3k_hurt_lift), so the hand-off to the hurt's held curl at the revert's end does not jump
def _knockout_branch(polish, h):
    animation = polish['animations'][KNOCKOUT_POSE]

    def art(name):
        return next((entry for entry in polish['sonic'] if entry['name'] == name), None)

    index = h['animationIndex'](animation, V.obj_player_pose_ticks)
    return {
        'lists': [list_('aiz_knockout_lift', [h['familyLift']([art(name)]) for name in animation['right']])],
        'branch': when(V.obj_player_pose.eq(KNOCKOUT_POSE), [
            V.sonic_render_angle.set(0), h['footPosition'](0), point_in_direction(90),
            V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.player_y + L.aiz_knockout_lift[index]),
            h['animationCostume']('sonic_anim_pose_' + KNOCKOUT_POSE, animation, V.obj_player_pose_ticks,
                                  V.obj_player_pose_facing),
        ]),
    }


# the ramp and tree pivot at the rider's centre, the vine at his grip
def _anchored_branch(polish, h, name):
    angle = 90 * V.obj_player_pose_facing if name == 'hollowTree' else 0
    return when(V.obj_player_pose.eq(name), [
        V.sonic_render_angle.set(angle), point_in_direction(90 - angle),
        h['place'](V.obj_player_anchor_x - V.camera_x, V.obj_player_anchor_y - V.camera_y),
        V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.player_y),
        h['animationCostume']('sonic_anim_pose_' + name, polish['animations'][name],
                              V.obj_player_pose_ticks, V.obj_player_pose_facing),
    ])


# select each traversal pose and the opening knockout
def _poses(polish, h):
    knockout = _knockout_branch(polish, h)
    return {
        'barGripLists': knockout['lists'],
        'branches': [object_pose_branch(polish, h, 'vineGrip'),
                     *(_anchored_branch(polish, h, name) for name in ('hollowTree', 'vineSpin', 'rampTumble')),
                     knockout['branch']],
    }


# the world's water pages & the native object pages ride together, compact-named, so tools/build/build.mjs needs no change
def _world(c):
    world = create_world(catalog=c['catalog'], view=c['view'], acts=c['acts'], blank=c['blank'])
    pages = native_pages(catalog=c['catalog'], view=c['view'], blank=c['blank'])
    return {**world, 'declarations': [*world['declarations'], *pages['declarations']],
            'targets': [*world['targets'], *pages['targets']], 'media': [*world['media'], *pages['media']]}


# sonic's wet twins (engine/presentation/stage.py wet_recolour) take line 0 of PalID_AIZ2_Water (Levels/AIZ/Palettes/Act 2
# Water.bin), whose line 0 PalID_AIZ_Water (Water.bin) shares
WET_SONIC = {'prefix': 'aiz-wet-', 'water': read_table('zones/angel-island/assets/tables/world-presentation.json', 'WET_SONIC_WATER', list, 16)}


# the real engine factory supplies menus, player effects and hud art; the options pass through to it (multi included)
# * keeps engine/presentation/stage.py create_presentation's flat keywords, which index.py's compose fills (noqa PLR0913)
def create_aiz_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, multi=None):  # noqa: PLR0913
    zone = {
        # the results card & the clear panel show the shown act (Apparent_act: act 1's on act 2's map until the relabel)
        # the opening's opt-ins (engine/README.md): the held Player_1 hides, the hud waits for Level_started_flag & the
        # act 1 card draws from the stage tick the game picks at the release
        'apparentAct': True, 'playerHold': True, 'levelStarted': True, 'titleCard': True, 'id': manifest['id'],
        'titleCardName': 'ANGEL ISLAND', 'menuExtras': _menu_extras,
        'menuShot': lambda act: str(ZONE_ROOT / act_names(act)['menuShot']),
        'objectPoses': [*player_poses['names'], KNOCKOUT_POSE], 'poses': _poses,
        'world': _world, 'wetSonic': WET_SONIC, 'wetActs': wet_acts(manifest),
    }
    return create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root, donor=donor,
                               donor_names=donor_names, multi=multi)
