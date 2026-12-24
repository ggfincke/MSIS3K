# zones/marble-garden/bosses/drill.py
# the drill body tunnelbot & the miniboss share: its spin-up & frame step, ceiling probe, shake & rocks, hurt boxes and turn

from engine.core.tables import read_frames
from engine.core.animate import animate_faster, ceiling_hit, random_step
from engine.core.blocks import V, and_, broadcast, mul, when
from engine.objects.rows import abs_, all_, any_, get, put
from zones.marble_garden.objects.platforms import PieceFlight, spawn_piece

# the view's half height: the rocks start $20 above our view's top edge
HALF_HEIGHT = 180

# byte_56931 through Animate_RawGetFaster: the delay falls to 0, then full-speed loops; the
# drill body's spin-up, shared by tunnelbot & the miniboss
spin = animate_faster([*read_frames('zones/marble-garden/assets/tables/bosses-drill.json', 'SPIN_FRAMES', 5), 0xfc], 0)


# Animate_Raw byte_56937: the drills' full-speed loop
def drill_frame():
    return put('frame', (get('frame') + 1) % 3)


# ObjCheckCeilingDist w/ y_radius $28: the drill tops out once the point 40 px above its centre is in a ceiling
# (mgz_ceiling 1), mgz_saved_plane holding the player's plane meanwhile
def drill_ceiling():
    return ceiling_hit(radius=40, saved='mgz_saved_plane', hit='mgz_ceiling')


# sub_567FE & loc_565EC: one rock at a random x from $40 left of the original screen's left edge across $200, a random
# rock frame (End Boss Debris 0-3), light gravity, a 96-tick life; w/ spires on, rock 0 is a hurting spire (1 in 4)
# adaptation: x by the centre transform, y $20 above our own view's top edge
def debris(c, spires):
    return [
        random_step('mgz_boss_seed'), V.mgz_piece_frame.set(108 + V.mgz_boss_seed % 4), V.mgz_piece_hurt.set(0),
        when(V.mgz_piece_frame.eq(108), [V.mgz_piece_frame.set(112), V.mgz_piece_hurt.set(1)]) if spires else [],
        random_step('mgz_boss_seed'), V.mgz_piece_x.set(V.camera_x - (0xa0 + 0x40) + V.mgz_boss_seed % 512),
        spawn_piece(c, frame=V.mgz_piece_frame, x=V.mgz_piece_x, y=V.camera_y + (HALF_HEIGHT + 0x20),
                    flight=PieceFlight(gravity=0.125, lifetime=96)),
        put('state', V.mgz_piece_hurt, V.mgz_piece_slot),
    ]


# loc_5631A / loc_564D4: the shaking drill steps -2 / +1 (original y-down) on alternate ticks, w/ sfx_Rumble2 & one
# rock every 8 ticks; `down` reverses the step for the flipped miniboss
def shake_step(c, *, down=False, spires=False):
    # +2 on even ticks, -1 on odd ones (scratch y up), negated going down
    step = mul(-1 if down else 1, 2 - 3 * (V.stage_ticks % 2))
    return [
        V.s3k_shake_hold.set(1),
        put('y', get('y') + step),
        when((V.stage_ticks % 8).eq(0), [broadcast('sfx_rumble_2'), debris(c, spires)]),
    ]


# the drill children loc_565C2 at (+-$1C, -$16), $9E hurt (4, 8); `fy` is the body's y flip (1 up, -1 down)
# * touch boxes add sonic's 8 px half width & collision_radius 11, as the engine's own kinds do
# * mul stays explicit: a literal fy must still emit the block
def drill_touch(fy):
    return any_(*(all_(abs_(V.obj_player_dx + dx) < 4 + 8, abs_(V.obj_player_dy + mul(22, fy)) < 8 + 11)
                  for dx in [28, -28]))


# the draw policy's turn hook (objects.py's draw turned): the miniboss art has no flipped frames, so a row on its sheet
# w/ flip_y -1 (drills down, r$C to r$12) draws turned 180 degrees, which the left-right symmetric body reads as a y
# flip; a pool piece w/ flip_y -1 (boss.py's defeat pieces of the upside-down miniboss) turns the same way
# * engine/objects/runtime.py calls it as turned(c=, ids_of=, sheet_is=, row=), & ids_of tests engine/objects/draw.py's sheets
def turned(*, ids_of, sheet_is, row, c=None):
    ids = [ids_of(lambda sheet, kind=kind: sheet.drawn == kind) for kind in ['mgz-miniboss', 'mgz-piece']]
    return [and_(sheet_is(sheet_ids), get('flip_y', row()).eq(-1)) for sheet_ids in ids if sheet_ids]
