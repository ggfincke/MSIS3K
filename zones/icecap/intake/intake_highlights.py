# zones/icecap/intake/intake_highlights.py
# build dry ice highlight palettes from the original colour cycle

from functools import cache
from pathlib import Path

HIGHLIGHT_LABELS = [f'icz-highlight-{phase}' for phase in range(16)]


@cache
def _highlight_colours():
    import s3k_assets as lib

    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    return [world.cycle_palette('cavern', 0, phase)[46 * 3:48 * 3] for phase in range(len(HIGHLIGHT_LABELS))]


def object_sets(dry_palette):
    return [(label, False, dry_palette[:46 * 3] + colours + dry_palette[48 * 3:])
            for label, colours in zip(HIGHLIGHT_LABELS, _highlight_colours(), strict=True)]
