# engine/player/assist.py
# tails assist (sonic 3 a.i.r.'s hybrid style): sonic's up+z call, the cpu tails' fly-to & grab, and the carry

from engine.player import super_forms, tails, tails_carry
from engine.player.tails_carry import CALLING, CARRYING
from engine.core.blocks import V, add, block, broadcast, call, held, when
from engine.objects.rows import all_, any_
from engine.player.physics import abs_, buffered_jump, carried_tick

# detail: engine/NOTES.md#assist
# s3k_sidekick's cpu & carrying values (engine/player/characters.py SIDEKICK_STATE) & Tails_CPU_routine's normal follow
CPU, CARRY, FOLLOW = 1, 4, 6
# the call's reach (tails within |dx| < $C0 & |dy| < $80) & the fly-to's give up (|dx| or |dy| > $100, or the
# flight timer, double_jump_property, under 30)
CALL_X, CALL_Y, GIVE_UP, TIRED = 0xC0, 0x80, 0x100, 30
# a grounded tails jumps & holds the jump this many ticks before his flight starts
TRIGGER = 8
# the fly-to looks this many ticks ahead on both players' speeds, steers outside +-$C & aims $40 over sonic
LOOK, STEER, HOVER = 16, 0xC, 0x40
# the flight's start caps his rise at $200 a frame (2 px)
RISE_CAP = 2
# the regrab cooldown (Flying_carrying_Sonic_flag + 1's $3C) after a jump off, a touch or a hit
COOLDOWN = 0x3C
# the shields whose up+z move can fire beside a call (obj_shield): fire 5 only while tails still stands, lightning 6
FIRE, LIGHTNING = 5, 6

# the assist's shared scalars beside s3k_assist w/ their initial values (engine/player/characters.py adds them to SHARED): the
# trigger countdown (-1 a fresh call the sidekick tick resolves), the regrab cooldown & the fly-to's target distances
STATE = {'s3k_assist_trigger': 0, 's3k_assist_cooldown': 0, 's3k_assist_dx': 0, 's3k_assist_dy': 0}


# the second player's stored copy of a record id (engine/player/characters.py P2, which imports this module)
def _p2(id):
    return V['s3k_p2_' + id]


# locate the carrier in sonic's copy of the map before measuring reach or placing the passenger
def _carrier_y(c):
    y = _p2('player_y')
    if not c['wraps']:
        return y
    copies = block('operator_round', {'NUM': (y - V.player_y) / V.s3k_wrap_px})
    return y - V.s3k_wrap_px * copies


def _reverse(c):
    return super_forms.inverted_zone(c['view'].get('zoneId'))


def _vertical(c, value):
    return value * V.s3k_gravity if _reverse(c) else value


# tails' vy stays in his own s3k_last_gravity until sidekick._pass syncs it
def _p2_vertical(c, value):
    return value * _p2('s3k_last_gravity') if _reverse(c) else value


def _hanging_origin(c):
    y = _carrier_y(c)
    return y + (1 - V.s3k_gravity) * tails_carry.CARRY_DROP if _reverse(c) else y


# tails' pad for this tick (a condition stored as 1 or 0, as the cpu's pad holds them): left & right held, and the
# jump held & pressed (s3k_cpu_press); a key left out stays idle
def _pad(left=None, right=None, jump=None):
    keys = {'held_left': left, 'held_right': right, 'held_jump': jump, 'press': jump}
    return [V['s3k_cpu_' + key].set(value if isinstance(value, int) else add(0, value))
            for key, value in keys.items() if value is not None]


