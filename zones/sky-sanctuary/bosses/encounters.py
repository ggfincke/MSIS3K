# zones/sky-sanctuary/bosses/encounters.py
# run the two rematches and mecha sonic's normal and emerald-powered attacks

from engine.core.animate import cx, cy, flicker
from engine.core.blocks import V, broadcast, call, cos, floor, mul, sin, when
from engine.core.tables import read_table
from engine.objects.rows import damage, get, hit_request, put, touch
from engine.player.physics import boss_hit

PHASE, TIME, HP = V.ssz_phase, V.ssz_time, V.obj_boss_hp
X, Y, FRAME = V.ssz_enemy_x, V.ssz_enemy_y, V.ssz_frame
PART, SUB = get('range'), get('subtype')
GHZ, MTZ, MECHA, CRANE, RECHARGE, SUPER, ESCAPE, RESCUE, PAN = range(1, 10)
MECHA_FALL, SUPER_FALL = 10, 11
ARENA_LEFT = 0x100
# loc_7CB64 decrements 60-1 to zero before allocating the scroll & boss in successive slots
PAN_START = 60 - 1
ARENA_SURFACE = 0x4C0 - 1
THROW, CRASH = 5, 6
# loc_7BA38 opens a second screen. loc_7BB20 sets the middle of the attack lanes
ARENA_RIGHT = ARENA_LEFT + 0x140
EMERALD_X = ARENA_RIGHT + 0x100
SUPER_CENTER = 0x290
# ticks after mecha's landing: loc_7B996 restarts the clock & music, loc_7BA38 locks knuckles & opens the screen
RESTART, LOCK = 192, 380
STEP, BEAT, SPEED = V.ssz_escape_step, V.ssz_escape_turn, V.ssz_escape_jump


def ship_y(ticks=BEAT):
    # Swing_Setup1's $C0 speed & $10 pull bob the crane four pixels each way, 23 ticks a side & down first
    beat = ticks % 23
    return -0x430 - floor(beat * (23 - beat) / 32 * (1 - 2 * (floor(ticks / 23) % 2)))


def _crane_collision():
    # loc_7CBA4 looks for mecha below the ship before bobbing. loc_7CBCE checks a shorter range after it
    step = V.ssz_crane_step
    dx = floor(X) - floor(V.ssz_crane_x)
    dy = floor(0 - Y) + ship_y()
    under = ~(dx < -0x20) & (dx < 0x20) & ~(dy < 0)
    return [
        when(step < CRASH, [
            when(step.eq(4) & under & (dy < 0x78), [step.set(THROW)]),
            BEAT.change(1), V.ssz_claw_y.set(ship_y() - 0x23),
            when(under & (dy < 0x30), [
                step.set(CRASH), broadcast('sfx_crash'), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            ]),
        ], else_=[when(step < CRASH + 65, [step.change(1)])]),
    ]


def _rebound():
    # loc_7B70E pauses, backs up & rolls left to the arena edge. loc_7B7EC rebounds into the crane
    age = V.ssz_escape_collapse
    return [
        when(STEP.eq(6), [
            FRAME.set(4 + (age > 2) + (age > 5) + (age > 9)),
            when(age > 14, [FRAME.set(8 + floor((age - 15) / 5))]),
            Y.change(SPEED), SPEED.change(-1 / 8),
            when(~(Y > 0x1F - ARENA_SURFACE), [
                Y.set(0x1F - ARENA_SURFACE), FRAME.set(1), STEP.set(7), age.set(0), broadcast('sfx_mecha_land'),
            ]),
        ]),
        when(STEP.eq(5) & age.eq(32), [
            STEP.set(6), SPEED.set(0), age.set(0),
        ]),
        when(STEP.eq(4) & (age > 16), [
            Y.change(SPEED), SPEED.change(-56 / 256),
            when(~(SPEED > 0), [STEP.set(5), age.set(0)]),
        ]),
        when(STEP.eq(3), [
            SPEED.change(1 / 8), X.change(SPEED),
            when(floor(X) < ARENA_LEFT + 0x21, [STEP.set(4), age.set(0), SPEED.set(6.25)]),
        ]),
        when(STEP.eq(2) & (age > 16), [
            X.change(1), when(age.eq(24), [STEP.set(3), SPEED.set(-6.25), broadcast('sfx_dash')]),
        ]),
    ]


