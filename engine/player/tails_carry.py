# engine/player/tails_carry.py
# tails carrying sonic (Tails_Carry_Sonic & sub_1459E): the grab box, the hang, the jump off & the touch that lets go

from engine.core.blocks import V, add, call, when

# Tails_Carry_Sonic's loc_14474 & sub_1459E: sonic hangs $1C under tails
CARRY_DROP = 0x1C
# the tails assist's s3k_assist while calling & while carrying (engine/player/assist.py; 0 idle)
CALLING, CARRYING = 1, 2


# Tails_Carry_Sonic's loc_14542 box: sonic within x [-$10, $10) of tails & $20 to $30 under him (y up), as the
# conditions an all_ joins
def grab_box(sonic_x, sonic_y, tails_x, tails_y):
    return [~(sonic_x - tails_x < -16), sonic_x - tails_x < 16, ~(tails_y - sonic_y < 32), tails_y - sonic_y < 48]


# loc_14474: sonic at tails' x, $1C under him, w/ his speed & facing
def hang(x, y, vx, vy, facing):
    return [V.player_x.set(x), V.player_y.set(y - CARRY_DROP), V.vx.set(vx), V.vy.set(vy), V.facing.set(facing)]


# sub_1459E's hold on sonic beyond the hang: no ground speed, airborne, uncurled & not revving
def grab(x, y, vx, vy, facing):
    return [V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0), *hang(x, y, vx, vy, facing)]


# loc_14410's jump off: curled at -$380 (3.5 up), x_vel -+$200 by a held arrow, else tails' (the hang's)
def jump_off():
    return [
        V.launch_preserve_vx.set(add(0, V.input_axis.eq(0))), V.launch_vx.set(2 * V.input_axis), V.launch_vy.set(3.5),
        call('physics_launch'),
    ]


# a tile probe's solid at (x, y)
def probe_at(x, y):
    return [V.s3k_probe_x.set(x), V.s3k_probe_y.set(y), call('s3k_tile_point')]


# the carried sonic's touch (SonicKnux_DoLevelCollision on the hung sonic): obj_ay 1 when a tile sits under his feet or
# 12 px to either side of his centre
def touching():
    return [
        V.obj_ay.set(0),
        *probe_at(V.player_x, V.player_y - V.collision_radius - 2), when(V.s3k_probe_solid, [V.obj_ay.set(1)]),
        *probe_at(V.player_x - 12, V.player_y), when(V.s3k_probe_solid, [V.obj_ay.set(1)]),
        *probe_at(V.player_x + 12, V.player_y), when(V.s3k_probe_solid, [V.obj_ay.set(1)]),
    ]
