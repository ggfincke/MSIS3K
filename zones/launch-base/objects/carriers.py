# zones/launch-base/objects/carriers.py
# select the movement owner for the current rider in either player pass

from engine.core.blocks import V, call, procedure, when
from engine.player.physics import carried_tick
from zones.launch_base.objects import elevators, grapples, transport


def _has_carrier():
    return transport.riding() | (V[elevators.OWNER] > 0) | (grapples.HELD_ROW > 0)


def machinery(c):
    reset = [
        *transport.reset_rider(), *elevators.carrier_reset(), *grapples.reset_rider(),
        V.obj_controlled.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
    ]
    select = [
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel_fan.set(0),
        elevators.carrier_select(c), *grapples.select_rider(c), V.obj_controlled.set(_has_carrier()),
    ]
    # story locks can request a controlled tick without any of the three objects holding the player
    idle = carried_tick([V.vx.set(0), V.vy.set(0)])
    grapple = when(grapples.HELD_ROW > 0, [call('lbz_ride_grapple')], else_=idle)
    lift = when(V[elevators.OWNER] > 0, [call('lbz_ride_elevator')], else_=[grapple])
    return {'declarations': [], 'procedures': [
        procedure('s3k_machinery_reset', reset),
        procedure('s3k_machinery_controlled', select),
        procedure('s3k_controlled_tick', [
            when(transport.riding(), [call('lbz_ride_tunnel')], else_=[lift]),
            # the lowering grapple can carry either rider past a switch's reach before release
            call('s3k_path_tick'),
        ]),
        procedure('lbz_ride_tunnel', transport.tunnel_tick(), label='ride the tunnel'),
        procedure('lbz_ride_elevator', elevators.carrier_tick(c), label='ride the elevator'),
        procedure('lbz_ride_grapple', grapples.controlled_tick(c), label='hang from the grapple'),
    ]}


def sidekick_move(_c, ordinary):
    # the engine has already swapped in tails here. validate his hold before spending his movement tick
    # * a free tails skips the selection, so his tunnel record is taken here or a finished ride would never clear it
    return [
        V.obj_tunnel_previous.set(V.obj_tunnel),
        when(_has_carrier(), [call('s3k_machinery_controlled')]),
        when(_has_carrier(), [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'),
        ], else_=ordinary),
        when((grapples.HELD_ROW > 0) | V.obj_player_pose.eq('hang'), [call('s3k_player_pose_update')]),
    ]