def _ambush():
    # loc_7D134 sets bit 4 on the check AFTER the last pixel. loc_7B3AC then arms byte_7D541
    age = V.ssz_escape_collapse
    return [
        age.change(1),
        when(STEP > 0, [
            # byte_7D54A leads into byte_7D523's three-frame loop through the rebound
            when(FRAME > 2, [FRAME.set(3 + (FRAME - 2) % 3)]),
            *_rebound(),
        ]),
        when(STEP.eq(1), [
            X.change(-2), Y.change(SPEED), SPEED.change(-56 / 256),
            when(age < 9, [FRAME.set(1 + 2 * (age > 2) + (age > 4) + (age > 6))]),
            # loc_7B6EE adds the floor distance to the position word, preserving its fraction
            when(~(Y > 0xF - ARENA_SURFACE), [
                Y.change(floor(0 - Y) + 0xF - ARENA_SURFACE), STEP.set(2), age.set(0), broadcast('sfx_mecha_land'),
            ]),
        ]),
        when(STEP.eq(0) & (age > 0), [
            FRAME.set(1 + ((age > 6) & (age < 17))),
            when(age.eq(18), [STEP.set(1), age.set(0), SPEED.set(6)]),
        ]),
    ]


def _first_pass():
    # loc_7b520 stands up, then loc_7b57a arms the same 18-tick windup as the ambush
    age = V.ssz_escape_collapse
    edge = ARENA_RIGHT - 32
    return [
        age.change(1),
        when(STEP.eq(7), [
            V.ssz_open.set(1), FRAME.set(2 - (age > 10) - (age > 16)),
            when(age > 81, [FRAME.set(1 + ((age > 87) & (age < 98)))]),
            when(age.eq(99), [STEP.set(8), age.set(0), SPEED.set(6)]),
        ], else_=[
            # the ambush consumed attack 2. the next entry in byte_7b62e is attack 0, a jump then a dash
            when(STEP < 11, [
                when(FRAME > 2, [FRAME.set(3 + (FRAME - 2) % 3)]),
                when(STEP.eq(8) & (age < 9), [FRAME.set(1 + 2 * (age > 2) + (age > 4) + (age > 6))]),
                V.ssz_open.set(1 * (FRAME < 3)),
            ]),
            when(STEP.eq(11), [
                Y.change(SPEED), SPEED.change(-1 / 8),
                # Animate_RawMultiDelay advances past the first pair before reading byte_7D4DE
                FRAME.set(4 + (age > 2) + (age > 5) + (age > 9) + (age > 14)),
                V.ssz_open.set(1 * (FRAME > 6)),
                when(~(Y > 0x1F - ARENA_SURFACE), [
                    Y.set(0x1F - ARENA_SURFACE), STEP.set(0), TIME.set(47), age.set(0),
                    # loc_7b4ec plays the landing before contacts can interrupt the handoff
                    broadcast('sfx_mecha_land'),
                ]),
            ]),
            when(STEP.eq(10) & age.eq(32), [STEP.set(11), SPEED.set(0), age.set(0)]),
            when(STEP.eq(9), [
                SPEED.change(-1 / 8), X.change(SPEED),
                when(~(floor(X) < edge), [X.change(edge - floor(X)), STEP.set(10), age.set(0)]),
            ]),
            when(STEP.eq(8), [
                X.change(2), Y.change(SPEED), SPEED.change(-56 / 256),
                when(~(SPEED > 0), [STEP.set(9), SPEED.set(7.5), broadcast('sfx_dash')]),
            ]),
        ]),
    ]


def arena(left, top):
    return [
        V.s3k_cam_min_x.set(cx(left)), V.s3k_cam_max_x.set(cx(left)),
        V.s3k_cam_min_y.set(cy(top)), V.s3k_cam_max_y.set(cy(top)), V.s3k_boss_camera_lock.set(1),
    ]


def start(phase, track, x, y):
    return [
        PHASE.set(phase), TIME.set(0), HP.set(8), V.obj_boss_started.set(1), V.obj_boss_defeated.set(0),
        V.ssz_open.set(0), X.set(x), Y.set(y), FRAME.set(0),
        V.s3k_music_override.set(track), broadcast('boss_music_start'),
    ]


