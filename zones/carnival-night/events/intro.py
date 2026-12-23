# zones/carnival-night/events/intro.py
# act 1's temporary tails actor for sonic alone and the existing character-mode openings

from engine.core.acts import for_act
from engine.core.blocks import V, add, broadcast, call, floor, math, when
from engine.player.characters import CHAR, MODE, P2, characters_live
from engine.objects.rows import all_
from engine.objects.runtime import hold_pose
from engine.objects.terrain import object_sensor
from engine.player.physics import carried_tick, clear_actions
from engine.player.tails_carry import grab, hang, jump_off, probe_at
from zones.carnival_night.manifest import manifest

# Tails_CPU_routine's entries this opening runs (Tails_CPU_Control_Index): loc_13A10's start, loc_13FC2's grab,
# loc_13FFA's carry, loc_1425C & loc_14286 (tails alone) & the normal follow; detail: zones/carnival-night/docs/NOTES.md#intro
ROUTINE = {'start': 0, 'normal': 6, 'grab': 0xC, 'carry': 0xE, 'fly': 0x20, 'glide': 0x22}
# act 1's start (loc_13A10 puts tails at ($18,$600), sonic's start), y up
START_X, START_Y = manifest['acts']['1']['start']
# loc_13FC2 & loc_1425C: double_jump_property (8*60)/2 & x_vel $100 (the carry's $1C under tails is
# engine/player/tails_carry.py CARRY_DROP)
FLIGHT_TIMER, FLY_IN_VX = 240, 1
# Tails_Move_FlySwim's glide (y_vel + 8) & Tails_InputAcceleration_Freespace's air accel ($18), px a tick
GLIDE_FALL, AIR_ACCEL = 8 / 256, 0x18 / 256
# the opening's own scalars: whether sonic hangs from tails (Flying_carrying_Sonic_flag) & the restarts seen
STATE = {'s3k_cpu_cnz_carry': 0, 's3k_cpu_cnz_respawns': 0}
# the sonic-alone actor owns its state independently of p2, the sidekick and the assist
ACTOR_STATE = {name: 0 for name in (
    'cnz_tails', 'cnz_tails_carry', 'cnz_tails_x', 'cnz_tails_y', 'cnz_tails_vx', 'cnz_tails_vy',
    'cnz_tails_hop_start', 'cnz_tails_grounded', 'cnz_tails_flap', 'cnz_tails_contact', 'cnz_tails_age', 'cnz_tails_respawns',
)}


# Level_frame_counter's low bits during a play tick (it counts the tick before stage_ticks does)
def _frame_bits(mask):
    return (V.stage_ticks + 1) % (mask + 1)


# SpawnLevelMainSprites' loc_68D0 branch: act 1 at its start (no post hit), at the stage's first tick or a respawn
def _fresh():
    return all_(V.s3k_act.eq(1), V.checkpoint_x.eq(START_X), V.checkpoint_y.eq(START_Y))


# the engine's checkpoint contact updates its saved coordinates before this zone's contact tail
def intro_checkpoint(c):
    changed = ~V.checkpoint_x.eq(START_X) | ~V.checkpoint_y.eq(START_Y)
    return for_act(c['acts'], 1, [when(changed, [V.s3k_star_post_hit.set(1)])])


