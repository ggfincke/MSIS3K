# engine/presentation/stage.py
# the player, effect, hud & menu presentation every zone shares, around the zone's world & own sprites

from engine.core.tables import read_table
import hashlib
import math as pymath
from collections.abc import Callable
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, Required, TypedDict

from engine.presentation import knuckles_render as knux_render, minimal_hud, tails_render
from engine.core.acts import act_shown
from engine.core.campaign import HELD_COSTUME_TARGETS
from engine.core.maps import BY_ID, zone_maps
from engine.player import super_forms
from engine.objects import monitor
from engine.world.air import air_sprite
from engine.core.blocks import (L, V, add, block, broadcast, call, change, clipping, costume, declare, div, floor, go, held, join, list_,
                           math, mul, procedure, receive, repeat, replace, script, set_, stamp, sub, when)
from engine.player.characters import CHAR, MODE_LABELS, P1, P2, by_char, characters_live, object_pose_tests
from engine.core.fence import fence_declarations, placer
from engine.core.js_compat import (js_entries, js_lcg_next, js_round, js_shr, js_string, js_truthy, node_resolve,
                              ordered_unique)
from engine.presentation.menus import KEY_LAYOUTS, OPTION_ROWS, PAUSE_SLIDE_TICKS, VOLUME_STEPS, key_names, option_live, title_rows_for
from engine.session.progress import ALPHABET, CODE_LENGTH, ZONE_ORDER, over_slide_ticks
from engine.presentation.raster import (FX_RESOLUTION, SPEED_LINE_FRAMES, boost_ring, boost_ring_frames, boost_rings, homing_impact,
                           homing_reticle, homing_spark, homing_trail, jump_highlight, pixels, png, read_png,
                           speed_line_stamps)
# BLANK_COSTUME is re-exported: the 1 px costume a sprite w/o art ships (engine/world/terrain.py owns the name)
from engine.world.terrain import BLANK_COSTUME, active, costume_number, detailed, sprite

if TYPE_CHECKING:
    from engine.core.blocks import Block
    from engine.player.characters import PlayerRec
    from engine.game import MultiZone

ROOT = Path(__file__).resolve().parents[2]

# the title's rows by engine/presentation/menus.py's ids (title_rows_for picks the build's) & their labels
TITLE_LABELS = {'start': 'START', 'code': 'ENTER CODE', 'acts': 'ACT SELECT', 'options': 'OPTIONS', 'controls': 'CONTROLS'}
# the options' rows by the variable each sets; each has its label & the note its pick writes
OPTION_TEXT = {
    'hfr_smooth': ['SMOOTH MOTION', 'BLENDS MOTION BETWEEN 60 HZ TICKS'],
    'opt_shake': ['SCREEN SHAKE', 'SHAKES THE VIEW ON BOOST & WALL CHASE'],
    'opt_flash': ['REDUCE FLASHING', 'STOPS BOSS HIT, BOOST & HUD FLASHES'],
    'opt_timer': ['SPEEDRUN TIMER', 'SHOWS THE CLOCK IN THE HUD'],
    'opt_detail': ['LOW DETAIL', 'FASTER: NO BACKGROUND OR EXTRA EFFECTS'],
    'opt_keys': ['KEY LAYOUT', 'MOVE, JUMP & BOOST KEYS (MENUS KEEP ARROWS & Z)'],
    'opt_pad': ['GAMEPAD', 'D-PAD/STICK MOVE, A JUMP, X BOOST, START PAUSE'],
    'music_volume': ['MUSIC VOLUME', 'M MUTES & RESTORES THE MUSIC'],
    'sfx_volume': ['SFX VOLUME', 'SOUND EFFECTS & BOOST LEVEL'],
    'opt_voice': ['VOICE LINES', 'MODERN SONIC VOICE CLIPS'],
    'voice_volume': ['VOICE VOLUME', 'SONIC VOICE LEVEL WHEN VOICE LINES ARE ON'],
}
# a small visual increase retains the existing feet and collision anchors
SONIC_SCALE = 1.0625
# sonic's feet are drawn this far below the player centre along the surface normal
FOOT_DROP = 11
# the engine's resolution 1 art ships at bitmap resolution 2 & its sprites draw at twice their size, so every stamp &
# shown costume covers the same pixels for a quarter of the texture (tools/build/build.mjs checks the pair)
ART_RESOLUTION = 2
ART_SIZE = 100 * ART_RESOLUTION
# a donor target the build copies from the sa3 campaign archive
class PreservedTarget(TypedDict):
    name: str
    # 'resolution 2' ships the costumes at resolution 2 & native pixels for the sprite at twice the size
    lift: NotRequired[str]
    # the draw size
    scale: NotRequired[float]
    # the costume the build rescales to the view (tools/build/raster.mjs hudPanelFor)
    hudPanel: NotRequired[str]
    # 'composed' keeps only its layer slot, as the composition ships its art
    art: NotRequired[str]


# the donor targets, in the order the build copies them
# * sonic & boost share their sprites w/ the donor's art, so their own art ships the same way
PRESERVED_TARGETS: list[PreservedTarget] = [
    {'name': 'sonic', 'lift': 'resolution 2', 'scale': SONIC_SCALE}, {'name': 'boost', 'lift': 'resolution 2'},
    {'name': 'boostgauge', 'art': 'composed'},
    {'name': 'SA3 HUD', 'lift': 'resolution 2', 'hudPanel': 'ui_hud_panel'}, {'name': 'SA3 HUD Digits', 'lift': 'resolution 2'},
]
# the only sprites whose costume names may read as numbers (the gauge's frames, by bar length): turbowarp keeps a
# numeric literal a string project-wide when it names a costume, so the build refuses any other (checkMediaNames)
NUMERIC_COSTUME_TARGETS = ['boostgauge']
# the results card (460x200, centred 20 px above the view centre) once sonic is locked in the results state, held under
# the pause as Pause_Game freezes the frame; the clear screen keeps it up w/ its rank & prompt
RESULTS_CARD = {'width': 460, 'height': 200, 'y': 20, 'unitsX': 294}
# each row's text top; its slanted bar starts 7 px above
RESULTS_ROWS = [['TIME BONUS', 63], ['RING BONUS', 99], ['TOTAL', 135]]
# a digit's screen centre: 12-px hud digits 13 px apart, the units' centre at the card's unitsX, on its row's text line
# (the card's sizes are even, so the halvings are exact)
RESULTS_TOP = RESULTS_CARD['y'] + RESULTS_CARD['height'] // 2
RESULTS_ROW_Y = {kind: RESULTS_TOP - (RESULTS_ROWS[i][1] + 7) for i, kind in enumerate(['time', 'ring', 'total'])}
# the "modern boost" menus' palette & a slant's left-to-right blend (engine/presentation/zone_select.py draws the zone pick in them
# too)
MENU_PALETTE = {'ink': [4, 8, 28], 'deep': [6, 14, 46], 'blue': [18, 52, 150], 'elec': [30, 110, 235], 'sky': [110, 215, 255],
                'yellow': [255, 214, 40], 'orange': [255, 160, 20], 'white': [255, 255, 255], 'dim': [110, 120, 140],
                'unlit': [30, 50, 110]}
INK, DEEP, BLUE, ELEC, SKY = (MENU_PALETTE[name] for name in ('ink', 'deep', 'blue', 'elec', 'sky'))
YELLOW, ORANGE, WHITE, DIM, UNLIT = (MENU_PALETTE[name] for name in ('yellow', 'orange', 'white', 'dim', 'unlit'))
# the c a zone's world & story sprites take (zones/hydrocity/world/world.py create_world, engine/objects/cutscene_knuckles.py & engine/world/water.py
# sprites)
class PresentationContext(TypedDict):
    view: dict
    acts: list[int]
    has: Callable[[int], bool]
    # whether the build holds both acts
    both: bool
    catalog: dict
    # the maintained polish asset catalog
    polish: dict
    # the blank costume's art entry
    blank: dict
    # (x, y) -> the block(s) that move the sprite there (engine/core/fence.py placer)
    place: Callable[..., object]
    sonicScale: float
    # animationLists(prefix, animation, entry=) -> the animation's _right (& _left) list declarations
    animationLists: Callable[..., list]
    # (animation, ticks) -> the 1-based frame index reporter
    animationIndex: Callable[..., Block]
    # animationCostume(prefix, animation, ticks, facing=) -> the costume block
    animationCostume: Callable[..., Block]


# the parts a zone's world adds to the project
class ZoneWorld(TypedDict):
    declarations: list
    targets: list[dict]
    media: list[dict]
    procedures: list


# a zone's poses hook's result
class ZonePoses(TypedDict, total=False):
    # sonic's extra lists
    barGripLists: list
    # the object pose branches
    branches: list


class ZoneSprites(TypedDict, total=False):
    water: list[dict]
    story: list[dict]


class ZoneStory(TypedDict):
    story: list[dict]
    media: list[dict]


class ZoneMedia(TypedDict, total=False):
    surface: list[dict]
    story: list[dict]
    effects: list[dict]


# a zone's wet costumes: the prefix & Water_palette line, with a dry line for characters that differ from sonic
class WetPalette(TypedDict):
    prefix: str
    water: list[int]
    dry: NotRequired[list[int]]


class PresentationDescriptor(TypedDict, total=False):
    """A zone's presentation descriptor (PRESENTATION_FIELDS; zones/hydrocity/world/presentation.py fills every field).

    world is required, the rest opt-in. apparentAct, playerHold, levelStarted & titleCard mirror the game descriptor's.
    """

    # the zone manifest's id
    id: str
    world: Required[Callable[[PresentationContext], ZoneWorld]]
    # act -> the path of the act's start png the menus show
    menuShot: Callable[[int], str]
    # names the act 2 card & (w/ ' ZONE') the menus' zone title
    titleCardName: str
    # polish animations sonic & the zone need
    objectPoses: list[str]
    # (polish, place, view) -> character costume entries, local frame lists and a rider draw override
    characterRiders: Callable[[dict, Callable, dict], dict]
    roles: list[str]
    # (polish, h), h being the pose helpers create_presentation hands it
    poses: Callable[[dict, dict], ZonePoses | None]
    # menuExtras(cue_emit=, show_cue=) -> the menu sprite's first blocks
    menuExtras: Callable[..., list | None]
    story: Callable[[PresentationContext], ZoneStory]
    knucklesCarryGrip: Callable[[Callable, dict], list]
    sprites: Callable[[PresentationContext], ZoneSprites | None]
    media: Callable[[PresentationContext], ZoneMedia | None]
    # the results card & the clear panel show the shown act (engine/core/acts.py act_shown)
    apparentAct: bool
    # a held sonic is not drawn
    playerHold: bool
    # an actor-specific story image takes over the ordinary body pass
    bodyReplaced: Callable[[PlayerRec], Block]
    # the hud waits for & slides in on s3k_level_started
    levelStarted: bool
    # act 1's card joins the art & the shown act's card draws from s3k_card_at
    titleCard: bool
    wetSonic: WetPalette
    wetCharacters: dict[str, WetPalette]
    # the acts w/ water, whose air sprite a build holding one carries
    wetActs: list[int]


# every field a presentation descriptor may set; create_presentation throws on any other
PRESENTATION_FIELDS = ['id', 'world', 'menuShot', 'titleCardName', 'objectPoses', 'characterRiders', 'roles', 'poses', 'menuExtras', 'story', 'knucklesCarryGrip', 'sprites',
                       'media', 'apparentAct', 'playerHold', 'bodyReplaced', 'levelStarted', 'titleCard', 'wetSonic', 'wetCharacters', 'wetActs']
# Pal_SonicTails' first line (General/Sprites/Sonic/Palettes/SonicAndTails.bin), palette line 0 as every zone loads it
SONIC_DRY_LINE = read_table('assets/tables/engine-presentation-stage.json', 'SONIC_DRY_LINE', list, 16)