def _rematches():
    age = TIME - 32
    patrol = (age - 288) % 512
    high = (HP < 8) & (patrol > 128) & (patrol < 384)
    return [
        when(PHASE.eq(GHZ), [
            when((age > 0) & (age < 105), [Y.change(-1)]),
            when((age > 104) & (age < 217), [X.change(-1)]),
            when(age > 104, [Y.set(-0x7E8 + 7 * sin((age - 104) * 4))]),
            when(age > 264, [X.set(0x200 - 32 * sin((age - 264) * 1.8))]),
            V.ssz_open.set((age > 0) * 1),
        ]),
        when(PHASE.eq(MTZ), [
            when((age > 0) & (age < 289), [Y.change(-1)]),
            when(age > 288, [
                X.set(0x1700 - patrol),
                when(patrol > 128, [X.set(0x1680 + patrol - 128)]),
                when(patrol > 384, [X.set(0x1780 - (patrol - 384))]),
                when(high & (Y < -0x3B0), [Y.change(1.5)]),
                when(~high & (Y > -0x420), [Y.change(-1.5)]),
            ]),
            V.ssz_open.set((age > 0) * 1),
        ]),
    ]


def _normal(center, floor_y, start_side=-1, *, first_landed=False):
    # horizontal passes alternate with a rolling dive. the spinning shell hurts even during an attack
    step = TIME % 288
    side = start_side * (1 - 2 * (floor(TIME / 288) % 2))
    return [
        X.set(center + side * 118), Y.set(floor_y + 32), FRAME.set(0), V.ssz_open.set(1),
        when(step < 48, [
            FRAME.set(2), X.set(center + side * (step * 5 - 118)), V.ssz_open.set(0),
        ]),
        when(step.eq(48) & (TIME > 48) if first_landed else step.eq(48), [broadcast('sfx_mecha_land')]),
        when((step > 95) & (step < 192), [
            Y.change(108 * sin((step - 96) * 180 / 96)), X.change((96 - step) * side * 2.5),
            FRAME.set(8 + floor(TIME / 4) % 2), V.ssz_open.set(0),
        ]),
        when((step > 191) & (step < 240), [
            X.set(center + side * ((step - 192) * 5 - 118)), FRAME.set(2),
        ]),
        when(step.eq(240), [broadcast('sfx_mecha_spark')]),
        when(TIME < 16, [V.ssz_open.set(0)]),
    ]


def _super():
    # at two hits left the aerial pass dives and a radial burst replaces aimed shots
    turn = TIME % 360
    distance = EMERALD_X - SUPER_CENTER
    return [
        V.ssz_open.set((turn > 263) * 1), FRAME.set(8), X.set(SUPER_CENTER), Y.set(-0x420),
        when(turn < 64, [
            X.change((64 - turn) * (distance / 64)),
            # the first pass leaves loc_7BE9C's hover at -$430; later passes rise from the emerald return
            when(TIME < 64, [Y.set(-0x430 + turn / 4)], else_=[Y.set(-0x454 + turn)]),
            FRAME.set(14),
        ]),
        when((turn > 63) & (turn < 224), [
            X.change(112 * sin((turn - 64) * 2.25)),
            when(HP < 3, [Y.change(108 * sin((turn - 64) * 4.5))]),
        ]),
        when((turn > 223) & (turn < 264), [Y.change((224 - turn) * 3)]),
        when(turn > 263, [Y.set(-0x4A0), FRAME.set(0)]),
        when(turn.eq(264), [broadcast('sfx_crash')]),
        when(turn > 327, [X.change((turn - 328) * (distance / 32)), Y.change((turn - 328) * 2.375), FRAME.set(14)]),
    ]


# an effect-pool boss explosion within dx & dy of a point, offset by seed as engine.core.animate's jitter does
def _explode_at(x, y, seed, dx=32, dy=32):
    slot = V.obj_projectile_slot
    return [
        V.obj_effect_type.set(5), call('s3k_spawn_effect'), when(slot > 0, [
            put('x', x + (mul(seed, 37) % (2 * dx) - dx), slot), put('y', y + (mul(seed, 23) % (2 * dy) - dy), slot),
            broadcast('sfx_explode'),
        ]),
    ]


# sub_7D35A's CreateBossExp04 follows mecha every third tick from the defeat until the fall sets bit 5
# * it runs after the fall's own step, so the landing tick adds none, & BEAT counts on through each TIME restart
def _defeat_explosions(falling):
    return [when(falling, [
        when((BEAT > 0) & (BEAT % 3).eq(0), _explode_at(X, Y, BEAT)), BEAT.change(1),
    ])]


