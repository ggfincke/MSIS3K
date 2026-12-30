# zones/death-egg/objects/gravity.py
# run the gravity machine, its tracking bumpers and the mines in the second act

from engine.core.animate import RANDOM_RESEED, flicker
from engine.core.blocks import L, V, abs_, broadcast, call, floor, list_, named, procedure, repeat, stop, until, when
from engine.core.tables import read_table
from engine.objects.rows import all_, damage, get, hit_request, on_screen, put
from engine.objects.runtime import free_slot_search
from engine.player.physics import boss_rebound, clear_shield_action
from zones.death_egg.objects.travel import touchable

BODY, HATCH, COUNT = V.dez_machine, V.dez_hatch, V.dez_mines
X, Y, HP = V.dez_boss_x, V.dez_boss_y, V.obj_boss_hp
LIVE = V.dez_phase.eq(1) & (HP > 0)
STATE, AGE, FACE = get('state'), get('timer'), get('flip_y')
PX, PY, VX, VY = get('x'), get('y'), get('vx'), get('vy')
CONTACT, PROTECTED = get('contact_face'), get('contact_tick')
DROP, REST, FALL, KICK, FUSE, BURST, BREAK, GONE = range(1, 9)
# the shell swings in state 1 or -1, then breaks up through these. six spike rows come back as its debris
BROKEN, DROPPING, LANDED, SPENT, OPENING = range(2, 7)
DEBRIS = 9
# a fourth slot lets the next mine load while an old one finishes its Wait_Draw ticks
SLOTS = 4
PARTS = ('shell-bumper', 'mine', 'mine-jet', 'mine-guide', 'mine-spike')
# children() allocates each kind's first row at this distance from the shell
BUMPER, MINE, JET, GUIDE, SPIKE = 1, 3, 3 + SLOTS, 4 + SLOTS, 5 + SLOTS
SPIKES = 3 * SLOTS
PARTS_END = SPIKE + SPIKES
# crash shell (8), door shell (8), console (3) and both trails (11) peak at 30 concurrent 22-draw blasts
BLAST_SLOTS = 30
# the engine admits visible 1 in row order. the machine lists its own rows, back to front
SHOWN = 2
# registry.py draws this pass over both players
FRONT = 2
OPEN = ~(HATCH < 0)
# FindFloor leaves the probe on the last empty pixel. the ceiling search mirrors the low nibble first
CEILING, FLOOR = 0x240 + 11, 0x33F - 11
# a positive dez_slots entry is a row: one of the machine's parts, or a tail blast reserve row past them.
# LEAVING waits for Delete_Current_Sprite. CreateBossExp06 & 00 blast within 16 & 32 px. the trails are loc_7F7F6
LEAVING, MINE_BLASTS, SHELL_BLASTS, TRAIL_RIGHT, TRAIL_LEFT, TRAIL_UP = range(-1, -7, -1)
SLOT_LISTS = (L.dez_slots, L.dez_slot_x, L.dez_slot_y, L.dez_slot_timer)
SLOT, OCCUPANT, WAIT = V.dez_slot_i, L.dez_slots[V.dez_slot_i], L.dez_slot_timer[V.dez_slot_i]
# for game.py's phase 2: the tick the shell lands & the ticks since its trail reached the door (0 before that)
CRASHED, DOOR = get('state', BODY).eq(LANDED), V.dez_door


def children(child):
    for player in (1, 2):
        child('shell-bumper', player, width=8, top=8, frame=4)
    for i in range(SLOTS):
        child('mine', i, width=16, top=16, frame=17)
    child('mine-jet', 0, width=24, top=4, frame=22)
    child('mine-guide', 0, frame=19)
    for _ in range(SLOTS):
        for j in range(3):
            child('mine-spike', j, width=4, top=4, frame=31 + j, active=0)


def declarations():
    orbit = read_table('zones/death-egg/assets/tables/gravity.json', 'orbit', list, 64)
    limits = read_table('zones/death-egg/assets/tables/gravity.json', 'thresholds', list, 14)
    jet = read_table('zones/death-egg/assets/tables/gravity.json', 'jet', list, 24)
    # sub_7FACC selects the next view at each threshold. Animate_RawMultiDelay holds each frame for delay + 1.
    frames = [4 + next(i for i, limit in enumerate(limits) if angle < limit) - (angle >= 64)
              for angle in range(128)]
    flame = [frame for frame, delay in zip(jet[::2], jet[1::2]) for _ in range(delay + 1)]
    return [
        list_('dez_orbit', orbit), list_('dez_bumper_frame', frames), list_('dez_jet_frame', flame),
        list_('dez_slots', []), list_('dez_touch', []),
        # a blast controller's or trail's place, & the ticks it or an explosion has left
        list_('dez_slot_x', []), list_('dez_slot_y', []), list_('dez_slot_timer', []),
        *[named(key) for key in (
            'dez_slot_i', 'dez_alloc_at', 'dez_alloc_val', 'dez_p1_hurt_at', 'dez_p2_hurt_at',
            'dez_rear_start', 'dez_rear_end', 'dez_door', 'dez_machine_turn',
        )],
    ]


def tail_rows(c):
    if not c['has'](2):
        return []
    return [{'kind': 'projectile', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -2}
            for _ in range(BLAST_SLOTS)]


