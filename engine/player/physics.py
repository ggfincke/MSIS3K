# engine/player/physics.py
# sonic's input, ground & air moves, water, damage, death & per-tick order, w/ the carried & boss-touch fragments

from collections.abc import Callable
from typing import TypedDict

from engine.core.blocks import L, V, abs_, add, broadcast, call, clamp, cos, div, held, math, procedure, repeat, sin, when
from engine.objects.rows import put
from engine.player import super_forms

GROUND_GRACE_TICKS = 6


def sqrt(n):
    return math('sqrt', n)


def sq(n):
    return n * n


def between(n, lo, hi):
    return ~(n < lo) & ~(n > hi)


def cap_wet_stomp():
    return when(V.in_water & V.stomp_active, [when(V.vy < -9, [V.vy.set(-9)])])


# a replacement air move owns its landing; it cannot carry the bubble stomp's pending bounce
def clear_shield_action():
    return [V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0), V.s3k_spring_down_pending.set(0)]


# drop any active air move on this tick & re-arm homing, air boost and shield move for release
def reset_air_moves():
    return [
        call('s3k_cancel_air_moves'),
        V.air_action_used.set(0), V.air_boost_used.set(0), V.s3k_shield_used.set(0),
    ]


# edge detection compares against the keys held when the previous tick, reset or carried tick finished
def record_input():
    return [V.z_prev.set(held('jump')), V.x_prev.set(held('boost')), V.down_prev.set(held('down'))]


# machinery and the boss carry sonic instead of physics_tick; these timers must keep counting under any carrier
def carried_countdowns():
    timers = ('invulnerable_ticks', 'water_splash_ticks', 's3k_shoes_ticks')
    return [when(V[id] > 0, [V[id].change(-1)]) for id in timers]


# a carried sonic drops every move & ground state; the zone's carriers and the default share it
def clear_actions():
    cleared = (
        'grounded', 'ground_speed', 's3k_water_running', 'obj_standing',
        'rolling', 'spin_charge', 'skid_active', 'homing_active', 'stomp_active', 'boost_active', 's3k_boost_direction',
        'air_dash_ticks', 'dash_recovery_ticks', 'air_boost_ticks', 'air_action_used', 'air_boost_used',
        'target_valid', 'hit_request', 'jump_buffer', 'coyote_ticks', 'jump_cut_possible',
    )
    return [*(V[id].set(0) for id in cleared), V.player_pose.set('fall')]


# a carried player's tick in Sonic_Control's order under object_control (Sonic_Display's timers, then Sonic_Water on
# the carrier's position): moves dropped (clear false keeps them), timers counted, the carrier's body, the water
# response (water false: the body runs its own) & the keys recorded for the next edge
def carried_tick(body, *, clear=True, water=True):
    return [
        clear_actions() if clear else [], *carried_countdowns(), body,
        call('physics_update_water') if water else [], *record_input(),
    ]


# a scripted knockback w/o a hit (AIZ's knockout, loc_67712): Player_1 routine 4 at (vx, vy) px a tick, y up (x_vel
# -$200 & y_vel -$400 are -2 & 4), facing away by default, w/o ring or shield loss, invulnerability (bar the landing's
# 120) or zone hurt release; vy carries a tick's gravity, as the arc adds it before moving & Sonic_Hurt moves first
def knockback(*, vx, vy, facing=None):
    # a block vx compares as NaN in js (vx<0 is false), so its default facing is -1
    if facing is None:
        facing = 1 if not isinstance(vx, dict) and vx < 0 else -1
    return [
        call('s3k_cancel_air_moves'), V.obj_boss_controlled.set(0), V.obj_tunnel.set(0), V.obj_controlled.set(0),
        V.s3k_water_running.set(0),
        V.grounded.set(0), V.ground_speed.set(0), V.rolling.set(0), V.spin_charge.set(0), V.homing_active.set(0),
        V.stomp_active.set(0), V.skid_active.set(0), V.skid_ticks.set(0),
        V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0), V.boost_active.set(0),
        V.air_action_used.set(1), V.jump_cut_possible.set(0), V.coyote_ticks.set(0), V.jump_buffer.set(0),
        V.hurt_active.set(1), V.s3k_hurt_ticks.set(0), V.s3k_jumping.set(0), V.s3k_hurt_facing.set(facing),
        V.facing.set(facing), V.player_pose.set('hurt'),
        # vy may be a literal, so add() keeps the gravity a block sum as the js writes it
        V.vx.set(vx), when(V.in_water, [V.vy.set(add(vy, 16 / 256))], else_=[V.vy.set(add(vy, 48 / 256))]),
    ]


# a boss touch (Touch_Enemy's boss path, negating x_vel, y_vel & ground_vel) after physics_enemy_hit; a homing hit
# keeps the straight-up rebound & sound false leaves sfx_boss_hit to boss_hit. last (a boss's own body, via boss_hit)
# keeps sonic in the ball & off the body as Touch_Enemy does on every hit: engine/NOTES.md#boss_rebound
def boss_rebound(*, sound=True, last=None):
    boss = last is not None
    move = V.homing_active | (V.hit_request > 0)
    if boss:
        move = move | (((V.air_boost_ticks > 0) | V.stomp_active) & ~V.grounded)
    # physics_enemy_hit only stops homing & requested hits, so the move stops here; obj_ax, free once the move skips
    # the negation, holds the distance, & a hit dead on the centre keeps the straight-up rebound
    pop = [V.vx.set(0), V.ground_speed.set(0), when(last & (V.obj_player_dy > 0), [
        V.obj_ax.set(sqrt(V.obj_distance)), when(V.obj_ax > 1, [
            V.vx.set((0 - V.obj_player_dx) / V.obj_ax * V.s3k_rebound_speed),
            V.vy.set((0 - V.obj_player_dy) / V.obj_ax * V.s3k_rebound_speed),
        ]),
    ])] if boss else None
    # the sum turns the move test into the 0 or 1 obj_phase holds
    return [
        V.obj_ax.set(V.vx), V.obj_ay.set(V.vy), V.obj_phase.set(add(0, move)), call('physics_enemy_hit'),
        when(V.obj_phase.eq(0), [
            V.vx.set(0 - V.obj_ax), V.vy.set(0 - V.obj_ay), V.ground_speed.set(0 - V.ground_speed),
        ], else_=pop),
        V.air_action_used.set(1) if boss else [],
        V.hit_request.set(0), broadcast('sfx_boss_hit') if sound else [],
    ]


# a boss's attacking touch (sub_48A8C, sub_5682E, MGZ2_SpecialCheckHit): hit takes the hit point & opens the flash's
# cooldown, then the rebound; the last hit point runs defeat in place of sfx_BossHit, which only a surviving hit plays
def boss_hit(*, hit, defeated=None, defeat=None):
    defeated = V.obj_boss_hp < 1 if defeated is None else defeated
    return [*hit, *boss_rebound(sound=False, last=defeated), when(defeated, defeat, else_=[broadcast('sfx_boss_hit')])]


