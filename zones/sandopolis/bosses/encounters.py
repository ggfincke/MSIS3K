# zones/sandopolis/bosses/encounters.py
# drive the guardian toward the sand and expose the golem cockpit between armor repairs

from engine.core.blocks import L, V, abs_, broadcast, call, clamp, cos, floor, procedure, repeat, sin, when
from engine.core.tables import read_table
from engine.game import bound_left
from engine.objects.rows import damage, get, hit_request, near, put, touch
from engine.player import knuckles
from engine.player.characters import source_radius
from engine.player.physics import boss_rebound
from engine.player.sidekick import passing
from zones.sandopolis.objects.machinery import release_riders

PHASE = V.obj_boss_phase
TIMER = V.soz_boss_wait
X, Y = V.soz_boss_x, V.soz_boss_y
VX, VY = V.soz_boss_vx, V.soz_boss_vy
HIT = V.soz_hit_wait
# act 1 guardian transient aliases (pyramid.py resets all of them on load and respawn)
GUARD_OPEN = V.soz_exposed
GUARD_FACE = V.soz_beam
GUARD_KB = V.soz_burst
GUARD_TURN = V.soz_ghost_ticks
GUARD_HEAD = V.soz_sand_index
# 1 when player two landed the hit
GUARD_BY = V.soz_ghost_partner
GUARD_HIT_TICKS = 24
# sub_770EA's quicksand edge, & the 19 poses drawn w/ the parent in front of its children
SAND_EDGE, SAND_POSES = 0x4200, 19
# act 2 golem transient aliases
REPAIR = V.soz_exposed
REPAIR_ELAPSED = V.soz_door
# the struck band, 0 at the head to 8 at the base. band - 4 keeps its sign for the scatter
HIT_BAND = V.soz_boss_vy
BEAM = V.soz_beam
# ticks into this stride, then the arm angle in 256ths & its signed change a tick. the flood is over by the arena
STRIDE, SWING, SWING_STEP = V.soz_age, V.soz_sand_index, V.soz_sand_y


def _offset(base, delta):
    return base + delta if delta > 0 else base - (-delta) if delta < 0 else base


# ChildObjDat_782FA's three SolidObjectFull2 children. positions run before the shared motion delta
GOLEM_SOLIDS = read_table('zones/sandopolis/assets/tables/encounters-golem.json', 'GOLEM_SOLIDS', dict, 3)
_GOLEM_OFFSETS = read_table('zones/sandopolis/assets/tables/encounters-golem.json', 'GOLEM_OFFSETS', dict, 3)
_GOLEM_STRIDE = read_table('zones/sandopolis/assets/tables/encounters-golem.json', 'GOLEM_STRIDE', dict, 5)
GOLEM_POSITIONS = {
    kind: (lambda dx=dx, dy=dy: lambda c: (_offset(X, dx), _offset(Y, dy)))()
    for kind, (dx, dy) in _GOLEM_OFFSETS.items()
}
# byte_772E2 (entries 1..8) and byte_7745D / byte_7746A / byte_77482: guardian crouch offsets and pose scripts
_GUARD_DELTAS = read_table('zones/sandopolis/assets/tables/bosses-guardian-motion.json', 'CROUCH_DELTAS', list, 8)
_GUARD_PREP = read_table('zones/sandopolis/assets/tables/bosses-guardian-motion.json', 'PREP_SCRIPT', list, 6)
_GUARD_LAND = read_table('zones/sandopolis/assets/tables/bosses-guardian-motion.json', 'LAND_SCRIPT', list, 9)
_GUARD_LEAP = read_table('zones/sandopolis/assets/tables/bosses-guardian-motion.json', 'LEAP_SCRIPT', list, 9)


def _guard_steps(script, deltas=None):
    # Animate_RawMultiDelay starts at entry 1 (byte offset 2), holding each frame for delay + 1 ticks
    tick, steps = 1, []
    for i, (frame, delay) in enumerate(script[1:]):
        dx, dy = deltas[i] if deltas else (0, 0)
        steps.append((tick, frame, dx, dy))
        tick += delay + 1
    return steps


def _crouch_shift(step, script):
    # sub_772BE: apply byte_772E2 (dx*GUARD_FACE, -dy) on each Animate_RawMultiDelay frame step
    chain = []
    for tick, _, dx, dy in reversed(_guard_steps(script, _GUARD_DELTAS)):
        move = []
        if dx:
            move.append(X.change(dx * GUARD_FACE))
        if dy:
            move.append(Y.change(-dy))
        chain = [when(step.eq(tick), move, else_=chain)]
    return chain


def _script_pose(age, script, initial):
    # pick the pose from elapsed ticks; age 0 keeps the entry pose before tick 1 advances
    chain = [put('frame', initial)]
    for tick, frame, _, _ in _guard_steps(script):
        chain = [when(~(age < tick), [put('frame', frame)], else_=chain)]
    return chain


