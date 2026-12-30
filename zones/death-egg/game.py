# zones/death-egg/game.py
# control the forced entries, boss arenas, stage transfers and checkpoint environment

from engine.core.acts import dispatch_act
from engine.core.animate import cx, cy
from engine.core.blocks import V, abs_, broadcast, call, procedure, sin, when
from engine.game import CARD_NONE, bound_left, bound_right, create_game, level_bound
from engine.objects.end_sign import act_switch, end_sign
from engine.session.endings import ENDING_PART
from zones.death_egg import world
from zones.death_egg.manifest import manifest
from zones.death_egg.objects import bosses, gravity, travel
from zones.death_egg.objects.bosses import HP, PHASE, TIME, X, Y

SHIFT = manifest['actShift']['x'], manifest['actShift']['y']
SIGN = end_sign(prefix='dez', sign_x=lambda c: 0x3740, shift=SHIFT)
WORK = ('phase', 'time', 'hurt', 'route', 'trail', 'shake', 'edge', 'intro', 'cover_ticks',
        'fire_delay', 'fire_wait', 'fire_x', 'fire_y', 'fire_step', 'fire_slot', 'fire_emit',
        'eye_until', 'rotor_ticks', 'rotor_spread', 'turned', 'ship', 'ship_speed', 'scroll_speed')
MACHINE = ('machine', 'hatch', 'mines', 'loading', 'impact')
STATE = (*WORK, *MACHINE, 'boss_x', 'boss_y', 'revision', 'lamps', 'saved_lamps', 'saved_gravity',
         'emerald_row')
LOCK, HOLD = V.s3k_ctrl_locked, V.s3k_player_hold


def _bounds(left, right, top, bottom):
    return [V.s3k_cam_min_x.set(left), V.s3k_cam_max_x.set(right),
            V.s3k_cam_max_y.set(top), V.s3k_cam_min_y.set(bottom)]


def _restore(act, decoded):
    data = decoded[f'act{act}']['collision']
    reset = [
        [V['dez_' + field].set(0) for field in WORK],
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_phase.set(0), HP.set(0),
        V.s3k_music_override.set(''), V.s3k_boss_camera_lock.set(0), V.s3k_hud_timer.set(1), LOCK.set(0), HOLD.set(0),
        world.change(act, data, restore=True),
    ]
    if act == 3:
        return [
            *reset, *_bounds(cx(128), cx(128), cy(32), cy(32)), X.set(0x3C0), Y.set(-0xF8),
            V.dez_scroll.set(0x3C0), V.stage_length.set(0x20000), V.checkpoint_x.set(0x30), V.checkpoint_y.set(-0xCD),
            LOCK.set(1), HOLD.set(1), V.s3k_card_at.set(CARD_NONE),
        ]
    if act == 2:
        return [
            *reset, [V['dez_' + field].set(0) for field in MACHINE],
            *_bounds(160, cx(0x34E0), -112, cy(0xF10)), X.set(0x3510), Y.set(-0x200),
        ]
    return [
        *reset, *_bounds(160, cx(0x36C0), -112, cy(0xB20)), X.set(0x3740), Y.set(-0x2C0),
        when(V.checkpoint_x.eq(48), [V.dez_intro.set(1), LOCK.set(1)]),
    ]


def _start(phase, hp, track):
    return [
        PHASE.set(phase), TIME.set(0), HP.set(hp), V.dez_hurt.set(0), V.obj_boss_started.set(1),
        V.s3k_boss_camera_lock.set(1), V.s3k_music_override.set(track), broadcast('boss_music_start'),
    ]


def _eye_reaction():
    # loc_7E6E8 checks $60 before storing it. the last written radius is $5f through the 64-tick wait.
    age, spread = V.dez_rotor_ticks, V.dez_rotor_spread
    return [
        when(age > 0, [
            when(age < 32, [spread.change(1)]),
            when(age > 96, [spread.change(-1)]),
            when(age.eq(127), [age.set(0)], else_=[age.change(1)]),
        ]),
        when(~(TIME < V.dez_eye_until), [V.dez_eye_until.set(0)]),
    ]