# the physics descriptor's sampleInput, player 1's pass only: the restart arms the mode's opening, and while tails
# alone flies in (loc_14286) his pad is $22's: no input but Right when Level_frame_counter & $1F is 0, until he lands
def intro_input(view, acts):
    if 1 not in acts:
        return []
    actor = _actor_input(view)
    if not characters_live(view):
        return actor
    restart = V.stage_ticks.eq(0) | ~V.s3k_respawns.eq(V.s3k_cpu_cnz_respawns)
    pulse = add(0, _frame_bits(0x1F).eq(0))
    routine = V.s3k_cpu_routine
    tails_alone = routine.eq(ROUTINE['glide']) & V.s3k_character.eq(MODE['tails'])
    opening = routine.eq(ROUTINE['grab']) | routine.eq(ROUTINE['carry']) | routine.eq(ROUTINE['glide'])
    return [*actor, when(V.s3k_p2_pass.eq(0), [
        when(restart, [
            # a stage left mid-opening leaves no hold, zone-driven tails or opening routine behind
            V.s3k_cpu_cnz_respawns.set(V.s3k_respawns), when(V.s3k_cpu_cnz_carry, [V.obj_boss_controlled.set(0)]),
            V.s3k_cpu_cnz_carry.set(0), when(V.s3k_sidekick.eq(3), [V.s3k_sidekick.set(1)]),
            when(opening, [routine.set(ROUTINE['normal'])]),
            # the sonic & tails mode's tails runs the zone's routines (s3k_sidekick 3) from loc_13A10
            when(_fresh() & V.s3k_character.eq(MODE['sonic_tails']), [
                V.s3k_sidekick.set(3), routine.set(ROUTINE['start']),
            ]),
            # loc_68FC sets $20 for tails alone & loc_1425C flies him at once: flying, timer full, x_vel $100, in air
            when(_fresh() & V.s3k_character.eq(MODE['tails']), [
                routine.set(ROUTINE['glide']), V.s3k_char_state.set(1), V.s3k_char_timer.set(FLIGHT_TIMER),
                V.grounded.set(0), V.vx.set(FLY_IN_VX), V.vy.set(0), V.ground_speed.set(0), V.facing.set(1),
            ]),
        ]),
        when(tails_alone & V.s3k_char.eq(CHAR['tails']), [
            # landed: routine 6 (below $1A, so his own pad is back next tick) w/ his speeds cleared
            when(V.grounded, [
                routine.set(ROUTINE['normal']), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
            ], else_=[
                V.input_axis.set(pulse), V.edge_z.set(0), V.edge_x.set(0), V.edge_down.set(0), V.facing.set(1),
                V.s3k_held_left.set(0), V.s3k_held_right.set(pulse),
            ]),
        ]),
    ])]


# loc_13FC2's sub_1459E: sonic hangs $1C under tails w/ tails' speed & facing, his own moves held (object_control 3)
def _grab():
    return [V.obj_boss_controlled.set(1), V.s3k_cpu_cnz_carry.set(1), *grab(*_tails())]


# tails' position, speed & facing, which Tails_Carry_Sonic's loc_14474 hangs sonic from
def _tails():
    return P2.player_x, P2.player_y, P2.vx, P2.vy, P2.facing


# loc_13FFA's landing branch: routine 6 & tails' speeds cleared, still airborne & flying, for the cpu (s3k_sidekick
# 1); a carry still under way lets sonic go
def _hand_back():
    return [
        when(V.s3k_cpu_cnz_carry, [V.obj_boss_controlled.set(0)]),
        V.s3k_cpu_routine.set(ROUTINE['normal']), V.s3k_sidekick.set(1), V.s3k_cpu_cnz_carry.set(0),
        P2['vx'].set(0), P2['vy'].set(0), P2['ground_speed'].set(0), P2['grounded'].set(0),
    ]


# Tails_Carry_Sonic's jump (loc_14410): a press lets go, curled at -$380 & x_vel -+$200 by a held arrow, else tails'
def _jump_off():
    return when(V.s3k_cpu_cnz_carry & V.edge_z, [*jump_off(), V.s3k_cpu_cnz_carry.set(0)])


# Tails_FlyingSwimming w/ $E's pad: the flight timer (odd Level_frame_counter), the glide's fall, the Right pulse's
# accel, then the move; tails reaching the floor first hands him back to the cpu (adaptation: no scripted collision)
def _tails_glide():
    return [
        when(_frame_bits(1).eq(1) & (P2.s3k_char_timer > 0), [P2['s3k_char_timer'].change(-1)]),
        P2['vy'].change(0 - GLIDE_FALL), when(_frame_bits(0x1F).eq(0), [P2['vx'].change(AIR_ACCEL)]),
        P2['player_x'].change(P2.vx), P2['player_y'].change(P2.vy),
        *probe_at(P2.player_x, P2.player_y - 16), when(V.s3k_probe_solid, _hand_back()),
    ]


# the sonic & tails mode's second Tails_Carry_Sonic (Tails_FlyingSwimming, Player_mode 0): sonic hangs under the moved
# tails; his feet reaching the floor let go w/ tails' speed, & sonic's own landing next tick ends the carry routine
def _carry_after_move():
    return when(V.s3k_cpu_cnz_carry, [
        *hang(*_tails()), *probe_at(V.player_x, V.player_y - V.collision_radius - 2),
        when(V.s3k_probe_solid, [V.obj_boss_controlled.set(0), V.s3k_cpu_cnz_carry.set(0)]),
    ])


