# zones/icecap/world/slides.py
# apply the original act 1 terrain slides to the live rider

from engine.core.tables import read_table
from engine.core.blocks import L, V, floor, when

# sub_71E4 pairs byte_7498's foreground chunks with byte_74A2's signed speed thresholds
SLIDE_SPEEDS = read_table('zones/icecap/assets/tables/world-slides.json', 'SLIDE_SPEEDS', dict, 10)
STATE = {'icz_slide_active': 0, 'icz_slide_chunk': 0, 'icz_slide_target': 0}


def reset():
    return [V[id].set(value) for id, value in STATE.items()]


def _accelerate():
    # the native comparison and facing both read the signed high byte before changing inertia
    speed_byte = floor(V.ground_speed)
    target = V.icz_slide_target
    return [
        V.facing.set(1 - 2 * (speed_byte < 0)),
        when(target < 0, [
            when(speed_byte > target, [V.ground_speed.change(-0.25)]),
        ], else_=[
            when(speed_byte < target, [V.ground_speed.change(0.25)]),
        ]),
        V.icz_slide_active.set(1), V.player_pose.set('slide'),
        # use the existing skid art for the slide pose on each rider
        V.skid_active.set(1), V.skid_facing.set(V.facing), V.skid_ticks.set(0),
    ]


def after_motion():
    # look up the rider center, since the last collision probe can be in a neighboring chunk
    column = floor(V.player_x / 128)
    row = floor(((0 - V.player_y) % V.s3k_wrap_px) / 128)
    on_terrain = V.grounded & V.obj_standing.eq(0) & ~V.obj_controlled
    return [
        V.icz_slide_chunk.set(0), V.icz_slide_target.set(0),
        when(V.s3k_act.eq(1) & on_terrain & ~(column < 0) & (column < V.s3k_width_chunks), [
            V.icz_slide_chunk.set(L.act1_layout[row * V.s3k_width_chunks + column + 1]),
            *[when(V.icz_slide_chunk.eq(chunk), [V.icz_slide_target.set(speed)])
              for chunk, speed in SLIDE_SPEEDS.items()],
        ]),
        when(~V.icz_slide_target.eq(0), _accelerate(), else_=[
            when(V.icz_slide_active, [
                V.icz_slide_active.set(0), V.move_lock.set(5),
                V.skid_active.set(0), V.skid_ticks.set(0),
            ]),
        ]),
    ]
