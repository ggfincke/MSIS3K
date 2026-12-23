# zones/marble-garden/events/story_sprites.py
# act 2's story sprites: tails carrying sonic over the end boss's collapse, and the boss's zoom, columns & capsule

from typing import TYPE_CHECKING

from engine.core.acts import for_act
from engine.core.blocks import L, V, block, costume, floor, list_, receive, stamp, when
from engine.player.characters import CHAR, characters_live
from engine.core.fence import stamper
from engine.presentation.stage import SONIC_SCALE, carry_grip_position
from engine.world.terrain import active, sprite

if TYPE_CHECKING:
    from engine.presentation.stage import PresentationContext


# the lower glove from each carrier costume's pivot, in right-facing art pixels (y up)
RISE_GLOVES = [(8.5, -13), (7.5, -13), (2.5, -14), (3, -14)]
FLY_GLOVE = (6, 2.5 - 17)


# knuckles' overhead hold pivots at his hand, so it follows the story actor's painted glove directly
def knuckles_carry_grip(place, polish, tails_row):
    x, y = L.obj_x[tails_row] - V.camera_x, L.obj_y[tails_row] - V.camera_y
    facing = L.obj_flip[tails_row]

    def at(glove):
        dx, dy = glove
        return place(x + facing * (dx * SONIC_SCALE), y + dy * SONIC_SCALE)

    frame = floor(V.stage_ticks / polish['animations']['tailsRise']['ticksPerFrame']) % len(RISE_GLOVES)
    return [when(V.mgz_tails.eq(2), [when(frame.eq(i), [at(glove)]) for i, glove in enumerate(RISE_GLOVES)],
                 else_=[at(FLY_GLOVE)])]


def _turn(direction):
    return [block('motion_setrotationstyle', {}, {'STYLE': 'all around'}), block('motion_pointindirection', {'DIRECTION': direction})]


