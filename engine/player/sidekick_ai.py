# engine/player/sidekick_ai.py
# cpu tails' pad & fly-in (Tails_CPU_Control routines $0-$8) from player 1's recorded history, run before the swap

from engine.player import assist
from engine.core.blocks import L, V, floor, held, repeat, when
from engine.objects.rows import all_
from engine.player.physics import abs_
from engine.player.tails import ANIM

# detail: engine/NOTES.md#sidekick_ai
# Pos_table & Stat_table hold 64 frames ($100 bytes of 4), read 16 frames behind the newest ((16 << 2) + 4 behind
# Pos_table_index, which already points past it)
HISTORY = 64
DELAY = 16
# a Stat_table entry packed into one number: Ctrl_1_logical's held keys (Genesis' up, down, left & right bits, then
# jump for A/B/C), the jump's press & status' Status_Facing (left) & Status_Push
BITS = {'up': 1, 'down': 2, 'left': 4, 'right': 8, 'jump': 16, 'press': 32, 'face_left': 64, 'push': 128}
# Tails_CPU_routine's entries this module runs; $A and up are the zones' scripted ones (s3k_sidekick 3)
ROUTINE = {'init': 0, 'respawn': 2, 'fly_in': 4, 'follow': 6, 'spindash': 8}
# the cpu pad's held actions (engine/player/characters.py CPU_ACTIONS, which imports this module)
_PAD = ('left', 'right', 'up', 'down', 'jump')
# tails' width_pixels & height_pixels, Render_Sprites' on-screen margins
_EXTENT = 0x18
# Tails_FlySwim_Unknown & sub_13EFC: 5 s off screen sends him back to Tails_Catch_Up_Flying
_OFF_SCREEN_LIMIT = 5 * 60
# the first zone-scripted routine; a stage start or respawn sends the cpu's own ($0-$8) back to $0 (loc_13A10)
_SCRIPTED = 0xA

# the shared scalars (never swapped) w/ their initial values: the history's write slot & read slot, the reset keys
# (the stage tick & respawn count last seen), Level_frame_counter at the tick, the read entry (Tails_CPU_target_X/Y &
# its packed bits), the steering's distance, step & branch, the pad's jump press & the auto jump
STATE = {
    's3k_cpu_index': 1, 's3k_cpu_read': 1, 's3k_cpu_seen_tick': -1, 's3k_cpu_seen_respawns': -1, 's3k_cpu_frame': 0,
    's3k_cpu_target_x': 0, 's3k_cpu_target_y': 0, 's3k_cpu_stat': 0, 's3k_cpu_dx': 0, 's3k_cpu_dy': 0,
    's3k_cpu_step': 0, 's3k_cpu_branch': 0, 's3k_cpu_press': 0, 's3k_cpu_auto_jump': 0,
}
# the history lists w/ their initial items: Pos_table's x & y and Stat_table's packed entries
LISTS = {'s3k_cpu_pos_x': [0] * HISTORY, 's3k_cpu_pos_y': [0] * HISTORY, 's3k_cpu_stat_table': [0] * HISTORY}


# the second player's stored copy of a record id (engine/player/characters.py P2, which imports this module)
def _p2(id):
    return V['s3k_p2_' + id]


# Level_frame_counter & mask == 0
def _every(mask):
    return (V.s3k_cpu_frame % (mask + 1)).eq(0)


# a bit of the read entry as 0 or 1, & as a condition
def _bit_value(name):
    return floor(V.s3k_cpu_stat / BITS[name]) % 2


def _bit(name):
    return _bit_value(name).eq(1)


# render_flags bit 7 for tails: his $18 px extents meet the view, his y folded onto the camera's copy of a wrapping
# act as his draw is (engine/player/sidekick.py _fold, the last tick's)
def _p2_on_screen(view):
    return all_(abs_(_p2('player_x') - V.camera_x) < view['halfWidth'] + _EXTENT,
                abs_(_p2('player_y') - V.camera_y - V.s3k_sidekick_fold_y) < view['height'] / 2 + _EXTENT)


# anim 8 (ducking) as the engine shows it: grounded & stopped, not rolling or revving, w/ down held last tick
def _ducking():
    return all_(_p2('grounded'), ~_p2('rolling'), _p2('spin_charge').eq(0), _p2('ground_speed').eq(0),
                _p2('down_prev'))


