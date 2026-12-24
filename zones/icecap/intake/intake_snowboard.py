# zones/icecap/intake/intake_snowboard.py
# fit the advance rider and loose board to icecap's original animation roles

from math import ceil, cos, floor, radians, sin
from typing import NamedTuple

import s3k_assets as lib

PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
SHEETS = lib.read_original('zones/icecap/intake/intake_snowboard.py', 'SHEETS', dict)
LOOSE_BOARD = lib.read_original('zones/icecap/intake/intake_snowboard.py', 'LOOSE_BOARD', tuple)
SHEET_BACKGROUND_RGB = lib.read_original('zones/icecap/intake/intake_snowboard.py', 'SHEET_BACKGROUND_RGB', tuple)
SHEET_BACKGROUNDS = {bytes(rgb) for rgb in SHEET_BACKGROUND_RGB}
BOARD_PIVOTS = lib.read_original('zones/icecap/intake/intake_snowboard.py', 'BOARD_PIVOTS', tuple)


class Pose(NamedTuple):
    rect: tuple[int, int, int, int]
    mirror: bool
    degrees: int
    pivot: tuple[int, int]


# native slots 1-5 are the ramps, 6-8 the air cycle and 9-12 the ground grades
RIDER_POSES = lib.read_original('zones/icecap/intake/intake_snowboard.py', 'RIDER_POSES', tuple)
RIDERS = (
    Pose(*RIDER_POSES[0]), Pose(*RIDER_POSES[1]), Pose(*RIDER_POSES[2]), Pose(*RIDER_POSES[3]),
    Pose(*RIDER_POSES[4]), Pose(*RIDER_POSES[5]), Pose(*RIDER_POSES[6]), Pose(*RIDER_POSES[7]),
    Pose(*RIDER_POSES[8]), Pose(*RIDER_POSES[9]), Pose(*RIDER_POSES[10]), Pose(*RIDER_POSES[11]),
)


def _sheet(game):
    path = lib.PLAYER_REF / f'polish/advance{game}.png'
    if lib.sha(path.read_bytes()) != SHEETS[game]:
        raise ValueError(f'Unexpected Sonic Advance {game} sheet: {path}')
    return PLAYER.read_png(path)


def _tight(image):
    width, height, _ = image
    return PLAYER.crop(image, (0, 0, width, height))[:3]


def _rotate(image, degrees):
    """Rotate around the pixel grid centre using nearest-neighbour samples."""
    width, height, pixels = image
    angle = radians(degrees % 360)
    cosine, sine = round(cos(angle), 15), round(sin(angle), 15)
    span_x = abs(cosine) * width + abs(sine) * height
    span_y = abs(sine) * width + abs(cosine) * height
    out_w = 2 * ceil((span_x - width % 2) / 2) + width % 2
    out_h = 2 * ceil((span_y - height % 2) / 2) + height % 2
    if degrees % 180 == 90:
        out_w, out_h = height, width

    # map destination pixel centres back into the source on a 16.16 grid
    unit = 65536
    dx, dy = (1 - out_w) / 2, (1 - out_h) / 2
    start_x = floor((width / 2 + cosine * dx - sine * dy) * unit + 0.5)
    start_y = floor((height / 2 + sine * dx + cosine * dy) * unit + 0.5)
    step_x, step_y = round(cosine * unit), round(sine * unit)
    result = bytearray(out_w * out_h * 4)
    for y in range(out_h):
        for x in range(out_w):
            sx = (start_x + x * step_x - y * step_y) // unit
            sy = (start_y + x * step_y + y * step_x) // unit
            if 0 <= sx < width and 0 <= sy < height:
                old = 4 * (sy * width + sx)
                new = 4 * (y * out_w + x)
                result[new:new + 4] = pixels[old:old + 4]
    return _tight((out_w, out_h, result))


def _board_image(sheet):
    width, height, rgba, _ = PLAYER.crop(sheet, LOOSE_BOARD)
    pixels = bytearray(rgba)
    for i in range(0, len(rgba), 4):
        if rgba[i:i + 3] in SHEET_BACKGROUNDS:
            pixels[i + 3] = 0
    return _tight((width, height, pixels))


def _record(name, image, pivot):
    width, height, rgba = image
    path = lib.ZONE / 'assets/polish' / (name + '.png')
    payload = PLAYER.png(width, height, rgba)
    lib.write_atomic(path, payload)
    return {'name': name, 'path': lib.rel(path), 'width': width, 'height': height,
            'pivot': {'x': pivot[0], 'y': pivot[1]}, 'sha256': lib.sha(payload),
            'bytes': len(payload), 'rgbaSha256': lib.sha(rgba)}


def records():
    board = _board_image(_sheet(1))
    for i, pivot in enumerate(BOARD_PIVOTS, start=1):
        image = _rotate(board, -45 * i)
        yield _record(f'icz-entry-board-{i}', image, pivot)
        if i == 1:
            yield _record('icz-entry-board', image, pivot)
    sheet = _sheet(3)
    for i, pose in enumerate(RIDERS, start=1):
        width, height, rgba, _ = PLAYER.crop(sheet, pose.rect)
        if pose.mirror:
            rgba = PLAYER.mirrored(width, height, rgba)
        yield _record(f'icz-entry-rider-{i}', _rotate((width, height, rgba), pose.degrees), pose.pivot)