def _guard_frame():
    flash = ((HIT > 0) | (PHASE.eq(11) & GUARD_OPEN.eq(0) & (TIMER < 33) & (TIMER > 16))
             | (PHASE.eq(4) & (GUARD_TURN > 10) & (GUARD_TURN < 31)))
    # byte_7747D shows the open eye for 16 ticks before loc_76D0E enables its collision
    eye = GUARD_OPEN.eq(1) | (PHASE.eq(11) & (TIMER < 17))
    return [
        when(flash, [put('frame', 9)], else_=[
            # loc_76E0A keeps the leap's open pose while it sinks
            when(PHASE.eq(3) | (PHASE.eq(5) & GUARD_OPEN.eq(1)), [put('frame', 8)], else_=[
                when(PHASE.eq(10), [V.obj_ax.set(28 - TIMER), *_script_pose(V.obj_ax, _GUARD_PREP, 0)], else_=[
                    when(PHASE.eq(11), [
                        V.obj_ax.set(116 - 33 * GUARD_OPEN - TIMER), *_script_pose(V.obj_ax, _GUARD_LAND, 8),
                    ], else_=[
                        when(PHASE.eq(12), [
                            V.obj_ax.set(48 - TIMER), *_script_pose(V.obj_ax, _GUARD_LEAP, 0),
                        ], else_=[put('frame', 0)]),
                    ]),
                ]),
            ]),
            when(eye, [put('frame', get('frame') + 10)]),
        ]),
        when(X < SAND_EDGE, [put('frame', get('frame') + SAND_POSES)]),
    ]


def _p1_alive():
    return (V.s3k_p2_pass & V.s3k_p1_s3k_dead.eq(0)) | (~V.s3k_p2_pass & V.s3k_dead.eq(0))


def _begin(x, y, hp):
    return [
        V.obj_boss_started.set(1), V.s3k_boss_camera_lock.set(1), V.obj_boss_hp.set(hp),
        PHASE.set(1), TIMER.set(0), V.soz_age.set(0), X.set(x), Y.set(y), VX.set(0), VY.set(0), V.soz_arena.set(1),
    ]


def _nearer_x():
    # Find_SonicTails: pick P2 only when strictly closer horizontally; ties stay with P1
    first = abs_(floor(V.player_x) - floor(X))
    partner = abs_(floor(V.s3k_p2_player_x) - floor(X))
    return [
        V.obj_ax.set(V.player_x),
        when(passing() & (partner < first), [V.obj_ax.set(V.s3k_p2_player_x)]),
    ]


def _guard_hit(partner=0):
    # loc_76FC2 only records the attacker. the parent has already moved this tick
    return [HIT.set(GUARD_HIT_TICKS), GUARD_BY.set(0 + partner)]


def _guard_recoil():
    # sub_772F6 takes last tick's hit after this tick's move. sinking clears HIT first, so the sand wins
    # push right (+2) only when attacker_x < boss_x; a tie pushes left (-2) toward the sand
    attacker = V.obj_ax
    return when(HIT.eq(GUARD_HIT_TICKS - 1), [
        attacker.set(V.player_x), when(GUARD_BY.eq(1), [attacker.set(V.s3k_p2_player_x)]),
        VX.set(2 * (2 * (floor(attacker) < floor(X)) - 1)), VY.set(2),
        GUARD_OPEN.set(0), GUARD_KB.set(1), GUARD_TURN.set(0), PHASE.set(3),
        broadcast('sfx_collapse'),
    ])


def _settle_guardian_head():
    # loc_76F46 refreshes the head after the parent moves. only flying tails needs the new angle
    # Check_TailsAttack includes the right diagonal and GetArcTan_Zero ($40), but excludes the left diagonal
    dx, dy = V.obj_player_dx, V.obj_player_dy
    cone = (~(dx < 0 - dy) & (dx < dy)) | (dx.eq(0) & dy.eq(0))
    partner = GUARD_HEAD < 0
    return when(~GUARD_HEAD.eq(0), [
        when(GUARD_OPEN.eq(1) & HIT.eq(0), [
            when(partner, [call('s3k_p2_enter')]),
            V.obj_i.set(abs_(GUARD_HEAD)), call('s3k_object_delta'),
            when(get('state').eq(-1), [
                dx.set(floor(X) - 12 * GUARD_FACE - floor(V.player_x)),
                dy.set(floor(V.collision_radius - V.player_y - 15) - floor(0 - Y) + 28),
                put('state', 0 + cone),
            ]),
            when(get('state') > 0, [
                when(get('state').eq(2), [V.hit_request.set(1)]),
                # a head hit on the tick it sinks still rebounds the player, but nothing takes the recoil
                when(~PHASE.eq(5), _guard_hit(partner)), *boss_rebound(sound=False),
            ], else_=damage(floor(X) - 12 * GUARD_FACE)),
            when(partner, [call('s3k_p2_leave')]),
        ]),
        GUARD_HEAD.set(0),
    ])


