# zones/flying-battery/bosses/encounters.py
# schedule gapsule's arms, the laser barriers, the moving hull and the swinging robot

from engine.core.animate import cx, cy, flicker
from engine.core.blocks import L, V, abs_, add, broadcast, call, cos, floor, procedure, repeat, sin, when
from engine.game import shift_frame
from engine.objects.end_sign import SIGN_WAIT, song_fade
from engine.objects.kinds import layer_position, replace_chunk, replace_collision
from engine.objects.rows import any_, damage, get, hit_request, put, touch
from engine.objects.runtime import over_top, shift_birds
from engine.player import sidekick
from engine.player.characters import characters_live, source_radius
from engine.player.physics import boss_hit
from zones.flying_battery.transition import DECK_TOP

PHASE, TIME, STEP, WAIT = V.fbz_phase, V.fbz_time, V.fbz_step, V.fbz_wait
HP, LOCK = V.obj_boss_hp, V.s3k_boss_camera_lock
LEFT_BOUND, BOTTOM = V.s3k_cam_min_x, V.s3k_cam_min_y
MINI_X, MINI_Y = 0x2F00, -0x5E0
LASER_X, LASER_Y = 0x2B40, -0x60C
POST = 176
PIVOT_X, CLAMP_Y = cx(0x32B8 - 0x45C), -0x690
HULL_X, HULL_Y = V.fbz_hull_x, V.fbz_hull_y
BODY_X, BODY_Y, ANGLE, SPIN = V.fbz_body_x, V.fbz_body_y, V.fbz_angle, V.fbz_spin
BURN, EMBER = V.fbz_burn, V.fbz_ember
SIDE = get('range')
POSITIONS = {
    'deck': lambda c: layer_position(c, HULL_X, HULL_Y),
    'pillar': lambda c: layer_position(c, HULL_X, HULL_Y + V.fbz_lift),
}
# one shot: the charge stops tracking, the beam leaves, the hull shakes & the next charge starts
AIMED, FIRED, STRUCK, RELOAD = 207, 271, 303, 336
# the end boss's entrance: it drops in, lands on the deck & swings below it
DROP_IN, LANDED, SWUNG = 121, 160, 256
# after its last swing the wreck burns, the music fades & the capsule arrives
WRECKED, CAPSULE = 65, 313


def tail(c):
    def piece(kind, number, x, y, frame=0, width=8, top=8):  # noqa: PLR0913
        return {'kind': kind, 'source': -8, 'range': number, 'x': x, 'y': y, 'frame': frame,
                'active': 1, 'visible': 0, 'width': width, 'top': top, 'flip': 1, 'flip_y': 1}

    return [
        # split the original 0x4c0 half-width deck so either edge is in range for the 800px contact pass
        *[piece('deck', side, 0x31C0 + side * 0x260, DECK_TOP - 17, width=0x260, top=17) for side in (-1, 1)],
        *[piece('pillar', i, 0x2DE0, -0x580 + i * 128, width=32, top=128) for i in (-1, 1)],
        piece('swing', 0, PIVOT_X, -0x620),
        *[piece('swing-link', i, PIVOT_X, -0x620, 2) for i in range(1, 5)],
        piece('burner', 0, PIVOT_X, -0x620),
        piece('capsule', 0, 0x307C, -0x660, width=32, top=24),
    ]


def _switch(value, cases):
    # only one case may run per tick, even when it moves value on
    chain = []
    for key, body in reversed(cases.items()):
        chain = [when(value.eq(key), body, else_=chain) if chain else when(value.eq(key), body)]
    return chain


def boss_top(c, top):
    # Obj_FBZEndBossEventControl lowers the top bound 4 px for Tails alone, carried across the $5d0 rebase
    return cy(top) - 4 * V.s3k_character.eq(2) if characters_live(c['view']) else cy(top)


def _arena(left, top_y, right):
    return [
        LOCK.set(1), LEFT_BOUND.set(cx(left)), V.s3k_cam_max_x.set(cx(right)),
        BOTTOM.set(top_y), V.s3k_cam_max_y.set(top_y),
    ]


def _raise_bottom(top):
    # Do_ResizeEvents pulls the bottom bound to the camera, then up 2 px a tick
    return when(BOTTOM < cy(top), [
        when((V.camera_native_y < cy(top)) & (V.camera_native_y > BOTTOM), [BOTTOM.set(V.camera_native_y)]),
        BOTTOM.change(2), when(BOTTOM > cy(top), [BOTTOM.set(cy(top))]),
    ])


def _follow():
    return when(V.camera_native_x > LEFT_BOUND, [LEFT_BOUND.set(V.camera_native_x)])


def _fight(phase, hp, track, frames):
    return [
        PHASE.set(phase), TIME.set(0), HP.set(hp), V.obj_boss_started.set(1), V.obj_boss_defeated.set(0),
        V.s3k_music_override.set(track), *song_fade(V.fbz_song.set, frames),
    ]


def _level_song():
    return [V.s3k_music_override.set('fade'), *song_fade(V.fbz_song.set, 120)]


def _defeated():
    return [TIME.set(0), V.score.change(1000), V.obj_boss_defeated.set(1)]


def _blast(ticks, x, y):
    return [V.fbz_blast.set(ticks), V.fbz_blast_x.set(x), V.fbz_blast_y.set(y)]


def _blast2(ticks, x, y):
    return [V.fbz_blast2.set(ticks), V.fbz_blast2_x.set(x), V.fbz_blast2_y.set(y)]