# the playTail fragment: the sonic & tails mode's tails while the zone drives him (s3k_sidekick 3), routines 0, $C & $E
def intro_tick(c):
    if not characters_live(c['view']):
        return for_act(c['acts'], 1, _actor_tick(c))
    routine = V.s3k_cpu_routine
    return for_act(c['acts'], 1, [*_actor_tick(c), when(V.s3k_sidekick.eq(3) & V.s3k_p2_pass.eq(0), [
        # loc_13A10's act $300 branch & loc_13A5A: tails at the start, in the air, timers clear, then $C
        when(routine.eq(ROUTINE['start']), [
            P2['player_x'].set(START_X), P2['player_y'].set(START_Y), P2['vx'].set(0), P2['vy'].set(0),
            P2['ground_speed'].set(0), P2['grounded'].set(0), P2['facing'].set(1), P2['s3k_char'].set(CHAR['tails']),
            V.s3k_cpu_flight_timer.set(0), routine.set(ROUTINE['grab']),
        ], else_=[
            # loc_13FC2: tails flying (double_jump_flag 1), timer full, x_vel $100, y_vel 0, & sonic grabbed; then $E
            when(routine.eq(ROUTINE['grab']), [
                P2['s3k_char_state'].set(1), P2['s3k_char_timer'].set(FLIGHT_TIMER), P2['vx'].set(FLY_IN_VX),
                P2['vy'].set(0), P2['ground_speed'].set(0), *_grab(), routine.set(ROUTINE['carry']),
            ]),
            # a hurt or launch let go of sonic from outside the carry
            when(V.s3k_cpu_cnz_carry & ~V.obj_boss_controlled, [V.s3k_cpu_cnz_carry.set(0)]),
            # loc_13FFA: sonic on the ground hands tails back, else the jump, the glide & the carry under him
            when(routine.eq(ROUTINE['carry']), [when(V.grounded, _hand_back(), else_=[
                _jump_off(), *_tails_glide(), when(V.s3k_sidekick.eq(3), [_carry_after_move()]),
            ])]),
        ]),
    ])])


# the bossPlayerTick fragment: a carried sonic's tick under object_control (his timers, water & keys, no moves); any
# other boss hold keeps today's empty tick
def intro_hold(c):
    actor = [when(V.cnz_tails_carry.eq(1), carried_tick([], clear=False))]
    return [*actor, when(V.s3k_cpu_cnz_carry, carried_tick([]))] if characters_live(c['view']) else actor


# the objects' poses fragment: sonic hangs from tails in the zone polish catalog's carried pose
def intro_poses(c):
    poses = [when(V.cnz_tails_carry.eq(1) & V.obj_boss_controlled,
                  hold_pose('cnzCarried', 0, V.facing, V.player_x, V.player_y))]
    if characters_live(c['view']):
        poses.append(when(V.s3k_cpu_cnz_carry & V.obj_boss_controlled,
                          hold_pose('carried', 0, V.facing, V.player_x, V.player_y)))
    return poses


# a restart owns the temporary actor only; p2 and the assist retain their existing entry paths
# states: 0 absent, 1 waiting to grab, 2 carry, 3 glide alone, 4 departing in flight, 5 idle/hopping
def _actor_input(view):
    restart = V.stage_ticks.eq(0) | ~V.cnz_tails_respawns.eq(V.s3k_respawns)
    sonic = V.s3k_character.eq(MODE['sonic']) if characters_live(view) else V.s3k_act.eq(1)
    body = [when(restart, [
        when(V.cnz_tails_carry.eq(1), [V.obj_boss_controlled.set(0)]),
        [V[name].set(value) for name, value in ACTOR_STATE.items()],
        V.cnz_tails_respawns.set(V.s3k_respawns),
        when(_fresh() & V.s3k_star_post_hit.eq(0) & sonic, [
            V.cnz_tails.set(1), V.cnz_tails_x.set(START_X), V.cnz_tails_y.set(START_Y),
            V.cnz_tails_vx.set(FLY_IN_VX),
        ]),
    ])]
    return [when(V.s3k_p2_pass.eq(0), body)] if characters_live(view) else body


