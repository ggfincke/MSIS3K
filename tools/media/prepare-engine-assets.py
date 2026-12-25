# tools/media/prepare-engine-assets.py
# decode the zone-independent engine media (the hud life icon, the air countdown's art & sounds, the jingles & the shared tracks) into assets/engine/ & assets/engine-catalog.json
import json

import s3k_assets as lib

ENGINE = lib.PROJECT / 'assets/engine'
ART, SOUNDS = ENGINE / 'art', ENGINE / 'sounds'
CATALOG = lib.PROJECT / 'assets/engine-catalog.json'
ICON_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'ICON_ART', str)
HUD_MAP = lib.read_original('tools/media/prepare-engine-assets.py', 'HUD_MAP', str)
# the hud maps the icon at tile $10A from ArtTile_Ring+$E, which is ArtTile_PlayerLifeIcon ($7D4), where the plc loads it
ICON_TILE = lib.read_original('tools/media/prepare-engine-assets.py', 'ICON_TILE', int)
# the jingles every zone plays once & the tracks both zones play, each cut from the lock-on rom's render
# (reference/s3k/music-rom, s&k versions): a once track plays through, an -intro once before its track, a loop is one
# driver pass; mus_Drowning plays once (Obj_AirCountdown at 12 s of air left) & ends before sonic drowns
MUSIC = lib.read_original('tools/media/prepare-engine-assets.py', 'MUSIC', list)
# Obj_AirCountdown's own rips (ids from sonic3k.constants.asm): sfx_AirDing's warning chime & sfx_Drown
SFX = lib.read_original('tools/media/prepare-engine-assets.py', 'SFX', dict)
# knuckles' moves (characters builds only, engine/presentation/audio.py CHARACTER_EFFECTS): Knuckles_Gliding_HitWall's sfx_Grab,
# Knuckles_Fall_From_Glide's sfx_GlideLand & Knuckles_Sliding's sfx_GroundSlide
CHARACTER_SFX = lib.read_original('tools/media/prepare-engine-assets.py', 'CHARACTER_SFX', dict)
BUBBLES_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLES_ART', str)
COUNTDOWN_ART = lib.read_original('tools/media/prepare-engine-assets.py', 'COUNTDOWN_ART', str)
BUBBLER_MAP = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLER_MAP', str)
# the Map_Bubbler frames Ani_AirCountdown shows: the breathing bubbles on ArtNem_Bubbles at ArtTile_Bubbles, and the
# countdown's, whose six tiles AirCountdown_Load_Art copies from ArtUnc_AirCountdown into ArtTile_DashDust ($384
# tiles past ArtTile_Bubbles, where those frames map) for the frame shown; the flash's empty off frame is left out
BUBBLE_FRAMES = lib.read_original('tools/media/prepare-engine-assets.py', 'BUBBLE_FRAMES', list)
AIR_FRAMES = [*BUBBLE_FRAMES, *range(9, 0x13)]
COUNTDOWN_TILE = 0x7E0 - 0x45C
COUNTDOWN_FRAME_BYTES = 6 * 32


# the 2x2-tile lives piece of the hud's first frame decoded from art on palette's line 0 w/ index 0 transparent: its
# png & the piece's index in the frame (tools/media/prepare-knuckles-assets.py decodes his icon through it too)
def lives_piece(art_path, palette_path):
    frames, _ = lib.mapping_frames(HUD_MAP)
    pieces = [piece for piece in frames[0] if (piece[2] << 8 | piece[3]) & 0x7FF == ICON_TILE]
    assert len(pieces) == 1 and pieces[0][1] == 5 and not pieces[0][2] & 0x60, pieces
    art = bytes(ICON_TILE * 32) + lib.decompress(art_path)
    width, height, pixels, _ = lib.render_mapping(art, pieces)
    assert (width, height) == (16, 16) and max(pixels) < 16
    return lib.png_bytes(width, height, pixels, lib.genesis_rgb(lib.source(palette_path)[:32])), frames[0].index(pieces[0])


# a character's life icon on Pal_SonicTails line 0 as (width, height, png bytes, the piece's index in the frame), for
# tools/media/prepare-tails-assets.py
def render_life_icon(icon_art):
    payload, piece = lives_piece(icon_art, lib.SONIC_PALETTE)
    return 16, 16, payload, piece