# engine/game.py owns the session values (mode, stage index & ticks, checkpoint, kill line)
_PLAYER_STATE = {
    'player_x': 0, 'player_y': 11, 'vx': 0, 'vy': 0, 'ground_speed': 0, 'surface_angle': 0,
    'grounded': 0, 'facing': 1, 'rings': 0, 'boost': 100,
    'checkpoint_facing': 1, 'lives': 3, 'deaths': 0,
    'z_prev': 0, 'x_prev': 0, 'down_prev': 0, 'rolling': 0, 'spin_charge': 0, 'player_pose': 'idle',
    'air_action_used': 0, 'air_boost_used': 0, 'air_action_taken': 0, 'jump_buffer': 0, 'coyote_ticks': 0,
    'jump_cut_possible': 0,
    'invulnerable_ticks': 0, 'ring_loss': 0, 'target_x': 0, 'target_y': 0, 'target_valid': 0, 'target_index': 0,
    'homing_active': 0, 'hit_request': 0, 'stomp_active': 0, 'launch_vx': 0, 'launch_vy': 10,
    'launch_preserve_vx': 0,
    'boost_active': 0, 'air_boost_ticks': 0, 'air_dash_ticks': 0, 'dash_recovery_ticks': 0, 'dash_direction': 1,
    'collision_radius': 11, 'peak_speed': 0, 'ground_angle_abs_peak': 0,
    'input_axis': 0, 'edge_z': 0, 'edge_x': 0, 'edge_down': 0, 'move_lock': 0,
    'skid_active': 0, 'skid_ticks': 0, 'skid_facing': 1,
    'in_water': 0, 'water_index': 0, 'water_next_index': 0, 'water_search_index': 1, 'water_surface_y': 0,
    'water_splash_ticks': 0, 'water_splash_x': 0, 'water_splash_y': 0,
    'environment_gravity': 1, 'environment_speed': 1, 'water_check_surface': 0,
    'step_count': 1, 'step_index': 0, 'previous_x': 0, 'previous_y': 0, 's3k_jump_nudge_x': 0,
    'homing_dx': 0, 'homing_dy': 0, 'homing_distance': 1,
    # Extra_life_flags' 100 & 200 ring lives (bits 1 & 2, values 2 & 4); the death state (0 alive, 1 falling, 2 off
    # screen) & its hold; the respawns, which s3k_object_respawn_sync follows as deaths count the kills; speed
    # shoes; Chain_bonus_counter
    's3k_life_flags': 0, 's3k_dead': 0, 's3k_dead_ticks': 0, 's3k_respawns': 0,
    's3k_shoes_ticks': 0, 's3k_speed_mul': 1, 's3k_air_cap': 8, 's3k_chain': 0,
}


# the roll's braking against a held direction & its friction (Sonic_RollSpeed)
def _roll_input():
    return [
        when(~V.input_axis.eq(0) & (V.input_axis * V.ground_speed < 0) & V.move_lock.eq(0), [
            V.ground_speed.change(V.input_axis * 0.35),
        ]),
        when(abs_(V.ground_speed) > 0.06 * V.s3k_speed_mul, [
            V.ground_speed.change(V.ground_speed / abs_(V.ground_speed) * (-0.06 * V.s3k_speed_mul)),
        ], else_=[V.ground_speed.set(0)]),
    ]


# Sonic_Move: a held direction skips friction even while the lock skips its acceleration, so a locked sonic holding
# into a slope slides on the slope term alone
def _running():
    return when(~V.input_axis.eq(0), [when(V.move_lock.eq(0), [
        when(V.input_axis * V.ground_speed < 0, [V.ground_speed.change(V.input_axis * 0.5)], else_=[
            when(abs_(V.ground_speed) < 6.5 * V.s3k_speed_mul * V.environment_speed, [
                V.ground_speed.change(V.input_axis * (0.12 * V.s3k_speed_mul) * V.environment_speed),
            ]),
        ]),
    ])], else_=[
        when(abs_(V.ground_speed) > 0.16 * V.s3k_speed_mul, [
            V.ground_speed.change(
                V.ground_speed / abs_(V.ground_speed) * (0 - V.s3k_ground_friction * V.s3k_speed_mul)),
        ], else_=[V.ground_speed.set(0)]),
    ])


# Player_SlopeRepel: while the lock runs it only counts down; otherwise a slope at or past 33.75 degrees ($18) under
# 2.5 px a tick ($280) starts a 30-tick lock and, up to 67.5 degrees ($30), pushes him 0.5 ($80) downhill (the way
# the slope term already pulls); past that the ground contact lets go of the surface instead (engine/player/collision.py)
def _slope_repel():
    return when(V.move_lock > 0, [V.move_lock.change(-1)], else_=[
        when(~(abs_(V.surface_angle) < 33.75) & (abs_(V.ground_speed) < 2.5), [
            V.move_lock.set(30),
            when(abs_(V.surface_angle) < 67.5, [
                when(sin(V.surface_angle) > 0, [V.ground_speed.change(-0.5)], else_=[V.ground_speed.change(0.5)]),
            ]),
        ]),
    ])


# a stomp outranks an air boost, which outranks z, on the same tick; the hurt arc allows neither, as s3 hurt
# (routine 4) runs only MoveSprite2 plus $30 gravity ($10 underwater). the boost axis guards stay outside the hurt
# wrap so the raw input axis is always restored
def _hurt_arc():
    return [
        V.s3k_hurt_ticks.change(1), when(V.in_water, [V.vy.change(-16 / 256)], else_=[V.vy.change(-48 / 256)]),
        clamp('vx', -48, 48), clamp('vy', -24, 24), when(V.in_water & (V.vy < -12), [V.vy.set(-12)]),
    ]


# down turns the bubble shield's existing stomp into its source bounce
def _air_stomp(expansion, forms):
    bubble = V.obj_shield.eq(7) & ~V.s3k_shield_used & V.obj_invincibility_ticks.eq(0)
    if expansion:
        # Sonic_ShieldMoves checks super state before all three elemental actions. keep the regular stomp
        bubble = bubble & V.s3k_super_active.eq(0)
    return when(V.edge_down & ~V.hurt_active, [
        V.s3k_spring_down_pending.set(0),
        when(bubble, [
            call('s3k_cancel_air_moves'), V.s3k_shield_used.set(1), V.s3k_shield_action.set(7),
            # the dive animation ends after 6 + 19 ticks. the bounce stays armed until landing
            V.s3k_shield_ticks.set(25 if forms else 12),
            V.air_action_taken.set(1), V.air_action_used.set(1), V.stomp_active.set(1), V.vx.set(0),
            V.ground_speed.set(0), V.vy.set(-8), V.rolling.set(1), broadcast('sfx_bubble_attack'),
        ], else_=[
            V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0),
            V.stomp_active.set(1), V.air_action_taken.set(1), V.homing_active.set(0), V.jump_cut_possible.set(0),
            V.vx.set(V.vx * 0.25), V.vy.set(-12 * V.environment_speed),
            V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
        ]),
    ])


def _air_boost_start():
    air_boost_press = (V.edge_x & V.air_boost_used.eq(0) & ~(V.boost < 20)
                       & (V.air_action_taken.eq(0) & ~V.hurt_active))
    return when(air_boost_press, [
        clear_shield_action(),
        broadcast('sfx_boost'), V.air_action_taken.set(1),
        V.boost.change(-20), V.air_boost_used.set(1), V.homing_active.set(0), V.stomp_active.set(0),
        V.jump_cut_possible.set(0),
        V.air_boost_ticks.set(12), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0),
        # a started air boost (not a bare x press) cancels a drop dash
        V.s3k_drop_armed.set(0), V.s3k_drop_charge.set(0), V.s3k_drop_ready.set(0),
        when(V.vx * V.facing < 14 * V.environment_speed, [V.vx.set(V.facing * 14 * V.environment_speed)]),
        when(V.vy < 0, [V.vy.set(0)]),
    ])


# a jump pressed within the buffer while the coyote window holds & no air move took the tick; every character's air
# start tests it first (engine/player/characters.py s3k_char_air_start)
def buffered_jump():
    return (V.jump_buffer > 0) & (V.coyote_ticks > 0) & V.air_action_taken.eq(0)


# a coyote jump ends any dash recovery and takes back the gravity _dash_or_steer's steer step adds this tick, so it
# rises as high as a grounded jump; every character's air start takes it (engine/player/characters.py s3k_char_air_start)
def coyote_jump():
    return [call('physics_jump'), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0),
            V.vy.change(0 - V.s3k_air_gravity)]