def _red_eye(data):
    return [
        when(V.dez_intro & (V.player_x > 207), [LOCK.set(0), V.dez_intro.set(0)]),
        when(PHASE.eq(0) & (V.player_x > 0x36FF) & (V.player_y > -0x38C), [
            *_bounds(cx(0x3680), cx(0x36C0), cy(0x28C), cy(0x28C)), *_start(1, 8, 'miniboss'),
        ]),
        when(PHASE.eq(1), [
            X.set(0x3740 + 40 * sin(TIME * 360 / 256)), Y.set(-0x2EA + 24 * sin(TIME * 360 / 128)),
            when(HP.eq(0), [PHASE.set(2), TIME.set(0), V.dez_shake.set(24)]),
        ]),
        when(PHASE.eq(2) & (TIME > 127), [
            world.change(1, data), PHASE.set(3), TIME.set(0), HP.set(8), broadcast('sfx_collapse'),
        ]),
        when(PHASE.eq(3), [
            *_eye_reaction(),
            X.set(0x3740 + 124 * sin(TIME * 360 / 180)), Y.set(-0x312 + 56 * abs_(sin(TIME * 360 / 120))),
            when(HP.eq(0), [
                PHASE.set(4), TIME.set(0), V.obj_boss_defeated.set(1), V.score.change(1000),
                V.s3k_music_override.set(''),
            ]),
        ]),
        when(PHASE.eq(4) & TIME.eq(64), [call('s3k_act_clear')]),
    ]


def _gravity(data):
    return [
        # the parts keep falling apart after the defeat
        when((V.dez_machine > 0) & (PHASE > 0), [call('dez_run_machine')]),
        # the corridor underneath the machine shares its x range. wait until the entry teleporter releases
        when(PHASE.eq(0) & (V.player_x > 0x3480) & (V.player_y > -0x340) & ~V.obj_controlled, [
            *_bounds(cx(0x3400), cx(0x34E0), cy(0x218), cy(0x288)), *_start(1, 8, 'end-boss'),
        ]),
        when(PHASE.eq(1), [
            when(HP.eq(0), [
                PHASE.set(2), TIME.set(0), V.obj_boss_defeated.set(1), V.score.change(1000), V.s3k_gravity.set(1),
                V.dez_shake.set(24),
            ]),
        ]),
        when(PHASE.eq(2), [
            V.s3k_gravity.set(1),
            # loc_7F234 fades on impact. loc_7F266 waits for the console before starting the door countdown
            when(gravity.CRASHED, [broadcast('boss_music_fade')]),
            when(gravity.DOOR.eq(16), [world.change(2, data), broadcast('sfx_collapse')]),
            when(gravity.DOOR.eq(64), [
                PHASE.set(3), V.obj_boss_started.set(0), V.s3k_boss_camera_lock.set(0),
                V.s3k_music_override.set(''), broadcast('music_start'), V.s3k_cam_max_x.set(cx(0x3660)),
                V.s3k_cam_min_y.set(cy(0x510)),
            ]),
        ]),
        when(PHASE.eq(3), [
            V.s3k_gravity.set(1),
            when(V.player_x > 0x377F, [call('s3k_next_map')]),
        ]),
    ]


