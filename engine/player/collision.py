# engine/player/collision.py
# engine/player/physics.py's core plus sonic's shield, drop, landing, spring & water-run moves, tile collision, reset & substep

from collections.abc import Callable
from typing import TYPE_CHECKING, TypedDict

from engine.core.blocks import (L, V, abs_, block, broadcast, call, clamp, cos, floor, held, math, procedure, repeat, sin,
                           when)
from engine.player import knuckles, super_forms
from engine.player.characters import by_char, characters_live, physics_part
from engine.core.js_compat import js_entries, js_truthy, keyed
from engine.player.physics import create_physics
from engine.player.tiles import create_tiles, deep_band, layer_active

if TYPE_CHECKING:
    from engine.core.blocks import Block

# the tile collision procedures: engine/player/tiles.py's cell lookup & sensor, then the contact responses defined below
TILE_COLLISION = ('s3k_tile_point', 's3k_sensor', 's3k_ground_contact', 's3k_water_support', 's3k_cancel_inward',
                  's3k_attach_ceiling', 's3k_body_contacts')


def wrap(n):
    return (n + 180) % 360 - 180


def dot(ax, ay, bx, by):
    return ax * bx + ay * by


# engine/player/physics.py create_physics' option (PhysicsOptions) for each descriptor field
_PHYSICS_KEYWORDS = {
    'tileLayer': 'tile_layer', 'substep': 'substep', 'hurtGuard': 'hurt_guard', 'waterRun': 'water_run', 'state': 'state',
    'sampleInput': 'sample_input', 'groundFriction': 'ground_friction', 'airGravity': 'air_gravity',
    'beforeJump': 'before_jump', 'afterMotion': 'after_motion', 'releases': 'releases',
    'forcedRoll': 'forced_roll', 'stickToConvex': 'stick_to_convex', 'shared': 'shared',
}
# the fields this file reads itself, which create_physics never takes
_COLLISION_FIELDS = ('substep', 'state', 'shared', 'tileLayer')
# every field a physics descriptor may set; create_player_physics throws on any other
PHYSICS_FIELDS = tuple(_PHYSICS_KEYWORDS)


# scalar declarations from {id: initial value}, in js's Object.entries order
def _scalars(initial):
    return [{'id': id, 'kind': 'variable', 'name': id, 'initialValue': value} for id, value in js_entries(initial)]


# a zone scalar the zone declares & its objects set & clear
class PlayerFlag(TypedDict):
    flag: str


# what the zone's own player state drops at each engine event (engine/player/physics.py create_physics)
class PlayerReleases(TypedDict, total=False):
    # s3k_kill_clear
    kill: list
    # a hit's start
    hurt: list
    # a hit's start, while obj_tunnel still names the ridden row
    grip: list
    # physics_launch
    launch: list
    # physics_spring_launch
    spring: list
    # s3k_air_landing
    landing: list
    # physics_reset
    reset: list


# a substep hook's result, pushed after the tile procedures
class PhysicsSubstep(TypedDict, total=False):
    declarations: list
    procedures: list
    # the blocks each substep runs after ground contact
    substep: list


class PhysicsDescriptor(TypedDict, total=False):
    """A zone's physics descriptor (PHYSICS_FIELDS, js keys); every field is optional.

    hurtGuard, sampleInput, groundFriction & releases are engine/player/physics.py create_physics' fields.
    """

    # called w/ acts=
    substep: Callable[..., PhysicsSubstep]
    # optional offsets and live chunk or block substitutions for tile queries
    tileLayer: dict
    # the zone's own player scalars as {id: initial value}, declared after sonic's drop state
    state: dict[str, object]
    # the water run & its support (s3k_water_run_tick, s3k_water_support) w/ their counters
    waterRun: bool
    # the condition under which a hit only knocks sonic back
    hurtGuard: Callable[[], Block]
    # the zone's input fragment, before physics_sample_input takes the raw axis
    sampleInput: list
    # the zone's fragment after physics_ground_input picks its friction step
    groundFriction: list
    # ordinary airborne gravity, which a zone can defer until afterMotion
    airGravity: list
    # capture the incoming stance before the jump sets rolling
    beforeJump: list
    # the live rider's fragment after collision and base pose selection
    afterMotion: list
    releases: PlayerReleases
    # spin_dash_flag
    forcedRoll: PlayerFlag
    # stick_to_convex
    stickToConvex: PlayerFlag
    # the zone's ids physics_tick writes that both players share (engine/player/characters.py SHARED), read by a characters
    # build's record check
    shared: list[str]


def _down_roll():
    return held('down') & (abs_(V.ground_speed) > 0.7)


def _cancel_drop():
    return [V.s3k_drop_armed.set(0), V.s3k_drop_charge.set(0), V.s3k_drop_ready.set(0)]


# the sensor direction whose cardinal side faces an angle's surface
def _facing_side(angle):
    return floor((angle + 45) / 90) % 4


def _vertical(value, reverse):
    return value * V.s3k_gravity if reverse else value


# the ground point below sonic's foot, then his centre a radius back along the surface normal
def _stand_on_ground(reverse):
    return [
        V.player_x.set(V.s3k_ground_x - sin(V.surface_angle) * V.collision_radius),
        V.player_y.set(V.s3k_ground_y + _vertical(cos(V.surface_angle) * V.collision_radius, reverse)),
    ]


