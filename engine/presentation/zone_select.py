# engine/presentation/zone_select.py
# scroll held zones over the shared menu backdrop, with one preview per public stage

import hashlib
from collections.abc import Callable
from functools import reduce
from pathlib import Path
from typing import TypedDict

from engine.core.blocks import V, block, costume, declare, flag, go, join, or_, receive, script, when
from engine.core.js_compat import js_round, node_resolve
from engine.core.maps import BY_ID, zone_maps
from engine.player.characters import characters_live
from engine.presentation.raster import pixels, png, read_png
from engine.presentation.stage import (ART_RESOLUTION, ART_SIZE, DEEP, SKY, act_card, act_cards_bottom, clone, cropped,
                                       front, hide, layers_back, menu_tab, show)
from engine.world.terrain import sprite

ZONE_SELECT_NAME = 'S3K Zone Select'


class HeldZone(TypedDict):
    id: str
    index: int
    title: str
    acts: list[int]
    shot: Callable[[int], str]


def _previews(zone):
    sources = {row['shown']: row['preview'] for row in zone_maps(zone['id']) if row['selectable']}
    return {act: read_png(Path(zone['shot'](sources[act])).read_bytes()) for act in zone['acts']}


def _zone_list(canvas, zones, picked):
    width = canvas['width']
    top = act_cards_bottom(width) + 24

    def place(index):
        return f'{index + 1} / {len(zones)}'

    tab_width = 36 + max(canvas['styledWidth'](zone['title'], 2, 0.25) for zone in zones)
    place_width = max(canvas['styledWidth'](place(k), 2, 0.25) for k in range(len(zones)))
    tab_x = js_round((width - (tab_width + 68 + place_width)) / 2)
    right = tab_x + tab_width + 68 + place_width
    canvas['slant'](20, top - 5, width - 40, 36, 0.45, DEEP)
    menu_tab(canvas, zones[picked]['title'], tab_x, top, tab_width, True)
    canvas['type'](place(picked), right, top + 6, scale=2, color=SKY, lean=0.25, align='right')
    if len(zones) > 1:
        for offset, y in [(-1, top - 15), (1, top + 34)]:
            title = zones[(picked + offset) % len(zones)]['title']
            canvas['type'](title, tab_x + 18, y, color=SKY, lean=0.25)


# the selector's clone draws only the changing pixels of a paired card. single stages bake in their centred frame
def _pick_overlay(width, photo, act):
    base, picked, overlay = (pixels(width, 360) for _ in range(3))
    act_card(base, width, photo, act, False)
    act_card(picked, width, photo, act, True)
    for at in range(0, len(picked['data']), 4):
        pixel = picked['data'][at:at + 4]
        if pixel != base['data'][at:at + 4]:
            if pixel[3] != 255:
                raise ValueError(f'Act {act} highlight must be opaque')
            overlay['data'][at:at + 4] = pixel
    return overlay


def create_zone_select(*, view, zones: list[HeldZone], ui_root):
    width = view['width']

    def entry(name, canvas):
        crop, pivot = cropped(canvas)
        data = png(crop)
        return {'name': name, 'path': node_resolve(ui_root, name + '.png'), 'bytes': data, 'width': crop['width'],
                'height': crop['height'], 'pivot': pivot, 'bitmapResolution': 1,
                'sha256': hashlib.sha256(data).hexdigest()}

    entries, single, pair = [], [], None
    # an alternate map can belong to the same public stage, as in sky sanctuary
    knuckles = [zone for zone in zones if any(3 in row['modes'] and row['shown'] in zone['acts']
                                             for row in zone_maps(zone['id']))]
    lock_on = any(BY_ID[zone['id']]['issuer'] >= BY_ID['mushroom-hill']['issuer'] for zone in zones)
    alternate = (characters_live(view) or lock_on) and knuckles and len(knuckles) != len(zones)
    pick = costume(join('s3k-zone-pick-', V.s3k_zone_pick))
    if alternate:
        pick = when(V.s3k_character.eq(3), [costume(join('s3k-zone-pick-k-', V.s3k_zone_pick))], else_=[pick])
    for k, zone in enumerate(zones):
        photos = _previews(zone)
        canvas = pixels(width, 360)
        singleton = len(photos) == 1
        if singleton:
            single.append(V.s3k_zone_pick.eq(zone['index']))
        elif pair is None:
            pair = photos
        for act, photo in photos.items():
            act_card(canvas, width, photo, act, singleton, singleton)
        if alternate and zone in knuckles:
            card = pixels(width, 360)
            card['data'][:] = canvas['data']
            _zone_list(card, knuckles, knuckles.index(zone))
            entries.append(entry('s3k-zone-pick-k-' + str(zone['index']), card))
        _zone_list(canvas, zones, k)
        entries.append(entry('s3k-zone-pick-' + str(zone['index']), canvas))

    highlight = [hide(), front()]
    if pair is not None:
        for act, photo in pair.items():
            entries.append(entry('s3k-zone-pick-act-' + str(act), _pick_overlay(width, photo, act)))
        highlight = [costume(join('s3k-zone-pick-act-', V.act_row)), go(0, 0), show(), front()]
        if single:
            highlight = [when(reduce(or_, single), [hide(), front()], else_=highlight)]

    # the clone goes front, then the original front & back under it. a zone entry renews the clone after the clear
    target = sprite('s3k_zone_select', ZONE_SELECT_NAME, [declare('s3k_zone_select_clone')], [
        flag('s3k_zone_select_start', [clone()]),
        script('s3k_zone_select_clone_init', block('control_start_as_clone'), [
            V.s3k_zone_select_clone.set(1), hide(), front(),
        ]),
        receive('s3k_zone_select_renew', 's3k_zone_clear', [when(~V.s3k_zone_select_clone, [clone()])]),
        receive('s3k_zone_select_draw', 's3k_zone_select_render', [
            when(V.mode.eq('acts'), [
                when(V.s3k_zone_select_clone, highlight, else_=[
                    pick, go(0, 0), show(), front(), layers_back(1),
                ]),
            ], else_=[hide()]),
        ]),
    ], [], {'size': ART_SIZE})
    media = {'targetName': ZONE_SELECT_NAME, 'entries': entries, 'bitmapResolution': ART_RESOLUTION}
    return {'target': target, 'media': media}
