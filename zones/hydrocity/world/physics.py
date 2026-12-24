# zones/hydrocity/world/physics.py
# act 2's water slides, the substep hook of hydrocity's physics descriptor (engine/player/collision.py create_player_physics)

from engine.core.tables import read_table
from engine.core.acts import act_names, for_act
from engine.core.blocks import L, V, block, call, entity, floor, list_, procedure, when

# the act 2 chunk ids whose surface is a water slide (byte_5744)
SLIDE_CHUNKS = read_table('zones/hydrocity/assets/tables/world-physics.json', 'SLIDE_CHUNKS', list, 10)


# sub_55BC (byte_5744): act 2's water-slide chunks under sonic's centre on plane b push ground speed toward -8 by $40
# a tick and hold s3's infinite inertia (no input, no friction); leaving one sets move_lock to 5 (S3K sub_717C), which
# counts down only on the ground
# * collision.py calls this hook as slide(acts=acts)
def slide(*, acts):
    if 2 not in acts:
        return {}
    # the act 2 chunk under sonic's centre, 1-based in the layout list
    chunk_index = floor((0 - V.player_y) / 128) * V.s3k_width_chunks + floor(V.player_x / 128) + 1
    on_slide = block('data_listcontainsitem', {'ITEM': L[act_names(2)['layout']][chunk_index]},
                     {'LIST': entity('declaration', 'hcz2_slide_chunks')})
    tick = when(V.grounded & V.s3k_collision_plane.eq(1) & on_slide, [
        when(floor(V.ground_speed) > -8, [V.ground_speed.change(-0.25 / V.step_count)]),
        V.facing.set(1 - 2 * (floor(V.ground_speed) < 0)), V.s3k_slide_active.set(1), V.move_lock.set(2),
    ], else_=[when(V.s3k_slide_active, [V.s3k_slide_active.set(0), V.move_lock.set(5)])])
    return {
        'declarations': [list_('hcz2_slide_chunks', SLIDE_CHUNKS)],
        'procedures': [procedure('hcz_slide_tick', [tick])],
        # the slide runs right after ground contact in each substep
        'substep': [for_act(acts, 2, [call('hcz_slide_tick')])],
    }