def _run_along_surface(reverse):
    return [V.vx.set(cos(V.surface_angle) * V.ground_speed), V.vy.set(_vertical(sin(V.surface_angle) * V.ground_speed, reverse))]


# what a landing clears of the air moves
def _landing_clears():
    return [
        V.jump_cut_possible.set(0), V.stomp_active.set(0), V.homing_active.set(0), V.air_action_used.set(0),
        V.air_boost_used.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
    ]


# the sensor angle as a byte angle (rounded, y up)
def _byte_angle():
    return block('operator_round', {'NUM': V.s3k_sensor_angle * (-256 / 360)})


# the byte angle lands in a ceiling curve's quadrant
def _ceiling_curve():
    return (floor((_byte_angle() + 32) % 256 / 64) % 2).eq(1)


# a side probe met a steep overhang on its own side, the curve's attaching angles past the wall: $41-$5F on the left
# (dir 3), $A0-$BF on the right (dir 1); one window test, shifted & widened by the side (3 - dir is 0 or 2)
def _steep_overhang():
    side = 3 - V.s3k_body_direction
    return (V.s3k_body_direction % 2).eq(1) & ((_byte_angle() - 65 - side * 47.5) % 256 < 31 + side / 2)


# the bubble shield's bounce off the landing, up along the surface normal. it leaves him where he landed:
# BubbleShield_Bounce's y_radius shift undoes Player_TouchFloor's, & the port's one radius makes neither
def _bubble_bounce(reverse, forms):
    return [
        # keep both rebound frames on the timer every air-move cancellation already clears
        V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(19 if forms else 12), V.s3k_jump_impulse.set(7.5),
        when(V.in_water, [V.s3k_jump_impulse.set(4)]),
        V.vx.set(V.vx - sin(V.surface_angle) * V.s3k_jump_impulse),
        V.vy.set(V.vy + _vertical(cos(V.surface_angle) * V.s3k_jump_impulse, reverse)),
        V.grounded.set(0), V.obj_standing.set(0), V.stomp_active.set(0), V.rolling.set(1), V.s3k_jumping.set(1),
        V.jump_cut_possible.set(0), broadcast('sfx_bubble_attack'),
    ]


# a ready drop dash released on landing: held direction (else facing) at base speed plus part of the old speed,
# capped w/ the travel; against it a slope keeps half the old speed & flat ground none (sfx_Dash). adaptation:
# base 12 & cap 16 (6 & 8 under water), faster than mania's 8 & 12, so the dash keeps up w/ a spin dash
def _drop_release(reverse):
    drop_speed = V.s3k_drop_direction * V.s3k_drop_base
    return [
        V.s3k_drop_direction.set(V.facing), when(~V.input_axis.eq(0), [V.s3k_drop_direction.set(V.input_axis)]),
        V.facing.set(V.s3k_drop_direction),
        V.s3k_drop_base.set(12), V.s3k_drop_cap.set(16),
        when(V.in_water, [V.s3k_drop_base.set(6), V.s3k_drop_cap.set(8)]),
        when(~(V.vx * V.s3k_drop_direction < 0), [
            V.ground_speed.set(drop_speed + V.ground_speed / 4),
            *clamp('ground_speed', 0 - V.s3k_drop_cap, V.s3k_drop_cap),
        ], else_=[
            when(~V.surface_angle.eq(0), [
                V.ground_speed.set(drop_speed + V.ground_speed / 2),
            ], else_=[V.ground_speed.set(drop_speed)]),
        ]),
        V.vx.set(cos(V.surface_angle) * V.ground_speed), V.vy.set(_vertical(sin(V.surface_angle) * V.ground_speed, reverse)),
        V.rolling.set(1), V.homing_active.set(0), V.stomp_active.set(0), V.air_dash_ticks.set(0),
        V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0), V.s3k_drop_release_ticks.set(16), broadcast('sfx_dash'),
    ]