def _blast_slots(c):
    first = c['rowRanges']['act2']['rings'][1] + 1
    past = c['firstProjectile'] + 16
    slots = [n for n, row in enumerate(c['rows'], 1) if n >= past and row['kind'] == 'projectile']
    if len(slots) != BLAST_SLOTS or slots != list(range(first, first + BLAST_SLOTS)):
        raise ValueError('Gravity machine blast reserve must sit together in act 2 tailRows')
    boss_rows = [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'gravity-boss']
    if any(n + PARTS_END > first for n in boss_rows):
        raise ValueError('Gravity machine blast reserve must follow the machine part rows')
    return first, BLAST_SLOTS


def _is_blast(c):
    first, count = _blast_slots(c)
    return ~(V.obj_i < first) & (V.obj_i < first + count)


def hold_blasts(c):
    if not c['has'](2):
        return []
    # the projectile pass just decremented the timer. restore it before frame selection & expiry
    # while Process_Sprites only redraws the machine's stationary blasts
    frozen = ~(V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0))
    return [when(frozen & _is_blast(c), [put('timer', AGE + 1)])]


def machine_turn(c):
    if not c['has'](2):
        return []
    # Process_Sprites chooses the live pass before player contact, just as the blast rows do
    moving = all_(V.s3k_act.eq(2), BODY > 0, V.dez_phase > 0, V.s3k_dead.eq(0), V.s3k_transition_state.eq(0))
    return [V.dez_machine_turn.set(moving)]


def reset(c):
    if not c['has'](2):
        return []
    return [
        *[slots.clear() for slots in SLOT_LISTS], L.dez_touch.clear(), DOOR.set(0),
        V.dez_slot_i.set(0), V.dez_alloc_at.set(0), V.dez_alloc_val.set(0),
        V.dez_p1_hurt_at.set(0), V.dez_p2_hurt_at.set(0), V.dez_machine_turn.set(0),
        V.dez_rear_start.set(0), V.dez_rear_end.set(0),
    ]


def _alloc_after(after, value):
    return [V.dez_alloc_at.set(after), V.dez_alloc_val.set(value), call('dez_alloc_slot')]


def _alloc():
    # AllocateObjectAfterCurrent scans strictly after the caller's slot. dez_alloc_at ends on the slot it took
    at = V.dez_alloc_at
    return [
        at.change(1),
        until((at > L.dez_slots.length) | L.dez_slots[at].eq(0), [at.change(1)]),
        when(at > L.dez_slots.length, [slots.append(0) for slots in SLOT_LISTS]),
        L.dez_slots.replace(at, V.dez_alloc_val),
    ]


def _start_blasts(after, kind, x, y, ticks):
    # CreateChild6_Simple copies the parent's whole pixels
    at = V.dez_alloc_at
    return [
        *_alloc_after(after, kind),
        L.dez_slot_x.replace(at, x), L.dez_slot_y.replace(at, y), L.dez_slot_timer.replace(at, ticks),
    ]


def _spawn_hatch():
    # ChildObjDat_7FCA0 allocates the jet first and the mine second after the shell. a burst mine's row
    # is free as soon as Delete_Current_Sprite clears it, even while its fragments remain alive.
    mine = V.obj_j
    return [
        put('state', 1, BODY + JET), *_alloc_after(0, BODY + JET),
        mine.set(0), V.obj_phase.set(BODY + MINE),
        repeat(SLOTS, [
            when(mine.eq(0) & get('state', V.obj_phase).eq(0), [mine.set(V.obj_phase)]),
            V.obj_phase.change(1),
        ]),
        when(mine > 0, [
            COUNT.change(1), put('state', DROP, mine), put('timer', -1, mine),
            put('vx', 0, mine), put('vy', 0, mine), put('flip_y', 1, mine), put('range', 0, mine),
            put('frame', 17, mine), put('contact_face', 0, mine), put('contact_tick', 0, mine),
            put('cooldown', 0, mine), *_alloc_after(0, mine),
        ]),
    ]


def _reverse():
    return when(((VX < 0) & (floor(PX) < 0x3489)) | ((VX > 0) & (floor(PX) > 0x3597)), [put('vx', 0 - VX)])


def _swing():
    # Swing_UpAndDown takes the first opposite step in the same tick at either limit
    return [
        put('vy', VY + STATE / 16),
        when(~(abs_(VY) < 0.75), [put('state', 0 - STATE), put('vy', VY + STATE / 16)]),
        put('x', PX + VX), put('y', PY + VY), _reverse(),
        HATCH.change(1),
        when(HATCH.eq(0), [when(COUNT < 3, _spawn_hatch(), else_=[HATCH.set(-16)])]),
        when(HATCH.eq(82), [HATCH.set(-180)]),
        put('frame', (HATCH > 0) + (HATCH > 4) - (HATCH > 73) - (HATCH > 77)),
    ]