def _blast_step(clock, x, y):
    # Obj_BossExpControl1 draws one Random_Number per explosion: low word for x, pre-step high word for y
    # * Obj_CreateBossExplosion drops its first the tick it is made, so a blast set after fbz_effects calls this itself
    slot = V.obj_projectile_slot
    return when(clock > 0, [clock.change(-1), when((clock % 3).eq(0), [
        V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        when(slot > 0, [
            V.fbz_out.set(floor(V.s3k_rng_seed / 65536)),
            when((V.s3k_rng_seed % 65536).eq(0), [V.fbz_out.set(0x2A6D)]),
            call('s3k_random_number'),
            put('x', x + V.s3k_rng_word % 64 - 32, slot),
            put('y', y - V.fbz_out % 64 + 32, slot),
            broadcast('sfx_explode'),
        ]),
    ])])


def _effects(c):
    # Obj_BossExpControl1 drops an explosion every third tick within 32 px. the fades outlive the fight's own clock
    return [
        when(V.fbz_song > 0, [V.fbz_song.change(-1), when(V.fbz_song.eq(0), [
            when(V.s3k_music_override.eq('fade'), [V.s3k_music_override.set(''), broadcast('music_start')],
                 else_=[broadcast('boss_music_start')]),
        ])]),
        when(V.s3k_act.eq(1) & V.s3k_transition_state.eq(1) & V.s3k_transition_ticks.eq(SIGN_WAIT), [
            V.obj_boss_started.set(0),
        ]) if c['has'](1) else [],
        call('fbz_blast_step'), call('fbz_blast2_step') if c['has'](2) else [],
    ]


# gapsule's arms: slots 1-6 hold the left mount & its five links, 7-12 the right arm
SLOT = V.fbz_slot
LINK = (SLOT - 1) % 6
MOUNT = SLOT - LINK
ARM_SIDE = 1 - 2 * (SLOT < 7)
MOUNTED, HOMED = 1, 7
ARM_FIELDS = ('step', 'wait', 'angle', 'speed', 'held', 'x', 'y')


def _arm(name, at=SLOT):
    return L['fbz_arm_' + name][at]


def _set_arm(name, value, at=SLOT):
    return L['fbz_arm_' + name].replace(at, value)


def _count(then):
    return [_set_arm('wait', _arm('wait') - 1), when(_arm('wait') < 1, then)]


def _place_link():
    # MoveSprite_CircularSimple hangs a link 16 px from its parent & the weight 32
    reach = 16 + 16 * LINK.eq(5)
    turn = _arm('angle') * 1.40625
    return [
        _set_arm('x', _arm('x', SLOT - 1) - ARM_SIDE * reach * sin(turn)),
        _set_arm('y', _arm('y', SLOT - 1) - reach * cos(turn)),
    ]


def _unfold():
    # the right mount counts down from $3f before it slides out
    age = TIME - 1 - 63 * (SLOT > 6)
    slide, out = V.fbz_slide, V.fbz_out
    return [
        slide.set(age), when(slide < 0, [slide.set(0)]), when(slide > 32, [slide.set(32)]),
        out.set(age - 32), when(out < 0, [out.set(0)]), when(out > 16, [out.set(16)]),
        _set_arm('x', MINI_X + ARM_SIDE * (1.25 * slide + 0.75 * LINK * out)),
        _set_arm('y', MINI_Y + 0.8125 * slide + 0.75 * LINK * out),
        when(age.eq(64), [when(LINK.eq(0), _ready(), else_=_settle())]),
    ]


def _ready():
    return [_set_arm('step', MOUNTED), _set_arm('wait', 121), _set_arm('speed', 2), _set_arm('held', 0)]


def _settle():
    return [
        _set_arm('step', 0), _set_arm('wait', 4 * LINK + 1), _set_arm('angle', 160), _set_arm('speed', 2),
        _set_arm('held', 0),
    ]


def _choose():
    # loc_6F2A8 sends an arm at the pressed button, else the arm on player one's side unless his jump flag is set
    his_side = add(0, V.player_x < MINI_X).eq(add(0, SLOT < 7))
    return [
        _set_arm('wait', 241),
        when((V.fbz_pressed | V.fbz_hold) > 0, [
            when(V.fbz_claim.eq(0), [V.fbz_claim.set(1), _set_arm('step', 2)]),
        ], else_=[when(V.fbz_lunge.eq(0) & V.s3k_jumping.eq(0) & his_side, [V.fbz_lunge.set(1), _set_arm('step', 5)])]),
    ]


def _mount():
    held = _arm('held').eq(1)
    return _switch(_arm('step'), {
        MOUNTED: _count(_choose()),
        2: [when(held, [_set_arm('step', 3), _set_arm('wait', 97)])],
        3: _count([_set_arm('step', 4), _set_arm('held', 0), V.fbz_hold.set(0)]),
        5: [when(held, [_set_arm('held', 0), _set_arm('step', 6), _set_arm('wait', 17)])],
        6: _count([_set_arm('step', 4), _set_arm('held', 1)]),
        HOMED: [*_ready(), V.fbz_claim.set(0), V.fbz_lunge.set(0)],
    })


def _turn(change, limit, then):
    # turn a link toward its limit. the weight's arrival releases the whole arm
    past = _arm('angle') > limit - 1 if change > 0 else _arm('angle') < limit + 1
    return [_set_arm('angle', _arm('angle') + change), when(past, [_set_arm('angle', limit), *then]), *_place_link()]