def air_input(c):
    """The body of s3k_assist_input: sonic's airborne up+z calls tails, whatever shield he holds (s3air's rule).

    Tails must follow as the cpu (routine 6) within reach, not hurt, not flying, either grounded or in a jump. Sonic's
    press then keeps a ready lightning double jump, and a ready fire dash only while tails still stands (s3air's
    preventAction); otherwise it is spent, as the port's homing & air dash would carry him off where s3air's own move
    stays put. Only record & shared ids are written: physics_tick also runs inside the swap.
    """
    ready = all_(_p2('s3k_char_state').eq(0), ~_p2('hurt_active'), _p2('grounded') | _p2('s3k_jumping'))
    reach = all_(abs_(_p2('player_x') - V.player_x) < CALL_X, abs_(_carrier_y(c) - V.player_y) < CALL_Y)
    # keep the press only if s3k_shield_air_input can spend it before homing runs
    move_ready = ~V.s3k_shield_used & V.obj_invincibility_ticks.eq(0)
    if super_forms.enabled(c['view'].get('zoneId')):
        move_ready = move_ready & V.s3k_super_active.eq(0)
    keeps = move_ready & (V.obj_shield.eq(LIGHTNING) | (V.obj_shield.eq(FIRE) & _p2('grounded')))
    return [when(all_(V.edge_z, held('up'), V.s3k_p2_pass.eq(0), V.s3k_sidekick.eq(CPU), V.s3k_assist.eq(0),
                      V.s3k_cpu_routine.eq(FOLLOW), V.s3k_assist_cooldown.eq(0), V.air_action_taken.eq(0),
                      ~buffered_jump(), ready, reach), [
        V.s3k_assist.set(CALLING), V.s3k_assist_trigger.set(-1), when(~keeps, [V.edge_z.set(0)]),
    ])]


# Tails_Test_For_Flight's start forced on the cpu tails (which never flies himself): unrolled, flapping state 1, the
# timer full & the rise capped at $200
def _start_flight(c):
    return [
        _p2('rolling').set(0), _p2('s3k_char_state').set(1), _p2('tails_flap').set(1),
        _p2('s3k_char_timer').set(tails.FLIGHT_TIMER), _p2('jump_cut_possible').set(0), _p2('jump_buffer').set(0),
        when(_p2_vertical(c, _p2('vy')) > RISE_CAP, [_p2('vy').set(_p2_vertical(c, RISE_CAP))]),
        V.s3k_assist_trigger.set(0),
    ]


# a fresh call: an airborne (jumping) tails flies at once, a grounded one jumps on this tick's press & holds the jump
# TRIGGER more ticks
def _resolve_call(c):
    return when(_p2('grounded'), [V.s3k_assist_trigger.set(TRIGGER + 1)], else_=_start_flight(c))


# the fly-to's pad: 16 ticks ahead on both speeds, an arrow outside +-$C of sonic's x, and a flap while tails sits
# under the point $40 over sonic (less sonic's own climb or fall); down held lets him come down $40 under sonic, to land
def _fly_to(c):
    dx, dy = V.s3k_assist_dx, V.s3k_assist_dy
    return [
        dx.set(V.player_x - _p2('player_x') + (V.vx - _p2('vx')) * LOOK),
        dy.set(_vertical(c, _carrier_y(c) - V.player_y) + _p2_vertical(c, _p2('vy')) * LOOK),
        when(held('down'), [dy.change(HOVER)], else_=[
            when(abs_(V.vy) * LOOK < HOVER, [dy.change(abs_(V.vy) * LOOK - HOVER)]),
        ]),
        _pad(left=~(dx > -STEER), right=~(dx < STEER), jump=~(dy > 0)),
    ]


# the call's give up: too far, the flight running out or ended, tails hurt, or sonic dead
def _give_up(c):
    far = (abs_(_p2('player_x') - V.player_x) > GIVE_UP) | (abs_(_carrier_y(c) - V.player_y) > GIVE_UP)
    return any_(far, _p2('s3k_char_timer') < TIRED, ~_p2('s3k_char_state').eq(1), _p2('hurt_active'), V.s3k_dead > 0)


# calling: the fresh call resolved, then a grounded tails' held jump counted down to the flight, else the fly-to
def _calling_pad(c):
    trigger = V.s3k_assist_trigger
    return [
        when(trigger.eq(-1), [_resolve_call(c)]),
        when(trigger > 0, [
            *_pad(jump=1), trigger.change(-1), when(trigger.eq(0), _start_flight(c)),
        ], else_=[when(_give_up(c), [V.s3k_assist.set(0)], else_=_fly_to(c))]),
    ]


# carrying (the hybrid style): player 1's left & right steer tails, up held or a z press flaps him up, and down (a
# down+z lets go) drops the flap so he glides down
def _carry_pad():
    flap = ~held('down') & (held('up') | V.edge_z)
    return _pad(left=held('left'), right=held('right'), jump=flap)