def _set_pad(**values):
    return [V['s3k_cpu_held_' + action].set(value) for action, value in values.items()]


# Reset_Player_Position_Array: every entry at player 1's position w/ a clear Stat_table, at a stage start or respawn,
# which reloads the level in s3k: the cpu's own routines start over at $0 & the auto jump clears. a tails waiting or
# flying in keeps his routine: only an act switch's fresh stage clock finds him so (a reload respawns him first)
def _history_reset():
    return [
        L.s3k_cpu_pos_x.clear(), L.s3k_cpu_pos_y.clear(), L.s3k_cpu_stat_table.clear(),
        repeat(HISTORY, [L.s3k_cpu_pos_x.append(V.player_x), L.s3k_cpu_pos_y.append(V.player_y),
                         L.s3k_cpu_stat_table.append(0)]),
        V.s3k_cpu_index.set(1), V.s3k_cpu_auto_jump.set(0), V.s3k_cpu_flight_timer.set(0),
        when((V.s3k_cpu_routine < _SCRIPTED) & ~(V.s3k_sidekick.eq(2) & (V.s3k_cpu_routine > 0)), [
            V.s3k_cpu_routine.set(ROUTINE['init']),
        ]),
    ]


# Sonic_RecordPos: player 1's position, held keys, jump press (none while dead: edge_z holds) & status into the
# write slot, then the read slot's entry (16 frames back) into the target & s3k_cpu_stat
def _record():
    recorded = {'up': held('up'), 'down': held('down'), 'left': held('left'), 'right': held('right'),
                'jump': held('jump'), 'press': V.edge_z & V.s3k_dead.eq(0), 'face_left': V.facing < 0, 'push': V.player_pose.eq('push')}
    index, read = V.s3k_cpu_index, V.s3k_cpu_read
    return [
        V.s3k_cpu_stat.set(0), *(when(condition, [V.s3k_cpu_stat.change(BITS[name])])
                                 for name, condition in recorded.items()),
        L.s3k_cpu_pos_x.replace(index, V.player_x), L.s3k_cpu_pos_y.replace(index, V.player_y),
        L.s3k_cpu_stat_table.replace(index, V.s3k_cpu_stat),
        index.set(index % HISTORY + 1), read.set((index - (DELAY + 2)) % HISTORY + 1),
        V.s3k_cpu_target_x.set(L.s3k_cpu_pos_x[read]), V.s3k_cpu_target_y.set(L.s3k_cpu_pos_y[read]),
        V.s3k_cpu_stat.set(L.s3k_cpu_stat_table[read]),
    ]


# loc_13AF4 / loc_13B18: a generic act's start, tails still & facing right under his own control (the zones' own
# starts, AIZ1's plane & CNZ1's carry among them, set their routines themselves; the spawn places him). a tails a zone
# hands to the fly-in w/o a routine (s3k_sidekick 2, as AIZ1's parked one) goes on to the catch-up instead
def _init():
    return [when(V.s3k_sidekick.eq(2), [V.s3k_cpu_routine.set(ROUTINE['respawn'])], else_=[
        *(_p2(id).set(0) for id in ['vx', 'vy', 'ground_speed', 'obj_controlled']), _p2('facing').set(1),
        V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(ROUTINE['follow']), V.s3k_cpu_flight_timer.set(0),
    ])]


# Tails_Set_Flying_Animation while the cpu flies him: no physics pass runs under s3k_sidekick 2, so the routine keeps
# his animation (engine/player/tails.py pose's own pick & count) on the flight
def _flying_anim():
    anim, ticks = _p2('tails_anim'), _p2('tails_anim_ticks')
    return [when(anim.eq(ANIM['fly']), [ticks.change(1)], else_=[anim.set(ANIM['fly']), ticks.set(0)])]


# sub_13ECA: tails parked far off at ($7F00, 0) under object control to wait for Tails_Catch_Up_Flying
def _respawn():
    return [
        V.s3k_cpu_flight_timer.set(0), V.s3k_cpu_routine.set(ROUTINE['respawn']), V.s3k_sidekick.set(2),
        _p2('grounded').set(0), _p2('obj_standing').set(0), _p2('player_x').set(0x7F00), _p2('player_y').set(0),
        _p2('s3k_char_state').set(0),
    ]