def _jump_or_homing():
    return when(buffered_jump(), coyote_jump(), else_=[
        when(V.edge_z & V.air_action_used.eq(0) & V.air_action_taken.eq(0), [
            clear_shield_action(),
            broadcast('sfx_homing'),
            V.air_action_used.set(1), V.jump_buffer.set(0), V.jump_cut_possible.set(0), V.stomp_active.set(0),
            V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
            when(V.target_valid, [V.homing_active.set(1)], else_=[
                V.homing_active.set(0), V.air_dash_ticks.set(16), V.dash_direction.set(V.facing),
                when(~V.input_axis.eq(0), [V.dash_direction.set(V.input_axis)], else_=[
                    when(abs_(V.vx) > 0.25, [V.dash_direction.set(V.vx / abs_(V.vx))]),
                ]),
                V.facing.set(V.dash_direction), V.rolling.set(1),
            ]),
            V.player_pose.set('homing'),
            # the homing/dash press doubles as mania's second jump press, so the drop-dash count starts here
            V.s3k_drop_armed.set(1), V.s3k_drop_charge.set(0), V.s3k_drop_ready.set(0),
        ]),
    ])


def _homing(reverse):
    homing_speed = 16 * V.s3k_homing_scale
    dy = V.target_y - V.player_y
    return when(V.target_valid, [
        V.homing_dx.set(V.target_x - V.player_x), V.homing_dy.set(dy * V.s3k_gravity if reverse else dy),
        V.homing_distance.set(sqrt(sq(V.homing_dx) + sq(V.homing_dy))),
        when(V.homing_distance > 0.01, [
            V.vx.set(V.homing_dx / V.homing_distance * homing_speed),
            V.vy.set(V.homing_dy / V.homing_distance * homing_speed),
        ]),
    ], else_=[V.homing_active.set(0), V.vx.set(0), V.ground_speed.set(0)])


# an air dash, or its recovery, else the ordinary steering & gravity
def _dash_or_steer(air_gravity):
    return when((V.air_dash_ticks > 0) | (V.dash_recovery_ticks > 0), [
        when(V.air_dash_ticks > 0, [V.facing.set(V.dash_direction)]),
        # retain the original thirty-hertz burst, uncurl, drag, and braking at sixty hertz; the dash halves underwater
        when((V.air_dash_ticks > 8) & (V.air_dash_ticks % 2).eq(0), [
            V.vx.set(V.dash_direction * 6.5 * V.s3k_dash_scale), V.vy.set(1.25 * V.s3k_dash_scale),
        ]),
        when(V.input_axis.eq(0), [V.vx.set(V.vx * 0.9949874371)], else_=[
            V.vx.change(V.input_axis / 6 * V.s3k_dash_scale),
        ]),
        V.vx.set(V.vx * 0.9949874371), V.vy.set((V.vy - 0.25 * V.environment_gravity) * 0.9949874371),
    ], else_=[
        when(~V.stomp_active, [
            when(~V.input_axis.eq(0) & (V.vx * V.input_axis < V.s3k_air_cap * V.environment_speed), [
                V.vx.change(V.input_axis * (0.09 * V.s3k_speed_mul) * V.environment_speed),
            ]),
        ]),
        *(air_gravity or [V.vy.change(V.s3k_air_gravity)]),
    ])


def _speed():
    return sqrt(sq(V.vx) + sq(V.vy))


# the pose a grounded sonic shows, then an airborne one, whose hurt pose follows the hurt arc (no tumble on a quick
# jump after a hurt landing). a push is Status_Push under the walk (loc_12A72): s3k_push_side stopped him toward the
# held direction w/ ground_vel zeroed (loc_113A0); a landing tick's stop still moving away is no push
def _ground_pose():
    pushing = ~V.s3k_push_side.eq(0) & V.input_axis.eq(V.s3k_push_side) & V.ground_speed.eq(0)
    return when(V.rolling | (V.spin_charge > 0), [V.player_pose.set('roll')], else_=[
        when(V.skid_active, [V.player_pose.set('skid')], else_=[
            when(pushing, [V.player_pose.set('push')], else_=[
                when(abs_(V.ground_speed) > 0.4, [V.player_pose.set('run')], else_=[V.player_pose.set('idle')]),
            ]),
        ]),
    ])


def _air_pose():
    return when(V.stomp_active, [V.player_pose.set('stomp')], else_=[
        when(V.homing_active, [V.player_pose.set('homing')], else_=[
            when(V.hurt_active, [V.player_pose.set('hurt')], else_=[
                when(V.rolling, [V.player_pose.set('jump')], else_=[V.player_pose.set('fall')]),
            ]),
        ]),
    ])


# create_physics' opt-ins (engine/player/collision.py maps a physics descriptor's fields onto them), each optional; what each
# does: engine/NOTES.md#create_physics
class PhysicsOptions(TypedDict, total=False):
    # hurtGuard: the condition under which a hit only knocks sonic back
    hurt_guard: Callable
    water_run: bool
    # sampleInput & groundFriction: the zone's fragments
    sample_input: list
    ground_friction: list
    air_gravity: list
    before_jump: list
    # afterMotion: the live rider's fragment after collision and base pose selection
    after_motion: list
    releases: dict
    # forcedRoll & stickToConvex: {flag}, the zone's scalar
    forced_roll: dict
    stick_to_convex: dict
    # the character seams (engine/player/characters.py characters_live)
    characters: bool
    zone_id: str


