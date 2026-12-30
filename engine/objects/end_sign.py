# engine/objects/end_sign.py
# the act 1 end sign (Obj_EndSignControl & Obj_EndSign), its hidden monitors and the act 1 -> act 2 switch & relabel every s3k zone shares

from engine.core.acts import act_shown, for_act
from engine.core.blocks import L, V, broadcast, call, floor, procedure, when
from engine.player import sidekick, super_forms
from engine.player.characters import P1, P2, characters_live
from engine.game import shift_frame
from engine.core.js_compat import js_truthy
from engine.objects.animals import sign_score
from engine.objects.rows import abs_, all_, get, put
from engine.objects.runtime import settle_on_floor
from engine.objects.terrain import FLOOR, SIDE, object_sensor, object_tile_point

# Wait_FadeToLevelMusic starts the fade & Obj_EndSignControl, which drops the sign 120 ticks later
# (Obj_EndSignControlDoSign); the fade object restores the level music a tick after that (Obj_Song_Fade_ToLevelMusic)
SIGN_WAIT = 120
MUSIC_BACK = SIGN_WAIT + 1
# BossDefeated sets $2E to $3F & Wait_FadeToLevelMusic counts it down past 0 (bmi), so the music fade & the act clear
# (the routine in $34, which runs Obj_EndSignControl) come 64 ticks after the boss's defeat
CLEAR_WAIT = 0x3F + 1


# a boss's cmd_FadeOut, then its track once a wait of frames runs out: Obj_Wait & Obj_Song_Fade_Transition count $2E
# down past 0 (bmi / bpl), so the track starts frames + 1 ticks after the fade; wait(n) sets the boss's counter, which
# counts from the next tick & starts the track (boss_music_start) as it reaches 0
def song_fade(wait, frames):
    return [wait(frames + 1), broadcast('boss_music_fade')]


# the sign & its stub take two effect slots; each read of the slot is its own block, as the js builds them
def _sign_place(x, y, phase):
    return [
        V.obj_effect_type.set(10), call('s3k_spawn_effect'), V.s3k_transition_sign_row.set(V.obj_projectile_slot),
        when(V.obj_projectile_slot > 0, [
            put('x', x, V.obj_projectile_slot), put('y', y, V.obj_projectile_slot),
            put('range', phase, V.obj_projectile_slot),
        ]),
        V.obj_effect_type.set(11), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, [
            put('parent', V.s3k_transition_sign_row, V.obj_projectile_slot), put('x', x, V.obj_projectile_slot),
            put('y', y - 24, V.obj_projectile_slot),
        ]),
    ]


# a world position moved by the act switch's shift
def _moved(value, d):
    return value + d if js_truthy(d) else value


# a freshly spawned sign or stub (effect types 10 & 11) starts w/ a 2 tick timer & no phase, subtype or frame
def _spawn_effect_tail(c):
    if not js_truthy(c['has'](1)):
        return []
    fresh = []
    if super_forms.enabled(c.get('view', {}).get('zoneId')):
        fresh = [put('cooldown', 0, V.obj_projectile_slot), put('visible', 1, V.obj_projectile_slot)]
    return when(V.obj_effect_type > 9, [
        *fresh,
        put('timer', 2, V.obj_projectile_slot), put('range', 0, V.obj_projectile_slot),
        put('subtype', 0, V.obj_projectile_slot), put('frame', 0, V.obj_projectile_slot),
    ])


# EndSign_CheckPlayerHit (sub_83A70): a curled sonic moving up inside EndSign_Range ([x - $20, x + $20) &
# (y - $18, y + $18]) knocks the sign by (x - sonic's x) * 16/256 a tick (8 * 16/256 when level) & up at 2
# w/ sfx_Signpost & 100 points; the $20 re-hit delay counts down in cooldown
def _player_hit():
    hit = all_(
        get('cooldown') < 1, V.rolling | V.homing_active, V.vy > 0,
        ~(V.player_x < get('x') - 0x20), V.player_x < get('x') + 0x20,
        V.player_y > get('y') - 0x18, ~(V.player_y > get('y') + 0x18),
    )
    return when(hit, [
        V.obj_ax.set(floor(get('x')) - floor(V.player_x)), when(V.obj_ax.eq(0), [V.obj_ax.set(8)]),
        put('vx', V.obj_ax * (16 / 256)), put('vy', 2), put('cooldown', 0x20), broadcast('sfx_signpost'),
        V.score.change(100),
    ])