def _body():
    return [
        when(LIVE, [
            # loc_7F10E allocates bumper 1 and, if Player_2 exists, bumper 2 once at fight start
            when(L.dez_slots.length.eq(0), [
                *_alloc_after(0, BODY + BUMPER),
                when(V.s3k_sidekick > 0, _alloc_after(0, BODY + BUMPER + 1)),
            ]),
            # dez_events counts this tick before the shell takes its step
            when(V.dez_time < 194, [
                put('x', 0x3510), put('y', -0x1FF - V.dez_time), put('state', 1),
                put('vx', 1), put('vy', -0.75), HATCH.set(-180),
            ], else_=_swing()),
            X.set(PX), Y.set(PY), put('visible', SHOWN),
            # sub_7FB92 runs on the parent one tick after a mine sets the shell's hit bit
            when(V.dez_impact, [
                V.dez_impact.set(0), HP.change(-1),
                # the $20 count spends its first step on the hit itself. cooldown keeps its parity for the flash
                when(HP.eq(0), [
                    put('state', BROKEN), put('timer', 63),
                    *_start_blasts(0, SHELL_BLASTS, *_pixel(), 3 * 31),
                ], else_=[
                    V.dez_hurt.set(31), put('cooldown', 32), broadcast('sfx_boss_hit'),
                ]),
            ]),
        ], else_=_wreck()),
    ]


def _pixel():
    return floor(PX), 0 - floor(0 - PY)


def _wreck():
    # Wait_NewDelay ends 64 drawn ticks without a draw. MoveSprite_LightGravity drops the shell from the tick after
    return [
        when(STATE.eq(OPENING) & (DOOR < 64), [
            DOOR.change(1),
            # loc_7F266 bursts at the door on the tick loc_7F79C breaks the console beside it
            when(DOOR.eq(1), [
                *_start_blasts(0, SHELL_BLASTS, 0x35D0, -0x328, 3 * 31),
                *_start_blasts(0, MINE_BLASTS, 0x3600, -0x32C, 3 * 3),
            ]),
        ]),
        when(STATE.eq(LANDED), [put('state', SPENT)]),
        when(STATE.eq(DROPPING), [
            put('y', PY + VY), put('vy', VY - 32 / 256), put('visible', SHOWN),
            when(~(floor(0 - PY) < 0x318), _crash()),
        ]),
        when(STATE.eq(BROKEN), [
            put('timer', AGE - 1),
            when(AGE < 0, [put('state', DROPPING), put('vx', 0), put('vy', 0), put('visible', 0)]),
        ]),
    ]