# the actor's clock restarts even though the port's stage_ticks includes time spent dying
# Level_frame_counter = actor age + 1 on both fresh entry and a pre-post restart
def _actor_bits(mask):
    return (V.cnz_tails_age + 1) % (mask + 1)


# run the ordinary airborne collision responses at sonic's hung position, before tails advances
# * the temporary obj_controlled exemption enables real support; clear=False keeps it until next tick's release
# radii and body anchors stay local port geometry, so the landing tick is observed rather than forced to the rom's
def _actor_collision():
    return [
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        *hang(V.cnz_tails_x, V.cnz_tails_y, V.cnz_tails_vx, V.cnz_tails_vy, 1),
        V.obj_controlled.set(0), call('s3k_path_tick'), call('s3k_body_contacts'),
        # the hung sonic is airborne: his landing on an object top (engine/objects/runtime.py _land_on) reads this, not the
        # last physics substep's value
        V.s3k_step_was_grounded.set(0), call('s3k_platform_contact'),
        when(V.grounded, [V.s3k_jumping.set(0), call('s3k_air_landing')]),
        V.obj_controlled.set(1),
        V.cnz_tails_contact.set(0),
        when(~V.vy.eq(V.cnz_tails_vy), [V.cnz_tails_contact.set(2)]),
        when(V.grounded | ~V.vx.eq(V.cnz_tails_vx), [V.cnz_tails_contact.set(1)]),
    ]


# loc_1445a/60 releases a changed collision velocity on the following tick, preserving support and tangent speed
def _actor_release():
    return [
        V.obj_boss_controlled.set(0), V.cnz_tails_carry.set(0), V.cnz_tails.set(3),
        V.s3k_jumping.set(0), when(V.cnz_tails_contact.eq(1), [V.vy.set(1)]),
    ]


# the transient actor needs only a floor sensor; sonic's collision above owns his full tile/platform response
def _actor_floor():
    return [
        V.s3k_sensor_direction.set(0), V.s3k_sensor_x.set(V.cnz_tails_x),
        V.s3k_sensor_y.set(V.cnz_tails_y - 16), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found & ~(V.cnz_tails_vy > 0), [
            V.cnz_tails_y.change(0 - V.s3k_sensor_distance), V.cnz_tails_grounded.set(1),
            V.cnz_tails_vx.set(0), V.cnz_tails_vy.set(0),
        ]),
    ]


# source glide has no flap or steering, and only a one-frame right acceleration every 32 frames
def _actor_glide():
    return [when(V.cnz_tails_grounded.eq(0), [
        when(V.cnz_tails_carry.eq(1), _actor_collision()),
        V.cnz_tails_vy.change(0 - GLIDE_FALL),
        when(_actor_bits(31).eq(0), [V.cnz_tails_vx.change(AIR_ACCEL)]),
        V.cnz_tails_x.change(V.cnz_tails_vx), V.cnz_tails_y.change(V.cnz_tails_vy),
        *_actor_floor(),
    ])]


# the captured departure loses x_vel >> 5 while rising near the apex, including the source's integer low-speed floor
def _actor_air_drag():
    return when((V.cnz_tails_vy > 0) & ~(V.cnz_tails_vy > 4), [
        V.cnz_tails_vx.change(0 - floor(V.cnz_tails_vx * 256 / 32) / 256),
    ])


# the capture's first hop tick has $680, then releasing abc cuts the rise to $400 on the next tick
# right accelerates by $18 on later airborne pulse ticks; a landing clears speed before the next hop
# detail: zones/carnival-night/docs/NOTES.md#sonic-alone-actor
def _actor_hop():
    return [
        when(V.cnz_tails_grounded.eq(1), [when(_actor_bits(15).eq(0), [
            V.cnz_tails_grounded.set(0), V.cnz_tails_vy.set(6.5), V.cnz_tails_hop_start.set(1),
            broadcast('sfx_cnz_tails_jump'),
        ])], else_=[
            when(V.cnz_tails_hop_start.eq(1), [
                V.cnz_tails_hop_start.set(0), when(V.cnz_tails_vy > 4, [V.cnz_tails_vy.set(4)]),
            ]),
            when(_actor_bits(15).eq(0), [V.cnz_tails_vx.change(AIR_ACCEL)]),
            _actor_air_drag(),
            V.cnz_tails_y.change(V.cnz_tails_vy), V.cnz_tails_x.change(V.cnz_tails_vx),
            V.cnz_tails_vy.change(-56 / 256), *_actor_floor(),
        ]),
    ]