# EndSign_CheckWall: past the original screen's edges (camera x - $A0 + $18 & + $128) or w/ a wall $20 ahead,
# the sideways speed turns over
def _wall_check(native=False):
    camera = V.camera_native_x if native else V.camera_x
    x = floor(get('x')) if native else get('x')
    return when(get('vx') < 0, [
        V.s3k_probe_x.set(get('x') - 0x20), V.s3k_probe_y.set(get('y')), object_tile_point(SIDE),
        when((x < camera - 0x88) | V.s3k_probe_solid, [put('vx', 0 - get('vx'))]),
    ], else_=[when(get('vx') > 0, [
        V.s3k_probe_x.set(get('x') + 0x20), V.s3k_probe_y.set(get('y')), object_tile_point(SIDE),
        when((x > camera + 0x88) | V.s3k_probe_solid, [put('vx', 0 - get('vx'))]),
    ])])


# EndSign_CheckPlayerHit reads both centres before MoveSprite2. the row tick decrements cooldown before contact,
# so the hit itself needs one extra tick to keep all $20 following ticks closed
def _juggle(player):
    dx = floor(get('x')) - floor(player.player_x)
    dy = floor(0 - player.player_y) - floor(0 - get('y'))
    hit = all_(player.rolling | player.homing_active, player.vy > 0, dx > -32, dx < 33, dy > -25, dy < 24)
    return when(hit, [
        V.obj_ax.set(dx), when(V.obj_ax.eq(0), [V.obj_ax.set(8)]),
        put('vx', V.obj_ax / 16), put('vy', 2), put('cooldown', 33),
        broadcast('sfx_signpost'), V.score.change(100),
    ])


# ObjCheckFloorDist measures to the last free pixel under the $1e radius. keep the sign's fraction on landing
def _sign_floor():
    return [
        V.s3k_sensor_x.set(floor(get('x'))), V.s3k_sensor_y.set(0 - floor(0 - get('y')) - 31),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(FLOOR),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
    ]


# Obj_EndSignAfter follows death egg's floor when the arena changes under it
def _follow_floor():
    return [
        put('y', get('y') - get('vy')), *_sign_floor(),
        when(V.s3k_sensor_found, [
            put('y', get('y') - V.s3k_sensor_distance), put('vy', 0),
        ], else_=[put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256)]),
    ]


def _sk_sign(c, falling, landed, face):
    chars = characters_live(c['view'])
    partner = when(sidekick.passing() & get('cooldown').eq(0), [_juggle(P2)]) if chars else []
    # AniRaw_EndSigns1/2 spin past two player faces and eggman, each separated by three edge frames
    step = floor((get('subtype') + 1) / 2) % 12
    portrait = floor(V.obj_ax / 4)
    knux = V.s3k_char.eq(2) if chars else 0
    return [
        # undo the projectile step before checking either player. a hit changes this tick's displacement
        put('x', get('x') - get('vx')),
        when(get('range').eq(1), [
            put('y', get('y') - get('vy')),
            when(get('cooldown').eq(0), [_juggle(P1), partner, when(get('cooldown') > 0, sign_score(c))]),
            put('vy', get('vy') - 12 / 256),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), _wall_check(native=True),
        ]),
        when(get('range').eq(3), _follow_floor()) if super_forms.inverted_zone(c['view'].get('zoneId')) else [],
        when(get('range') < 3, [
            put('subtype', get('subtype') + 1), V.obj_ax.set(step),
            when((V.obj_ax % 4).eq(0), [put('frame', portrait + portrait.eq(2) + knux * (portrait < 2))],
                 else_=[put('frame', 3 + V.obj_ax % 4)]),
            falling,
        ]),
        when(all_(get('range').eq(1), ~(get('vy') > 0), ~(get('y') > V.camera_native_y + 32)), [
            *_sign_floor(),
            when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), put('range', 2),
                put('cooldown', 65), landed,
            ]),
        ]),
        when(get('range').eq(2) & get('cooldown').eq(0), [
            put('range', 3), put('vx', 0),
        ]),
        when(get('range').eq(3), [put('frame', face)]),
    ]