class _PhysicsBuilder:
    """The state create_physics' procedures share while they append in the archive's order.

    The zone's opt-ins (forced roll, stick to convex, water run & the fragments) are read as attributes, so each
    step builds its procedure the same way whatever the zone sets.
    """

    def __init__(self, options: PhysicsOptions):
        self.hurt_guard, self.sample_input = options.get('hurt_guard'), options.get('sample_input')
        self.ground_friction, self.water_run = options.get('ground_friction'), options.get('water_run', False)
        self.after_motion = options.get('after_motion')
        self.air_gravity = options.get('air_gravity')
        self.before_jump = options.get('before_jump')
        self.forced_roll, self.stick = options.get('forced_roll'), options.get('stick_to_convex')
        self.releases = {} if options.get('releases') is None else options['releases']
        self.chars = options.get('characters', False)
        zone_id = options.get('zone_id')
        self.expansion = super_forms.enabled(zone_id)
        self.forms = self.expansion and zone_id != 'doomsday'
        self.reverse = super_forms.inverted_zone(zone_id)
        self.declarations = [{'id': id, 'kind': 'variable', 'name': id, 'initialValue': value}
                             for id, value in _PLAYER_STATE.items()]
        if self.expansion:
            self.declarations.extend(super_forms.declarations(zone_id))
        self.procedures = []

    def vertical(self, speed):
        return speed * V.s3k_gravity if self.reverse else speed

    def proc(self, id, body, *, label=None, comment=None):
        self.procedures.append(procedure(id, body, label=label, comment=comment))

    # a forced roll is any non-zero flag; bit 7 ($81) is Sonic_RollSpeed's momentum roll, which skips input, friction &
    # the unroll test
    def forced(self):
        return ~V[self.forced_roll['flag']].eq(0)

    def momentum(self):
        return V[self.forced_roll['flag']] > 127

    # a condition that a forced roll, when the zone has one, also has to be off for
    def unless_forced(self, condition):
        return condition & ~self.forced() if self.forced_roll else condition

    def build(self):
        self._sample_input()
        self.proc('physics_record_input', record_input())
        self._update_water()
        self._kill_clear()
        self._respawn()
        self._dead_tick()
        self._damage()
        self._launch()
        self._enemy_hit()
        self._jump()
        self._ground_input()
        self._skid()
        self._air_input()
        self._tick()
        return {'declarations': self.declarations, 'procedures': self.procedures}

    def _sample_input(self):
        # sample intent before target selection so an opposite press takes effect at once. a grounded move_lock skips
        # Sonic_Move's facing writes (sub_113F6 / sub_11482), Sonic_ChgJumpDir turns him in the air whatever the lock, and
        # a forced roll turns only out of the momentum roll w/ or from a stop (Sonic_RollSpeed's sub_11608 / sub_1162C)
        if self.forced_roll:
            turn_locked = (V.move_lock > 0) | (self.forced() & (self.momentum() | (V.input_axis * V.ground_speed < 0)))
        else:
            turn_locked = V.move_lock > 0
        # boost owns travel facing until its ground hold or airborne burst ends the air latch mirrors
        # physics_air_input's gates: no burst in the hurt arc or under a same-tick stomp; a forced roll has no ground
        # boost (physics_ground_input)
        ground_boost = (self.unless_forced(V.grounded) & (held('boost') & ~V.s3k_spring_boost_block)
                        & ((V.boost > 0) & V.spin_charge.eq(0)))
        air_burst = (~V.grounded & V.edge_x & (V.air_boost_used.eq(0) & ~(V.boost < 20))
                     & (~V.hurt_active & ~V.edge_down))
        air_boost = (V.air_boost_ticks > 0) | air_burst
        # the results hold player 1 as he stood (Set_PlayerEndingPose's object_control $81 skips his moves), so
        # neither a held direction nor a boost press turns his pose; the cpu sidekick still walks up beside him
        posed = V.s3k_transition_lock.eq(1) & V.s3k_p2_pass.eq(0) if self.chars else V.s3k_transition_lock.eq(1)
        turns = ~V.input_axis.eq(0) & ~V.homing_active & (~(V.grounded & turn_locked) & ~posed)
        self.proc('physics_sample_input', [
            V.input_axis.set(0),
            when(held('right'), [V.input_axis.change(1)]), when(held('left'), [V.input_axis.change(-1)]),
            V.edge_z.set(held('jump') & ~V.z_prev), V.edge_x.set(held('boost') & ~V.x_prev),
            V.edge_down.set(held('down') & ~V.down_prev),
            when(turns, [V.facing.set(V.input_axis)]),
            # a spring owns its launch until x is released; holding boost cannot overwrite it next tick
            when(~held('boost'), [V.s3k_spring_boost_block.set(0)]),
            # the zone's input assist runs before the raw-axis capture so the boost latch and the axis guards' restore
            # keep the assisted input
            self.sample_input,
            V.s3k_raw_input_axis.set(V.input_axis),
            when((ground_boost | air_boost) & ~posed, [
                when(V.s3k_boost_direction.eq(0), [
                    V.s3k_boost_direction.set(V.facing),
                    when(~V.input_axis.eq(0), [V.s3k_boost_direction.set(V.input_axis)]),
                ]),
                V.facing.set(V.s3k_boost_direction),
            ], else_=[V.s3k_boost_direction.set(0)]),
            # an unannotated hazard reads as just ahead of sonic, keeping the old knock-back-from-facing direction
            # s3 never turns sonic during the hurt arc, so held input can't flip him away from the hazard
            V.damage_source_x.set(V.player_x + V.facing), when(V.hurt_active, [V.facing.set(V.s3k_hurt_facing)]),
        ])


    def _update_water(self):
        # two-pixel hysteresis prevents repeated splashes while the player's center crosses a surface
        search = V.water_search_index
        inside = (between(V.player_x, L.water_left[search], L.water_right[search])
                  & between(V.player_y, L.water_bottom[search], V.water_check_surface))
        self.proc('physics_update_water', [
            V.water_next_index.set(0), V.water_search_index.set(1),
            repeat(L.water_left.length, [
                V.water_check_surface.set(L.water_surface[search] - 2),
                when(V.water_index.eq(search), [V.water_check_surface.change(4)]),
                when(V.water_next_index.eq(0) & inside, [V.water_next_index.set(search)]),
                V.water_search_index.change(1),
            ]),
            when(V.water_index.eq(0) & (V.water_next_index > 0), [
                V.water_surface_y.set(L.water_surface[V.water_next_index]),
                V.water_splash_x.set(V.player_x), V.water_splash_y.set(V.water_surface_y),
                # Sonic_InWater (loc_10E82) halves x and quarters y, keeps ground speed, and skips both under object
                # control; the splash plays only on a vertical speed still nonzero after the quartering
                when(~V.obj_controlled, [
                    V.vx.set(V.vx * 0.5), V.vy.set(V.vy * 0.25), when(~V.vy.eq(0), [V.water_splash_ticks.set(12)]),
                ]),
                # fire and lightning extinguish on entry; bubble protection stays with sonic
                when(V.obj_shield.eq(5) | V.obj_shield.eq(6), [
                    V.obj_shield.set(0), V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0), broadcast('sfx_splash'),
                ]),
                # the speed shoes stay on: Sonic_InWater writes the plain water speeds over them while their
                # timer & music run on, a 1994 flaw the port departs from on purpose (Sonic 3 A.I.R. keeps them too); the
                # caps already scale by environment_speed, so wet shoes run at the shoes' speeds times the water's
            ]),
            when((V.water_index > 0) & V.water_next_index.eq(0), [
                V.water_splash_ticks.set(12), V.water_splash_x.set(V.player_x), V.water_splash_y.set(V.water_surface_y),
                # the shoes stay on here too, unlike Sonic_OutWater, which restores the plain dry speeds over them. its
                # velocity handoff & dry jump cut stay, w/ a softened upward conversion; the hurt arc & object control
                # skip it like s3, & homing keeps its aimed vector
                when(~V.hurt_active & ~V.obj_controlled & (~V.grounded & ~V.homing_active), [
                    # keep the stronger wet jump, but bring its near-surface exit halfway from 9 back to 7
                    when(~(V.vy > 4.5), [when(V.vy > 0, [V.vy.set(V.vy * (16 / 9))], else_=[V.vy.set(V.vy * 2)])]),
                    when(V.vy > 16, [V.vy.set(16)]), V.jump_cut_possible.set(V.s3k_jumping),
                ]),
            ]),
            V.water_index.set(V.water_next_index), V.in_water.set(V.water_index > 0),
            V.environment_gravity.set(1), V.environment_speed.set(1),
            when(V.in_water, [
                V.environment_gravity.set(0.5), V.environment_speed.set(0.75),
                V.water_surface_y.set(L.water_surface[V.water_index]),
                when(~V.homing_active & ~V.stomp_active, [when(V.vy < -12, [V.vy.set(-12)])]),
                # Obj_FireShield & Obj_LightningShield test Status_Underwater every frame, so one a monitor gives a
                # sonic already under water goes out as an entry's does
                when(V.obj_shield.eq(5) | V.obj_shield.eq(6), [
                    V.obj_shield.set(0), V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0), broadcast('sfx_splash'),
                ]),
            ]),
            # a wet launch keeps its slower attack speed through the surface; entering water can only reduce it
            when(V.homing_active & V.in_water, [V.s3k_homing_scale.set(0.5)]), cap_wet_stomp(),
        ])

    def _kill_clear(self):
        # what a kill drops (Kill_Character's clears): air moves, invincibility, holds (the boss's, machinery's, the zone's
        # releases['kill'], a giant ring's), move lock & drop ticks, the hurt arc, every speed & the boost, shield & target;
        # a pause RESTART on the last life (engine/game.py clock_tick) clears the same before its GAME OVER
        # * Kill_Character zeroes x_vel, which ends the water run (sub_3857E keeps it only at $700 a frame or more)
        machinery = call('s3k_machinery_reset')
        # the cpu sidekick's kill leaves the zone's machinery, whose reset may write rows both players share, to
        # player 1's kill; the call stays reached, so the record still holds every scalar it writes
        if self.chars:
            machinery = when(V.s3k_p2_pass.eq(0), [machinery])
        self.proc('s3k_kill_clear', [
            when(V.s3k_p2_pass.eq(0), super_forms.clear()) if self.expansion else [],
            [V.s3k_shoes_masked.set(0), V.s3k_super_phase.set(0)] if self.forms else [],
            call('s3k_cancel_air_moves'), V.obj_invincibility_ticks.set(0), V.obj_boss_controlled.set(0),
            V.move_lock.set(0),
            V.s3k_spring_boost_block.set(0), V.s3k_drop_release_ticks.set(0), V.s3k_shield_used.set(0),
            self.releases.get('kill', []), V[self.forced_roll['flag']].set(0) if self.forced_roll else [],
            V[self.stick['flag']].set(0) if self.stick else [],
            V.obj_controlled.set(0), V.hurt_active.set(0), V.s3k_hurt_ticks.set(0), V.s3k_jumping.set(0),
            # an interrupted flash still retires the ring paid for on contact
            when(V.s3k_ring_hold > 0, [put('active', 0, V.s3k_ring_row), V.s3k_ring_hold.set(0)]), machinery,
            V.vx.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0),
            V.boost_active.set(0), V.skid_active.set(0), V.skid_ticks.set(0),
            V.obj_standing.set(0), V.obj_shield.set(0), V.invulnerable_ticks.set(0), V.target_valid.set(0),
            V.s3k_water_running.set(0), self.char_clear(),
        ])

    def _fell_out(self):
        if not self.reverse:
            return V.player_y < V.kill_y
        # Player_Boundary_CheckBottom switches to Camera_min_Y_pos in reverse gravity, $70 over the top center bound
        above = ~(V.player_y < V.s3k_cam_max_y + 0x70) & (V.kill_y > -1e9)
        return (V.s3k_gravity.eq(1) & (V.player_y < V.kill_y)) | ((V.s3k_gravity < 0) & above)

    def _respawn(self):
        # the kill entry (s3 Kill_Character); every hazard, crush & the kill line call it, a second kill a tick is a no-op.
        # it keeps the last loss position & the scan's object label, drops what a kill clears & launches sonic w/ the death
        # pose from the view's bottom edge at most (Player_Boundary_CheckBottom's Camera_max_Y_pos + $E0; kill_y is lower)
        # * deaths still counts the kill (the deaths_before gates & the audio death watch); s3k_respawns counts the respawn
        edge = V.camera_y - self.vertical(181)
        beyond = self.vertical(V.player_y - edge) < 0 if self.reverse else V.player_y < edge
        kill = when(V.s3k_dead.eq(0), [
            V.s3k_death_x.set(V.player_x), V.s3k_death_y.set(V.player_y), V.s3k_death_plane.set(V.s3k_collision_plane),
            V.s3k_death_cause.set('damage'), V.s3k_death_object.set(V.obj_current_kind),
            when(self._fell_out(), [
                V.s3k_death_cause.set('fall'), V.s3k_death_object.set(''),
                when(beyond, [V.player_y.set(edge)]),
            ]),
            V.deaths.change(1), call('s3k_kill_clear'),
            V.s3k_dead.set(1), V.vy.set(self.vertical(7)), V.s3k_player_priority.set(1), V.player_pose.set('death'),
        ])
        # a characters build's cpu sidekick (the swap's second pass) dies w/o the run's death, lives, camera or music:
        # his record clears & he flies back in (Tails_CPU_routine 2, engine/player/sidekick.py)
        sidekick_kill = [call('s3k_kill_clear'), V.s3k_sidekick.set(2), V.s3k_cpu_routine.set(2)]
        if self.expansion:
            sidekick_kill.append(V.s3k_cpu_flight_timer.set(0))
        self.proc('physics_respawn', [when(V.s3k_p2_pass, sidekick_kill, else_=[kill]) if self.chars else kill])

    def _dead_tick(self):
        # s3 loc_123AA: sub_123C2 tests the off-screen line (Camera_Y_pos + $100, death_drop px under the view's bottom),
        # then MoveSprite_TestGravity moves & adds $38; passing it starts loc_12432's 60-tick hold & takes the life, the
        # hold waits out s3k_over's panel before s3k_dead_respawn (engine/game.py); the splash (its own object) animates on
        death_drop = 32
        past_view = V.player_y < V.camera_y - (180 + death_drop)
        if self.reverse:
            # loc_123DE includes the line 16px above the view. loc_12408 waits until below the normal line
            above_view = ~(V.player_y < V.camera_y + (180 + 16))
            past_view = ((V.s3k_gravity < 0) & above_view) | ((V.s3k_gravity > 0) & past_view)
        self.proc('s3k_dead_tick', [
            V.player_pose.set('death'), when(V.water_splash_ticks > 0, [V.water_splash_ticks.change(-1)]),
            when(V.s3k_dead.eq(1), [
                when(past_view, [
                    V.s3k_dead.set(2), V.s3k_dead_ticks.set(60), V.lives.change(-1),
                    # loc_12432 clears Time_over_flag when the last life goes, so a time over then reads as GAME OVER
                    when(V.lives < 1, [
                        V.lives.set(0), V.s3k_time_over.set(0), V.s3k_over.set(1), call('s3k_over_start'),
                    ], else_=[
                        when(V.s3k_time_over, [V.s3k_over.set(2), call('s3k_over_start')]),
                    ]),
                ]),
                V.player_y.change(V.vy), V.vy.change(self.vertical(-56 / 256)),
            ], else_=[
                when(V.s3k_over.eq(0), [
                    V.s3k_dead_ticks.change(-1), when(V.s3k_dead_ticks < 1, [call('s3k_dead_respawn')]),
                ]),
            ]),
            call('physics_record_input'),
        ])

    # s3 HurtCharacter knocks away from the hazard's x (a tie goes right) at 2/4 dry or 1/2 wet; sonic faces the hazard
    # a hit ends any carrier's ride & the zone's holds (releases['hurt']) so the arc owns the motion. releases['grip']
    # runs while obj_tunnel still names the ridden row
    def _hurt_start(self):
        return [
            V.grounded.set(0), V.spin_charge.set(0), V.rolling.set(0), V.air_action_used.set(1),
            V.player_pose.set('hurt'), V.skid_active.set(0), V.skid_ticks.set(0), V.coyote_ticks.set(0),
            call('s3k_cancel_air_moves'), V.obj_boss_controlled.set(0),
            V.hurt_active.set(1), V.s3k_hurt_ticks.set(0), V.s3k_jumping.set(0),
            V.s3k_hurt_facing.set(-1), when(V.player_x < V.damage_source_x, [V.s3k_hurt_facing.set(1)]),
            V.vx.set(V.s3k_hurt_facing * -2), V.vy.set(self.vertical(4)),
            when(V.in_water, [V.vx.set(V.s3k_hurt_facing * -1), V.vy.set(self.vertical(2))]),
            V.facing.set(V.s3k_hurt_facing), self.releases.get('grip', []), V.obj_tunnel.set(0), V.obj_controlled.set(0),
            self.releases.get('hurt', []), self.char_clear(),
        ]

    def _damage(self):
        # on scratch.mit.edu (no character seams), share the knockback & hurt start across shield, ring & guard branches
        knockback = self._hurt_start()
        if not self.chars:
            self.procedures.append(procedure('s3k_hurt_knockback', knockback, label='apply hurt knockback'))
            knockback = [call('s3k_hurt_knockback')]
        # a shield absorbs one hit, skipping only the ring transfer and invulnerability; rings scatter only when lost
        loss = when(V.obj_shield > 0, [
            V.obj_shield.set(0), V.invulnerable_ticks.set(120), *knockback,
        ], else_=[
            when(V.rings > 0, [
                # a ring loss clears Extra_life_flags, so the 100 & 200 ring lives can be earned again
                V.ring_loss.set(V.rings), V.rings.set(0), V.s3k_life_flags.set(0),
                V.invulnerable_ticks.set(120), call('s3k_scatter_rings'), *knockback,
            ], else_=[call('physics_respawn')]),
        ])
        if self.hurt_guard:
            hit = when(self.hurt_guard(), [V.invulnerable_ticks.set(120), *knockback], else_=[loss])
        else:
            hit = loss
        # HurtCharacter skips the ring loss & shield for a non-Player_1 (loc_102E0): a characters build's cpu sidekick
        # takes the knockback & 120 ticks w/o touching the shared rings
        if self.chars:
            hit = when(V.s3k_p2_pass, [
                V.invulnerable_ticks.set(120), *knockback,
            ], else_=[hit])
        # a dead sonic takes no hit: a hazard later in the kill tick's contact loop must not knock the death launch away
        vulnerable = V.invulnerable_ticks.eq(0) & V.obj_invincibility_ticks.eq(0) & V.s3k_dead.eq(0)
        if self.expansion:
            # another row can still touch the player on the frame a giant ring took control
            vulnerable = vulnerable & V.s3k_super_active.eq(0) & V.s3k_ring_hold.eq(0)
        self.proc('physics_damage', [
            when(vulnerable, [V.s3k_water_running.set(0), hit]),
        ])

    def _launch(self):
        # objects request impulses here rather than moving sonic or the terrain themselves
        # s3 springs reset the routine to 2, so any launch (spring, geyser, hand) ends a hurt arc
        self.proc('physics_launch', [
            call('s3k_cancel_air_moves'), V.obj_boss_controlled.set(0), V.s3k_shield_used.set(0), V.s3k_jumping.set(0),
            V.hurt_active.set(0), self.releases.get('launch', []),
            V.s3k_water_running.set(0),
            when(~V.launch_preserve_vx, [V.vx.set(V.launch_vx * V.environment_speed)]),
            V.launch_preserve_vx.set(0), V.vy.set(V.launch_vy * V.environment_speed), V.grounded.set(0),
            V.homing_active.set(0), V.stomp_active.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
            V.jump_cut_possible.set(0), V.rolling.set(1), V.player_pose.set('jump'),
            V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
            V.skid_active.set(0), V.skid_ticks.set(0),
            V.spin_charge.set(0), V.coyote_ticks.set(0), V.jump_buffer.set(0), self.char_clear(),
        ])

    def _enemy_hit(self):
        # Touch_EnemyNormal only turns y_vel around, which a grounded player does not move by: a roll, a boost or an
        # invincible walk through a badnik refills the gauge & carries on along the ground (s3k_ground_boost_hits counts
        # the boost's); airborne rebounds keep a fixed dry 4.5 or wet 2.5 rather than scaling by water speed
        self.proc('physics_enemy_hit', [
            clear_shield_action(),
            when(V.grounded & (~V.homing_active & V.hit_request.eq(0)), [
                V.boost.change(20), when(V.boost > 100, [V.boost.set(100)]),
                when(V.boost_active, [V.s3k_ground_boost_hits.change(1)]), V.s3k_jumping.set(0),
            ], else_=[
                V.s3k_water_running.set(0), self._rebound_unjump(), V.s3k_rebound_speed.set(4.5),
                when(V.in_water, [V.s3k_rebound_speed.set(2.5)]), V.s3k_shield_used.set(0),
                V.s3k_spring_down_pending.set(0),
                when(V.homing_active | (V.hit_request > 0), [V.vx.set(0), V.ground_speed.set(0)]),
                V.homing_active.set(0), V.target_valid.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
                V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
                V.stomp_active.set(0), V.grounded.set(0), V.vy.set(self.vertical(V.s3k_rebound_speed)), V.jump_cut_possible.set(0),
                V.boost.change(20), clamp('boost', 0, 100), V.rolling.set(1), V.player_pose.set('jump'),
                V.spin_charge.set(0), V.coyote_ticks.set(0), V.jump_buffer.set(0),
            ]),
        ])

    # touch_enemynormal preserves an airborne jump. sonic can still transform once the rebound slows
    def _rebound_unjump(self):
        ended = V.s3k_jumping.set(0)
        if self.forms:
            return when(V.s3k_p2_pass.eq(1) | (V.s3k_char.eq(0) & V.grounded), [ended])
        return when(V.s3k_char.eq(0) | V.s3k_p2_pass.eq(1), [ended]) if self.chars else ended

    def _jump(self):
        # ordinary jumps raise s3's dry $680 to $6E0 w/ more underwater reach; s3k_jumping mirrors its jumping flag so a surface
        # exit can re-arm the dry jump cut. the lift moves sonic before the substeps, whose first swept side test starts at
        # the tick's start (s3k_jump_nudge_x), as SolidObject tests the frame's overlap, so a nudge can't pass a side face
        angle = V.surface_angle
        # the characters' impulse is the live character's (engine/player/characters.py JUMP)
        dry, wet = (V.s3k_char_jump_dry, V.s3k_char_jump_wet) if self.chars else (6.875, 4.5)
        self.proc('physics_jump', [
            V.s3k_water_running.set(0), V.s3k_jumping.set(1), V.s3k_jump_impulse.set(dry),
            when(V.s3k_super_active & V.s3k_char.eq(0), [V.s3k_jump_impulse.set(8)]) if self.forms else [],
            when(V.in_water, [V.s3k_jump_impulse.set(wet)]),
            V.vx.set(cos(angle) * V.ground_speed - sin(angle) * V.s3k_jump_impulse),
            V.vy.set(sin(angle) * V.ground_speed + cos(angle) * V.s3k_jump_impulse),
            V.s3k_jump_nudge_x.set(sin(angle) * -0.6), V.player_x.change(V.s3k_jump_nudge_x),
            V.player_y.change(self.vertical(cos(angle) * 0.6)),
            self.before_jump,
            V.grounded.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0),
            V.rolling.set(1), V.spin_charge.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
            V.jump_cut_possible.set(1), V.homing_active.set(0), V.stomp_active.set(0), V.player_pose.set('jump'),
            V[self.stick['flag']].set(0) if self.stick else [],
            # the cue also counts sonic's jump line (engine/presentation/audio.py s3k_voice_jump), so the cpu sidekick's jump sends
            # its own, w/ the same sound & no line
            when(V.s3k_p2_pass.eq(0), [broadcast('sfx_jump')], else_=[broadcast('sfx_char_jump')]) if self.chars
            else broadcast('sfx_jump'),
        ])

    # a forced roll's momentum form skips the input & friction; the plain form, once friction leaves it under 0.5
    # ($80), restarts at 4 ($400) the way he faces instead of unrolling (Sonic_RollSpeed, loc_115B4)
    def _rolling(self):
        if self.forced_roll:
            return [when(~self.momentum(), [
                *_roll_input(), when(self.forced() & (abs_(V.ground_speed) < 0.5), [V.ground_speed.set(V.facing * 4)]),
            ])]
        return _roll_input()

    def _ground_input(self):
        rolling = self._rolling()
        running = _running()
        slope_repel = _slope_repel()
        # a fresh press that didn't rev already cleared the duck check before braking slowed the player
        ducking = held('down') & (abs_(V.ground_speed) < 1)
        if self.forms:
            ducking = ducking & ~V.edge_z
        self.proc('physics_ground_input', [
            # s3 water running is airborne & bleeds only $C a frame w/o input, so the friction step is variable (the
            # zone's ground_friction fragment follows); Sonic_Move's & Sonic_RollSpeed's friction read Acceleration,
            # which speed shoes double, so both steps & their stop thresholds scale by s3k_speed_mul
            V.s3k_ground_friction.set(0.16),
            when(V.s3k_water_running, [V.s3k_ground_friction.set(0.046875)]) if self.water_run else [],
            self.ground_friction,
            # boost commits to its activation direction; the raw axis is restored at the end
            when(~V.s3k_boost_direction.eq(0), [V.input_axis.set(V.s3k_boost_direction)]),
            V.coyote_ticks.set(GROUND_GRACE_TICKS), V.air_action_used.set(0), V.air_boost_used.set(0), V.stomp_active.set(0),
            V.homing_active.set(0),
            # Sonic_MdRoll never calls SonicKnux_Spindash, so a forced roll cannot rev
            when(held('down') & (abs_(V.ground_speed) < 1), [
                when(self.unless_forced(V.edge_z), [
                    # each tap adds 2 like s3; six taps reach 20 so a full rev clears the act's tall ramps
                    when(V.spin_charge.eq(0), [V.spin_charge.set(8)], else_=[V.spin_charge.change(2)]),
                    clamp('spin_charge', 0, 20), V.jump_buffer.set(0),
                ]),
            ]),
            when(~held('down') & (V.spin_charge > 0), [
                V.ground_speed.set(V.facing * V.spin_charge * V.environment_speed), V.spin_charge.set(0),
                V.rolling.set(1),
                V.jump_buffer.set(0),
            ]),
            when(held('down') & (abs_(V.ground_speed) > 0.7), [V.rolling.set(1)]),
            when(self.unless_forced(abs_(V.ground_speed) < 0.5), [V.rolling.set(0)]),
            # SonicKnux_Spindash revs from the duck, already stopped; an object top has no tile contact to rewrite the
            # speed from ground_speed, so the rev stops him itself
            when(V.spin_charge > 0, [
                V.ground_speed.set(0), V.vx.set(0), V.vy.set(0), V.player_pose.set('roll'),
            ], else_=[
                # move_lock, S3K's one horizontal control lock: Player_SlopeRepel's 30 ticks (below), a horizontal spring's
                # 15 (sub_23190) and the act 2 slide exit's 5 (sub_717C) all skip the left & right handlers of Sonic_Move
                # and Sonic_RollSpeed, the only readers; it gates nothing in the air & counts down only here, grounded
                when(V.rolling, rolling, else_=[running]),
                V.ground_speed.change(sin(V.surface_angle) * -0.32 * V.environment_gravity),
                # slope gravity alone cannot restart an idle sonic that friction just stopped, so shallow slopes rest
                # instead of creeping
                when(V.input_axis.eq(0) & ~V.rolling & (abs_(V.ground_speed) < 0.16), [V.ground_speed.set(0)]),
                # Player_SlopeRepel, which a set stick_to_convex skips whole
                when(V[self.stick['flag']].eq(0), [slope_repel]) if self.stick else slope_repel,
                # a forced roll has no ground boost: it would unroll him, & the source's ball has no way to speed up
                when(self.unless_forced(held('boost') & ~V.s3k_spring_boost_block & (V.boost > 0)), [
                    V.boost_active.set(1),
                    when(V.edge_x, [broadcast('sfx_boost')]),
                    when(V.facing * V.ground_speed < 14 * V.environment_speed, [
                        V.ground_speed.set(V.facing * 14 * V.environment_speed),
                    ]),
                    # both terms are literals, so div() keeps the drain a block as the js writes it
                    V.boost.change(div(-12, 60)), clamp('boost', 0, 100), V.rolling.set(0),
                    when(V.boost < 0.000001, [V.boost.set(0)]),
                ]),
                clamp('ground_speed', -48, 48),
                V.vx.set(cos(V.surface_angle) * V.ground_speed), V.vy.set(sin(V.surface_angle) * V.ground_speed),
                # Sonic_MdRoll skips Sonic_Jump while the flag is set: the press is spent, & rolling off a ledge leaves
                # no coyote jump
                when(self.forced(), [V.jump_buffer.set(0), V.coyote_ticks.set(0)]) if self.forced_roll else [],
                when((V.jump_buffer > 0) & ~ducking, [call('physics_jump')]),
            ]),
            V.input_axis.set(V.s3k_raw_input_axis),
        ])

    def _skid(self):
        # presentation keeps the old travel facing while gameplay intent already points into the turn
        # the skid starts in Sonic_Move's handlers, so a move_lock skips it
        may_skid = (V.grounded & V.move_lock.eq(0) & ~V.rolling
                    & (V.spin_charge.eq(0) & (~held('down') & ~(held('boost') & (V.boost > 0)))))
        self.proc('physics_begin_skid', [
            when(may_skid, [
                when((V.input_axis * V.ground_speed < 0) & ~(abs_(V.ground_speed) < 3), [
                    when(~V.skid_active, [
                        V.skid_active.set(1), V.skid_ticks.set(0),
                        V.skid_facing.set(V.ground_speed / abs_(V.ground_speed)),
                        broadcast('sfx_brake'),
                    ]),
                ]),
            ]),
        ])

        on_foot = V.grounded & ~V.rolling
        unboosted = ~V.boost_active & V.spin_charge.eq(0)
        braking = (abs_(V.ground_speed) > 0.5) & (V.input_axis * V.ground_speed < 0)
        self.proc('physics_finish_skid', [
            when(V.skid_active & (on_foot & (unboosted & braking)), [
                V.skid_ticks.change(1),
            ], else_=[V.skid_active.set(0), V.skid_ticks.set(0)]),
        ])

    def _air_rules(self):
        self.proc('choose_gravity_and_jump_height', [
            V.s3k_jump_cutoff.set(4), when(V.in_water, [V.s3k_jump_cutoff.set(2.5)]),
            V.s3k_air_gravity.set(-56 / 256), when(V.in_water, [V.s3k_air_gravity.set(-16 / 256)]),
        ], comment='Positive vertical speed means rising. These are Sonic 3 values except the wet cutoff, '
                   'raised from 2 so underwater jumps reach the platforms.')
        self.proc('shorten_jump_on_release', [
            when(V.jump_cut_possible & ~held('jump'), [
                when(V.vy > V.s3k_jump_cutoff, [V.vy.set(V.s3k_jump_cutoff)]),
                V.jump_cut_possible.set(0),
            ]),
        ], comment='Letting go shortens a jump once. Leaving water mid-jump allows another cut, '
                   'and so do jumps off some zone objects.')
        # the window & rate are s3 Sonic_JumpPeakDecelerate's, dry & wet
        near_apex = (V.vy > 0) & ~(V.vy > 4)
        no_dash_or_boost = V.air_dash_ticks.eq(0) & V.dash_recovery_ticks.eq(0) & V.air_boost_ticks.eq(0)
        self.proc('apply_jump_apex_drag', [
            when(near_apex, [
                when(~V.homing_active & ~V.stomp_active, [
                    when(no_dash_or_boost, [V.vx.change(0 - V.vx / 32)]),
                ]),
            ]),
        ], comment='Sonic 3 slows sideways movement near the top of a jump. '
                   'Homing, stomps, dashes and air boosts keep their own speed.')
        self.proc('limit_air_speed', [
            clamp('vx', -48, 48), clamp('vy', -24, 24),
            when(V.in_water, [
                when(V.stomp_active, [when(V.vy < -9, [V.vy.set(-9)])], else_=[
                    when(~V.homing_active, [when(V.vy < -12, [V.vy.set(-12)])]),
                ]),
            ]),
        ], comment='These limits belong to this port, not Sonic 3. Homing sets its own speed, '
                   'so the underwater fall limit skips it.')

    def _air_input(self):
        self._air_rules()
        motion = [
            # a wet launch keeps its slower attack speed through the surface; entering water can only reduce it
            when(V.homing_active, [
                when(~V.s3k_homing_was_active, [
                    V.s3k_homing_scale.set(1), when(V.in_water, [V.s3k_homing_scale.set(0.5)]),
                ]),
                when(V.in_water, [V.s3k_homing_scale.set(0.5)]),
            ]),
            when(V.homing_active, [_homing(self.reverse)], else_=[
                _dash_or_steer(self.air_gravity), call('shorten_jump_on_release'),
            ]),
            call('apply_jump_apex_drag'), call('limit_air_speed'),
            # a stomp or air boost ends the jump, so a later surface exit must not re-arm its cut
            when(V.air_action_taken, [V.s3k_jumping.set(0)]), call('s3k_drop_tick'),
        ]
        comment = ('Gravity comes before the jump cut and apex drag. Sonic 3 (Sonic_MdAir) '
                   'moves the player after both, then adds gravity.')
        self.proc('physics_air_input', [
            when(~V.s3k_boost_direction.eq(0), [V.input_axis.set(V.s3k_boost_direction)]),
            when(V.hurt_active, _hurt_arc(), else_=[
                V.s3k_dash_scale.set(1), when(V.in_water, [V.s3k_dash_scale.set(0.5)]),
                V.s3k_homing_was_active.set(V.homing_active),
                call('choose_gravity_and_jump_height'),
                V.air_action_taken.set(0),
                self._air_moves(),
                *motion,
            ]),
            V.input_axis.set(V.s3k_raw_input_axis),
        ], label='update airborne movement',
           comment=comment)

    # sonic's air moves (a stomp, an air boost, up+z's shield move, then z); a characters build runs them for sonic only,
    # w/ the tails assist's up+z call ahead of the shield's, and the other characters' own air start in their place
    def _air_moves(self):
        stomp = _air_stomp(self.expansion, self.forms)
        if not self.chars:
            # shield moves use up+z ahead of the jump/homing branch
            return [stomp, _air_boost_start(), call('s3k_shield_air_input'), _jump_or_homing()]
        return [when(V.s3k_char.eq(0), [
            stomp, _air_boost_start(), call('s3k_assist_input'), call('s3k_shield_air_input'), _jump_or_homing(),
        ], else_=[call('s3k_char_air_start')])]

    # a characters build's character clear (engine/player/characters.py s3k_char_clear) at a hit, launch, kill or reset
    def char_clear(self):
        return self.char_seam('s3k_char_clear')

    # a characters build's seam, called for a character other than sonic
    def char_seam(self, id):
        return when(~V.s3k_char.eq(0), [call(id)]) if self.chars else []

    # the ground or air input; a characters build runs the character's own state (s3k_char_state > 0) in its place
    def _input_step(self):
        step = when(V.grounded, [call('physics_ground_input')], else_=[call('physics_air_input')])
        return when(V.s3k_char_state > 0, [call('s3k_char_tick')], else_=[step]) if self.chars else step

    def _tick(self):
        # speed shoes (Monitor_Give_SpeedShoes) double the run cap, both accelerations & the frictions & lift the air cap
        # 8 -> 13 (still under the boost's 14) for 1200 ticks, in & out of water; Deceleration stays $80 & rolling has no
        # cap, and expiry falls back to the current environment's speeds (Sonic_InWater drops them on a crossing instead)
        substeps = [
            V.step_count.set(math('ceiling', _speed() / 4)),
            when(V.step_count < 1, [V.step_count.set(1)]),
            V.step_index.set(0), repeat(V.step_count, [V.step_index.change(1), call('physics_substep')]),
        ]

        def shoes():
            return super_forms.shoes_active() if self.forms else (V.s3k_shoes_ticks > 0)

        self.proc('physics_tick', [when(V.mode.eq('play'), [
            super_forms.sync_gravity() if self.reverse else [],
            when(V.s3k_p2_pass.eq(0), super_forms.pre_motion()) if self.forms else [],
            when(V.s3k_shoes_ticks.eq(0), [V.s3k_shoes_masked.set(0)]) if self.forms else [],
            # the sum turns the shoes test into the 1 or 2 the speeds scale by
            V.s3k_speed_mul.set(add(1, shoes())), V.s3k_air_cap.set(8),
            when(shoes(), [V.s3k_air_cap.set(13)]),
            super_forms.motion() if self.forms else [],
            # Animate_Sprite restarts idle only on natural expiry. stage_ticks advances after both players
            when(V.obj_shield.eq(7) & V.s3k_shield_ticks.eq(1), [
                V.s3k_bubble_idle_start.set(V.stage_ticks + 1),
            ]) if self.forms else [],
            [when(V[id] > 0, [V[id].change(-1)]) for id in ('s3k_drop_release_ticks', 's3k_shield_ticks',
                                                              's3k_shoes_ticks')],
            when(V.s3k_shield_ticks.eq(0) & ~V.s3k_shield_action.eq(7), [V.s3k_shield_action.set(0)]),
            V.boost_active.set(0),
            call('physics_update_water'),
            when(V.water_splash_ticks > 0, [V.water_splash_ticks.change(-1)]),
            when(V.air_boost_ticks > 0, [V.air_boost_ticks.change(-1)]),
            when(V.dash_recovery_ticks > 0, [
                V.dash_recovery_ticks.change(-1), when(V.dash_recovery_ticks.eq(4), [V.vx.set(V.vx * 0.5)]),
            ]),
            when(V.air_dash_ticks > 0, [
                V.air_dash_ticks.change(-1),
                when(V.air_dash_ticks.eq(0), [V.vx.set(V.vx * 0.5), V.dash_recovery_ticks.set(8), V.rolling.set(0)]),
            ]),
            # s3 holds the invulnerability timer through the hurt arc and re-arms 120 on landing (sub_1319C)
            when((V.invulnerable_ticks > 0) & ~V.hurt_active, [V.invulnerable_ticks.change(-1)]),
            when(V.jump_buffer > 0, [V.jump_buffer.change(-1)]),
            when(V.coyote_ticks > 0, [V.coyote_ticks.change(-1)]),
            when(V.edge_z, [V.jump_buffer.set(6)]),
            call('physics_begin_skid'),
            # only input and character moves use local up. paths, objects and swept positions stay in world space
            V.vy.set(self.vertical(V.vy)) if self.reverse else [],
            self._input_step(),
            V.vy.set(self.vertical(V.vy)) if self.reverse else [],
            call('s3k_water_run_tick') if self.water_run else [],
            V.s3k_push_side.set(0),
            *substeps,
            self.char_seam('s3k_char_after_steps'),
            when(V.s3k_char.eq(1), [V.tails_vy.set(self.vertical(V.vy))]) if self.reverse else [],
            call('physics_finish_skid'),
            when(_speed() > V.peak_speed, [V.peak_speed.set(_speed())]),
            when(V.grounded & (abs_(V.surface_angle) > V.ground_angle_abs_peak), [
                V.ground_angle_abs_peak.set(abs_(V.surface_angle)),
            ]),
            # a kill inside the substeps (a solid's crush) keeps physics_respawn's death pose
            when(V.s3k_dead.eq(0), [
                when(V.grounded, [_ground_pose()], else_=[_air_pose()]),
                self.after_motion,
                self.char_seam('s3k_char_pose'),
                # the thrown-back hurt pose holds for the whole arc
                when(V.hurt_active, [V.player_pose.set('hurt')]),
            ]),
            when(V.player_pose.eq('push'), [V.s3k_push_ticks.change(1)], else_=[V.s3k_push_ticks.set(0)]),
            when(self._fell_out(), [call('physics_respawn')]),
            call('physics_record_input'),
            when(V.s3k_p2_pass.eq(0), super_forms.post_motion()) if self.forms else [],
        ])])


# the physics descriptor's fields this half reads (engine/player/collision.py PHYSICS_FIELDS has the list) plus the character
# seams, as PhysicsOptions; substep & state are engine/player/collision.py's and never reach this half
def create_physics(options: PhysicsOptions):
    forced_roll, stick = options.get('forced_roll'), options.get('stick_to_convex')
    if forced_roll is not None and not (isinstance(forced_roll, dict) and isinstance(forced_roll.get('flag'), str)):
        raise ValueError('forcedRoll takes {flag}, the scalar id the zone declares')
    if stick is not None and not (isinstance(stick, dict) and isinstance(stick.get('flag'), str)):
        raise ValueError('stickToConvex takes {flag}, the scalar id the zone declares')
    return _PhysicsBuilder(options).build()