def _curl():
    # the chain folds over the shell from its root, each link two units faster than the last
    right = SLOT > 6
    limit = (160 - 24 * (LINK > 1) - (40 - 16 * right) * (LINK > 2) - (24 + 16 * right) * (LINK > 3)
             - (16 + 4 * right) * (LINK > 4))
    return [
        _set_arm('speed', _arm('speed', SLOT - 1)), _set_arm('angle', _arm('angle') - _arm('speed')),
        when(_arm('angle') < limit + 1, [
            _set_arm('angle', limit), _set_arm('step', 6), _set_arm('speed', _arm('speed') + 2),
            when(LINK.eq(5), [V.fbz_hold.set(1), V.fbz_struck.set(1)]),
        ]), *_place_link(),
    ]


def _swing_link():
    angle, speed = _arm('angle'), _arm('speed')
    return [
        when(((speed > 0) & (angle > 175)) | ((speed < 0) & (angle < 129)), [_set_arm('speed', 0 - speed)]),
        _set_arm('angle', angle + speed), *_place_link(),
        when(_arm('step', MOUNT).eq(2), [_set_arm('step', 2)]),
        when(_arm('step', MOUNT).eq(5), [
            _set_arm('step', 8), when(LINK.eq(5), [V.fbz_aim.set(V.player_x), V.fbz_aim_y.set(V.player_y)]),
        ]),
    ]


def _reach():
    # sub_6F93A divides the integer arm magnitude by 5 before multiplying by link index
    def spread(axis):
        if axis == 'x':
            root, tip = floor(_arm('x', MOUNT)), floor(_arm('x', MOUNT + 5))
        else:
            root, tip = 0 - floor(0 - _arm('y', MOUNT)), 0 - floor(0 - _arm('y', MOUNT + 5))
        return [
            V.fbz_out.set(tip - root),
            _set_arm(axis, root + (1 - 2 * (V.fbz_out < 0)) * floor(abs_(V.fbz_out) / 5) * LINK),
        ]

    return when(LINK.eq(5), [
        _set_arm('x', _arm('x') + V.fbz_reach_x), _set_arm('y', _arm('y') + V.fbz_reach_y),
    ], else_=[*spread('x'), *spread('y')])


def _link():
    follow, weight = _arm('held', SLOT - 1).eq(1), LINK.eq(5)
    release = when(weight, [_set_arm('held', 1, MOUNT)])
    aim = [V.fbz_reach_x.set((V.fbz_aim - _arm('x')) / 32), V.fbz_reach_y.set((V.fbz_aim_y - _arm('y')) / 32)]
    back = [V.fbz_reach_x.set(0 - V.fbz_reach_x), V.fbz_reach_y.set(0 - V.fbz_reach_y)]
    swing = _switch(_arm('step'), {
        0: [*_count([_set_arm('step', 1)]), *_place_link()],
        1: _swing_link(),
        2: _turn(2, 192, [_set_arm('step', 3), release]),
        3: [_place_link(), when(follow, [_set_arm('step', 4), _set_arm('held', 1), _set_arm('wait', 16)])],
        4: _count([_set_arm('step', 5)]),
        5: _curl(),
        6: [when(~follow, [_set_arm('step', 7), _set_arm('held', 0)])],
        7: [when(_arm('step', MOUNT).eq(MOUNTED), _settle(), else_=_turn(2, 160, [
            when(weight, [_set_arm('step', HOMED, MOUNT)]),
        ]))],
    })
    lunge = _switch(_arm('step'), {
        8: _turn(-2, 128, [_set_arm('step', 9), release]),
        9: [_place_link(), when(follow, [
            _set_arm('step', 10), _set_arm('held', 1), _set_arm('wait', 32), when(weight, aim),
        ])],
        10: [_reach(), *_count([_set_arm('step', 11), when(weight, [broadcast('sfx_mecha_land')])])],
        11: [_set_arm('step', 12), _set_arm('wait', 32), when(weight, back)],
        12: [_reach(), *_count([_set_arm('step', 7)])],
    })
    # single dispatch (loc_6F3DE): split swing/curl (0..7) & lunge (8..12) to keep json nesting under cap
    return [when(_arm('step') < 8, swing, else_=lunge)]


def _arms():
    unfolding = TIME < 66 + 63 * (SLOT > 6)
    return [SLOT.set(1), repeat(12, [
        when(unfolding, _unfold(), else_=[
            when(LINK.eq(0), [call('fbz_arm_mount')], else_=[call('fbz_arm_link')]),
        ]),
        SLOT.change(1),
    ])]


def _mini():
    # Check_CameraInRange starts the approach. the left bound then follows the camera until the shell is centred
    y = V.camera_native_y
    near = (V.camera_native_x > cx(0x2D20) - 1) & (y > cy(0x600) - 1) & (y < cy(0x240) + 1)
    return [
        when(PHASE.eq(0) & LOCK.eq(0), [
            when(STEP.eq(0) & near, [STEP.set(1)]),
            when(STEP.eq(1), [
                _follow(), _raise_bottom(0x540),
                when(~(BOTTOM < cy(0x540)), [
                    V.s3k_cam_max_y.set(cy(0x540)),
                    when(V.camera_native_x > cx(0x2E20) - 1, _arena(0x2E20, cy(0x540), 0x2EA0)),
                ]),
            ]),
        ]),
        when(PHASE.eq(1), [
            # the shell runs ahead of its arms, so sub_6F994 answers the strike sub_6F85A set last tick
            # the arms still move once more on the tick it falls
            TIME.change(1), when(V.fbz_struck, [
                V.fbz_struck.set(0), HP.change(-1), when(HP > 0, [broadcast('sfx_boss_hit')]),
            ]),
            call('fbz_arms'),
            when(HP < 1, [
                PHASE.set(2), V.fbz_song.set(0), *_defeated(), *_blast(91, MINI_X, MINI_Y), call('fbz_blast_step'),
            ]),
        ], else_=[when(PHASE.eq(2), [
            # BossDefeated leaves $3f in the shell's timer before the sign & the opened capsule arrive
            TIME.change(1), when(TIME.eq(64), [V.fbz_song.set(0), V.s3k_music_override.set(''), call('s3k_act_clear')]),
        ])]),
        when(PHASE.eq(0) & LOCK & V.fbz_pressed, _fight(1, 6, 'miniboss', 120)),
    ]