def _crash():
    # loc_7F234 sends a trail of blasts each way, throws six pieces up & bursts, in that slot order
    x, y = _pixel()
    parts = [
        put('visible', 0), put('state', LANDED),
        *_start_blasts(0, TRAIL_RIGHT, x, y - 0x38, 4), *_start_blasts(0, TRAIL_LEFT, x, y - 0x38, 2),
    ]
    for i in range(6):
        row = BODY + SPIKE + i
        # Obj_VelocityIndex pairs them off left & right at 2, 3 & 2 px, but the last goes straight up
        speed = (2 * (i % 2) - 1) * (2 + (i // 2 == 1)) if i < 5 else 0
        parts.extend([
            put('active', 1, row), put('state', DEBRIS, row), put('timer', -1, row), put('frame', 34 + i, row),
            put('flip_y', 1, row), put('x', x, row), put('y', y, row),
            put('vx', speed, row), put('vy', 2, row),
            *_alloc_after(0, row),
        ])
    return [*parts, *_start_blasts(0, SHELL_BLASTS, x, y, 3 * 31)]


def _aim():
    # sub_8622C measures from down toward the right in screen coordinates, using the smaller/larger axis ratio
    dx, dy, angle = V.obj_ax, V.obj_ay, V.obj_phase
    return [
        dx.set(floor(V.player_x)), dy.set(floor(0 - V.player_y)),
        when(get('range').eq(2), [dx.set(floor(V.s3k_p2_player_x)), dy.set(floor(0 - V.s3k_p2_player_y))]),
        dx.change(0 - X), dy.change(0 - floor(0 - Y)),
        angle.set(0),
        when(abs_(dx) > abs_(dy), [angle.set(64 - floor(abs_(dy) * 32 / abs_(dx)))], else_=[
            when(~dy.eq(0), [angle.set(floor(abs_(dx) * 32 / abs_(dy)))]),
        ]),
        when(dy < 0, [angle.set(128 - angle)]),
        when(dx < 0, [angle.set((256 - angle) % 256)]),
        when(OPEN & ((angle + 48) % 256 < 96), [angle.set(48 + 160 * (angle > 127))]),
        put('state', angle),
    ]


def _bumper(view):
    # loc_7F344 keeps processing an allocated second bumper even while Tails flies in or waits off screen
    angle, step = V.obj_phase, V.obj_ax
    return [
        when(VX.eq(0), [
            *_aim(),
            step.set(angle % 64), when((angle % 128) > 63, [step.set(63 - step)]),
            put('x', X + (1 - 2 * (angle > 127)) * L.dez_orbit[step + 1]),
            put('y', 0 - floor(0 - Y) - (1 - 2 * ((angle + 64) % 256 > 127)) * L.dez_orbit[64 - step]),
            put('frame', L.dez_bumper_frame[angle % 128 + 1]), put('flip_y', 1 - 2 * (angle > 127)),
            put('visible', SHOWN),
            _resolve(_launch()),
            # Child_DrawTouch_Sprite_FlickerMove drops them apart from the tick the shell breaks
            when(HP.eq(0), [put('vx', (4 * get('range') - 6) * FACE), put('vy', 2), put('timer', 0)],
                 else_=[L.dez_touch.append(V.obj_i)]),
        ], else_=_tumble(view)),
        put('contact_face', 0),
    ]


def _tumble(view):
    # Obj_FlickerMove checks the delete window before alternating draws
    return [
        put('x', PX + VX), put('y', PY + VY), put('vy', VY - 56 / 256), put('timer', AGE + 1),
        when(_outside(), [
            put('visible', 0), put('vx', 0), L.dez_slots.replace(V.dez_slot_i, -1),
        ], else_=[put('visible', (V.opt_flash | flicker(view, AGE).eq(0)) * SHOWN)]),
    ]


def _launch():
    angle = STATE + V.stage_ticks % 4 - 2
    return [
        V.vx.set(L.dez_lift_sine[angle % 256 + 1] / 32),
        V.vy.set((0 - V.s3k_gravity) * L.dez_lift_sine[(angle + 64) % 256 + 1] / 32),
        V.grounded.set(0), V.obj_standing.set(0), V.s3k_push_side.set(0), V.s3k_jumping.set(0),
        V.jump_cut_possible.set(0), V.coyote_ticks.set(0),
        # an air move left running would steer over the launch next tick. a held drop dash keeps its charge
        V.homing_active.set(0), V.stomp_active.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0),
        V.air_boost_ticks.set(0), *clear_shield_action(),
        when(V.player_pose.eq('push'), [V.player_pose.set('fall')]), broadcast('sfx_bumper'),
    ]


def _jet():
    # loc_7F64A allocates the guide after itself on its first tick. Go_Delete_Sprite frees its slot next tick
    offset = V.obj_ay
    return [
        when(STATE.eq(1), [
            put('state', 2), *_alloc_after(V.dez_slot_i, BODY + GUIDE),
            when(LIVE, [
                put('x', X), put('y', 0 - floor(0 - Y) - 20), put('frame', 22),
                put('visible', SHOWN), L.dez_touch.append(V.obj_i),
            ], else_=[put('state', 0), put('visible', 0), L.dez_slots.replace(V.dez_slot_i, -1)]),
        ], else_=[
            when(LIVE & OPEN, [
                offset.set(20),
                when(HATCH > 8, [offset.change(floor((HATCH - 7) / 2))]),
                when(HATCH > 24, [offset.set(28)]),
                when(HATCH > 31, [offset.change(0 - floor((HATCH - 30) / 2))]),
                put('x', X), put('y', 0 - floor(0 - Y) - offset),
                put('frame', L.dez_jet_frame[HATCH % L.dez_jet_frame.length + 1]),
                put('visible', ~get('frame').eq(30) * SHOWN),
                when((HATCH < 9) | (HATCH > 31), [L.dez_touch.append(V.obj_i)]),
            ], else_=[put('state', 0), put('visible', 0), L.dez_slots.replace(V.dez_slot_i, -1)]),
        ]),
    ]


def _guide():
    return [when(LIVE & (get('state', BODY + JET) > 0), [
        put('visible', SHOWN), put('x', X), put('y', get('y', BODY + JET)),
    ], else_=[put('visible', 0), L.dez_slots.replace(V.dez_slot_i, -1)])]


def _drop(view):
    # loc_7F3C4 follows the hatch for 16 ticks then tracks only x through the first eight gravity steps
    return [
        put('timer', AGE + 1),
        when(AGE < 25, [
            put('x', X), put('y', 0 - floor(0 - Y) - 12),
            when(AGE > 8, [put('y', PY - floor((AGE - 7) / 2))]),
        ], else_=[
            when(AGE < 33, [put('x', X)]),
            when(AGE.eq(32), [broadcast('sfx_mushroom_bounce')]),
            when(~V.opt_flash, [put('visible', (1 - flicker(view, V.stage_ticks)) * SHOWN)]),
            *_accelerate(),
            when(_landed(), [
                *_land(), call('s3k_random_number'), put('vx', 0.5 - (V.s3k_rng_word % 256 > 127)),
                put('timer', 600),
            ]),
        ]),
    ]


def _accelerate():
    return [put('vy', VY - V.s3k_gravity * (56 / 256)), put('y', PY + VY)]


def _landed():
    return ((VY > 0) & (floor(0 - PY) < CEILING)) | (~(VY > 0) & (floor(0 - PY) > FLOOR))


def _land():
    # the word correction leaves the subpixel part of y intact
    return [
        put('y', PY + floor(0 - PY) - FLOOR + (FLOOR - CEILING) * (VY > 0)),
        put('state', REST), put('vy', 0),
    ]


def _spikes_exposed():
    return FACE.eq(1).eq(PY < -704)


def _move_mine():
    return [
        when(STATE.eq(REST), [
            when(_spikes_exposed(), [
                put('x', PX + VX), _reverse(),
                put('range', (get('range') + 1) % 8), put('frame', 17 + (get('range') > 0) * (get('range') < 5)),
            ]),
        ], else_=[
            when(STATE.eq(KICK), [
                when(get('cooldown').eq(1), [put('flip_y', 0 - FACE)]),
                put('x', PX + VX), _reverse(),
            ]),
            *_accelerate(),
        ]),
    ]


def _blast(c):
    # sub_83E84 scatters the explosion only once it has a slot. a full reserve takes no slot & no random number
    first, count = _blast_slots(c)
    slot, high = V.obj_projectile_slot, V.obj_ax
    span = 32 + 32 * OCCUPANT.eq(SHELL_BLASTS)
    return [
        *free_slot_search(first, count),
        when(slot > 0, [
            *_alloc_after(SLOT, slot), L.dez_slot_timer.replace(V.dez_alloc_at, 22),
            high.set(floor(V.s3k_rng_seed / 65536)),
            when((V.s3k_rng_seed % 65536).eq(0), [high.set(RANDOM_RESEED // 65536)]),
            call('s3k_random_number'),
            put('active', 1, slot), put('state', 5, slot), put('frame', 0, slot),
            put('vx', 0, slot), put('vy', 0, slot), put('flip', 1, slot),
            put('x', L.dez_slot_x[SLOT] + V.s3k_rng_word % span - span / 2, slot),
            put('y', L.dez_slot_y[SLOT] - high % span + span / 2, slot),
            # effects already ticked, so the row has 22 draws left with this one
            put('timer', 22, slot), broadcast('sfx_explode'),
            # a row that ended this tick or the last must not slide here from its old place
            L.hfr_prev_tick.replace(slot, -1) if c['view']['interpolated'] else [],
        ]),
    ]


def _run_blasts():
    # Obj_BossExpControl1 blasts every third tick from its first. a trail blasts every fourth, then moves 2 px
    x, y = L.dez_slot_x[SLOT], L.dez_slot_y[SLOT]
    return [
        when(V.obj_i.eq(LEAVING), [L.dez_slots.replace(SLOT, 0), stop('this script')]),
        when(V.obj_i > TRAIL_RIGHT, [
            when(WAIT.eq(0), [L.dez_slots.replace(SLOT, LEAVING)], else_=[
                when((WAIT % 3).eq(0), [call('dez_blast')]), L.dez_slot_timer.replace(SLOT, WAIT - 1),
            ]),
            stop('this script'),
        ]),
        L.dez_slot_timer.replace(SLOT, WAIT - 1),
        when(WAIT < 0, [L.dez_slot_timer.replace(SLOT, 3), call('dez_blast')]),
        when(OCCUPANT.eq(TRAIL_UP), [
            L.dez_slot_y.replace(SLOT, y + 2),
            when(y > -0x240, [L.dez_slots.replace(SLOT, 0)]),
        ], else_=[
            L.dez_slot_x.replace(SLOT, x + 2 - 4 * OCCUPANT.eq(TRAIL_LEFT)),
            when(~(x < 0x35D0), [L.dez_slot_x.replace(SLOT, 0x35D0), put('state', OPENING, BODY)]),
            when(~(x > 0x3450), [L.dez_slot_x.replace(SLOT, 0x3450)]),
            when(x.eq(0x35D0) | x.eq(0x3450), [L.dez_slots.replace(SLOT, TRAIL_UP)]),
        ]),
    ]


def _scatter():
    offsets = read_table('zones/death-egg/assets/tables/gravity.json', 'offsets', list, 6)
    speeds = read_table('zones/death-egg/assets/tables/gravity.json', 'velocity', list, 6)
    parts = []
    for k in range(3):
        i = 2 * k
        # draw from any free spike row so a burst mine's own row can be reused while its fragments live
        parts.extend([
            V.obj_j.set(0), V.obj_phase.set(BODY + SPIKE),
            repeat(SPIKES, [
                when(V.obj_j.eq(0) & get('active', V.obj_phase).eq(0), [V.obj_j.set(V.obj_phase)]),
                V.obj_phase.change(1),
            ]),
            when(V.obj_j > 0, [
                put('active', 1, V.obj_j), put('state', 1, V.obj_j), put('flip_y', FACE, V.obj_j),
                put('x', floor(PX) + offsets[i], V.obj_j),
                put('y', 0 - floor(0 - PY) - FACE * offsets[i + 1], V.obj_j),
                put('vx', speeds[i] / 256, V.obj_j), put('vy', FACE * (-speeds[i + 1] / 256), V.obj_j),
                put('frame', 32 + (k - 1) * FACE, V.obj_j),
                *_alloc_after(V.dez_slot_i, V.obj_j),
            ]),
        ])
    return parts


def _outside():
    # Obj_FlickerMove and Sprite_CheckDeleteTouchXY share this window
    left = floor((V.camera_native_x - 160 - 128) / 128)
    column = floor(PX / 128) - left
    height = floor(0 - PY) - floor(0 - V.camera_native_y) + 240
    return (column < 0) | (column > 5) | (height < 0) | (height > 512)


def _debris(view):
    # loc_7F7CE draws once in place before Obj_FlickerMove takes over
    return [when(AGE < 0, [put('timer', 0), put('visible', SHOWN)], else_=_tumble(view))]


def _fragment():
    # loc_7F60A waits a tick undrawn. loc_7F62E deletes immediately on defeat or via Go_Delete_Sprite off screen
    return [
        when(STATE.eq(1), [put('state', 2), put('visible', 0)], else_=[
            put('x', PX + VX), put('y', PY + VY),
            when(~LIVE, [
                put('active', 0), put('visible', 0), L.dez_slots.replace(V.dez_slot_i, 0),
            ], else_=[
                when(_outside(), [
                    put('active', 0), put('visible', 0), L.dez_slots.replace(V.dez_slot_i, -1),
                ], else_=[put('visible', SHOWN), L.dez_touch.append(V.obj_i)]),
            ]),
        ]),
    ]


def _mine(view):
    # Wait_Draw draws through the tick $2E underflows (AGE == 0) before Delete_Current_Sprite frees the slot.
    # at defeat, held/lowering mines (AGE < 24, Child_Draw_Sprite) delete silently; falling ones (loc_7F43E) land first.
    return [
        when(STATE.eq(GONE), [
            put('state', 0), put('visible', 0), L.dez_slots.replace(V.dez_slot_i, 0),
        ], else_=[
            when(STATE > FUSE, [
                put('visible', SHOWN), put('timer', AGE - 1),
                when(AGE.eq(0), [when(STATE.eq(BURST), _scatter()), put('state', GONE)]),
            ], else_=[when(STATE.eq(DROP), [
                when(~LIVE & (AGE < 24), [
                    put('state', 0), put('visible', 0), COUNT.change(-1), L.dez_slots.replace(V.dez_slot_i, -1),
                ], else_=[put('visible', SHOWN), *_drop(view)]),
            ], else_=[when(STATE > 0, [put('visible', SHOWN), call('dez_check_mine')])])]),
        ]),
    ]


def _mine_contact():
    # immunity alone never substitutes for anim 2. only the flying mine also accepts a charging spin dash
    ball = V.rolling | (~V.grounded & (V.homing_active | (CONTACT > 2)))
    dx = floor(PX) - floor(V.player_x)
    below = floor(0 - V.player_y) > floor(0 - PY)
    kick = [
        put('state', KICK), put('cooldown', 8), put('contact_tick', 8),
        put('vx', 2 - 4 * (V.vx < 0)), put('vy', abs_(V.ground_speed)),
        when(VY < 5, [put('vy', 5)]), put('vy', (0 - FACE) * VY),
    ]
    bounce = [
        call('dez_break_mine'), call('physics_enemy_hit'), V.rolling.set(1), V.grounded.set(0),
        V.vy.set(3 * V.s3k_gravity), V.player_pose.set('roll'),
    ]
    spikes = when(V.grounded & V.rolling, [
        when((dx < 0).eq(V.vx < 0), [V.vx.set(0 - V.vx), V.ground_speed.set(0 - V.ground_speed)]),
    ], else_=damage())
    flying = when(PROTECTED > 0, [put('contact_tick', PROTECTED - 1)], else_=[
        when(all_(ball | (V.spin_charge > 0), abs_(dx) < 16, below.eq(FACE.eq(1))), [
            call('dez_break_mine'), *boss_rebound(sound=False),
        ], else_=damage()),
    ])
    return [
        when(CONTACT > 2, [V.hit_request.set(V.obj_i)]),
        when(STATE.eq(REST), [
            when(_spikes_exposed(), [spikes], else_=[when(ball, [when(V.grounded, kick, else_=bounce)], else_=damage())]),
        ], else_=[flying]),
        V.hit_request.set(0),
    ]


def _explode(state):
    return [
        put('state', state), put('timer', 8), COUNT.change(-1), put('cooldown', 0),
        *_start_blasts(SLOT, MINE_BLASTS, *_pixel(), 3 * 3),
    ]


def _resolve(action):
    # Check_PlayerCollision reads one player after both passes. the second pass overwrites the first
    second = (CONTACT % 2).eq(0)
    return when(CONTACT > 0, [
        when(second, [call('s3k_p2_enter')]),
        # a kill records the kind that dealt it, not the last row the contact pass read
        when(V.s3k_dead.eq(0), [call('s3k_object_delta'), action]),
        when(V.s3k_p2_pass, [call('s3k_p2_leave')]),
    ])


def _check_mine():
    # sub_7FB4E tests the shell centre inside the mine's half-open rectangle after contact and landing
    dx, dy = floor(X) - floor(PX), floor(0 - Y) - floor(0 - PY)
    ready = V.dez_hurt.eq(0) & V.dez_impact.eq(0)
    return [
        when(STATE.eq(FUSE), [
            put('timer', AGE - 1), when(AGE.eq(0), [call('dez_burst_mine')]),
        ], else_=[
            *_move_mine(), _resolve(_mine_contact()),
            when(STATE.eq(REST), [
                when(((PY + 704) * V.s3k_gravity > 0), [put('state', FALL), put('contact_tick', 0)]),
                put('timer', AGE - 1), when(AGE.eq(0), [put('state', FUSE), put('timer', 32)]),
            ], else_=[when((STATE.eq(FALL) | STATE.eq(KICK)) & _landed(), [
                # loc_7F592 lands on the smooth side at full speed. only exposed spikes slow the crawl
                when(STATE.eq(KICK) & _spikes_exposed(), [put('vx', VX / 4)]), *_land(), put('cooldown', 0),
            ])]),
        ]),
        put('contact_face', 0),
        when(STATE < BURST, [when(LIVE, [
            when(all_(ready, ~(dx < -40), dx < 40, ~(dy < -40), dy < 40), [
                when((VY > 0).eq(FACE.eq(1)), [V.dez_impact.set(1)]), call('dez_burst_mine'),
            ]),
        ], else_=[call('dez_break_mine')])]),
        when(STATE < BURST, [L.dez_touch.append(V.obj_i)]),
    ]


def _run(c):
    # Process_Sprites clears Collision_response_list, then walks Dynamic_object_RAM in ascending slot order
    return [
        L.dez_touch.clear(),
        V.obj_i.set(BODY), call('dez_move_machine'),
        V.dez_slot_i.set(1),
        until(V.dez_slot_i > L.dez_slots.length, [
            V.obj_i.set(L.dez_slots[V.dez_slot_i]),
            when(V.obj_i < 0, [call('dez_run_blasts')], else_=[
                # Delete_Current_Sprite frees an explosion's slot on the tick after its 22nd draw
                when(_is_blast(c), [
                    when(WAIT.eq(0), [L.dez_slots.replace(SLOT, 0)], else_=[L.dez_slot_timer.replace(SLOT, WAIT - 1)]),
                ], else_=[
                    when((V.obj_i > BODY) & (V.obj_i < BODY + PARTS_END), [
                        when(V.obj_i < BODY + MINE, [call('dez_track_player')], else_=[
                            when(V.obj_i < BODY + JET, [call('dez_move_mine')], else_=[
                                when(V.obj_i.eq(BODY + JET), _jet(), else_=[
                                    when(V.obj_i.eq(BODY + GUIDE), _guide(), else_=[
                                        when(STATE.eq(DEBRIS), _debris(c['view']), else_=_fragment()),
                                    ]),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
            V.dez_slot_i.change(1),
        ]),
        until(L.dez_slots.length.eq(0) | ~L.dez_slots[L.dez_slots.length].eq(0), [
            *[slots.remove(slots.length) for slots in SLOT_LISTS],
        ]),
    ]


def _touch(c):
    # Touch_Loop walks Collision_response_list in slot order & ends at the first overlap, even if harmless.
    # Sonic, Tails & Knuckles hurt routines (loc_122BE, loc_1569C, loc_17BB6) skip TouchResponse through landing.
    clear_hurt = ~V.hurt_active & (
        ((V.s3k_p2_pass.eq(0) & V.dez_p1_hurt_at.eq(0)) | (V.s3k_p2_pass.eq(1) & V.dez_p2_hurt_at.eq(0)))
        if c['chars'] else V.dez_p1_hurt_at.eq(0)
    )
    open_ = all_(touchable(c), ~V.s3k_player_hold, ~V.obj_controlled, clear_hurt, LIVE)
    # Touch_Width and Touch_Height include both edges. use the engine's player contact box
    touched = all_(~(abs_(floor(PX) - floor(V.player_x)) > get('width') + 8),
                   ~(abs_(floor(0 - PY) - floor(0 - V.player_y)) > get('top') + 11))
    note = put('contact_face', 1 + V.s3k_p2_pass + 2 * hit_request())
    hurt = [call('s3k_object_delta'), *damage()]
    # the contact pass goes on with the shell's own row
    leave = [V.obj_i.set(BODY), call('s3k_object_delta'), stop('this script')]
    # jet ($9C) and spike ($98) hurt directly; bumper ($D7) and mine ($C6) record a special touch
    harmful = V.obj_i.eq(BODY + JET) | (V.obj_i > BODY + GUIDE)
    return [when(open_, [
        V.obj_j.set(1), repeat(L.dez_touch.length, [
            V.obj_i.set(L.dez_touch[V.obj_j]),
            when(touched, [when(harmful, hurt, else_=[note]), *leave]),
            V.obj_j.change(1),
        ]),
        V.obj_i.set(BODY),
    ])]


def _show(c):
    # sprites stamp from back to front. Draw_Sprite leaves the first part queued at a priority in front.
    # walk dez_slots backwards for $280 mines & fragments, grouping consecutive y-flip orientations into
    # pass runs 4.. (even = upright / palette 0, odd = flipped mine / palette 1) so flipped mines interleave.
    seen = on_screen(c, 80, 70)
    shown = get('visible').eq(SHOWN) & seen
    is_rear = all_(V.obj_i > BODY + 2, V.obj_i < BODY + PARTS_END,
                   (V.obj_i < BODY + JET) | (V.obj_i > BODY + GUIDE))
    flipped_mine = (V.obj_i < BODY + JET) & get('flip_y').eq(-1)
    # the object pass listed the explosions by effect row. $000 needs their slot order too, among the debris
    relist = [
        when(L.obj_slots.index_of(V.obj_i) > 0, [L.obj_slots.remove(L.obj_slots.index_of(V.obj_i))]),
        when(all_(get('active') > 0, STATE.eq(5), seen), [L.obj_slots.append(V.obj_i)]),
    ]
    front = [(JET, 2), (0, 1), (BUMPER, 2)]
    return [
        V.dez_rear_start.set(0), V.dez_rear_end.set(0),
        V.obj_j.set(L.dez_slots.length), repeat(L.dez_slots.length, [
            V.obj_i.set(L.dez_slots[V.obj_j]),
            when(_is_blast(c), relist, else_=[when(is_rear, [when(shown, [
                when(STATE.eq(DEBRIS), [put('dx', FRONT)], else_=[
                    when(V.dez_rear_end.eq(0), [
                        V.dez_rear_start.set(4 + flipped_mine), V.dez_rear_end.set(V.dez_rear_start),
                    ], else_=[
                        when(~(V.dez_rear_end % 2).eq(flipped_mine), [V.dez_rear_end.change(1)]),
                    ]),
                    put('dx', V.dez_rear_end),
                ]),
                L.obj_slots.append(V.obj_i),
            ])])]),
            V.obj_j.change(-1),
        ]),
        *[[V.obj_i.set(BODY + first + count - 1), repeat(count, [
            when(shown, [L.obj_slots.append(V.obj_i)]), V.obj_i.change(-1),
        ])] for first, count in front],
    ]


def procedures(c):
    if not c['has'](2):
        return []
    return [
        procedure('dez_alloc_slot', _alloc(), label='allocate a gravity machine slot',
                  comment='Scan strictly after the caller slot for a free slot, matching AllocateObjectAfterCurrent. '
                          'The slot number then holds the slot it took.'),
        procedure('dez_move_machine', _body(), label='swing the gravity machine',
                  comment='Descend for 192 steps. Wait 180 between openings, or retry in 16 if three mines are out. '
                          'The shell takes a hit on its next turn. Once broken it hangs for 64 ticks, drops to the '
                          'floor and bursts, then waits for its trail to reach the door.'),
        procedure('dez_track_player', _bumper(c['view']), label='aim the bumper',
                  comment='Each bumper follows one player, even during Tails catch-up. Leave the opening clear until '
                          'the mine hatch closes. The bumpers fall away when the shell breaks.'),
        procedure('dez_blast', _blast(c), label='scatter an explosion',
                  comment='Take a row from the machine explosion reserve and pick the random offset on this slot '
                          'turn, so a mine landing in an earlier slot draws its number first. With no reserve row '
                          'free, take neither a slot nor a random number.'),
        procedure('dez_run_blasts', _run_blasts(), label='run a blast controller or trail',
                  comment='A mine blasts 3 times and the shell 31 times, three ticks apart. The trails blast along the '
                          'floor and up the walls. The right one opens the door.'),
        procedure('dez_break_mine', _explode(BREAK), label='break the mine'),
        procedure('dez_burst_mine', _explode(BURST), label='arm the loose spikes'),
        procedure('dez_check_mine', _check_mine(), label='check the mine against the player and shell',
                  comment='Count 600 ticks on a surface, then pause for 32. A timeout or shell impact releases '
                          'three spikes eight ticks later. A player breaking the mine leaves no spikes. '
                          'Player 2 wins a tie, even when immune.'),
        procedure('dez_move_mine', _mine(c['view']), label='move the gravity mine',
                  comment='Only a kick turns the spikes over. Keep the crawl speed while falling straight across '
                          'the room. The first eight contacts after a kick are safe. Wait_Draw draws one extra tick '
                          'before freeing the slot.'),
        procedure('dez_run_machine', _run(c), label='run the gravity machine and its parts',
                  comment='Both players have moved and touched the previous tick list by now. Walk the dynamic slots '
                          'in allocation order and rebuild the next tick contact list. A lethal hit freezes them '
                          'starting on the next tick.'),
        procedure('dez_touch_machine', _touch(c), label='touch the gravity machine',
                  comment='Walk the previous tick contact list in dynamic slot order. Hurt players skip TouchResponse, '
                          'and a player meets only the first overlapping part.'),
        procedure('dez_show_machine', _show(c), label='draw the gravity machine',
                  comment='From back to front: $280 mines and spikes in reverse slot order across interleaved y-flip '
                          'passes, then the flame and its guide, the shell, then the bumpers. Explosions and debris '
                          'go over both players, also in reverse slot order.'),
    ]


def motion(c):
    # the parts wait for both players. game.py runs them from this row. save pre-tick hurt flags for TouchResponse
    p2_hurt = [V.dez_p2_hurt_at.set(V.s3k_p2_hurt_active)] if c['chars'] else []
    return [c['onKind']('gravity-boss', [
        BODY.set(V.obj_i),
        V.dez_p1_hurt_at.set(V.hurt_active), *p2_hurt,
        when(all_(LIVE, V.s3k_dead.eq(0), (V.stage_ticks % 64).eq(0)), [broadcast('sfx_wave_hover')]),
    ])]


def contact(c):
    return [c['onKind']('gravity-boss', [call('dez_touch_machine')])]


def flash_rows(c):
    row = next((i for i, row in enumerate(c['rows'], 1) if row['kind'] == 'gravity-boss'), None)
    return {'gravity-boss': row} if row else {}


# sub_7FB92 lights the palette line that every part shares. art w/o a lit twin keeps its own costume
def flash_name(name, *, kind, flash, flash_of, **_):
    return flash_of.get(name, name) if flash.get(kind) else name


def show(c):
    return when((BODY > 0) & V.s3k_act.eq(2), [call('dez_show_machine')]) if c['has'](2) else []
