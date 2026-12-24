# engine/presentation/zone_select.py
# the multi-zone project's zone select: the act select screen w/ the held zones listed & the picked zone's act cards

import hashlib
import math
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from engine.core.blocks import V, block, costume, declare, flag, go, join, receive, script, when
from engine.core.js_compat import js_round, node_resolve
from engine.presentation.stage import (ART_RESOLUTION, ART_SIZE, DEEP, INK, SKY, WHITE, act_card,
                                 act_cards_bottom, clone, cropped, front, hide, layers_back, menu_tab, show)
from engine.presentation.raster import pixels, png, read_png
from engine.world.terrain import sprite

ZONE_SELECT_NAME = 'S3K Zone Select'


# a held zone on the zone select
class HeldZone(TypedDict):
    # its name on the list, e.g. HYDROCITY ZONE
    title: str
    # act -> the path of the act's start png its own act select shows
    shot: Callable[[int], str]


# zones are the held zones in order; the overlay retitles the act select ZONE SELECT over picked-zone cards:
# engine/NOTES.md#create_zone_select
# * an entry's sha256 is of python's png bytes, which python's zlib encodes apart from node's; the pixels match
def create_zone_select(*, view, zones: list[HeldZone], ui_root):
    W = view['width']
    list_y = act_cards_bottom(W) + 30

    # one tab as wide as the longest zone name & the place (n / N) after it as wide as the widest, centred together on the
    # band, so cycling the zones keeps both still at any count; a picked tab's slant & chip reach 56 px past its width
    probe = pixels(1, 1)

    def place(k):
        return str(k + 1) + ' / ' + str(len(zones))

    # js's Math.max() of no zones is -Infinity
    tab_width = 36 + max((probe['styledWidth'](zone['title'], 2, 0.25) for zone in zones), default=-math.inf)
    place_width = max((probe['styledWidth'](place(k), 2, 0.25) for k in range(len(zones))), default=-math.inf)
    tab_x = js_round((W - (tab_width + 56 + 12 + place_width)) / 2)
    place_right = tab_x + tab_width + 56 + 12 + place_width
    photos = [[read_png(Path(zone['shot'](act)).read_bytes()) for act in (1, 2)] for zone in zones]

    # zone k's whole overlay w/ act picked framed (None frames neither)
    def screen(k, picked):
        canvas = pixels(W, 360)
        # the heading's band covers ACT SELECT
        canvas['slant'](14, 14, canvas['styledWidth']('ZONE SELECT', 4, 0.3) + 40, 46, 0.45, [*DEEP, 255])
        canvas['type']('ZONE SELECT', 30, 22, scale=4, color=WHITE, outline=INK, lean=0.3)
        for act in (1, 2):
            act_card(canvas, W, photos[k][act - 1], act, act == picked)
        # the list's band covers the zone title; the picked zone's tab is yellow, its place right of it
        canvas['slant'](20, list_y - 6, W - 40, 38, 0.45, [*DEEP, 255])
        menu_tab(canvas, zones[k]['title'], tab_x, list_y, tab_width, True)
        canvas['type'](place(k), place_right, list_y + 6, scale=2, color=SKY, lean=0.25, align='right')
        canvas['type']('UP / DOWN ZONE', W - 18, list_y + 36, color=SKY, lean=0.3, align='right')
        return canvas

    def entry(name, canvas):
        crop, pivot = cropped(canvas)
        data = png(crop)
        return {'name': name, 'path': node_resolve(ui_root, name + '.png'), 'bytes': data, 'width': crop['width'],
                'height': crop['height'], 'pivot': pivot, 'bitmapResolution': 1,
                'sha256': hashlib.sha256(data).hexdigest()}

    bases = [screen(k, None) for k in range(len(zones))]

    # the act's card overlay: each pixel its pick changes on a zone's base, opaque, so drawn over the base it gives that
    # zone's whole overlay exactly
    # * the frame & label are all a pick changes, the photo staying, so every zone's overlay must come out the same
    def pick_overlay(act):
        overlays = []
        for k, base in enumerate(bases):
            picked, overlay = screen(k, act)['data'], pixels(W, 360)
            for at in range(0, len(picked), 4):
                if picked[at:at + 4] != base['data'][at:at + 4]:
                    if picked[at + 3] != 255:
                        raise ValueError('The zone select\'s act ' + str(act) + ' pick changes a pixel to a see-through one')
                    overlay['data'][at:at + 4] = picked[at:at + 4]
            overlays.append(overlay)
        if any(overlay['data'] != overlays[0]['data'] for overlay in overlays):
            raise ValueError('The zone select\'s act ' + str(act) + ' pick differs between zones')
        return overlays[0]

    entries = [*(entry('s3k-zone-pick-' + str(k + 1), base) for k, base in enumerate(bases)),
               *(entry('s3k-zone-pick-act-' + str(act), pick_overlay(act)) for act in (1, 2))]

    # it draws over the act select's front art (sent right after overlay_front_render) & hides for a zone entry's clear;
    # the original draws the picked base & its one clone the act overlay, the clone made at the flag & each entry's clear
    # * receivers start top layer down, so the clone goes front, then the original front & back under it: clone on top
    target = sprite('s3k_zone_select', ZONE_SELECT_NAME, [declare('s3k_zone_select_clone')], [
        flag('s3k_zone_select_start', [clone()]),
        script('s3k_zone_select_clone_init', block('control_start_as_clone'), [
            V.s3k_zone_select_clone.set(1), hide(), front(),
        ]),
        receive('s3k_zone_select_renew', 's3k_zone_clear', [when(~V.s3k_zone_select_clone, [clone()])]),
        receive('s3k_zone_select_draw', 's3k_zone_select_render', [
            when(V.mode.eq('acts'), [
                when(V.s3k_zone_select_clone, [
                    costume(join('s3k-zone-pick-act-', V.act_row)), go(0, 0), show(), front(),
                ], else_=[
                    costume(join('s3k-zone-pick-', V.s3k_zone_pick)), go(0, 0), show(), front(), layers_back(1),
                ]),
            ], else_=[hide()]),
        ]),
    ], [], {'size': ART_SIZE})
    media = {'targetName': ZONE_SELECT_NAME, 'entries': entries, 'bitmapResolution': ART_RESOLUTION}
    return {'target': target, 'media': media}
