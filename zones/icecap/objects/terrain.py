# zones/icecap/objects/terrain.py
# read terrain for icecap's objects on the primary path

from engine.core.blocks import V, call, procedure, scalar


# the source fixes the solidity bit for objects ($C for floors, $D for ceilings & walls), whatever path the player took
# * the height profile is plane 0's too, as Ribot's is, where the source follows the last path taken (Collision_addr)
def on_primary_path(blocks):
    return [
        V.icz_saved_plane.set(V.s3k_collision_plane), V.s3k_collision_plane.set(0), *blocks,
        V.s3k_collision_plane.set(V.icz_saved_plane),
    ]


# s3k_sensor for an object; the caller sets the ray first
def object_sensor():
    return call('icz_object_sensor')


family = {
    'declarationsAfterSprings': lambda c: [scalar('icz_saved_plane')],
    'proceduresAfterEffects': lambda c: [
        procedure('icz_object_sensor', on_primary_path([call('s3k_sensor')]), label='check terrain on the primary path',
                  comment='Objects always read the primary path, even while the player is on the other one. The player\'s '
                          'path is put back afterwards.'),
    ],
}
