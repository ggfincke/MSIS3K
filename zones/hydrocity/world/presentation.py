# zones/hydrocity/world/presentation.py
# hydrocity's presentation descriptor: its object poses, menu cue, water & cutscene sprites and world

from engine.core.tables import read_table
from pathlib import Path

from engine.core.acts import act_names
from engine.world.air import wet_acts
from engine.core.blocks import L, V, costume, join, list_, when
from engine.objects.cutscene_knuckles import knuckles_media, knuckles_sprite
from engine.presentation.menus import KEY_LAYOUTS, key_names
from engine.presentation.stage import create_presentation, object_pose_branch, point_in_direction
from engine.world.water import water_media, water_sprites
from zones.hydrocity.game import knuckles_hcz2
from zones.hydrocity.manifest import manifest
from zones.hydrocity.world.world import create_world

# the hand launcher is drawn on its own in object_pose_parts: as in s3, sonic stands on its palm in his run cycle
OBJECT_POSES = ['conveyor', 'bar', 'fan', 'current', 'column']
# every fan & the geyser hold the fan pose, so the intake's fanSpin & geyser poses ship no art
UNUSED_POSES = ['fanSpin', 'geyser']
# sonic's wet twins (engine/presentation/stage.py wet_recolour) take line 0 of PalID_HCZ1_Water (Levels/HCZ/Palettes/Act 1
# Water.bin), which PalID_HCZ2_Water (Act 2 Water.bin) repeats
WET_SONIC = {
    'prefix': 'hcz-wet-',
    'water': read_table('zones/hydrocity/assets/tables/world-presentation.json', 'WET_SONIC_PALETTE', list, 16),
}


# the object poses' body offsets & the bar's grip lists, and the pose branches sonic's pose runs after his body centre
def _object_pose_parts(polish, h):
    sonic_scale, median, poses = h['sonicScale'], h['median'], h['poses']
    animations = polish['animations']
    # the bar pose turns a quarter around its fist, so the body sits off the anchor along the turned fist-to-centre
    # vector
    bar_art = poses(animations['bar'])
    bar_body = {
        'x': sonic_scale * median([entry['width'] / 2 - (entry['width'] - entry['sourceHandAnchor']['x'])
                                   for entry in bar_art]),
        'y': sonic_scale * median([entry['sourceHandAnchor']['y'] - entry['height'] / 2 for entry in bar_art]),
    }
    bar_grip_lists = []
    for side, facing in (('left', -1), ('right', 1)):
        offsets = []
        for name in animations['bar'][side]:
            art = next(entry for entry in polish['sonic'] if entry['name'] == name)
            hand_x = (art['width'] - art['sourceHandAnchor']['x'] if side == 'right' else art['sourceHandAnchor']['x'])
            hand_x -= art['pivot']['x']
            # * float products, as js multiplies: a zero offset on the mirrored side is -0, which the exact dump keeps
            offsets.append({'x': facing * float(art['pivot']['y'] - art['sourceHandAnchor']['y']),
                            'y': -facing * float(hand_x)})
        for axis in ('x', 'y'):
            bar_grip_lists.append(list_('hcz_bar_hand_' + side + '_' + axis, [offset[axis] for offset in offsets]))

    def bar_grip_position(side):
        index = h['animationIndex'](animations['bar'], V.obj_player_pose_ticks)
        return h['place'](V.obj_player_anchor_x - V.camera_x - L['hcz_bar_hand_' + side + '_x'][index] * sonic_scale,
                          V.obj_player_anchor_y - V.camera_y - L['hcz_bar_hand_' + side + '_y'][index] * sonic_scale)

    bar = when(V.obj_player_pose.eq('bar'), [
        V.sonic_render_angle.set(0),
        # rotate around the source fist to keep its grip fixed on the pole
        when(V.obj_player_pose_facing < 0, [bar_grip_position('left')], else_=[bar_grip_position('right')]),
        point_in_direction(90 + V.obj_player_pose_facing * 90),
        V.sonic_body_x.set(V.obj_player_anchor_x + V.obj_player_pose_facing * bar_body['y']),
        V.sonic_body_y.set(V.obj_player_anchor_y - bar_body['x']),
        h['animationCostume']('sonic_anim_pose_bar', animations['bar'], V.obj_player_pose_ticks,
                              V.obj_player_pose_facing),
    ])

    # the other object poses are the engine's carried pose (drawn from the player position w/ the body shifted sideways
    # by their facing); an act 2 water slide reuses the horizontal current pose
    def carried(name):
        if name == 'bar':
            return bar
        test = V.obj_player_pose.eq(name) | V.obj_player_pose.eq('slide') if name == 'current' else None
        return object_pose_branch(polish, h, name, test)

    branches = [
        *(carried(name) for name in OBJECT_POSES),
        # loc_2F8CE sets anim 0 at a 16 px/tick ground speed, so the closed hand holds sonic upright in that speed's run
        # frames
        when(V.obj_player_pose.eq('hand'), [
            V.sonic_render_angle.set(0), h['footPosition'](0), point_in_direction(90),
            h['pose']('boost', h['boostFrame']),
            V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.player_y + h['lift']['run']),
        ]),
        # the whirlpool keeps the spread-limb tunnel spin; columns use their own upright turn above
        when(V.obj_player_pose.eq('boss-whirlpool'), [
            h['footPosition'](0), point_in_direction(90),
            h['animationCostume']('sonic_anim_pose_fan', animations['fan'], V.obj_player_pose_ticks),
            V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.player_y + h['familyLift'](poses(animations['fan']))),
        ]),
    ]
    return {'barGripLists': bar_grip_lists, 'branches': branches}