def _laser(c):
    y = V.camera_native_y
    near = (V.camera_native_x > cx(0x2900) - 1) & (y > cy(0x660) - 1) & (y < cy(0x560) + 1)
    return [
        # the beam outlives its shot, & the hull goes on shaking after the last one
        when((BURN > 0) & (PHASE < 3), [
            BURN.change(1),
            when(BURN.eq(STRUCK - FIRED + 1), [
                V.fbz_shake.set(1), *_blast(91, V.fbz_aim, LASER_Y - 164), call('fbz_blast_step'),
            ]),
            when(BURN > 97, [BURN.set(0), when(HP > 0, [V.fbz_shake.set(0)])]),
        ]),
        *_switch(PHASE, {
            0: [
                when(V.fbz_laser_done.eq(0), [
                    when(near, [
                        LEFT_BOUND.set(cx(0x2900)), *_fight(1, 7, 'miniboss', 90), STEP.set(0), V.fbz_aim.set(LASER_X),
                    ]),
                ], else_=[
                    # the gun's remains hold the way back shut until SetUp_FBZ2BossEvent brings in the hull
                    _follow(), when(V.camera_native_x > cx(0x2B30) - 1, [
                        PHASE.set(3), V.s3k_cam_max_x.set(cx(0x32B8)), V.s3k_cam_max_y.set(boss_top(c, 0x3C)),
                    ]),
                ]),
            ],
            1: [_raise_bottom(0x5E0), when(STEP.eq(0), [
                # Find_OtherObject measures from his whole x
                when(abs_(floor(V.player_x) - LASER_X) < 24, [STEP.set(1), TIME.set(0)]),
            ], else_=[
                TIME.change(1),
                # 56 ticks down & 64 more before the first charge
                when(STEP.eq(1), [when(TIME.eq(120), [STEP.set(2), TIME.set(0), _track()])], else_=_shot()),
            ])],
            2: [
                TIME.change(1),
                when(TIME.eq(96), _level_song()),
                when(TIME.eq(192), [PHASE.set(0), TIME.set(0), V.fbz_laser_done.set(1), V.obj_boss_started.set(0)]),
            ],
        }),
    ]


def _track():
    # Find_OtherObject + sub_6FE54 steer left on horizontal ties
    return V.fbz_side.set(2 * (floor(V.player_x) > V.fbz_aim) - 1)


def _shot():
    left, right = LASER_X - POST + V.fbz_gap + 32, LASER_X + POST - 32
    return [
        when(~(TIME > AIMED), [
            when((V.fbz_clock % 32).eq(0), [_track()]),
            when(V.fbz_aim < left, [V.fbz_side.set(1)], else_=[when(~(V.fbz_aim < right), [V.fbz_side.set(-1)])]),
            V.fbz_aim.change(V.fbz_side),
        ]),
        # loc_6FEC6 reads the left posts before they take their next step in
        when((TIME < 33) & (HP < 7), [V.fbz_gap.change(1)]),
        when(TIME.eq(115) | TIME.eq(120), [broadcast('sfx_charging')]),
        when(TIME.eq(FIRED), [BURN.set(1), broadcast('sfx_boss_laser')]),
        when(TIME.eq(RELOAD), [
            HP.change(-1), TIME.set(0), _track(),
            when(HP < 1, [PHASE.set(2), *_blast2(91, LASER_X + 204, -0x66C), call('fbz_blast2_step')]),
        ]),
    ]


def _rebase(c):
    # keep the deck in the same frame as its riders before standing_carry measures the next displacement
    parts = tail(c)
    first = V.obj_row_start + V.obj_row_count - len(parts)
    return [
        shift_frame(-0x45C, -0x5D0), shift_birds(-0x45C, -0x5D0),
        [put(axis, row[axis], first + i) for i, row in enumerate(parts) if row['kind'] in POSITIONS
         for axis in ('x', 'y')],
        HULL_X.set(0), HULL_Y.set(0), V.fbz_lift.set(0), call('fbz_open_shaft'),
    ]


def _pillar(c):
    # open the gap under the lower half for either rider. keep it open until both clear the lip
    lift = V.fbz_lift
    x, y = 0x2DE0 + HULL_X, -0x580 + HULL_Y

    def below(px, py):
        return ~(px < x - 512) & (px < x + 40 * (lift > 0)) & (py > y - 256) & ~(py > y - 128)

    occupied = below(V.player_x, V.player_y)
    if characters_live(c['view']):
        occupied = occupied | (sidekick.passing() & below(V.s3k_p2_player_x, V.s3k_p2_player_y))
    return when(occupied, [when(lift < 64, [lift.change(8)])], else_=[
        when(lift > 0, [lift.change(-8), when(lift.eq(0), [broadcast('sfx_spike_balls')])]),
    ])


