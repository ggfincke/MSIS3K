# zones/lava-reef/bosses/encounters.py
# alternate the guns and hand and drive mines back to the submarine on the lava current

from engine.core.animate import RANDOM_RESEED
from engine.core.blocks import L, V, abs_, broadcast, call, floor, repeat, sin, when
from engine.core.tables import read_table
from engine.objects.rows import all_, any_, damage, get, near, put
from engine.objects.terrain import FLOOR, object_sensor
from engine.player import sidekick
from engine.player.characters import P1, P2
from zones.lava_reef.events.chase import CYCLE, PHASE, SIDE, TICKS, missile_tick
from zones.lava_reef.objects import hazards
from zones.lava_reef.objects.machinery import INDEX, STATE, SUB, TIMER, X, Y, sine
from zones.lava_reef.world.world import TARGETS, lava_surface, lava_top

# loc_79858..loc_7995E: 35 rise, 664 active, 128 drain (hull still surfaced), 64 sink, 64 submerged
SUB_LIVE = PHASE.eq(3) & (TICKS > 120) & (CYCLE < 891)
SURFACED = PHASE.eq(3) & (TICKS > 120) & (CYCLE < 827)
FLOWING = PHASE.eq(3) & (TICKS > 120) & (CYCLE > 34) & (CYCLE < 827)
BOSS_LOCKED = (PHASE > 2) | (PHASE.eq(2) & (V.lrz_armed > 0))
# loc_59C8C/loc_59D24/loc_59D66 keep the sloped surface active in arena mode until Events_bg+$0A reaches 0
SLOPED = (PHASE.eq(2) & (V.lrz_armed > 0)) | PHASE.eq(3) | (PHASE.eq(4) & ~V.lrz_current.eq(0))
HULL_X = 0xAA0 + SIDE * 112


def _hittable(gun):
    ready = TIMER.eq(0) if gun else V.lrz_immune.eq(0)
    return PHASE.eq(1) & ready & get('is_target').eq(1)


def _hit(gun):
    if gun:
        return [
            broadcast('sfx_boss_hit'), put('state', STATE + 1), put('is_target', 0),
            when(STATE.eq(4), [
                put('visible', 0), V.lrz_hits.change(1),
                # sub_78b46 returns into loc_78d40 once more on the next tick, renewing the 32-tick wait
                when(V.lrz_hits.eq(2) & (TICKS < 432), [TICKS.set(319 + 80 * (TICKS > 351))]),
                V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            ], else_=[put('timer', 32)]),
        ]
    return [
        V.lrz_immune.set(32), broadcast('sfx_boss_hit'),
        when(V.obj_boss_hp > 0, [
            V.obj_boss_hp.change(-1),
            when(V.obj_boss_hp.eq(0) & V.lrz_boss_awarded.eq(0), [
                V.lrz_boss_awarded.set(1), V.score.change(1000),
            ]),
        ]),
    ]


def birds(c):
    return {kind: {'vulnerable': _hittable(kind == 'gun'), 'hit': _hit(kind == 'gun')} for kind in ('hand', 'gun')}


def _swing():
    # Swing_UpAndDown: +-0.0625/tick between -0.75 and +0.75, holding 1 tick on each reversal
    return [
        when(get('contact_face').eq(0), [
            put('vy', get('vy') + 0.0625),
            when(~(get('vy') < 0.75), [put('contact_face', 1), put('vy', get('vy') - 0.0625)]),
        ], else_=[
            put('vy', get('vy') - 0.0625),
            when(~(get('vy') > -0.75), [put('contact_face', 0), put('vy', get('vy') + 0.0625)]),
        ]),
        put('y', get('y') + get('vy')),
    ]


