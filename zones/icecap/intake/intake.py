# zones/icecap/intake/intake.py
# prepare icecap's two terrain sets, scenery, object sheets, opening props and audio

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OWNERS = [HERE / name for name in ('intake_world.py', 'intake_background.py', 'intake_objects.py', 'intake_frost.py', 'intake_snowboard.py')]
world, background, objects, frost, snowboard = map(lib.load_module, OWNERS)
OWNERS.extend(HERE / name for name in ('intake_highlights.py', 'intake_encounters.py'))
lib.MUSIC_ROM = lib.PROJECT / 'reference/icecap/music-rom'
# sound test id to cue: the shared cues, then ice impacts, opening cues, penguin slide & miniboss ice balls
SFX = lib.read_original('zones/icecap/intake/intake.py', 'SFX', dict)
SNOWFIELD_CAMERA = lib.read_original('zones/icecap/intake/intake.py', 'SNOWFIELD_CAMERA', tuple)
OPEN_AIR_CENTRE = lib.read_original('zones/icecap/intake/intake.py', 'OPEN_AIR_CENTRE', tuple)


def snowfield_shot(frame, width, height):
    # this camera on the first descent frames the snow slope and uses the same four mountain columns as play
    camera_x, camera_y = SNOWFIELD_CAMERA
    layout = world._act_data(1, 'layout.json')
    art = world._act_data(1, 'level.json')['art']
    left, top = camera_x - 160, camera_y - 112
    back_x, back_y = 0x1880 + left // 8, top // 128
    moving = world.scrolling_tiles(1, back_x // 2 - back_x, back_y, top // 4)
    tiles = lib.terrain_tiles(*art['tiles']['sources'], moving)
    mountains = lib.render_chunks(tiles, art['blocks']['sources'], art['chunks']['sources'])
    front, back = layout['foreground']['rows'], layout['background']['rows']
    sky = mountains[back[0][49]][0][0] or mountains[back[0][49]][1][0]
    pixels = bytearray(width * height)
    for y in range(height):
        wy = (camera_y + y - height // 2) % (len(front) * 128)
        by = back_y + 112 + y - height // 2
        for x in range(width):
            wx = camera_x + x - width // 2
            low, high = frame[front[wy // 128][wx // 128]]
            at = wy % 128 * 128 + wx % 128
            colour = high[at] or low[at]
            if not colour and by >= 0:
                bx = back_x + 160 + x - width // 2
                column = 49 + (bx // 128 - 49) % 4
                low_back, high_back = mountains[back[by // 128 % len(back)][column]]
                texel = by % 128 * 128 + bx % 128
                colour = high_back[texel] or low_back[texel]
            pixels[y * width + x] = colour or (sky if by < 0 else 0)
    return pixels


def open_air_shot(frame, width, height):
    plane = world._act_data(2, 'layout.json')
    start_x, start_y = OPEN_AIR_CENTRE[0] - width // 2, OPEN_AIR_CENTRE[1] - height // 2
    pixels = bytearray(width * height)
    for y in range(height):
        for x in range(width):
            wx, wy = x + start_x, y + start_y
            chunk = plane['foreground']['rows'][wy // 128][wx // 128]
            low, high = frame[chunk]
            at = wy % 128 * 128 + wx % 128
            by = y % 256
            bg_chunk = plane['background']['rows'][by // 128][x // 128 % plane['background']['widthChunks']]
            b0, b1 = frame[bg_chunk]
            bg_at = by % 128 * 128 + x % 128
            pixels[y * width + x] = high[at] or low[at] or b1[bg_at] or b0[bg_at]
    return pixels


def menu_shot(act, frame):
    width, height = 640, 360
    pixels = (snowfield_shot if act == 1 else open_air_shot)(frame, width, height)
    palette = world.scene_palette('snowfield' if act == 1 else 'open-air',[0]*4)
    path = ROOT / f'assets/menu/act{act}.png'
    data = lib.png_bytes(width,height,bytes(pixels),palette,False)
    lib.write_atomic(path,data)
    lib.CATALOG.setdefault('menuShots',[]).append({'path':lib.rel(path),'sha256':lib.sha(data),'act':act})


def _mapped_frames(role, folder, name, art_path, frames):
    folder = f'General/Sprites/{folder}/'
    mappings = lib.mapping_frames(folder + f'Map - {name}.asm')[0]
    loads = lib.dplc_frames(folder + f'DPLC - {name}.asm')
    art = lib.source(folder + art_path)
    return {f'{role}-{frame}': lib.render_mapping(lib.dplc_art(art, loads[frame]), mappings[frame])
            for frame in frames}


def _polish_record(name, image, palette):
    width, height, pixels, pivot = image
    if not any(pixels):
        raise ValueError(f'empty polish art: {name}')
    path = ROOT / f'assets/polish/{name}.png'
    payload = lib.png_bytes(width, height, pixels, palette)
    lib.write_atomic(path, payload)
    return {'name': path.stem, 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': pivot,
            'sha256': lib.sha(payload), 'bytes': len(payload), 'rgbaSha256': lib.sha(lib.rgba_bytes(pixels, palette))}


def opening_props():
    palette = world.scene_palette('snowfield', [0] * 4)
    snow = lib.render_mapping(lib.decompress(f'{world.LEVEL}/KosinskiM Art/Snowdust.kosm'),
                              objects.mappings(f'{objects.MAPS}/Map - Snowdust.asm')[0], 1)
    records = [*snowboard.records(), _polish_record('icz-entry-snow', snow, palette)]

    # the beam's art_tile in Obj_ICZTeleporter starts 0x12 tiles before the loaded tiles
    beam_art = bytes(0x12 * 32) + lib.decompress(f'{world.LEVEL}/Nemesis Art/Teleporter Beam.nem')
    beam_maps = objects.mappings('General/Sprites/Teleporter/Map - Teleporter.asm')
    portal = lib.render_mapping(lib.decompress(f'{world.LEVEL}/Nemesis Art/Intro Sprites.nem'),
                                objects.mappings(objects.PLAT)[26], 1)
    portal_frames = {'portal': portal, **{f'beam-{frame}': lib.render_mapping(beam_art, beam_maps[frame], 1)
                                         for frame in range(3, 10)}}

    # Obj_ICZTeleporter lights entries 8 and 10 in the second palette line
    lit = bytearray(palette)
    lit[24 * 3:25 * 3] = lib.genesis_rgb(bytes.fromhex('0ea2'))
    lit[26 * 3:27 * 3] = lib.genesis_rgb(bytes.fromhex('0e80'))
    records.extend(_polish_record(f'icz-entry-{kind}', image, lit) for kind, image in portal_frames.items())
    # Sonic_InWater selects animation 1 of Ani_DashSplashDrown for either direction of crossing
    splash = _mapped_frames('icz-water-splash', 'Dash Dust', 'Dash Dust', 'Dash Dust.unc', range(1, 10))
    polish = {'icecapIntro': records, 'icecapWaterSplash': [_polish_record(name, image, palette)
                                                          for name, image in splash.items()]}
    (ROOT / 'polish-assets.json').write_text(json.dumps(polish, indent=2) + '\n')


def prepare_audio():
    for ident,name in SFX.items():
        path = lib.SFX/f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name,path,path,{'soundTestId':ident}))
    for act in (1,2):
        group = lib.CATALOG if act == 1 else lib.CATALOG['act2']
        name = f'icecap-act{act}'
        group['sounds'].append(lib.rom_music_record(name,ROOT/'assets/sounds'/f'{name}.wav'))


def finish():
    lib.save_catalog()
    lib.provenance('IceCap Zone Acts 1 and 2', [
        'Lock-on terrain, collision and placements with engine-native player controls, machinery and arena encounters.',
        'Advance 3 board-riding Sonic and the Advance 1 loose board follow the IceCap animation mappings.',
        'Foreground priority passes and independently animated crystal layers; scrolling background tile banks.',
        'Act tracks rendered and cut by the lock-on sound driver. Source hashes and loop sample offsets accompany each track.',
    ],OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    lib.CATALOG['act2'] = {'terrain':[], 'objects':[], 'background':[], 'sounds':[], 'animations':{}, 'objectRoles':{}}
    for act in (1,2):
        base = world.prepare_foreground(act)
        background.prepare(act)
        menu_shot(act,base)
    objects.prepare()
    frost.prepare(lib.palettes(f'{world.LEVEL}/Palettes/1.bin', f'{world.LEVEL}/Palettes/Act 2 Water.bin'))
    opening_props()
    prepare_audio()
    lib.CATALOG['objectRoles'] = {}
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    # the shared writer chooses its codec from the existing catalogue suffix on refresh
    if not (ROOT/'media-catalog.json.gz').exists():
        lib.write_atomic(ROOT/'media-catalog.json.gz',gzip.compress(b'{}',mtime=0))
    finish()