def _guard_trigger():
    # loc_76B44..loc_76B68: wait for nearer player < 96px, face them, then start the delayed vertical rise
    return [
        *_nearer_x(),
        when(abs_(floor(V.obj_ax) - floor(X)) < 96, [
            GUARD_FACE.set(1 - 2 * (floor(V.obj_ax) > floor(X))),
            PHASE.set(10), TIMER.set(123),
        ]),
    ]


def _guard_assemble():
    # loc_76B80..loc_76C26: 63 wait, +1 for 8, pause 8, -0.5 for 16, crouch 20, vertical +7 takeoff
    return [
        when((TIMER < 60) & (TIMER > 51), [Y.change(1)]),
        when((TIMER < 44) & (TIMER > 27), [Y.change(-0.5)]),
        when(TIMER.eq(7), [VX.set(0), VY.set(7)]),
        when(TIMER < 7, [Y.change(7)]),
        when(TIMER.eq(0), [PHASE.set(3), GUARD_KB.set(0)]),
    ]


def _guard_land():
    return [
        when(X < SAND_EDGE, [
            # loc_77364: sinking in the sand awards no direct score, locks camera X and runs EndSignControl after 192 ticks
            # it leaves the head open, so a touch from this tick still settles
            when(~(Y > -0xA10), [
                PHASE.set(5), TIMER.set(192), HIT.set(0), GUARD_KB.set(0), GUARD_TURN.set(0),
                V.obj_boss_defeated.set(1), V.obj_boss_hp.set(0),
                V.s3k_cam_min_x.set(V.camera_native_x), V.s3k_cam_max_x.set(V.camera_native_x),
                broadcast('sfx_sand_splash'),
            ]),
        ], else_=[
            when(GUARD_KB.eq(1), [
                # loc_76CA2: knockback lands with y_radius 8 at -$9F7, crashes and waits for < 96px again
                when(~(Y > -0x9F7) & (VY < 0), [
                    Y.set(-0x9F7), VX.set(0), VY.set(0), GUARD_KB.set(0),
                    PHASE.set(9), TIMER.set(0), broadcast('sfx_crash'),
                ]),
            ], else_=[
                # loc_76C5E & loc_76C92: vertical jump opens the head only after landing + eye-open (83 + 33 ticks)
                when(~(Y > -0x9C5) & (VY < 0), [
                    Y.set(-0x9C5), VX.set(0), VY.set(0),
                    PHASE.set(11), TIMER.set(116 - 33 * GUARD_OPEN), broadcast('sfx_boss_hit_floor'),
                ]),
            ]),
        ]),
    ]


def _guard_recover():
    # loc_76D28..loc_76DA8: 96-tick recovery timer (no proximity gate); turns to face nearer player if behind
    return [
        when(GUARD_TURN > 0, [
            GUARD_TURN.change(-1),
            when(GUARD_TURN.eq(20), [GUARD_FACE.set(0 - GUARD_FACE)]),
        ], else_=[
            when(TIMER.eq(0), [
                PHASE.set(12), TIMER.set(48), VX.set(0), VY.set(0),
            ], else_=[
                *_nearer_x(),
                when(~GUARD_FACE.eq(1 - 2 * (floor(V.obj_ax) > floor(X))), [GUARD_TURN.set(63)]),
            ]),
        ]),
    ]


def _guard_phases():
    # loc_76AC8..loc_76E1C: 1 rise, 2 door, 7 wait, 8 fade, 9 <96px, 10 vertical prep, 3 air, 11 land, 4 recover, 12 leap, 5 sink
    opening = [
        when(PHASE.eq(1), [
            when(V.soz_rise < 640, [
                when(~(V.soz_age % 4).eq(0), [V.soz_rise.change(1)]),
                when((V.soz_age % 64).eq(0), [broadcast('sfx_rumble')]),
            ], else_=[PHASE.set(2), TIMER.set(60)]),
        ], else_=[when(PHASE.eq(2), [
            when(TIMER.eq(0), [
                when(V.soz_door.eq(0), [broadcast('sfx_door_open')]),
                V.soz_door.change(1 + (V.soz_age % 4).eq(0)),
                when(~(V.soz_door < 88), [
                    V.soz_door.set(88), PHASE.set(7), TIMER.set(120), broadcast('boss_music_fade'),
                ]),
            ]),
        ], else_=[when(PHASE.eq(7), [
            when(TIMER.eq(0), [PHASE.set(8), TIMER.set(64), broadcast('boss_music_start')]),
        ], else_=[when(PHASE.eq(8), [
            when(TIMER.eq(0), [PHASE.set(9)]),
        ], else_=[when(PHASE.eq(9), _guard_trigger(), else_=[
            when(PHASE.eq(10), _guard_assemble()),
        ])])])])]),
    ]
    fight = [
        when(PHASE.eq(3), [
            # loc_76c36 checks the wall before moving. recoil sees the full step across it
            when(~(VX < 0) & ~(X < 0x4438), [VX.set(0)]),
            X.change(VX), Y.change(VY), VY.change(-0.375), _guard_land(),
        ], else_=[when(PHASE.eq(11), [
            V.obj_ax.set(116 - 33 * GUARD_OPEN - TIMER), *_crouch_shift(V.obj_ax, _GUARD_LAND),
            when(TIMER.eq(0), [GUARD_OPEN.set(1), PHASE.set(4), TIMER.set(97), GUARD_TURN.set(0)]),
        ], else_=[when(PHASE.eq(4), _guard_recover(), else_=[
            when(PHASE.eq(12), [
                when(TIMER.eq(7), [VY.set(7)]),
                when(TIMER < 7, [Y.change(7)]),
                V.obj_ax.set(48 - TIMER), *_crouch_shift(V.obj_ax, _GUARD_LEAP),
                when(TIMER.eq(0), [PHASE.set(3), VX.set(-1.5 * GUARD_FACE), VY.set(7), GUARD_KB.set(0)]),
            ], else_=[when(PHASE.eq(5), [
                Y.change(-0.25),
                when(TIMER.eq(0), [PHASE.set(6), GUARD_OPEN.set(0), call('s3k_act_clear')]),
            ])]),
        ])])]),
    ]
    return [when((PHASE < 3) | ((PHASE > 6) & (PHASE < 11)), opening, else_=fight)]