# loc_1408a's departure uses mgz's Tails_Move_FlySwim flap formula, with the source's 16-frame pad pulse
# an already grounded actor stays on the idle/hop path instead of entering flight
def _actor_depart():
    return [when(V.cnz_tails.eq(5), _actor_hop(), else_=[
        when(_actor_bits(15).eq(0), [V.cnz_tails_vx.change(AIR_ACCEL)]),
        when(V.cnz_tails_flap > 0, [
            when(V.cnz_tails_vy > 1, [V.cnz_tails_flap.set(0)], else_=[
                V.cnz_tails_vy.change(0.125), V.cnz_tails_flap.change(1),
                when(V.cnz_tails_flap > 30, [V.cnz_tails_flap.set(0)]),
            ]),
        ], else_=[
            when(_actor_bits(15).eq(0) & ~(V.cnz_tails_vy > 1), [V.cnz_tails_flap.set(1)]),
            V.cnz_tails_vy.change(0 - GLIDE_FALL),
        ]),
        _actor_air_drag(),
        V.cnz_tails_x.change(V.cnz_tails_vx), V.cnz_tails_y.change(V.cnz_tails_vy),
    ])]


# the actor remains independent of character slots and deletes against the actual view, including its half size
def _actor_tick(c):
    view = c['view']
    outside = ((math('abs', V.cnz_tails_x - V.camera_x) > view['halfWidth'] + 24)
               | (math('abs', V.cnz_tails_y - V.camera_y) > view['height'] / 2 + 24))
    return [when(V.cnz_tails > 0, [
        when(V.cnz_tails.eq(1), [when(V.cnz_tails_age > 0, [
            V.cnz_tails.set(2), V.cnz_tails_carry.set(1), V.obj_boss_controlled.set(1),
            *clear_actions(), *grab(V.cnz_tails_x, V.cnz_tails_y, V.cnz_tails_vx, 0, 1),
        ])]),
        when(V.cnz_tails.eq(2) | V.cnz_tails.eq(3), [
            when(V.cnz_tails_carry.eq(1), [
                when(~V.obj_boss_controlled | V.hurt_active, [V.cnz_tails_carry.set(0), V.cnz_tails.set(3)], else_=[
                    when(V.cnz_tails_contact > 0, _actor_release(), else_=[
                        when(V.edge_z, [*jump_off(), V.s3k_jumping.set(1),
                                           V.cnz_tails_carry.set(0), V.cnz_tails.set(3)]),
                    ]),
                ]),
            ]),
            when(V.grounded & V.cnz_tails_carry.eq(0), [
                V.cnz_tails.set(4), V.cnz_tails_vx.set(0), V.cnz_tails_vy.set(0),
                when(V.cnz_tails_grounded.eq(1), [V.cnz_tails.set(5)]),
            ], else_=_actor_glide()),
        ]),
        when(V.cnz_tails.eq(4) | V.cnz_tails.eq(5), [
            *_actor_depart(), when(outside, [V.cnz_tails.set(0)]),
        ]),
        when((V.cnz_tails > 1) & ~V.cnz_tails.eq(5) & V.cnz_tails_grounded.eq(0) & (V.cnz_tails_age > 1), [
            when(((V.cnz_tails_age + 9) % 16).eq(0), [broadcast('sfx_flying')]),
        ]),
        V.cnz_tails_age.change(1),
    ])]


# both openings join the act and story parts; the sonic-alone actor never enters the ordinary cpu's state
intro_game = {
    'stageState': lambda c: {**ACTOR_STATE, **(STATE if characters_live(c['view']) else {})},
    # a stage start loads the act's own start, so a post touched before a pause's RESTART no longer skips the opening
    'stageStart': lambda c: [V.s3k_star_post_hit.set(0)],
    'playTail': intro_tick,
    'bossPlayerTick': intro_hold,
}