def _mecha_fall(act):
    # sub_7D35A (128) -> loc_7B858/7B87C (MoveSprite_LightGravity $20) -> loc_7B888 -> loc_7D056 / loc_7B8E6
    step = V.ssz_escape_step
    floor_y = (-0x680 if act == 1 else -0x4C0) + 32
    on_land = [
        Y.set(floor_y), V.ssz_escape_jump.set(0), broadcast('sfx_mecha_land'),
        *([step.set(2), TIME.set(0)] if act == 1 else [
            V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
            PHASE.set(RECHARGE), TIME.set(0), step.set(0), BEAT.set(0),
        ]),
    ]
    results_gate = (
        step.eq(2) & (TIME > 119) & V.grounded & ~V.obj_boss_controlled & ~V.obj_controlled
        & ~V.hurt_active & V.s3k_player_hold.eq(0) & V.s3k_ring_hold.eq(0) & V.s3k_transition_state.eq(0)
    )
    return [
        FRAME.set(14),
        when(step.eq(0), [
            when(TIME > 128, [step.set(1), V.ssz_escape_jump.set(0)]),
        ], else_=[
            when(step.eq(1), [
                Y.change(0 - V.ssz_escape_jump), V.ssz_escape_jump.change(1 / 8),
                when(~(Y > floor_y), on_land),
            ], else_=[
                when(results_gate, [
                    step.set(3), V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
                    call('s3k_results_start'),
                ]),
            ] if act == 1 else []),
        ]),
        *_defeat_explosions(PHASE.eq(MECHA_FALL) & (step < 2)),
    ]


def _recharge():
    # loc_7B984 -> 7B9D2 -> 7BA28 rev-up, loc_7BA90 charge, 7BABE brake, 7BB06 leap & 7BBAC settle on the emerald
    # * runs in mecha's motion before _show so each frame draws on the tick it updates (loc_7B81A)
    # * later steps come first, so each one starts on the tick after it is set
    land_y = 0x4B - ARENA_SURFACE
    return [
        BEAT.change(1),
        when(STEP.eq(4), [
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_mecha_transform')]),
            FRAME.set(1), when(BEAT > 6, [FRAME.set(2)]), when(BEAT > 16, [FRAME.set(19)]),
            when(BEAT > 22, [FRAME.set(21)]), when(BEAT.eq(27), [STEP.set(5), BEAT.set(0)]),
        ]),
        when(STEP.eq(3), [
            X.change(1.5), Y.change(SPEED), SPEED.change(-1 / 8),
            when(~(SPEED > 0) & ~(Y > land_y), [
                Y.set(land_y), STEP.set(4), BEAT.set(0), broadcast('sfx_mecha_land'),
            ]),
        ]),
        when(STEP.eq(2), [
            SPEED.change(-0.1875), X.change(SPEED),
            when(BEAT > 16, [FRAME.set(1)]), when(BEAT > 22, [FRAME.set(8)]),
            when(BEAT.eq(24), [STEP.set(3), BEAT.set(0), SPEED.set(4)]),
        ]),
        when(STEP.eq(1), [
            X.change(6), when(~(X < EMERALD_X - 0xAA), [STEP.set(2), BEAT.set(0), SPEED.set(6)]),
        ]),
        when(STEP.eq(0), [
            FRAME.set(14 + ((BEAT > 6) & (BEAT < 311))), when(BEAT > 317, [FRAME.set(2)]),
            when((BEAT > LOCK - 60) & (V.stage_ticks % 16).eq(0), [broadcast('sfx_spindash')]),
            when(BEAT.eq(LOCK), [STEP.set(1), BEAT.set(0)]),
        ]),
    ]


def _emerald(view):
    # loc_7C864 reads bit 6 after mecha toggles it, including the release tick. loc_7BDF6 clears it at lift-off
    live = (PHASE.eq(RECHARGE) & (STEP > 0)) | PHASE.eq(SUPER) | PHASE.eq(SUPER_FALL)
    toggle = (PHASE.eq(RECHARGE) & ((STEP.eq(4) & (BEAT > 0)) | STEP.eq(5))) | (PHASE.eq(SUPER) & STEP.eq(0))
    # two-tick scratch samples one parity a frame, so its draw uses flicker() w/o altering simulation state
    flash = (1 - get('frame')) if view['ticksPerFrame'] == 1 else flicker(view, V.stage_ticks)
    return _show(live, EMERALD_X, -0x4A8, toggle * flash, flip=1)