def guardian():
    # sub_55ACE & sub_55E96 lock camera Y at $960 when player passes $4000, then trigger at camera ($4310, $960)
    return procedure('soz_guardian', [
        when(~V.soz_arena, [
            when(~(V.player_x < 0x4000), [
                V.s3k_cam_min_y.set(-0x9D0),
                when(~(V.camera_native_y > -0x9D0), [
                    V.s3k_cam_max_y.set(-0x9D0),
                    when(~(V.camera_native_x < 0x43B0), [
                        _begin(0x439D, -0x9F7, 1), V.soz_rise.set(-8), GUARD_FACE.set(1),
                        GUARD_OPEN.set(0), GUARD_KB.set(0), GUARD_TURN.set(0), GUARD_HEAD.set(0),
                        V.s3k_cam_min_x.set(0x4220), broadcast('sfx_big_rumble'),
                    ]),
                ]),
            ], else_=[V.s3k_cam_min_y.set(-0xB90)]),
        ]),
        when(V.soz_arena, [
            V.soz_age.change(1), when(TIMER > 0, [TIMER.change(-1)]),
            *_guard_phases(), _guard_recoil(), _settle_guardian_head(), when(HIT > 0, [HIT.change(-1)]),
        ]),
    ], label='raise the pyramid and move the Guardian',
        comment='The first approach within 96px starts a vertical jump. The head opens after landing. '
                'Both players touch the old head. After it moves, check the flying attack at its new position. '
                'Player 2 wins a shared touch. A hit knocks the Guardian back after its next move.')


def _golem_repair():
    # sub_56706: armor strips fly out (sfx_Collapse at tick 12, sfx_BossRecovery at tick 64) and return over 158..170 ticks
    return [
        REPAIR.change(-1), REPAIR_ELAPSED.change(1),
        when(REPAIR_ELAPSED.eq(12), [broadcast('sfx_collapse')]),
        when(REPAIR_ELAPSED.eq(64), [broadcast('sfx_boss_recovery')]),
        when(REPAIR.eq(0), [REPAIR_ELAPSED.set(0)]),
    ]


def _golem_charge():
    # sub_7806C + loc_77DF8 + loc_77F3E: charge 185 ticks, then fire moving beam (-4, -4 if P1 < 128px else -3)
    far = ~(abs_(floor(X) - 20 - floor(V.player_x)) < 128)
    return [
        when(BEAM > 0, [
            BEAM.change(-1),
            when(BEAM.eq(0), [BEAM.set(-1 - far), broadcast('sfx_laser')]),
        ]),
        TIMER.change(-1),
        when(TIMER < 1, [TIMER.set(513), BEAM.set(185), broadcast('sfx_charging')]),
    ]


def _golem_step():
    # loc_77772..loc_777CC: 64 of swing a stride, then a pause. the first half stride holds the arms still
    fast = V.s3k_character.eq(3)
    walk = _GOLEM_STRIDE['walk'] * (1 + fast)
    length = 64 / abs_(SWING_STEP)
    return [
        STRIDE.change(1),
        when(~(STRIDE > length), [
            X.change(VX), Y.set(-0x6D8 - floor(L.soz_sine[257 - 2 * abs_(SWING_STEP) * STRIDE] / 16)),
            when(~SWING.eq(0) | (STRIDE > length / 2), [SWING.change(SWING_STEP)]),
            when(STRIDE.eq(length), [broadcast('sfx_thump_boss')]),
        ], else_=[when(STRIDE.eq(length + 32 - 24 * (VX > 0)), [
            STRIDE.set(0), SWING_STEP.set(0 - SWING_STEP),
            # sub_78038 only turns him with the front arm back
            when(SWING < 0, [
                when((VX < 0) & (X < _GOLEM_STRIDE['left']), [
                    VX.set(_GOLEM_STRIDE['retreat']), SWING_STEP.set(4),
                ], else_=[
                    when((VX > 0) & ~(X < _GOLEM_STRIDE['right']), [VX.set(walk), SWING_STEP.set(0.5 * (1 + fast))]),
                ]),
            ]),
        ])]),
    ]