def _projectile_tail(c, falling, landed):
    if not js_truthy(c['has'](1)):
        return []
    view = c['view']
    # the original screen's top sits $70 above the camera's centre, so $50 below it is camera y + $20
    lands = all_(V.s3k_probe_solid, get('vy') < 0, ~(get('y') > V.camera_y + 0x20))
    # adaptation: the draw admission's box stands in for that range
    away = (~(abs_(get('x') - V.camera_x) < view['halfWidth'] + 80)
            | ~(abs_(get('y') - V.camera_y) < view['height'] / 2 + 70))
    gone = all_(get('range').eq(3), away)
    # FrameArray_EndSign by Player_mode: sonic's face (0) for sonic & tails or sonic, tails' (1), knuckles' (2),
    # which is player 1's s3k_char in a characters build
    face = V.s3k_char if characters_live(view) else 0
    parent = get('active', get('parent'))
    if super_forms.enabled(view.get('zoneId')):
        motion = _sk_sign(c, falling(c), landed(c), face)
        parent = parent & get('state', get('parent')).eq(10)
    else:
        motion = [
            when(get('range') > 1, [put('x', get('x') - get('vx'))]),
            when(get('range') < 3, [
                put('subtype', get('subtype') + 1), V.obj_ax.set(floor(get('subtype') / 2) % 16),
                when((V.obj_ax % 4).eq(0), [put('frame', V.obj_ax / 4)], else_=[put('frame', 3 + V.obj_ax % 4)]),
                falling(c),
            ]),
            when(get('range').eq(1), [
                _player_hit(),
                _wall_check(),
                put('vy', get('vy') - 12 / 256), V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(get('y') - 30),
                object_tile_point(FLOOR),
                when(lands, [
                    settle_on_floor(lambda: get('y'), lambda y: put('y', y), 30),
                    put('vy', 0), put('range', 2), put('cooldown', 64),
                    landed(c),
                ]),
            ]),
            when(get('range').eq(2) & (get('cooldown') < 1), [put('range', 3), put('frame', face)]),
        ]
    return [
        # Obj_EndSignFall: the sign falls at $C/256 a tick spinning AniRaw_EndSigns (faces 0-3 between edges 4-6, 2
        # ticks a frame) & lands only $50 below the original screen's top & moving down; on the floor (y radius $1E)
        # Obj_EndSignLanded spins it $40 more ticks, then shows player 1's face (FrameArray_EndSign)
        # * the engine's projectile step moves the row by vx & vy first; the landed sign does not move (its x_vel
        # survives the landing for a hidden monitor's bounce), so it takes that step back
        when(get('state').eq(10), [
            put('timer', 2),
            motion,
            V.s3k_transition_sign.set(get('range')),
            # Obj_EndSignAfter (loc_8395E) deletes the shown sign once it leaves the camera's range, freeing both slots
            when(gone, [put('active', 0)]),
        ]),
        # Obj_SignpostStub hangs $18 below the sign
        when(get('state').eq(11), [
            put('timer', 2 * parent), put('x', get('x', get('parent'))),
            put('y', get('y', get('parent')) - 24),
        ]),
    ]