def _hull(c):
    # FBZ2BGE_BossEvent erases the shaft once the climb meets the stationary arena
    risen = ~(HULL_Y < 0x5D0)
    top = boss_top(c, 0x3C)
    return [
        when(PHASE.eq(3) | PHASE.eq(4), [_pillar(c)]),
        when(PHASE.eq(3) & (V.player_x > 0x2E7F), [PHASE.set(4), WAIT.set(0)]),
        when(PHASE.eq(4), [
            when(HULL_Y < 0x5D0, [HULL_Y.change(0xA000 / 65536), HULL_X.change(0x7800 / 65536)]),
            when(V.player_y > -0x280, [LEFT_BOUND.set(V.camera_native_x)]),
            when(risen, [
                HULL_X.set(0x45C), HULL_Y.set(0x5D0),
                # lock the view at the top. riders here stand 8 px lower than the original's, so it rests at $44
                when(V.camera_native_y > cy(0x44) - 1, [BOTTOM.set(top)]),
                when((V.camera_native_x > cx(0x32B8) - 1) & BOTTOM.eq(top), [
                    # FBZ2SE_BossEventRefresh redraws the deck for eight ticks before the boss loads
                    WAIT.change(1), when(WAIT > 8, [
                        *_rebase(c), V.fbz_shake.set(0),
                        *_arena(0x2E5C, boss_top(c, 0x60C), 0x2E5C), *_fight(5, 8, 'end-boss', 90),
                    ]),
                ]),
            ]),
        ]),
    ]


def shaft(opened):
    index = V.fbz_copy_at
    slot = floor(index / 20) * 126 + index % 20 + 11 * 126 + 93
    return [index.set(0), repeat(80, [
        replace_chunk(2, slot, 0 if opened else L.fbz_shaft[index + 1]), index.change(1),
    ]), V.fbz_revision.change(1)]


def _sweep(reach):
    # MoveSprite_AngleYLookup reads its table one entry late in every other quarter
    return reach * cos((ANGLE + (ANGLE % 128 < 64)) * 1.40625)


def _hang():
    return BODY_Y.set(CLAMP_Y - _sweep(72))


def _whirl(speed):
    # sub_70C72 rings the balls as the arms pass the top & bottom of the turn
    return [when((ANGLE % 128).eq(0), [broadcast('sfx_spike_balls')]), ANGLE.change(speed), _hang()]


def _march():
    return [STEP.set(9), WAIT.set(64), V.fbz_pace.set(0), V.fbz_scorch.set(0)]


def _enter():
    fallen = TIME - DROP_IN
    return [
        when(TIME.eq(DROP_IN), [
            ANGLE.set(128), BODY_X.set(PIVOT_X), V.fbz_side.set(1),
            V.fbz_left.set(PIVOT_X - 48), V.fbz_right.set(PIVOT_X + 48),
            # loc_7065C starts $60 above the view, whose centre is $70 below its top
            BODY_Y.set(V.camera_native_y + 0x70 + 0x60),
        ]),
        when((TIME > DROP_IN) & (TIME < LANDED + 1), [
            BODY_Y.change(-0x38 / 256 * (fallen - 1)),
            # tails alone has the view 4 px lower, so it lands a tick sooner. every later mark counts from the landing
            when(~(BODY_Y > CLAMP_Y + 72), [TIME.set(LANDED), _hang()]),
        ]),
        when(TIME > LANDED, _whirl(4)),
        when(TIME.eq(SWUNG), _march()),
    ]


def _nearest(c, body):
    # Find_SonicTails hands body the closer rider's distance, side (tie -> left) & footing
    near, side, stood = V.fbz_near, V.fbz_near_side, V.fbz_near_stood
    px = floor(V.player_x)
    found = [near.set(abs_(px - BODY_X)), side.set(2 * (px > BODY_X) - 1), stood.set(V.grounded)]
    if characters_live(c['view']):
        x = floor(V.s3k_p2_player_x)
        found.append(when(sidekick.passing() & (abs_(x - BODY_X) < near), [
            near.set(abs_(x - BODY_X)), side.set(2 * (x > BODY_X) - 1), stood.set(V.s3k_p2_grounded),
        ]))
    return [*found, *body(near, side, stood)]


def _walk(knuckles):
    # loc_7071A holds the step's clock while the burner is lit, so a rider overhead always meets the whole flame
    frozen = (BURN > 1) & (BURN < 98) & ~knuckles

    def body(near, side, stood):
        return [when(~frozen, [
            when(~knuckles & V.fbz_scorch.eq(0) & (near < 24) & stood, [V.fbz_scorch.set(1), *_light()]),
            WAIT.change(-1), when(WAIT < 1, [
                WAIT.set(32), V.fbz_scorch.set(0), STEP.change(-1),
                when(STEP < 0, [SPIN.set(512 - 256 * knuckles)], else_=[V.fbz_pace.set(0), V.fbz_side.set(side)]),
            ]),
        ])]
    return body


def _light():
    return [when(BURN > 0, [EMBER.set(BURN)]), BURN.set(1)]


def _pace():
    # the leading clamp steps 8 px at once & the other 7 ticks later, then the body hangs between them
    pace, side = V.fbz_pace, V.fbz_side
    lead, follow = (pace > 2) & (pace < 11), (pace > 9) & (pace < 18)
    return [when(pace < 18, [
        pace.change(1),
        V.fbz_right.change(side * (lead * (side > 0) + follow * (side < 0))),
        V.fbz_left.change(side * (lead * (side < 0) + follow * (side > 0))),
    ])]


def _burner():
    # an earlier burn's last flames can still be rising when the next one lights
    lit = ((BURN > 2) & (BURN < 108)) | ((EMBER > 2) & (EMBER < 108))
    return [
        *[when(clock > 0, [clock.change(1), when(clock > 112, [clock.set(0)])]) for clock in (BURN, EMBER)],
        when(lit & (V.fbz_clock % 16).eq(0), [broadcast('sfx_flamethrower_quiet')]),
    ]


