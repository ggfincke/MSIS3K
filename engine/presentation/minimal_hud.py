# engine/presentation/minimal_hud.py
# place the compact campaign's pixel hud at the edges of every gameplay view

import json
from pathlib import Path

from engine.core.blocks import V, add, costume, floor, go, math, sub, when
from engine.presentation.raster import pixels, read_png

ROOT = Path(__file__).resolve().parents[2]
TOP_LEFT = {'x': 0, 'y': 0}


def _native(image):
    # the compact player stores each pixel at double resolution
    width, height = image['width'] // 2, image['height'] // 2
    canvas = pixels(width, height)
    for y in range(height):
        for x in range(width):
            src, dst = 8 * (y * image['width'] + x), 4 * (y * width + x)
            canvas['data'][dst:dst + 4] = image['data'][src:src + 4]
    return canvas


class Overlay:
    def __init__(self, emit, half):
        self.emit = emit
        catalog = json.loads((ROOT / 'assets/minimal-hud.json').read_text())
        self.images = {name: _native(read_png((ROOT / entry['path']).read_bytes())) for name, entry in catalog.items()}
        self.media = []
        right = 114 - half
        # pairs keep the score, rings and clock within the same ten active clones
        self.slots = [
            *(['rings', place, right - place * 8] for place in (2, 1, 0)),
            ['minutes', 0, right - 24], ['seconds', 1, right - 8], ['seconds', 0, right],
            *(['score', place, right - place * 8] for place in (6, 4, 2, 0)),
        ]
        self._labels()
        self._digits()

    def _labels(self):
        frames = []
        for suffix in ('', '-rings', '-time', '-both'):
            source = self.images['hud-labels' + suffix]
            frames.append(self.emit('minimal-labels' + suffix, source, TOP_LEFT))
        for suffix in ('', '-rings'):
            source = self.images['hud-labels' + suffix]
            hidden = pixels(84, 48)
            hidden['blit'](source, 0, 0)
            hidden['data'][16 * 84 * 4:32 * 84 * 4] = bytes(16 * 84 * 4)
            frames.append(self.emit('minimal-no-clock' + suffix, hidden, TOP_LEFT))
        self.media.append({'targetName': 'SA3 HUD', 'entries': frames, 'bitmapResolution': 2})

    def _digits(self):
        # costumes 1..10 still belong to the results card, followed by 0..9 and 00..99
        frames = []
        for value in range(110):
            text = str(value) if value < 10 else f'{value - 10:02d}'
            width = 8 * len(text)
            frame = pixels(width, 16)
            for index, digit in enumerate(text):
                frame['blit'](self.images['hud-digit-' + digit], 8 * index, 0)
            frames.append(self.emit('minimal-' + text, frame, {'x': width, 'y': 0}))
        self.media.append({'targetName': 'SA3 HUD Digits', 'entries': frames, 'bitmapResolution': 2})

    def lives(self, icons):
        badge = self.images['hud-lives-badge']
        frames = [self.emit('hydro-lives', badge, TOP_LEFT)]
        for digit in range(10):
            frames.append(self.emit(f'hydro-lives-digit-{digit}', self.images[f'lives-digit-{digit}'], TOP_LEFT))
        for name, path in icons.items():
            frame = pixels(48, 16)
            frame['blit'](read_png((ROOT / path).read_bytes()), 0, 0)
            frame['type']('X', 20, 7, color=[255, 224, 48, 255])
            frames.append(self.emit('hydro-lives-' + name, frame, TOP_LEFT))
        return frames

    @staticmethod
    def label_frame():
        flash = ~V.opt_flash & (floor(V.stage_ticks / 8) % 2).eq(0)
        rings = flash & V.rings.eq(0)
        time = flash & V.opt_timer & (V.s3k_timer_ticks > 32399)
        return costume(add(2, rings) + time * 2 + (~V.opt_timer) * 4)

    @staticmethod
    def draw_digit(visible, x, show, hide, front):
        kind, place, value = V.hud_digit_kind, V.hud_digit_place, V.hud_digit_value
        score, rings = kind.eq('score'), kind.eq('rings')
        clock = kind.eq('seconds') | kind.eq('minutes')
        leading = (place > 0) & (value < 1) & ~clock
        y = sub(170, clock * 16 + rings * 32)
        return [
            when(score, [value.set(floor(V.score / math('10 ^', place)))]),
            when(rings, [value.set(floor(V.rings / math('10 ^', place)))]),
            when(kind.eq('minutes'), [value.set(floor(V.s3k_timer_ticks / 3600))]),
            when(kind.eq('seconds'), [value.set(floor((floor(V.s3k_timer_ticks / 60) % 60) / math('10 ^', place)))]),
            when(~visible | (~V.opt_timer & clock) | leading, [front(), hide()], else_=[
                when(score & (value > 9), [costume(add(21, value % 100))],
                     else_=[costume(add(11, value % 10))]),
                go(x, y), show(), front(),
            ]),
        ]