# act 2's story sprites in the engine's story slot, each stamping its art into the pen layer (no clones):
# "Marble Garden Tails" (the advance 3 tails clips) & "Marble Garden Boss FX" (the zoom boss, collapse & capsule)
# detail: zones/marble-garden/docs/NOTES.md#story_sprites
def story_sprites(c: PresentationContext, *, tails_row):
    if not c['has'](2):
        return {'story': [], 'media': []}
    view, acts, catalog, polish, place = c['view'], c['acts'], c['catalog'], c['polish'], c['place']
    sonic_scale, animation_lists, animation_costume = c['sonicScale'], c['animationLists'], c['animationCostume']

    def live(body):
        return when(active(), [for_act(acts, 2, body)])

    draw = stamper(view)
    # the arrival rises w/ the transition clip, the carry flies & a released tails hovers; the clips face left & mirror
    animations = polish['animations']
    clips = {'rise': animations['tailsRise'], 'fly': animations['tailsFly'], 'hover': animations['tailsHover']}

    def tails_at(name):
        return L['obj_' + name][tails_row]

    def clip(role, ticks):
        return animation_costume('mgz_tails_' + role, clips[role], ticks, tails_at('flip'))

    tails_lists = [declaration for role, animation in clips.items()
                   for declaration in animation_lists('mgz_tails_' + role, animation)]
    # the lift turns upright over four costumes, moving the lower glove back toward the body
    tails_lists += [list_('mgz_rise_glove_x', [x for x, _ in RISE_GLOVES]), list_('mgz_rise_glove_y', [y for _, y in RISE_GLOVES])]
    rise_frame = c['animationIndex'](clips['rise'], V.stage_ticks)
    facing = tails_at('flip')
    grip = when(V.mgz_tails.eq(2), [
        carry_grip_position(place, facing, hand_x=L.mgz_rise_glove_x[rise_frame], hand_y=L.mgz_rise_glove_y[rise_frame]),
    ], else_=[carry_grip_position(place, facing, hand_x=FLY_GLOVE[0], hand_y=FLY_GLOVE[1])])
    carrying = V.mgz_tails_carry & V.obj_boss_controlled & V.obj_player_pose.eq('carried')
    if characters_live(view):
        carrying = carrying & V.s3k_char.eq(CHAR['sonic'])
    tails = sprite('mgz_tails', 'Marble Garden Tails', tails_lists, [
        receive('mgz_tails_render', 'particles_render', [live([when(V.mgz_tails > 1, [
            when(V.mgz_tails.eq(2), [clip('rise', V.stage_ticks)], else_=[
                when(V.mgz_tails_carry, [clip('fly', V.stage_ticks)], else_=[clip('hover', V.stage_ticks)]),
            ]),
            when(carrying, [grip], else_=[place(tails_at('x') - V.camera_x, tails_at('y') - V.camera_y)]), stamp(),
        ])])]),
    ], [], {'size': 2 * 100 * sonic_scale})

    zoom = catalog['act2']['zoom']
    columns = catalog['act2']['collapse']['columns']
    # the sprite's art ships at bitmap resolution 2 & draws at 200%, so the zoom's sizes double too; the build allows a
    # size block on such a sprite only as one of these
    # * the media's sizeBlocks share these two blocks w/ the script, as the js does
    zoom_sizes = [block('looks_setsizeto', {'SIZE': 2 * L.mgz_zoom_sizes[V.mgz_zoom_scale + 1]}),
                  block('looks_setsizeto', {'SIZE': 200})]
    # loc_4ACFC's scaled copy: its centre is the pass's, its top-left corner (the costume's pivot) 256/(index+4) px up &
    # left of it, at 400/(index+4) percent from index 4
    zoom_copy = when(V.mgz_zoom, [
        costume(zoom['name']), *_turn(90), zoom_sizes[0],
        place(V.mgz_zoom_x - 256 / (V.mgz_zoom_scale + 4) - V.camera_x,
              V.mgz_zoom_y + 256 / (V.mgz_zoom_scale + 4) - V.camera_y), stamp(),
        zoom_sizes[1],
    ])
    # the falling columns hang from their top-left corners, each at its offset below the block's top
    falling_columns = [
        draw(column['left'] - V.camera_x, 0 - (column['top'] + L.mgz_collapse_offset[k + 1]) - V.camera_y, column['merged'])
        for k, column in enumerate(columns)
    ]

    # Obj_EggCapsule flying (render flag bit 1): the body & its hanging button turned over
    def capsule_at(y, name):
        return draw(V.mgz_capsule_x - V.camera_x, y - V.camera_y, name)

    capsule = [
        *_turn(-90),
        when(V.mgz_capsule_frame.eq(1), [capsule_at(V.mgz_capsule_y, 'h2-egg-capsule-1')], else_=[
            capsule_at(V.mgz_capsule_y, 'h2-egg-capsule-0'),
        ]),
        capsule_at(V.mgz_button_y, 'h2-egg-capsule-5'),
        *_turn(90),
    ]
    boss_fx = sprite('mgz_boss_fx', 'Marble Garden Boss FX', [list_('mgz_zoom_sizes', zoom['sizes'])], [
        receive('mgz_boss_fx_back', 'zone_back_render', [live([zoom_copy])]),
        receive('mgz_boss_fx_columns', 'zone_mid_render', [live([when(V.mgz_collapse.eq(2), [
            *_turn(90), falling_columns,
        ])])]),
        receive('mgz_boss_fx_capsule', 'zone_front_render', [live([when(V.mgz_capsule > 0, capsule)])]),
    ], [], {'size': 200})
    fx_names = {zoom['name'], *(column['merged'] for column in columns), 'h2-egg-capsule-0', 'h2-egg-capsule-1',
                'h2-egg-capsule-5'}
    tails_names = {name for animation in clips.values() for name in [*animation['left'], *animation['right']]}
    return {'story': [tails, boss_fx], 'media': [
        {'targetName': 'Marble Garden Tails', 'entries': [e for e in polish['tails'] if e['name'] in tails_names],
         'bitmapResolution': 2, 'scale': sonic_scale},
        {'targetName': 'Marble Garden Boss FX', 'entries': [e for e in catalog['act2']['objects'] if e['name'] in fx_names],
         'bitmapResolution': 2, 'sizeBlocks': zoom_sizes},
    ]}