def _super_intro():
    # loc_7BDBE (byte_7D5FF) -> loc_7BE0E ascent to -$430 -> loc_7BE42 (byte_7D645) -> loc_7BE4E/7BE9C (64 ticks)
    # * later steps come first, so each one starts on the tick after it is set
    return [
        when(STEP.eq(3), [
            BEAT.change(1), FRAME.set(17),
            when(BEAT.eq(64), [STEP.set(4), BEAT.set(0), TIME.set(0)]),
        ]),
        when(STEP.eq(2), [
            BEAT.change(1), FRAME.set(8),
            when(BEAT > 16, [FRAME.set(1)]), when(BEAT > 22, [FRAME.set(16)]),
            when(BEAT > 38, [FRAME.set(1)]), when(BEAT > 44, [FRAME.set(17)]),
            when(BEAT.eq(46), [STEP.set(3), BEAT.set(0), broadcast('sfx_super_transform')]),
        ]),
        when(STEP.eq(1), [
            FRAME.set(8), Y.change(SPEED), SPEED.change(-1 / 8),
            when(~(Y < -0x430), [Y.set(-0x430), STEP.set(2), BEAT.set(0)]),
        ]),
        when(STEP.eq(0), [
            BEAT.change(1),
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_mecha_transform')]),
            FRAME.set(1), when(BEAT > 4, [FRAME.set(2)]), when(BEAT > 20, [FRAME.set(1)]),
            when(BEAT > 24, [FRAME.set(8)]),
            when(BEAT.eq(26), [STEP.set(1), BEAT.set(0), SPEED.set(4.5)]),
        ]),
    ]


def _super_fall():
    # loc_7D39E -> sub_7D35A (128) -> 7B87C drop -> 7BC32 (192) -> 7BC3E fade+32 -> 7BC70/7BCB0 (57) -> RESCUE
    step = V.ssz_escape_step
    floor_y = -0x4C0 + 32
    return [
        FRAME.set(14),
        when(step.eq(0), [
            when(TIME > 128, [step.set(1), V.ssz_escape_jump.set(0)]),
        ], else_=[
            when(step.eq(1), [
                Y.change(0 - V.ssz_escape_jump), V.ssz_escape_jump.change(1 / 8),
                when(~(Y > floor_y), [
                    Y.set(floor_y), V.ssz_escape_jump.set(0), broadcast('sfx_mecha_land'),
                    step.set(2), TIME.set(0),
                ]),
            ], else_=[
                when(step.eq(2), [
                    when(TIME > 191, [
                        V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
                        step.set(3), TIME.set(0), Y.change(-0x20),
                    ]),
                ], else_=[
                    when(step.eq(3), [
                        when(TIME > 31, [step.set(4), TIME.set(0)]),
                    ], else_=[
                        when(step.eq(4) & (TIME > 56), [PHASE.set(RESCUE), TIME.set(0)]),
                    ]),
                ]),
            ]),
        ]),
        *_super_explosions(),
    ]


def _super_explosions():
    # loc_7CF14 spawns CreateBossExp0C on the floor & two loc_7CF4E/7CF7C CreateBossExp1E emitters moving +-2 px/tick
    floor_y = V.camera_native_y - 0x60
    outward_y = -0x4C0 + 32 - 0x30
    since = TIME + 192 * STEP.eq(3) + 224 * STEP.eq(4)
    left_limit, right_limit = V.s3k_cam_min_x - 0xB0, V.s3k_cam_min_x + 0xB0
    left_x, right_x = X - 2 * since, X + 2 * since
    left_live = since.eq(0) | (~(X - 2 > right_limit) & ~(left_x < left_limit))
    right_live = since.eq(0) | (~(X + 2 < left_limit) & ~(right_x > right_limit))
    return [
        *_defeat_explosions(PHASE.eq(SUPER_FALL) & (STEP < 4)),
        when(STEP.eq(2) & (TIME < 187) & (TIME % 3).eq(0), _explode_at(V.s3k_cam_min_x, floor_y, TIME, 128)),
        when((STEP > 1) & (since % 3).eq(0), [
            when(left_live, _explode_at(left_x, outward_y, since + 17, 16, 16)),
            when(right_live, _explode_at(right_x, outward_y, since + 41, 16, 16)),
        ]),
    ]