# a genesis cram word's rgb, as the intakes expand it (tools/media/s3k_assets.py genesis_rgb)
def genesis_rgb(word):
    return (((word >> 1) & 7) * 255 // 7, ((word >> 5) & 7) * 255 // 7, ((word >> 9) & 7) * 255 // 7)


# the wet sonic rule (zones' wetSonic): below the water line the h-int swaps every palette line to Water_palette, so
# each of advance's rgb colours moves by the water - dry difference of its nearest SONIC_DRY_LINE index (rgb distance,
# the lower index on a tie, clamped to 0-255); an index the water leaves as it is keeps its colours
def wet_recolour(water_line, dry_line=SONIC_DRY_LINE):
    dry, wet = [genesis_rgb(w) for w in dry_line], [genesis_rgb(w) for w in water_line]
    table = {}

    def colour(rgb):
        if rgb not in table:
            index = min(range(16), key=lambda i: (sum((a - b) ** 2 for a, b in zip(rgb, dry[i])), i))
            table[rgb] = tuple(max(0, min(255, c + w - d)) for c, w, d in zip(rgb, wet[index], dry[index]))
        return table[rgb]

    def recolour(canvas):
        data = canvas['data']
        for at in range(0, len(data), 4):
            if data[at + 3]:
                data[at:at + 3] = bytes(colour(tuple(data[at:at + 3])))
        return canvas
    return recolour


# a zone's wet twins (wetSonic) of the donor's sonic costumes & sonic_art, emitted by emit(name, canvas, pivot)
def wet_twins(wet_sonic: WetPalette, donor, donor_names, sonic_art, emit):
    recolour, prefix, twins = wet_recolour(wet_sonic['water']), wet_sonic['prefix'], []
    for name in donor_names('sonic'):
        art = donor('sonic', name)
        source = read_png(art['bytes'])
        half = pixels(source['width'] >> 1, source['height'] >> 1)
        for y in range(half['height']):
            for x in range(half['width']):
                o, at = (y * 2 * source['width'] + x * 2) * 4, (y * half['width'] + x) * 4
                half['data'][at:at + 4] = source['data'][o:o + 4]
        twins.append(emit(prefix + name, recolour(half), {'x': art['center']['x'] / 2, 'y': art['center']['y'] / 2}))
    return [*twins, *wet_art_twins(wet_sonic, sonic_art, emit)]


# the wet twins of polish entries, each recoloured from its png under the wet name prefix
def wet_art_twins(palette: WetPalette, entries, emit):
    recolour = wet_recolour(palette['water'], palette.get('dry', SONIC_DRY_LINE))
    prefix = palette['prefix']
    return [emit(prefix + entry['name'], recolour(read_png((ROOT / entry['path']).read_bytes())), entry['pivot'])
            for entry in entries]


# stamp complementary screen-space clips at the drawn waterline, preserving the pose, pivot & rotation
def _waterline_stamp(view, prefix, dry_costume):
    surface_y = V.s3k_water_visual_y - V.camera_y
    half_height, half_width = view['height'] / 2, view['halfWidth']
    wet_costume = costume(join(prefix, block('looks_costumenumbername', {}, {'NUMBER_NAME': 'name'})))
    return [when(surface_y < 0 - half_height, [stamp()], else_=[
        dry_costume.set(block('looks_costumenumbername', {}, {'NUMBER_NAME': 'number'})),
        when(surface_y > half_height, [wet_costume, stamp()], else_=[
            clipping.box(0 - half_width, surface_y, half_width, half_height), stamp(), clipping.clear(),
            wet_costume,
            clipping.box(0 - half_width, 0 - half_height, half_width, surface_y), stamp(), clipping.clear(),
        ]),
        costume(dry_costume),
    ])]


# the act select's card top
ACT_CARD_TOP = 92
# the title card's ticks on screen, its slide in & out, and the tick its slide out starts
CARD_TICKS, CARD_IN, CARD_OUT = 130, 14, 12
CARD_HOLD = 121 - CARD_OUT
# the controls screen's rows: a key column (a key layout's shown entry by number, or the key itself) & the action
CONTROL_ROWS = [[0, 'MOVE'], [1, 'JUMP / HOMING ATTACK'], [2, 'BOOST'], [3, 'ROLL / STOMP'], [4, 'SPIN DASH (TAP TO REV)'],
                ['ENTER', 'PAUSE, THEN R RESTART / Q TITLE'], ['M', 'MUSIC ON / OFF'], ['O', 'OPTIONS']]
PAUSE_ROWS = ['RESUME', 'RESTART', 'OPTIONS', 'QUIT']
# a key cue's centre, its 28 px banner clear above the lives plate's top (y -136)
CUE_Y = -112
RANKS = ['S', 'A', 'B', 'C']
# the clear strip's emerald colours in game order
GEMS = [[80, 220, 100], [255, 214, 40], [80, 200, 255], [240, 90, 220], [230, 230, 240], [255, 70, 70], [70, 110, 255]]
# the results card's own digit clones, a row & a place each, so the hud keeps its numbers through the tally as S3K's does:
# the time bonus to the 9:59 clear's 100,000 (Obj_LevelResultsInit), the ring bonus to 999 rings' 99,900 & the total
# to their sum
RESULT_SLOTS = [*(['time', place] for place in range(6)), *(['ring', place] for place in range(5)),
                *(['total', place] for place in range(6))]
SHIELD_ANIMATIONS = ['fireShield', 'fireDash', 'lightningShield', 'bubbleShield', 'bubbleBounce']
# reverse-gravity shield frames w/o an equivalent catalog costume (lightning 18 reuses 4)
_SHIELD_YFLIP_FRAMES = (
    'hydro-polish-lightningShield-4', 'hydro-polish-bubbleShield-9', 'hydro-polish-bubbleShield-10',
    'hydro-polish-bubbleShield-11', 'hydro-polish-bubbleShield-12',
)
# &k acts that wrap vertically (manifest wrap: true): zone id -> wrapping act number
_WRAP_ACT = {'sky-sanctuary': 1, 'sandopolis': 2}
# the aura leads sonic's body along the tangent: 4 px keeps every boost & air-boost silhouette row at least 2.6 px inside
# its front arc
AURA_LEAD = 4
# the rejected code's glyph shake, by tick
CODE_SHAKE = [0, 6, -6, 4, -4, 2]
# the homing effects' shared record of the dash (see _PresentationBuilder._fx_update below)
FX_IDS = ['s3k_homing_fx_' + name for name in ['tick', 'homing', 'dashing', 'launch_x', 'launch_y', 'target_x', 'target_y',
                                                'dir', 'hit_age']]


def show():
    return block('looks_show')


def hide():
    return block('looks_hide')


def front():
    return block('looks_gotofrontback', {}, {'FRONT_BACK': 'front'})


def clone():
    return block('control_create_clone_of', {'CLONE_OPTION': '_myself_'})


def delete_clone():
    return block('control_delete_this_clone')


def ghost(value):
    return block('looks_seteffectto', {'VALUE': value}, {'EFFECT': 'GHOST'})


def brightness(value):
    return block('looks_seteffectto', {'VALUE': value}, {'EFFECT': 'BRIGHTNESS'})


def point_in_direction(direction):
    return block('motion_pointindirection', {'DIRECTION': direction})


# a layer move back past the n sprites drawn in front of this one
def layers_back(n):
    return block('looks_goforwardbackwardlayers', {'NUM': n}, {'FORWARD_BACKWARD': 'backward'})


# a results digit's screen x by its place (0 is the units)
def results_digit_x(place):
    return sub(RESULTS_CARD['unitsX'] - RESULTS_CARD['width'] // 2, place * 13)


# the results card is up (play or pause in the locked results state) or the clear screen holds it
def results_shown():
    locked = V.s3k_transition_state.eq(2) & (V.s3k_transition_lock > 0)
    return ((V.mode.eq('play') | V.mode.eq('pause')) & locked) | V.mode.eq('clear')


# t of the way from colour a to b, channel by channel; a channel b lacks (its alpha) blends toward 255
def mix(a, b, t):
    return [js_round(c + ((b[i] if i < len(b) and b[i] is not None else 255) - c) * t) for i, c in enumerate(a)]


# a fill paint blending from colour start at x0 to end at x1; a column's colour is the same all the way down, so each
# is mixed once
def across(x0, x1, start, end):
    colors = {}

    def paint(x, y=None):
        if x not in colors:
            colors[x] = mix(start, end, max(0, min(1, (x - x0) / max(1, x1 - x0))))
        return colors[x]

    return paint


# a fill paint blending from colour start at the top (y 0) to end at y height, scaled by reach; each row's colour is
# mixed once
def down(height, start, end, reach=1):
    colors = {}

    def paint(x, y):
        if y not in colors:
            colors[y] = mix(start, end, y / height * reach)
        return colors[y]

    return paint


# the source pixels a box-averaged resize covers along one axis: from the floor of i * step to the floor of the next
# box's start, at least one, clamped to the image
def _box(i, step, size):
    start = pymath.floor(i * step)
    return [min(p, size - 1) for p in range(start, max(start + 1, pymath.floor((i + 1) * step)))]


# a box-averaged resize keeps the thumbnails' detail without nearest-neighbour shimmer
def resized(image, width, height):
    canvas = pixels(width, height)
    source, out, source_width = image['data'], canvas['data'], image['width']
    columns = [_box(x, source_width / width, source_width) for x in range(width)]
    for y in range(height):
        rows = _box(y, image['height'] / height, image['height'])
        for x in range(width):
            sums, n = [0, 0, 0, 0], len(rows) * len(columns[x])
            for py in rows:
                for px in columns[x]:
                    o = (py * source_width + px) * 4
                    sums[0] += source[o]
                    sums[1] += source[o + 1]
                    sums[2] += source[o + 2]
                    sums[3] += source[o + 3]
            o = (y * width + x) * 4
            out[o:o + 4] = bytes(js_round(c / n) for c in sums)
    return canvas


# a box blur of radius, run twice across & down over the colour channels (alpha untouched), each pass reading the
# last's pixels w/ the edges clamped
# * the window sums are exact integers, so prefix sums give the js's per-pixel sums, and rounding sum / span half up
# is (2 * sum + span) // (2 * span) (the float quotient is never within an ulp of a half for an odd span)
def blurred(canvas, radius):
    width, height, data = canvas['width'], canvas['height'], canvas['data']
    span = 2 * radius + 1

    def blur_line(values):
        sums = list(accumulate([values[0]] * radius + list(values) + [values[-1]] * radius, initial=0))
        return bytes((2 * (sums[i + span] - sums[i]) + span) // (2 * span) for i in range(len(values)))

    for across_rows in (True, False, True, False):
        source = bytes(data)
        for c in range(3):
            if across_rows:
                for y in range(height):
                    start = y * width * 4 + c
                    data[start:start + width * 4:4] = blur_line(source[start:start + width * 4:4])
            else:
                for x in range(width):
                    data[x * 4 + c::width * 4] = blur_line(source[x * 4 + c::width * 4])
    return canvas


# the pixels' opaque bounds as a cropped canvas; a cropped overlay keeps its place, so its pivot is the uncropped
# canvas's centre
def cropped(canvas):
    width, height, data = canvas['width'], canvas['height'], canvas['data']
    alpha = bytes(data[3::4])
    x0, y0, x1, y1 = width, height, 0, 0
    for y in range(height):
        row = alpha[y * width:(y + 1) * width]
        if not row.strip(b'\0'):
            continue
        x0, y0 = min(x0, width - len(row.lstrip(b'\0'))), min(y0, y)
        x1, y1 = max(x1, len(row.rstrip(b'\0'))), max(y1, y + 1)
    crop = pixels(x1 - x0, y1 - y0)
    for y in range(y0, y1):
        crop['data'][(y - y0) * crop['width'] * 4:(y - y0 + 1) * crop['width'] * 4] = data[(y * width + x0) * 4:(y * width + x1) * 4]
    return crop, {'x': width / 2 - x0, 'y': height / 2 - y0}


# a menu tab: the pick is a yellow-orange slant w/ a white chip and ink text, the rest electric blue
def menu_tab(canvas, label, x, y, width, picked):
    if picked:
        canvas['slant'](x - 4, y, width + 30, 26, 0.45, across(x - 4, x + width + 38, YELLOW, ORANGE))
        canvas['slant'](x + width + 34, y, 10, 26, 0.45, WHITE)
        canvas['type'](label, x + 18, y + 6, scale=2, color=INK, lean=0.25, shadow=None)
    else:
        canvas['slant'](x, y, width, 26, 0.45, across(x, x + width + 12, [*ELEC, 235], [*BLUE, 200]))
        canvas['type'](label, x + 18, y + 6, scale=2, color=WHITE, lean=0.25)


# a key cue's slanted banner in the pause's colours: the key on a blue chip, then what it does
# * the width is even, so the centre pivot is a whole pixel & nearest sampling keeps every stroke
def cue_banner(key_text, action_text):
    probe, height, lean, pad, gap, chip_pad = pixels(1, 1), 28, 0.32, 22, 12, 8
    chip_width = probe['textWidth'](key_text, 2) + chip_pad * 2
    width = pad + chip_width + gap + probe['textWidth'](action_text, 2) + pad
    width += width % 2
    canvas, inset = pixels(width, height), js_round(height * lean)
    canvas['slant'](inset, 2, width - inset * 2, height - 4, lean, across(0, width, [*DEEP, 232], [*BLUE, 212]))
    canvas['slant'](inset, 2, 6, height - 4, lean, YELLOW)
    canvas['slant'](width - inset - 4, 2, 4, height - 4, lean, [*SKY, 190])
    canvas['slant'](pad, 5, chip_width, height - 10, 0.22, [*ELEC, 232])
    canvas['type'](key_text, pad + chip_pad, 7, scale=2, color=YELLOW, outline=INK, lean=0.18)
    canvas['type'](action_text, pad + chip_width + gap, 7, scale=2, color=WHITE, outline=INK, lean=0.18)
    return canvas


# the act select's card size on a view W wide; act_cards_bottom is the cards' bottom edge
def _act_card_size(W):
    return {'width': 170, 'height': 120, 'label': 110} if W < 640 else {'width': 250, 'height': 170, 'label': 150}


def act_cards_bottom(W):
    return ACT_CARD_TOP + _act_card_size(W)['height']


def _card_left(W, act, singleton):
    size = _act_card_size(W)
    width, height = size['width'], size['height']
    # the slant adds a quarter of the frame height at the top
    left = js_round((W - width - (height + 12) * 0.25) / 2)
    return left if singleton else left + (2 * act - 3) * (width + 40) // 2


# frame the supplied preview, omitting the act number when the zone has one public stage
def act_card(canvas, W, photo, act, is_picked, singleton=False):
    size = _act_card_size(W)
    width, height, label = size['width'], size['height'], size['label']
    top, narrow = ACT_CARD_TOP, W < 640
    x = _card_left(W, act, singleton)
    photo_width = width + pymath.ceil((height + 12) * 0.25)
    fit = max(photo_width / photo['width'], height / photo['height'])
    thumb = resized(photo, pymath.ceil(photo['width'] * fit), pymath.ceil(photo['height'] * fit))
    ox, oy = (thumb['width'] - photo_width) >> 1, (thumb['height'] - height) >> 1
    canvas['slant'](x - 6, top - 6, width + 12, height + 12, 0.25, YELLOW if is_picked else BLUE)

    def photo_pixel(px, py):
        o = (min(py - top + oy, thumb['height'] - 1) * thumb['width'] + min(px - x + ox, thumb['width'] - 1)) * 4
        return [*thumb['data'][o:o + 3], 255]

    canvas['slant'](x + 1.5, top, width, height, 0.25, photo_pixel)
    if singleton:
        return
    label_paint = across(x - 10, x + label + 6, YELLOW, ORANGE) if is_picked else across(x - 10, x + label + 6, ELEC, BLUE)
    canvas['slant'](x - 10, top + height - 30, label, 36, 0.45, label_paint)
    canvas['type']('ACT ' + str(act), x + 14, top + height - 22, scale=2 if narrow else 3, color=INK if is_picked else WHITE,
                   lean=0.3, shadow=None if is_picked else INK)


# a carried pose's branch for a zone's poses(polish, h): while obj_player_pose is `name` (or `test` holds) sonic's foot
# sits on the anchor & his body shifts sideways w/ the pose's facing, drawn in the polish animation `name`
def object_pose_branch(polish, h, name, test=None):
    test = V.obj_player_pose.eq(name) if test is None else test
    entries = h['poses'](polish['animations'][name])
    dx = h['sonicScale'] * h['median']([entry['width'] / 2 - entry['pivot']['x'] for entry in entries])
    lift = h['familyLift'](entries)
    angle, facing = 0, V.obj_player_pose_facing
    body_x = V.player_x
    if h.get('inverted'):
        # a half turn flips left and right too, so the opposite costume keeps his facing
        angle = super_forms.render_angle(0)
        lift, facing = lift * V.s3k_gravity, facing * V.s3k_gravity
    if dx:
        body_x = V.player_x + V.obj_player_pose_facing * dx
    return when(test, [
        V.sonic_render_angle.set(angle), h['footPosition'](angle), point_in_direction(90 - angle),
        V.sonic_body_x.set(body_x),
        V.sonic_body_y.set(V.player_y + lift),
        h['animationCostume']('sonic_anim_pose_' + name, polish['animations'][name], V.obj_player_pose_ticks, facing),
    ])


# place the carrier's lower glove over the passenger's glove, 25 art pixels above sonic's foot pivot
def carry_grip_position(place, facing, *, hand_x=6, hand_y=2.5):
    return place(V.player_x - V.camera_x - facing * hand_x * SONIC_SCALE,
                 V.player_y - V.camera_y - FOOT_DROP + (25 - hand_y) * SONIC_SCALE)


# a value's ?? fallback
def _otherwise(value, fallback):
    return fallback if value is None else value


# an animation's timeline: its per-tick costumes, else its right-facing frames, else its frames
def _frames(animation):
    return _otherwise(animation.get('timelineTicks'), _otherwise(animation.get('right'), animation.get('frames')))


# the middle of the sorted values, or the mean of the middle two
def median(values):
    ordered = sorted(values)
    middle = len(ordered) >> 1
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


# shields & player effects centre on sonic's drawn body: a pose whose opaque centre sits c source px
# above its foot pivot draws that centre SONIC_SCALE*c-FOOT_DROP above the player centre, along the surface normal
# * each costume family keeps one lift, so the shield holds steady through run cycles as in s3
def body_lift(centre):
    return centre * SONIC_SCALE - FOOT_DROP


# a poses entry's opaque centre above its foot pivot: polish & drop-dash crops are tight to their opaque pixels, so each
# image centre is its opaque centre
def centre_up(entry):
    return entry['pivot']['y'] - entry['height'] / 2


# a costume family's body lift from its poses entries' median opaque centre
def _family_lift(entries):
    return body_lift(median([centre_up(entry) for entry in entries]))


# entry maps each costume name to the item stored: the name, or for sonic its costume number
def _animation_lists(prefix, animation, entry=lambda name: name):
    lists = [list_(prefix + '_right', [entry(name) for name in _frames(animation)])]
    if js_truthy(animation.get('left')):
        lists.append(list_(prefix + '_left', [entry(name) for name in animation['left']]))
    return lists


# the 1-based frame index reporter of an animation's ticks
def _animation_index(animation, ticks):
    per_frame = 1 if js_truthy(animation.get('timelineTicks')) else animation['ticksPerFrame']
    return floor(div(ticks, per_frame)) % len(_frames(animation)) + 1


# the costume at index of prefix's _left list when facing left (sonic's facing by default), else of its _right list
def _facing_costume(prefix, index, facing=None):
    facing = V.facing if facing is None else facing
    return when(facing < 0, [costume(L[prefix + '_left'][index])], else_=[costume(L[prefix + '_right'][index])])


# the costume block of an animation's frame at ticks, by facing when it has left-facing art
def _animation_costume(prefix, animation, ticks, facing=None):
    index = _animation_index(animation, ticks)
    if js_truthy(animation.get('left')):
        return _facing_costume(prefix, index, facing)
    return costume(L[prefix + '_right'][index])


# each pair holds the same instant facing right, then left. the compact packer resolves the names to costume numbers
def _character_frames(animations):
    frames = []
    for name, animation in animations.items():
        animations[name] = {**animation, 'firstFrame': len(frames) + 1}
        right = animation['right']
        for pair in zip(right, animation.get('left') or right, strict=True):
            frames.extend(pair)
    return list_('mhz_character_frames', frames)


def character_frame(animation, index, facing):
    start = animation['firstFrame']
    if isinstance(facing, int):
        return costume(L.mhz_character_frames[start + int(facing < 0) + index * 2])
    return costume(L.mhz_character_frames[start + index * 2 + (facing < 0)])


# one-shot poses play through once and then hold their last frame
def _held_costume(prefix, animation, ticks, facing):
    last = len(animation['left'])
    return when(ticks < (last - 1) * animation['ticksPerFrame'], [_animation_costume(prefix, animation, ticks, facing)],
                else_=[_facing_costume(prefix, last, facing)])


def _set_lift(value):
    return V.sonic_body_lift.set(value)


def _screen_heading(canvas, title):
    canvas['type'](title, 30, 22, scale=4, color=WHITE, outline=INK, lean=0.3)


# a pause row's tab place & width
def _pause_tab(row):
    return [20 - row * 6, 110 + row * 38, 150]


# the ticks since the titleCard zone's card started
def _card_age():
    return V.stage_ticks - V.s3k_card_at


# the air dash's frames, after the fixed poses
DASH_FRAMES = ['roll1', 'roll2', 'roll3', 'roll4', 'battlespin1', 'uncurl2', 'uncurl3', 'uncurl4']


# count costume names numbered on from first
def _cycle(stem, first, count):
    return [stem + str(first + i) for i in range(count)]


# a family's right-facing names & their mirrored names
def _mirrored(right, left=lambda name: '<' + name):
    return {'right': right, 'left': [left(name) for name in right]}


# the costume of a sonic family's frame index
def _pose(family, index, facing=None):
    return _facing_costume('sonic_anim_' + family, index, facing)


def _boosting():
    return V.boost_active.eq(1) | (V.air_boost_ticks > 0)


# the jump highlight shows on sonic's airborne ball
def _ball_highlight():
    return (V.grounded.eq(0) & V.air_dash_ticks.eq(0) & V.obj_player_pose.eq('')
            & (V.player_pose.eq('jump') | V.player_pose.eq('homing')))


# each stamp starts from the boost tangent at full opacity
def _boost_reset():
    return [point_in_direction(90 - V.boost_effect_angle), ghost(0)]


def _shield_prefix(role, behind):
    return 's3k_' + role + '_' + ('rear' if behind else 'front')


def _rotation_style(style):
    return block('motion_setrotationstyle', {}, {'STYLE': style})


def _shield_elapsed():
    return 12 - V.s3k_shield_ticks


# vertical flip of a catalog png & its pivot for reverse-gravity shield art
def _flip_y_art(entry):
    image = read_png((ROOT / entry['path']).read_bytes())
    width, height, data = image['width'], image['height'], image['data']
    stride = width * 4
    flipped = b''.join(data[y * stride:(y + 1) * stride] for y in range(height - 1, -1, -1))
    return {'width': width, 'height': height, 'data': flipped}, {'x': entry['pivot']['x'], 'y': height - entry['pivot']['y']}


def _over_panel():
    return V.mode.eq('play') & (V.s3k_over > 0)


# an options row's value costume by the variable it shows
def _option_value(id):
    if id.endswith('_volume'):
        return costume(join('opt-', V[id]))
    if id == 'opt_keys':
        return costume(join('opt-keys-', V[id]))
    return when(V[id], [costume('opt-on')], else_=[costume('opt-off')])


def _sq(value):
    return mul(value, value)


# the homing effects' shared record of the dash (see _PresentationBuilder._fx_update)
def _fx(name):
    return V['s3k_homing_fx_' + name]


def _set_fx(name, value):
    return set_('s3k_homing_fx_' + name, value)


# a vector as a scratch heading; a zero x divides to +-infinity, whose atan is +-90
def _heading_of(x, y):
    return when(x < 0, [_set_fx('dir', 270 - math('atan', y / x))], else_=[_set_fx('dir', 90 - math('atan', y / x))])


def _trail_shape(art_prefix, scale, max_index, ghost_base):
    return [V.s3k_trail_art.set(art_prefix), V.s3k_trail_scale.set(scale), V.s3k_trail_max_index.set(max_index),
            V.s3k_trail_ghost_base.set(ghost_base)]


# each spark slot's row of four seeds in order: jitter x & y, then drift x & y
def _spark_table(slots):
    seed = 7

    def spark_seed():
        nonlocal seed
        seed = js_lcg_next(seed)
        return seed / 2147483648

    spark_table = []
    for _ in range(slots):
        row = [spark_seed() * 12 - 6, spark_seed() * 12 - 6, spark_seed() * 1.2 - 0.6, spark_seed() * 1.2 - 0.4]
        spark_table.append([js_round(n * 100) / 100 for n in row])
    return spark_table


class _PresentationBuilder:
    """The state create_presentation's steps share while they draw the shared art & build the shared sprites.

    Each art step emits its costumes in the archive's order and each later step reads what an earlier one set on the
    builder, so build runs them in a fixed sequence.
    """

    def __init__(self, zone: PresentationDescriptor, catalog, view, acts, lite, multi: MultiZone | None, standalone):
        self.zone, self.catalog, self.view, self.acts = zone, catalog, view, acts
        self.lite, self.multi, self.standalone = lite, multi, standalone
        self.both = len(acts) > 1
        maps = zone_maps(zone['id'])
        self.shown = sorted({entry['shown'] for entry in maps if entry['act'] in acts})
        self.last_shown = max(entry['shown'] for entry in maps)
        self.singleton = self.last_shown == 1
        self.picker = multi is not None or len(self.shown) > 1
        self.variant = any(entry['act'] != entry['shown'] for entry in maps if entry['act'] in acts)
        self.inverted = super_forms.inverted_zone(zone['id'])
        self.forms = super_forms.enabled(zone['id'])
        self.shield_moves = self.forms and zone['id'] != 'doomsday'
        wrap_act = _WRAP_ACT.get(zone['id'])
        self.wraps = wrap_act is not None and wrap_act in acts
        self.place, self.frame_ticks = placer(view), view['ticksPerFrame']
        # the ticks a drawn frame covers: fixed per profile, or the clock's count (0 to maxFrameTicks) when interpolated
        self.step_ticks = V.hfr_frame_ticks if view['interpolated'] else self.frame_ticks
        self.W, self.half = view['width'], view['halfWidth']
        self.narrow = self.W < 640
        self.assets = []
        # the playable characters (engine/player/characters.py)
        self.chars = characters_live(view)
        self.has_forms = self.forms or (multi is not None and any(super_forms.enabled(zone_id) for zone_id in multi['zones']))
        self.code_character = self.chars and not standalone and self.has_forms

    # shortest signed vertical offset across a wrapping &k act's seam (s3k_wrap_px is NEVER in non-wrapping acts)
    def _wrap_dy(self, dy):
        if not self.wraps:
            return dy
        return (dy + V.s3k_wrap_px / 2) % V.s3k_wrap_px - V.s3k_wrap_px / 2

    # the steps in archive order: the art in costume order, then the shared sprites, then the zone's world & effects
    def build(self, ui_root, donor, donor_names):
        self.ui_root, self.donor, self.donor_names = ui_root, donor, donor_names
        self._animations()
        self._lifts()
        self._effect_art()
        self._menu_base()
        self._title()
        if self.picker:
            self._act_select()
        self._controls()
        self._pause()
        self._menu_extras()
        self._results()
        self._title_cards()
        self._options()
        self._over_words()
        self._code_screen()
        self._clear_strip()
        self._key_columns()
        if self.chars:
            self._character_art()
        self.overlay = minimal_hud.Overlay(self.emit, self.half)
        self._lives_art()
        self._option_art()
        self._sonic_costumes()
        self._sonic_families()
        self._zone_poses()
        player_pose = self._player_pose()
        self._boost_effect()
        self._spin_dust()
        self.shield_targets = [self._shield_target(behind) for behind in (False, True)]
        self._particles()
        self._air()
        self._hud()
        self._boost_gauge()
        self._digits()
        self._sonic(player_pose)
        self.characters = self._characters() if self.chars else None
        self._menu()
        self._menu_front()
        self._code()
        self._lives()
        self._options_sprite()
        self._zone_world()
        homing_targets = [self._reticle(), self._trail(), self._impact(), *self._sparks()]
        return self._result(homing_targets)

    def has(self, act):
        return act in self.acts

    # a frame that spans several ticks advances per-tick render state once for each
    # * a receiver's repeat yields each pass, so an interpolated frame unrolls its most ticks behind guards
    def each_tick(self, body):
        view = self.view
        if view['interpolated']:
            return [when(self.step_ticks > k, [body]) for k in range(view['maxFrameTicks'])]
        return body if self.frame_ticks == 1 else repeat(self.frame_ticks, [body])

    # the polish catalog's animations, w/ every role the presentation & the zone draw
    def _animations(self):
        zone, catalog = self.zone, self.catalog
        # the advance drop-dash poses are shared by every zone: the build loads their catalog (assets/advance-spindash.json)
        # into catalog.spinDash, beside the engine catalog (assets/engine-catalog.json) in catalog.engine
        self.spin_dash_art = catalog.get('spinDash')
        polish = self.polish = catalog.get('polish')
        if polish is None or not js_truthy(polish.get('animations')):
            raise ValueError('The presentation requires the maintained polish asset catalog')
        self.animations = polish['animations']
        self.object_poses = _otherwise(zone.get('objectPoses'), [])
        self._character_poses()
        animations = self.animations
        # * death & push are the player catalog's last poses (sonic_art keeps their costumes after every other sonic frame)
        roles = [*self.object_poses, 'rushBoost', *_otherwise(zone.get('roles'), []), 'hurt', 'spinCharge', 'duck', 'lookUp',
                 'idleLoop', 'victory', 'death', 'push']
        for role in roles:
            if not js_truthy(animations.get(role)):
                raise ValueError('Missing animation role ' + role)
        self.hurt = animations['hurt']
        self.hurt_last = len(self.hurt['left'])
        self.spin_charge, self.duck, self.look_up = animations['spinCharge'], animations['duck'], animations['lookUp']
        self.idle_loop, self.idle_wait, self.victory = animations['idleLoop'], animations.get('idleWait'), animations['victory']
        self.death, self.push = animations['death'], animations['push']

    # sonic & his body effects (shields, boost aura, dust & particles) hide while a giant ring holds him, and once he is
    # past the view (s3k_dead 2), where a pause restart on the last life also puts him without the kill's clears; under
    # playerHold a held sonic (object_control $53 on mapping frame 0, which is blank) hides too; rec is player 1's
    def player_shown(self, rec=P1):
        shown = rec.s3k_ring_hold.eq(0) & (rec.s3k_dead < 2)
        return shown & rec.s3k_player_hold.eq(0) if self.zone.get('playerHold') else shown

    # the invulnerability blink, 4 ticks off in 8; the knockback arc holds it at its full count, so it waits for the
    # landing
    def blink(self, rec=P1):
        blink = (rec.invulnerable_ticks > 0) & (rec.invulnerable_ticks % 8 < 4) & ~rec.hurt_active
        return blink & ~V.opt_flash if self.forms else blink

    # the polish sonic entry by costume name
    def art(self, name):
        return next((entry for entry in [*self.polish['sonic'], *self.extra_art] if entry['name'] == name), None)

    # a characters build's sonic poses (the tails assist's carried pose, the characters catalog's sonic section): each
    # joins the animations w/ its art after every other sonic costume, and the object poses where the zone lacks it
    # * it replaces a zone's pixel-identical pose of that name, so a multi-zone project's zones number sonic alike
    def _character_poses(self):
        self.extra_art, self.extra_poses = [], []
        if not self.chars:
            return
        extra = self.polish['characterPoses']
        added = extra['animations']
        names = {name for animation in added.values() for name in [*animation['left'], *animation['right']]}
        self.animations = {**self.animations, **added}
        self.polish = {**self.polish, 'animations': self.animations}
        self.extra_art = [entry for entry in extra['costumes'] if entry['name'] in names]
        self.extra_poses = [name for name in extra['animations'] if name not in self.object_poses]
        self.object_poses = [*self.object_poses, *self.extra_poses]

    # an animation's distinct poses' polish entries
    def poses(self, animation):
        return [self.art(name) for name in ordered_unique(animation['right'])]

    # each costume family's body lift
    def _lifts(self):
        poses = self.poses
        # campaign costumes come from the preserved archive, so their median opaque centres above the feet were measured
        # in the compiled build
        campaign_centres = read_table('assets/tables/engine-presentation-stage.json', 'campaign_centres', dict, 9)
        lift = self.lift = {family: body_lift(centre) for family, centre in campaign_centres.items()}
        lift.update({
            'idleLoop': _family_lift(poses(self.idle_loop)), 'duck': _family_lift(poses(self.duck)),
            'lookUp': _family_lift(poses(self.look_up)), 'spinCharge': _family_lift(poses(self.spin_charge)),
            'victory': _family_lift(poses(self.victory)), 'death': _family_lift(poses(self.death)),
            'push': _family_lift(poses(self.push)), 'dropBall': _family_lift(self.spin_dash_art['frames']),
        })
        # the wait sits down over its first seven poses, then reclines; its thought bubble is not body, so the reclined
        # poses set the lie
        if js_truthy(self.idle_wait):
            lift.update({'waitSit': _family_lift(poses(self.idle_wait)[:7]),
                         'waitLie': _family_lift(poses(self.idle_wait)[7:14])})

    # the tumble plays once from the hit, facing the hazard as it throws sonic away, then holds its last pose until
    # landing
    def hurt_render(self):
        hurt, hurt_last = self.hurt, self.hurt_last
        return when(V.s3k_hurt_ticks < (hurt_last - 1) * hurt['ticksPerFrame'], [
            _animation_costume('sonic_anim_hurt', hurt, V.s3k_hurt_ticks, self._sonic_facing(V.s3k_hurt_facing)),
            _set_lift(L.s3k_hurt_lift[_animation_index(hurt, V.s3k_hurt_ticks)]),
        ], else_=[
            _facing_costume('sonic_anim_hurt', hurt_last, self._sonic_facing(V.s3k_hurt_facing)), _set_lift(L.s3k_hurt_lift[hurt_last]),
        ])

    # a pivot is in the png's own pixels, whatever its bitmap resolution; the build writes bytes to path, & the sha pins
    # them
    def emit(self, name, canvas, pivot=None, bitmap_resolution=1):
        if pivot is None:
            pivot = {'x': canvas['width'] / 2, 'y': canvas['height'] / 2}
        data = png(canvas)
        entry = {'name': name, 'path': node_resolve(self.ui_root, name + '.png'), 'bytes': data, 'width': canvas['width'],
                 'height': canvas['height'], 'pivot': pivot, 'bitmapResolution': bitmap_resolution,
                 'sha256': hashlib.sha256(data).hexdigest()}
        self.assets.append(entry)
        return entry

    def fx_emit(self, name, canvas, pivot=None):
        return self.emit(name, canvas, pivot, FX_RESOLUTION)

    # the blank costume & the player effects' art
    def _effect_art(self):
        emit, fx_emit, frame_ticks, view = self.emit, self.fx_emit, self.frame_ticks, self.view
        self.blank = emit(BLANK_COSTUME, pixels(1, 1))
        # ! the effects keep their full canvases: they draw at fractional places, where a cropped quad breaks nearest
        # sampling's edge ties differently (it shows on the reticle, impact, jump highlight & boost rings)
        self.jump_highlights = [emit('hydro-jump-highlight-' + str(frame), jump_highlight(frame)) for frame in range(4)]
        # the lock ring closes in 5 drawn sizes of 2 ticks, flashes over 8 in 2-tick frames, then its pointers bob 1 px
        # every 8 ticks
        close_turns = [0.75, 0.45, 0.2, 0.06, 0]
        self.reticle_frames = [
            emit('hydro-homing-ring', homing_reticle()), emit('hydro-homing-ring-bob', homing_reticle(bob=1)),
            *(emit('hydro-homing-ring-close-' + str(i), homing_reticle(radius=radius, turn=close_turns[i] * pymath.pi / 2))
              for i, radius in enumerate([31, 25, 20, 17, 15])),
            *(emit('hydro-homing-ring-flash-' + str(flash), homing_reticle(flash=flash)) for flash in range(4)),
        ]
        # the beam grows one costume per rendered frame of a 16 px/tick dash, up to 128 px; the untargeted air dash has
        # its own narrower beam drawn at 70% of those lengths, at most ~45 px
        # * every frame_ticks divides 8, so the frame count is exact
        trail_step = self.trail_step = 16 * frame_ticks
        trail_lengths = self.trail_lengths = [(i + 1) * trail_step for i in range(128 // trail_step)]
        dash_scale = self.dash_scale = 0.7
        self.dash_max_index = max(1, pymath.floor(48 / (trail_step * dash_scale)))

        def beam(name, length, half):
            return emit(name, homing_trail(length, half), {'x': length, 'y': half + 1})

        self.trail_frames = [
            *(beam('hydro-homing-trail-' + str(i + 1), length, 14) for i, length in enumerate(trail_lengths)),
            *(beam('hydro-homing-dash-' + str(i + 1), js_round(length * dash_scale), 10)
              for i, length in enumerate(trail_lengths[:self.dash_max_index])),
        ]
        self.impact_frames = [fx_emit('hydro-homing-impact-' + str(frame), homing_impact(frame / 5)) for frame in range(5)]
        # the lighter art (scratch.mit.edu's site tier) skips the spark clones
        self.spark_slots = 0 if self.lite else 12
        self.spark_frames = [fx_emit('hydro-homing-spark-' + str(frame), homing_spark(3.2 * (1 - frame / 4) + 0.6))
                             for frame in range(4)] if self.spark_slots else []
        self.boost_ring_art = [emit(f'hydro-boost-ring-{ring}-{frame}', boost_ring(r['scale'], frame))
                               for ring, r in enumerate(boost_rings) for frame in range(len(boost_ring_frames))]
        # each streak image pivots on its top-left pixel, so a stamp sits at its run's left column & row
        self.speed_line_stamp = speed_line_stamps(view['width'], view['height'])
        self.speed_line_art = [emit('hydro-speed-streak-' + str(i), canvas, {'x': 0, 'y': 0})
                               for i, canvas in enumerate(self.speed_line_stamp['streaks'])]

    # the "modern boost" menus: slanted blue tabs w/ a yellow pick, italic outlined type & a big sonic, all baked per
    # state so no menu needs a clone; scratch.mit.edu's lighter art swaps the blurred stage backdrop for a plain gradient
    def _menu_base(self):
        W, zone = self.W, self.zone
        self.animated_title = not self.lite or js_truthy(self.standalone)
        # a missing name reads as js concatenates undefined
        self.zone_title = (js_string(zone['titleCardName']) if 'titleCardName' in zone else 'undefined') + ' ZONE'
        # styled widths don't depend on the canvas, so one 1 px probe measures them all
        self.probe = pixels(1, 1)
        self.full_view = [[0, 0], [W, 0], [W, 360], [0, 360]]
        # each act's start png, decoded once (the js reads it again for every card)
        self.shots = {}
        self.backdrop_pixels = self._backdrop_art()['data']
        # the media import re-encodes every costume at about its raw pixel cost, so each screen's static art is one
        # costume on the menu sprite and only its picked state varies, as small overlays cropped to their pixels on the
        # front sprite
        self.menu_art, self.front_art = [], []

    def shot(self, act):
        if act not in self.shots:
            self.shots[act] = read_png(Path(self.zone['menuShot'](act)).read_bytes())
        return self.shots[act]

    # the act 1 waterfall, cover-cropped to the view, blurred & tinted, w/ speed streaks; scratch gets the gradient alone
    def _backdrop_art(self):
        W = self.W
        canvas = pixels(W, 360)
        if self.lite:
            canvas['fill'](self.full_view, down(360, DEEP, BLUE, 0.6))
        else:
            photo = self.shot(1)
            scale = max(360 / photo['height'], W / photo['width'])
            scaled = resized(photo, js_round(photo['width'] * scale), js_round(photo['height'] * scale))
            crop, top = (scaled['width'] - W) >> 1, (scaled['height'] - 360) >> 1
            for y in range(360):
                start = ((y + top) * scaled['width'] + crop) * 4
                canvas['data'][y * W * 4:(y + 1) * W * 4] = scaled['data'][start:start + W * 4]
            blurred(canvas, 2)
            canvas['fill'](self.full_view, [*DEEP, 170])
        for i, (y, width, alpha) in enumerate([[40, 300, 40], [96, 520, 26], [210, 380, 34], [300, 460, 22], [330, 220, 40]]):
            canvas['slant'](W - min(width, W - 40) - (i * 37) % 120, y, min(width, W - 40), 3, 2, [*SKY, alpha])
        return canvas

    # a fresh canvas of the backdrop's pixels
    def backdrop(self):
        canvas = pixels(self.W, 360)
        canvas['data'][:] = self.backdrop_pixels
        return canvas

    def footer(self, canvas, hint):
        canvas['type'](hint, self.W - 18, 340, color=SKY, lean=0.3, align='right')

    def menu_emit(self, name, canvas, pivot=None):
        entry = self.emit(name, canvas, pivot)
        self.menu_art.append(entry)
        return entry

    def front_emit(self, name, canvas):
        crop, pivot = cropped(canvas)
        entry = self.emit(name, crop, pivot)
        self.front_art.append(entry)
        return entry

    # the title: the wordmark on a band, sonic sprinting at the right, and the rows as tabs
    def _title(self):
        W, narrow = self.W, self.narrow
        self.title_rows = [TITLE_LABELS[id] for id in title_rows_for(self.picker, self.zone.get('id'), self.standalone,
                                                                     self.multi)]
        # five rows close up to keep the last clear of the footer
        self.title_pitch = 30 if len(self.title_rows) > 4 else 34
        # the title's sonic runs the preserved sa3 boost sprint, each frame pivoting on his feet at title_feet; the sa3
        # art is drawn at twice the stage resolution, so every other pixel is one stage pixel, shown title_scale times
        # larger
        self.title_scale = 4 if narrow else 5
        self.title_feet = [W - 130, 188] if narrow else [W - 180, 230]
        self.title_sprint = [self._sprint_frame(k) for k in range(8)]
        self.title_canvas = self._title_art(True)
        self.menu_emit('hydro-title', self.title_canvas)
        if self.animated_title:
            for k, (pose_canvas, pivot) in enumerate(self.title_sprint):
                self.menu_emit('hydro-title-sonic-' + str(k + 1), pose_canvas, pivot)
        for row in range(len(self.title_rows) - 1):
            self.title_pick(row)

    # the CHARACTER row's tab, after every older row at their pitch, its unpicked overlay per mode on the menu sprite (stamped
    # over the title's art) & its pick per mode on the front sprite, each after every older costume so those keep their
    # numbers
    def _character_art(self):
        row = len(self.title_rows)
        x, y, width = self.title_tab(row)
        width = max(width, *(self.probe['styledWidth'](label, 2, 0.25) + 40 for label in MODE_LABELS))
        for mode, label in enumerate(MODE_LABELS):
            canvas = pixels(self.W, 360)
            menu_tab(canvas, label, x, y, width, False)
            crop, pivot = cropped(canvas)
            self.menu_emit('hydro-title-char-' + str(mode + 1), crop, pivot)
        for mode, label in enumerate(MODE_LABELS):
            canvas = pixels(self.W, 360)
            menu_tab(canvas, label, x, y, width, True)
            canvas['type']('LEFT / RIGHT', x + width + 54, y + 9, color=SKY, lean=0.3)
            self.front_emit('hydro-title-char-pick-' + str(mode + 1), canvas)
        if self.code_character:
            self._password_character()

    def _password_character(self):
        canvas = self.backdrop()
        _screen_heading(canvas, 'ENTER CODE')
        canvas['type']('CHARACTER', self.half, 113, scale=3, color=SKY, lean=0.3, align='center')
        self.footer(canvas, 'LEFT / RIGHT SELECT   Z CONFIRM   X BACK')
        self.menu_emit('hydro-code-character', canvas)
        for mode, label in enumerate(MODE_LABELS, 1):
            pick = pixels(self.W, 360)
            pick['slant'](self.half - 159, 160, 300, 40, 0.45, YELLOW)
            pick['type'](label, self.half, 170, scale=3, color=INK, lean=0.25, align='center', shadow=None)
            self.front_emit('hydro-code-character-' + str(mode), pick)

    # a title row's tab place & width
    def title_tab(self, row):
        return [34 + row * 10, (158 if len(self.title_rows) > 4 else 170) + row * self.title_pitch, 190]

    # the sprint's frame k at title_scale & its pivot
    def _sprint_frame(self, k):
        title_scale = self.title_scale
        costume_art = self.donor('sonic', 'sprintnew-' + str(k))
        source, center = read_png(costume_art['bytes']), costume_art['center']
        art_pixels = pixels(source['width'] >> 1, source['height'] >> 1)
        for y in range(art_pixels['height']):
            for x in range(art_pixels['width']):
                o, at = (y * 2 * source['width'] + x * 2) * 4, (y * art_pixels['width'] + x) * 4
                art_pixels['data'][at:at + 4] = source['data'][o:o + 4]
        canvas = pixels(art_pixels['width'] * title_scale, art_pixels['height'] * title_scale)
        canvas['blit'](art_pixels, 0, 0, title_scale)
        return canvas, {'x': js_shr(center['x'], 1) * title_scale, 'y': js_shr(center['y'], 1) * title_scale}

    # full adds a still title's baked sonic, the tabs & the footer to the band & wordmark; the code screen covers them
    # w/ the bare art
    def _title_art(self, full):
        W, title_feet = self.W, self.title_feet
        canvas = self.backdrop()
        canvas['fill']([[0, 18], [W, 0], [W, 120], [0, 150]], down(150, [*BLUE, 230], [*DEEP, 120]))
        # scratch's lighter build holds one stride in the art; an animated title's menu sprite shows the cycle over the
        # stamped one
        if full and not self.animated_title:
            pose_canvas, pivot = self.title_sprint[3]
            canvas['blit'](pose_canvas, title_feet[0] - pivot['x'], title_feet[1] - pivot['y'])
        canvas['type']('MODERN', 34, 30, scale=5, color=WHITE, outline=INK, lean=0.3)
        canvas['type']('SONIC', 34, 70, scale=6, color=SKY, outline=INK, lean=0.3)
        canvas['type']('IN SONIC 3 & KNUCKLES', 38, 122, color=YELLOW, lean=0.3)
        if full:
            for row, label in enumerate(self.title_rows):
                menu_tab(canvas, label, *self.title_tab(row), False)
            self.footer(canvas, 'UP / DOWN SELECT   Z CONFIRM')
        return canvas

    # * the last row's pick joins the front art after every older overlay, so those keep their costume numbers
    def title_pick(self, row):
        canvas = pixels(self.W, 360)
        menu_tab(canvas, self.title_rows[row], *self.title_tab(row), True)
        self.front_emit('hydro-title-pick-' + str(row + 1), canvas)

    # act select: one slanted card per act w/ a thumbnail of its start; the pick's overlay redraws its card framed in
    # yellow
    def _act_select(self):
        W = self.W

        def card(canvas, act, is_picked):
            act_card(canvas, W, self.shot(act), act, is_picked)

        canvas = self.backdrop()
        if self.multi is not None:
            _screen_heading(canvas, 'ZONE SELECT')
            self.footer(canvas, 'UP / DOWN ZONE   LEFT / RIGHT ACT   Z START   X BACK')
            self.menu_emit('hydro-acts', canvas)
            return
        _screen_heading(canvas, 'ACT SELECT')
        for act in (1, 2):
            card(canvas, act, False)
        canvas['type'](self.zone_title, 50, act_cards_bottom(W) + 38, scale=2, color=SKY, lean=0.3)
        self.footer(canvas, 'LEFT / RIGHT SELECT   Z START   X BACK')
        self.menu_emit('hydro-acts', canvas)
        for act in (1, 2):
            pick = pixels(W, 360)
            card(pick, act, True)
            self.front_emit('hydro-acts-pick-' + str(act), pick)

    # controls: the old title's keys, key in yellow, action in white; the static art holds the actions & the chosen
    # layout's key column is a front overlay (its first five rows are gameplay keys, the last the spin dash's down +
    # jump); the pause row names r & q, turbowarp adds the gamepad's line & ten rows close up to clear the footer
    def _controls(self):
        W = self.W
        self.key_layouts = [key_names(layout) for layout in KEY_LAYOUTS]
        rows = CONTROL_ROWS
        if self.view.get('mhzCharacters') or self.has_forms:
            for names in self.key_layouts:
                names['shown'] += [names['up'] + ' + ' + names['jump'], names['up'] + ' / ' + names['down']]
            rows = [
                [0, 'MOVE'], [1, 'JUMP, THEN HOMING / FLY / GLIDE'], [2, 'SONIC BOOST'],
                [3, 'ROLL / STOMP'], [4, 'SPIN DASH / DROP FROM TAILS'],
                [5, 'CALL TAILS IN AIR'], [6, 'CLIMB / RISE OR DESCEND WITH TAILS'],
                *CONTROL_ROWS[5:],
            ]
            if self.has_forms:
                for names in self.key_layouts:
                    names['shown'].append(names['jump'] + ' + ' + names['boost'])
                rows.insert(3, [7, 'SUPER IN AIR / 7 EMERALDS + 50 RINGS'])
        self.control_rows = [
            *rows,
            *([['F', 'SMOOTH MOTION ON / OFF']] if self.view['interpolated'] else []),
            *([['PAD', OPTION_TEXT['opt_pad'][1]]] if self.view['gamepad'] else []),
        ]
        canvas = self.backdrop()
        _screen_heading(canvas, 'CONTROLS')
        for row, (_, action) in enumerate(self.control_rows):
            y = self.control_y(row)
            height = 19 if len(self.control_rows) > 11 else 22
            canvas['slant'](36, y, W - 110, height, 0.45, across(36, W - 60, [*BLUE, 190], [*DEEP, 110]))
            canvas['type'](action, 136 if self.narrow else 170, y + 7, color=WHITE, lean=0.3)
        self.footer(canvas, 'Z / X BACK')
        self.menu_emit('hydro-controls', canvas)

    def control_y(self, row):
        pitch = 26 if len(self.control_rows) > 9 else 28
        if self.has_forms:
            pitch = min(pitch, 238 // (len(self.control_rows) - 1))
        return 78 + row * pitch

    # pause: the live view dims under a slanted panel that slides in from the left, its picked tab sliding w/ it
    def _pause(self):
        W = self.W
        canvas, pause_edge = pixels(W, 360), 250 if self.narrow else 300
        canvas['fill'](self.full_view, [*DEEP, 90])
        canvas['fill']([[0, 0], [pause_edge, 0], [pause_edge - 100, 360], [0, 360]],
                       across(0, pause_edge, [*DEEP, 235], [*BLUE, 200]))
        canvas['fill']([[pause_edge, 0], [pause_edge + 10, 0], [pause_edge - 90, 360], [pause_edge - 100, 360]], YELLOW)
        canvas['type']('PAUSE', 24, 34, scale=5, color=WHITE, outline=INK, lean=0.3)
        for row, label in enumerate(PAUSE_ROWS):
            menu_tab(canvas, label, *_pause_tab(row), False)
        canvas['type'](self.zone_title, 24, 306, color=SKY, lean=0.3)
        canvas['type']('Z SELECT   ENTER RESUME', 24, 320, color=WHITE, lean=0.3)
        # the restart row & its r shortcut both cost a life (engine/game.py _pause_menu)
        canvas['type']('R RESTART -1 LIFE', 24, 334, color=YELLOW, lean=0.3)
        self.menu_emit('hydro-pause', canvas)
        for row, label in enumerate(PAUSE_ROWS):
            canvas = pixels(W, 360)
            menu_tab(canvas, label, *_pause_tab(row), True)
            self.front_emit('hydro-pause-pick-' + str(row + 1), canvas)
        # the slide's x per tick since the pause opened, easing out over PAUSE_SLIDE_TICKS; scratch's lighter build snaps
        # * a float unary minus, as js negates: the last tick's 0 is -0
        self.pause_slide = [-float(js_round(W * (1 - k / PAUSE_SLIDE_TICKS) ** 3)) for k in range(PAUSE_SLIDE_TICKS + 1)]
        self.pause_x = 0 if self.lite else L.s3k_pause_slide[V.menu_anim + 1]

    # a zone's key cue: its banner joins the menu sprite's art, drawn at that sprite's resolution 2 & doubled size
    def cue_emit(self, name, key_text, action_text):
        self.menu_emit(name, cue_banner(key_text, action_text))

    # pick is the block that switches to the cue's costume
    def show_cue(self, pick):
        return [pick, go(0, CUE_Y), show(), front()]

    # the zone's menuExtras: the menu sprite's first blocks, whose art joins the menu's after the pause's
    def _menu_extras(self):
        menu_extras_hook = self.zone.get('menuExtras')
        self.menu_extras = _otherwise(menu_extras_hook(cue_emit=self.cue_emit, show_cue=self.show_cue)
                                      if menu_extras_hook is not None else None, [])

    # Obj_LevelResults over the live stage: slanted bonus bars whose values are the results digit clones, and a faint
    # ring the rank overlay fills once the tally empties; the clear screen's overlay adds the prompt
    def _results(self):
        multi = self.multi
        rank_x, rank_y = RESULTS_CARD['width'] - 70, 96
        for act in self.shown:
            card = pixels(RESULTS_CARD['width'], RESULTS_CARD['height'])
            card['fill']([[30, 0], [card['width'], 0], [card['width'] - 30, card['height']], [0, card['height']]],
                         [*DEEP, 170])
            text = 'ZONE CLEAR!' if self.singleton else 'ACT ' + str(act) + ' CLEAR!'
            card['type'](text, 24, 12, scale=3, color=WHITE, outline=INK, lean=0.3)
            for i, (label, top) in enumerate(RESULTS_ROWS):
                x = 20 - i * 6
                card['slant'](x, top - 7, 280, 28, 0.45, across(x, x + 292, [*BLUE, 240], [*DEEP, 180]))
                card['slant'](x, top - 7, 6, 28, 0.45, SKY)
                card['type'](label, x + 20, top, scale=2, color=SKY, lean=0.3)
            card['disc'](rank_x, rank_y, 56, [*SKY, 40])
            self.menu_emit('hydro-results-' + str(act), card)
        # * only the build's last act reaches the clear screen by the engine's own flow; a two-act build switches acts
        # after act 1's results, so a zone ending act 1 in the clear panel gets the card w/o a prompt & draws its own
        successor = BY_ID[self.zone['id']]['successor']
        continues = multi is not None and successor in multi['zones']
        if self.last_shown in self.shown:
            prompt_text = 'Z NEXT ZONE   Q TITLE' if continues else 'Z / Q  TITLE'
        else:
            prompt_text = 'Z PLAY AGAIN   Q TITLE'
        for i, letter in enumerate(RANKS):
            for prompt in (False, True):
                card = pixels(RESULTS_CARD['width'], RESULTS_CARD['height'])
                card['disc'](rank_x, rank_y, 56, YELLOW)
                card['disc'](rank_x, rank_y, 48, INK)
                card['type'](letter, rank_x, rank_y - 36, scale=10, color=YELLOW, lean=0.3, align='center')
                card['type']('RANK', rank_x, rank_y + 60, scale=2, color=WHITE, outline=INK, align='center')
                if prompt:
                    card['type'](prompt_text, card['width'] - 40, card['height'] - 16, color=YELLOW, lean=0.3,
                                 align='right')
                self.front_emit('hydro-rank-' + str(i + 1) + ('-p' if prompt else ''), card)

    # the in-level title card (Obj_TitleCard after loc_2CFD4): act 2's ribbon slides in from the right, holds & leaves
    # left at the act switch (only a two-act build has it); a multi-zone entry shows the entered act's card CARD_TICKS,
    # titleCard at a tick the zone picks (AIZ's loc_61F22). act 1's card joins the menu art last, so others keep numbers
    # * a titleCard zone draws only its own card, so in the multi-zone project the entry's card never covers its opening
    def _title_cards(self):
        self.card_slide = [self._card_slide_x(k) for k in range(CARD_TICKS)]
        if self.both and not self.singleton:
            self.menu_emit('hydro-title-card-2', self.title_card(2))

    # * a float unary minus on the slide out, as js negates: its first ticks round to -0
    def _card_slide_x(self, k):
        W = self.W
        if k < CARD_IN:
            return js_round(W * (1 - k / CARD_IN) ** 3)
        if k < CARD_HOLD:
            return 0
        return -float(js_round(W * min(1, (k - CARD_HOLD + 1) / CARD_OUT) ** 3))

    # act's in-level title card art
    def title_card(self, act):
        W, narrow = self.W, self.narrow
        canvas, ring = pixels(W, 170), W - 95
        canvas['fill']([[0, 30], [W, 0], [W, 110], [0, 150]], across(0, W, [*BLUE, 240], [*DEEP, 230]))
        canvas['fill']([[0, 150], [W, 110], [W, 118], [0, 158]], YELLOW)
        title = self.zone['titleCardName']
        scale = 5 if narrow else 6
        limit = W - 60 if self.singleton else ring - 110
        while self.forms and scale > 1 and canvas['styledWidth'](title, scale, 0.3) > limit:
            scale -= 1
        canvas['type'](title, 40, 48, scale=scale, color=WHITE, outline=INK, lean=0.3)
        canvas['type']('ZONE', 44, 92 if narrow else 98, scale=2, color=SKY, lean=0.3)
        if self.singleton:
            return canvas
        canvas['disc'](ring, 75, 55, YELLOW)
        canvas['disc'](ring, 75, 47, INK)
        canvas['type']('ACT', ring, 42, scale=2, color=WHITE, align='center')
        canvas['type'](str(act), ring, 64, scale=7, color=YELLOW, lean=0.2, align='center')
        return canvas

    # options: each row's label & value share a slanted bar; the picked row's overlay lights its label end and writes its
    # description below, clear of the value clones that draw from their left edge at value_x
    # * a dead row (engine/presentation/menus.py option_live) is greyed w/ the build that has it: smooth motion the display-rate
    # build, the gamepad turbowarp
    def _options(self):
        for id in OPTION_ROWS:
            if id not in OPTION_TEXT:
                raise ValueError('The option row ' + id + ' has no label')
        self.option_labels = [OPTION_TEXT[id][0] for id in OPTION_ROWS]
        self.option_notes = [OPTION_TEXT[id][1] for id in OPTION_ROWS]
        self.option_values = [id if option_live(id, self.view) else None for id in OPTION_ROWS]
        self.live_rows = [i + 1 for i, id in enumerate(self.option_values) if id]
        self.option_clones = len(self.live_rows)
        # fit seven game rows and four audio rows above the note bar
        self.audio_first = OPTION_ROWS.index('music_volume')
        self.value_x = 250 if self.narrow else 400
        # labels & notes are 2x like the title tabs; the 4:3 view keeps the notes 1x when the longest won't fit its bar
        widest = max(self.probe['styledWidth'](note, 2, 0.3) for note in self.option_notes)
        self.note_scale = 2 if 48 + widest <= self.W - 20 else 1
        self._options_art()
        # * the gamepad's pick joins the front art after every other overlay (see _key_columns), so the older overlays
        # keep their costume numbers
        self.pad_row = OPTION_ROWS.index('opt_pad')
        for row in self.live_rows:
            if row != self.pad_row + 1:
                self.option_pick(row - 1)
        self.title_pick(len(self.title_rows) - 1)

    def option_top(self, row):
        return 74 + row * 18 + (0 if row < self.audio_first else 22)

    # the options screen's static art: the group headings & every row's bar & label, a dead row's w/ its reason
    def _options_art(self):
        W, lite, option_top = self.W, self.lite, self.option_top
        canvas = self.backdrop()
        _screen_heading(canvas, 'OPTIONS')
        for name, y in [['GAME', option_top(0) - 22], ['AUDIO', option_top(self.audio_first) - 22]]:
            canvas['slant'](36, y, 110, 18, 0.45, across(36, 154, BLUE, DEEP))
            canvas['type'](name, 58, y + 2, scale=2, color=WHITE, lean=0.3)
        for row, label in enumerate(self.option_labels):
            y, greyed = option_top(row), not self.option_values[row]
            canvas['slant'](36, y, W - 110, 18, 0.45, across(36, W - 66, [*BLUE, 170], [*DEEP, 120]))
            canvas['type'](label, 60, y + 2, scale=2, color=DIM if greyed else WHITE, lean=0.3)
            if greyed:
                reason = 'DISPLAY-RATE BUILD ONLY' if OPTION_ROWS[row] == 'hfr_smooth' and not lite else 'TURBOWARP ONLY'
                canvas['type'](reason, self.value_x, y + 6, color=DIM, lean=0.3)
        if lite:
            canvas['type']('FULL VERSION ON TURBOWARP', 30, 326, color=YELLOW, lean=0.3)
        self.footer(canvas, 'UP / DOWN SELECT   LEFT / RIGHT CHANGE   X BACK')
        self.menu_emit('hydro-options', canvas)

    # the picked options row's overlay
    def option_pick(self, row):
        note_scale = self.note_scale
        canvas, y, light = pixels(self.W, 360), self.option_top(row), self.value_x - 60
        canvas['slant'](36, y, light, 18, 0.45, across(36, 36 + light, ELEC, BLUE))
        canvas['slant'](26, y, 8, 18, 0.45, YELLOW)
        canvas['type'](self.option_labels[row], 60, y + 2, scale=2, color=YELLOW, lean=0.3)
        note = self.option_notes[row]
        canvas['slant'](30, 296, canvas['styledWidth'](note, note_scale, 0.3) + 40, 22, 0.45, [*DEEP, 200])
        canvas['type'](note, 48, 300 if note_scale == 2 else 303, scale=note_scale, color=WHITE, lean=0.3)
        self.front_emit('hydro-options-pick-' + str(row + 1), canvas)

    # GAME / TIME OVER (Obj_GameOver's words): the first word, on the menu sprite, pivots 6 px past its right end and
    # OVER, on the front sprite, 6 px before its start, so they slide in from either side and settle centred 12 px apart
    def _over_words(self):
        for word in ('GAME', 'TIME'):
            crop, pivot = cropped(self._over_word(word, -6))
            self.menu_emit('hydro-over-' + word.lower(), crop, pivot)
        self.front_emit('hydro-over-over', self._over_word('OVER', 6))

    def _over_word(self, word, gap):
        full = self.probe['styledWidth'](word, 4, 0.3)
        canvas = pixels(2 * (full + 14), 36)
        # the canvas width is even, so its half is exact
        canvas['type'](word, canvas['width'] // 2 + gap + (-full if gap < 0 else 0), 4, scale=4, color=WHITE, outline=INK,
                       lean=0.3)
        return canvas

    # the code screen (mode code) over the stamped title: a cropped opaque centred panel w/ its heading, a socket per
    # character & the keys, in one costume w/ the bare title's pixels wherever the stamped title differs; the picked
    # socket is a front overlay & the code sprite's clones draw the glyphs centred in the sockets
    def _code_screen(self):
        W = self.W
        self.code_pitch, self.code_top, code_height, code_width = 38, 146, 164, min(W - 40, 440)
        code_left = js_round((W - code_width) / 2)
        self.code_middle = code_left + code_width / 2
        self.code_glyph_y = 180 - (self.code_top + 66)
        self._code_panel(code_left, code_width, code_height)
        if js_truthy(self.multi) or js_truthy(self.zone.get('titleCard')):
            self.menu_emit('hydro-title-card-1', self.title_card(1))
        for slot in range(1, CODE_LENGTH + 1):
            canvas = pixels(W, 360)
            self.socket(canvas, slot, True)
            self.front_emit('hydro-code-pick-' + str(slot), canvas)
        self._code_art()

    def code_x(self, slot):
        return self.code_middle + (slot - (CODE_LENGTH + 1) / 2) * self.code_pitch

    def socket(self, canvas, slot, picked):
        x, y = self.code_x(slot) - 19.5, self.code_top + 48
        canvas['slant'](x - 2, y - 2, 34, 40, 0.25, WHITE if picked else INK)
        canvas['slant'](x, y, 30, 36, 0.25, across(x, x + 39, YELLOW, ORANGE) if picked else across(x, x + 39, ELEC, BLUE))

    # the code screen's panel costume over the bare title's pixels that the stamped title lacks
    def _code_panel(self, code_left, code_width, code_height):
        code_top, code_middle = self.code_top, self.code_middle
        canvas, bottom, bare = pixels(self.W, 360), code_top + code_height, self._title_art(False)
        stamped_words, bare_words = memoryview(self.title_canvas['data']).cast('I'), memoryview(bare['data']).cast('I')
        panel_words = memoryview(canvas['data']).cast('I')
        for at, word in enumerate(bare_words):
            if stamped_words[at] != word:
                panel_words[at] = word
        del stamped_words, bare_words, panel_words
        canvas['fill']([[code_left + 14, code_top], [code_left + code_width, code_top],
                        [code_left + code_width - 14, bottom], [code_left, bottom]],
                       across(code_left, code_left + code_width, DEEP, BLUE))
        canvas['fill']([[code_left + 14, code_top], [code_left + 20, code_top], [code_left + 6, bottom], [code_left, bottom]],
                       YELLOW)
        canvas['type']('ENTER CODE', code_left + 30, code_top + 12, scale=3, color=WHITE, outline=INK, lean=0.3)
        for slot in range(1, CODE_LENGTH + 1):
            self.socket(canvas, slot, False)
        canvas['type']('UP / DOWN LETTER   LEFT / RIGHT SLOT   Z CONFIRM   X BACK', code_middle, code_top + 136,
                       color=SKY, lean=0.3, align='center')
        crop, pivot = cropped(canvas)
        self.menu_emit('hydro-code', crop, pivot)

    # a rejected code shakes the glyphs & shows a chip under the sockets: invalid, or a good code another zone takes
    def _code_art(self):
        code_middle, code_top = self.code_middle, self.code_top
        self.code_art = []
        for name, label in [['invalid', 'INVALID CODE'], ['other', 'CODE FOR ANOTHER ZONE']]:
            canvas = pixels(self.W, 360)
            width = canvas['styledWidth'](label, 2, 0.3) + 40
            canvas['slant'](code_middle - width / 2 - 5, code_top + 98, width, 22, 0.45, [220, 40, 40])
            canvas['type'](label, code_middle, code_top + 102, scale=2, color=WHITE, lean=0.3, align='center')
            crop, pivot = cropped(canvas)
            self.code_art.append(self.emit('hydro-code-' + name, crop, pivot))
        # the code's 32 characters, glyph i of engine/session/progress.py's ALPHABET as hydro-glyph-i
        for i, letter in enumerate(ALPHABET):
            canvas = pixels(self.probe['styledWidth'](letter, 3, 0.3) + 6, 27)
            canvas['type'](letter, 3, 3, scale=3, color=WHITE, outline=INK, lean=0.3)
            self.code_art.append(self.emit('hydro-glyph-' + str(i + 1), canvas))

    # the act 2 clear's hand-off when a zone follows this one (game order, engine/session/progress.py): under the results card a
    # strip names the next zone & lights the run's emeralds, the clones fill its row w/ the code, & the plate & each
    # gem row are separate small crops. the manifest id finds its ZONE_ORDER entry, as engine/session/progress.py does
    def _clear_strip(self):
        zone, W = self.zone, self.W
        if not js_truthy(zone.get('id')):
            raise ValueError('The zone descriptor needs its manifest id')
        own = next((index for index, (id, _) in enumerate(ZONE_ORDER) if id == zone['id']), -1)
        if own < 0:
            raise ValueError('The zone ' + zone['id'] + ' is not in ZONE_ORDER')
        followed = self.last_shown in self.shown and not self.standalone and own + 1 < len(ZONE_ORDER)
        self.next_zone = ZONE_ORDER[own + 1][1] if followed else None
        strip_top, strip_width, self.clear_pitch = 264, min(W - 40, 440), 26
        strip_left = (W - strip_width) / 2
        # the first glyph's centre on the canvas & the glyph row's stage y
        self.clear_first, self.clear_glyph_y = strip_left + 40, 180 - (strip_top + 34)
        if self.next_zone:
            canvas = pixels(W, 360)
            canvas['fill']([[strip_left + 10, strip_top], [strip_left + strip_width, strip_top],
                            [strip_left + strip_width - 10, strip_top + 48], [strip_left, strip_top + 48]],
                           across(strip_left, strip_left + strip_width, [*DEEP, 215], [*BLUE, 190]))
            canvas['slant'](strip_left + 4, strip_top, 6, 48, 0.2, YELLOW)
            canvas['type']('CODE FOR ' + self.next_zone, strip_left + 24, strip_top + 5, scale=2, color=SKY, lean=0.3)
            crop, pivot = cropped(canvas)
            self.code_art.append(self.emit('hydro-clear-strip', crop, pivot))
            self._gem_rows(strip_left + strip_width, strip_top)

    # the clear strip's gem row w/ each count of the run's emeralds lit, right of the strip's right edge
    def _gem_rows(self, strip_right, strip_top):
        for count in range(len(GEMS) + 1):
            canvas = pixels(self.W, 360)
            for i, color in enumerate(GEMS):
                cx, cy = strip_right - 30 - (6 - i) * 16, strip_top + 12

                def diamond(r):
                    return [[cx, cy - r], [cx + r * 0.8, cy], [cx, cy + r], [cx - r * 0.8, cy]]

                canvas['fill'](diamond(8), INK)
                canvas['fill'](diamond(6), color if i < count else [*UNLIT, 255])
                if i < count:
                    canvas['rect'](cx - 1, cy - 3, 2, 2, WHITE)
            crop, pivot = cropped(canvas)
            self.code_art.append(self.emit('hydro-clear-gems-' + str(count), crop, pivot))

    # the controls screen's key column for each layout, then the gamepad's options pick (see _options)
    def _key_columns(self):
        for i, names in enumerate(self.key_layouts):
            canvas = pixels(self.W, 360)
            for row, (key, _) in enumerate(self.control_rows):
                shown = names['shown'][key] if isinstance(key, int) else key
                canvas['type'](shown, 120 if self.narrow else 150, self.control_y(row) + 7, color=YELLOW, lean=0.3,
                               align='right')
            self.front_emit('hydro-controls-keys-' + str(i + 1), canvas)
        if self.option_values[self.pad_row]:
            self.option_pick(self.pad_row)

    # keep the character badges after the ten digits so the count uses the same costume numbers in every zone
    def _lives_art(self):
        icons = {}
        if self.chars:
            icons = {name: self.polish['characters'][name]['lifeIcon']['path'] for name in ('tails', 'knuckles')}
        self.lives_art = self.overlay.lives(icons)
        self.lives_plate = [self.half - 60, -152]

    def lives_digit(self, place_number):
        return sub(self.half - 20, place_number * 8)

    # a toggle is a lit on/off pill pair, a volume a ten-segment gauge & its number; both pivot on their left edge
    def _option_art(self):
        option_art = self.option_art = []
        for on in (True, False):
            canvas = pixels(128, 16)
            for i, label in enumerate(['ON', 'OFF']):
                lit = on == (i == 0)
                canvas['slant'](i * 60, 0, 50, 16, 0.45, WHITE if lit else UNLIT)
                canvas['type'](label, i * 60 + 30, 4, color=INK if lit else SKY, lean=0.3, shadow=None if lit else INK,
                               align='center')
            option_art.append(self.emit('opt-' + ('on' if on else 'off'), canvas, {'x': 0, 'y': 8}))
        for level in sorted(set().union(*VOLUME_STEPS.values())):
            canvas = pixels(160, 12)
            for j in range(10):
                fill = max(0, min(10, level - j * 10))
                canvas['slant'](j * 13, 0, 11, 12, 0.5, UNLIT)
                if fill:
                    canvas['slant'](j * 13, 0, 11 * fill / 10, 12, 0.5, SKY)
            canvas['type'](str(level), 136, 3, color=WHITE, lean=0.3)
            option_art.append(self.emit('opt-' + str(level), canvas, {'x': 0, 'y': 6}))
        # a key layout is one lit pill naming its keys
        for i, names in enumerate(self.key_layouts):
            canvas = pixels(118, 16)
            canvas['slant'](0, 0, 110, 16, 0.45, WHITE)
            canvas['type'](names['label'], 59, 4, color=INK, lean=0.3, shadow=None, align='center')
            option_art.append(self.emit('opt-keys-' + str(i + 1), canvas, {'x': 0, 'y': 8}))
        self.option_y = [180 - (self.option_top(row) + 9) for row in range(len(self.option_labels))]

    # sonic's costumes are the donor's, then his art below; the fence the build appends after them is never reached
    # the death pose, then the push join last, so every earlier costume keeps its number
    def _sonic_costumes(self):
        polish, donor_names = self.polish, self.donor_names
        sonic_art = self.sonic_art = [
            *(entry for entry in polish['sonic'] if entry.get('kind') not in ('hand', 'death', 'push')),
            *self.spin_dash_art['frames'],
            *(entry for entry in polish['sonic'] if entry.get('kind') == 'death'),
            *(entry for entry in polish['sonic'] if entry.get('kind') == 'push'),
        ]
        # a zone w/ water (wetSonic: its name prefix & water palette line 0) adds a wet twin of every sonic costume after
        # them, the donor's halved to its native pixels as the build ships it (tools/build/build.mjs nearestHalf); the render
        # switches to the twin by name, so no pose list numbers one
        wet_sonic = self.wet_sonic = self.zone.get('wetSonic')
        wet_art = self.wet_art = [] if wet_sonic is None else wet_twins(wet_sonic, self.donor, donor_names, sonic_art,
                                                                        self.emit)
        # a characters build's added poses (_character_poses) & their wet twins follow, so no earlier costume moves
        extra_art = self.extra_art = [*self.extra_art, *([] if wet_sonic is None or not self.extra_art
                                                         else wet_art_twins(wet_sonic, self.extra_art, self.emit))]
        # a later zone of the multi-zone project numbers them as the one sonic the zones hold (tools/build/multi-zone.mjs
        # heldCostumes): the earlier zones' costumes, then its own they lack
        own_costumes = [*donor_names('sonic'), *(entry['name'] for entry in [*sonic_art, *wet_art, *extra_art])]
        held_names = self.multi.get('held') if self.multi is not None else None
        held_sonic = _otherwise(held_names.get('sonic') if held_names is not None else None, [])
        self.sonic_costumes = [*held_sonic, *(name for name in own_costumes if name not in held_sonic)]

    def sonic_number(self, name):
        return costume_number(lambda _slot: self.sonic_costumes, 'sonic', name)

    # the donor's cycles & single poses: frame k of a family is item k of its sonic_anim_<family>_right list, & of _left
    # for its mirrored art (a '<' prefix, or the donor's own L/l names), so every pose switch is by costume number
    def _sonic_families(self):
        self.sonic_families = {
            'walk': _mirrored(_cycle('walk', 1, 8)), 'trot': _mirrored(_cycle('trot', 1, 8)),
            'jog': _mirrored(_cycle('jog', 1, 8)), 'run_new': _mirrored(_cycle('runnew2-', 0, 8), lambda name: 'L' + name),
            'sprint_new': _mirrored(_cycle('sprintnew-', 0, 8)),
            'boost': _mirrored(_cycle('boost', 1, 6), lambda name: 'l' + name), 'roll': _mirrored(_cycle('roll', 1, 4)),
            'spin': _mirrored(_cycle('spin', 1, 4)), 'air_boost': _mirrored(_cycle('airboost', 1, 3)),
            'drop': _mirrored(_cycle('advance_spindash_', 1, 4)),
            'fixed': _mirrored(['idle', 'fall', 'stomp', 'brake1', 'brake2', *DASH_FRAMES]),
        }
        self.run_frame = floor(V.sonic_run_phase) % 8 + 1
        self.boost_frame = floor(V.stage_ticks / 2) % 6 + 1
        self.roll_frame = floor(V.stage_ticks / 2) % 4 + 1
        # the tilted oval revs every three ticks, two at the full charge of 20
        rev_ticks = self.spin_charge['ticksPerFrame'] - ~(V.spin_charge < 20)
        self.spin_charge_frame = floor(V.sonic_charge_ticks / rev_ticks) % len(self.spin_charge['left']) + 1

    # a half turn flips left and right too, so choose the opposite costume under reverse gravity
    def _sonic_facing(self, facing=None):
        direction = V.facing if facing is None else facing
        return direction * V.s3k_gravity if self.inverted else direction

    def _sonic_pose(self, family, index, facing=None):
        return _pose(family, index, self._sonic_facing(facing))

    def fixed_pose(self, name, facing=None):
        return self._sonic_pose('fixed', self.sonic_families['fixed']['right'].index(name) + 1, facing)

    # rec's feet (player 1 by default) at angle, FOOT_DROP below its centre along the surface normal
    def foot_position(self, angle, rec=P1):
        dy = self._wrap_dy(rec.player_y - V.camera_y) if self.wraps and rec.prefix else rec.player_y - V.camera_y
        return self.place(rec.player_x - V.camera_x + math('sin', angle) * FOOT_DROP,
                          dy - math('cos', angle) * FOOT_DROP)

    # the zone's carried poses (its poses hook), built w/ the pose helpers h
    def _zone_poses(self):
        poses_hook = self.zone.get('poses')
        h = {'sonicScale': SONIC_SCALE, 'median': median, 'poses': self.poses, 'familyLift': _family_lift,
             'inverted': self.inverted,
             'animationIndex': _animation_index, 'animationCostume': _animation_costume, 'footPosition': self.foot_position,
             'pose': _pose, 'boostFrame': self.boost_frame, 'place': self.place, 'lift': self.lift}
        zone_poses = _otherwise(poses_hook(self.polish, h) if poses_hook is not None else None, {})
        self.bar_grip_lists = _otherwise(zone_poses.get('barGripLists'), [])
        self.object_pose_branches = _otherwise(zone_poses.get('branches'), [])
        polish = {**self.polish, 'animations': self.animations}
        self.object_pose_branches += [object_pose_branch(polish, h, name) for name in self.extra_poses]

    # the idle wait after 300 still ticks: sits, then lies back, its loop repeating from loopStartTick
    def _idle_wait_pose(self):
        idle_wait, lift = self.idle_wait, self.lift
        if not js_truthy(idle_wait):
            return []
        loop_start = idle_wait.get('loopStartTick')
        timeline = idle_wait.get('timelineTicks')
        period = len(timeline) if timeline is not None else len(idle_wait['right']) * idle_wait['ticksPerFrame']
        loop = [] if loop_start is None else [
            when(~(V.sonic_idle_tick < loop_start), [
                V.sonic_idle_tick.set(loop_start + (V.sonic_idle_tick - loop_start) % (period - loop_start)),
            ]),
        ]
        return [
            V.sonic_idle_tick.set(V.s3k_idle_ticks - 300),
            *loop,
            _animation_costume('sonic_anim_idle_wait', idle_wait, V.sonic_idle_tick, self._sonic_facing()),
            when(V.sonic_idle_tick < 7 * idle_wait['ticksPerFrame'], [_set_lift(lift['waitSit'])], else_=[_set_lift(lift['waitLie'])]),
        ]

    # the idle pose: the act clear's locked sonic breathes until the act-complete jingle starts 71 ticks into the
    # results, then gives his thumbs-up and holds it until the current takes him; otherwise a held look holds its pose,
    # and the breath loop repeats until the idle wait
    def _idle_pose(self):
        lift, victory, duck, look_up = self.lift, self.victory, self.duck, self.look_up
        facing = self._sonic_facing()
        thumbs_up = V.s3k_transition_lock.eq(1) & (
            (V.s3k_transition_state > 2) | (V.s3k_transition_state.eq(2) & (V.s3k_transition_ticks > 70)))
        return when(V.player_pose.eq('idle'), [
            when(thumbs_up, [
                when(V.s3k_transition_state.eq(2), [_held_costume('sonic_anim_victory', victory, V.s3k_transition_ticks - 71, facing)],
                     else_=[_facing_costume('sonic_anim_victory', len(victory['left']), facing)]),
                _set_lift(lift['victory']),
            ], else_=[when(V.s3k_look_state.eq(2), [
                _held_costume('sonic_anim_duck', duck, V.s3k_look_ticks, facing), _set_lift(lift['duck']),
            ], else_=[
                when(V.s3k_look_state.eq(1), [
                    _held_costume('sonic_anim_look_up', look_up, V.s3k_look_ticks, facing), _set_lift(lift['lookUp']),
                ], else_=[
                    when(V.s3k_idle_ticks < 300, [
                        _animation_costume('sonic_anim_idle_loop', self.idle_loop, V.s3k_idle_ticks, facing),
                        _set_lift(lift['idleLoop']),
                    ], else_=self._idle_wait_pose()),
                ]),
            ])]),
        ])

    # the run pose's cycle by ground speed, w/ its footsteps
    def _run_pose(self):
        view, run_frame = self.view, self.run_frame
        # original speed bands use half their old per-frame velocity in the 60 hz engine
        ground_speed = math('abs', V.ground_speed)
        if view['interpolated']:
            run_advance = V.sonic_run_rate * self.step_ticks
        else:
            run_advance = V.sonic_run_rate if self.frame_ticks == 1 else V.sonic_run_rate * self.frame_ticks
        blurred_run = (ground_speed > 14.5) | V.boost_active.eq(1)
        # every walk, jog & run cycle plants a foot on its 4th & 8th frames, so each pass into a fresh half-cycle there is
        # a footstep; the boost pose's blur has none, a carried runner (a zone's top rider) steps on no ground, and a
        # frame that skips past a plant still counts it
        steps_on_ground = V.grounded & V.obj_player_pose.eq('') & ~V.obj_controlled & ~blurred_run
        return when(V.player_pose.eq('run'), [
            _set_lift(self.lift['run']),
            V.sonic_run_rate.set(ground_speed / 10),
            self._sonic_pose('walk', run_frame),
            when(ground_speed > 3, [self._sonic_pose('trot', run_frame)]),
            when(ground_speed > 5, [V.sonic_run_rate.set(ground_speed / 20), self._sonic_pose('jog', run_frame)]),
            # the donor numbers its runnew2 & sprintnew cycles from 0, so run_frame's item k is its frame k - 1
            when(ground_speed > 7.5, [self._sonic_pose('run_new', run_frame)]),
            when(ground_speed > 10.5, [V.sonic_run_rate.set(ground_speed / 25), self._sonic_pose('sprint_new', run_frame)]),
            when(blurred_run, [self._sonic_pose('boost', self.boost_frame)]),
            when(V.mode.eq('play'), [V.sonic_run_phase.set((V.sonic_run_phase + run_advance) % 56)]),
            V.sonic_step.set(floor((floor(V.sonic_run_phase) + 1) / 4) % 14),
            when(V.mode.eq('play') & ~V.sonic_step.eq(V.sonic_step_last), [
                when(steps_on_ground, [broadcast('sfx_footstep')]),
            ]),
            V.sonic_step_last.set(V.sonic_step),
        ])

    # costume, position & body centre settle before any layer draws, so effects behind sonic read this frame's body
    def _player_pose(self):
        lift, fixed_pose, roll_frame = self.lift, self.fixed_pose, self.roll_frame
        idle_pose, run_pose = self._idle_pose(), self._run_pose()
        # held z shows the charging ball once the homing/dash animation and recovery finish; a released, paused count
        # hides it
        drop_held = (V.s3k_drop_charge > 0) & held('jump')
        dash_done = (~V.homing_active & V.air_dash_ticks.eq(0)) & (V.dash_recovery_ticks.eq(0) & V.air_boost_ticks.eq(0))
        # the blink, & once the fall leaves the view (s3k_dead 2) he is gone until the respawn (player_shown)
        blinked = self.blink() | ~self.player_shown()
        return [
            when(active(), [
                when(V.mode.eq('play'), [
                    when(V.spin_charge > 0, [
                        when(V.spin_charge > V.sonic_previous_charge, [V.sonic_charge_ticks.set(0)],
                             else_=[V.sonic_charge_ticks.set(V.sonic_charge_ticks + self.step_ticks)]),
                    ]),
                    V.sonic_previous_charge.set(V.spin_charge),
                ]),
                V.sonic_render_angle.set(0),
                when(V.grounded.eq(1), [V.sonic_render_angle.set(V.surface_angle)]),
                V.sonic_render_angle.set(super_forms.render_angle(V.sonic_render_angle)) if self.inverted else [],
                self.foot_position(V.sonic_render_angle),
                point_in_direction(90 - V.sonic_render_angle),
                fixed_pose('idle'), _set_lift(lift['idle']),
                idle_pose,
                run_pose,
                # the push steps in place on the physics' own count (AniSonic04's timing, the catalog's ticksPerFrame)
                when(V.player_pose.eq('push'), [
                    _animation_costume('sonic_anim_push', self.push, V.s3k_push_ticks - 1, self._sonic_facing()), _set_lift(lift['push']),
                ]),
                # charging shows the tilted rev ball; the roll frames stay for actual rolling
                when(V.spin_charge > 0, [_facing_costume('sonic_anim_spin_charge', self.spin_charge_frame, self._sonic_facing()), _set_lift(lift['spinCharge'])], else_=[
                    when(V.player_pose.eq('roll'), [self._sonic_pose('roll', roll_frame), _set_lift(lift['roll'])]),
                ]),
                when(V.player_pose.eq('jump') | V.player_pose.eq('homing'), [self._sonic_pose('spin', roll_frame), _set_lift(lift['spin'])]),
                when(V.player_pose.eq('fall'), [fixed_pose('fall'), _set_lift(lift['fall'])]),
                when(V.air_boost_ticks > 0, [self._sonic_pose('air_boost', floor(V.stage_ticks / 2) % 3 + 1), _set_lift(lift['airBoost'])]),
                when(V.air_dash_ticks > 0, [
                    *(when(16 - V.air_dash_ticks > index * 2 - 1, [fixed_pose(name)]) for index, name in enumerate(DASH_FRAMES)),
                    _set_lift(lift['airDash']),
                ]),
                when(V.player_pose.eq('stomp'), [fixed_pose('stomp'), _set_lift(lift['stomp'])]),
                when(drop_held & dash_done, [
                    when(V.s3k_drop_ready, [
                        self._sonic_pose('drop', floor(V.stage_ticks / 2) % 4 + 1),
                    ], else_=[
                        self._sonic_pose('drop', floor(V.s3k_drop_charge / 4) % 4 + 1),
                    ]),
                    _set_lift(lift['dropBall']),
                ]),
                when(V.player_pose.eq('hurt'), [self.hurt_render()]),
                when(V.skid_active.eq(1), [
                    fixed_pose('brake1', V.skid_facing),
                    when(V.skid_ticks > 5, [fixed_pose('brake2', V.skid_facing)]),
                    _set_lift(lift['brake']),
                ]),
                # Kill_Character's launch & fall hold the death pose, upright since he is airborne
                when(V.player_pose.eq('death'), [_facing_costume('sonic_anim_death', 1, self._sonic_facing()), _set_lift(lift['death'])]),
                # the drawn body centre: the player centre lifted along the surface normal
                V.sonic_body_x.set(V.player_x - math('sin', V.sonic_render_angle) * V.sonic_body_lift),
                V.sonic_body_y.set(V.player_y + math('cos', V.sonic_render_angle) * V.sonic_body_lift),
                # a characters build anchors the shields & dust on a non-sonic player 1's centre
                when(~V.s3k_char.eq(0), [V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.player_y)])
                if self.chars else [],
                # * the kill leaves obj_player_pose until the respawn, so the death pose keeps the object poses out while
                # he is dead
                [when(V.s3k_dead.eq(0), self.object_pose_branches)] if self.object_pose_branches else [],
                when(blinked, [V.sonic_drawn.set(0)], else_=[V.sonic_drawn.set(1)]),
            ], else_=[V.sonic_drawn.set(0)]),
        ]

    def body_centre(self):
        return self.place(V.sonic_body_x - V.camera_x, V.sonic_body_y - V.camera_y)

    # the aura's place, led along the boost tangent by AURA_LEAD
    def _boost_position(self):
        lead = self._sonic_facing() * AURA_LEAD
        return self.place(V.sonic_body_x - V.camera_x + lead * math('cos', V.boost_effect_angle),
                          V.sonic_body_y - V.camera_y + lead * math('sin', V.boost_effect_angle))

    # the aura (or the jump highlight) stamps first, then the skid dust over it
    def _boost_render(self):
        boost_aura = _boosting() & V.obj_player_pose.eq('')
        jump_halo = _ball_highlight()
        draw = active() & self.player_shown()
        if self.forms:
            draw = draw & detailed()
            jump_halo = jump_halo & ~V.opt_flash
        return [
            when(draw, [
                V.boost_effect_angle.set(0), when(V.grounded.eq(1), [V.boost_effect_angle.set(V.surface_angle)]),
                V.boost_effect_angle.set(super_forms.render_angle(V.boost_effect_angle)) if self.inverted else [],
                when(boost_aura, [
                    # the aura stays slightly see-through so sonic reads inside it
                    _boost_reset(), self._boost_position(),
                    _animation_costume('s3k_rush_boost', self.animations['rushBoost'], V.stage_ticks, self._sonic_facing()),
                    ghost(30), stamp(),
                ], else_=[
                    when(jump_halo, [
                        self.body_centre(), point_in_direction(90), ghost(0),
                        costume(join('hydro-jump-highlight-', floor(V.stage_ticks / 3) % 4)), stamp(),
                    ]),
                    when(V.skid_active.eq(1), [
                        _boost_reset(), self.foot_position(V.boost_effect_angle if self.inverted else V.surface_angle),
                        costume(join('ui_skid_dust_', floor(V.skid_ticks / 4) % 3)),
                        ghost(20), stamp(),
                    ]),
                ]),
            ]),
        ]

    # speed lines show while sonic moves at or above 12 px/tick across the ground or air, or while any boost holds; they
    # fade in over 8 ticks & out over 12, hold through a pause, and slide against his travel
    def _speed_lines_update(self):
        speed_line_speed, line_fade, step_ticks = 12, V.s3k_speed_lines, self.step_ticks
        return when(~V.mode.eq('pause'), [
            when(V.mode.eq('play') & (_boosting() | ~(math('abs', V.vx) < speed_line_speed)), [
                # step_ticks may be a plain number, so its divisions are explicit blocks
                change('s3k_speed_lines', div(step_ticks, 8)), when(line_fade > 1, [V.s3k_speed_lines.set(1)]),
                when(~(math('abs', V.vx) < 1), [
                    when(V.vx < 0, [V.s3k_speed_lines_dir.set(-90)], else_=[V.s3k_speed_lines_dir.set(90)]),
                ]),
            ], else_=[
                change('s3k_speed_lines', div(step_ticks, -12)), when(line_fade < 0, [V.s3k_speed_lines.set(0)]),
            ]),
        ])

    # a frame's streak stamps are items first(f) to first(f+1)-1 of the stamp lists: a costume number & the run's top-left
    # corner from the view's centre
    # * the art slides left, so a leftward run turns it half around, each stamp at the negated corner; its streaks are
    # level, so the flip reads the same
    def _speed_line_lists(self):
        frames = self.speed_line_stamp['frames']
        line_stamps = [line for frame in frames for line in frame]
        first_stamps = [1]
        for frame in frames:
            first_stamps.append(first_stamps[-1] + len(frame))
        return [
            list_('s3k_speed_line_first', first_stamps),
            list_('s3k_speed_line_costume', [self.boost_number(self.speed_line_art[line['streak']]['name'])
                                             for line in line_stamps]),
            list_('s3k_speed_line_x', [line['left'] - self.half for line in line_stamps]),
            # * the view height is even, so its half is exact
            list_('s3k_speed_line_y', [self.view['height'] // 2 - line['y'] for line in line_stamps]),
        ]

    def boost_number(self, name):
        return costume_number(lambda _slot: self.boost_costumes, 'boost', name)

    # the speed lines' stamps of this drawn frame's streaks
    def _speed_lines_draw(self):
        line_fade = V.s3k_speed_lines
        speed_line_frame = floor(V.stage_ticks / 2) % SPEED_LINE_FRAMES + 1
        turn, line_stamp = V.s3k_speed_lines_dir / 90, V.s3k_speed_line_stamp
        return when(detailed() & (line_fade > 0) & (V.s3k_dead < 2), [
            point_in_direction(V.s3k_speed_lines_dir), ghost(100 - 50 * line_fade),
            V.s3k_speed_line_stamp.set(L.s3k_speed_line_first[speed_line_frame]),
            repeat(L.s3k_speed_line_first[speed_line_frame + 1] - line_stamp, [
                costume(L.s3k_speed_line_costume[line_stamp]),
                self.place(turn * L.s3k_speed_line_x[line_stamp], turn * L.s3k_speed_line_y[line_stamp]), stamp(),
                V.s3k_speed_line_stamp.change(1),
            ]),
        ])

    # the boost cone: engine/game.py ages s3k_boost_fx_age from each boost's first tick; every ring starts at sonic's
    # heels after its delay and drifts back along the tangent, the art turned half around when he faces left
    def _cone_ring(self, ring, delay, drift):
        age = V.s3k_boost_fx_age - delay
        back = V.facing * (-8 - age * drift)
        return when(~(age < 0) & (age < 2 * len(boost_ring_frames)), [
            costume(join(f'hydro-boost-ring-{ring}-', floor(age / 2))),
            self.place(V.sonic_body_x - V.camera_x + back * math('cos', V.boost_effect_angle),
                       V.sonic_body_y - V.camera_y + back * math('sin', V.boost_effect_angle)), stamp(),
        ])

    def _cone_draw(self):
        # reverse gravity mirrors the slope he stands on
        slope = V.surface_angle * V.s3k_gravity if self.inverted else V.surface_angle
        return when(detailed() & self.player_shown() & V.obj_player_pose.eq(''), [
            V.boost_effect_angle.set(0), when(V.grounded.eq(1), [V.boost_effect_angle.set(slope)]),
            ghost(0),
            point_in_direction(90 - V.boost_effect_angle + (V.facing < 0) * 180),
            *(self._cone_ring(ring, r['delay'], r['drift']) for ring, r in enumerate(boost_rings)),
        ])

    # the boost aura, speed lines & cone sprite
    def _boost_effect(self):
        boost_render = self._boost_render()
        speed_lines_update = self._speed_lines_update()
        # the boost sprite's costumes: the donor's, then the aura, the jump highlight, the cone rings & the streaks
        self.boost_art = [*(a for a in self.polish['boost'] if a.get('kind') == 'rushBoost'), *self.jump_highlights,
                          *self.boost_ring_art, *self.speed_line_art]
        self.boost_costumes = [*self.donor_names('boost'), *(entry['name'] for entry in self.boost_art)]
        speed_line_lists = self._speed_line_lists()
        speed_lines_draw, cone_draw = self._speed_lines_draw(), self._cone_draw()
        trails = active() & V.hfr_boost_trails if self.view['interpolated'] else active()
        self.boost_effect = sprite('boost_effect', 'boost', [
            declare('boost_effect_angle'), declare('s3k_speed_lines'), declare('s3k_speed_lines_dir', 90),
            declare('s3k_speed_line_stamp'),
            *_animation_lists('s3k_rush_boost', self.animations['rushBoost']), *speed_line_lists,
        ], [
            receive('boost_effect_reset', 'stage_load', [V.s3k_speed_lines.set(0)]),
            # the speed lines & cone stamp in the trail pass, under sonic
            receive('boost_effect_behind', 'trail_render', [when(trails, [speed_lines_update, speed_lines_draw, cone_draw])]),
            receive('boost_effect_render', 'boost_render', boost_render),
        ], [{'assetId': f'ui_skid_dust_{i}', 'name': f'ui_skid_dust_{i}'} for i in range(3)],
            {'rotationStyle': 'all around', 'size': ART_SIZE})

    # the spin dash's dust under a charging or released spin
    def _spin_dust(self):
        dust_animation, step_ticks = self.animations['spinDust'], self.step_ticks
        dusting = V.grounded & ((V.spin_charge > 0) | ((V.s3k_dust_release > 0) | (V.s3k_drop_release_ticks > 0)))
        # reverse gravity turns the dust over & keeps its facing (loc_18C20)
        surface = super_forms.render_angle(V.surface_angle) if self.inverted else V.surface_angle
        dust_render = [
            when(active(), [
                when(V.mode.eq('play'), [
                    when(V.spin_charge > 0, [
                        when(V.spin_charge > V.s3k_dust_previous_charge, [V.s3k_dust_ticks.set(0)],
                             else_=[V.s3k_dust_ticks.set(V.s3k_dust_ticks + step_ticks)]),
                        V.s3k_dust_release.set(0),
                    ], else_=[
                        when((V.s3k_dust_previous_charge > 0) & (V.grounded & V.rolling), [V.s3k_dust_release.set(16)], else_=[
                            when(V.s3k_dust_release > 0, [V.s3k_dust_release.set(V.s3k_dust_release - step_ticks)]),
                        ]),
                    ]),
                    V.s3k_dust_previous_charge.set(V.spin_charge),
                ]),
                when((detailed() & self.player_shown()) & (V.obj_player_pose.eq('') & dusting), [
                    point_in_direction(90 - surface),
                    self.place(V.player_x - V.camera_x, V.player_y - V.camera_y),
                    V.s3k_dust_phase.set(V.s3k_dust_ticks),
                    when(V.spin_charge.eq(0), [
                        V.s3k_dust_phase.set(16 - V.s3k_dust_release),
                        when(V.s3k_drop_release_ticks > 0, [V.s3k_dust_phase.set(16 - V.s3k_drop_release_ticks)]),
                        when(V.s3k_dust_phase > 12, [V.s3k_dust_phase.set(12)]),
                    ]),
                    _animation_costume('s3k_spin_dust', dust_animation, V.s3k_dust_phase, self._sonic_facing()),
                    stamp(),
                ]),
            ]),
        ]
        self.spin_dust = sprite('s3k_spin_dust', 'S3K Spin Dust', [
            *(declare(id) for id in ['s3k_dust_previous_charge', 's3k_dust_ticks', 's3k_dust_release', 's3k_dust_phase']),
            *_animation_lists('s3k_spin_dust', dust_animation),
        ], [
            receive('s3k_spin_dust_reset', 'stage_load',
                    [set_(id, 0) for id in ['s3k_dust_previous_charge', 's3k_dust_ticks', 's3k_dust_release']]),
            receive('s3k_spin_dust_render', 'dust_render', dust_render),
        ], [], {'rotationStyle': 'all around', 'size': ART_SIZE})

    # reversed-gravity shield art tables (Obj_FireShield_Main / Obj_LightningShield_Main / Obj_BubbleShield_Main):
    # fire 0..8 & 15..23 mirror vertically to 8-f & 38-f (X-flipped except symmetric 4 & 19); lightning 0..8 & 14..22
    # mirror horizontally to 8-f & 36-f for 180 turns, w/ 4 & 18 sharing one flipped costume; bubble 9/10 use flipped art
    def _shield_yflip_lists(self, behind):
        animations = self.animations
        fire = animations['fireShield']['sourceFrames']
        lightning = animations['lightningShield']['sourceFrames']
        lists = [
            list_(_shield_prefix('fireShield', behind) + '_yflip',
                  [f'hydro-polish-fireShield-{8 - f if f < 15 else 38 - f}' for f in fire]),
            list_(_shield_prefix('lightningShield', behind) + '_yflip', [
                'hydro-polish-lightningShield-4-flip-y' if f in (4, 18)
                else f'hydro-polish-lightningShield-{8 - f if f < 9 else f if f < 14 else 36 - f}'
                for f in lightning
            ]),
        ]
        if not behind:
            # fire dash 9 & 12 are vertical mirrors of each other; 10, 11, 13 & 14 are self-symmetric
            swap = {'hydro-polish-fireShield-9': 'hydro-polish-fireShield-12',
                    'hydro-polish-fireShield-12': 'hydro-polish-fireShield-9'}
            lists.append(list_(_shield_prefix('fireDash', behind) + '_yflip',
                               [swap.get(name, name) for name in animations['fireDash']['frames']]))
            bubble = animations['bubbleShield']['sourceFrames']
            lists.append(list_(_shield_prefix('bubbleShield', behind) + '_yflip', [
                f'hydro-polish-bubbleShield-{f}-flip-y' if f > 8 else f'hydro-polish-bubbleShield-{f}'
                for f in bubble
            ]))
        return lists

    # reverse-gravity shield stamp: facing + Y flip (asm 34785), reusing mirrored existing art where exact
    def _shield_frame_stamp(self, kind, role, behind, frame, ticks):
        animations, prefix = self.animations, _shield_prefix(role, behind)
        normal = [_animation_costume(prefix, animations[role], ticks), stamp()]
        if not self.inverted:
            return normal
        index = _animation_index(animations[role], ticks)
        if kind == 5:
            inv = [
                when(~frame.eq(19 if behind else 4), [point_in_direction(-90 * V.facing)]),
                costume(L[prefix + '_yflip'][index]), stamp(),
            ]
        elif kind == 6:
            # facing < 0 is an exact 180 turn; facing > 0 uses flipped 4/18, X-flip on 9/10 & 180 on mirrored arcs
            flipped_frame = frame.eq(18 if behind else 4)
            right_side = [when(flipped_frame, [costume(L[prefix + '_yflip'][index]), stamp()], else_=[
                _rotation_style('all around'), point_in_direction(-90),
                costume(L[prefix + '_yflip'][index]), stamp(),
            ])]
            if not behind:
                right_side = [when((frame > 8) & (frame < 11), [
                    point_in_direction(-90), _animation_costume(prefix, animations[role], ticks), stamp(),
                ], else_=right_side)]
            inv = [when(V.facing < 0, [
                _rotation_style('all around'), point_in_direction(-90),
                _animation_costume(prefix, animations[role], ticks), stamp(),
            ], else_=right_side)]
        elif not behind:
            # bubble 0..8 are horizontally symmetric; 9/10 use flipped art in left-right for both facings
            inv = [when(frame > 8, [costume(L[prefix + '_yflip'][index]), stamp()], else_=[
                _rotation_style('all around'), point_in_direction(-90),
                _animation_costume(prefix, animations[role], ticks), stamp(),
            ])]
        else:
            inv = normal
        return [when(V.s3k_gravity < 0, inv, else_=normal)]

    # bubble descent (anim 1: 9 for 6 ticks, 11 for 19) & rebound (anim 2: 12 for 12, 11 for 7)
    def _shield_bubble_pose(self, first, second, tail):
        normal = [when(V.s3k_shield_ticks > tail, [costume(f'hydro-polish-bubbleShield-{first}')],
                       else_=[costume(f'hydro-polish-bubbleShield-{second}')]), stamp()]
        if not self.inverted:
            return normal
        inv = [when(V.s3k_shield_ticks > tail, [costume(f'hydro-polish-bubbleShield-{first}-flip-y')],
                    else_=[costume(f'hydro-polish-bubbleShield-{second}-flip-y')]), stamp()]
        return [when(V.s3k_gravity < 0, inv, else_=normal)]

    def _shield_action_stamp(self, kind, move, behind):
        animations, prefix = self.animations, _shield_prefix(move, behind)
        normal = [_animation_costume(prefix, animations[move], _shield_elapsed()), stamp()]
        if not self.shield_moves:
            return normal
        # Obj_FireShield_Main (asm 34702) holds launch orientation (& reverse-gravity flag) while dashing
        orient = [point_in_direction(90 * V.s3k_shield_fire_facing)]
        if not self.inverted:
            return [*orient, *normal]
        inv = [costume(L[prefix + '_yflip'][_animation_index(animations[move], _shield_elapsed())]), stamp()]
        return [*orient, when(V.s3k_shield_fire_gravity < 0, inv, else_=normal)]

    # a shield's frames split between its rear & front sprites by source frame; the fire dash & bubble bounce replace
    # the front frame and drop the rear one
    def _shield_kind(self, kind, role, threshold, behind):
        animations = self.animations
        frame = V[_shield_prefix('shield_frame', behind)]
        # reduced flashing gates lightning's 48x48 full-shield flashes (frames 9/10/11) on front; rear 14..22 are thin arcs
        front_limit = threshold - 5 * V.opt_flash if self.forms and kind == 6 and not behind else threshold
        shown = ~(frame < threshold) if behind else frame < front_limit
        ticks = V.stage_ticks - V.s3k_bubble_idle_start if self.shield_moves and kind == 7 else V.stage_ticks
        frame_draw = when(shown, self._shield_frame_stamp(kind, role, behind, frame, ticks))
        action = V.s3k_shield_action.eq(kind) & (V.grounded.eq(0) if not behind and kind == 7 else V.s3k_shield_ticks > 0)
        if kind == 6:
            draw = frame_draw
        elif behind:
            draw = when(~action, [frame_draw])
        elif self.shield_moves and kind == 7:
            # landing disarms the stomp and restarts the shield timer for the rebound
            live = (V.s3k_shield_ticks > 0) & ~V.obj_controlled & V.s3k_dead.eq(0)
            draw = when(live & action, self._shield_bubble_pose(9, 11, 19), else_=[
                when(live & V.s3k_shield_action.eq(0), self._shield_bubble_pose(12, 11, 7), else_=[frame_draw]),
            ])
        else:
            move = 'fireDash' if kind == 5 else 'bubbleBounce'
            draw = when(action, self._shield_action_stamp(kind, move, behind), else_=[frame_draw])
        return when(V.obj_shield.eq(kind), [
            V[_shield_prefix('shield_frame', behind)].set(
                L[_shield_prefix(role, behind) + '_source'][_animation_index(animations[role], ticks)]),
            draw,
        ])

    def _shield_render(self, behind):
        visible = active() & self.player_shown() & V.obj_invincibility_ticks.eq(0)
        if self.forms:
            visible = visible & V.s3k_super_active.eq(0)
        settle = [when(V.s3k_gravity < 0, [_rotation_style('left-right')])] if self.inverted else []
        return [
            when(visible, [
                self.body_centre(), point_in_direction(90 * V.facing),
                *(self._shield_kind(kind, role, threshold, behind)
                  for kind, role, threshold in [(5, 'fireShield', 15), (6, 'lightningShield', 14), (7, 'bubbleShield', 999)]),
                *settle,
            ]),
        ]

    # the shield sprite in front of sonic, or behind him
    def _shield_target(self, behind):
        animations, side = self.animations, 'rear' if behind else 'front'
        scripts = [receive('s3k_shield_' + side + '_render', 'shield_' + side + '_render', self._shield_render(behind))]
        return sprite('s3k_shield_' + side, 'S3K Shield ' + side.capitalize(), [
            declare(_shield_prefix('shield_frame', behind)),
            *(lists for role in SHIELD_ANIMATIONS for lists in _animation_lists(_shield_prefix(role, behind), animations[role])),
            *(list_(_shield_prefix(role, behind) + '_source', animations[role]['sourceFrames'])
              for role in ['fireShield', 'lightningShield', 'bubbleShield']),
            *(self._shield_yflip_lists(behind) if self.inverted else []),
        ], scripts, [], {'rotationStyle': 'left-right', 'size': ART_SIZE})

    # one particle slot's declarations, reset, update & render
    def _particle_slot(self, slot):
        prefix = 's3k_particle_' + str(slot) + '_'

        def get(name):
            return V[prefix + name]

        def put(name, value):
            return set_(prefix + name, value)

        # sparks start at the shield's body centre and keep their spawn position & velocity after the shield jump
        # finishes
        particle_update = [
            when(V.mode.eq('play') & ~get('tick').eq(V.stage_ticks), [
                put('tick', V.stage_ticks),
                when(~get('deaths').eq(V.deaths), [put('age', 20), put('phase', 20)]), put('deaths', V.deaths),
                when(V.s3k_shield_action.eq(6) & ~get('previous_action').eq(6), [
                    put('x', V.sonic_body_x), put('y', V.sonic_body_y), put('vy', 2 if slot < 2 else -2), put('age', 0),
                ]), put('previous_action', V.s3k_shield_action),
                put('phase', get('age')),
                self.each_tick(when(get('age') < 20, [
                    put('x', get('x') + (2 if slot % 2 else -2)), put('y', get('y') + get('vy')),
                    put('vy', get('vy') - 0.09375), put('age', get('age') + 1),
                ])),
            ]),
        ]
        orbit = V.stage_ticks * 9 + slot * 90
        beat = get('phase') % 3
        lit, pose = beat < 2, beat + 1
        stars = V.obj_invincibility_ticks > 0
        if self.forms:
            # reverting from super grants brief protection without spawning the monitor's stars
            stars = stars & V.s3k_monitor_stars
            # reduced flashing holds the first pose through the blanks
            lit, pose = lit | V.opt_flash, beat * ~V.opt_flash + 1
        particle_render = [
            when(active(), [
                when(stars, [
                    self.place(V.sonic_body_x - V.camera_x + 20 * math('sin', orbit),
                               V.sonic_body_y - V.camera_y + 16 * math('cos', orbit)),
                    _animation_costume('s3k_invincibility', self.animations['invincibility'], V.stage_ticks + slot * 3),
                    stamp(),
                ], else_=[
                    # the spark's script (Ani_LightningShield) blanks every third tick, so nothing stamps on it
                    when((get('phase') < 20) & lit, [
                        self.place(get('x') - V.camera_x, self._wrap_dy(get('y') - V.camera_y)),
                        costume(L.s3k_lightning_spark_right[pose]), stamp(),
                    ]),
                ]),
            ]),
        ]

        def initial(name):
            return 20 if name in ('age', 'phase') else -1 if name == 'tick' else 0

        return {
            'declarations': [declare(prefix + name, initial(name))
                             for name in ['x', 'y', 'vy', 'age', 'phase', 'tick', 'previous_action', 'deaths']],
            'reset': [put('age', 20), put('phase', 20), put('tick', -1), put('previous_action', 0), put('deaths', V.deaths)],
            'update': particle_update, 'render': particle_render,
        }

    # four particles share one sprite & its art, each w/ its own state, and stamp in slot order
    def _particles(self):
        animations = self.animations
        particle_slots = [self._particle_slot(slot) for slot in range(4)]
        self.particles = sprite('s3k_player_particles', 'S3K Player Particles', [
            *(declaration for slot in particle_slots for declaration in slot['declarations']),
            *_animation_lists('s3k_invincibility', animations['invincibility']),
            *_animation_lists('s3k_lightning_spark', animations['lightningSpark']),
        ], [
            receive('s3k_player_particles_reset', 'stage_load', [slot['reset'] for slot in particle_slots]),
            # the slots' updates are independent, so all four run before any stamps
            receive('s3k_player_particles_render', 'particles_render', [
                *(step for slot in particle_slots for step in slot['update']),
                when(detailed() & self.player_shown(), [step for slot in particle_slots for step in slot['render']]),
            ]),
        ], [], {'size': ART_SIZE})

    # sonic's air underwater (engine/world/air.py): a build holding an act w/ water (wetActs, engine/world/air.py wet_acts) stamps
    # its bubbles & numbers, in the water's palette where the zone recolours sonic's
    def _air(self):
        wet_sonic = self.wet_sonic
        self.air_target, self.air_media = air_sprite(
            catalog=self.catalog, place=self.place, wet_sonic=wet_sonic, emit=self.emit, size=ART_SIZE,
            resolution=ART_RESOLUTION, recolour=None if wet_sonic is None else wet_recolour(wet_sonic['water']),
            read_art=lambda entry: read_png((ROOT / entry['path']).read_bytes()),
        ) if any(self.has(act) for act in _otherwise(self.zone.get('wetActs'), [])) else (None, None)

    # the donor panel occupies costume 1. every profile selects the campaign labels from costume 2 onward
    # level_started slides the overlay in from the left unless sprite fencing would clamp it
    def _hud(self):
        self.level_started = js_truthy(self.zone.get('levelStarted'))
        self.started = V.s3k_level_started
        panel = self.overlay.label_frame()
        x, y = 14 - self.half, 170
        self.hud = sprite('hud_panel', 'SA3 HUD', [], [receive('hud_render', 'hud_render', [
            when(self.hud_active(), [panel, go(self.hud_x(x), y), show(), front()],
                 else_=[hide()]),
        ])], [{'assetId': 'ui_hud_panel', 'name': 'ui_hud_panel'}], {'size': ART_SIZE})

    def hud_active(self):
        visible = active() & (self.started > 0) if self.level_started else active()
        return visible & V.hfr_hud if self.view['interpolated'] else visible

    def hud_x(self, x):
        if self.level_started and not self.view['fencing']:
            started = self.started
            return add(x, (started > 127) * ((started - 257) * (self.view['width'] / 104)))
        return x

    # the donor's 132 gauge frames ('0' to '131' by bar length) are nearest 2x upscales of 170x47 art; each ships as its
    # base at resolution 2 for a 100% sprite, the same quad & texture coordinates, so nearest sampling picks the texel
    # the 2x frame repeats, for a quarter of the texture
    # * one full-size frame per length, not a base under bar crops: a crop's quad breaks the half-texel ties its own
    # way, & a second fronted sprite would shift the hud's layer order
    def _gauge_frame(self, length):
        art = self.donor('boostgauge', str(length))
        source, centre = read_png(art['bytes']), art['center']
        width, height = source['width'] >> 1, source['height'] >> 1
        if source['width'] != 2 * width or source['height'] != 2 * height or centre['x'] % 2 or centre['y'] % 2:
            raise ValueError(f'The boost gauge frame {length} is not a nearest 2x upscale')
        base, stride = pixels(width, height), source['width'] * 4
        for y in range(height):
            row = source['data'][2 * y * stride:(2 * y + 1) * stride]
            texels = memoryview(row).cast('I')
            if row != source['data'][(2 * y + 1) * stride:(2 * y + 2) * stride] or texels[0::2] != texels[1::2]:
                raise ValueError(f'The boost gauge frame {length} is not a nearest 2x upscale')
            base['data'][y * width * 4:(y + 1) * width * 4] = texels[0::2].tobytes()
        return {**self.emit('boostgauge-' + str(length), base, {'x': centre['x'] // 2, 'y': centre['y'] // 2}),
                'name': str(length)}

    # * the frames keep their names & number from 1 in bar order; turbowarp compiles a numeric literal that names a
    # costume as a string, which zones/hydrocity/bosses/big_shaker.py's frame tables rely on
    def _boost_gauge(self):
        self.gauge_art = [self._gauge_frame(length) for length in range(132)]
        # tails & knuckles have no boost, so a characters build shows the gauge for a sonic player 1 alone
        shown = self.hud_active() & V.s3k_char.eq(0) if self.chars else self.hud_active()
        gauge_x, gauge_y = 74 - self.half, -151
        self.boost_gauge = sprite('boost_gauge', 'boostgauge', [], [receive('boost_gauge_render', 'hud_update', [
            when(shown, [
                costume(add(floor(V.boost * 131 / 100), 1)), go(self.hud_x(gauge_x), gauge_y), show(), front(),
            ], else_=[hide()]),
        ])], [], {'size': 50 * ART_RESOLUTION})

    # a results digit shows its row's points right-aligned, leading zeros blank & the units always drawn, so a zero row
    # reads "0" as LevResults_DisplayScore's blank leading places before the counter's own 0 leave it; a blank one still
    # comes to the front, as the card's layer move back (s3k_menu_render) counts every one of them
    def _result_digit(self):
        result_power = math('10 ^', V.hud_digit_result_place)
        return [
            *(when(V.hud_digit_result.eq(kind), [
                V.hud_digit_value.set(V['s3k_results_' + kind]),
                go(results_digit_x(V.hud_digit_result_place), RESULTS_ROW_Y[kind]),
            ]) for kind in ['time', 'ring', 'total']),
            when((V.hud_digit_result_place > 0) & (V.hud_digit_value < result_power), [front(), hide()], else_=[
                costume(add(floor(V.hud_digit_value / result_power) % 10, 1)), show(), front(),
            ]),
        ]

    # the hud's digit clones, then the results card's (kind 'result')
    def _digits(self):
        digit_setup = [
            *([V.hud_digit_kind.set(kind), V.hud_digit_place.set(digit_place), V.hud_digit_x.set(x),
               V.hud_digit_slot.set(index), clone()] for index, (kind, digit_place, x) in enumerate(self.overlay.slots)),
            *([V.hud_digit_kind.set('result'), V.hud_digit_result.set(row), V.hud_digit_result_place.set(digit_place),
               clone()] for row, digit_place in RESULT_SLOTS),
        ]
        # the digits switch costume by number: the donor's ui_digit_0 to ui_digit_9 are costumes 1 to 10
        if self.donor_names('SA3 HUD Digits') != ['ui_digit_' + str(digit) for digit in range(10)]:
            raise ValueError('The hud digits number their costumes by digit, but the donor orders them otherwise')
        result_digit = self._result_digit()
        play_digit = self.overlay.draw_digit(self.hud_active(), self.hud_x(V.hud_digit_x), show, hide, front)
        self.digits = sprite('hud_digits', 'SA3 HUD Digits', [declare(id) for id in [
            'hud_digit_clone', 'hud_digit_kind', 'hud_digit_place', 'hud_digit_x', 'hud_digit_slot', 'hud_digit_value',
            'hud_digit_result', 'hud_digit_result_place']], [
            receive('hud_digits_reset', 'presentation_init', [when(V.hud_digit_clone.eq(1), [delete_clone()], else_=[hide(), *digit_setup])]),
            script('hud_digit_clone_init', block('control_start_as_clone'), [V.hud_digit_clone.set(1), hide()]),
            # the card's digits show only while it is up; the hud's stay up through the results too
            receive('hud_digits_render', 'hud_update', [when(V.hud_digit_clone.eq(1) & active(), [when(V.hud_digit_kind.eq('result'), [
                when(results_shown(), result_digit, else_=[hide()]),
            ], else_=play_digit)], else_=[hide()])]),
        ], [{'assetId': f'ui_digit_{digit}', 'name': f'ui_digit_{digit}'} for digit in range(10)], {'size': ART_SIZE})

    # whether turbowarp clips sonic at the water line & his stamp, in his wet twin below it; a clipped stamp the line
    # crosses draws a dry & a wet half
    def _sonic_stamp(self):
        view, wet_sonic = self.view, self.wet_sonic
        clip_sonic = (view['runtimeTarget']['runtime'] == 'turbowarp' and wet_sonic is not None
                      and any(self.has(act) for act in self.zone.get('wetActs', [])))
        wet_pose = [when(V.sonic_body_y < V.s3k_water_visual_y, [
            costume(join(wet_sonic['prefix'], block('looks_costumenumbername', {}, {'NUMBER_NAME': 'name'}))),
        ])] if wet_sonic is not None else []
        if not clip_sonic:
            return clip_sonic, [*wet_pose, stamp()]
        return clip_sonic, _waterline_stamp(view, wet_sonic['prefix'], V.sonic_dry_costume)

    # sonic's animation lists, each costume by number
    def _sonic_lists(self):
        sonic_number, animations = self.sonic_number, self.animations
        return [
            *(lists for family, animation in self.sonic_families.items()
              for lists in _animation_lists('sonic_anim_' + family, animation, sonic_number)),
            *(lists for name in self.object_poses
              for lists in _animation_lists('sonic_anim_pose_' + name, animations[name], sonic_number)),
            *self.bar_grip_lists,
            *_animation_lists('sonic_anim_hurt', self.hurt, sonic_number),
            list_('s3k_hurt_lift', [body_lift(centre_up(self.art(name))) for name in self.hurt['right']]),
            *_animation_lists('sonic_anim_spin_charge', self.spin_charge, sonic_number),
            *_animation_lists('sonic_anim_duck', self.duck, sonic_number),
            *_animation_lists('sonic_anim_look_up', self.look_up, sonic_number),
            *_animation_lists('sonic_anim_idle_loop', self.idle_loop, sonic_number),
            *_animation_lists('sonic_anim_victory', self.victory, sonic_number),
            *_animation_lists('sonic_anim_death', self.death, sonic_number),
            *_animation_lists('sonic_anim_push', self.push, sonic_number),
            *(_animation_lists('sonic_anim_idle_wait', self.idle_wait, sonic_number) if js_truthy(self.idle_wait) else []),
        ]

    # the sonic sprite: his pose, boost flash & stamp
    def _sonic(self, player_pose):
        # a boost's first 4 ticks flash him white, unless reduce flashing is on
        boost_flash = (V.s3k_boost_fx_age < 4) & ~V.opt_flash
        appearance = when(~V.sonic_flash_shown.eq(boost_flash), [
            V.sonic_flash_shown.set(boost_flash), brightness(mul(V.sonic_flash_shown, 100)),
        ])
        restore = []
        if self.forms:
            # the browser owns the base hue, so only undo this stamp's change
            active = P1.s3k_super_active
            appearance = [
                when(active, [block('looks_changeeffectby', {'CHANGE': 108}, {'EFFECT': 'COLOR'})]),
                brightness(super_forms.player_light(self.zone['id'], active)), when(boost_flash, [brightness(100)]),
            ]
            restore = [
                when(active, [block('looks_changeeffectby', {'CHANGE': -108}, {'EFFECT': 'COLOR'})]),
                brightness(0),
            ]
        clip_sonic, sonic_stamp = self._sonic_stamp()
        self.sonic = sprite('sonic_render', 'sonic', [
            *([declare('sonic_dry_costume')] if clip_sonic else []),
            *(declare(id) for id in ['sonic_render_angle', 'sonic_run_phase', 'sonic_run_rate', 'sonic_idle_tick',
                                     'sonic_charge_ticks', 'sonic_previous_charge', 'sonic_body_lift', 'sonic_drawn',
                                     'sonic_step', 'sonic_step_last']), declare('sonic_flash_shown', -1),
            *self._sonic_lists(),
        ], [
            receive('sonic_run_reset', 'stage_load', [
                clipping.clear() if clip_sonic else [],
                V.sonic_run_phase.set(0), V.sonic_charge_ticks.set(0), V.sonic_previous_charge.set(0),
                V.sonic_flash_shown.set(-1),
            ]),
            *([receive('sonic_clip_reset', 'presentation_init', [clipping.clear()])] if clip_sonic else []),
            # the pose settles at the first render pass; sonic stamps in his own pass of the player group, unless the
            # blink skips him
            receive('sonic_pose', 'background_render', player_pose),
            # clear the super tint after stamping so the shared sprite cannot carry it into another zone
            receive('sonic_render_tick', 'sonic_render', [
                clipping.clear() if clip_sonic else [],
                when(self.sonic_stamped(), [
                    appearance, sonic_stamp, restore,
                ]),
            ]),
        ], [], {'rotationStyle': 'all around', 'size': 100 * SONIC_SCALE * ART_RESOLUTION})

    # sonic stamps when his pose drew him; a characters build stamps him only while player 1 is sonic
    def sonic_stamped(self):
        drawn = V.sonic_drawn.eq(1)
        if replaces := self.zone.get('bodyReplaced'):
            drawn = drawn & ~replaces(P1)
        return drawn & V.s3k_char.eq(0) if self.chars else drawn

    # the characters' context a renderer's draw takes (engine/presentation/tails_render.py): the view, the polish catalog & pose,
    # which stamps an animation's first frame by facing at rec's feet, upright in the air & on the surface on the ground
    def _characters_context(self, stamp_pose):
        animations = self.character_animations

        def pose(rec, name):
            animation = animations[name]
            angle = V.char_render_angle
            return [
                V.char_render_angle.set(0), when(rec.grounded.eq(1), [V.char_render_angle.set(rec.surface_angle)]),
                self.foot_position(angle, rec), point_in_direction(90 - angle),
                when(rec.facing < 0, [costume(animation['left'][0])], else_=[costume(animation['right'][0])]), stamp_pose(),
            ]

        # the overhead grip costumes pivot at their hands, which meet the painted handle or rail
        def grip_position(rec):
            return [point_in_direction(90), self.place(rec.obj_player_anchor_x - V.camera_x,
                                                       self._wrap_dy(rec.obj_player_anchor_y - V.camera_y))]

        # mushroom hill's vines, parachute, updraft and boss grip. the ramp tumble only holds sonic
        def carrier_tests(rec, character):
            poses = ('twirl', 'hang', 'fan') if self.view.get('mhzCharacters') else None
            return object_pose_tests(rec, character, poses)

        return {'view': self.view, 'polish': self.polish, 'animations': animations, 'pose': pose, 'stamp': stamp_pose,
                'knucklesCarryGrip': self.zone['knucklesCarryGrip'](self.place, self.polish) if 'knucklesCarryGrip' in self.zone else [],
                'gripPosition': grip_position, 'objectPoseTests': carrier_tests}

    # the characters sprite: a non-sonic player 1 after sonic's pass (char_render) & the cpu sidekick
    # first in the player group (sidekick_render), each hidden as sonic is: the blink, a giant ring's hold & the fall
    def _characters(self):
        palettes = self.zone.get('wetCharacters', {}) if any(self.has(act) for act in self.zone.get('wetActs', [])) else {}
        tails_art, knuckles_art = tails_render.media(self.polish), knux_render.media(self.polish)
        self.character_costumes = [*tails_art, *knuckles_art]
        wet_draws = []
        if palettes:
            for character, art in [('tails', tails_art), ('knuckles', knuckles_art)]:
                palette = palettes[character]
                self.character_costumes.extend(wet_art_twins(palette, art, self.emit))
                wet_draws.append(procedure('characters_stamp_' + character,
                                           _waterline_stamp(self.view, palette['prefix'], V.char_dry_costume),
                                           label='stamp ' + character + ' at the waterline'))

        factory = self.zone.get('characterRiders')
        riders = factory(self.polish, self.place, self.view) if factory else {}
        self.character_costumes.extend(riders.get('entries', []))
        self.character_animations = {name: animation for character in self.polish['characters'].values()
                                     for name, animation in character['animations'].items()}
        locals_ = [declare('char_render_angle'), declare('char_carried'), *riders.get('declarations', [])]
        if self.view.get('mhzCharacters'):
            locals_.append(_character_frames(self.character_animations))

        def draw(rec, actor, renderer):
            stamp_pose = (lambda: call('characters_stamp_' + actor)) if palettes else stamp
            ordinary = renderer(rec, self._characters_context(stamp_pose))
            return riders['draw'](rec, actor, ordinary) if riders else ordinary

        def shown(rec):
            normal = self.player_shown(rec) & ~self.blink(rec)
            replaces = self.zone.get('bodyReplaced')
            return normal & ~replaces(rec) if replaces else normal

        # each character's draw is its own procedure, so the editor shows tails & knuckles as separate scripts
        draws = {'characters_draw_tails': draw(P1, 'tails', tails_render.draw),
                 'characters_draw_knuckles': draw(P1, 'knuckles', knux_render.draw)}
        tails = [call('characters_draw_tails')]
        player = [by_char([], tails, [call('characters_draw_knuckles')])]
        if self.forms:
            # clear the super glow after stamping so the shared sprite cannot carry it into another zone
            player.append(when(P1.s3k_super_active, [brightness(0)]))
        if palettes:
            locals_.append(declare('char_dry_costume'))
        target = sprite('characters_render', 'characters', locals_, [
            receive('characters_player', 'char_render', [
                when(active() & ~V.s3k_char.eq(0) & shown(P1), player),
            ]),
            receive('characters_sidekick', 'sidekick_render', [
                when(active() & (V.s3k_sidekick > 0) & ~V.s3k_sidekick.eq(5) & shown(P2), draw(P2, 'tails', tails_render.draw)),
            ]),
            *([receive('characters_clip_reset', 'presentation_init', [clipping.clear()])] if palettes else []),
        ], [], {'rotationStyle': 'all around', 'size': 100 * SONIC_SCALE * ART_RESOLUTION})
        return {**target, 'procedures': [*target['procedures'], *(procedure(id, body) for id, body in draws.items()), *wet_draws]}

    # the GAME / TIME OVER words slide 16 px a tick from past the view's edges, both settling centred over_ticks into
    # the panel; side is -1 for the first word from the left & 1 for OVER from the right
    def over_x(self, side):
        over_ticks = self.over_ticks
        return mul(side * 16, (V.s3k_over_ticks < over_ticks) * (over_ticks - V.s3k_over_ticks))

    # an animated title stamps its art & shows sonic's sprint over it, a frame every 3 ticks
    def _title_draw(self):
        character = [costume(join('hydro-title-char-', V.s3k_character + 1)), go(0, 0), stamp()] if self.chars else []
        if not self.animated_title:
            # the still already includes sonic, so stamp just the chosen mode over the background
            if self.chars:
                return [costume('hydro-title'), go(0, 0), stamp(), *character]
            return [costume('hydro-title'), go(0, 0), show(), front()]
        return [
            costume('hydro-title'), go(0, 0), stamp(), character,
            costume(join('hydro-title-sonic-', floor(V.title_ticks / 3) % len(self.title_sprint) + 1)),
            go(self.title_feet[0] - self.half, 180 - self.title_feet[1]), show(), front(),
        ]

    # the menu sprite: every screen's static art, the results card & the in-level title cards
    # * the act switch's awaited stage_load & stage_clones spend two passes before the next render, which keep the pen
    # layer's last act 1 picture & the menu's last card until overlay_render shows the in-level title card
    def _menu(self):
        both, shown_act = self.both, V[act_shown(self.variant or self.zone.get('apparentAct'))]
        self.over_ticks = over_slide_ticks(self.view)
        self.shown_act = shown_act
        self.title_card_zone = title_card_zone = js_truthy(self.zone.get('titleCard'))
        # an in-level card shows in play & stays up under the pause, where it is stamped as the results card is
        in_level = V.mode.eq('play') | V.mode.eq('pause')
        card_draw = when(V.mode.eq('pause'), [stamp()], else_=[show(), front()])
        # loc_2DD06 (asm 62753): death egg 1 skips the immediate act-2 card and shows it once the launch tube ends
        card_window = ~(_card_age() < 0) & (_card_age() < CARD_TICKS)
        if self.inverted:
            card_window = card_window & ~V.s3k_transition_state.eq(3)
        self.menu = sprite('s3k_menu', 'S3K Menu', [], [receive('s3k_menu_render', 'overlay_render', [
            hide(), *self.menu_extras,
            # the results card & act 2's title card draw over the play view, below the digits that fill the card & the
            # hud's fronted digits & gauge; the pause panel needs this sprite, so under it a card is stamped over the
            # stamped world instead. Obj_LevelResultsInit picks the card's act digit by Apparent_act
            when(results_shown(), [
                costume(join('hydro-results-', shown_act)), go(0, RESULTS_CARD['y']),
                when(V.mode.eq('pause'), [stamp()], else_=[
                    show(), front(), layers_back(len(RESULT_SLOTS) + len(self.overlay.slots) + 3),
                ]),
            ]),
            when(in_level & V.s3k_transition_state.eq(3), [
                costume('hydro-title-card-2'), go(L.s3k_card_slide[V.s3k_transition_ticks + 1], 20), card_draw,
            ]) if both and not self.singleton and not self.inverted else [],
            when(in_level & V.s3k_zone_card & (V.stage_ticks < CARD_TICKS), [
                costume(join('hydro-title-card-', shown_act)), go(L.s3k_card_slide[V.stage_ticks + 1], 20), card_draw,
            ]) if js_truthy(self.multi) and not title_card_zone else [],
            # titleCard: the shown act's card from stage tick s3k_card_at for CARD_TICKS ticks
            when(in_level & card_window, [
                costume(join('hydro-title-card-', shown_act)), go(L.s3k_card_slide[_card_age() + 1], 20), card_draw,
            ]) if title_card_zone else [],
            when(V.mode.eq('title'), self._title_draw()),
            *(when(V.mode.eq(mode), [costume('hydro-' + mode), go(0, 0), show(), front()])
              for mode in [*(['acts'] if self.picker else []), 'controls']),
            when(V.mode.eq('code_character'), [costume('hydro-code-character'), go(0, 0), show(), front()])
            if self.code_character else [],
            when(self.native_pause(), [costume('hydro-pause'), go(self.pause_x, 0), show(), front()]),
            # the options panel sits under the value clones, whichever of them drew before it
            when(V.mode.eq('options'), [costume('hydro-options'), go(0, 0), show(), front(), layers_back(self.option_clones)]),
            when(_over_panel(), [
                when(V.s3k_over.eq(2), [costume('hydro-over-time')], else_=[costume('hydro-over-game')]),
                go(self.over_x(-1), 0), show(), front(),
            ]),
            # the code screen stamps the title (turbowarp's w/o the sprint) under its panel
            when(V.mode.eq('code'), [costume('hydro-title'), go(0, 0), stamp(), costume('hydro-code'), go(0, 0), show(), front()]),
        ])], [], {'size': ART_SIZE})

    def native_pause(self):
        paused = V.mode.eq('pause')
        return paused & ~V.hfr_web_menu if self.view['interpolated'] else paused

    # the picked row, act or rank over the menu's static art, a pass after everything the menu sprite draws
    def _menu_front(self):
        both, pause_x = self.both, self.pause_x
        prompted = V.mode.eq('clear') & self.shown_act.eq(self.last_shown) if both else V.mode.eq('clear')
        local_picks = [['acts', 'act_row']] if self.picker and self.multi is None else []
        picks = [['title', 'title_row'], *local_picks, ['options', 'options_row']]
        self.menu_front = sprite('s3k_menu_front', 'S3K Menu Front', [], [receive('s3k_menu_front_render', 'overlay_front_render', [
            hide(),
            # under the pause the rank is stamped over the stamped card, as the pause pick needs this sprite
            when(results_shown() & (V.s3k_results_rank > 0), [
                when(prompted, [costume(join(join('hydro-rank-', V.s3k_results_rank), '-p'))],
                     else_=[costume(join('hydro-rank-', V.s3k_results_rank))]),
                go(0, RESULTS_CARD['y']),
                when(V.mode.eq('pause'), [stamp()], else_=[show(), front()]),
            ]),
            *(when(V.mode.eq(mode), [self._pick_costume(mode, row), go(0, 0), show(), front()])
              for mode, row in picks),
            when(self.native_pause(), [costume(join('hydro-pause-pick-', V.pause_row)), go(pause_x, 0), show(), front()]),
            when(_over_panel(), [costume('hydro-over-over'), go(self.over_x(1), 0), show(), front()]),
            when(V.mode.eq('code'), [costume(join('hydro-code-pick-', V.s3k_code_slot)), go(0, 0), show(), front()]),
            when(V.mode.eq('code_character'), [
                costume(join('hydro-code-character-', V.s3k_character + 1)), go(0, 0), show(), front(),
            ]) if self.code_character else [],
            when(V.mode.eq('controls'), [costume(join('hydro-controls-keys-', V.opt_keys)), go(0, 0), show(), front()]),
        ])], [], {'size': ART_SIZE})

    # a menu's pick overlay by its row; a characters build's CHARACTER row picks its overlay by the mode
    def _pick_costume(self, mode, row):
        pick = costume(join('hydro-' + mode + '-pick-', V[row]))
        if mode != 'title' or not self.chars:
            return pick
        char_pick = costume(join('hydro-title-char-pick-', V.s3k_character + 1))
        return when(V.title_row.eq(len(self.title_rows) + 1), [char_pick], else_=[pick])

    # the code sprite's clones are the code's characters: the picker's slots on the code screen, shaking w/ a rejected
    # code, and the issued code on the act 2 clear; the original shows the rejection chip under them, or stamps the clear
    # strip's plate & gem row before they draw
    def _code(self):
        W, view, clear_pitch = self.W, self.view, self.clear_pitch
        clear_shown = (V.mode.eq('clear') & self.shown_act.eq(self.last_shown) & ~V.s3k_code.eq('')) if self.next_zone else None
        code_place = V.s3k_code_place
        shake_x = (V.s3k_code_shake > 0) * L.s3k_code_shake_x[V.s3k_code_shake % len(CODE_SHAKE) + 1]
        if self.forms:
            shake_x = shake_x * V.opt_shake
        glyph_x = add(self.code_middle - W / 2, (code_place - (CODE_LENGTH + 1) / 2) * self.code_pitch) + shake_x
        chip_step = -1 * self.step_ticks if view['interpolated'] else -self.frame_ticks
        self.code = sprite('s3k_code', 'S3K Code', [
            *(declare(id) for id in ['s3k_code_clone', 's3k_code_place', 's3k_code_chip']), list_('s3k_code_shake_x', CODE_SHAKE),
        ], [
            receive('s3k_code_reset', 'presentation_init', [when(V.s3k_code_clone, [delete_clone()], else_=[
                hide(), V.s3k_code_place.set(1), repeat(CODE_LENGTH, [clone(), V.s3k_code_place.change(1)]),
            ])]),
            script('s3k_code_clone_init', block('control_start_as_clone'), [V.s3k_code_clone.set(1), hide()]),
            receive('s3k_code_render', 'code_render', [hide(), when(V.s3k_code_clone, [
                when(V.mode.eq('code'), [
                    costume(join('hydro-glyph-', L.s3k_code_entry[code_place])), go(glyph_x, self.code_glyph_y), show(),
                    front(),
                ]),
                when(clear_shown, [
                    costume(join('hydro-glyph-', L.s3k_code_out[code_place])),
                    go(add(self.clear_first - clear_pitch - W / 2, code_place * clear_pitch), self.clear_glyph_y), show(),
                    front(),
                ]) if clear_shown is not None else [],
            ], else_=[
                # the chip outlasts the shake by 40 ticks (60 from s3k_code_tick's shake of 20) & names a code of another
                # issuer (s3k_code_ok -1); it sits under the clones, whichever of them drew before it, and leaving the
                # screen drops it
                when(V.mode.eq('code'), [
                    when(V.s3k_code_shake > 0, [V.s3k_code_chip.set(V.s3k_code_shake + 40)], else_=[
                        when(V.s3k_code_chip > 0, [V.s3k_code_chip.change(chip_step)]),
                    ]),
                    when(V.s3k_code_chip > 0, [
                        when(V.s3k_code_ok.eq(-1), [costume('hydro-code-other')], else_=[costume('hydro-code-invalid')]),
                        go(0, 0), show(), front(), layers_back(CODE_LENGTH),
                    ]),
                ], else_=[V.s3k_code_chip.set(0)]),
                # the clear strip is stamped under every sprite, which it can be since it sits clear of the results card
                # & lives plate
                when(clear_shown, [
                    costume('hydro-clear-strip'), go(0, 0), stamp(), costume(join('hydro-clear-gems-', V.s3k_emerald_count)),
                    stamp(),
                ]) if clear_shown is not None else [],
            ])]),
        ], [], {'size': ART_SIZE})

    # the lives plate shows whenever the stage is live, results included, in the hud panel's pass; its clones show the
    # count's two places in the hud_update pass after it, so they always front over the plate, the tens blank below 10
    # as s3k blanks a leading zero
    # * a blank tens still comes to the front, so the pass always fronts both places & the results card's layers_back
    # counts them
    def _lives(self):
        lives_place, lives_plate, hud_x = V.s3k_lives_place, self.lives_plate, self.hud_x
        # a count digit switches costume by number: the plate's art, then hydro-lives-digit-0 to 9 in order
        lives_digit_zero = [entry['name'] for entry in self.lives_art].index('hydro-lives-digit-0') + 1
        # player 1's plate: the sonic & tails mode keeps sonic's, as s3k's hud shows player 1's icon
        plate = costume('hydro-lives')
        if self.chars:
            plate = by_char([plate], [costume('hydro-lives-tails')], [costume('hydro-lives-knuckles')])
        self.lives = sprite('s3k_lives', 'S3K Lives', [declare(id) for id in ['s3k_lives_clone', 's3k_lives_place']], [
            receive('s3k_lives_reset', 'presentation_init', [when(V.s3k_lives_clone, [delete_clone()], else_=[
                hide(), V.s3k_lives_place.set(1), clone(), V.s3k_lives_place.set(0), clone(),
            ])]),
            script('s3k_lives_clone_init', block('control_start_as_clone'), [V.s3k_lives_clone.set(1), hide()]),
            receive('s3k_lives_render', 'hud_render', [when(V.s3k_lives_clone, [], else_=[when(self.hud_active(), [
                plate, go(hud_x(lives_plate[0]), lives_plate[1]), show(), front(),
            ], else_=[hide()])])]),
            receive('s3k_lives_digits_render', 'hud_update', [when(V.s3k_lives_clone, [when(self.hud_active(), [
                when(lives_place.eq(1) & (V.lives < 10), [front(), hide()], else_=[
                    costume(add(floor(V.lives / math('10 ^', lives_place)) % 10, lives_digit_zero)),
                    go(hud_x(self.lives_digit(lives_place)), lives_plate[1] - 8), show(), front(),
                ]),
            ], else_=[hide()])])]),
        ], [], {'size': ART_SIZE})

    # one clone per live options row shows that row's value at its row's height; the original only makes them
    def _options_sprite(self):
        self.options = sprite('s3k_options', 'S3K Options', [declare(id) for id in ['s3k_options_clone', 's3k_options_slot']], [
            receive('s3k_options_init', 'game_init', [when(V.s3k_options_clone, [delete_clone()], else_=[
                hide(), [[V.s3k_options_slot.set(row), clone()] for row in self.live_rows],
            ])]),
            script('s3k_options_clone_init', block('control_start_as_clone'), [V.s3k_options_clone.set(1), hide()]),
            receive('s3k_options_render', 'overlay_render', [hide(), when(V.s3k_options_clone & V.mode.eq('options'), [
                [when(V.s3k_options_slot.eq(i + 1), [_option_value(id)]) if id else [] for i, id in enumerate(self.option_values)],
                go(self.value_x - self.half, L.s3k_options_y[V.s3k_options_slot]), show(), front(),
            ])]),
        ], [], {'size': ART_SIZE})

    # the zone's world & its own sprites, which the shared ones draw around
    def _zone_world(self):
        zone = self.zone
        c = {'view': self.view, 'acts': self.acts, 'has': self.has, 'both': self.both, 'catalog': self.catalog,
             'polish': self.polish, 'blank': self.blank, 'place': self.place, 'sonicScale': SONIC_SCALE,
             'animationLists': _animation_lists, 'animationIndex': _animation_index, 'animationCostume': _animation_costume}
        self.world = zone['world'](c)
        sprites_hook, media_hook = zone.get('sprites'), zone.get('media')
        zone_sprites = _otherwise(sprites_hook(c) if sprites_hook is not None else None, {})
        zone_media = _otherwise(media_hook(c) if media_hook is not None else None, {})
        self.water_sprites = _otherwise(zone_sprites.get('water'), [])
        self.story_sprites = _otherwise(zone_sprites.get('story'), [])
        self.surface_media, self.story_media = _otherwise(zone_media.get('surface'), []), _otherwise(zone_media.get('story'), [])
        if 'story' in zone:
            story = zone['story'](c)
            self.story_sprites = [*self.story_sprites, *story['story']]
            self.story_media = [*self.story_media, *story['media']]
        self.effects_media = _otherwise(zone_media.get('effects'), [])

    # a new target restarts the lock-on, whose age advances by the ticks each played frame covers
    def _reticle(self):
        reticle_age = V.s3k_reticle_age
        flash = (reticle_age < 18) & ~V.opt_flash if self.forms else reticle_age < 18
        locked_on = ((V.mode.eq('play') | V.mode.eq('pause')) & V.grounded.eq(0)) & (
            (V.target_valid & L.obj_active[V.target_index].eq(1))
            & (V.obj_player_pose.eq('') & (V.air_action_used.eq(0) | V.homing_active)))
        if self.forms and self.chars:
            locked_on = locked_on & V.s3k_char.eq(CHAR['sonic'])
        return sprite('s3k_homing_reticle', 'S3K Homing Reticle',
                      [declare(id) for id in ['s3k_reticle_target', 's3k_reticle_age', 's3k_reticle_tick']], [
            receive('s3k_homing_reticle_render', 'homing_target_render', [when(locked_on, [
                when(~V.s3k_reticle_target.eq(V.target_index), [
                    V.s3k_reticle_target.set(V.target_index), V.s3k_reticle_age.set(0), V.s3k_reticle_tick.set(V.stage_ticks),
                ]),
                when(V.mode.eq('play') & ~V.s3k_reticle_tick.eq(V.stage_ticks), [
                    V.s3k_reticle_tick.set(V.stage_ticks), V.s3k_reticle_age.change(self.step_ticks),
                ]),
                # pixel art can't scale or turn cleanly, so each step of the lock-on is its own costume
                costume('hydro-homing-ring'),
                when(reticle_age < 10, [costume(join('hydro-homing-ring-close-', floor(reticle_age / 2)))], else_=[
                    when(flash, [costume(join('hydro-homing-ring-flash-', floor((reticle_age - 10) / 2)))], else_=[
                        when((floor(reticle_age / 8) % 2).eq(1), [costume('hydro-homing-ring-bob')]),
                    ]),
                ]),
                ghost(0), when(reticle_age < 4, [ghost(100 - reticle_age * 25)]),
                self.place(V.target_x - V.camera_x, self._wrap_dy(V.target_y - V.camera_y)), stamp(),
            ], else_=[V.s3k_reticle_target.set(0)])]),
        ], [], {'rotationStyle': "don't rotate", 'size': ART_SIZE})

    # the homing effects share one record of the dash, taken once per played tick before the trail draws behind sonic:
    # its launch point, travel direction & target while it runs, and the age of its last hit
    def _fx_update(self):
        step_ticks = self.step_ticks
        air_dashing = (V.air_dash_ticks > 0) | (V.dash_recovery_ticks > 0)
        near_target = _sq(V.player_x - _fx('target_x')) + _sq(self._wrap_dy(V.player_y - _fx('target_y'))) < 40 * 40
        body_moved_y = (~self._wrap_dy(V.sonic_body_y - _fx('launch_y')).eq(0) if self.wraps
                        else ~V.sonic_body_y.eq(_fx('launch_y')))
        body_moved = ~V.sonic_body_x.eq(_fx('launch_x')) | body_moved_y
        return when(V.mode.eq('play') & ~_fx('tick').eq(V.stage_ticks), [
            _set_fx('tick', V.stage_ticks), when(_fx('hit_age') < 99, [_set_fx('hit_age', _fx('hit_age') + step_ticks)]),
            when(V.homing_active, [
                when(~_fx('homing'), [_set_fx('homing', 1), _set_fx('launch_x', V.sonic_body_x), _set_fx('launch_y', V.sonic_body_y)]),
                _set_fx('target_x', V.target_x), _set_fx('target_y', V.target_y), _heading_of(V.vx, V.vy),
            ], else_=[
                # homing that ends within 40 px of its target (arrival, a contact defeat, a spring or monitor) hits there;
                # a dash cancelled away from it (landing, a wall, damage) just stops
                when(_fx('homing'), [_set_fx('homing', 0), when(near_target, [_set_fx('hit_age', 0)])]),
                # the untargeted air dash & its recovery aim from their own start point to sonic, steadier than its
                # alternating vy
                when(air_dashing, [
                    when(~_fx('dashing'), [_set_fx('dashing', 1), _set_fx('launch_x', V.sonic_body_x),
                                           _set_fx('launch_y', V.sonic_body_y)]),
                    when(body_moved, [_heading_of(V.sonic_body_x - _fx('launch_x'),
                                                  self._wrap_dy(V.sonic_body_y - _fx('launch_y')))]),
                ], else_=[_set_fx('dashing', 0)]),
            ]),
        ])

    # the ribbon runs from sonic back toward the launch point; after a hit it stays at the target and pulls its tail in
    # as it fades
    # the untargeted air dash draws its fainter, shorter beam, fading through the 8-tick recovery
    def _trail_draw(self):
        trail_length = V.s3k_trail_length
        trail_span = math('sqrt', _sq(V.s3k_trail_x - _fx('launch_x'))
                          + _sq(self._wrap_dy(V.s3k_trail_y - _fx('launch_y'))))
        return [
            when(active() & detailed(), [
                V.s3k_trail_length.set(0), V.s3k_trail_fade.set(0),
                *_trail_shape('hydro-homing-trail-', 1, len(self.trail_lengths), 0),
                when(_fx('homing'), [V.s3k_trail_x.set(V.sonic_body_x), V.s3k_trail_y.set(V.sonic_body_y)], else_=[
                    when(_fx('dashing'), [
                        V.s3k_trail_x.set(V.sonic_body_x), V.s3k_trail_y.set(V.sonic_body_y),
                        *_trail_shape('hydro-homing-dash-', self.dash_scale, self.dash_max_index, 20),
                        when(V.air_dash_ticks.eq(0), [V.s3k_trail_fade.set((8 - V.dash_recovery_ticks) / 8)]),
                    ], else_=[when(_fx('hit_age') < 8, [
                        V.s3k_trail_x.set(_fx('target_x')), V.s3k_trail_y.set(_fx('target_y')),
                        V.s3k_trail_fade.set(_fx('hit_age') / 8),
                    ])]),
                ]),
                when(_fx('homing') | _fx('dashing') | (_fx('hit_age') < 8), [
                    V.s3k_trail_length.set(trail_span * (1 - V.s3k_trail_fade)),
                ]),
                when(trail_length > 4, [
                    V.s3k_trail_index.set(math('ceiling', trail_length / (self.trail_step * V.s3k_trail_scale))),
                    when(V.s3k_trail_index > V.s3k_trail_max_index, [V.s3k_trail_index.set(V.s3k_trail_max_index)]),
                    costume(join(V.s3k_trail_art, V.s3k_trail_index)), point_in_direction(_fx('dir')),
                    ghost(V.s3k_trail_ghost_base + V.s3k_trail_fade * (100 - V.s3k_trail_ghost_base)),
                    self.place(V.s3k_trail_x - V.camera_x, self._wrap_dy(V.s3k_trail_y - V.camera_y)), stamp(),
                ]),
            ]),
        ]

    def _trail(self):
        fx_reset = [_set_fx('tick', -1), _set_fx('homing', 0), _set_fx('dashing', 0), _set_fx('hit_age', 99)]
        return sprite('s3k_homing_trail', 'S3K Homing Trail', [declare(id) for id in [
            's3k_trail_art', 's3k_trail_length', 's3k_trail_x', 's3k_trail_y', 's3k_trail_fade', 's3k_trail_scale',
            's3k_trail_max_index', 's3k_trail_ghost_base', 's3k_trail_index']], [
            receive('s3k_homing_fx_reset', 'stage_load', fx_reset),
            # the record updates on the trail's pass, which runs every frame before the impact draws
            receive('s3k_homing_trail_render', 'trail_render', [self._fx_update(), self._trail_draw()]),
        ], [], {'rotationStyle': 'all around', 'size': ART_SIZE})

    # the white shock ring plays over the 10 ticks after a hit, in front of sonic
    def _impact(self):
        visible = active() & detailed() & (_fx('hit_age') < 10)
        impact_draw = [when(visible & ~V.opt_flash if self.forms else visible, [
            costume(join('hydro-homing-impact-', floor(_fx('hit_age') / 2))),
            self.place(_fx('target_x') - V.camera_x, self._wrap_dy(_fx('target_y') - V.camera_y)), stamp(),
        ])]
        return sprite('s3k_homing_impact', 'S3K Homing Impact', [], [
            receive('s3k_homing_impact_render', 'impact_render', impact_draw),
        ])

    # each spark owns one slot of a 12-tick cycle: through the dash it respawns at sonic on its own tick w/ a fixed
    # jitter & drift, then shrinks, fades & falls for the 12 ticks until its next turn; the sprite stamps them in slot
    # order
    def _sparks(self):
        spark_slots, step_ticks = self.spark_slots, self.step_ticks
        if not spark_slots:
            return []
        spark_table = _spark_table(spark_slots)
        spark_slot = V.s3k_spark_slot + 1

        def spark(name):
            return L['s3k_spark_' + name][spark_slot]

        def spark_put(name, value):
            return replace('s3k_spark_' + name, spark_slot, value)

        def each_spark(body):
            return [V.s3k_spark_slot.set(0), repeat(spark_slots, [*body, V.s3k_spark_slot.change(1)])]

        spark_age = spark('age')
        spark_update = when(V.mode.eq('play') & ~V.s3k_spark_tick.eq(V.stage_ticks), [
            V.s3k_spark_tick.set(V.stage_ticks),
            each_spark([when(spark_age < spark_slots, [spark_put('age', spark_age + step_ticks)])]),
            when(V.homing_active, [
                V.s3k_spark_slot.set(V.stage_ticks % spark_slots),
                spark_put('x', V.sonic_body_x + spark('jitter_x')), spark_put('y', V.sonic_body_y + spark('jitter_y')),
                spark_put('vx', spark('drift_x') - V.vx * 0.03), spark_put('vy', spark('drift_y') - V.vy * 0.03),
                spark_put('age', 0),
            ]),
        ])
        fall = mul(0.03, _sq(spark_age))
        spark_draw = when(active() & detailed(), each_spark([when(spark_age < spark_slots, [
            self.place(spark('x') + spark('vx') * spark_age - V.camera_x,
                       self._wrap_dy(spark('y') + spark('vy') * spark_age - fall - V.camera_y)),
            costume(join('hydro-homing-spark-', floor(spark_age * 4 / spark_slots))), ghost(spark_age * (100 / spark_slots)),
            stamp(),
        ])]))
        # doomsday has no homing attack; keep the shared sprite for multi-zone builds but omit the per-frame render pass
        scripts = [receive('s3k_homing_sparks_reset', 'stage_load',
                           [*each_spark([spark_put('age', spark_slots)]), V.s3k_spark_tick.set(-1)])]
        if self.zone['id'] != 'doomsday':
            scripts.append(receive('s3k_homing_sparks_render', 'sparks_render', [spark_update, spark_draw]))
        return [sprite('s3k_homing_sparks', 'S3K Homing Sparks', [
            *(declare(id) for id in ['s3k_spark_slot', 's3k_spark_tick']),
            *(list_('s3k_spark_' + name, [spark_slots if name == 'age' else 0] * spark_slots)
              for name in ['age', 'x', 'y', 'vx', 'vy']),
            *(list_('s3k_spark_' + name, [row[i] for row in spark_table])
              for i, name in enumerate(['jitter_x', 'jitter_y', 'drift_x', 'drift_y'])),
        ], scripts)]

    # the world, the objects & the effects stamp, so the clones left are the same in each act, far under the native 300
    # ceiling
    def _clone_budget(self):
        counts = {'hud': len(self.overlay.slots), 'results': len(RESULT_SLOTS), 'options': self.option_clones, 'lives': 2,
                  'code': 0 if self.standalone else CODE_LENGTH}
        budget = {**counts, 'total': sum(counts.values())}
        clone_budget = {'act' + str(act): budget for act in self.acts}
        clone_budget['peak'] = max(clone_budget['act' + str(act)]['total'] for act in self.acts)
        return clone_budget

    # the presentation's targets, stage declarations & media in the archive's order
    def _result(self, homing_targets):
        world, lite, standalone = self.world, self.lite, self.standalone
        water_sprites, story_sprites, shield_targets = self.water_sprites, self.story_sprites, self.shield_targets
        clone_budget = self._clone_budget()
        # the body centre is shared w/ the shield, boost and particle sprites
        body_declarations = [{**declare(id), 'name': id} for id in ['sonic_body_x', 'sonic_body_y']]
        fx_declarations = [{**declare(id, 99 if id.endswith('hit_age') else -1 if id.endswith('tick') else 0), 'name': id}
                           for id in FX_IDS]
        behind_sprites = [*world['targets'], self.sonic, *([] if self.characters is None else [self.characters]),
                          self.boost_effect, self.spin_dust, *shield_targets, self.particles,
                          *([] if self.air_target is None else [self.air_target])]
        return {
            'targets': [*behind_sprites, self.hud, self.boost_gauge, self.digits, self.lives, self.menu, self.menu_front,
                        *([] if standalone else [self.code]), *water_sprites, *homing_targets, *story_sprites,
                        self.options],
            'stageDeclarations': [
                *world['declarations'], *body_declarations, *fx_declarations, *fence_declarations(self.view),
                list_('s3k_options_y', self.option_y), *([] if lite else [list_('s3k_pause_slide', self.pause_slide)]),
                *([list_('s3k_card_slide', self.card_slide)] if self.both or self.title_card_zone or self.multi else []),
            ],
            'fencedTargets': [t['name'] for t in [*behind_sprites, *water_sprites, *homing_targets, *story_sprites]],
            # the world sprites select costumes only by number, so the build ships their costumes under two-character
            # names
            'compactTargets': [t['name'] for t in world['targets']],
            'media': self._media(),
            # the costume lists the pose tables number by, which the build compares w/ the sprites it assembles
            'numberedCostumes': {'sonic': self.sonic_costumes, 'boost': self.boost_costumes},
            'assets': self.assets, 'procedures': world['procedures'], 'cloneBudget': clone_budget,
        }

    # every shared sprite's media entry, w/ the zone's own between them
    def _media(self):
        polish = self.polish
        shields_media = [a for a in polish['boost'] if a.get('kind') in ('fireShield', 'lightningShield', 'bubbleShield')]
        shield_entries = {t['name']: shields_media for t in self.shield_targets}
        if self.inverted:
            by_name = {entry['name']: entry for entry in shields_media}
            flipped = {name: self.emit(name + '-flip-y', *_flip_y_art(by_name[name])) for name in _SHIELD_YFLIP_FRAMES}
            shield_entries['S3K Shield Front'] = [*shields_media, *flipped.values()]
            shield_entries['S3K Shield Rear'] = [*shields_media, flipped['hydro-polish-lightningShield-4']]
        icons = monitor.icon_art(self.catalog, self.zone['id'], self.chars, self.emit)
        return [
            *self.world['media'],
            {'targetName': 'S3K Menu', 'entries': self.menu_art, 'bitmapResolution': ART_RESOLUTION},
            {'targetName': 'S3K Menu Front', 'entries': self.front_art, 'bitmapResolution': ART_RESOLUTION},
            {'targetName': 'sonic', 'entries': [*self.sonic_art, *self.wet_art, *self.extra_art],
             'bitmapResolution': ART_RESOLUTION,
             'scale': SONIC_SCALE},
            # a characters build's tails & knuckles (assets/characters-catalog.json), drawn at sonic's scale
            *([{'targetName': 'characters', 'entries': self.character_costumes,
                'bitmapResolution': ART_RESOLUTION, 'scale': SONIC_SCALE}] if self.chars else []),
            {'targetName': 'boost', 'entries': self.boost_art, 'bitmapResolution': ART_RESOLUTION},
            {'targetName': 'S3K Spin Dust', 'entries': [a for a in polish['boost'] if a.get('kind') == 'spinDust'],
             'bitmapResolution': ART_RESOLUTION},
            *({'targetName': t['name'], 'entries': shield_entries[t['name']], 'bitmapResolution': ART_RESOLUTION}
              for t in self.shield_targets),
            {'targetName': self.particles['name'],
             'entries': [a for a in polish['boost'] if a.get('kind') in ('invincibility', 'lightningSpark')],
             'bitmapResolution': ART_RESOLUTION},
            *([{'targetName': monitor.ICON_TARGET, 'entries': icons, 'bitmapResolution': ART_RESOLUTION}] if icons else []),
            *([] if self.air_media is None else [self.air_media]),
            *self.surface_media,
            {'targetName': 'S3K Homing Reticle', 'entries': self.reticle_frames, 'bitmapResolution': ART_RESOLUTION},
            {'targetName': 'S3K Homing Trail', 'entries': self.trail_frames, 'bitmapResolution': ART_RESOLUTION},
            {'targetName': 'S3K Homing Impact', 'entries': self.impact_frames},
            *([{'targetName': 'S3K Homing Sparks', 'entries': self.spark_frames}] if self.spark_slots else []),
            *self.story_media, *self.effects_media,
            {'targetName': 'S3K Options', 'entries': self.option_art, 'bitmapResolution': ART_RESOLUTION},
            *([] if self.standalone else [{'targetName': 'S3K Code', 'entries': self.code_art,
                                           'bitmapResolution': ART_RESOLUTION}]),
            *self.overlay.media,
            {'targetName': 'S3K Lives', 'entries': self.lives_art, 'bitmapResolution': ART_RESOLUTION},
            # the gauge's art was drawn at half the sprite's size (scale 0.5), so its sprite draws at 100%
            {'targetName': 'boostgauge', 'entries': self.gauge_art, 'bitmapResolution': ART_RESOLUTION, 'scale': 0.5},
        ]


# donor & donor_names read the preserved sa3 costumes, tier the archive tier's levers (liteArt), and multi & standalone
# are engine/game.py create_game's. every param: engine/NOTES.md#create_presentation; the zones call w/ these keywords,
# so the signature stays flat (noqa PLR0913)
# * an asset entry's sha256 is of python's png bytes, which python's zlib encodes apart from node's; the pixels match
def create_presentation(  # noqa: PLR0913
        *, zone: PresentationDescriptor, catalog, view, acts, tier, ui_root, donor, donor_names,
        multi: MultiZone | None = None, standalone=False):
    for key, _ in js_entries(zone):
        if key not in PRESENTATION_FIELDS:
            raise ValueError('Unknown presentation descriptor field ' + key)
    lite = tier.get('liteArt') if isinstance(tier, dict) else None
    if not isinstance(lite, bool):
        raise ValueError("createPresentation takes the archive tier's levers (tools/core/tiers.mjs)")
    presentation = _PresentationBuilder(zone, catalog, view, acts, lite, multi, standalone)
    return presentation.build(ui_root, donor, donor_names)
