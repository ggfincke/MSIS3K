# zones/icecap/world/opening_ramps.py
# step the two scripted snowboard drops using the prepared ramp tables

from pathlib import Path
from struct import iter_unpack

from engine.core.blocks import L, V, list_, when
from engine.core.tables import read_table

RAMP_WINDOWS = read_table('zones/icecap/assets/tables/world-opening_ramps.json', 'RAMP_WINDOWS', tuple, 2)
RAMP_DATA = Path(__file__).resolve().parents[3] / 'reference/icecap/decoded/act1/Levels/ICZ/Misc'

# the tables hold the original's centre, $13 above the floor; this rider's centre stays 11 above it
RIDER_DROP = 0x13 - 11


def _ramp_frames(index):
    packed = (RAMP_DATA / f'ICZ Snowboard Slope {index}.bin').read_bytes()
    return tuple(iter_unpack('>HhH', packed[:-2]))


def ramp_declarations():
    frames = [frame for index in range(1, 3) for frame in _ramp_frames(index)]
    return [
        list_('icz_ramp_x', [x for x, _, _ in frames]),
        list_('icz_ramp_y', [-y for _, y, _ in frames]),
        list_('icz_ramp_board_frame', [frame for _, _, frame in frames]),
    ]


def _start(index, first, lower, upper):
    return when(((V.icz_entry_ramps_done < index)) & (V.player_x > lower - 1) & (V.player_x < upper), [
        V.icz_entry_ramp.set(index), V.icz_entry_ramp_step.set(first), V.s3k_player_hold.set(1),
        V.icz_entry_ramp_vx.set(V.vx), V.icz_entry_ramp_vy.set(V.vy),
        V.icz_entry_ramp_ground_speed.set(V.ground_speed),
    ])


def start_ramp(first_ramp_length):
    return [
        _start(1, 1, *RAMP_WINDOWS[0]),
        _start(2, first_ramp_length + 1, *RAMP_WINDOWS[1]),
    ]


def ramp_lengths():
    first, second = (_ramp_frames(index) for index in range(1, 3))
    return len(first), len(second)


def ramp_tick(lengths):
    first, second = lengths
    step, ramp = V.icz_entry_ramp_step, V.icz_entry_ramp
    last = when(ramp.eq(1) & step.eq(first) | ramp.eq(2) & step.eq(first + second), [
        V.icz_entry_ramps_done.set(ramp), ramp.set(0), V.s3k_player_hold.set(0),
        V.s3k_collision_plane.set(1),
        V.ground_speed.set(V.icz_entry_ramp_ground_speed), V.vx.set(V.icz_entry_ramp_vx), V.vy.set(V.icz_entry_ramp_vy),
    ])
    return [
        V.player_x.set(L.icz_ramp_x[step]), V.player_y.set(L.icz_ramp_y[step] - RIDER_DROP),
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        V.grounded.set(1),
        V.icz_entry_board_frame.set(L.icz_ramp_board_frame[step]),
        last, step.change(1),
    ]