class _PlayerPhysicsBuilder:
    """The state create_player_physics' steps share while they append in the archive's order.

    The zone's opt-ins (forced roll, stick to convex, water run & the releases) are read as attributes, so each
    step builds its procedure the same way whatever the zone sets.
    """

    def __init__(self, zone, tiles, base, step, roster):
        self.zone, self.tiles, self.step = zone, tiles, step
        self.chars = roster['characters']
        self.expansion = super_forms.enabled(roster['zone_id'])
        self.forms = self.expansion and roster['zone_id'] != 'doomsday'
        self.reverse = super_forms.inverted_zone(roster['zone_id'])
        self.sensor = 's3k_player_sensor' if self.reverse else 's3k_sensor'
        self.water_run = js_truthy(zone.get('waterRun', False))
        self.releases = zone.get('releases', {})
        self.forced_roll = zone.get('forcedRoll')
        self.stick = zone.get('stickToConvex')
        self.procedures = [*base['procedures']]
        self.declarations = [*base['declarations']]

    def vertical(self, value):
        return _vertical(value, self.reverse)

    def proc(self, id, body, *, comment=None):
        self.procedures.append(procedure(id, body, comment=comment))

    # a characters build's seam, called for a character other than sonic (engine/player/characters.py)
    def char_seam(self, id):
        return when(~V.s3k_char.eq(0), [call(id)]) if self.chars else []

    def build(self):
        self._declare_scalars()
        self._cancel_air_moves()
        self._shield_air_input()
        self._drop_tick()
        self._air_landing()
        self._spring_launch()
        self._water_run_tick()
        self.procedures += self.tiles['procedures']
        self.declarations += self.step['declarations']
        self.procedures += self.step['procedures']
        self._ground_contact()
        self._water_support()
        self._cancel_inward()
        self._attach_ceiling()
        self._body_contacts()
        self._reset()
        self._substep()
        return {'declarations': self.declarations, 'procedures': self.procedures}

    def _declare_scalars(self):
        self.declarations += _scalars({
            's3k_death_x': 0, 's3k_death_y': 0, 's3k_death_cause': 'none', 's3k_death_object': '', 's3k_death_plane': 0,
            's3k_ceiling_attach_eligible': 0, 's3k_ceiling_attaches': 0, 's3k_homing_scale': 1,
            's3k_homing_was_active': 0,
            's3k_ground_boost_hits': 0, 's3k_boost_direction': 0, 's3k_raw_input_axis': 0, 's3k_idle_ticks': 0,
            's3k_jump_impulse': 6.5, 's3k_jump_cutoff': 4, 's3k_air_gravity': -0.21875, 's3k_path_changed': 0,
            's3k_path_changes': 0, 's3k_deep_recoveries': 0, 'hurt_active': 0, 's3k_hurt_facing': 1,
            's3k_hurt_ticks': 0,
            'damage_source_x': 0, 's3k_jumping': 0, 's3k_ground_friction': 0.16,
        })
        self.declarations += _scalars({
            's3k_water_running': 0,
            **({'s3k_water_run_entries': 0, 's3k_water_run_ticks': 0} if self.water_run else {}),
            's3k_ceiling_attach_vy': 0, 's3k_ceiling_movement_eligible': 0,
            's3k_collision_plane': 0, 's3k_checkpoint_plane': 0, 's3k_ground_angle': 0, 's3k_ground_x': 0,
            's3k_ground_y': 0, 's3k_ground_attached': 0, 's3k_body_direction': 0, 's3k_body_normal_x': 0,
            's3k_body_normal_y': 0, 's3k_body_inward': 0, 's3k_body_angle': 0, 's3k_tile_contacts': 0,
            's3k_surface_direction': 0,
            # Status_Push: the side (1 right, -1 left) a wall or a solid object's side stopped sonic on this tick, & the
            # ticks the push pose has held
            's3k_push_side': 0, 's3k_push_ticks': 0,
        })
        self.declarations += self.tiles['declarations']
        self.declarations += _scalars({
            's3k_spring_boost_block': 0, 's3k_spring_down_pending': 0, 'launch_spring_horizontal': 0,
            's3k_spring_keeps_boost': 0, 's3k_dash_scale': 1, 's3k_rebound_speed': 4.5, 's3k_shield_used': 0,
            's3k_shield_action': 0, 's3k_shield_ticks': 0, 's3k_drop_armed': 0, 's3k_drop_charge': 0,
            **({'s3k_shield_fire_facing': 1, 's3k_bubble_idle_start': 0} if self.forms else {}),
            **({'s3k_shield_fire_gravity': 1} if self.reverse else {}),
            's3k_drop_ready': 0,
            's3k_drop_release_ticks': 0, 's3k_drop_direction': 1, 's3k_drop_base': 12, 's3k_drop_cap': 16,
            **(self.zone.get('state') or {}), 's3k_step_was_grounded': 0,
        })

    def _cancel_air_moves(self):
        self.proc('s3k_cancel_air_moves', [
            *_cancel_drop(), V.s3k_spring_down_pending.set(0), V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0),
            V.homing_active.set(0), V.stomp_active.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0),
            V.air_boost_ticks.set(0), V.boost_active.set(0), V.s3k_boost_direction.set(0), V.jump_buffer.set(0),
            V.jump_cut_possible.set(0),
        ])

    # a tile landing's ball: down at speed, or always under a forced roll (Player_TouchFloor_Check_Spindash skips the
    # unroll while spin_dash_flag is set)
    def _landing_roll(self):
        if self.forced_roll:
            return ~V[self.forced_roll['flag']].eq(0) | _down_roll()
        return _down_roll()

    def _shield_air_input(self):
        # shield moves use up+z
        shield_press = ((V.edge_z & held('up') & ~V.s3k_shield_used)
                        & (V.air_action_taken.eq(0) & V.obj_invincibility_ticks.eq(0)))
        fire_or_lightning = V.obj_shield.eq(5) | V.obj_shield.eq(6)
        if self.expansion:
            fire_or_lightning = fire_or_lightning & V.s3k_super_active.eq(0)
        self.proc('s3k_shield_air_input', [
            when(shield_press, [
                when(fire_or_lightning, [
                    call('s3k_cancel_air_moves'), V.air_action_taken.set(1), V.s3k_shield_used.set(1),
                    V.s3k_shield_action.set(V.obj_shield), V.s3k_shield_ticks.set(12), V.air_action_used.set(1),
                    V.rolling.set(1), V.s3k_jumping.set(0),
                    when(V.obj_shield.eq(5), [
                        # Obj_FireShield_Main holds this orientation through reversals before the first draw
                        V.s3k_shield_fire_facing.set(V.facing) if self.forms else [],
                        V.s3k_shield_fire_gravity.set(V.s3k_gravity) if self.reverse else [],
                        V.vx.set(V.facing * 8), V.ground_speed.set(V.vx), V.vy.set(0), broadcast('sfx_fire_attack'),
                    ], else_=[V.vy.set(5.5), broadcast('sfx_electric_attack')]),
                ]),
            ]),
        ])

    def _drop_tick(self):
        # mania Player_JumpAbility_Sonic: the air z press starts the count alongside homing/dash, and 20 held ticks make
        # it ready w/ the spin dash's rev (spindash); releasing before then only pauses the count; releasing once ready
        # drops it for the rest of the jump; a started air boost cancels it (engine/player/physics.py physics_air_input)
        self.proc('s3k_drop_tick', [
            when(V.edge_down | (V.hurt_active | (V.s3k_shield_action > 0)), _cancel_drop()),
            when(V.s3k_drop_ready & ~held('jump'), _cancel_drop()),
            when(V.s3k_drop_armed & held('jump'), [
                when(V.s3k_drop_charge < 20, [V.s3k_drop_charge.change(1)]),
                when(V.s3k_drop_charge.eq(20), [
                    when(~V.s3k_drop_ready, [broadcast('s3k_watch_spindash')]), V.s3k_drop_ready.set(1),
                    V.rolling.set(1),
                ]),
            ]),
        ])

    def _air_landing(self):
        self.proc('s3k_air_landing', [
            # the zone's landing release, then Player_TouchFloor ends the enemy chain
            self.releases.get('landing', []), V.s3k_chain.set(0),
            # a downward spring can turn its impact into downhill tangent speed; boost should inherit that direction
            when(V.s3k_spring_down_pending, [
                when(~V.ground_speed.eq(0), [V.facing.set(1 - 2 * (V.ground_speed < 0))]),
                V.s3k_spring_down_pending.set(0),
            ]),
            V.s3k_shield_used.set(0),
            when(V.s3k_shield_action.eq(7) & V.obj_shield.eq(7), _bubble_bounce(self.reverse, self.forms), else_=[
                when(V.s3k_drop_ready & (held('jump') & ~V.hurt_active), _drop_release(self.reverse)), V.s3k_shield_action.set(0),
            ]),
            *_cancel_drop(),
            # a characters build's landing seam for tails & knuckles (engine/player/characters.py s3k_char_landing)
            self.char_seam('s3k_char_landing'),
        ])

    def _spring_launch(self):
        # loc_2324C clears the active move on the rider's own pass, before any same-tick grab
        release = []
        if self.expansion and self.chars:
            release = when(V.s3k_char_state > 0, [
                by_char([], [call('s3k_char_clear')], knuckles.horizontal_spring()),
            ])
        # adaptation: a sideways spring flips a held ground boost to its launch direction instead of cancelling it
        self.proc('physics_spring_launch', [
            V.s3k_spring_keeps_boost.set(V.launch_spring_horizontal & V.boost_active),
            self.releases.get('spring', []), V.s3k_spring_boost_block.set(held('boost') & ~V.s3k_spring_keeps_boost),
            V.s3k_boost_direction.set(0), V.boost_active.set(0), V.air_boost_ticks.set(0),
            when(V.launch_spring_horizontal, [
                call('s3k_cancel_air_moves'), V.s3k_shield_used.set(0), V.hurt_active.set(0), V.s3k_jumping.set(0),
                V.vx.set(V.launch_vx * V.environment_speed), V.ground_speed.set(V.vx),
                V.facing.set(1 - 2 * (V.vx < 0)), V.move_lock.set(15), V.air_action_used.set(0),
                V.air_boost_used.set(0),
                V.spin_charge.set(0), V.obj_standing.set(0), release,
            ], else_=[call('physics_launch'), V.s3k_spring_down_pending.set(self.vertical(V.launch_vy) < 0)]),
            V.launch_spring_horizontal.set(0),
            when(V.s3k_spring_keeps_boost, [V.boost_active.set(1), V.s3k_boost_direction.set(V.facing)]),
        ])

    def _water_run_tick(self):
        # the original splash object starts support only at a matching dry lip with zero vertical speed
        if self.water_run:
            surface = L.water_surface[1]
            run_lost = ((~V.grounded | (abs_(V.vy) > 0.001))
                        | ((abs_(V.vx) < 7) | (V.player_y > surface + V.collision_radius + 2)))
            at_dry_lip = ~(abs_(V.player_y - V.collision_radius - (surface + 1)) > 1)
            run_starts = ((V.grounded & ~V.in_water)
                          & ((abs_(V.vy) < 0.001) & ~(abs_(V.vx) < 7) & at_dry_lip))
            self.proc('s3k_water_run_tick', [
                when(V.s3k_water_running, [when(run_lost, [V.s3k_water_running.set(0)])], else_=[
                    when(run_starts, [V.s3k_water_running.set(1), V.s3k_water_run_entries.change(1)]),
                ]),
                when(V.s3k_water_running, [
                    V.s3k_water_run_ticks.change(1), V.surface_angle.set(0), V.vy.set(0), V.ground_speed.set(V.vx),
                    when((V.stage_ticks % 16).eq(14), [broadcast('sfx_water_skid')]),
                ]),
            ])

    # a corner can bury the probe without a plane swap. retry once on each layer that missed
    def _contact_probe(self):
        single = [
            call(self.sensor),
            when(~V.s3k_sensor_found & V.s3k_sensor_origin_inside, [
                V.s3k_sensor_min.set(deep_band()), V.s3k_deep_recoveries.change(1), call(self.sensor),
            ]),
        ]
        second = self.zone.get('tileLayer', {}).get('secondLayer')
        if second:
            return when(layer_active(second), [call('s3k_layered_contact')], else_=single)
        return single

    def _ground_contact(self):
        supported = V.s3k_sensor_found & (abs_(wrap(V.s3k_sensor_angle - V.surface_angle)) < 65)
        let_go = ~(abs_(V.surface_angle) < 67.5) & (abs_(V.ground_speed) < 2.5)
        if self.stick:
            stuck = ~V[self.stick['flag']].eq(0)
            supported = V.s3k_sensor_found & ((abs_(wrap(V.s3k_sensor_angle - V.surface_angle)) < 65) | stuck)
            let_go = let_go & ~stuck
        self.proc('s3k_ground_contact', [
            V.s3k_ground_attached.set(0), V.s3k_ground_angle.set(V.surface_angle),
            V.s3k_sensor_direction.set(_facing_side(V.surface_angle)),
            V.s3k_surface_direction.set(V.s3k_sensor_direction),
            V.s3k_sensor_x.set(V.player_x + sin(V.surface_angle) * V.collision_radius),
            V.s3k_sensor_y.set(V.player_y - self.vertical(cos(V.surface_angle) * V.collision_radius)),
            V.s3k_sensor_mask.set(1), V.s3k_sensor_min.set(-6),
            when(V.s3k_path_changed, [V.s3k_sensor_min.set(deep_band())]),
            V.s3k_sensor_max.set(8), when(stuck, [V.s3k_sensor_max.set(32)]) if self.stick else [],
            self._contact_probe(),
            when(supported, [
                V.s3k_ground_x.set(V.s3k_sensor_x + V.s3k_sensor_dx * V.s3k_sensor_distance),
                V.s3k_ground_y.set(V.s3k_sensor_y + V.s3k_sensor_dy * V.s3k_sensor_distance),
                V.surface_angle.set(V.s3k_sensor_angle),
                *_stand_on_ground(self.reverse),
                *_run_along_surface(self.reverse), V.s3k_ground_attached.set(1),
                # Player_SlopeRepel lets go of a surface at or past 67.5 degrees ($30) under 2.5 px a tick; a shallower
                # slope keeps him on & pushes him downhill instead (physics.py)
                when(let_go, [V.s3k_ground_attached.set(0), V.coyote_ticks.set(0)]),
            ]),
            V.grounded.set(V.s3k_ground_attached),
        ])

    def _water_support(self):
        # dry terrain above the water wins; descending banks release into the supported water plane
        if self.water_run:
            on_water = L.water_surface[1] + V.collision_radius + 1
            self.proc('s3k_water_support', [
                V.player_y.set(on_water), V.surface_angle.set(0), V.vy.set(0), V.s3k_surface_direction.set(0),
                call('s3k_ground_contact'),
                # compare the terrain boundary: rotating the radius onto a shallow bank lowers sonic's center
                when(V.grounded & (V.s3k_ground_y > L.water_surface[1]), [V.s3k_water_running.set(0)], else_=[
                    V.grounded.set(1), V.player_y.set(on_water), V.surface_angle.set(0),
                    V.vx.set(V.ground_speed), V.vy.set(0), V.s3k_surface_direction.set(0),
                ]),
            ])

    def _cancel_inward(self):
        # a side probe's stop is Sonic_Move's wall check (loc_113A0), which sets Status_Push
        self.proc('s3k_cancel_inward', [
            V.s3k_body_inward.set(dot(V.vx, V.vy, V.s3k_body_normal_x, V.s3k_body_normal_y)),
            when(V.s3k_body_inward < 0, [
                when((V.s3k_body_direction % 2).eq(1), [V.s3k_push_side.set(0 - V.s3k_body_normal_x)]),
                V.vx.change(V.s3k_body_normal_x * (0 - V.s3k_body_inward)),
                V.vy.change(V.s3k_body_normal_y * (0 - V.s3k_body_inward)),
                when(V.grounded, [V.ground_speed.set(dot(V.vx, V.vy, cos(V.surface_angle), self.vertical(sin(V.surface_angle))))]),
                V.homing_active.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
            ]),
            V.s3k_tile_contacts.change(1),
        ])

    def _attach_ceiling(self):
        # sonic 3 transfers a rising spring launch onto a steep ceiling curve instead of cancelling it: the ground
        # point is the probe's contact, the speed this tick's rise before any probe cancelled it
        self.proc('s3k_attach_ceiling', [
            V.s3k_ground_x.set(V.s3k_sensor_x + V.s3k_sensor_dx * V.s3k_sensor_distance),
            V.s3k_ground_y.set(V.s3k_sensor_y + V.s3k_sensor_dy * V.s3k_sensor_distance),
            V.surface_angle.set(V.s3k_sensor_angle), V.ground_speed.set(V.s3k_ceiling_attach_vy),
            when(V.surface_angle < 0, [V.ground_speed.set(0 - V.ground_speed)]),
            *_stand_on_ground(self.reverse),
            V.grounded.set(1), V.s3k_surface_direction.set(_facing_side(V.surface_angle)),
            *_run_along_surface(self.reverse),
            *_landing_clears(),
            V.rolling.set(self._landing_roll()), V.s3k_ceiling_attaches.change(1),
        ])

    def _landing_y(self):
        return V.player_y - self.vertical(V.collision_radius) - self.vertical(V.s3k_sensor_distance)

    def _contact_response(self):
        floor_landing = ~V.obj_controlled & (V.grounded.eq(0) & (V.s3k_body_direction.eq(0)
                                                                 & (abs_(V.s3k_sensor_angle) < 75)))
        land_on_floor = [
            V.s3k_ground_x.set(V.player_x), V.s3k_ground_y.set(self._landing_y()),
            V.ground_speed.set(dot(V.vx, V.vy, cos(V.s3k_sensor_angle), self.vertical(sin(V.s3k_sensor_angle)))),
            V.surface_angle.set(V.s3k_sensor_angle), V.grounded.set(1), V.s3k_surface_direction.set(0),
            # keep the radius normal to a sloped landing so the next support query starts outside it
            *_stand_on_ground(self.reverse), *_landing_clears(),
            V.rolling.set(self._landing_roll()), *_run_along_surface(self.reverse),
        ]
        # slope pixels intersect a cardinal body probe while its normal support is valid
        push_out = when(~V.grounded | (abs_(wrap(V.s3k_sensor_angle - V.surface_angle)) > 65), [
            V.player_x.change(V.s3k_sensor_dx * V.s3k_sensor_distance),
            V.player_y.change(V.s3k_sensor_dy * V.s3k_sensor_distance), call('s3k_cancel_inward'),
            when(V.s3k_body_direction.eq(2), [V.jump_cut_possible.set(0)]),
        ])
        # the ball's top probe meets a corner's flatter top first, so a side probe on its steep overhang attaches too
        # (Player_HitCeilingAndWalls' sensors sit x_radius either side); NOTES.md#s3k_attach_ceiling
        # * still airborne: a side attach earlier in the probe loop ends the tick's attaches
        steep = V.grounded.eq(0) & ((V.s3k_body_direction.eq(2) & _ceiling_curve()) | _steep_overhang())
        hit_wall_or_ceiling = when(V.s3k_ceiling_attach_eligible & steep, [call('s3k_attach_ceiling')],
                                   else_=[push_out])
        return when(floor_landing, land_on_floor, else_=[hit_wall_or_ceiling])

    # loc_11F00 sends angles $20..$5f straight to sub_11FD6. a wall path first checks the head via sub_11FEE,
    # leaving the top bit in d5 on a miss. under reverse gravity world vy already has the source y_vel sign
    def _inverted_mask(self):
        if not self.reverse:
            return []
        diagonal = 250 / 256
        return when((V.s3k_gravity < 0) & ~V.grounded, [
            when(V.s3k_body_direction.eq(2), [V.s3k_sensor_mask.set(1)]),
            when(V.s3k_body_direction.eq(0), [
                when(V.vx < 0, [
                    when(V.vx > V.vy * -diagonal, [V.s3k_sensor_mask.set(2)]),
                ], else_=[
                    when(~(V.vy < V.vx * diagonal), [V.s3k_sensor_mask.set(2)]),
                ]),
            ]),
        ])

    def _body_contacts(self):
        rise = self.vertical(V.vy)
        ceiling_eligible = ~V.obj_controlled & (~V.grounded & ((rise > 0) & ~(rise < abs_(V.vx))))
        # a probe runs off the side sonic stands on & only against a side he moves toward (or barely away from)
        probe_side = (~(V.grounded & V.s3k_body_direction.eq(V.s3k_surface_direction))
                      & (dot(V.vx, V.vy, V.s3k_body_normal_x, V.s3k_body_normal_y) < 0.01))
        # source collision dispatch uses the movement's original velocity; a wall cancelling vx in one substep
        # must not promote a horizontal jump into a ceiling-attach path in the next
        self.proc('s3k_body_contacts_step', [
            when(V.step_index.eq(1), [V.s3k_ceiling_movement_eligible.set(ceiling_eligible)]),
            V.s3k_ceiling_attach_eligible.set(V.s3k_ceiling_movement_eligible & ceiling_eligible),
            call('s3k_body_probes'),
        ])
        # carried collision calls directly, outside the movement substep loop
        self.proc('s3k_body_contacts', [
            V.s3k_ceiling_attach_eligible.set(ceiling_eligible), call('s3k_body_probes'),
        ])
        self.proc('s3k_body_probes', [
            V.s3k_ceiling_attach_vy.set(rise),
            V.s3k_body_direction.set(0), repeat(4, [
                V.s3k_sensor_direction.set(V.s3k_body_direction), V.s3k_body_angle.set(V.s3k_body_direction * 90),
                V.s3k_body_normal_x.set(0 - sin(V.s3k_body_angle)), V.s3k_body_normal_y.set(self.vertical(cos(V.s3k_body_angle))),
                when(probe_side, [
                    V.s3k_sensor_x.set(V.player_x - V.s3k_body_normal_x * V.collision_radius),
                    V.s3k_sensor_y.set(V.player_y - V.s3k_body_normal_y * V.collision_radius),
                    V.s3k_sensor_mask.set(2), when(V.s3k_body_direction.eq(0), [V.s3k_sensor_mask.set(1)]),
                    self._inverted_mask(),
                    V.s3k_sensor_min.set(-5), when(V.s3k_path_changed, [V.s3k_sensor_min.set(deep_band())]),
                    V.s3k_sensor_max.set(0.1), self._contact_probe(),
                    when(V.s3k_sensor_found, [self._contact_response()]),
                ]),
                V.s3k_body_direction.change(1),
            ]),
        ], comment=('Upside down, falling feet check sides and bottoms. A sideways move keeps the top check '
                    'from the head probe. The angle table rounds ratios from 250/256 to a diagonal. '
                    'Left ties go sideways, right ties and zero speed count as falling.') if self.reverse else None)

    def _reset(self):
        # reset clears the move set, then resolves support with tile contact instead of the polygon query
        # * the shield clears before the water test: Kill_Character clears status_secondary & the restart
        #   (loc_1257C -> Level) clears the object RAM, so a fire or lightning shield never meets a reset point's water
        self.proc('physics_reset', [
            [super_forms.clear(), V.s3k_gravity.set(1)] if self.expansion else [],
            [V.s3k_shoes_masked.set(0), V.s3k_super_phase.set(0)] if self.forms else [],
            [V.s3k_shield_fire_facing.set(1), V.s3k_bubble_idle_start.set(0)] if self.forms else [],
            V.s3k_shield_fire_gravity.set(1) if self.reverse else [],
            V.player_x.set(V.checkpoint_x), V.player_y.set(V.checkpoint_y), V.vx.set(0), V.vy.set(0),
            V.ground_speed.set(0),
            V.surface_angle.set(0), V.grounded.set(0), V.facing.set(V.checkpoint_facing), V.rings.set(0),
            V.boost.set(100),
            V.rolling.set(0), V.spin_charge.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
            V.jump_buffer.set(0),
            V.coyote_ticks.set(0), V.jump_cut_possible.set(0), V.homing_active.set(0), V.target_valid.set(0),
            V.hit_request.set(0), V.boost_active.set(0), V.air_boost_ticks.set(0), V.air_dash_ticks.set(0),
            V.dash_recovery_ticks.set(0), V.dash_direction.set(V.checkpoint_facing), V.stomp_active.set(0),
            V.invulnerable_ticks.set(0), V.ring_loss.set(0), V.player_pose.set('idle'), V.peak_speed.set(0),
            V.ground_angle_abs_peak.set(0), V.skid_active.set(0), V.skid_ticks.set(0),
            V.skid_facing.set(V.checkpoint_facing), V.launch_preserve_vx.set(0), V.in_water.set(0),
            V.water_index.set(0),
            V.water_splash_ticks.set(0), V.obj_shield.set(0), call('physics_update_water'), V.water_splash_ticks.set(0),
            call('physics_record_input'), V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
            call('s3k_cancel_air_moves'), V.obj_invincibility_ticks.set(0), V.obj_boss_controlled.set(0),
            V.move_lock.set(0),
            V.s3k_spring_boost_block.set(0), V.s3k_drop_release_ticks.set(0), V.s3k_shield_used.set(0),
            V.s3k_boost_direction.set(0), V.s3k_raw_input_axis.set(0), self.releases.get('reset', []),
            V.s3k_idle_ticks.set(0),
            V.s3k_homing_scale.set(1), V.s3k_homing_was_active.set(0),
            V.s3k_collision_plane.set(V.s3k_checkpoint_plane),
            V.s3k_path_changed.set(0), V.s3k_path_changes.set(0), V.s3k_deep_recoveries.set(0),
            V.s3k_water_running.set(0),
            [V.s3k_water_run_entries.set(0), V.s3k_water_run_ticks.set(0)] if self.water_run else [],
            V.hurt_active.set(0), V.s3k_hurt_ticks.set(0), V.s3k_jumping.set(0),
            V[self.forced_roll['flag']].set(0) if self.forced_roll else [],
            V[self.stick['flag']].set(0) if self.stick else [],
            V.s3k_dead.set(0), V.s3k_dead_ticks.set(0), V.s3k_shoes_ticks.set(0), V.s3k_speed_mul.set(1),
            V.s3k_air_cap.set(8), V.s3k_chain.set(0), V.surface_angle.set(0), V.s3k_tile_contacts.set(0),
            V.s3k_last_gravity.set(V.s3k_gravity) if self.reverse else [],
            V.s3k_tile_queries.set(0), V.grounded.set(1), call('s3k_ground_contact'), call('camera_reset'),
            self.char_seam('s3k_char_clear'),
        ])

    # a forced roll that lost the ball on an object top (engine/objects/runtime.py _land_on; RideObject_SetRide unrolls)
    # releases SonicKnux_Spindash's dash at word_11CF2's 8 ($800) facing (sfx_Dash), or w/ Down holds the charge; one
    # it already rolled gets the ball back. adaptation: released on the landing tick, scaled by environment_speed
    def _forced_landing(self):
        flag = V[self.forced_roll['flag']]
        return when(V.grounded & (~flag.eq(0) & ~V.rolling), [
            when(V.s3k_step_was_grounded, [V.rolling.set(1)], else_=[
                flag.set(0),
                when(held('down'), [V.spin_charge.set(8), V.ground_speed.set(0)], else_=[
                    V.ground_speed.set(V.facing * 8 * V.environment_speed), V.rolling.set(1), V.jump_buffer.set(0),
                    broadcast('sfx_dash'),
                ]),
            ]),
        ])

    def _substep(self):
        if self.water_run:
            ground_support = when(V.s3k_water_running, [call('s3k_water_support')], else_=[call('s3k_ground_contact')])
        else:
            ground_support = call('s3k_ground_contact')
        hurt_landing = [
            V.hurt_active.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0),
            V.jump_buffer.set(0),
            V.invulnerable_ticks.set(120), V[self.forced_roll['flag']].set(0) if self.forced_roll else [],
        ]
        target_dx = V.target_x - V.player_x
        target_dy = V.target_y - V.player_y
        homing_arrival = [
            V.hit_request.set(V.target_index), V.homing_active.set(0), V.s3k_jumping.set(0), V.air_action_used.set(0),
            V.vx.set(0), V.ground_speed.set(0), V.vy.set(self.vertical(4.5)), when(V.in_water, [V.vy.set(self.vertical(2.5))]),
            V.jump_cut_possible.set(0),
        ]
        self.proc('physics_substep', [
            V.s3k_step_was_grounded.set(V.grounded),
            # a zero nudge copies player_x, so previous_x keeps its stored value & type
            when(V.s3k_jump_nudge_x.eq(0), [V.previous_x.set(V.player_x)], else_=[
                V.previous_x.set(V.player_x - V.s3k_jump_nudge_x), V.s3k_jump_nudge_x.set(0),
            ]),
            V.previous_y.set(V.player_y),
            V.player_x.change(V.vx / V.step_count), V.player_y.change(V.vy / V.step_count),
            when(V.player_x < V.collision_radius, [
                V.player_x.set(V.collision_radius), V.vx.set(0), V.ground_speed.set(0),
            ]),
            when(V.player_x > V.stage_length - V.collision_radius, [
                V.player_x.set(V.stage_length - V.collision_radius), V.vx.set(0), V.ground_speed.set(0),
            ]),
            call('s3k_path_tick'),
            when(V.grounded, [ground_support]), self.step['substep'], call('s3k_body_contacts_step'),
            call('s3k_platform_contact'),
            # every landing path (tiles, ceiling attach, platforms, water support) has run; s3 sub_1319C stops a hurt
            # landing dead
            when(V.grounded, [V.s3k_jumping.set(0), when(V.hurt_active, hurt_landing)]),
            when(V.grounded & ~V.s3k_step_was_grounded, [call('s3k_air_landing')]),
            self._forced_landing() if self.forced_roll else [],
            call('physics_update_water'),
            when(V.homing_active & V.target_valid, [
                V.homing_distance.set(math('sqrt', target_dx * target_dx + target_dy * target_dy)),
                when(V.homing_distance < 14, homing_arrival),
            ]),
        ])


