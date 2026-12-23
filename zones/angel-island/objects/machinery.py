# zones/angel-island/objects/machinery.py
# carry sonic on the vine handles & up the hollow tree: angel island's machinery module

from engine.core.blocks import V, procedure, scalar, set_, when
from engine.objects.rows import put
from engine.player.physics import carried_tick
from zones.angel_island.objects.traversal_a import tree_fall_off, tree_ride, vine_hold, vine_release

# the carrier scalars: the vine handle row sonic hangs from & the hollow tree row he climbs (0 none)
CARRIER_SCALARS = ['aiz_vine', 'aiz_tree']


# the machinery module (the objects descriptor's `machinery` slot): carrier scalars after CARRIER_STATE & the carrier
# trio. vines move in objects_motion, s3k_machinery_controlled drops & selects, then s3k_controlled_tick runs tree_ride
# or vine_hold (kinds/traversal_a.py); a lock w/o either carrier holds him still, as default_carrier does
def create_aiz_machinery(c):
    live = c['live']
    vines = live('ride-vine-handle') or live('giant-vine-handle')
    tree = live('hollow-tree')
    declarations = [scalar(id) for id in CARRIER_SCALARS]
    # a respawn or new run frees sonic & the handle he held, and ends the forced roll (death clears spin_dash_flag)
    reset = [
        V.obj_controlled.set(0), V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        when(V.aiz_vine > 0, [put('state', 0, V.aiz_vine)]) if vines else [],
        *[set_(id, 0) for id in CARRIER_SCALARS],
        V.aiz_forced_roll.set(0) if live('auto-spin') or vines else [], V.aiz_tumble.set(0) if live('twisted-ramp') else [],
    ]
    # sub_220C2's routine >= 4 release & a hit off the tree (AIZTree_FallOff once the hurt arc zeroes ground_vel)
    select = [
        when(V.hurt_active, [
            when(V.aiz_vine > 0, vine_release()) if vines else [],
            when(V.aiz_tree > 0, tree_fall_off()) if tree else [],
        ]),
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        V.obj_controlled.set((V.aiz_vine > 0) | (V.aiz_tree > 0)),
    ]
    still = carried_tick([V.vx.set(0), V.vy.set(0)])

    def hang_or_still():
        return [when(V.aiz_vine > 0, carried_tick(vine_hold(view=c['view'])), else_=still)]

    # the tree keeps sonic's moves (Sonic_MdNormal still runs under it); the handle's object_control 3 drops them
    if tree:
        tick = [when(V.aiz_tree > 0, carried_tick(tree_ride(), clear=False), else_=hang_or_still() if vines else still)]
    else:
        tick = hang_or_still() if vines else still
    return {'declarations': declarations, 'procedures': [
        procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', select),
        procedure('s3k_controlled_tick', tick),
    ]}