def _missile_explosions():
    # sub_7BD30 sounds four times, 32 ticks apart, from the tick after the white fade starts into the rescue
    fade = PHASE.eq(SUPER_FALL) & STEP.eq(4) & (TIME.eq(1) | TIME.eq(33))
    rescue = PHASE.eq(RESCUE) & (TIME.eq(8) | TIME.eq(40))
    return when(fade | rescue, [broadcast('sfx_boss_explosion')])


def fight(act):
    if act == 1:
        return [
            *_rematches(),
            when(PHASE.eq(MECHA), _normal(0x1A40, -0x680)),
            when(PHASE.eq(MECHA_FALL), _mecha_fall(1)),
            when(PHASE.eq(ESCAPE) & (V.ssz_escape_collapse > 0) & (V.ssz_escape_step < 3) & (Y > -0x7D0), [
                Y.change(0 - V.ssz_escape_collapse * 0.25),
            ]),
        ]
    return [
        when(PHASE.eq(MECHA) & STEP.eq(0), _normal(cx(ARENA_LEFT), -0x4C0, start_side=1, first_landed=True)),
        when(PHASE.eq(MECHA_FALL), _mecha_fall(2)),
        when(PHASE.eq(SUPER) & STEP.eq(4), _super()),
        when(PHASE.eq(SUPER_FALL), _super_fall()),
        _missile_explosions(),
    ]


def _show(test, x, y, frame, turns=None, flip=None):
    face = put('flip', (1 - 2 * (x < V.player_x)) if flip is None else flip)
    return [put('visible', test * 1), when(test, [
        put('x', x), put('y', y), put('frame', frame), face if turns is None else when(turns, [face]),
    ])]


def _facing_held():
    # the first pass hands off at 47 before drawing the landing. afterPlayers advances to 48 on that tick
    landing = V.s3k_act.eq(2) & TIME.eq(47)
    leaping = (STEP < 3) | (STEP.eq(3) & (BEAT < 33))
    return (
        (PHASE.eq(MECHA) & ((STEP > 6) | landing))
        | PHASE.eq(MECHA_FALL) | PHASE.eq(SUPER_FALL)
        | (PHASE.eq(RECHARGE) & leaping) | (PHASE.eq(SUPER) & (STEP < 4))
    )


def _run_right():
    # loc_7BBE0 writes right into Ctrl_1_logical. motion runs after the locked poll & before the player's tick
    return [V.input_axis.set(1), V.s3k_raw_input_axis.set(1), V.s3k_held_right.set(1), V.s3k_held_left.set(0),
            V.facing.set(1)]


def _shot(vx, vy):
    slot = V.obj_projectile_slot
    return [
        call('s3k_spawn_projectile'), when(slot > 0, [
            put('x', X, slot), put('y', Y, slot), put('vx', vx, slot), put('vy', vy, slot),
            put('frame', 21, slot), put('timer', 108, slot),
        ]),
    ]


def _salvo():
    # loc_7C764 aimed shots use sfx_BossLaser; loc_7C6F0 8-way word_7D172 burst uses sfx_BossProjectile
    burst = read_table('zones/sky-sanctuary/assets/tables/bosses-encounters.json', 'BURST', tuple, 8)
    return [
        when((HP > 2) & ((TIME % 360 % 48).eq(16)) & ((TIME % 360) > 63) & ((TIME % 360) < 224),
             [_shot((V.player_x - X) / 45, (V.player_y - Y) / 45), broadcast('sfx_boss_laser')]),
        when((HP < 3) & (TIME % 360).eq(112), [
            [_shot(vx / 256, -vy / 256) for vx, vy in burst], broadcast('sfx_boss_projectile'),
        ]),
    ]


def _laser():
    # ChildObjDat_7AB80 releases a second shot eight ticks after the first
    slot, beat = V.obj_projectile_slot, TIME % 30
    side = 1 - 2 * (X > V.player_x)
    return [when(PHASE.eq(MTZ) & (HP < 4) & (beat.eq(0) | beat.eq(8)), [
        _shot(4 * side, 0),
        when(slot > 0, [
            put('state', 1, slot), put('frame', 13 - beat.eq(8), slot),
            put('x', X + side * (12 + 12 * beat.eq(8)), slot), put('y', Y + 4, slot),
            put('flip', 0 - side, slot), broadcast('sfx_laser'),
        ]),
    ])]