def golem():
    fast = V.s3k_character.eq(3)
    return procedure('soz_golem', [
        when(~V.soz_arena & ~(V.player_x < 0x5000) & ~(V.player_y > -0x580), [
            _begin(0x5250, -0x6D8, 8), V.soz_darkness.set(0), V.soz_flood.set(0), V.soz_ghost_ticks.set(0),
            SWING.set(0), V.s3k_cam_min_x.set(0x4F10), V.s3k_cam_max_x.set(0x51E0),
            V.s3k_cam_min_y.set(-0x6F0), V.s3k_cam_max_y.set(-0x570),
        ]),
        when(V.soz_arena, [
            when(HIT > 0, [HIT.change(-1)]),
            when(PHASE.eq(1), [
                when(REPAIR > 0, _golem_repair(), else_=[
                    # loc_776EA: wait for P1 within 192px before fading music and running the 60-tick countdown
                    when(TIMER.eq(0), [
                        when(abs_(floor(V.player_x) - floor(X)) < 192, [
                            TIMER.set(60), broadcast('boss_music_fade'),
                        ]),
                    ], else_=[
                        TIMER.change(-1),
                        when(TIMER.eq(0), [
                            PHASE.set(2), STRIDE.set(0), VX.set(_GOLEM_STRIDE['walk'] * (1 + fast)),
                            SWING.set(0), SWING_STEP.set(-0.5 * (1 + fast)),
                            TIMER.set(257 - 32 * fast), broadcast('boss_music_start'),
                        ]),
                    ]),
                ]),
            ], else_=[when(PHASE.eq(2), [
                when(REPAIR > 0, _golem_repair(), else_=[*_golem_step(), *_golem_charge()]),
            ], else_=[when(PHASE.eq(3), [
                TIMER.change(-1), X.change(2), Y.change(1),
                when(TIMER.eq(0), [
                    PHASE.set(4), V.s3k_cam_max_x.set(0x5360), V.s3k_boss_camera_lock.set(0),
                    V.s3k_music_override.set(''), broadcast('music_start'),
                ]),
            ], else_=[when(PHASE.eq(5), [
                # sub_868F8: 65 decrements after animals initialize, then wait for a grounded live P1
                when(TIMER > 0, [TIMER.change(-1)]),
                when(TIMER.eq(0) & V.grounded & V.s3k_dead.eq(0), [call('s3k_act_clear')]),
            ])])])]),
        ]),
    ], label='walk and repair the Egg Golem',
        comment='Waits for P1 within 192px before the 60-tick countdown. Knocking off armor exposes the cockpit immediately for the 158..170-tick repair window.')


def _open_barriers(c, *kinds):
    # the other player's sweep can still reach this tick's platform list after the armor or ship is hit
    return [[put('is_platform', 0, i), put('is_solid', 0, i), release_riders(i)]
            for i, row in enumerate(c['rows'], 1) if row['kind'] in kinds]


def _close_armor():
    return [put('timer', 0), put('is_platform', 0), put('is_solid', 0), release_riders(V.obj_i)]


def _radius(c, *, armor=False):
    # knuckles tucks to 10 in glide, slide & climb; armor hits can fall out of glide on the wall push first
    radius = source_radius(c['chars'])
    if not c['chars']:
        return radius
    low = V.s3k_char.eq(2) & ~V.rolling & (V.s3k_char_state > 0)
    if not armor:
        low = low & ~V.s3k_char_state.eq(knuckles.FALL)
    return radius - 9 * (V.s3k_char_attack.eq(1) | low)


def _player_down(c, *, armor=False):
    # y_pos in source pixels, y down
    return floor(V.collision_radius - V.player_y - _radius(c, armor=armor))


def _armor_band(c):
    # sub_780BE keeps the y of the last player through, so a second hit this tick only moves the band
    return [
        HIT_BAND.set(floor((_player_down(c, armor=True) - floor(0 - Y) + 72) / 16)), *clamp('soz_boss_vy', 0, 8),
        REPAIR.set(159 + 3 * abs_(HIT_BAND - 4)),
    ]