# the bar's break-through cue: its art joins the menu sprite's, which shows it first while sonic hangs from a bar; the
# bar lets go on the jump action, so each key layout has a cue naming its jump key, picked by opt_keys
def _menu_extras(*, cue_emit, show_cue):
    for i, layout in enumerate(KEY_LAYOUTS):
        cue_emit('hydro-bar-cue-' + str(i + 1), key_names(layout)['jump'], 'BREAK THROUGH')
    return [when(V.mode.eq('play') & (V.obj_bar > 0), show_cue(costume(join('hydro-bar-cue-', V.opt_keys))))]


# CutsceneKnux_HCZ2's actor (engine/objects/cutscene_knuckles.py) in the advance clips: stand while waiting, walk, stand then turn over
# the hold's last 25 ticks, spin through both hops, and after landing crouch, punch once toward sonic, then stand; each
# role draws the polish animation named here
KNUCKLES_POSES = {role: 'knux' + role[0].upper() + role[1:]
                  for role in ['walk', 'stand', 'turn', 'jump', 'land', 'punch']}


# the water sprites & act 2's cutscene knuckles
def _sprites(c, knux_row):
    # * only act 2 has the cutscene
    knuckles = knuckles_sprite(c, knuckles_hcz2(half=c['view']['halfWidth'], row=knux_row), KNUCKLES_POSES)
    return {'water': water_sprites(c), 'story': [knuckles] if c['has'](2) else []}


# the surface & splash art, and the cutscene knuckles' art in a build holding act 2; all of it ships at bitmap
# resolution 2 for its sprite's doubled size (knuckles' art is drawn at sonic's scale)
def _media(c):
    water = water_media(c)
    story = [knuckles_media(c, c['polish']['knuckles'], KNUCKLES_POSES)] if c['has'](2) else []
    return {'surface': water['surface'], 'story': story, 'effects': water['effects']}


# knux_row is the act 2 cutscene knuckles' obj_* row from objects.py & collision the built acts' decoded collision data
# (index.py), which world.py reads; the rest passes through to engine/presentation/stage.py, so the keywords stay flat (noqa
# PLR0913)
def create_hydro_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, knux_row,  # noqa: PLR0913
                              collision, multi=None, standalone=False):
    zone = {
        'id': manifest['id'], 'objectPoses': OBJECT_POSES, 'roles': ['waterSurface'], 'poses': _object_pose_parts,
        'menuShot': lambda act: str(Path(__file__).resolve().parents[1] / act_names(act)['menuShot']),
        'titleCardName': 'HYDROCITY', 'menuExtras': _menu_extras,
        'sprites': lambda c: _sprites(c, knux_row), 'media': _media, 'world': lambda c: create_world(c, collision),
        'wetSonic': WET_SONIC, 'wetActs': wet_acts(manifest),
    }
    polish = {**catalog['polish'],
              'sonic': [entry for entry in catalog['polish']['sonic'] if entry.get('kind') not in UNUSED_POSES]}
    return create_presentation(zone=zone, catalog={**catalog, 'polish': polish}, view=view, acts=acts, tier=tier,
                               ui_root=ui_root, donor=donor, donor_names=donor_names, multi=multi, standalone=standalone)