# Tails_Catch_Up_Flying: on a 64-frame beat while player 1 is free, tails appears $C0 above him (y up) flying,
# every move & timer cleared (Tails_Set_Flying_Animation's pose)
def _catch_up():
    cleared = ['vx', 'vy', 'ground_speed', 's3k_char_state', 'move_lock', 'spin_charge', 'rolling', 'grounded',
               'obj_standing', 'invulnerable_ticks', 's3k_shoes_ticks']
    fly = [when(_every(0x3F) & ~V.obj_controlled, [
        V.s3k_cpu_routine.set(ROUTINE['fly_in']), _p2('player_x').set(V.player_x), V.s3k_cpu_target_x.set(V.player_x),
        V.s3k_cpu_target_y.set(V.player_y), _p2('player_y').set(V.player_y + 0xC0),
        *(_p2(id).set(0) for id in cleared), _p2('player_pose').set('fly'),
    ]), *_flying_anim()]
    # only a drown delays the fly-in. sink through the floor like s3k_air_sink, then wait off screen
    sinking = _p2('s3k_dead_ticks')
    return [when(sinking > 0, [
        _p2('player_y').change(_p2('vy')), _p2('vy').change(-16 / 256),
        sinking.change(-1), when(sinking.eq(0), _respawn()),
    ], else_=fly)]


# loc_13C50's x step: |dx| / 16 up to 12, plus player 1's whole x speed & 1; one that would pass the target lands
# on it (dx 0), and tails faces his way
def _fly_x():
    dx, step = V.s3k_cpu_dx, V.s3k_cpu_step
    return [
        dx.set(_p2('player_x') - V.s3k_cpu_target_x),
        when(~dx.eq(0), [
            step.set(floor(abs_(dx) / 16)), when(step > 12, [step.set(12)]), step.change(abs_(floor(V.vx)) + 1),
            when(dx > 0, [_p2('facing').set(-1)], else_=[_p2('facing').set(1)]),
            when(step < abs_(dx), [when(dx > 0, [_p2('player_x').change(0 - step)], else_=[_p2('player_x').change(step)])],
                 else_=[_p2('player_x').set(V.s3k_cpu_target_x), dx.set(0)]),
        ]),
    ]


# loc_13CBE: 1 px a tick toward the target's y (a last step under a pixel lands on it); the arrival reads the
# distance from before the step
def _fly_y():
    dy = V.s3k_cpu_dy
    return [
        dy.set(_p2('player_y') - V.s3k_cpu_target_y),
        when(abs_(dy) > 1, [when(dy > 0, [_p2('player_y').change(-1)], else_=[_p2('player_y').change(1)])],
             else_=[_p2('player_y').set(V.s3k_cpu_target_y)]),
    ]


# loc_13CD2: on the target w/ player 1 alive, tails drops into play in the air facing right under his own control,
# on player 1's plane & priority (top_solid_bit, lrb_solid_bit & art_tile's priority)
def _arrive():
    return [
        V.s3k_cpu_routine.set(ROUTINE['follow']), V.s3k_sidekick.set(1),
        *(_p2(id).set(0) for id in ['vx', 'vy', 'ground_speed', 'grounded', 'obj_standing', 'move_lock']),
        _p2('facing').set(1), _p2('player_pose').set('fall'), _p2('s3k_collision_plane').set(V.s3k_collision_plane),
        _p2('s3k_player_priority').set(V.s3k_player_priority),
    ]


# Tails_FlySwim_Unknown: 5 s off screen sends him back to wait (parked at 0, 0); on screen the timer clears &
# he keeps flying; then he flies to player 1's position 16 frames back & lands on it
def _fly_in(view):
    return [
        *_flying_anim(),
        when(_p2_on_screen(view), [V.s3k_cpu_flight_timer.set(0), _p2('grounded').set(0), _p2('player_pose').set('fly')],
             else_=[V.s3k_cpu_flight_timer.change(1)]),
        when(~(V.s3k_cpu_flight_timer < _OFF_SCREEN_LIMIT), [
            V.s3k_cpu_flight_timer.set(0), V.s3k_cpu_routine.set(ROUTINE['respawn']), _p2('grounded').set(0),
            _p2('obj_standing').set(0), _p2('player_x').set(0), _p2('player_y').set(0), _p2('player_pose').set('fly'),
        ], else_=[
            *_fly_x(), *_fly_y(),
            when(all_(V.s3k_cpu_dx.eq(0), V.s3k_cpu_dy.eq(0), V.s3k_dead.eq(0)), _arrive()),
        ]),
    ]