# the end sign as effect states 10 (the sign) & 11 (Obj_SignpostStub) in the zone's projectile pool; prefix names the
# zone's procedures, sign_x(c) the defeated boss's x, shift the act switch's [dx, dy], clear_wait defeat -> act clear
# phases, hooks & apparent_act: engine/NOTES.md#end_sign
def end_sign(*, prefix, sign_x, shift=None, clear_wait=CLEAR_WAIT, falling=None, landed=None, apparent_act=False):
    if shift is None and not js_truthy(apparent_act):
        raise ValueError("endSign needs the act switch's shift")
    falling = falling or (lambda c: [])
    landed = landed or (lambda c: [])
    dx, dy = (shift[0], shift[1] if len(shift) > 1 else 0) if shift is not None else (0, 0)
    names = {'spawn': prefix + '_signpost_spawn', 'actSwitch': prefix + '_act_switch',
             'objects': prefix + '_act_switch_objects', 'relabel': prefix + '_act_relabel'}
    # the act the clear & the results read
    shown = act_shown(apparent_act)

    def procedures_after_effects(c):
        procedures = []
        # Obj_EndSignControlDoSign & Obj_EndSignInit: the sign drops at the defeated boss's x from just above the view, w/
        # sfx_Signpost
        # adaptation: the source starts it $20 above its 224-line screen; the taller view starts it $20 above this one
        if js_truthy(c['has'](1)):
            started = [V.s3k_transition_sign.set(1), broadcast('sfx_signpost')]
            if super_forms.enabled(c['view'].get('zoneId')):
                # a full effect pool must not strand the act clear on a sign that never spawned
                started = [when(V.s3k_transition_sign_row > 0, started, else_=[
                    V.s3k_transition_ticks.set(SIGN_WAIT - 1),
                ])]
            procedures.append(procedure(names['spawn'], [
                *_sign_place(sign_x(c), V.camera_y + 212, 1), *started,
            ]))
        # Offset_ObjectsDuringTransition: act 2's rows reset & the landed sign keeps its place in the world across the
        # shift; the act switch has moved sonic & loaded act 2's row range, so objects_reset loads act 2 fresh (act 1's
        # rows go home when act 1 next loads)
        if js_truthy(c['both']) and not js_truthy(apparent_act):
            procedures.append(procedure(names['objects'], [
                V.s3k_transition_sign_x.set(_moved(get('x', V.s3k_transition_sign_row), dx)),
                V.s3k_transition_sign_y.set(_moved(get('y', V.s3k_transition_sign_row), dy)),
                call('objects_reset'), *_sign_place(V.s3k_transition_sign_x, V.s3k_transition_sign_y, 3),
                # objects_reset's pass listed the slots before the sign returned
                L.obj_slots.append(V.s3k_transition_sign_row), L.obj_slots.append(V.obj_projectile_slot),
            ]))
        return procedures

    # the level restart reloads Object_RAM (loc_1257C's Restart_level_flag), so the sign & its stub leave the pool's 16
    # slots w/ the respawn: a sign left standing would write its phase back after s3k_transition_clear zeroed it
    def respawn_tail(c):
        if not js_truthy(c['has'](1)):
            return []
        slots = [c['firstProjectile'] + k for k in range(16)]
        return [when((get('state', n) > 9) & (get('state', n) < 12), [put('active', 0, n)]) for n in slots]

    # act 1's boss runs Wait_FadeToLevelMusic (the music fades) & Obj_EndSignControl; act 2 goes straight to its results
    def act_clear(c):
        return for_act(c['acts'], 1, [V.s3k_transition_state.set(1), broadcast('boss_music_fade')],
                       [call('s3k_results_start')], shown)

    # the sign drops SIGN_WAIT ticks after the fade & Restore_LevelMusic follows; Obj_EndSignResults waits for the face
    def transition_sign(c):
        if not js_truthy(c['has'](1)):
            return []
        ready = V.s3k_transition_sign.eq(3)
        if super_forms.enabled(c['view'].get('zoneId')):
            ready = ready & V.grounded
        return when(V.s3k_transition_state.eq(1), [
            when(V.s3k_transition_ticks.eq(SIGN_WAIT), [call(names['spawn'])]),
            when(V.s3k_transition_ticks.eq(MUSIC_BACK), [broadcast('music_start')]),
            when(ready, [call('s3k_results_start')]),
        ])

    # act 1's results switch to act 2 (or relabel act 2's map as act 2) in a build holding both
    def results_done(c, clear):
        if not js_truthy(c['both']):
            return clear
        return when(V[shown].eq(1), [call(names['relabel'] if js_truthy(apparent_act) else names['actSwitch'])],
                    else_=clear)

    return {
        'clearWait': clear_wait,
        # the objects descriptor's fragments, each placed by the zone among its own
        'objects': {
            'spawnEffectTail': _spawn_effect_tail,
            'projectileTail': lambda c: _projectile_tail(c, falling, landed),
            'proceduresAfterEffects': procedures_after_effects,
            'respawnTail': respawn_tail,
        },
        # the game descriptor's fragments (engine/game.py's zone fields)
        'game': {'actClear': act_clear, 'transitionSign': transition_sign, 'resultsDone': results_done},
    }