def _armor_hit(c, *, keep_armor=False):
    # sub_780BE + sub_56706: expose cockpit immediately (HIT=0) for 158 + 3*|k-4| repair ticks based on hit height
    armor = (when(V.s3k_p2_pass | ~passing(), _close_armor(), else_=[put('timer', V.stage_ticks + 1)])
             if keep_armor else _open_barriers(c, 'golem-armor'))
    return [
        _open_barriers(c, 'golem-base'), armor,
        *_armor_band(c), REPAIR_ELAPSED.set(0),
        BEAM.set(0), HIT.set(0), broadcast('sfx_boss_hit'),
    ]


def _ship_hit(c):
    return [when((V.obj_boss_hp > 0) & V.obj_boss_defeated.eq(0), [
        V.obj_boss_hp.change(-1), HIT.set(32),
        when(V.obj_boss_hp.eq(0), [
            _open_barriers(c, 'golem-rear', 'limb'),
            V.obj_boss_defeated.set(1), PHASE.set(3), TIMER.set(128),
            REPAIR.set(0), REPAIR_ELAPSED.set(0), BEAM.set(0),
            V.s3k_cam_min_x.set(V.camera_native_x),
            when(V.soz_boss_awarded.eq(0), [V.soz_boss_awarded.set(1), V.score.change(1000)]),
            broadcast('boss_music_fade'),
        ], else_=[broadcast('sfx_boss_hit')]),
    ])]


def birds(c):
    ready = HIT.eq(0) & V.obj_boss_defeated.eq(0)
    return {
        'guardian': {'vulnerable': ready & GUARD_OPEN.eq(1), 'hit': _guard_hit()},
        'egg-golem': {'vulnerable': PHASE.eq(2) & REPAIR.eq(0) & V.obj_boss_defeated.eq(0), 'hit': _armor_hit(c)},
        'ship': {'vulnerable': ready & (PHASE.eq(1) | PHASE.eq(2)) & (REPAIR > 0) & (V.obj_boss_hp > 0), 'hit': _ship_hit(c)},
    }


def _place(x, y, visible):
    return [put('x', x), put('y', y), put('visible', 0 + visible)]


def _barrier(enabled):
    return [put('is_platform', 0 + enabled), put('is_solid', 0 + enabled)]


def _limb_position(part, blocking):
    # loc_77B16..loc_77C88: foreground arm (parts 0..2) is all solid; background arm (parts 3..5) swings opposite & non-solid
    # AngleLookup_3 & AngleLookup_2 hold round(36 sin) & round(24 sin). mirrored quadrants start one entry over
    swing, joint, front = V.obj_ax, part % 3, part < 3

    def across(radius):
        return floor(radius * sin((swing + (swing < 0)) * 1.40625) + 0.5)

    def drop(radius):
        return floor(radius * cos((swing + ~(swing < 0)) * 1.40625) + 0.5)

    return [
        swing.set(floor(SWING) * (1 - 2 * (part > 2))),
        _place(floor(X) + floor(swing / 4) * front + across(36) * (joint > 0) + (across(24) - 28) * joint.eq(2),
               Y - 40 - drop(36) * (joint > 0) - (drop(24) - 4) * joint.eq(2), blocking),
        when(front, [
            put('width', 20 - 4 * joint.eq(1) + 12 * joint.eq(2)), put('top', 20 - 4 * joint.eq(1)),
        ]),
        _barrier(blocking & front),
        when(~blocking, [release_riders(V.obj_i)]),
    ]


def _beam_position(c, part, live):
    # loc_77DF8..loc_77FBC: part 1 is the moving beam (7-tick emerge then free flight), part 2 charge glow, parts 3..16 sparks
    step = 8 - get('timer')
    shallow = get('vy').eq(-3)
    ang = (part - 3) * 26 + V.stage_ticks * 4
    rad = floor(BEAM / 5)
    off = ((get('x') < V.camera_x - c['view']['halfWidth'] - 64)
           | (c['wdy'](get('y') - V.camera_y) < 0 - c['view']['height'] / 2 - 64))
    fly = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('visible', 1),
        when(off, [put('state', 0), put('visible', 0)]),
    ]
    return [
        when(part.eq(1), [
            when(live & REPAIR.eq(0) & (BEAM < 0), [
                put('state', 1), put('timer', 7), put('vx', -4), put('vy', -4 + BEAM.eq(-2)),
                put('frame', 14 + BEAM.eq(-2)),
                _place(X - 20 + 4 * BEAM.eq(-2), Y + 56 - 2 * BEAM.eq(-2), 0),
            ], else_=[when(get('state').eq(1), [
                when(get('timer').eq(0), [put('state', 2), *fly], else_=[
                    when(~live | (REPAIR > 0), [
                        put('state', 0), put('timer', 0), put('visible', 0),
                    ], else_=[
                        _place(X - 20 + 4 * shallow + get('vx') * step, Y + 56 - 2 * shallow + get('vy') * step, 1),
                        put('timer', get('timer') - 1),
                    ]),
                ]),
            ], else_=[when(get('state').eq(2), [
                when(~V.soz_arena, [put('state', 0), put('visible', 0)], else_=fly),
            ], else_=[put('visible', 0)])])]),
        ], else_=[when(part.eq(2), [
            when(BEAM < 0, [put('timer', 8), BEAM.set(0)]),
            when(live & REPAIR.eq(0) & ((BEAM > 0) | (get('timer') > 0)), [
                when(get('timer') > 0, [put('timer', get('timer') - 1)]),
                _place(X - 24, Y + 46, (V.stage_ticks % 2).eq(0) | V.opt_flash), put('frame', 13),
            ], else_=[put('timer', 0), put('visible', 0)]),
        ], else_=[
            when(live & REPAIR.eq(0) & (BEAM > 0), [
                _place(X - 24 + floor(rad * cos(ang)), Y + 46 + floor(rad * sin(ang)), 1),
                put('frame', 10 + floor(V.stage_ticks / 8) % 3),
            ], else_=[put('visible', 0)]),
        ])]),
    ]