# sub_13EFC: off screen for 5 s, tails respawns; on screen the timer clears. Tails_CPU_interact's early respawn
# (the stood-on object's code word changed: it unloaded under him) has no row counterpart
def _off_screen(view):
    return [
        when(_p2_on_screen(view), [V.s3k_cpu_flight_timer.set(0)], else_=[
            V.s3k_cpu_flight_timer.change(1), when(~(V.s3k_cpu_flight_timer < _OFF_SCREEN_LIMIT), _respawn()),
        ]),
    ]


# loc_13DF2: far ($30+) from the target, the pad holds toward it in place of player 1's arrows, and a moving tails
# facing it gains a pixel; on it, he takes player 1's facing. s3k_cpu_dx ends as |dx|
def _toward():
    dx = V.s3k_cpu_dx
    moving = ~_p2('ground_speed').eq(0)
    return [
        dx.set(dx - _p2('player_x')),
        when(dx < 0, [
            dx.set(0 - dx), when(~(dx < 0x30), _set_pad(left=1, right=0)),
            when(moving & (_p2('facing') < 0), [_p2('player_x').change(-1)]),
        ], else_=[when(dx > 0, [
            when(~(dx < 0x30), _set_pad(left=0, right=1)),
            when(moving & (_p2('facing') > 0), [_p2('player_x').change(1)]),
        ], else_=[_p2('facing').set(1), when(_bit('face_left'), [_p2('facing').set(-1)])])]),
    ]


# loc_13E64 & loc_13E7C: the auto jump holds jump until tails lands; then, close ($40) or on a 256-frame beat, a
# target $20+ above him tries a jump (branch 1)
def _height_test():
    branch = V.s3k_cpu_branch
    return [
        branch.set(2),
        when(V.s3k_cpu_auto_jump, [
            V.s3k_cpu_held_jump.set(1), when(~_p2('grounded'), [branch.set(0)], else_=[V.s3k_cpu_auto_jump.set(0)]),
        ]),
        when(branch.eq(2), [
            branch.set(0),
            when((_every(0xFF) | (V.s3k_cpu_dx < 0x40)) & ~(V.s3k_cpu_target_y - _p2('player_y') < 0x20), [branch.set(1)]),
        ]),
    ]


# loc_13DA6 .. loc_13EB8: player 1's pad from 16 frames back, aimed $20 behind (left of) him unless he stands on an
# object or runs at $400+; a tails pushing a wall player 1 wasn't pushing tries a jump at once
def _steer():
    return [
        V.s3k_cpu_dx.set(V.s3k_cpu_target_x),
        when(~(V.obj_standing > 0) & (V.ground_speed < 4), [V.s3k_cpu_dx.change(-0x20)]),
        V.s3k_cpu_branch.set(0),
        when(_p2('player_pose').eq('push') & ~_bit('push'), [V.s3k_cpu_branch.set(1)],
             else_=[*_toward(), *_height_test()]),
        # loc_13E9C: on a 64-frame beat, unless ducking, jump held & pressed & the auto jump set
        when(V.s3k_cpu_branch.eq(1) & _every(0x3F) & ~_ducking(), [
            V.s3k_cpu_held_jump.set(1), V.s3k_cpu_press.set(1), V.s3k_cpu_auto_jump.set(1),
        ]),
    ]


