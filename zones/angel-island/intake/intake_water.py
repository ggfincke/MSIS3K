# zones/angel-island/intake/intake_water.py
# preserve angel island's source palette transitions at each integer water scanline
import functools
import struct
import zlib

import s3k_assets as lib


@functools.lru_cache
def transition_offsets(act):
    text = lib.source('sonic3k.asm').decode('latin-1')
    label = f'WaterTransition_AIZ{act}'
    body = text.split(label + ':', 1)[1].split(label + '_End', 1)[0]
    offsets = [lib.asm_number(token.strip()) for line in body.splitlines() if 'dc.w' in line for token in line.split(';', 1)[0].split('dc.w', 1)[1].split(',')]
    assert len(offsets) == {1: 16, 2: 19}[act]
    assert all(offset % 2 == 0 and 0 <= offset <= 122 for offset in offsets)
    return tuple(offsets)


# each h-int iteration replaces three entries; entries the table never touches retain the dry palette
@functools.lru_cache(maxsize=512)
def transition_palettes(act, dry, wet):
    assert len(dry) == len(wet) == 192
    current, palettes = bytearray(dry), [dry]
    for offset in transition_offsets(act):
        start = offset // 2 * 3
        current[start:start + 9] = wet[start:start + 9]
        palettes.append(bytes(current))
    return tuple(palettes)


# boundary_y is the first water scanline relative to this image's top, including negative local offsets; callers in
# intake_objects.py pass the arguments positionally, so the signature stays
def mixed_rgba(indexed, width, height, dry, wet, act, boundary_y, transparent=True):  # noqa: PLR0913
    assert len(indexed) == width * height and isinstance(boundary_y, int)
    assert not indexed or max(indexed) < 64
    palettes = transition_palettes(act, dry, wet)
    rows = []
    for y in range(height):
        phase = max(0, min(len(palettes) - 1, y - boundary_y + 1))
        rows.append(rgba_row(indexed[y * width:(y + 1) * width], palettes[phase], transparent))
    return b''.join(rows)


@functools.lru_cache
def entry_steps(act):
    steps = [255] * 64
    for step, offset in enumerate(transition_offsets(act), 1):
        for index in range(offset // 2, offset // 2 + 3):
            steps[index] = min(steps[index], step)
    assert steps[0] == 255
    return tuple(steps)


# a source colour changes to its fixed water colour once; untouched entries remain in the ordinary dry base
@functools.lru_cache(maxsize=32768)
def wet_overlay_mask(indexed, width, height, act, boundary_y):
    assert len(indexed) == width * height and isinstance(boundary_y, int)
    steps = entry_steps(act)
    return bytes(index if index and y - boundary_y + 1 >= steps[index] else 0
                 for y in range(height) for index in indexed[y * width:(y + 1) * width])


def wet_overlay_rgba(indexed, width, height, wet, act, boundary_y):
    return lib.rgba_bytes(wet_overlay_mask(indexed, width, height, act, boundary_y), wet)


@functools.lru_cache(maxsize=1024)
def palette_tables(palette, transparent=True):
    colours = palette.ljust(768, b'\0')
    start = 1 if transparent else 0
    return tuple(bytes(([0] if transparent else []) + [colours[index * 3 + channel] for index in range(start, 256)]) for channel in range(3)) + (bytes(([0] if transparent else []) + [255] * (256 - start)),)


@functools.lru_cache(maxsize=65536)
def rgba_row(indexed, palette, transparent=True):
    result = bytearray(len(indexed) * 4)
    for channel, table in enumerate(palette_tables(palette, transparent)):
        result[channel::4] = indexed.translate(table)
    return bytes(result)


def rgba_png_bytes(width, height, rgba):
    assert len(rgba) == width * height * 4

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    raw = b''.join(b'\0' + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')


# retain the shared catalog's image contract while exact scanline composites use true-colour pngs
def emit_rgba(section, name, width, height, rgba, pivot, **metadata):
    act = metadata.pop('act', 1)
    group = lib.CATALOG['act2'] if act == 2 else lib.CATALOG
    path = lib.ZONE / 'assets' / section / (name + '.png')
    payload = rgba_png_bytes(width, height, rgba)
    lib.write_atomic(path, payload)
    record = {'name': name, 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': pivot, 'sha256': lib.sha(payload), 'bytes': len(payload), 'rgbaSha256': lib.sha(rgba), **metadata}
    group[section].append(record)
    return record


def source_contract():
    return {
        'source': 'sonic3k.asm:HInt3 / HInt4 / WaterTransition_AIZ1 / WaterTransition_AIZ2 / Handle_Onscreen_Water_Height',
        'firstWaterRow': 'the first three water colours apply at boundary_y; each following row applies the next source table entry',
        'transitionOffsets': {str(act): list(transition_offsets(act)) for act in [1, 2]},
        'transitionRows': {'1': 16, '2': 19},
        'waterHeights': {'1': [0x504], '2': {'minimum': 0x528, 'maximum': 0x618, 'step': 1}},
        'quantization': 'none: integer source water height, with the source progressive palette writes',
    }