# Tails_Check_Screen_Boundaries stops tails at the level's edge & sonic hangs from him. the port's zones bound sonic
# alone, so where one just moved the hung sonic, tails stops there too
def _level_edge(c):
    if not super_forms.enabled(c['view'].get('zoneId')):
        return []
    x = _p2('player_x')
    return when(V.obj_boss_controlled & ~x.eq(V.player_x), [
        x.set(V.player_x), _p2('vx').set(0), _p2('ground_speed').set(0),
    ])


def pad(c):
    """The cpu pad while the assist runs, in place of Tails_CPU_Control's routines (sidekick_ai.tick, player 1 live).

    Calling, tails flies to sonic on the fly-to's pad; carrying, player 1's own keys fly him. c is engine/game.py's.
    """
    return [when(V.s3k_assist.eq(CARRYING), [_level_edge(c), *_carry_pad()], else_=_calling_pad(c))]


# the assist ends: tails back to the cpu (a carry's s3k_sidekick 4 -> 1, his routine still 6, still flying until he
# lands) w/ the regrab cooldown, and the carried pose this tick's pose pass already set drops
def _end(cooldown):
    return [V.s3k_assist.set(0), V.s3k_assist_trigger.set(0), V.s3k_assist_cooldown.set(cooldown),
            when(V.s3k_sidekick.eq(CARRY), [V.s3k_sidekick.set(CPU)]),
            when(V.obj_player_pose.eq('carried'), [V.obj_player_pose.set('')])]


# a zone's own carrier taking over (marble garden's act 2 tails) ends any call, & a carry lets sonic go into the
# zone's hands, w/o a cooldown
def drop():
    return when(V.s3k_assist > 0, [when(V.s3k_assist.eq(CARRYING), [V.obj_boss_controlled.set(0)]), *_end(0)])


# the drop when something else takes tails: a zone's scripted (3) or parked (5) sidekick, a kill's fly-in (2) or
# sonic's death; a carry lets sonic go unless his kill already did, w/o a cooldown
def _guard():
    taken = ~(V.s3k_sidekick.eq(CPU) | V.s3k_sidekick.eq(CARRY)) | (V.s3k_dead > 0)
    return when((V.s3k_assist > 0) & taken, [
        when(V.s3k_assist.eq(CARRYING) & V.s3k_dead.eq(0), [V.obj_boss_controlled.set(0)]),
        *_end(0),
    ])


# the sidekick tick's head (engine/player/sidekick.py, before the cpu, player 1 live): the regrab cooldown counts down & a
# zone's take since the last tick ends the assist; c is engine/game.py's
def head(c):
    return [when(V.s3k_assist_cooldown > 0, [V.s3k_assist_cooldown.change(-1)]), _guard()]


# the carried pose at once, as engine/objects/runtime.py's pose pass holds it from the next tick (it ran before tails' pass)
def _carried_pose():
    return [V.obj_player_pose.set('carried'), V.obj_player_pose_object.set(0), V.obj_player_pose_facing.set(V.facing),
            V.obj_player_pose_ticks.set(1), V.obj_player_anchor_x.set(V.player_x), V.obj_player_anchor_y.set(V.player_y)]


# sub_1459E: a flying tails (cooldown out) takes a free sonic inside Tails_Carry_Sonic's box (standing or not, as the
# rom's test has no air check), sfx_Grab
def _grab(c):
    tx, ty = _p2('player_x'), _carrier_y(c)
    free = all_(V.obj_controlled.eq(0), V.obj_boss_controlled.eq(0), ~V.hurt_active, V.s3k_dead.eq(0),
                V.spin_charge.eq(0))
    # loc_1456C checks spin_dash_flag, which also holds the tunnel's forced roll between crossings
    if c['view'].get('zoneId') == 'flying-battery':
        free = free & V.fbz_forced_roll.eq(0)
    if super_forms.enabled(c['view'].get('zoneId')):
        free = free & V.s3k_ring_hold.eq(0) & V.s3k_transition_lock.eq(0)
        if c['playerHold']:
            free = free & V.s3k_player_hold.eq(0)
    return when(all_(_p2('s3k_char_state').eq(1), V.s3k_assist_cooldown.eq(0), free,
                     *tails_carry.grab_box(V.player_x, _vertical(c, V.player_y), tx, _vertical(c, ty))), [
        V.obj_boss_controlled.set(1), V.s3k_jumping.set(0),
        *tails_carry.grab(tx, _hanging_origin(c), _p2('vx'), _p2('vy'), _p2('facing')),
        V.s3k_last_gravity.set(V.s3k_gravity) if _reverse(c) else [],
        V.s3k_assist.set(CARRYING), V.s3k_sidekick.set(CARRY), broadcast('sfx_char_grab'), *_carried_pose(),
    ])