# Obj_HiddenMonitor as the end sign's falling & landed hooks, plus reset for the restart's respawn tail
# (Object_respawn_table's clear). state 0 waiting, 1 popping out, 2 inert (the sign landed outside its window), 3 a plain
# monitor; window_gate keeps the check to Load_Sprites' object window (marble garden's three always sit inside: false)
def hidden_monitors(*, rows, window_gate=True):
    # Obj_Monitor's pop: up at $500 under MoveSprite's $38 gravity until it falls back onto the floor (y radius $F)
    def pop(n):
        return when(get('state', n).eq(1), [
            put('y', get('y', n) + get('vy', n), n), put('vy', get('vy', n) - 0x38 / 256, n),
            when(get('vy', n) < 0, [
                V.s3k_probe_x.set(get('x', n)), V.s3k_probe_y.set(get('y', n) - 15), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, [
                    settle_on_floor(lambda: get('y', n), lambda y: put('y', y, n), 15),
                    put('vy', 0, n), put('state', 3, n),
                ]),
            ]),
        ])

    # Obj_HiddenMonitorMain checks the landed sign (row obj_i, the projectile step's row): the first waiting hidden
    # monitor whose window ([x - $E, x + $E), [y - $80, y + $40) native) holds it pops out & bounces the sign up at $200
    # (the re-hit delay $20 again), and the waiting monitors outside it go inert w/ sfx_GroundSlide
    def check(n, sk):
        in_window = [~(get('x', n) < V.obj_win_left), ~(get('x', n) > V.obj_win_right)] if js_truthy(window_gate) else []
        waiting = all_(get('active', n).eq(0), get('state', n).eq(0), *in_window)
        # loc_83760 clears the landed bit immediately. later monitors wait for the next landing
        if sk:
            waiting = waiting & V.obj_phase.eq(0)
        holds_sign = all_(
            ~(get('x') < get('x', n) - 0xe), get('x') < get('x', n) + 0xe,
            ~(get('y') > get('y', n) + 0x80), get('y') > get('y', n) - 0x40,
        )
        reveal = [V.obj_phase.set(1), put('active', 1, n), put('visible', 1, n), put('state', 1, n), put('vy', 5, n)]
        return when(waiting, [
            when(holds_sign, [when(V.obj_phase.eq(0), reveal)], else_=[put('state', 2, n), V.obj_ay.set(1)]),
        ])

    def falling(c):
        return [pop(n) for n in rows(c)]

    # * the per-monitor checks stay one nested list in the returned value, as the js's map leaves them
    def landed(c):
        sk = super_forms.enabled(c['view'].get('zoneId'))
        return [
            # obj_phase: a monitor revealed at this landing; obj_ay: one went inert
            V.obj_phase.set(0), V.obj_ay.set(0),
            [check(n, sk) for n in rows(c)],
            when(V.obj_ay, [broadcast('sfx_ground_slide')]),
            when(V.obj_phase, [put('range', 1), put('vy', 2), put('cooldown', 33 if sk else 0x20),
                               broadcast('sfx_bubble_attack')]),
        ]

    def reset(c):
        return [
            when((get('active', n) > 0) | (get('state', n) > 0), [
                put('x', get('home_x', n), n), put('y', get('home_y', n), n),
                *(put(name, 0, n) for name in ['state', 'vy', 'timer', 'cooldown', 'active', 'visible']),
            ])
            for n in rows(c)
        ]

    return {'falling': falling, 'landed': landed, 'reset': reset}


# the act 1 -> act 2 switch (loc_2CFD4 & the zone's act 1 bg event): act 2 loads under the arena, the frame moves by shift
# (engine/game.py shift_frame), the title card restarts clock & rings; free lets go at once (Obj_EndSignControlAwaitStart)
# & keep is held or cleared before the restart. adaptation: the swap waits for the results; the source swaps mid-tally
def act_switch(*, prefix, shift, free=False, keep=None, then=None):
    dx, dy = shift[0], shift[1] if len(shift) > 1 else 0
    return procedure(prefix + '_act_switch', [
        V.s3k_transition_state.set(3), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0) if js_truthy(free) else [],
        V.s3k_act.set(2), call('s3k_load_act'),
        shift_frame(dx, dy),
        keep,
        V.stage_ticks.set(0), V.s3k_timer_ticks.set(0), V.rings.set(0), V.s3k_checkpoint_plane.set(0),
        call(prefix + '_act_switch_objects'),
        then,
        V.pending_load.set(1),
    ])


# c['actData'][2], keyed 2 by engine/game.py & '2' by a json case
def _act2(c):
    act_data = c['actData']
    return act_data[2] if 2 in act_data else act_data['2']


# the relabel (loc_2DD06) for a zone whose act 1 ends on act 2's map (AIZ): act 1's results show act 2 w/o a reload or
# shift, & a death restarts act 2 from its start at 0:00. needs apparentAct & checkpointAct & end_sign's apparent_act
# detail: engine/NOTES.md#act_relabel
def act_relabel(c, *, prefix, bottom=None, then=None):
    act2 = _act2(c)
    bottom = 180 - act2['height'] if bottom is None else bottom
    x, y = act2['start'][0], act2['start'][1]
    return procedure(prefix + '_act_relabel', [
        V.s3k_act_shown.set(2), V.s3k_transition_state.set(3), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
        V.s3k_timer_ticks.set(0), V.rings.set(0), V.s3k_life_flags.set(0), V.obj_boss_started.set(0),
        V.obj_boss_defeated.set(0),
        V.checkpoint_x.set(x), V.checkpoint_y.set(y), V.s3k_checkpoint_timer.set(0), V.s3k_checkpoint_plane.set(0),
        V.obj_checkpoint_priority.set(0), V.obj_checkpoint_number.set(0),
        call('s3k_checkpoint_save'), V.s3k_saved_cam_min_y.set(bottom), V.s3k_saved_water.set(act2['water']),
        then,
        broadcast('music_start'),
    ])