def _entry():
    # loc_80DE0 runs from $70 to $3d0. the cockpit takes another 32 moves and an underflow to close.
    boarded = 0x360 // 6 + 32 + 1
    return [
        when(HOLD, [
            when(V.player_x < 0x360, [
                V.player_x.change(6), V.player_y.set(-224 + V.collision_radius), V.player_pose.set('run'),
                V.grounded.set(1), V.facing.set(1),
                when(V.s3k_sidekick.eq(1), [
                    V.s3k_p2_player_x.set(V.player_x - 32), V.s3k_p2_player_y.set(V.player_y),
                ]),
            ], else_=[V.player_pose.set('idle')]),
            when(TIME.eq(39), [
                V.s3k_cam_max_x.set(cx(0x520)), V.s3k_music_override.set('final-boss'),
                broadcast('boss_music_start'),
            ]),
            when(TIME.eq(boarded + 1), [HOLD.set(0), LOCK.set(0)]),
        ], else_=[
            # the hands wait for both loc_7FEE2's rise and loc_810A0's camera gate
            when(Y < -152, [Y.change(0.5)]),
            V.s3k_cam_min_x.set(V.camera_native_x),
            when((TIME > boarded + 193) & ~(V.camera_native_x < cx(0x520)), [
                PHASE.set(1), TIME.set(0), HP.set(18), V.obj_boss_started.set(1),
                V.s3k_boss_camera_lock.set(1), V.dez_scroll.set(cx(0x520)),
                *_bounds(cx(0x520), cx(0x520), cy(32), cy(32)),
            ]),
        ]),
    ]


def _turn():
    # loc_80058 trades the front for the side of the hull below the deck, then loc_80082 raises it
    return [
        when(V.dez_turned, [
            Y.change(1),
            when(~(Y < -0xAF), [PHASE.set(3), TIME.set(0), HP.set(8), V.dez_fire_delay.set(128)]),
        ], else_=[
            Y.change(-1),
            when(~(Y > -0x18F), [V.dez_turned.set(1), X.set(V.dez_scroll - 224)]),
        ]),
    ]


def _chase():
    # loc_801d8 climbs from camera top + $140 to + $50. the first dash pauses at camera left + $100.
    speed, scroll = V.dez_ship_speed, V.dez_scroll
    return [
        when(V.dez_ship.eq(1), [
            Y.change(1), when(Y.eq(-112), [V.dez_ship.set(2), speed.set(5), TIME.set(0)]),
        ], else_=[
            Y.set(-112 - 8 * sin(TIME * 360 / 48)),
            when(V.dez_ship.eq(3), [
                when(TIME.eq(32), [V.dez_ship.set(4), speed.set(5)]),
            ], else_=[
                when(V.dez_scroll_speed < 4, [V.dez_scroll_speed.change(1 / 16)]),
                scroll.change(V.dez_scroll_speed),
                when(V.dez_ship.eq(4), [
                    when(V.dez_hurt.eq(0) & (speed > 2.5), [speed.change(-1 / 16)]),
                ]),
                X.change(speed),
                when(V.dez_ship.eq(2) & ~(X < scroll + 96), [V.dez_ship.set(3), TIME.set(0)]),
                when(V.dez_ship.eq(4) & (X < scroll + 96), [X.set(scroll + 96)]),
            ]),
            V.dez_edge.set(scroll - 120),
            V.s3k_cam_min_x.set(V.dez_scroll), V.s3k_cam_max_x.set(V.dez_scroll),
        ]),
    ]


def _escape():
    return [
        when(V.dez_ship.eq(0), [
            X.change(0.5), Y.change(-0.5),
            when(~(Y > -0x18F), [
                V.dez_ship.set(1), V.dez_cover_ticks.set(0), X.set(V.dez_scroll - 64), Y.set(-352),
                TIME.set(0), HP.set(8), V.dez_hurt.set(0),
            ]),
        ], else_=[when(HP.eq(0), [
            PHASE.set(5), TIME.set(0), V.dez_shake.set(32), V.obj_boss_defeated.set(1),
            V.score.change(1000), broadcast('boss_music_fade'),
        ], else_=_chase())]),
    ]


def _core_walk():
    # sub_8100E puts the camera's left edge 64 pixels to the right of the boss
    step = TIME % 80
    return [
        when(HP.eq(0), [
            # keep dez_cover_ticks while the hull sinks so world.py preserves (3, 9) vs (3, 6)
            PHASE.set(4), TIME.set(0), V.s3k_hud_timer.set(0),
            V.dez_shake.set(32), broadcast('sfx_boss_panic'),
        ], else_=[
            V.dez_scroll.change(1), X.set(V.dez_scroll - 224),
            Y.set(-175 + 16 * abs_(sin(step * 180 / 64)) * (step < 64)),
            V.s3k_cam_min_x.set(V.dez_scroll), V.s3k_cam_max_x.set(V.dez_scroll),
            V.dez_edge.set(V.dez_scroll - 128),
            when(step.eq(64), [V.dez_shake.set(12), broadcast('sfx_thump_boss')]),
        ]),
    ]


