# engine/world/shake.py
# the screen shake: ShakeScreen_Setup's request scalars, tables & tick w/ Do_ShakeSound's rumble, on the drawn camera

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, list_, scalar, when

# s3.asm ScreenShakeArray (a timed shake's offset, read at the count left) & ScreenShakeArray2 (a continuous shake's,
# read at Level_frame_counter & $3F), native y-down px
SCREEN_SHAKE_ARRAY = read_table('assets/tables/engine-world-shake.json', 'SCREEN_SHAKE_ARRAY', list, 20)
SCREEN_SHAKE_ARRAY2 = read_table('assets/tables/engine-world-shake.json', 'SCREEN_SHAKE_ARRAY2', list, 64)
# the most either table moves the drawn camera, which a background plane covers past its edges
SHAKE_REACH = max(*map(abs, SCREEN_SHAKE_ARRAY), *SCREEN_SHAKE_ARRAY2)
# the request scalars & the offset, in declaration order: a continuous shake's hold (Screen_shake_flag negative; each
# writer sets it to 1 every tick it shakes & shake_tick clears it), a timed shake's count (Screen_shake_flag positive),
# the offset the tick writes (Screen_shake_offset) & Do_ShakeSound's mute (MGZ's Events_bg+$16)
SHAKE_STATE = ['s3k_shake_hold', 's3k_shake_timed', 's3k_shake_offset', 's3k_shake_mute']


def shake_scalars():
    return [scalar(id) for id in SHAKE_STATE]


def shake_tables():
    return [list_('s3k_shake_array', SCREEN_SHAKE_ARRAY), list_('s3k_shake_array2', SCREEN_SHAKE_ARRAY2)]


# ShakeScreen_Setup & Do_ShakeSound once a play tick: a held continuous shake wins over a timed count, which counts down
# here; neither counts down nor rumbles once sonic's routine is 6 (dying), when the offset is 0
# * the offset moves only the drawn camera (view_shake), as the screen events add Screen_shake_offset to
# Camera_Y_pos_copy & never to Camera_Y_pos, so objects, water & the camera's follow never see it
def shake_tick():
    ticks = V.stage_ticks
    return when(V.s3k_dead > 0, [V.s3k_shake_offset.set(0), V.s3k_shake_hold.set(0)], else_=[
        when(V.s3k_shake_hold > 0, [
            V.s3k_shake_offset.set(L.s3k_shake_array2[ticks % 64 + 1]),
            V.s3k_shake_hold.set(0),
            when(((ticks - 1) % 16).eq(0) & ~V.s3k_shake_mute, [broadcast('sfx_rumble_2')]),
        ], else_=[
            when(V.s3k_shake_timed > 0, [
                V.s3k_shake_timed.change(-1),
                V.s3k_shake_offset.set(L.s3k_shake_array[V.s3k_shake_timed + 1]),
            ], else_=[V.s3k_shake_offset.set(0)]),
        ]),
    ])


# a zone's viewShake (engine/game.py): the screen event's add to the drawn camera, unless the shake option is off;
# view_restore puts the saved camera back once the frame is drawn
def view_shake():
    return [when(V.opt_shake, [
        V.s3k_shake_y.change(0 - V.s3k_shake_offset),
        V.camera_y.change(0 - V.s3k_shake_offset),
    ])]