def _orb():
    # the seven orbiters peel off in row order, one per hull hit
    spin = TIME * 2 + (PART + 1) * 360 / 7
    radius = 39 + 65 * (sin(TIME * 1.5) + 1) / 2
    return [
        put('visible', PHASE.eq(MTZ) * 1),
        when(PHASE.eq(MTZ), [
            when(PART < 8 - HP, [
                when(get('timer').eq(0), [
                    put('vx', 0.5 - (get('x') > 0x1700)), put('vy', 4), put('frame', 14),
                ]),
                put('timer', get('timer') + 1), put('x', get('x') + get('vx')),
                put('y', get('y') + get('vy')), put('vy', get('vy') - 0.21875),
                when(get('y') < -0x42C, [put('y', -0x42C), put('vy', 4)]),
                when(get('timer') > 180, [put('active', 0), put('visible', 0)]),
            ], else_=[
                put('x', X + radius * sin(spin)), put('y', Y + 4 + 16 * cos(spin)),
                put('frame', floor(TIME / 8) % 4),
            ]),
        ]),
    ]


def motion(c):
    on = c['onKind']
    swing = 64 * sin(TIME * 2)
    extended = PHASE.eq(GHZ) & (TIME > 247)
    glint = V.opt_flash | (floor(get('cooldown') / 3) % 2).eq(0)
    # Wait_Draw calls loc_7CC26 -> Go_Delete_Sprite on tick 64, hiding pilot & claw there, then still draws crane once
    crane = PHASE.eq(CRANE) | (PHASE.eq(PAN) & (V.ssz_crane_step < CRASH + 65))
    crane_parts = PHASE.eq(CRANE) | (PHASE.eq(PAN) & (V.ssz_crane_step < CRASH + 64))
    # loc_7CAF8 flips the ship right on return & Refresh_ChildPositionAdjusted carries that to pilot & claw
    crane_flip = 1 - 2 * (PHASE.eq(PAN) | (PHASE.eq(CRANE) & (V.ssz_crane_step > 2)))
    regular = PHASE.eq(MECHA) | PHASE.eq(MECHA_FALL) | PHASE.eq(RECHARGE) | (PHASE.eq(SUPER) & ((STEP < 3) | V.ssz_open))
    regular = regular | (PHASE.eq(PAN) & (TIME > PAN_START - 2))
    regular = regular | (PHASE.eq(ESCAPE) & (V.ssz_escape_step < 3) & (Y > -0x7C0))
    regular = regular | (PHASE.eq(SUPER_FALL) & (V.ssz_escape_step < 3))
    super_charged = PHASE.eq(SUPER) & (STEP > 2) & ~V.ssz_open
    live = V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0)
    return [
        on('ghz', _show(PHASE.eq(GHZ) & glint, X, Y, 10)),
        on('mtz', [_show(PHASE.eq(MTZ) & glint, X, Y, 10), _laser()]),
        on('head', _show((SUB.eq(0xAA) & PHASE.eq(GHZ)) | (SUB.eq(0xF6) & PHASE.eq(MTZ)),
                         X, Y + 28, 0)),
        on('chain', _show(extended, X + PART * 16 * sin(swing), Y - PART * 16 * cos(swing), 2)),
        on('ball', _show(extended, X + 96 * sin(swing), Y - 96 * cos(swing), floor(TIME / 8) % 2)),
        on('orb', _orb()),
        on('crane', [when(live & PHASE.eq(PAN), _crane_collision()),
                     _show(crane, V.ssz_crane_x, ship_y(), 10, flip=crane_flip)]),
        on('pilot', _show(crane_parts, V.ssz_crane_x, ship_y() + 0x20, 1, flip=crane_flip)),
        on('claw', [_show(crane_parts, V.ssz_crane_x, V.ssz_claw_y, floor(TIME / 16) % 2, flip=crane_flip),
                    when(crane_parts & (V.obj_boss_controlled | PHASE.eq(PAN)), [put('frame', 2)])]),
        on('mecha', [
            when(live, [
                when(PHASE.eq(PAN) & V.s3k_cam_min_x.eq(cx(ARENA_LEFT)), _ambush()),
                when(PHASE.eq(MECHA) & (STEP > 6), _first_pass()),
                when(PHASE.eq(RECHARGE), _recharge()),
                when(PHASE.eq(SUPER) & (STEP < 4), _super_intro()),
            ]),
            *_show(regular & glint, X, Y, FRAME, turns=~_facing_held()),
            when(PHASE.eq(PAN), [put('flip', 1 - 2 * STEP.eq(7))]),
            # byte_7D60A spins him in the air only when he leaps facing right
            when(PHASE.eq(RECHARGE) & STEP.eq(3) & (get('flip') < 0) & (BEAT > 8), [
                put('frame', 9 + floor((BEAT - 9) / 6)),
            ]),
            when(PHASE.eq(RECHARGE) & STEP.eq(5) & (BEAT > 0), _run_right()),
        ]),
        on('charged', [
            *_show(super_charged, X, Y, FRAME, turns=~(STEP < 4)),
            when(super_charged & (STEP < 4), [put('flip', 1)]),
            when(PHASE.eq(SUPER) & STEP.eq(4), _salvo()),
        ]),
        on('emerald', _emerald(c['view'])),
    ]