def _arena():
    return [
        when(PHASE.eq(4), _escape()),
        when(PHASE.eq(3), _core_walk()),
        when(PHASE.eq(2), _turn()),
        when(PHASE.eq(1), [
            when((X < V.dez_scroll) & ((TIME % 96) < 64), [X.change(1)]),
            when((TIME % 64).eq(60), [V.dez_shake.set(8), broadcast('sfx_thump_boss')]),
            when(HP.eq(0), [PHASE.set(2), TIME.set(0), V.dez_shake.set(32), broadcast('sfx_big_rumble')]),
        ]),
        when(PHASE.eq(0), _entry()),
        when(PHASE.eq(5) & (TIME > 63) & V.grounded, [
            PHASE.set(6), V.s3k_music_override.set(''), call('s3k_act_clear'),
        ]),
    ]


def _procedures(c, decoded):
    procs = []
    steps = {1: ('red_eye', 'fight Red Eye', _red_eye), 2: ('gravity', 'fight the gravity machine', _gravity),
             3: ('arena', 'escape the collapsing station', lambda _: _arena())}
    for act in c['acts']:
        name, label, build = steps[act]
        procs.append(procedure('dez_' + name, build(decoded[f'act{act}']['collision']), label=label))
    if c['has'](1) and c['has'](2):
        procs.append(act_switch(prefix='dez', shift=SHIFT, keep=[
            V.s3k_transition_lock.set(2), V.obj_checkpoint_number.set(0), V.obj_checkpoint_priority.set(0),
            V.s3k_checkpoint_timer.set(0), V.s3k_life_flags.set(0), V.s3k_collision_plane.set(0),
            LOCK.set(1), V.dez_launch_y.set(V.player_y),
        ], then=[call('s3k_checkpoint_save'), broadcast('music_start')]))
    if c['has'](3):
        procs.append(procedure('dez_hang_parts', bosses.hang_parts(), label='hang the parts on the hull', comment=(
            'The hull has moved by now. The emerald, the charge light and the hatch follow it on the same tick. '
            'The core moved before the hull and stays one tick behind.'
        )))
    procs.append(procedure('dez_events', [
        TIME.change(1), when(V.dez_hurt > 0, [V.dez_hurt.change(-1)]),
        when(V.dez_shake > 0, [V.dez_shake.change(-1)]),
        dispatch_act(c['acts'], lambda act: [call('dez_' + steps[act][0])]),
        when((PHASE > 0) & (PHASE < 5), level_bound(bound_left(), bound_right())),
        V.obj_boss_phase.set(PHASE),
    ], label='update Death Egg', comment=(
        'Only the first act drops a sign. Mines spend their 600 ticks on the floor or ceiling. A kick protects '
        'the next eight contacts. A mine must hit spikes first to damage the gravity machine. Its defeat stops the clock '
        'until the private arena loads without a tally. Hit the cover and wait 16 ticks for the core to open. '
        'Breaking the core stops the clock but leaves the birds in play until the ship falls.'
    )))
    return procs


def _transition(c, decoded):
    if not (c['has'](1) and c['has'](2)):
        return []
    ticks = V.s3k_transition_ticks
    return [when(V.s3k_transition_state.eq(3), [
        when(ticks.eq(32), [world.change(2, decoded['act2']['collision'], launch=True), broadcast('sfx_collapse')]),
        when(ticks.eq(68), [broadcast('sfx_launch_go')]),
        when(ticks > 123, [
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), LOCK.set(0),
            V.player_x.set(320), V.player_y.set(-940), V.grounded.set(0), V.vy.set(0), V.vx.set(0),
            V.s3k_card_at.set(V.stage_ticks), when(V.s3k_sidekick, [call('s3k_sidekick_spawn')]),
        ]),
    ])]