def _touching(c):
    if not _reverse(c):
        return tails_carry.touching()
    feet = V.player_y - _vertical(c, V.collision_radius + 2)
    checks = [V.obj_ay.set(0)]
    for x, y in ((V.player_x, feet), (V.player_x - 12, V.player_y), (V.player_x + 12, V.player_y)):
        checks.extend([*tails_carry.probe_at(x, y), when(V.s3k_probe_solid, [V.obj_ay.set(1)])])
    return checks


# Tails_Carry_Sonic after his move: a hit, launch or kill let go from outside, as a giant ring's hold or the act's
# transition taking sonic does; tails grounded, hurt or no longer flying drops sonic as he was (Tails_Stand_Path, no
# cooldown); down+z jumps off; else sonic hangs under him & a floor or wall by him lets go w/ y_vel -$100 (loc_1445A)
def _carrying(c):
    taken = ~V.obj_boss_controlled | (V.s3k_ring_hold > 0) | (V.s3k_transition_lock > 0)
    if super_forms.enabled(c['view'].get('zoneId')) and c['playerHold']:
        taken = taken | (V.s3k_player_hold > 0)
    tails_down = any_(_p2('grounded'), _p2('hurt_active'), ~_p2('s3k_char_state').eq(1))
    hung = tails_carry.hang(_p2('player_x'), _hanging_origin(c), _p2('vx'), _p2('vy'), _p2('facing'))
    jump = tails_carry.jump_off()
    if super_forms.enabled(c['view'].get('zoneId')):
        # release before the remaining solids check the jump-off position this tick
        jump.extend([V.obj_controlled.set(0), V.s3k_jumping.set(1)])
    if _reverse(c):
        # hang, jump-off & forced release write vy in the current gravity, like travel._leave
        hung.append(V.s3k_last_gravity.set(V.s3k_gravity))
        jump.extend([V.vy.set(_vertical(c, V.vy)), V.s3k_last_gravity.set(V.s3k_gravity)])
    return when(taken, [V.obj_boss_controlled.set(0), *_end(COOLDOWN)], else_=[when(tails_down, [
        V.obj_boss_controlled.set(0), *_end(0),
    ], else_=[when(V.edge_z & held('down'), [*jump, *_end(COOLDOWN)], else_=[
        *hung, call('s3k_wrap_tick') if c['wraps'] else [],
        # sonic crosses switches below tails, with his own plane and trigger history, even on the grab tick
        call('s3k_path_tick'), *_touching(c),
        when(V.obj_ay, [V.obj_boss_controlled.set(0), V.vx.set(0), V.vy.set(_vertical(c, 1)), *_end(COOLDOWN)]),
    ])])])


def after_pass(c):
    """Tails_Carry_Sonic's part of the assist after tails' pass (engine/player/sidekick.py tick, player 1 live).

    Calling, the grab; carrying, the hang & its releases. c is engine/game.py's.
    """
    steps = [
        _guard(),
        when(V.s3k_assist.eq(CALLING), [_grab(c)]),
        when(V.s3k_assist.eq(CARRYING), [_carrying(c)]),
    ]
    # an idle assist skips all three tests
    return [when(V.s3k_assist > 0, steps)] if super_forms.enabled(c['view'].get('zoneId')) else steps


# s3k_assist_hold's body, sonic's own tick while tails carries him (object_control 3: no moves, Sonic_Control's timers,
# water & keys); the hang after tails' pass places him
def hold_tick():
    return carried_tick([V.previous_x.set(V.player_x), V.previous_y.set(V.player_y)])


# a stage start (engine/player/characters.py stage_start, every mode) & the sidekick's spawn drop any call or carry
def reset():
    return [V.s3k_assist.set(0), V.s3k_assist_trigger.set(0), V.s3k_assist_cooldown.set(0)]