# loc_13D4A: player 1 dead, tails flies (to his history, landing once he lives again); else the off-screen rule, then
# a free tails stopped under a slope's move_lock goes for the spindash ($8) & the pad steers him
def _follow(view):
    return when(V.s3k_dead > 0, [
        V.s3k_cpu_routine.set(ROUTINE['fly_in']), V.s3k_sidekick.set(2), _p2('spin_charge').set(0),
        _p2('grounded').set(0), _p2('obj_standing').set(0), _p2('player_pose').set('fly'), *_flying_anim(),
    ], else_=[
        *_off_screen(view),
        when(V.s3k_sidekick.eq(1), [
            # a rider can jump off or pump a barrel without the steering step nudging his x
            *(V['s3k_cpu_held_' + action].set(_bit_value(action)) for action in _PAD),
            V.s3k_cpu_press.set(_bit_value('press')),
            when(_p2('obj_controlled'), [
                # a ride can spend player 1's press before the history sees it. use the rider's last pad for that edge
                when(V.s3k_cpu_held_jump & ~_p2('z_prev'), [V.s3k_cpu_press.set(1)]),
            ], else_=[
                when((_p2('move_lock') > 0) & _p2('ground_speed').eq(0), [V.s3k_cpu_routine.set(ROUTINE['spindash'])]),
                *_steer(),
            ]),
        ]),
    ])


# loc_13F40: down held, facing player 1; ducked he presses jump to rev, revving he taps jump every 32 frames, and on
# a 128-frame beat the pad lets go (the release) & he follows again ($6). as in the ROM it runs on past sub_13EFC's
# respawn, so that beat can still set $6 (he then waits parked under s3k_sidekick 2 until the timer respawns him)
def _spindash(view):
    release = [*_set_pad(down=0, jump=0), V.s3k_cpu_press.set(0), V.s3k_cpu_routine.set(ROUTINE['follow'])]
    tap = [V.s3k_cpu_held_jump.set(1), V.s3k_cpu_press.set(1)]
    return [
        *_off_screen(view),
        when(_p2('move_lock').eq(0), [when(_p2('spin_charge') > 0, [
            V.s3k_cpu_held_down.set(1), when(_every(0x7F), release, else_=[when(_every(0x1F), tap)]),
        ], else_=[when(_p2('ground_speed').eq(0), [
            _p2('facing').set(1), when(~(_p2('player_x') < V.player_x), [_p2('facing').set(-1)]),
            V.s3k_cpu_held_down.set(1), when(_every(0x7F), release, else_=[when(_ducking(), tap)]),
        ])])]),
    ]


# Tails_CPU_Control_Index over the routines this module runs, one per tick
def _routines(view):
    routine = V.s3k_cpu_routine
    chain = when(routine.eq(ROUTINE['spindash']), _spindash(view))
    for name, body in [('follow', _follow(view)), ('fly_in', _fly_in(view)), ('respawn', _catch_up()),
                       ('init', _init())]:
        chain = when(routine.eq(ROUTINE[name]), body, else_=[chain])
    return chain


def tick(c):
    """The cpu's tick before the swap while s3k_sidekick > 0: player 1's history, then Tails_CPU_Control.

    The history records in every sidekick state, resetting on a stage start or respawn. The cpu (s3k_sidekick 1, 2 or
    the carry's 4) starts the pad idle (Ctrl_2_logical from the absent second pad), runs its routine or the tails
    assist's pad & turns the jump press into the stored z_prev, so the swap's edge_z is Ctrl_2_pressed_logical.
    """
    # a tick the history didn't see last (a stage start, or the sidekick back after a pause) or a respawn
    stale = ~V.s3k_cpu_seen_tick.eq(V.stage_ticks) | ~V.s3k_cpu_seen_respawns.eq(V.s3k_respawns)
    return [
        V.s3k_cpu_frame.set(V.stage_ticks + 1),
        when(stale, _history_reset()),
        V.s3k_cpu_seen_tick.set(V.stage_ticks + 1), V.s3k_cpu_seen_respawns.set(V.s3k_respawns),
        *_record(),
        when(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(2) | V.s3k_sidekick.eq(assist.CARRY), [
            *_set_pad(**dict.fromkeys(_PAD, 0)), V.s3k_cpu_press.set(0),
            # the tails assist's pad (engine/player/assist.py) stands in for the routines while it runs
            when(V.s3k_assist.eq(0), [_routines(c['view'])], else_=assist.pad(c)),
            _p2('z_prev').set(1 - V.s3k_cpu_press),
        ]),
    ]