def _launch(c, hold):
    ticks = V.s3k_transition_ticks
    return when(V.s3k_transition_state.eq(3), [
        V.player_x.change((320 - V.player_x) / 4), V.rolling.set(1), V.player_pose.set('roll'),
        when(ticks > 67, [V.player_y.set(V.dez_launch_y + (ticks - 68) * (-940 - V.dez_launch_y) / 56)]),
        when(V.s3k_sidekick.eq(1), [V.s3k_p2_player_x.set(V.player_x - 32), V.s3k_p2_player_y.set(V.player_y)]),
    ], else_=hold)


def _results(c, clear):
    if not c['has'](3):
        return clear
    finish = [when(V.s3k_act.eq(3) & PHASE.eq(6) & V.obj_boss_defeated, [
        V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), call('s3k_start_new_level'),
    ])]
    return SIGN['game']['resultsDone'](c, finish) if c['has'](1) else finish


def _shake(c):
    dy = 2 * (V.dez_shake % 2) - 1
    return [when(V.mode.eq('play') & V.s3k_dead.eq(0) & V.opt_shake & (V.dez_shake > 0), [
        V.s3k_shake_y.change(dy), V.camera_y.change(dy),
    ])]


def create_dez_game(*, decoded, rows, **kwargs):
    def restore(act):
        return _restore(act, decoded)

    def after_players(c):
        # finish the machine's turn if a jet or spike killed the player during contacts
        advance = V.s3k_dead.eq(0)
        if c['has'](2):
            advance = advance | V.dez_machine_turn
        return [
            when(advance & V.s3k_transition_state.eq(0), [call('dez_events')]),
            gravity.show(c), bosses.show(c),
        ]

    # the core, emerald and both visible halves of the hatch follow the hull between simulation ticks
    hull = [i for i, row in enumerate(rows, 1) if row['kind'] in ('core', 'emerald')]
    hull.extend([i for i, row in enumerate(rows, 1) if row['kind'] == 'laser'][:2])

    zone = {
        **SIGN['game'], **ENDING_PART, 'titleCard': True, 'controlLock': True, 'playerHold': True, 'killFromBound': True,
        'levelStarted': True,
        'stageState': lambda c: {**ENDING_PART['stageState'](c),
                                  **{'dez_' + field: 0 for field in (*STATE, 'scroll', 'launch_y')}},
        'stageStart': lambda c: [
            V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0), V.dez_saved_gravity.set(1),
        ],
        'loadExtra': lambda c, act: [V.s3k_gravity.set(1), V.dez_lamps.set(0), *restore(act)],
        'mapStart': lambda c: [V.dez_saved_gravity.set(1), V.s3k_card_at.set(CARD_NONE)],
        'checkpointSave': lambda c: [V.dez_saved_gravity.set(V.s3k_gravity), V.dez_saved_lamps.set(V.dez_lamps)],
        'checkpointLoad': lambda c: [
            V.s3k_gravity.set(V.dez_saved_gravity), V.dez_lamps.set(V.dez_saved_lamps), dispatch_act(c['acts'], restore),
        ],
        'gameProcedures': lambda c: _procedures(c, decoded),
        'cameraLock': lambda c: [when(V.dez_intro, [
            V.camera_x.set(224), V.camera_native_x.set(224), V.camera_y.set(-2492), V.camera_native_y.set(-2492),
        ])],
        'blend': lambda c: {'scalars': ['dez_boss_x', 'dez_boss_y'], 'rows': hull} if c['has'](3) else {},
        'viewShake': _shake, 'sidekickMove': travel.sidekick_move, 'playerContacts': travel.player_contacts,
        'afterPlayers': after_players,
        'transitionPlayer': _launch, 'transitionTail': lambda c: _transition(c, decoded),
        'resultsDone': _results, 'startNewLevel': True,
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
