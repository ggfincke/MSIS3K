# zones/carnival-night/world/presentation.py
# carnival night's presentation descriptor: the carriers' poses, act 2's cutscene knuckles & the world

from engine.core.tables import read_table
from pathlib import Path

from engine.core.acts import act_names, for_act
from engine.world.air import wet_acts
from engine.core.blocks import L, V, costume, join, receive, stamp, when
from engine.objects.cutscene_knuckles import knuckles_media, knuckles_sprite
from engine.presentation.menus import KEY_LAYOUTS, key_names
from engine.presentation.stage import carry_grip_position, create_presentation, object_pose_branch
from engine.world.terrain import active, sprite
from zones.carnival_night.objects.carriers import CYLINDER_CUE
from zones.carnival_night.manifest import manifest
from zones.carnival_night.events.story import story_rows, story_scripts
from zones.carnival_night.world.world import create_world

ZONE_ROOT = Path(__file__).resolve().parents[1]
# the carried poses from the zone polish catalog (polish-assets.json, merged by index.py's load_catalog), each the
# engine's carried pose (object_pose_branch): the column twirl (the cylinder & the barber pole), the wire cage's turn
# (kinds/carriers.py) & the hover fans' & vacuum tubes' fan (kinds/bouncers.py)
CARRIER_POSES = ['twirl', 'wireCage', 'fan']


# the barrel of doom's pump cue (the engine's key cue banner, one costume per key layout) shows for the ticks left in
# kinds/carriers.py CYLINDER_CUE after the session's first catch, naming the layout's down & up keys
def _menu_extras(*, cue_emit, show_cue):
    for i, layout in enumerate(KEY_LAYOUTS):
        keys = key_names(layout)
        cue_emit('cnz-barrel-cue-' + str(i + 1), keys['down'] + '/' + keys['up'], 'PUMP THE BARREL')
    playing = (V.mode.eq('play') & V.s3k_dead.eq(0)) & (V.s3k_transition_state.eq(0) & (V[CYLINDER_CUE] > 0))
    return [when(playing, show_cue(costume(join('cnz-barrel-cue-', V.opt_keys))))]


# the cutscene knuckles' roles (engine/objects/cutscene_knuckles.py knuckles_sprite) as Map_CutsceneKnux frames & ticks a frame: the
# stand ($16), byte_666BF's taunt, byte_666AF's hop, byte_666B9 into byte_666BF's laugh & byte_6669F's run
KNUX_ROLES = {
    'stand': read_table('zones/carnival-night/assets/tables/world-presentation.json', 'KNUX_ROLE_STAND', tuple, 2),
    'taunt': read_table('zones/carnival-night/assets/tables/world-presentation.json', 'KNUX_ROLE_TAUNT', tuple, 2),
    'jump': read_table('zones/carnival-night/assets/tables/world-presentation.json', 'KNUX_ROLE_JUMP', tuple, 2),
    'laugh': read_table('zones/carnival-night/assets/tables/world-presentation.json', 'KNUX_ROLE_LAUGH', tuple, 2),
    'run': (list(read_table('zones/carnival-night/assets/tables/world-presentation.json', 'KNUX_ROLE_RUN_FRAMES', tuple, 8)), 5),
}
# the intake's mirrored twin of frame f (intake_story.py MIRRORED)
KNUX_MIRRORED = 0x40
KNUX_NAME = 'Carnival Night Knuckles'


# the native frames face as the rom's unflipped sprite (row flip -1, the left lists) & their twins flipped; the art is
# the rom's own size, so c's sonic scale is 1
def _knuckles_context(c):
    def names(frames, flip=0):
        return ['h2-cutscene-knuckles-' + str(frame + flip) for frame in frames]

    animations = {'cnzKnux' + role: {'left': names(frames), 'right': names(frames, KNUX_MIRRORED), 'ticksPerFrame': ticks}
                  for role, (frames, ticks) in KNUX_ROLES.items()}
    polish = {**c['polish'], 'animations': {**c['polish']['animations'], **animations}}
    return {**c, 'polish': polish, 'sonicScale': 1}