def _defeat():
    live_fight = PHASE.eq(GHZ) | PHASE.eq(MTZ) | PHASE.eq(MECHA) | PHASE.eq(SUPER)
    return [when(live_fight, [
        V.score.change(1000), V.ssz_open.set(0), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        broadcast('sfx_explode'), TIME.set(0),
        when(PHASE.eq(GHZ) | PHASE.eq(MTZ), [
            when(PHASE.eq(GHZ), [V.ssz_ghz.set(1)], else_=[V.ssz_mtz.set(1)]),
            PHASE.set(0), V.obj_boss_started.set(0),
            V.s3k_music_override.set(''), broadcast('music_start'),
        ], else_=[
            V.s3k_hud_timer.set(0), FRAME.set(14),
            V.ssz_escape_step.set(0), V.ssz_escape_jump.set(0), BEAT.set(0),
            when(V.s3k_act.eq(1), [
                # sub_7D35A leaves players free through the 128-tick wait, drop & 120-tick wait until results lock them
                PHASE.set(MECHA_FALL), V.obj_boss_defeated.set(1),
            ], else_=[
                when(PHASE.eq(MECHA), [
                    # sub_7D35A leaves knuckles free through the 128-tick wait, drop & 192-tick wait before recharge
                    PHASE.set(MECHA_FALL),
                ], else_=[
                    # loc_7D39E locks both x bounds on Camera_X_pos, the native camera & not the drawn one's lead
                    PHASE.set(SUPER_FALL), V.obj_boss_defeated.set(1),
                    V.s3k_cam_min_x.set(floor(V.camera_native_x)), V.s3k_cam_max_x.set(V.s3k_cam_min_x),
                ]),
            ]),
        ]),
    ])]


def _hit():
    return [HP.change(-1), put('cooldown', 32)]


def bird_targets(c):
    return {kind: {
        'vulnerable': get('visible').eq(1) & PHASE.eq(phase) & V.ssz_open & (HP > 0) & get('cooldown').eq(0),
        'hit': [*_hit(), when(HP.eq(0), _defeat(), else_=[broadcast('sfx_boss_hit')])],
    } for kind, phase in [('ghz', GHZ), ('mtz', MTZ), ('mecha', MECHA)]}


def contact(c):
    on = c['onKind']
    live = get('visible').eq(1) & (HP > 0)
    hit = boss_hit(hit=_hit(), defeat=_defeat())
    body = [when(live & get('cooldown').eq(0) & (touch(20, 22) | hit_request()), [
        when(c['attacking']() & V.ssz_open, hit, else_=damage()),
    ])]
    return [
        on('ghz', body), on('mtz', body), on('mecha', [when(PHASE.eq(MECHA) | PHASE.eq(SUPER), body)]),
        on('ball', [when(live & touch(20, 20), damage())]),
        on('orb', [when(live & touch(8, 8), [
            when(get('timer') > 0, [
                when(V.invulnerable_ticks.eq(0), [
                    put('active', 0), put('visible', 0), broadcast('sfx_balloon'),
                    when(~c['attacking'](), damage()),
                ]),
            ], else_=damage()),
        ])]),
        on('charged', [when(live & touch(18, 20), damage())]),
    ]