def _arm():
    # loc_78606..loc_78768: 54 rise, 192 Swing_UpAndDown, 32 still hold, 3 slam, 96 closed fist solid, then retract
    clock = TICKS - 432
    track_x = [
        when((clock % 16).eq(0), [
            put('vx', 2 * ((V.player_x > get('x') + 8) - (V.player_x < get('x') - 8))),
        ]),
        put('x', get('x') + get('vx')),
    ]
    fist_solid = PHASE.eq(1) & (clock > 281) & (clock < 378)
    return [
        put('visible', 1 * (PHASE.eq(1) & (clock > -1))),
        put('is_target', 1 * (get('visible') & (clock > 280) & (clock < 386))),
        put('is_solid', 1 * fist_solid), put('is_platform', 1 * fist_solid),
        when(~fist_solid, _displace()),
        when(get('visible'), [
            when(clock.eq(0), [
                put('x', X), put('y', Y), put('vx', 0), put('vy', 0), put('frame', 5),
                V.obj_new_x.set(X), V.obj_new_y.set(Y), broadcast('sfx_boss_hand'),
            ], else_=[
                when(clock < 55, [
                    *track_x, put('y', Y + clock * 4),
                    put('frame', 5 - (clock > 6) - (clock > 8) - (clock > 11) - (clock > 15)),
                    when(clock.eq(54), [put('y', -0x7A8), put('vy', -0.75), put('contact_face', 0)]),
                ], else_=[
                    when(clock < 247, [
                        *_swing(), *track_x, put('frame', 1),
                    ], else_=[
                        when(clock < 279, [put('frame', 1)], else_=[
                            when(clock < 282, [
                                put('y', get('y') - 4),
                                put('frame', 3 + (clock > 279) + (clock > 280)),
                                when(clock.eq(281), [V.lrz_shake.set(20), broadcast('sfx_thump_boss')]),
                            ], else_=[
                                when(clock < 378, [put('frame', 5)], else_=[
                                    put('y', get('y') - 4),
                                    when(get('y') < Y, [put('y', Y)]),
                                    put('frame', 4 - (clock > 381) - (clock > 385) - (clock > 389)),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
        ]),
    ]


def _gun():
    # loc_7897a checks $38 bit 2 (loc_788cc at 464), not bit 3 (loc_785ea at 352), so sub_78cf4 runs on ticks 1..464.
    # motion precedes contacts here, so the next pass sees 31.
    running = V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0) & V.s3k_ring_hold.eq(0)
    live = PHASE.eq(1) & (STATE < 4)
    recovering = live & (TICKS > 0) & (TICKS < 465)
    # loc_788a4 arms the base at 352. loc_78890 lowers the whole chain two pixels on each of the next 112 ticks
    descent = 2 * (TICKS - 352) * (TICKS > 352) - 2 * (TICKS - 464) * (TICKS > 464)
    return [
        put('visible', 1 * recovering),
        when(recovering & running & (TIMER > 0), [put('timer', TIMER - 1)]).note(
            'Each gun recovers on its own through retraction. Wait 32 active ticks before either player or a bird '
            'can hit it again.',
            alias='lrz-gun-recovery',
        ),
        # loc_7897a first queues collision after both players have run on tick 1
        put('is_target', 1 * (get('visible') & (TICKS > 1) & TIMER.eq(0))), put('flip', 0 - INDEX),
        put('frame', 6 + (floor(TICKS / 8) % 2)),
        put('y', -0x768 + 24 * sin(TICKS * 2 + INDEX * 90) - descent),
        put('x', X - INDEX * 32 * sin(TICKS)),
    ]


def _link():
    gun = V.obj_i - INDEX
    return [
        put('visible', get('visible', gun)),
        put('x', get('x', gun) + (X - get('x', gun)) * INDEX / 11 + 6 * sin(TICKS * 3 + INDEX * 16)),
        put('y', get('y', gun) - 16 * INDEX),
    ]


def _shot():
    # loc_7895A staggers the right gun ($DF = 224) 96 ticks after the left gun ($7F = 128).
    # loc_78A02 spawns at +-8 px via ChildObjDat_78D90, sets shield_reaction bit 3, moves via MoveSprite2,
    # and deletes only when Sprite_CheckDeleteTouchXY leaves the camera box (1 live, 2 deflected, 3 just spawned)
    gun = V.obj_i - INDEX
    age = TICKS - 128 - 96 * get('flip', gun).eq(-1) - (INDEX - 12) * 20
    running = V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0) & V.s3k_ring_hold.eq(0)
    return [
        # both players consume the previous collision list. a new shot draws now and can hit or deflect next tick
        when(running & STATE.eq(3), [put('state', 1)]),
        when(PHASE.eq(1) & running & age.eq(0) & get('visible', gun), [
            # createchild10 copies only the position words. native y increases downward.
            put('state', 3), put('x', floor(get('x', gun)) + 8 * get('flip', gun)),
            put('y', 0 - floor(0 - get('y', gun))),
            put('vx', get('flip', gun) * 2), put('vy', INDEX - 15), put('flip', get('flip', gun)),
            put('frame', 9), broadcast('sfx_boss_projectile'),
        ]),
        when(V.s3k_dead.eq(0) & (STATE > 0), [L.lrz_shots.append(V.obj_i)]),
        put('visible', 1 * (STATE > 0)),
    ]


def move_shots():
    # both shield passes see last tick's position. loc_78a1c then moves with the reflected velocity
    shots = L.lrz_shots
    return [
        repeat(shots.length, [
            V.obj_i.set(shots[1]), shots.remove(1),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            V.obj_ax.set(floor((floor(V.camera_native_x) - 288) / 128) * 128),
            V.obj_ay.set(floor(0 - get('y')) - floor(0 - V.camera_native_y) + 240),
            when(PHASE.eq(0) | (get('x') < V.obj_ax) | ~(get('x') < V.obj_ax + 768)
                 | (V.obj_ay < 0) | (V.obj_ay > 512), [
                put('state', 0), put('visible', 0),
                when(L.obj_slots.index_of(V.obj_i) > 0, [L.obj_slots.remove(L.obj_slots.index_of(V.obj_i))]),
            ]),
        ]).note('Boss shots fly until they leave the native delete window, even after a shield deflects them '
                'into harmless state 2.', alias='lrz-boss-shot'),
    ]


def _displace():
    return [when(player.obj_standing.eq(V.obj_i), [
        player.obj_standing.set(0), player.grounded.set(0), player.s3k_ground_attached.set(0),
    ]) for player in (P1, P2)]


def _in_native_view(x, y):
    # sub_7A040 tests unsigned [0, $140) x [0, $E0) inside the 320x224 native viewport
    dx = x - (V.camera_native_x - 160)
    dy = (0 - y) - (0 - V.camera_native_y - 112)
    return ~(dx < 0) & (dx < 320) & ~(dy < 0) & (dy < 224)


def _rendered_native(x, y):
    # Render_Sprites render_flags bit 7 for ObjDat3_7A16C (width $18, height $10) on native 320x224
    return (abs_(x - V.camera_native_x) < 184) & (abs_(y - V.camera_native_y) < 128)


def _spawn_ferry(slot, x, y, life):
    return [
        put('x', x, slot), put('y', y, slot), put('state', 1, slot), put('vx', 1, slot),
        put('contact_face', 32, slot), put('timer', life, slot), put('frame', 1, slot),
        put('visible', 1, slot), put('is_platform', 1, slot),
    ]


def _raft_spawner():
    # Obj_LRZ3Platform sub 0 spawns rising/sinking platforms into the 4 ferry slots every 384 ticks
    slot = V.obj_j
    found = V.obj_phase
    spawn_sub0 = [
        found.set(0), slot.set(V.obj_i + 3),
        repeat(4, [
            when(found.eq(0) & get('state', slot).eq(0), [found.set(slot)]),
            slot.change(1),
        ]),
        when(found > 0, _spawn_ferry(found, X, Y, 0x4FF)),
    ]
    return [
        put('visible', 0), put('is_platform', 0), put('is_solid', 0),
        when(INDEX.eq(0), [
            when(STATE.eq(0) & ~BOSS_LOCKED & _in_native_view(X, Y), [
                put('state', 1), put('timer', 0x17F),
                *_spawn_ferry(V.obj_i + 3, X, Y - 0xC0, 0x37F),
                *_spawn_ferry(V.obj_i + 4, X, Y, 0x4FF),
            ], else_=[
                when(STATE.eq(1), [
                    when(BOSS_LOCKED, [put('state', 2)], else_=[
                        put('timer', TIMER - 1),
                        when(TIMER < 0, [put('timer', 0x17F), *spawn_sub0]),
                    ]),
                ]),
            ]),
        ]),
    ]


def _raft():
    # Obj_LRZ3Platform sub 1 & 2 rise 32 ticks then sink; sub 4 stays a solid glowing block (loc_79D08)
    sub12 = [
        when(STATE.eq(0) & _in_native_view(X, Y), [
            put('state', 1), put('x', X), put('y', Y), put('contact_face', 32), put('timer', 0x4FF),
            put('frame', 1), V.obj_new_x.set(X), V.obj_new_y.set(Y),
        ]),
        when(STATE.eq(1), [
            put('contact_face', get('contact_face') - 1),
            when(get('contact_face') < 0, [put('state', 2)], else_=[
                put('y', get('y') + 0.5),
                when(BOSS_LOCKED & ~_rendered_native(get('x'), get('y')), [put('state', 5)]),
            ]),
        ]),
        when(STATE.eq(2), [
            put('y', get('y') - 0.5),
            when(SUB.eq(1), [
                when(~_rendered_native(get('x'), get('y')), [put('state', 5)]),
            ], else_=[
                put('timer', TIMER - 1),
                when((TIMER < 0) | (BOSS_LOCKED & ~_rendered_native(get('x'), get('y'))), [put('state', 5)]),
            ]),
        ]),
        put('visible', 1 * (STATE.eq(1) | STATE.eq(2))),
        put('is_platform', get('visible')), put('is_solid', 0),
        when(~get('visible'), _displace()),
    ]
    return [
        when(SUB.eq(4), [
            put('visible', 1), put('is_platform', 1), put('is_solid', 1),
            put('frame', 4 + floor(V.stage_ticks / 8) % 2),
        ], else_=[
            when(~SUB.eq(0), sub12),
        ]),
    ]


def _current():
    # loc_59FDC slopes [0xA00, 0xB40] while Events_routine_bg is $C; loc_5A07A spans [0xA00, 0xD00] flat at -0x610
    return [
        put('is_platform', 1 * (PHASE > 1)),
        when(SLOPED, [
            put('x', 0xAA0), put('width', 160), put('y', V.lrz_lava - 14),
        ], else_=[
            when(PHASE > 1, [put('x', 0xB80), put('width', 384), put('y', -0x620)]),
        ]),
        V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
        when(~get('is_platform'), _displace()),
    ]


def lava_contact_head(c):
    if not c['live']('current'):
        return []
    row = V.obj_platform_row
    return [when(c['rowIs']('current', index=row) & SLOPED, [
        V.obj_platform_top.set(lava_top(V.player_x)),
    ])]


def lava_landing(c, normal, land):
    if not c['live']('current'):
        return normal
    row = V.obj_platform_row
    # keep riders on the sloped lava top and catch feet submerged by a rising wave
    submerged = (V.player_y - V.collision_radius < V.obj_platform_top) & ~(V.vy > 0)
    riding = SLOPED & V.obj_standing.eq(row) & V.s3k_step_was_grounded & ~(V.vy > 0)
    inside = abs_(V.player_x - get('x', row)) < get('width', row) + 8
    return when(c['rowIs']('current', index=row) & (submerged | riding) & inside, [land], else_=[normal])


def _ferry():
    # loc_79D28..loc_79DEA: rise 32 ticks (1), sink (2), claimed starter to $612 (3), float on current (4)
    spacing = V.lrz_spacing
    sub = V.obj_i + 4 - INDEX
    hull = (get('visible', sub)
            & ~(get('x') - get('x', sub) < -64) & (get('x') - get('x', sub) < 64)
            & ~(get('y', sub) - get('y') < -64) & (get('y', sub) - get('y') < 64))
    claim_or_cull = when(BOSS_LOCKED, [
        when(~_rendered_native(get('x'), get('y')), [put('state', 0)], else_=[
            when(V.lrz_armed.eq(1) & (floor(0 - get('y')) < 0x613), [V.lrz_armed.set(2), put('state', 3)]),
        ]),
    ])
    return [
        put('frame', 1),
        when(get('vx').eq(1), [put('vx', 0), V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y'))]),
        when(PHASE.eq(3) & INDEX.eq(0), [spacing.change(abs_(V.lrz_drift))]),
        when(STATE.eq(0) & PHASE.eq(3) & FLOWING & ~(spacing < 128), [
            put('state', 4), spacing.set(0), put('x', 0xAA0 - SIDE * 192), put('y', lava_surface(get('x'))),
            V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
        ]),
        when(STATE.eq(4), [
            # loc_79DEA tests the hull before it moves, so riders keep the tick that carries them into range
            when(hull, [put('state', 0), broadcast('sfx_clank')], else_=[
                when(~FLOWING & ~_rendered_native(get('x'), get('y')), [put('state', 0)], else_=[
                    put('x', get('x') + V.lrz_drift), put('y', lava_surface(get('x'))),
                    when(abs_(get('x') - 0xAA0) > 192, [put('state', 0)]),
                ]),
            ]),
        ]),
        # loc_79D82 claims a starter and returns through Draw_Sprite, so loc_79DC2 (state 3) starts next tick
        when(STATE.eq(3), [
            put('y', get('y') - 0.5),
            # loc_79DC2 lands at $612, sets _unkFA88 bit 0 (armed=3) to wake loc_797C6 and floats next tick
            when(~(get('y') > -0x612), [put('y', -0x612), put('state', 4), V.lrz_armed.set(3)]),
        ]),
        when(STATE.eq(1), [
            put('contact_face', get('contact_face') - 1),
            when(get('contact_face') < 0, [put('state', 2)], else_=[put('y', get('y') + 0.5), claim_or_cull]),
        ]),
        when(STATE.eq(2), [
            put('y', get('y') - 0.5), put('timer', TIMER - 1),
            when(TIMER < 0, [put('state', 0)], else_=[claim_or_cull]),
        ]),
        put('visible', 1 * (STATE > 0)), put('is_platform', get('visible')),
        when(~get('visible'), _displace()),
    ]


def _boss_blast(radius):
    # loc_83E90 (Obj_BossExpControl1): new high word (d0.lo) offsets X in [-r, r-1], old high word offsets Y
    old_high = V.obj_ax
    span = 2 * radius
    return [
        V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, [
            old_high.set(floor(V.s3k_rng_seed / 65536)),
            when((V.s3k_rng_seed % 65536).eq(0), [old_high.set(RANDOM_RESEED // 65536)]),
            call('s3k_random_number'),
            put('x', get('x') + (V.s3k_rng_word % span - radius), V.obj_projectile_slot),
            put('y', get('y') - (old_high % span - radius), V.obj_projectile_slot),
            broadcast('sfx_explode'),
        ]),
    ]


def _submarine():
    hull_y = lava_surface(get('x')) + 18
    return [
        put('visible', 1 * SUB_LIVE),
        when(get('visible'), [
            put('x', HULL_X), put('flip', SIDE),
            when(CYCLE < 35, [
                put('y', V.lrz_lava - 46 + 5.5 * CYCLE - 0.109375 * CYCLE * (CYCLE - 1)),
                when(CYCLE.eq(0), [broadcast('sfx_boss_magma')]),
            ], else_=[
                when(CYCLE < 827, [put('y', hull_y)], else_=[put('y', hull_y - (CYCLE - 826))]),
            ]),
        ]),
        # sub_79F58 takes the hit a mine left on the last tick, pays the defeat bonus once and fires blast #1
        when(STATE.eq(1), [
            put('state', 0),
            when(V.obj_boss_hp > 0, [
                V.obj_boss_hp.change(-1),
                when(V.obj_boss_hp > 0, [V.lrz_immune.set(32), broadcast('sfx_boss_hit')], else_=[
                    when(V.lrz_boss_awarded.eq(0), [V.lrz_boss_awarded.set(1), V.score.change(1000)]),
                    *_boss_blast(32),
                ]),
            ]),
        ]),
        # loc_79988 sinks the beaten hull 1 px/tick for 127 ticks with CreateBossExp04 every 3 ticks, then loc_79998
        when(PHASE.eq(4) & (TICKS > 0) & (TICKS < 128), [
            put('visible', 1), put('y', get('y') - 1),
            when((TICKS % 3).eq(0), _boss_blast(32)),
        ]),
        when(PHASE.eq(4) & TICKS.eq(128), [V.obj_boss_started.set(0)]),
    ]


def _capsule():
    # loc_79998 / loc_86592 spawns the upside-down flying capsule at ($AA0, -$520), sweeping [$A30, $B10] to -$5A0
    swing = _swing()
    return [
        when(PHASE.eq(4) & TICKS.eq(128) & STATE.eq(0), [
            put('state', 1), put('timer', 0), put('frame', 0), put('flip_y', -1),
            put('x', 0xAA0), put('y', -0x520), put('vx', 1), put('vy', -0.75), put('contact_face', 0),
            V.obj_new_x.set(0xAA0), V.obj_new_y.set(-0x520),
        ], else_=[
            when(STATE.eq(1), [
                when(get('vx') > 0, [when(get('x') > 0xB10, [put('vx', -1)])],
                     else_=[when(~(get('x') > 0xA30), [put('vx', 1)])]),
                put('x', get('x') + get('vx')),
                when(get('y') > -0x5A0, [put('y', get('y') - 0.25)], else_=[put('y', get('y') + 0.25)]),
                # loc_8662A checks the button's $38 bit 1 after its last X/Y step, then sub_865DE spawns 9 animals
                when(TIMER.eq(1), [
                    put('timer', 0), put('state', 2),
                    V.lrz_opened.set(1), V.lrz_hot.set(0), V.lrz_spacing.set(0),
                    broadcast('sfx_blast'),
                    V.obj_effect_type.set(5), call('s3k_spawn_effect'), repeat(9, [call('s3k_animal_spawn')]),
                ]),
                *swing,
            ], else_=[
                when(STATE.eq(2), swing),
            ]),
        ]),
        put('visible', 1 * ((PHASE > 3) & (STATE > 0))),
        put('is_platform', get('visible')), put('is_solid', get('visible')),
        put('frame', V.lrz_opened), put('flip_y', -1),
        when(~get('visible'), _displace()),
    ]


def _capsule_button():
    # ChildObjDat_86B64 (dy +$24, frame 5, flip_y -1) and sub_86A54 (SolidObjectFull d1=$1B, d2=5, d3=9)
    cap = V.obj_i - 1
    shown = get('visible', cap)
    return [
        put('visible', shown), put('is_platform', shown), put('is_solid', shown),
        put('frame', 5), put('flip_y', -1),
        when(shown, [
            put('x', get('x', cap)), put('y', get('y', cap) - 36 + 8 * V.lrz_opened),
            when(STATE.eq(0), [put('state', 1), V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y'))]),
        ], else_=[put('state', 0), *_displace()]),
    ]


def _mine():
    # loc_798C6 launches three mines per surfacing: rise straight up, drop onto the far side and drift back
    launches = (163, 275, 371)
    live = PHASE.eq(3) & (TICKS > 120) & (V.obj_boss_hp > 0)
    fire = any_(*(INDEX.eq(i) & CYCLE.eq(tick) for i, tick in enumerate(launches)))
    sub = V.obj_i - INDEX - 1
    hit = all_(SURFACED, V.lrz_immune.eq(0), get('state', sub).eq(0),
               abs_(get('x') - HULL_X) < 48, abs_(get('y') - get('y', sub)) < 48)
    # loc_79EE6 plays sfx_ThumpBoss and spawns CreateBossExp06 (count 4, range 16) after the mine on the same tick
    burst = [put('state', 4), put('timer', 0), put('contact_face', 4), broadcast('sfx_thump_boss')]
    return [
        when((STATE > 0) & (STATE < 4) & (~PHASE.eq(3) | V.obj_boss_hp.eq(0)), burst),
        when(STATE.eq(2), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
            when(~(get('y') > lava_surface(get('x'))), [put('vy', 0), put('state', 3)]),
        ]),
        # loc_79B4A falls through, so the landing tick already drifts
        when(STATE.eq(3), [
            put('x', get('x') + V.lrz_drift), put('y', lava_surface(get('x'))),
            when(hit, [put('state', 1, sub), *burst], else_=[
                when(~FLOWING & (abs_(get('x') - 0xAA0) > 192), [put('state', 0)]),
            ]),
        ]),
        when(live & STATE.eq(0) & fire, [
            put('state', 1), put('x', HULL_X), put('y', get('y', sub) + 24), put('vy', 8),
            broadcast('sfx_boss_projectile'),
        ]).note(
            'Fire three mines per surfacing straight up from the submarine. At the apex move each mine to the '
            'opposite side to fall into the lava, then ride the current back into the hull.', alias='lrz-mine-arc',
        ),
        when(STATE.eq(1), [
            when(~(get('vy') > 0), [put('state', 2), put('x', 0xAA0 - SIDE * 128)]),
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
        ]),
        # CreateBossExp06 -> Obj_BossExpControl1: three randomized blasts 3 ticks apart, starting on the burst tick
        when(STATE.eq(4), [
            put('timer', TIMER - 1),
            when(TIMER < 0, [
                put('contact_face', get('contact_face') - 1),
                when(get('contact_face') > 0, [put('timer', 2), *_boss_blast(16)], else_=[put('state', 0)]),
            ]),
        ]),
        put('visible', 1 * ((STATE > 0) & (STATE < 4))),
    ]


def _capture_angle(px, py, dest_field):
    # sub_8622C: 8-octant byte angle (0 along +y_md, $40 along +x) for sub_65F2E's (sin, cos) orbit
    dx, dy, q = V.obj_ax, V.obj_ay, V.obj_phase
    adx, ady = abs_(dx), abs_(dy)
    return [
        dx.set(floor(px) - floor(get('x'))),
        dy.set(floor(0 - py) - floor(0 - get('y'))),
        when(~(ady < adx), [
            when(ady.eq(0), [q.set(0)], else_=[q.set(floor(adx * 32 / ady))]),
            when(~(dx < 0), [
                when(~(dy < 0), [put(dest_field, q)], else_=[put(dest_field, 128 - q)]),
            ], else_=[
                when(~(dy < 0), [put(dest_field, (256 - q) % 256)], else_=[put(dest_field, 128 + q)]),
            ]),
        ], else_=[
            q.set(floor(ady * 32 / adx)),
            when(~(dx < 0), [
                when(~(dy < 0), [put(dest_field, 64 - q)], else_=[put(dest_field, 64 + q)]),
            ], else_=[
                when(~(dy < 0), [put(dest_field, 192 + q)], else_=[put(dest_field, 192 - q)]),
            ]),
        ]),
    ]


def _boulder_capture(player, bit, angle_field, *, guard=None, extra=()):
    # sub_65F84 checks word_65FD6 [-32, 32) x [-32, 32), clears Scroll_lock and records orbit angle
    dx = floor(player.player_x) - floor(get('x'))
    dy = floor(0 - player.player_y) - floor(0 - get('y'))
    in_box = ~(dx < -32) & (dx < 32) & ~(dy < -32) & (dy < 32)
    cond = (floor(TIMER / bit) % 2).eq(0) & in_box
    if guard is not None:
        cond = cond & guard
    return when(cond, [
        put('timer', TIMER + bit), PHASE.set(2), V.s3k_hud_timer.set(0),
        player.s3k_player_hold.set(1), player.vx.set(0), player.vy.set(0),
        player.ground_speed.set(0), player.grounded.set(0), player.obj_standing.set(0),
        *extra, *_capture_angle(player.player_x, player.player_y, angle_field),
    ])


def _boulder_orbit(player, bit, angle_field, *, guard=None):
    # sub_65F2E advances the player's angle by +2/tick and places them at (sin/8, cos/8) around the boulder
    ang = V.obj_phase
    cond = (floor(TIMER / bit) % 2).eq(1)
    if guard is not None:
        cond = cond & guard
    return when(cond, [
        ang.set(get(angle_field)), put(angle_field, (ang + 2) % 256),
        player.player_x.set(get('x') + floor(sine(ang) / 8)),
        player.player_y.set(get('y') - floor(sine(ang + 64) / 8)),
        player.previous_x.set(player.player_x), player.previous_y.set(player.player_y),
    ])


def _boulder_floor():
    return [
        V.s3k_sensor_x.set(get('x')), V.s3k_sensor_y.set(get('y') - 31),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(FLOOR),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
    ]


def cutscene(c):
    if not c['live']('rival'):
        return []
    # the camera pans away from the player, so the ledge must keep animating outside the contact window
    on = c['onKind']
    reveal = ~V.lrz_knuckles & (PHASE > 0)
    # byte_66891 at five ticks a frame
    animation = read_table('zones/lava-reef/assets/tables/bosses-encounters.json', 'RIVAL_FRAMES', tuple, 10)
    capture_and_orbit = [
        _boulder_capture(P1, 1, 'contact_face'),
        *([_boulder_capture(P2, 2, 'contact_tick', guard=sidekick.passing(), extra=[V.s3k_sidekick.set(3)])]
          if c['chars'] else []),
        _boulder_orbit(P1, 1, 'contact_face'),
        *([_boulder_orbit(P2, 2, 'contact_tick', guard=V.s3k_sidekick.eq(3))] if c['chars'] else []),
    ]
    # loc_63B40 -> Check_InMyRange w/ word_63B94 [-$10, $10, -$240, $240]: [-16, 0) x [-576, 0) in native coords
    boulder_dx = floor(V.player_x) - floor(get('x'))
    boulder_dy = floor(0 - V.player_y) - floor(0 - get('y'))
    boulder_in_range = all_(~(boulder_dx < -16), boulder_dx < 0, ~(boulder_dy < -576), boulder_dy < 0)
    return [
        on('boulder', [
            when(~V.lrz_knuckles & PHASE.eq(0) & boulder_in_range, [V.lrz_armed.set(1)]),
            put('visible', 1 * reveal),
            when(get('visible'), [
                when(STATE.eq(0), [
                    put('state', 1), put('x', 0x3A08), put('y', -0xE2),
                    put('vx', 0), put('vy', 0), put('timer', 0),
                    put('contact_face', 0), put('contact_tick', 0),
                ]),
                when(STATE.eq(1) & (TICKS > 46), [put('state', 2), put('vx', -2), put('vy', 0)]),
                when(STATE.eq(2), [
                    when(((TICKS - 47) % 16).eq(0), [broadcast('sfx_push_block')]),
                    *capture_and_orbit,
                    put('x', get('x') + get('vx')), *_boulder_floor(),
                    when(~(V.s3k_sensor_found & (V.s3k_sensor_distance < 0)), [put('state', 3)]),
                ], else_=[
                    when(STATE.eq(3), [
                        when(((TICKS - 47) % 16).eq(0), [broadcast('sfx_push_block')]),
                        *capture_and_orbit,
                        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
                        # loc_63CAC bounces at y_vel = -$100 (+1 up) with 20-tick shake and sfx_Collapse
                        when(~(get('vy') > 0), [
                            *_boulder_floor(),
                            when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                                put('vy', 1), V.lrz_shake.set(20), broadcast('sfx_collapse'),
                            ]),
                        ]),
                    ]),
                ]),
                V.lrz_boulder.set(get('x')),
            ]),
        ]),
        on('rival', [
            put('visible', 1 * reveal), put('flip', -1),
            when(get('visible'), [
                *[when(TICKS.eq(1 + i * 5), [put('frame', frame)]) for i, frame in enumerate(animation)],
                when(TICKS.eq(62), [put('frame', 0x56)]),
            ]),
        ]),
    ]


def _missile():
    # ChildObjDat_79672: pair of missiles per target (word_791FA $340/$2C0) falling 4 px/tick to $4B0,
    # then hiding at $4D0 with 31-tick lingering $91 collision (loc_7921A/loc_79266)
    second = INDEX % 2
    pair = floor(INDEX / 2)
    t0, tx, age = V.obj_ax, V.obj_ay, V.obj_phase
    hit_age = 92 + 32 * second
    start_y = -0x340 + 0x80 * second

    def aim(x):
        return [t0.set(missile_tick(x)), tx.set(x)]

    return [
        when(pair.eq(0), [when(TICKS < missile_tick(TARGETS[2]), aim(TARGETS[0]), else_=aim(TARGETS[2]))],
             else_=[when(TICKS < missile_tick(TARGETS[3]), aim(TARGETS[1]), else_=aim(TARGETS[3]))]),
        age.set(TICKS - t0),
        when(PHASE.eq(1) & V.lrz_leg.eq(0) & ~(age < 0) & (age < hit_age + 32), [
            put('x', tx),
            when(age.eq(0) & second.eq(0), [broadcast('sfx_targeting')]),
            when(age < hit_age, [
                put('state', 1), put('visible', 1), put('frame', 12), put('y', start_y - age * 4),
            ], else_=[
                put('visible', 0), put('y', -0x4D0),
                when(age.eq(hit_age), [
                    put('state', 0), V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_explode'),
                ], else_=[put('state', 2)]),
            ]),
        ], else_=[put('state', 0), put('visible', 0)]),
    ]


def always(c):
    # chase missiles & shaft platforms tick outside the 560 px vertical contact window so none freeze overhead
    on = c['onKind']
    alive = V.s3k_dead.eq(0)
    far_ferry = [
        when(get('vx').eq(1), [put('vx', 0)]),
        when(STATE.eq(1), [
            put('contact_face', get('contact_face') - 1),
            when(get('contact_face') < 0, [put('state', 2)], else_=[
                put('y', get('y') + 0.5),
                when(BOSS_LOCKED & ~_rendered_native(get('x'), get('y')), [put('state', 0)]),
            ]),
        ]),
        when(STATE.eq(2), [
            put('y', get('y') - 0.5), put('timer', TIMER - 1),
            when((TIMER < 0) | (BOSS_LOCKED & ~_rendered_native(get('x'), get('y'))), [put('state', 0)]),
        ]),
        put('visible', 1 * (STATE > 0)), put('is_platform', get('visible')),
    ]
    return [
        *([on('missile', [when(alive, _missile())])] if c['live']('missile') else []),
        *([on('raft', [when(alive & SUB.eq(0), _raft_spawner())])] if c['live']('raft') else []),
        *([on('ferry', [when(alive & ~near(800, 560), far_ferry)])] if c['live']('ferry') else []),
    ]


def motion(c):
    on = c['onKind']
    # the encounter clock stops when the player dies, so the lava rides stop with it until the retry sends them home
    alive = V.s3k_dead.eq(0)
    return [
        on('hand', _arm()), on('gun', _gun()), on('gun-link', _link()), on('shot', _shot()),
        on('raft', [when(alive, _raft())]), on('current', _current()), on('ferry', [when(alive, _ferry())]),
        on('submarine', [when(alive, _submarine())]), on('mine', [when(alive, _mine())]),
        on('capsule', [when(alive, _capsule())]), on('capsule-button', [when(alive, _capsule_button())]),
    ]


def _strike(c, gun):
    # both the closed hand (loc_786EA) and the guns (word_78D6C) use collision_flags 6 -> Touch_Sizes[6] (16, 16)
    return hazards.body_touch(c, 16, 16, [
        when(c['attacking'](), [*_hit(gun), call('physics_enemy_hit'), V.hit_request.set(0)], else_=damage()),
    ], enabled=_hittable(gun), request=True)


def contact(c):
    on = c['onKind']
    return [
        on('hand', [
            # loc_786BC/loc_786DA slam collision_flags $B5 -> Touch_Sizes[$35] (40, 32)
            *hazards.hurt_touch(c, 40, 32, PHASE.eq(1) & (TICKS > 710) & (TICKS < 713)),
            *_strike(c, False),
        ]), on('gun', _strike(c, True)),
        on('shot', hazards.deflected_hit(c, 1, 2)),
        # loc_7921A/loc_79266 lingering explosion collision_flags $91 -> Touch_Sizes[$11] (16, 24)
        on('missile', hazards.hurt_touch(c, 16, 24, STATE.eq(2))),
        on('mine', hazards.hurt_touch(c, 12, 12, get('visible'))),
        # the hull still hurts both players on the tick it takes the last hit
        on('submarine', hazards.hurt_touch(c, 40, 40, get('visible') & PHASE.eq(3))),
        # loc_86770 checks Check_PlayerInRange on separate integer words (dy +$24 + word_867C2 -> [-26, 26) x [8, 64))
        # while rising and sets $38 bit 1 (timer=1) so loc_8662A opens the hull next tick after its final X/Y step
        on('capsule', [when(get('visible') & ~V.lrz_opened & TIMER.eq(0) & (V.vy > 0), [
            V.obj_ax.set(floor(V.player_x) - floor(get('x'))),
            V.obj_ay.set(floor(0 - V.player_y) - floor(0 - get('y'))),
            when(all_(~(V.obj_ax < -26), V.obj_ax < 26, ~(V.obj_ay < 8), V.obj_ay < 64,
                      V.s3k_p2_pass.eq(1) | V.rolling | V.homing_active | V.s3k_char.eq(1)), [
                put('timer', 1), broadcast('sfx_switch'),
            ]),
        ])]),
        # Obj_StartNewLevel at $3FE0 w/ word_86426 [-$10, $20, -$80, $100]
        on('exit', [when(
            V.lrz_knuckles & V.s3k_p2_pass.eq(0)
            & ~(floor(V.player_x) < X - 16) & (floor(V.player_x) < X + 16)
            & ~(floor(0 - V.player_y) < 0 - Y - 128) & (floor(0 - V.player_y) < 0 - Y + 128),
            [V.lrz_opened.set(1)],
        )]),
    ]


def respawn(c):
    # the checkpoint owns the cuts and latches, while the boss, temporary platforms, shots and live hazards respawn
    return [
        V.obj_i.set(V.obj_row_start),
        repeat(V.obj_row_count, [
            when(c['rowIs']('hand', 'gun', 'gun-link', 'shot', 'mine', 'missile', 'raft', 'ferry', 'crusher', 'crusher-bridge',
                            'bridge', 'crust', 'escape-bridge', 'sink', 'block', 'plank', 'door', 'cold-door', 'gate',
                            'press', 'elevator', 'chain', 'switch', 'cold-switch', 'button', 'cold-button', 'trigger', 'bolt',
                            'stalactite', 'ball', 'boulder', 'rival', 'current', 'submarine', 'capsule', 'capsule-button',
                            'fragment', 'iwamodoki', 'gas', 'waterfall', 'flame',
                            'launcher', 'fireball', 'burner', 'cannon', 'spike-shot', 'segment')
                 | (c['rowIs']('fireworm') & (get('active') > 0)),
                 [call('s3k_object_home'), when(c['rowIs']('shot', 'gun', 'gun-link'), [put('visible', 0)]),
                  when(c['rowIs']('gun'), [put('is_target', 0)])]),
            V.obj_i.change(1),
        ]),
    ]