KNUX_POSES = {role: 'cnzKnux' + role for role in KNUX_ROLES}


# a dedicated story sprite draws the transient actor without allocating a player, sidekick or assist slot
def _intro_sprite(c):
    if not c['has'](1):
        return {'story': [], 'media': []}
    clips = {role: c['polish']['animations'][role] for role in ('tailsFly', 'tailsIdle', 'tailsBall')}
    lists = [entry for role, clip in clips.items() for entry in c['animationLists']('cnz_' + role, clip)]

    def pose(role):
        index = c['animationIndex'](clips[role], V.cnz_tails_age)
        return costume(L['cnz_' + role + '_right'][index])

    actor = sprite('cnz_tails', 'Carnival Night Tails', lists, [
        receive('cnz_tails_render', 'particles_render', [when(active(), [for_act(c['acts'], 1, [
            when(V.cnz_tails > 0, [
                when(V.cnz_tails_grounded.eq(1) | V.cnz_tails.eq(1), [pose('tailsIdle')], else_=[
                    when(V.cnz_tails.eq(5), [pose('tailsBall')], else_=[pose('tailsFly')]),
                ]),
                when(V.cnz_tails_carry & V.obj_boss_controlled & V.obj_player_pose.eq('cnzCarried'),
                     [carry_grip_position(c['place'], 1, hand_y=2.5 - 17)],
                     else_=[c['place'](V.cnz_tails_x - V.camera_x, V.cnz_tails_y - V.camera_y)]), stamp(),
            ]),
        ])])]),
    ], [], {'size': 2 * 100 * c['sonicScale']})
    names = {name for clip in clips.values() for direction in ('left', 'right') for name in clip[direction]}
    return {'story': [actor], 'media': [
        {'targetName': 'Carnival Night Tails', 'entries': [e for e in c['polish']['tails'] if e['name'] in names],
         'bitmapResolution': 2, 'scale': c['sonicScale']},
    ]}


# act 2's cutscene knuckles (both scripts on one sprite) & his art; rows is the objects' row receipt (index.py)
def _story(c, rows):
    story = _intro_sprite(c)
    if c['has'](2):
        context = _knuckles_context(c)
        scripts = story_scripts(story_rows(rows), c['view']['halfWidth'])
        art = [entry for entry in c['catalog']['act2']['objects'] if entry.get('kind') == 'cutscene-knuckles']
        story['story'].append(knuckles_sprite(context, scripts, KNUX_POSES, name=KNUX_NAME))
        story['media'].append(knuckles_media(context, art, KNUX_POSES, name=KNUX_NAME))
    return story


# decoded is the entry's decoded acts, which world.py reads, & rows the objects' row receipt, whose knuckles rows the
# cutscene sprite draws; the rest passes through to engine/presentation/stage.py
# compose (index.py) forwards its keywords flat, so the signature stays flat (noqa PLR0913)
def create_cnz_presentation(*, catalog, view, acts, tier, ui_root, donor, donor_names, decoded, multi=None,  # noqa: PLR0913
                            rows=()):
    poses = [*CARRIER_POSES, 'carried', 'cnzCarried']
    zone = {
        'id': manifest['id'], 'playerHold': True, 'objectPoses': poses,
        'poses': lambda polish, h: {'branches': [object_pose_branch(polish, h, name) for name in poses]},
        'menuShot': lambda act: str(ZONE_ROOT / act_names(act)['menuShot']),
        'titleCardName': 'CARNIVAL NIGHT', 'menuExtras': _menu_extras,
        'world': lambda c: create_world(c, decoded),
        'story': lambda c: _story(c, rows),
        # act 2's water shows sonic's air bubbles & countdown (engine/world/air.py)
        'wetActs': wet_acts(manifest),
    }
    return create_presentation(zone=zone, catalog=catalog, view=view, acts=acts, tier=tier, ui_root=ui_root, donor=donor,
                               donor_names=donor_names, multi=multi)