def position(c):
    on = c['onKind']
    guard_vis = (PHASE > 2) & ~PHASE.eq(6) & ~PHASE.eq(7)
    live = PHASE.eq(2)
    blocking = PHASE.eq(1) | live
    part = get('range')
    dust_age = 116 - 33 * GUARD_OPEN - TIMER
    return [
        on('guardian', [
            GUARD_HEAD.set(0),
            _place(X, Y, guard_vis),
            put('flip', GUARD_FACE),
            *_guard_frame(),
            when(PHASE.eq(5) & V.s3k_dead.eq(0) & (TIMER % 24).eq(1), [
                V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            ]),
        ]),
        on('pyramid-door', _place(0x439C, -0x9D4 - V.soz_door, V.soz_arena & (V.soz_door < 88))),
        on('guardian-dust', [
            _place(X + part * (8 + dust_age), -0x9F8, PHASE.eq(11) & ~(dust_age < 0) & (dust_age < 16)),
            put('frame', floor(dust_age / 4) % 4),
        ]),
        on('egg-golem', _place(X, Y - 36, blocking & REPAIR.eq(0))),
        on('ship', [
            _place(X, Y, (blocking & (REPAIR > 0)) | PHASE.eq(3)),
            when(PHASE.eq(3) & V.s3k_dead.eq(0) & (TIMER % 16).eq(1), [
                V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            ]),
        ]),
        on('golem-body', _place(X, Y, blocking)),
        on('golem-armor', [when(get('timer') > 0, [put('timer', 0), release_riders(V.obj_i)])]),
        when(c['is']('golem-armor', 'golem-base'), _barrier(blocking & REPAIR.eq(0))),
        on('golem-rear', _barrier(blocking)),
        on('limb', _limb_position(part, blocking)),
        on('beam', _beam_position(c, part, live)),
        on('exit-capsule', [
            put('visible', 0 + (PHASE > 3)), put('is_platform', 0 + (PHASE > 3)),
            put('is_solid', 0 + (PHASE > 3)), put('top', 24),
        ]),
        on('exit-button', [
            put('visible', 0 + (PHASE > 3)), put('is_platform', 0 + (PHASE > 3)),
            put('frame', 5 + 7 * PHASE.eq(5)),
        ]),
    ]


def _armor_contact(c):
    # sub_780BE: front is floor(armor_x) >= floor(player_x), including integer ties
    behind = floor(get('x')) < floor(V.player_x)
    front = ~behind & (~V.s3k_char.eq(2) | get('contact_face').eq(1))
    # a same-tick base landing or wall grab during a glide hit must not hold slide or climb over the rebound
    release_glide = (
        [when(V.s3k_char.eq(2) & (V.s3k_char_state.eq(knuckles.SLIDE) | V.s3k_char_state.eq(knuckles.CLIMB)), [
            V.s3k_char_state.set(knuckles.FALL), V.s3k_char_attack.set(0), V.move_lock.set(0),
        ])] if c['chars'] else []
    )
    return [when(front, [
        when(_p1_alive(), [when(REPAIR.eq(0), _armor_hit(c, keep_armor=True), else_=_armor_band(c))]),
        *release_glide,
        V.vx.set(-4), V.vy.set(3), V.grounded.set(0), V.obj_standing.set(0), V.hit_request.set(0),
    ], else_=[when(behind, damage())])]


def _base_contact():
    # player two can still break the armor. queue this row & keep player one's footing until settle_base_contact
    return when(V.s3k_p2_pass, [V.obj_standing.set(0), damage()], else_=[V.soz_base_touch.set(V.obj_i)])


def _crush():
    return [call('physics_respawn'), when(~V.s3k_p2_pass, [V.s3k_death_cause.set('crush')])]


