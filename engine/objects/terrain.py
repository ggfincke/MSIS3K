# engine/objects/terrain.py
# let objects feel for floors, walls & ceilings on the primary path

from scratch_agent.procedures import define, number_param
from engine.core.blocks import HISTORICAL, V, call, floor, when

# the solidity bit an object's probe reads: $C for floors (ObjCheckFloorDist), $D for walls & ceilings
FLOOR = 1
SIDE = 2


# the player's path rides in the call as an argument, so it is put back w/o a stage variable to hold it
# * the source fixes only the solidity; its height profile follows the last path a player took (Collision_addr)
def _on_primary_path(path, blocks):
    return [V.s3k_collision_plane.set(0), *blocks, V.s3k_collision_plane.set(path)]


# * the lookup's own 0 or 1 stands when the bit is there, so a trace reads the same as w/o the helper
def _tile_point(path, solidity):
    return [
        *_on_primary_path(path, [call('s3k_tile_point')]),
        when((floor(V.s3k_probe_solidity / solidity) % 2).eq(0), [V.s3k_probe_solid.set(0)]),
    ]


_SENSOR = define(
    's3k_object_sensor', ['feel for terrain as an object, then return to path', number_param('path', key='p')],
    lambda path: _on_primary_path(path, [call('s3k_sensor')]), builder=HISTORICAL,
    comment='Objects always read the main path, even while the player is on the other one.')
_TILE_POINT = define(
    's3k_object_tile_point', ['read a point as an object, then return to path', number_param('path', key='p'),
                              'solid to', number_param('solidity', key='s')],
    _tile_point, builder=HISTORICAL,
    comment='Objects always read the main path. Solid to 1 asks for a floor, 2 for a wall or ceiling.')
OBJECT_TERRAIN = [_SENSOR, _TILE_POINT]


# s3k_sensor for an object; the caller sets the ray & its mask first
def object_sensor():
    return _SENSOR.call(V.s3k_collision_plane)


# s3k_tile_point for an object; the caller sets the point first, & s3k_probe_solid then answers for that solidity alone
def object_tile_point(solidity):
    return _TILE_POINT.call(V.s3k_collision_plane, solidity)
