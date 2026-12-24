# zones/icecap/intake/intake_encounters.py
# render the encounter actors from their native mappings, palette writes and child offsets

from functools import cache
from pathlib import Path

import s3k_assets as lib

LEVEL = 'Levels/ICZ'
SPRITES = 'General/Sprites'
highlights = lib.load_module(Path(__file__).with_name('intake_highlights.py'))
# palette entry & colour of each damage flash, then the source frame of each gameplay frame
MINIBOSS_FLASH = lib.read_original('zones/icecap/intake/intake_encounters.py', 'MINIBOSS_FLASH', list)
END_BOSS_FLASH = lib.read_original('zones/icecap/intake/intake_encounters.py', 'END_BOSS_FLASH', list)
MINIBOSS_ICE = lib.read_original('zones/icecap/intake/intake_encounters.py', 'MINIBOSS_ICE', tuple)
MINIBOSS_SHELL = lib.read_original('zones/icecap/intake/intake_encounters.py', 'MINIBOSS_SHELL', tuple)
CAPSULE_DEBRIS = lib.read_original('zones/icecap/intake/intake_encounters.py', 'CAPSULE_DEBRIS', tuple)
PILOT_FACES = lib.read_original('zones/icecap/intake/intake_encounters.py', 'PILOT_FACES', tuple)


class MappedArt:
    def __init__(self, art, mapping):
        self.art = art
        self.mapping = mapping
        self.tiles = lib.decompress(art)
        self.frames, _ = lib.mapping_frames(mapping)

    @cache
    def image(self, frame, line=0):
        return lib.render_mapping(self.tiles, self.frames[frame], line)

    def emit(self, kind, logical, native, pals, line=0):
        _emit_image(kind, logical, self.image(native, line), pals,
                    sourceArt=self.art, sourceMapping=self.mapping, sourceFrame=native)


def _boss_art(name):
    return MappedArt(f'{LEVEL}/Nemesis Art/{name}.nem', f'{LEVEL}/Misc Object Data/Map - {name}.asm')


def _boss_palettes(palettes, name, flash_words):
    # PalLoad_Line1 and the damage routine both write the normal palette
    dry = bytearray(palettes[0])
    dry[48:96] = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/{name}.bin'))
    flash = dry.copy()
    for index, word in flash_words:
        flash[index * 3:index * 3 + 3] = lib.genesis_rgb(word.to_bytes(2, 'big'))
    return (bytes(dry), palettes[1]), (bytes(flash), palettes[1])


def _miniboss(palettes):
    art = _boss_art('Miniboss')
    normal, flash = _boss_palettes(palettes, 'Miniboss', MINIBOSS_FLASH)
    for frame, pals in enumerate((normal, flash)):
        art.emit('icz-miniboss', frame, 0, pals, 1)
    for native in MINIBOSS_ICE:
        art.emit('icz-miniboss-ice', native, native, normal, 2)
    for logical, native in enumerate(MINIBOSS_SHELL):
        art.emit('icz-miniboss-shell', logical, native, normal, 1)


def _emit_image(kind, frame, image, pals, **source):
    width, height, pixels, pivot = image
    sets = highlights.object_sets(pals[0]) if 46 in pixels or 47 in pixels else ()
    lib.emit_object_variants(f'{kind}-{frame}', width, height, pixels, pals, pivot,
                             ('dry', 'wet'), sets, kind, frame, **source)


def _capsule(palettes, composite):
    art = MappedArt(f'{SPRITES}/Egg Capsule/Egg Capsule.nem', f'{SPRITES}/Egg Capsule/Map - Egg Capsule.asm')
    for frame, button in enumerate((5, 12)):
        layers = [(0, 0, art.image(frame)), (0, -36, art.image(button))]
        _emit_image('icz-capsule', frame, composite(layers), palettes, sourceArt=art.art,
                    sourceMapping=art.mapping, sourceFrames=[frame, button])
    for frame, native in enumerate(CAPSULE_DEBRIS):
        art.emit('icz-capsule-debris', frame, native, palettes)


def _frost(art, palettes):
    for native in range(5, 22):
        art.emit('icz-boss-frost', native - 5, native, palettes, 1)
    # two clouds in each side jet flip vertically about the object's origin
    for native in range(11, 16):
        width, height, pixels, pivot = art.image(native, 1)
        image = width, height, lib.flip(pixels, width, height, False, True), {'x': pivot['x'], 'y': height - pivot['y']}
        _emit_image('icz-boss-frost', native - 5 + 17, image, palettes, sourceArt=art.art,
                    sourceMapping=art.mapping, sourceFrame=native, flipY=True)


def _ship(art, palettes, composite):
    normal, flash = palettes
    ship = MappedArt(f'{SPRITES}/Robotnik/Ship.nem', f'{SPRITES}/Robotnik/Map - Robotnik Ship.asm')
    robo = MappedArt(f'{SPRITES}/Egg Robo/Egg Robo Head.kosm', f'{SPRITES}/Egg Robo/Map - Egg Robo Head.asm')
    for pilot, head in enumerate((ship, robo)):
        cockpit = [(0, -28, head.image(3)), (0, 0, ship.image(10))]
        for flame in (0, 1):
            layers = [*cockpit, (30, 0, ship.image(6))] if flame else cockpit
            _emit_image('icz-escape-ship', pilot * 2 + flame, composite(layers), normal, sourceArt=ship.art,
                        sourceMapping=ship.mapping, sourceFrames=[10, 6] if flame else [10],
                        headMapping=head.mapping, headFrame=3)
        for broken in (0, 1):
            body = [(0, 0, art.image(0, 1)), (24, 7, art.image(3 + broken, 1))]
            for pose, head_frame in enumerate(PILOT_FACES):
                layers = [*body, (0, -28, head.image(head_frame)), (0, 0, ship.image(9))]
                frame = pilot * 10 + broken * 5 + pose
                _emit_image('icz-end-boss', frame, composite(layers), flash if pose == 3 else normal,
                            sourceArt=art.art, sourceMapping=art.mapping, sourceFrames=[0, 3 + broken],
                            shipFrame=9, headMapping=head.mapping, headFrame=head_frame)


def prepare(palettes, composite):
    _miniboss(palettes)
    _capsule(palettes, composite)
    art = _boss_art('End Boss')
    normal, flash = _boss_palettes(palettes, 'End Boss', END_BOSS_FLASH)
    _ship(art, (normal, flash), composite)
    # the active deck and the rescue capsule occupy the same gameplay row at different times
    for damaged, pals in enumerate((normal, flash)):
        art.emit('icz-end-boss-arm', damaged, 1, pals, 1)
        art.emit('icz-capsule', 2 + damaged, 2, pals, 1)
    for frame in range(3):
        art.emit('icz-end-boss-debris', frame, 22 + frame, normal, 1)
    _frost(art, normal)