def settle_base_contact():
    # loc_77D2C skips sub_78120 once either player breaks the armor. run after both passes, w/ player one live again
    # positive rows request damage. a pin queues a crush as a negative row, before the camera clamp can move the player
    intact = (PHASE.eq(1) | PHASE.eq(2)) & REPAIR.eq(0)
    return when(~V.soz_base_touch.eq(0), [
        when(V.s3k_dead.eq(0) & intact, [
            V.obj_i.set(abs_(V.soz_base_touch)), call('s3k_object_delta'),
            when(V.soz_base_touch < 0, _crush(), else_=[V.obj_standing.set(0), damage()]),
        ]),
        V.soz_base_touch.set(0),
    ])


def _barrier_contact(c):
    # the side push has already moved this player. only crush if the arena clamp would put them inside the solid
    touching = get('contact_tick').eq(V.stage_ticks + V.s3k_contact_stamp)
    retained = V.s3k_p2_pass & get('timer').eq(V.stage_ticks + 1)
    edge = get('x') - get('width') - V.collision_radius
    pinned = ((V.player_x < bound_left()) & (edge < bound_left()) & (V.obj_player_dx > 0)
              & (abs_(V.obj_player_dy) < get('top') + V.collision_radius))
    blocking = PHASE.eq(1) | PHASE.eq(2)
    solid = c['is']('golem-rear') | REPAIR.eq(0) | retained
    return when(c['is'](*GOLEM_SOLIDS), [
        when(touching & solid & get('is_solid').eq(1) & blocking, [
            when(pinned, [
                when(c['is']('golem-base') & ~V.s3k_p2_pass, [
                    V.soz_base_touch.set(0 - V.obj_i),
                ], else_=_crush()),
            ], else_=[
                when(c['is']('golem-base'), _base_contact()),
                when(c['is']('golem-armor') & (REPAIR.eq(0) | retained), _armor_contact(c)),
            ]),
        ]),
        when(c['is']('golem-armor') & retained, _close_armor()),
    ])


def _hand_contact():
    # sub_7815A + sub_78178: foreground hand (part 2) hurts on front/left side contact (hand_x >= player_x)
    # machinery.side_contact stamps each side hit, including the flush front pixel. landings never stamp
    touched = get('contact_tick').eq(V.stage_ticks + V.s3k_contact_stamp)
    front = touched & ~(floor(get('x')) < floor(V.player_x))
    return when((PHASE.eq(1) | PHASE.eq(2)) & get('range').eq(2) & get('is_solid').eq(1) & front, damage())


def _guard_contact(c):
    # Touch_Special registers the old head box, both edges included. Check_PlayerCollision picks P2 for 2 or 3
    # zero dy disables the shared flight cone until the head moves. keep ordinary attacks & requested rebounds
    flight = 0 - V.s3k_char_attack.eq(2) if c['chars'] else 0
    # HurtCharacter compares whole pixels
    body = when(near(24, 39), damage(floor(get('x'))))
    return when((PHASE > 2) & ~PHASE.eq(5) & ~PHASE.eq(6) & ~PHASE.eq(7) & ~PHASE.eq(8), [
        when(GUARD_OPEN.eq(1) & HIT.eq(0), [
            V.obj_player_dx.set(floor(X) - 12 * GUARD_FACE - floor(V.player_x)),
            V.obj_player_dy.set(_player_down(c) - floor(0 - Y) + 28),
            when(near(17, 6 + _radius(c)) | hit_request(), [
                GUARD_HEAD.set(V.obj_i * (1 - 2 * V.s3k_p2_pass)),
                V.obj_player_dy.set(0),
                when(c['attacking'](), [put('state', 1 + (V.homing_active | hit_request()))],
                     else_=[put('state', flight)]),
                call('s3k_object_delta'),
            ], else_=[call('s3k_object_delta'), body]),
        ], else_=[body]),
    ])


def contact(c):
    on = c['onKind']
    attack = c['attacking']()
    blocking = PHASE.eq(1) | PHASE.eq(2)
    return [
        on('guardian', [_guard_contact(c)]),
        _barrier_contact(c),
        on('limb', _hand_contact()),
        on('ship', [when(blocking & (REPAIR > 0) & HIT.eq(0) & (V.obj_boss_hp > 0) & (near(32, 35) | hit_request()), [
            when(attack, [when(_p1_alive(), [_ship_hit(c), *boss_rebound(sound=False, last=V.obj_boss_hp.eq(0))])],
                 else_=damage()),
        ])]),
        # word_782E6: moving beam ($98 -> touch 4x4) hurts only after 7-tick emergence enters free flight (state 2)
        on('beam', [when(get('range').eq(1) & get('state').eq(2) & get('visible').eq(1) & touch(4, 4), damage())]),
        on('exit-button', [when(PHASE.eq(4) & _p1_alive() & V.obj_standing.eq(V.obj_i), [
            # sub_865DE + ChildObjDat_86B9A: keep PHASE 5 for shared rescues; TIMER 67 covers press + init + 65 decrements
            PHASE.set(5), TIMER.set(67), put('frame', 12), put('frame', 1, get('parent')),
            broadcast('sfx_switch'), repeat(9, [call('s3k_animal_spawn')]),
        ])]),
    ]