def _swing(c):
    # Knuckles gets the shorter rotation window from loc_7078A & a burner that never rests
    knuckles = V.s3k_character.eq(3) if characters_live(c['view']) else add(0, 0).eq(1)
    return [
        when(hanging(), _burner()),
        when(PHASE.eq(5), [
            TIME.change(1),
            when(TIME > SWUNG, [
                when(SPIN > 0, [
                    *_whirl(2), SPIN.change(-1), when(SPIN.eq(0), _march()),
                ], else_=[BODY_X.set(floor((V.fbz_left + V.fbz_right) / 2)), *_nearest(c, _walk(knuckles))]),
                when(knuckles & (BURN.eq(0) | (BURN > 97)), _light()),
            ], else_=_enter()),
            when(TIME > SWUNG - 1, _pace()),
        ]),
        when(PHASE.eq(6), [
            # the wreck finishes its turn before the timer starts
            when(TIME < 0, [TIME.set(0)], else_=[when((ANGLE % 256).eq(0), [TIME.change(1)], else_=[
                ANGLE.change(2), _hang(), V.fbz_blast_y.set(BODY_Y),
            ])]),
            when(TIME.eq(WRECKED), [*_level_song(), V.fbz_blast.set(0), BURN.set(0), EMBER.set(0)]),
            when(TIME.eq(CAPSULE), [
                PHASE.set(7), STEP.set(0), LOCK.set(0), V.obj_boss_started.set(0), V.s3k_inc_end_x.set(cx(0x2FDC)),
            ]),
        ]),
        when(PHASE.eq(7), [
            _follow(),
            when(STEP.eq(1), [WAIT.change(-1), when((WAIT < 1) & V.grounded, [STEP.set(2), call('s3k_act_clear')])]),
        ]),
    ]


def procedures(c):
    result = [
        procedure('fbz_effects', _effects(c), label='run the fades and explosions'),
        procedure('fbz_blast_step', _blast_step(V.fbz_blast, V.fbz_blast_x, V.fbz_blast_y),
                  label='drop the next explosion'),
    ]
    if c['has'](1):
        result += [
            procedure('fbz_arm_mount', _mount(), label='pick the arm\'s next attack'),
            procedure('fbz_arm_link', _link(), label='move one link of the chain'),
            procedure('fbz_arms', _arms(), label='unfold and swing both arms'),
            procedure('fbz_miniboss', _mini(), label='aim and drop the fists',
                      comment='Only a fist aimed at the button costs Gapsule a hit. A miss resets the arm.'),
        ]
    if c['has'](2):
        result += [
            procedure('fbz_blast2_step', _blast_step(V.fbz_blast2, V.fbz_blast2_x, V.fbz_blast2_y),
                      label='drop the next console explosion'),
            procedure('fbz_open_shaft', shaft(True), label='clear the climb shaft'),
            procedure('fbz_laser', _laser(c), label='track the player and fire the laser'),
            procedure('fbz_rise', _hull(c), label='raise the hull',
                      comment='The lower deck drifts right and up until the two maps line up. Shift both players together.'),
            procedure('fbz_swing', _swing(c), label='walk, swing and fire the burner'),
        ]
    return result


def _place(x, y, shown):
    # an idle boss has no place yet, & a row sent far away would stop ticking
    return [put('visible', shown * 1), when(get('visible').eq(1), [put('x', x), put('y', y)])]


def hanging():
    # the wreck shows until the music fades
    return (PHASE.eq(5) & (TIME > DROP_IN - 1)) | (PHASE.eq(6) & (TIME < WRECKED))


def ball_y():
    # the clamps ride the falling body until it lands
    drop = (PHASE.eq(5) & (TIME < LANDED)) * (BODY_Y + 0x648)
    return CLAMP_Y + drop - _sweep(32)


def _hanger():
    # rows 1 & 2 are the clamps on the deck, 3 & 4 the ball on each
    clamp = SIDE < 3
    return [
        put('frame', 2 - clamp),
        *_place(V.fbz_left + (V.fbz_right - V.fbz_left) * (SIDE % 2).eq(0),
                ball_y() + clamp * _sweep(32), hanging()),
    ]


def position(c):
    # tail rows must follow the moving plane before nearby admission, even a screen away
    on = c['onKind']
    climb = PHASE.eq(3) | PHASE.eq(4)
    return [
        on('deck', replace_collision(c, PHASE > 2, 0x260, 17, solid=False)),
        on('pillar', [put('visible', climb * 1), *replace_collision(c, climb, 32, 128)]),
        on('swing', _place(BODY_X, BODY_Y, hanging())),
        on('swing-link', _hanger()),
        # world.py draws the flames. this row only burns
        on('burner', [when(hanging(), [put('x', BODY_X), put('y', BODY_Y + 40)])]),
        on('capsule', [
            put('visible', PHASE.eq(7) * 1), put('frame', (PHASE.eq(7) & (STEP > 0)) * 1),
            *replace_collision(c, PHASE.eq(7), 32, 24, solid=True),
        ]),
    ]


def _release(count, spacing, dy):
    # capsule animals carry no score, unlike a badnik's
    return [V.fbz_out.set(0), repeat(count, [
        call('s3k_animal_spawn'),
        when(V.s3k_animal_a > 0, [
            put('x', get('x') + (V.fbz_out - (count - 1) / 2) * spacing, V.s3k_animal_a),
            put('y', get('y') + dy, V.s3k_animal_a),
        ]),
        when(V.s3k_animal_s > 0, [put('active', 0, V.s3k_animal_s)]), V.fbz_out.change(1),
    ])]


