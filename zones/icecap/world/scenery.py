# zones/icecap/world/scenery.py
# source deformation bands and the act 2 cave transition latch

from engine.core.tables import read_table
from math import comb

from engine.core.blocks import V, when


# ICZ1_IntroDeform stores 16.16 offsets; rates here use 64ths of camera X
# and the drift and bias use 32nds of a pixel
MOUNTAIN_HEIGHTS = read_table('zones/icecap/assets/tables/world-scenery.json', 'MOUNTAIN_HEIGHTS', tuple, 13)
MOUNTAIN_SCROLL = (
    *((2 * (i + 1), 0, comb(i, 3)) for i in range(5)),
    *((14 + 3 * i, comb(i, 2), 20 + 15 * i + comb(i, 3)) for i in range(9)),
)
CAVE_HEIGHTS = read_table('zones/icecap/assets/tables/world-scenery.json', 'CAVE_HEIGHTS', tuple, 8)
CAVE_SCROLL = tuple((32 - 4 * min(i, 8 - i), 0, 0) for i in range(9))
ACT2_CAVE = 'icz_act2_cave'
ACT2_SEAM_PALETTE = 'icz_act2_seam_palette'
CAVE_READY_TICK = 'icz_cave_ready_tick'
# ICZ2BGE_Refresh redraws two of sixteen rows per frame before checking another crossing
CAVE_REFRESH_TICKS = 8


def cave_update(*, reset=False, from_act1=False):
    """Use the native camera for ICZ2_BackgroundInit and ICZ2BGE_Normal."""
    x = V.camera_native_x - 160
    y = 0 - V.camera_native_y - 112
    cave = V[ACT2_CAVE]
    in_range = ~(x < 0x1000) & (x < 0x3600)
    deep = ~(y < 0x720)
    ready = V[CAVE_READY_TICK]
    outdoor_palette = V[ACT2_SEAM_PALETTE].set(1 * (x < 0x720))
    can_exit = in_range & ~deep & ((x < 0x1900) | ~(x < 0x1b80))
    if reset:
        return [ready.set(0), outdoor_palette, cave.set((x < 0x3600) & (deep | ((x < 0x1000) & (~(y < 0x580)))))]
    if from_act1:
        return [cave.set(~(y < 0x580)), outdoor_palette, ready.set(V.stage_ticks + CAVE_REFRESH_TICKS)]
    crosses = (cave.eq(1) & can_exit) | (~cave & in_range & deep)
    return [when(crosses & ~(V.stage_ticks < ready), [
        cave.set(~cave), when(~cave, [outdoor_palette]), ready.set(V.stage_ticks + CAVE_REFRESH_TICKS),
    ])]
