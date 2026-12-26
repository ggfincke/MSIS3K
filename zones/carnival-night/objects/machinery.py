# zones/carnival-night/objects/machinery.py
# carry sonic in the cylinders, cannon, spiral tubes, wire cages, barber poles & vacuum tubes: the machinery module

from engine.core.blocks import V, call, procedure, scalar, when
from engine.player.characters import characters_live
from engine.objects.rows import any_
from engine.player.physics import carried_tick
from zones.carnival_night.objects.carriers import (CARRIER_SCALARS, CYLINDER_CUE, CYLINDER_CUE_SEEN, cage_ride, cannon_ride,
                                                 cylinder_ride, pole_ride, tube_ride)
from zones.carnival_night.objects.bouncers import tube_carrier


# the objects descriptor's `machinery` slot: carrier scalars after engine/objects/kinds.py CARRIER_STATE & the carrier
# trio; s3k_machinery_controlled drops a hurt sonic's carriers, counts the cannon's last 8 ticks & selects his ride
# detail: zones/carnival-night/docs/NOTES.md#create_cnz_machinery
def create_cnz_machinery(c):
    chars = characters_live(c['view'])
    vacuum = tube_carrier(c)
    declarations = [*(scalar(id) for id in CARRIER_SCALARS), scalar(CYLINDER_CUE_SEEN)]
    reset = [
        V.obj_controlled.set(0), V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        V.s3k_player_hold.set(0), *(V[id].set(0) for id in CARRIER_SCALARS), V.s3k_player_priority.set(0), *vacuum['reset'],
    ]
    # a hit (routine >= 4) lets go of every carrier, airborne
    hurt = [
        when((V.cnz_cage > 0) | (V.cnz_pole > 0), [V.s3k_player_priority.set(0)]),
        V.cnz_cylinder.set(0), V.cnz_tube.set(0), V.cnz_cage.set(0), V.cnz_cage_slow.set(0), V.cnz_pole.set(0),
        when(V.cnz_cannon_phase < 3, [V.cnz_cannon.set(0), V.cnz_cannon_phase.set(0)]),
        *vacuum['drop'],
    ]
    # loc_31B06: 8 ticks after the launch the cannon lets him be caught again (priority $100)
    select = [
        V.s3k_player_hold.set(0),
        when(V.hurt_active, hurt),
        when(V.cnz_cannon_phase.eq(3), [
            V.cnz_cannon_wait.change(-1), when(V.cnz_cannon_wait < 1, [V.cnz_cannon.set(0), V.cnz_cannon_phase.set(0)]),
        ]),
        # the barrel cue counts down while player 1 rides & ends w/ his ride
        when(~V.s3k_p2_pass, [
            when(V.cnz_cylinder.eq(0), [V[CYLINDER_CUE].set(0)],
                 else_=[when(V[CYLINDER_CUE] > 0, [V[CYLINDER_CUE].change(-1)])]),
        ]) if chars else when(V.cnz_cylinder.eq(0), [V[CYLINDER_CUE].set(0)],
                              else_=[when(V[CYLINDER_CUE] > 0, [V[CYLINDER_CUE].change(-1)])]),
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        V.obj_controlled.set((V.cnz_cylinder > 0) | ((V.cnz_cannon > 0) & (V.cnz_cannon_phase < 3)) | (V.cnz_tube > 0)
                             | (V.cnz_cage > 0) | (V.cnz_pole > 0) | vacuum['held']),
    ]
    still = carried_tick([V.vx.set(0), V.vy.set(0)])
    tick = [
        when(V.cnz_pole > 0, carried_tick(pole_ride(), clear=False), else_=[
            when((V.cnz_cage > 0) & V.cnz_cage_slow.eq(0), carried_tick(cage_ride(chars=chars), clear=False), else_=[
                when(V.cnz_cage > 0, carried_tick(cage_ride(chars=chars)), else_=[
                    when(V.cnz_cylinder > 0, carried_tick(cylinder_ride(chars=chars)), else_=[
                        when(V.cnz_tube > 0, carried_tick(tube_ride()), else_=[
                            when(V.cnz_cannon > 0, carried_tick(cannon_ride(chars=chars)), else_=[
                                when(V.cnz_vacuum > 0, carried_tick([vacuum['tick']]), else_=still),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        # cylinders and tubes can cross a path switch before the rider gets control back
        call('s3k_path_tick'),
    ]
    return {'declarations': declarations, 'procedures': [
        procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', select),
        procedure('s3k_controlled_tick', tick),
    ]}


# sidekick movement inside the player-2 swap: keep cannon cooldowns ticking and run active rides instead of dropping them
def sidekick_move(_c, ordinary):
    carrying = any_(
        V.cnz_cylinder > 0, (V.cnz_cannon > 0) & (V.cnz_cannon_phase < 3), V.cnz_tube > 0,
        V.cnz_cage > 0, V.cnz_pole > 0, V.cnz_vacuum > 0,
    )
    active = carrying | (V.cnz_cannon > 0)
    posed = carrying | ~V.obj_player_pose.eq('')
    return [
        V.cnz_fan_family_previous.set(V.cnz_fan_family), V.cnz_fan_family.set(0), V.cnz_fan.set(0),
        when(active, [call('s3k_machinery_controlled')]),
        when(carrying, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'),
            call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=ordinary),
        when(posed, [call('s3k_player_pose_update')]),
    ]