def _eyes(c):
    # Find_SonicTails8Way compares raw |dx| < $8000 when |dx| > |dy|, forcing straight left/right
    x, y = V.fbz_look_x, V.fbz_look_y
    ox, oy = floor(get('x')), 0 - floor(0 - get('y'))
    look = [x.set(floor(V.player_x) - ox), y.set(0 - floor(0 - V.player_y) - oy)]
    if characters_live(c['view']):
        px = floor(V.s3k_p2_player_x)
        look.append(when(sidekick.passing() & (abs_(px - ox) < abs_(x)), [
            x.set(px - ox), y.set(0 - floor(0 - V.s3k_p2_player_y) - oy),
        ]))
    return [
        *look,
        when(abs_(x) > abs_(y), [put('frame', 11 + 4 * (x < 0))], else_=[
            when(abs_(y) > 2 * abs_(x), [put('frame', 9 + 4 * (y < 0))], else_=[
                when(x > 0, [put('frame', 10 + 2 * (y < 0))], else_=[put('frame', 16 - 2 * (y < 0))]),
            ]),
        ]),
    ]


def _shell(c, shown):
    # the first two plates part for 33 ticks & the third drops for 65 before the eyes open
    age = TIME * PHASE.eq(1) + 65 * PHASE.eq(2)
    slide = age - (age - 33) * (age > 33)
    fall = age - (age - 65) * (age > 65)
    # the source draws the mounts under the shell. here they stay hidden until they clear its middle
    out = (PHASE > 0) & (TIME * PHASE.eq(1) + 128 * PHASE.eq(2) > 17 + 63 * (SIDE > 0))
    mount = 4 + 3 * SIDE
    return [
        put('visible', shown * 1),
        when(get('home_frame').eq(5), [
            *_place(L.fbz_arm_x[mount], L.fbz_arm_y[mount], shown & out), put('flip', 0 - SIDE),
        ], else_=[
            when(SIDE < 3, [put('x', get('home_x') + (SIDE * 2 - 3) * slide / 4)]),
            when(SIDE.eq(3), [put('y', get('home_y') - fall / 4)]),
            when(SIDE.eq(4), [when(age > 65, _eyes(c), else_=[put('frame', 8)])]),
        ]),
    ]


def _chain(shown):
    # row side * n carries link n - 1 & the weight link 5
    side = 1 - 2 * (SIDE < 0)
    slot = 4 + 3 * side + abs_(SIDE) - 1 + 5 * get('home_frame').eq(7)
    # neither chain exists before its mount leaves the shell
    grown = (PHASE.eq(1) & (TIME > 64 * (SIDE > 0))) | PHASE.eq(2)
    return [*_place(L.fbz_arm_x[slot], L.fbz_arm_y[slot], shown & grown), put('flip', 0 - side)]


def _capsule_button(c):
    # the wreck's button sinks 8 px, then this row stands in for the opened capsule
    opened = PHASE.eq(2) & (TIME > 63)
    pressed = (V.fbz_pressed | V.fbz_hold) > 0
    return [
        when(opened, [put('frame', 1), put('y', MINI_Y)], else_=[
            put('frame', 5), put('y', get('home_y') - 4 * pressed * (PHASE < 2) - 8 * PHASE.eq(2)),
        ]),
        V.fbz_pressed.set(0), *replace_collision(c, ~opened, 16, 8),
    ]


def _beam(c):
    # the strip charges under the gun, then a full-height beam opens & closes while the next shot starts independently
    fired = (BURN > 0) & (BURN < 66) & (PHASE < 3)
    steady = V.opt_flash.eq(1)
    charging = PHASE.eq(1) & STEP.eq(2) & (TIME > 0) & (TIME < FIRED)
    when_slow = (TIME < 143) & L.fbz_strip[TIME].eq(1)
    when_fast = (TIME > 142) & flicker(c['view'], TIME).eq(1)
    return [
        put('y', LASER_Y - 8 - 60 * fired),
        when(fired, [
            put('x', V.fbz_aim),
            put('frame', 6 + (BURN > 2) + (BURN > 4) - (BURN > 64)),
            put('visible', (steady | flicker(c['view'], BURN).eq(1)) * 1),
        ], else_=[
            when(charging, [put('x', V.fbz_aim)]), put('frame', 5),
            # each pass of the strip is a tick shorter until it only flickers
            put('visible', (charging & (steady | when_fast | when_slow)) * 1),
        ]),
    ]


def motion(c):
    on = c['onKind']
    mini = (PHASE < 2) | (TIME < 64)
    armed = PHASE.eq(1) | PHASE.eq(2)
    closed = (PHASE.eq(1) & (STEP > 0)) | PHASE.eq(2)
    drop = TIME * STEP.eq(1) + 56 * ((STEP > 1) | PHASE.eq(2))
    lowered = drop - (drop - 56) * (drop > 56)
    door = (abs_(V.obj_player_dx) < 16) & (abs_(V.obj_player_dy) < 19)
    return [
        on('arm', _chain(mini)), on('weight', _chain(mini)),
        on('shell', _shell(c, mini)),
        on('gapsule', [
            put('visible', mini * 1), *replace_collision(c, 1, 24, 32),
            when(PHASE.eq(2) & (TIME > 63) & get('state').eq(0), [put('state', 1), *_release(5, 16, 4)]),
        ]),
        on('boss-button', _capsule_button(c)),
        on('laser', [put('visible', (armed | (PHASE.eq(0) & V.fbz_laser_done.eq(0))) * 1),
                     put('x', V.fbz_aim * armed + LASER_X * ~armed), put('y', -0x5F0 - lowered / 2)]),
        on('barrier', [
            put('x', LASER_X + SIDE * POST + V.fbz_gap * (SIDE < 0)), put('y', -0x650),
            put('visible', (closed & (V.opt_flash.eq(1) | flicker(c['view'], V.fbz_clock).eq(1))) * 1),
            *replace_collision(c, closed, 8, 96),
        ]),
        on('beam', _beam(c)),
        # loc_70C3C opens for any touch, so a runner breaks through as well as a roller
        on('exit-door', [when(PHASE.eq(8) & get('state').eq(0) & door, [
            put('state', 1), V.fbz_breached.set(1), V.player_x.change(-8), broadcast('sfx_floor_thump'),
        ])]),
    ]


