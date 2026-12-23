# engine/player/tiles.py
# decode s3 & s&k collision and answer the tile point & sensor queries every caller shares

import struct
from pathlib import Path

from engine.core.acts import act_dir, for_act
from engine.core.blocks import L, V, abs_, call, floor, procedure, repeat, when
from engine.core.js_compat import js_loads


def _between(n, lo, hi):
    return ~(n < lo) & ~(n > hi)


def _wrap(n):
    return (n + 180) % 360 - 180


# the decoded directories are relative to the repo root
ROOT = Path(__file__).resolve().parents[2]
# each collision format's index bytes & its height, rotated & angle tables: s3 data is two 768-word planes against
# s3's tables, the s&k format (LoadSolids_SK_Interleaved_Format) a byte per plane interleaved per block against s&k's
FORMATS = [
    {'indexBytes': 3072, 'tables': ['Height Maps S3.bin', 'Height Maps Rotated S3.bin', 'Angles S3.bin'],
     'tableBytes': [8192, 8192, 512]},
    {'indexBytes': 1536, 'tables': ['Height Maps.bin', 'Height Maps Rotated.bin', 'angles.bin'],
     'tableBytes': [4096, 4096, 256]},
]


# big-endian 16-bit words, as Buffer.readUInt16BE reads them
def _words(data):
    return list(struct.unpack(f'>{len(data) // 2}H', data[:len(data) // 2 * 2]))


# a signed byte table, as the js maps n > 127 to n - 256
def _signed(data):
    return [n - 256 if n > 127 else n for n in data]


# act's collision data from the zone's decoded root (engine/core/acts.py act_dir): the shared height, rotated & angle tables
# sit under act 1's directory; code names the zone in errors. indices come out plane-major (plane * 768 + block) in
# either format, so block b's shape on plane p is the s&k file's byte 2*b+p
def read_collision_data(*, decoded, code, act):
    def source(dir, name):
        return (ROOT / dir / name).read_bytes()

    shared_dir, act_path = act_dir(decoded, 1), act_dir(decoded, act)
    layout = js_loads(source(act_path, 'layout.json').decode('utf-8'))['foreground']
    chunks = source(act_path, 'chunks/combined.bin')
    indices = source(act_path, js_loads(source(act_path, 'level.json').decode('utf-8'))['collision']['source'])
    format = next((f for f in FORMATS if f['indexBytes'] == len(indices)), None)
    if format is None:
        raise ValueError(f'Unexpected original {code} collision index size {len(indices)}')
    heights, rotated, angles = (source(shared_dir, 'Levels/Misc/' + name) for name in format['tables'])
    if any(len(table) != size for table, size in zip((heights, rotated, angles), format['tableBytes'])):
        raise ValueError(f'Unexpected original {code} collision table dimensions')
    if format['indexBytes'] == 3072:
        shapes = _words(indices)
    else:
        shapes = [indices[2 * (i % 768) + i // 768] for i in range(1536)]
    data = {
        'width': layout['widthChunks'] * 128,
        'height': layout['heightChunks'] * 128,
        'widthChunks': layout['widthChunks'],
        'layout': [chunk for row in layout['rows'] for chunk in row],
        'tiles': _words(chunks),
        'indices': shapes,
        'heights': _signed(heights),
        'rotated': _signed(rotated),
        'angles': list(angles),
    }
    # a tile word's low 10 bits name a block, which must sit in the 768 a plane holds, & a shape must be a table row
    if any((word & 1023) >= 768 for word in data['tiles']) or any(index >= len(heights) / 16 for index in data['indices']):
        raise ValueError(f'{code} act {act} collision reference exceeds its original source table')
    return data


# the cell s3k_tile_point just read has a solid shape: only then does it write the scalars that depend on the point
# within the cell (the flips, the local x & y, the profiles, the angle & solid)
def _solid_shape():
    return (V.s3k_probe_solidity > 0) & (V.s3k_tile_shape > 0)


# a ray's probe at s3k_probe_x/y that skips the lookup while it stays in the last s3k_tile_point call's non-solid cell;
# empty names the caller's 0/1 flag (0 before its first probe; nothing else may probe between two of its calls)
# * the flag test holds the cell test, since vanilla scratch-vm would evaluate both sides of an and
def ray_probe(empty):
    flag = V[empty]
    same_cell = floor(V.s3k_probe_x / 16).eq(V.s3k_tile_x) & floor((0 - V.s3k_probe_y) / 16).eq(V.s3k_tile_y)

    def lookup():
        return [call('s3k_tile_point'), flag.set(1), when(_solid_shape(), [flag.set(0)])]

    return when(flag.eq(1), [when(same_cell, [V.s3k_tile_queries.change(1)], else_=lookup())], else_=lookup())


# callers set s3k_probe_x/y (a point) or s3k_sensor_* (a ray) & read results from the same scratch; each held act owns
# its layout, chunk & index lists (s3k_act picks); wrap reads tile rows modulo s3k_wrap_px/16 (1e9/16 for a flat act)
# * collision is {'act1': ..., 'act2': ...}, either one missing in a single-act build
def create_tiles(acts, collision, *, wrap=False):
    act1, act2, wraps = collision.get('act1'), collision.get('act2'), wrap
    scratch = {
        's3k_probe_x': 0, 's3k_probe_y': 0, 's3k_probe_solid': 0, 's3k_probe_solidity': 0, 's3k_probe_angle': 0,
        's3k_probe_flat': 0, 's3k_probe_height': 0, 's3k_probe_rotated': 0, 's3k_tile_x': 0, 's3k_tile_y': 0,
        's3k_tile_local_x': 0, 's3k_tile_local_y': 0, 's3k_tile_word': 0, 's3k_tile_shape': 0, 's3k_tile_flip_x': 0,
        's3k_tile_flip_y': 0, 's3k_tile_chunk': 0, 's3k_sensor_x': 0, 's3k_sensor_y': 0, 's3k_sensor_direction': 0,
        's3k_sensor_mask': 1, 's3k_sensor_found': 0, 's3k_sensor_distance': 999, 's3k_sensor_angle': 0,
        's3k_sensor_min': -8, 's3k_sensor_max': 12, 's3k_sensor_dx': 0, 's3k_sensor_dy': -1, 's3k_sensor_offset': -16,
        's3k_sensor_boundary': 0, 's3k_sensor_candidate': 0, 's3k_sensor_candidate_angle': 0, 's3k_sensor_check_x': 0,
        's3k_sensor_check_y': 0, 's3k_sensor_allowed': 0, 's3k_sensor_origin_inside': 0, 's3k_tile_queries': 0,
        **({'s3k_tile_row': 0} if wraps else {}),
    }
    declarations = [{'id': id, 'kind': 'variable', 'name': id, 'initialValue': initial_value}
                    for id, initial_value in scratch.items()]
    # the height, rotated & angle tables are the same for both acts
    shared = act2 if act1 is None else act1
    lists = {
        **({'act1_layout': act1['layout'], 'act1_chunk_tiles': act1['tiles'],
            'act1_collision_indices': act1['indices']} if act1 is not None else {}),
        **({'act2_layout': act2['layout'], 'act2_chunk_tiles': act2['tiles'],
            'act2_collision_indices': act2['indices']} if act2 is not None else {}),
        's3k_heights': shared['heights'], 's3k_rotated_heights': shared['rotated'], 's3k_angles': shared['angles'],
    }
    declarations += [{'id': id, 'kind': 'list', 'name': id, 'initialItems': items} for id, items in lists.items()]

    # the map row a lookup reads: the wrapped row, else the world row
    # * s3k_tile_y stays the world row, since s3k_sensor's boundaries need it
    def row():
        return V.s3k_tile_row if wraps else V.s3k_tile_y

    # the chunk, tile word & collision shape of the current cell come from the live act's lists
    def reads(prefix):
        return [
            V.s3k_tile_chunk.set(L[prefix + 'layout'][floor(row() / 8) * V.s3k_width_chunks + floor(V.s3k_tile_x / 8) + 1]),
            V.s3k_tile_word.set(L[prefix + 'chunk_tiles'][V.s3k_tile_chunk * 64 + (row() % 8 * 8 + V.s3k_tile_x % 8) + 1]),
            V.s3k_tile_shape.set(L[prefix + 'collision_indices'][V.s3k_tile_word % 1024 + V.s3k_collision_plane * 768 + 1]),
        ]

    # one cell lookup returns signed vertical and rotated profiles after both authored flips
    in_bounds = (_between(V.s3k_tile_x, 0, V.s3k_width_px / 16 - 1)
                 & _between(row(), 0, V.s3k_height_px / 16 - 1))
    tile_point = procedure('s3k_tile_point', [
        V.s3k_tile_queries.change(1), V.s3k_probe_solid.set(0), V.s3k_probe_solidity.set(0), V.s3k_probe_height.set(0),
        V.s3k_probe_rotated.set(0), V.s3k_probe_angle.set(0), V.s3k_probe_flat.set(1),
        V.s3k_tile_x.set(floor(V.s3k_probe_x / 16)), V.s3k_tile_y.set(floor((0 - V.s3k_probe_y) / 16)),
        V.s3k_tile_row.set(V.s3k_tile_y % (V.s3k_wrap_px / 16)) if wraps else [],
        when(in_bounds, [
            for_act(acts, 1, reads('act1_'), reads('act2_')),
            V.s3k_probe_solidity.set(floor(V.s3k_tile_word / 4096) % 4),
            when(V.s3k_collision_plane.eq(1), [V.s3k_probe_solidity.set(floor(V.s3k_tile_word / 16384) % 4)]),
            when(_solid_shape(), [
                V.s3k_tile_flip_x.set(floor(V.s3k_tile_word / 1024) % 2),
                V.s3k_tile_flip_y.set(floor(V.s3k_tile_word / 2048) % 2),
                V.s3k_tile_local_x.set(floor(V.s3k_probe_x) % 16),
                V.s3k_tile_local_y.set(floor(0 - V.s3k_probe_y) % 16),
                when(V.s3k_tile_flip_x, [V.s3k_tile_local_x.set(15 - V.s3k_tile_local_x)]),
                when(V.s3k_tile_flip_y, [V.s3k_tile_local_y.set(15 - V.s3k_tile_local_y)]),
                V.s3k_probe_height.set(L.s3k_heights[V.s3k_tile_shape * 16 + V.s3k_tile_local_x + 1]),
                V.s3k_probe_rotated.set(L.s3k_rotated_heights[V.s3k_tile_shape * 16 + V.s3k_tile_local_y + 1]),
                when(((V.s3k_probe_height > 0) & ~(V.s3k_tile_local_y < 16 - V.s3k_probe_height))
                     | ((V.s3k_probe_height < 0) & (V.s3k_tile_local_y < 0 - V.s3k_probe_height)),
                     [V.s3k_probe_solid.set(1)]),
                when(V.s3k_tile_flip_y, [V.s3k_probe_height.set(0 - V.s3k_probe_height)]),
                when(V.s3k_tile_flip_x, [V.s3k_probe_rotated.set(0 - V.s3k_probe_rotated)]),
                V.s3k_probe_angle.set(L.s3k_angles[V.s3k_tile_shape + 1]),
                V.s3k_probe_flat.set(V.s3k_probe_angle.eq(255)),
                when(V.s3k_tile_flip_x, [V.s3k_probe_angle.set(0 - V.s3k_probe_angle)]),
                when(V.s3k_tile_flip_y, [V.s3k_probe_angle.set(128 - V.s3k_probe_angle)]),
                V.s3k_probe_angle.set(_wrap(V.s3k_probe_angle * (-360 / 256))),
            ]),
        ]),
    ])

    # a vertical ray (up or down) meets a cell's height profile, a horizontal one (right or left) its rotated profile
    vertical_hit = when((V.s3k_sensor_direction % 2).eq(0) & ~V.s3k_probe_height.eq(0), [
        when(V.s3k_sensor_direction.eq(0), [
            V.s3k_sensor_boundary.set(V.s3k_tile_y * -16),
            when(V.s3k_probe_height > 0, [V.s3k_sensor_boundary.change(V.s3k_probe_height - 16)]),
            V.s3k_sensor_candidate.set(V.s3k_sensor_y - V.s3k_sensor_boundary),
        ], else_=[
            V.s3k_sensor_boundary.set((V.s3k_tile_y + 1) * -16),
            when(V.s3k_probe_height < 0, [V.s3k_sensor_boundary.set(V.s3k_tile_y * -16 + V.s3k_probe_height)]),
            V.s3k_sensor_candidate.set(V.s3k_sensor_boundary - V.s3k_sensor_y),
        ]),
    ])
    horizontal_hit = when((V.s3k_sensor_direction % 2).eq(1) & ~V.s3k_probe_rotated.eq(0), [
        when(V.s3k_sensor_direction.eq(1), [
            V.s3k_sensor_boundary.set(V.s3k_tile_x * 16),
            when(V.s3k_probe_rotated > 0, [V.s3k_sensor_boundary.change(16 - V.s3k_probe_rotated)]),
            V.s3k_sensor_candidate.set(V.s3k_sensor_boundary - V.s3k_sensor_x),
        ], else_=[
            V.s3k_sensor_boundary.set((V.s3k_tile_x + 1) * 16),
            when(V.s3k_probe_rotated < 0, [V.s3k_sensor_boundary.set(V.s3k_tile_x * 16 - V.s3k_probe_rotated)]),
            V.s3k_sensor_candidate.set(V.s3k_sensor_x - V.s3k_sensor_boundary),
        ]),
    ])
    # a flat cell, or one whose angle is more than 80 degrees off the ray's surface, reads as the ray's own surface
    off_surface = V.s3k_probe_flat | (abs_(_wrap(V.s3k_sensor_candidate_angle - V.s3k_sensor_direction * 90)) > 80)
    # whether the probe's cell is solid under the queried mask
    masked_solid = V.s3k_probe_solid & (floor(V.s3k_probe_solidity / V.s3k_sensor_mask) % 2)

    # ordinary rays use three cells; a plane swap or a buried ray origin widens to one deeper cell to recover overlap
    # the origin flag records whether the offset-0 cell is solid under the queried mask so callers can re-run deep
    sensor = procedure('s3k_sensor', [
        V.s3k_sensor_found.set(0), V.s3k_sensor_origin_inside.set(0), V.s3k_sensor_distance.set(999),
        V.s3k_sensor_dx.set(0), V.s3k_sensor_dy.set(-1),
        when(V.s3k_sensor_direction.eq(1), [V.s3k_sensor_dx.set(1), V.s3k_sensor_dy.set(0)]),
        when(V.s3k_sensor_direction.eq(2), [V.s3k_sensor_dy.set(1)]),
        when(V.s3k_sensor_direction.eq(3), [V.s3k_sensor_dx.set(-1), V.s3k_sensor_dy.set(0)]),
        V.s3k_sensor_offset.set(floor(V.s3k_sensor_min / 16) * 16),
        repeat(floor(V.s3k_sensor_max / 16) - floor(V.s3k_sensor_min / 16) + 2, [
            V.s3k_probe_x.set(V.s3k_sensor_x + V.s3k_sensor_dx * V.s3k_sensor_offset),
            V.s3k_probe_y.set(V.s3k_sensor_y + V.s3k_sensor_dy * V.s3k_sensor_offset),
            call('s3k_tile_point'),
            V.s3k_sensor_allowed.set(floor(V.s3k_probe_solidity / V.s3k_sensor_mask) % 2),
            when(V.s3k_sensor_offset.eq(0), [V.s3k_sensor_origin_inside.set(V.s3k_probe_solid & V.s3k_sensor_allowed)]),
            when(V.s3k_sensor_allowed, [
                V.s3k_sensor_candidate.set(999), V.s3k_sensor_candidate_angle.set(V.s3k_probe_angle),
                vertical_hit,
                horizontal_hit,
                when(off_surface, [V.s3k_sensor_candidate_angle.set(_wrap(V.s3k_sensor_direction * 90))]),
                when(_between(V.s3k_sensor_candidate, V.s3k_sensor_min, V.s3k_sensor_max)
                     & (V.s3k_sensor_candidate < V.s3k_sensor_distance), [
                    V.s3k_sensor_check_x.set(V.s3k_sensor_x + V.s3k_sensor_dx * V.s3k_sensor_candidate),
                    V.s3k_sensor_check_y.set(V.s3k_sensor_y + V.s3k_sensor_dy * V.s3k_sensor_candidate),
                    V.s3k_probe_x.set(V.s3k_sensor_check_x - V.s3k_sensor_dx * 0.25),
                    V.s3k_probe_y.set(V.s3k_sensor_check_y - V.s3k_sensor_dy * 0.25),
                    call('s3k_tile_point'),
                    # a side-only neighbor cannot hide a floor, and a top-only neighbor cannot hide a wall
                    when(~masked_solid, [
                        V.s3k_sensor_found.set(1), V.s3k_sensor_distance.set(V.s3k_sensor_candidate),
                        V.s3k_sensor_angle.set(V.s3k_sensor_candidate_angle),
                    ]),
                ]),
            ]),
            V.s3k_sensor_offset.change(16),
        ]),
    ])
    return {'declarations': declarations, 'procedures': [tile_point, sensor]}
