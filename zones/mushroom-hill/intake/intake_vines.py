# zones/mushroom-hill/intake/intake_vines.py
# split the mushroom hill mechanisms into independently moving pieces

import re
import struct

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_vines.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
RIDE_MAP = lib.read_original(MODULE, 'RIDE_MAP', str)
SINE = lib.read_original(MODULE, 'SINE', str)
ARCTAN = lib.read_original(MODULE, 'ARCTAN', str)
SONIC = lib.read_original(MODULE, 'SONIC', str)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)
ART = f'{LEVEL}/Nemesis Art/Misc Art.nem'
POLISH = {}


def _motion(pals):
    source = lib.source('sonic3k.asm').decode()

    def values(label, count):
        data = []
        for line in source.split('\n' + label + ':', 1)[1].splitlines()[1:]:
            match = re.match(r'\s*dc\.[bl]\s+([^;]+)', line)
            if not match:
                break
            data.extend(lib.asm_number(token) for token in match[1].split(','))
        if len(data) != count:
            raise ValueError(f'{label} has {len(data)} values, expected {count}')
        return data

    # byte_22AE9 starts one byte into the interleaved grip offsets
    spin = values('byte_22AD8', 17)
    grip = spin[16:] + values('byte_22AE9', 15)
    pole = values('RawAni_3F146', 16)
    pole[0] = 0x62
    _poses(pals, pole, values('RawAni_3F01A', 32), spin[:16:2])
    return {
        'sine': list(struct.unpack('>320h', lib.source(SINE))),
        'arctan': list(lib.source(ARCTAN)[:257]),
        'pawl': values('byte_3E462', 16),
        'bend': [(word >> 16) - 65536 for word in values('dword_3E8D2', 9)],
        'span': values('byte_3E8F6', 9),
        'bar_y': values('byte_3F03A', 16), 'bar_x': values('byte_3F156', 16),
        'grip_x': grip[::2], 'grip_y': grip[1::2],
        'lean': [frame - 0x90 for frame in values('byte_22A4C', 16)],
    }


def _poses(pals, pole, bar, swing):
    player = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
    path = f'{SONIC}/Art/Sonic.unc'
    mapping, plc = f'{SONIC}/Map - Sonic.asm', f'{SONIC}/DPLC - Sonic.asm'
    art, loads = lib.source(path), lib.dplc_frames(plc)
    # only read the needed pieces, as later super frames contain assembler expressions
    source = lib.source(mapping).decode()
    refs = re.findall(r'dc\.w\s+(\w+)-Map_Sonic_', source)
    parts = re.split(r'(?m)^(\w+):', source)
    labels = dict(zip(parts[1::2], parts[2::2], strict=True))
    POLISH.update(sonic=[], animations={}, sources=[])
    player.pose_sheet(POLISH, lib.ZONE / 'assets/polish', 'sonic', 'rampTumble', 'sonic-ramp', (32, 43), 12)
    emitted = {}

    def costume(frame, left, upside_down):
        key = frame, left, upside_down
        if key in emitted:
            return emitted[key]
        stream, _ = lib.mapping_stream(labels[refs[frame]])
        data = [value for kind, value in stream[1:] if kind == 'b']
        if not data or len(data) != 6 * lib.asm_number(stream[0][1]):
            raise ValueError(f'Incomplete Sonic pose {frame}')
        pieces = [data[i:i + 6] for i in range(0, len(data), 6)]
        w, h, pixels, point = lib.render_mapping(lib.dplc_art(art, loads[frame]), pieces)
        image = lib.rgba_bytes(lib.flip(pixels, w, h, left, upside_down), pals[0])
        # object_pose_branch stamps from the foot, 11 stage pixels below the player centre
        pivot = {'x': w - point['x'] if left else point['x'],
                 'y': (h - point['y'] if upside_down else point['y']) + 11 / 1.0625}
        name = f'mhz-vine-sonic-{frame}-{int(left)}-{int(upside_down)}'
        emitted[key] = player.emit(POLISH, lib.ZONE / 'assets/polish', 'sonic', name, w, h, image, pivot,
                                   sourceArt=path, sourceMapping=mapping, sourceDplc=plc, sourceFrame=frame,
                                   flipX=left, flipY=upside_down, owner='mushroom-hill-vines')
        return name

    # the half twist uses seven angles in either orientation, followed by the pole, bar and swing timelines
    twist = list(range(0x31, 0x38))
    for role, frames in [('hang', [0x90, 0x91, 0x92, 0x94, 0x95]), ('fan', range(0xC8, 0xD0)),
                         ('twirl', twist * 2 + pole + bar + swing)]:
        animation = {'ticksPerFrame': {'hang': 6, 'fan': 8}.get(role, 1), 'owner': 'mushroom-hill-vines'}
        for side in ('right', 'left'):
            animation[side] = [costume(frame, side == 'left', role == 'twirl' and 7 <= i < 14) for i, frame in enumerate(frames)]
        POLISH['animations'][role] = animation


def prepare(pals):
    art = lib.decompress(ART)

    def emit(kind, mapping, routine, offset, line, frames, **metadata):
        path = RIDE_MAP if mapping is None else f'{LEVEL}/Misc Object Data/Map - {mapping}.asm'
        pieces, _ = lib.mapping_frames(path)
        for frame, original in enumerate(frames):
            lib.emit_object('mhz-' + kind, frame, art[offset * 32:], pieces[original], pals, line, ('dry',),
                            sourceArt=ART, sourceMapping=path, artTileOffset=offset, sourceFrame=original,
                            sourceRoutine='sonic3k.asm:Obj_MHZ' + routine, **metadata)

    emit('pulley', 'Pulley Lift', 'PulleyLift', 0xDD, 0, [4])
    emit('pulley-chain', 'Pulley Lift', 'PulleyLift', 0xDD, 0, [0, 1, 5, 6])
    emit('pulley-grip', 'Pulley Lift', 'PulleyLift', 0xDD, 0, [3, 2, 7])
    emit('curl-link', 'Curled Vine', 'CurledVine', 0xC, 2, [0])
    emit('sticky-link', 'Sticky Vine', 'StickyVine', 0xC3, 2, [0])
    emit('horizontal-bar', 'Swing Bar Horizontal', 'SwingBarHorizontal', 0xAC, 0, [0], vineMotion=_motion(pals))
    emit('vertical-bar', 'Swing Bar Vertical', 'SwingBarVertical', 0xAC, 0, [0])
    emit('swing-vine', None, 'SwingVine', 0x10E, 0, [0x23])
    emit('swing-arm', None, 'SwingVine', 0x10E, 0, range(32))
    emit('swing-grip', None, 'SwingVine', 0x10E, 0, [0x22])