def _damage_boss():
    return [HP.change(-1), put('cooldown', 32)]


def _defeat_boss():
    # the arms never turned if he fell before the first spin
    return [*_defeated(), TIME.set(-1), PHASE.set(6), *_blast(601, BODY_X, BODY_Y), broadcast('sfx_explode')]


def bird_targets(c):
    return {'swing': {
        'vulnerable': PHASE.eq(5) & get('visible').eq(1) & (HP > 0),
        'hit': [*_damage_boss(), when(HP.eq(0), _defeat_boss(), else_=[broadcast('sfx_boss_hit')])],
    }}


def lowest_flame(burn):
    # the eight flames leave the burner 3 ticks apart from tick 61, nearest first. five last 28 ticks & the tip's 25
    return floor((burn - 87) / 3 + (burn > 101)) * (burn > 89)


def highest_flame(burn):
    return floor((burn - 62) / 3) - (floor((burn - 62) / 3) - 7) * (burn > 85)


def flame_height(number):
    # five rise in a column, then a pair & the tip
    return 12 + 16 * number - (number > 5) * (4 * number - 8)


def _offset(radius):
    # Touch_Height measures from the source centre, keeping the feet fixed across stances
    centre = floor(V.collision_radius - V.player_y - radius)
    return floor(V.player_x) - floor(get('x')), floor(0 - get('y')) - centre


def _reached(radius, width, height, x=0, y=0):
    # both edges touch. (x, y) is a flame's place from the row
    dx, rise = _offset(radius)
    return ~(abs_(dx - x if x else dx) > width + 8) & ~(abs_(rise - y if y else rise) > radius + (height - 3))


def _flames(burn, radius):
    # sub_70D10 lists the tip first, then the two plumes (byte_70D52) & the centre. a spent flame stays listed a tick
    # * the first to reach him throws him from its own x, & his hurt ticks turn the later ones away
    def burns(first, last):
        return (burn > first - 1) & (burn < last + 1)

    # the column's five flames stand 16 px apart, so they touch as one box from the lowest lit to the highest
    dx, rise = _offset(radius)
    lowest = floor((burn - 88) / 3) * (burn > 90)
    highest = floor((burn - 62) / 3) - (floor((burn - 62) / 3) - 4) * (burn > 73)
    reach = radius + 5
    column = ~(abs_(dx) > 16) & ~(rise < 16 * lowest + 12 - reach) & ~(rise > 16 * highest + 12 + reach)
    return when(burn > 2, [
        when(burns(83, 108) & _reached(radius, 8, 8, 0, 104), damage()),
        when(burns(80, 105) & _reached(radius, 8, 8, 8, 92), damage(get('x') + 8)),
        when(burns(77, 102) & _reached(radius, 8, 8, -8, 92), damage(get('x') - 8)),
        when((burns(62, 102) & column) | (burns(3, 67) & _reached(radius, 8, 8, 0, 16)), damage()),
    ])


def contact(c):
    on = c['onKind']
    radius = source_radius(c['chars'])
    live = get('visible').eq(1)
    main = V.s3k_p2_pass.eq(0) if characters_live(c['view']) else V.mode.eq('play')
    hit = boss_hit(hit=_damage_boss(), defeat=_defeat_boss())
    deflect = boss_hit(hit=[put('cooldown', 32)], defeated=HP < 0, defeat=[])
    # loc_70220 arms $AC on even ticks 6..64, even under reduced flash. the players run first & meet it a tick later
    fired = (BURN > 6) & (BURN < 66) & (BURN % 2).eq(1) & (PHASE < 3)
    return [
        on('weight', [when(live & PHASE.eq(1) & touch(16, 16), damage())]),
        on('boss-button', [when(main & (PHASE < 2) & V.grounded & V.obj_standing.eq(V.obj_i), [V.fbz_pressed.set(1)])]),
        on('beam', [when(fired & _reached(radius, 24, 64), damage())]),
        # the gun shrugs off every hit
        on('laser', [when(PHASE.eq(1) & get('cooldown').eq(0) & touch(24, 4), [
            when(c['attacking'](), deflect, else_=damage()),
        ])]),
        on('burner', [when(~V.obj_shield.eq(5) & hanging(), [_flames(BURN, radius), _flames(EMBER, radius)])]),
        on('swing-link', [when(live & get('frame').eq(1) & touch(12, 24), damage())]),
        on('swing', [when(live & PHASE.eq(5) & (HP > 0) & get('cooldown').eq(0) & (touch(32, 32) | hit_request()), [
            when(c['attacking'](), hit, else_=damage()),
        ])]),
        on('capsule', [when(PHASE.eq(7) & STEP.eq(0) & V.grounded & V.obj_standing.eq(V.obj_i) & over_top(get('x'), 16), [
            # sub_865DE opens the hull the tick after the press. sub_868F8 counts its $40 down past 0 from the next
            STEP.set(1), WAIT.set(67), *_release(9, 6, 4), broadcast('sfx_switch'),
            *_blast(20, get('x'), get('y')),
        ])]),
    ]