# acts lists the build's acts & collision each one's read_collision_data (engine/player/tiles.py) under 'act<n>'; a manifest
# act w/ wrap: true reads tile rows modulo the act height; view (the build's profile) decides the character seams
# what forcedRoll & stickToConvex do: engine/NOTES.md#create_player_physics
def create_player_physics(*, zone: PhysicsDescriptor | None = None, manifest, acts, collision, view):
    zone = {} if zone is None else zone
    for key, _ in js_entries(zone):
        if key not in PHYSICS_FIELDS:
            raise ValueError('Unknown physics descriptor field ' + key)
    chars = characters_live(view)
    zone_id = manifest.get('id')
    roster = {'zone_id': zone_id, 'characters': chars}
    wraps = any(js_truthy(keyed(manifest['acts'], act).get('wrap')) for act in acts)
    tiles = create_tiles(acts, collision, wrap=wraps, reverse=super_forms.inverted_zone(zone_id),
                         layer=zone.get('tileLayer'))
    base = create_physics({**{_PHYSICS_KEYWORDS[key]: value for key, value in zone.items() if key not in _COLLISION_FIELDS},
                           **roster})
    substep_hook = zone.get('substep')
    extra_step = substep_hook(acts=acts) if substep_hook is not None else None
    step = {'declarations': [], 'procedures': [], 'substep': [], **(extra_step or {})}
    built = _PlayerPhysicsBuilder(zone, tiles, base, step, roster).build()
    if not chars:
        return built
    # the characters' record scalars & seams follow sonic's; engine/compose.py's characters finish reads the rest
    share = physics_part(view, zone.get('shared', []))
    share['characters']['zoneId'] = zone_id
    return {'declarations': [*built['declarations'], *share['declarations']],
            'procedures': [*built['procedures'], *share['procedures']], 'characters': share['characters']}