# sonic's life icon, on SonicAndTails.bin's line 0
def life_icon(catalog):
    payload, piece = lives_piece(ICON_ART, lib.SONIC_PALETTE)
    width = height = 16
    path = ART / 'hydro-life-icon.png'
    lib.write_atomic(path, payload)
    catalog['hud'].append({'name': 'hydro-life-icon', 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': {'x': width // 2, 'y': height // 2}, 'sha256': lib.sha(payload), 'bytes': len(payload), 'kind': 'life-icon', 'paletteLine': 0, 'sourceArt': ICON_ART, 'sourceMapping': HUD_MAP, 'sourceMappingFrame': 0, 'sourcePiece': piece, 'sourcePalette': lib.SONIC_PALETTE, 'sourceRoutine': 'sonic3k.asm:ArtTile_PlayerLifeIcon (ArtTile_Ring+$E+$10A) / PLC ArtNem_SonicLifeIcon', 'transformation': 'nemesis decode; the hud lives piece (2x2 tiles, column-major) on palette line 0 of SonicAndTails.bin; index 0 transparent; native 16x16'})


# Obj_AirCountdown's mapping frames (Map_Bubbler, sonic's palette line 0 as every zone loads it), dry: a zone w/ water
# recolours them by its water line 0 (engine/presentation/stage.py wet_recolour), which maps each line 0 colour exactly
def air_countdown(catalog):
    frames, _ = lib.mapping_frames(BUBBLER_MAP, 'Map_Bubbler_')
    bubbles, countdown = lib.decompress(BUBBLES_ART), lib.source(COUNTDOWN_ART)
    assert len(countdown) == 10 * COUNTDOWN_FRAME_BYTES and len(bubbles) <= COUNTDOWN_TILE * 32
    palette = lib.genesis_rgb(lib.source(lib.SONIC_PALETTE)[:32])
    for frame in AIR_FRAMES:
        art, source = bubbles, BUBBLES_ART
        if frame >= 9:
            loaded = countdown[(frame - 9) * COUNTDOWN_FRAME_BYTES:(frame - 8) * COUNTDOWN_FRAME_BYTES]
            art, source = bubbles + bytes(COUNTDOWN_TILE * 32 - len(bubbles)) + loaded, COUNTDOWN_ART
        width, height, pixels, pivot = lib.render_mapping(art, frames[frame])
        assert max(pixels) < 16
        payload = lib.png_bytes(width, height, pixels, palette)
        name = f'air-countdown-{frame}'
        path = ART / (name + '.png')
        lib.write_atomic(path, payload)
        catalog['air'].append({'name': name, 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': pivot, 'sha256': lib.sha(payload), 'bytes': len(payload), 'kind': 'air-countdown', 'frame': frame, 'paletteLine': 0, 'sourceArt': source, 'sourceMapping': BUBBLER_MAP, 'sourceMappingFrame': frame, 'sourcePalette': lib.SONIC_PALETTE, 'sourceRoutine': 'sonic3k.asm:Obj_AirCountdown / Ani_AirCountdown' + (' / AirCountdown_Load_Art (ArtUnc_AirCountdown frame ' + str(frame - 9) + ' at ArtTile_DashDust)' if frame >= 9 else ''), 'transformation': 'nemesis decode' + (' plus the uncompressed countdown frame\'s six tiles at tile $384' if frame >= 9 else '') + '; Map_Bubbler frame on palette line 0 of SonicAndTails.bin; index 0 transparent; native size'})


def sfx_record(sound_id, name):
    original, out = lib.SFX / f'S3K_{sound_id}.wav', SOUNDS / f'{name}.wav'
    lib.write_atomic(out, original.read_bytes())
    return lib.sound_record(name, out, original, {'soundTestId': sound_id, 'transformation': 'byte-identical copy of original rip'})


def main():
    catalog = {'schemaVersion': 1, 'hud': [], 'air': [], 'sounds': [], 'sources': []}
    # checked before a rip is copied into the game's assets
    effects = {**SFX, **CHARACTER_SFX}
    rips = lib.sfx_provenance([{'sourcePath': lib.rel(lib.SFX / f'S3K_{sound_id}.wav')} for sound_id in effects])
    life_icon(catalog)
    air_countdown(catalog)
    catalog['sounds'] = [lib.rom_music_record(name, SOUNDS / (name + '.wav')) for name in MUSIC]
    catalog['sounds'] += [sfx_record(sound_id, name) for sound_id, name in effects.items()]
    catalog['sources'] = [{'id': 'skdisasm', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT, 'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors', 'records': list(lib.SOURCES.values())}, {'id': 'rom-music', **lib.rom_music_provenance(), 'credit': 'SEGA / Sonic Team / Sega Technical Institute; rendered from the lock-on ROM'}, {'id': 'sonic3-sfx', **rips, 'credit': 'SEGA / Sonic Team; ripped by Mr Lange'}]
    names = [record['name'] for record in catalog['hud'] + catalog['air'] + catalog['sounds']]
    assert len(set(names)) == len(names)
    catalog['toolVersions'] = lib.tool_versions()
    lib.write_atomic(CATALOG, (json.dumps(catalog, indent=2) + '\n').encode())
    print({'hud': len(catalog['hud']), 'air': len(catalog['air']), 'sounds': {record['name']: record['sampleCount'] for record in catalog['sounds']}})


if __name__ == '__main__':
    main()
