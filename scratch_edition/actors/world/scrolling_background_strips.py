# scratch_edition/actors/world/scrolling_background_strips.py
# the scrolling background strips sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, ceiling, change, div, elif_, else_, eq, floor, go_to, gt, if_, integer, item, length, lt, mod,
    mul, Note, note, num, or_, repeat, repeat_until, round_, set_, set_effect, stamp, sub, switch_costume, text,
    var,
)

actor = Sprite('Scrolling background strips', layer=57, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'BG row': 0,
    'BG count': 0,
    'BG x': 0,
    'BG y': 0,
    'BG image': 0,
    'BG vertical shift': 0,
    'BG horizontal shift': 0,
    'BG origin x': 0,
    'BG origin y': 0,
    'BG scene': 0,
    'ship hull slot': 0,
    'wet book': 0,
    'wet step': 0,
    'wet source': 0,
    'wet camera': 0,
    'wet clock': 0,
    'wet row': 0,
    'wet last': 0,
    'wet top': 0,
    'wet scroll': 0,
    'wet x': 0,
    'wet panel': 0,
    'wet slot': 0,
    'IceCap draw i': 1,
    'MGZ2 bg cursor': 1,
    'Launch Base sky row': 0,
    'Launch Base sky camera': 0,
    'Launch Base sky phase': 0,
    'Launch Base sky top': 0,
    'Launch Base sky shake': 0,
    'MGZ2 fade delta': 0,
    'city layer': 0,
    'city horizon': 0,
    'city light': 0,
    'city look': 0,
    'city pose': 0,
    'sunset step': 0,
    'sunset strength': 0,
    'sunset shift': 0,
    'harbor row': 0,
    'harbor horizon': 0,
    'harbor camera': 0,
    'harbor clock': 0,
    'harbor phase': 0,
    'harbor left': 0,
}
actor.lists = actor_data.lists('world.scrolling_background_strips')
actor.costumes = actor_data.costumes('world.scrolling_background_strips')
# the ship hull's level anchor, in its own file since every list in the sprite's file joins the project
SHIP_HULL = actor_data.baked_list('world.scrolling_background_strips.origins', 'ship hull')


@actor.define('stamp one background strip', at=(40, 40))
def stamp_one_background_strip():
    switch_costume('49')
    go_to(var('BG x'), var('BG y'))
    switch_costume(var('BG image'))
    stamp()


@actor.define('wrap a background strip horizontally', at=(40, 240))
def wrap_a_background_strip_horizontally():
    set_('BG x', 16 - (16 + var('BG horizontal shift')) % 512)
    call('stamp one background strip')
    with if_(lt(var('BG x'), text(-16))):
        change('BG x', 512)
        call('stamp one background strip')


@actor.define(
    'draw selected background strips',
    at=(40, 500),
    note=Note(
        'Draws one scene from its rows in the BG tables. Every row scrolls with the camera at its own rate. BG '
        'drift also moves a row by itself, in 64ths of a pixel per tick. Only the Marble Garden 1 clouds drift.',
        at=(400, 500),
        size=(340, 130),
        minimized=True,
    ),
)
def draw_selected_background_strips():
    set_('BG origin x', item('BG anchor x', var('BG scene')))
    with if_(and_(eq(var('campaign act index'), num(2)), eq(var('BG scene'), num(41)))):
        change('BG origin x', 0 - item('scene registers', 480))
    set_('BG origin y', item('BG anchor y', var('BG scene')))
    set_(
        'BG vertical shift',
        round_((var('camera_y') - var('BG origin y')) * item('BG y rate', var('BG scene')) / 32),
    )
    with repeat(var('BG count')):
        set_(
            'BG horizontal shift',
            round_(
                div(
                    add(
                        (var('camera_x') - var('BG origin x')) * item('BG x rate', var('BG row')),
                        var('stage_ticks') * item('BG drift', var('BG row')),
                    ),
                    64,
                ),
            ),
        )
        set_('BG y', 180 - (item('BG top', var('BG row')) + var('BG vertical shift')) % 360)
        set_('BG image', item('BG image 1', var('BG row')))
        call('wrap a background strip horizontally')
        with if_(lt(var('BG y') - item('BG height', var('BG row')), text(-180))):
            change('BG y', 360)
            call('wrap a background strip horizontally')
        change('BG row', 1)


@actor.define(
    'read compact background state',
    at=(680, 40),
    note=Note(
        'Dead branches removed; keeps AIZ fire 14/15, map/water scenes, BG cues, and aliases routes 27..38 to acts '
        '1..12.',
        at=(1040, 40),
        size=(340, 130),
        minimized=True,
    ),
)
def read_compact_background_state():
    set_('BG scene', var('campaign act index'))
    with if_(and_(eq(var('campaign act index'), 2), eq(var('s3k_display_act'), 1))):
        set_('BG scene', 14)
    with if_(and_(eq(var('campaign act index'), 2), eq(var('aiz_world_state'), 6))):
        set_('BG scene', 15)
    with if_(and_(eq(var('campaign act index'), 9), gt(var('camera_native_x'), text(14815)))):
        set_('BG scene', 22)
    with if_(
        and_(
            eq(var('campaign act index'), 10),
            or_(
                eq(var('icz_act2_seam_palette'), 1),
                and_(eq(var('icz_act2_seam_palette'), -1), lt(var('camera_native_x'), text(1984))),
            ),
        ),
    ):
        set_('BG scene', 24)
    with if_(
        and_(
            eq(var('campaign act index'), 10),
            or_(
                eq(var('icz_act2_cave'), 1),
                and_(
                    eq(var('icz_act2_cave'), -1),
                    and_(
                        lt(var('camera_native_x'), text(13984)),
                        or_(
                            lt(var('camera_y'), text(-1935)),
                            and_(lt(var('camera_native_x'), text(4256)), lt(var('camera_y'), text(-1519))),
                        ),
                    ),
                ),
            ),
        ),
    ):
        set_('BG scene', 23)
    with if_(
        and_(
            eq(var('campaign act index'), 12),
            or_(
                eq(var('lbz_water_full'), 1),
                and_(eq(var('lbz_water_full'), -1), lt(var('camera_y') + 112, var('s3k_water_visual_y'))),
            ),
        ),
    ):
        set_('BG scene', 26)
    with if_(eq(var('BG cue act'), var('campaign act index'))):
        with if_(and_(gt(var('BG cue scene'), text(0)), lt(var('BG cue scene'), text(39)))):
            set_('BG scene', var('BG cue scene'))
        with if_(eq(var('BG cue scene'), -1)):
            set_('BG scene', 0)
    with if_(
        and_(
            eq(var('campaign act index'), 12),
            or_(eq(var('lbz_egg_swapped'), 1), gt(var('lbz2_bg_mode'), text(0))),
        ),
    ):
        set_('BG scene', 0)
    with if_(or_(eq(item('BG delegated acts', var('campaign act index')), 1), eq(var('opt_detail'), 1))):
        set_('BG scene', 0)


@actor.define(
    'stamp fire overlay',
    at=(680, 1800),
    note=Note(
        'AIZ 4-phase fire from scene registers (189,192,197); 47-48 & 50-51 skip fence 49.',
        at=(1040, 1800),
        size=(340, 115),
        minimized=True,
    ),
)
def stamp_fire_overlay():
    set_('BG y', floor(item('scene registers', integer(192)) / 65536))
    with if_(eq(item('scene registers', integer(197)), num(2))):
        change('BG y', -144)
    with elif_(lt(item('scene registers', integer(189)), 6)):
        set_('BG y', 328 + (var('BG y') + 40) % 128)
    with else_():
        set_('BG y', var('BG y') * 1.6 - 262)
    set_('BG image', 47 + floor(var('stage_ticks') / 4) % 4)
    with if_(gt(var('BG image'), 48)):
        change('BG image', 1)
    set_('BG x', num(0))
    call('stamp one background strip')


@actor.when_received('background_render', at=(1320, 40))
def on_background_render():
    call('read compact background state')
    call('select encounter sky scene')
    call('select AIZ2 ship sky scene')
    call('draw Marble Garden Act 2 background')
    with if_(gt(var('BG scene'), text(0))):
        set_('BG row', item('BG first low', var('BG scene')))
        set_('BG count', item('BG count low', var('BG scene')))
        call('draw selected background strips')
        with if_(or_(or_(eq(var('BG scene'), num(12)), eq(var('BG scene'), num(26))), eq(var('BG scene'), num(38)))):
            call('scroll Launch Base harbor')
        with if_(or_(eq(var('campaign act index'), num(7)), eq(var('campaign act index'), num(8)))):
            call('draw Carnival Night city')
        with if_(eq(var('campaign act index'), num(11))):
            call('draw Launch Base skyline')
        call('draw Island wet background')
        call('draw IceCap background')


@actor.when_received('zone_mid_render', at=(1320, 300))
def on_zone_mid_render():
    with if_(lt(var('campaign act index'), text(3))):
        call('read compact background state')
        with if_(and_(eq(var('BG scene'), 14), gt(item('scene registers', integer(197)), 1))):
            call('stamp fire overlay')


@actor.define(
    'select encounter sky scene',
    at=(2680, 40),
    note=Note(
        'Scene 39 starts at the tree exit. Keep scene 40 through the fire and the burned forest, even when the '
        'sign changes the act label.',
        at=(3100, 40),
        size=(340, 120),
        minimized=True,
    ),
)
def select_encounter_sky_scene():
    with if_(
        and_(
            eq(var('campaign act index'), 1),
            and_(gt(var('camera_x'), text(11167)), or_(eq(var('BG scene'), 1), eq(var('BG scene'), 14))),
        ),
    ):
        set_('BG scene', 39)
    with if_(
        and_(
            eq(var('campaign act index'), 2),
            and_(
                or_(eq(var('s3k_display_act'), 1), eq(var('aiz_world_state'), 1)),
                or_(eq(var('BG scene'), 2), eq(var('BG scene'), 14)),
            ),
        ),
    ):
        set_('BG scene', 40)


@actor.define(
    'select AIZ2 ship sky scene',
    at=(4980, 80),
    note=Note(
        'Scene 41: AIZ2 chase sky y=273..633 (y_rate 0), loop reg 480.',
        at=(5520, 80),
        size=(320, 100),
        minimized=True,
    ),
)
def select_aiz2_ship_sky_scene():
    with if_(and_(eq(var('campaign act index'), num(2)), eq(var('BG scene'), num(15)))):
        set_('BG scene', num(41))


@actor.define(
    'stamp AIZ2 ship hull',
    at=(4980, 908),
    note=Note(
        'AIZ2 ship hull on zone_front_render from regs 841/843/844.',
        at=(5520, 908),
        size=(320, 100),
        minimized=True,
    ),
)
def stamp_aiz2_ship_hull():
    with if_(gt(var('aiz_world_state'), 4)):
        set_('BG x', SHIP_HULL[0] - item('scene registers', 843))
        set_('BG y', item('scene registers', 844) - SHIP_HULL[1])
        set_('ship hull slot', var('aiz_world_state') * 5 - 24)
        with repeat(5):
            set_('BG image', item('AIZ ship hull poses', var('ship hull slot')))
            call('stamp one background strip')
            change('BG x', 128)
            change('ship hull slot', 1)


@actor.when_received('zone_front_render', at=(4980, 2504))
def on_zone_front_render():
    with if_(and_(eq(var('campaign act index'), num(2)), eq(item('scene registers', 841), num(1)))):
        call('stamp AIZ2 ship hull')


@actor.define(
    'draw Island wet background',
    at=(7380, 80),
    note=Note(
        'AIZ wet overlay after dry BG, before FG/surface. 78 sheets 67..144 (fence 49); regs loop=480, '
        'shake=259*66, shift=835. Act 2 repeats every 80 rows.',
        at=(7940, 80),
        size=(340, 115),
        minimized=True,
    ),
)
def draw_island_wet_background():  # noqa: PLR0915
    with if_(and_(eq(var('campaign zone'), num(1)), lt(var('camera_y') - var('s3k_water_visual_y'), 180))):
        set_('wet book', item('Island wet state', var('aiz_world_state') + 8 * (var('campaign act index') - 1)))
        with if_(
            and_(
                gt(var('wet book'), 0),
                or_(
                    eq(var('BG scene'), var('campaign act index')),
                    eq(var('BG scene'), 38 + var('campaign act index')),
                ),
            ),
        ):
            set_('wet source', var('camera_x') - 160 + item('scene registers', 480))
            with if_(eq(var('wet book'), num(1))):
                change('wet source', -4864)
                set_('wet slot', num(0))
                set_('wet camera', num(0))
                set_('wet step', num(16))
                set_('wet top', num(640))
                set_('wet row', num('1'))
                set_('wet last', num(16))
            with else_():
                set_('wet slot', item('scene registers', 259) * item('scene registers', 66))
                set_('wet camera', item('scene registers', 835))
                set_('wet step', num(8))
                set_('wet top', num(192))
                set_('wet row', num(52))
                with if_(eq(var('wet book'), num(3))):
                    set_('wet row', num('1'))
                set_('wet last', num(135))
            change('wet camera', 112 + (floor((-112 - var('camera_y') - var('wet slot')) / 2) + var('wet slot')))
            set_(
                'wet slot',
                add(
                    var('wet camera'),
                    floor(var('camera_y') - var('s3k_water_visual_y') + '0.5') - var('wet step') / 2,
                ),
            )
            set_('wet panel', var('wet camera') - (179 + var('wet step')))
            with if_(gt(var('wet panel'), var('wet slot'))):
                set_('wet slot', var('wet panel'))
            set_('wet slot', ceiling((var('wet slot') - var('wet top')) / var('wet step')))
            with if_(gt(var('wet slot'), var('wet row'))):
                set_('wet row', var('wet slot'))
            set_('wet slot', floor((var('wet camera') + 179 - var('wet top')) / var('wet step')))
            with if_(lt(var('wet slot'), var('wet last'))):
                set_('wet last', var('wet slot'))
            change('wet top', var('wet row') * var('wet step'))
            set_('wet clock', floor(var('stage_ticks') / 4))
            with repeat_until(gt(var('wet row'), var('wet last'))):
                with if_(eq(var('wet book'), num(1))):
                    set_('wet scroll', floor(var('wet source') / 2))
                    set_('wet slot', var('wet top') + 8)
                    with if_(eq(var('wet row'), num(16))):
                        change('wet slot', -2)
                with else_():
                    set_('wet slot', 1 + (var('wet row') - 1) % 80)
                    set_('wet panel', item('Island wet Act 2 panels', var('wet slot')))
                    set_(
                        'wet scroll',
                        floor(var('wet source') * item('Island wet Act 2 rates', var('wet slot')) / 64),
                    )
                    set_('wet slot', var('wet top') + 4)
                set_(
                    'wet scroll',
                    var('wet scroll') - item('Island wet wave', 1 + (var('wet clock') + var('wet slot')) % 64),
                )
                set_('wet slot', floor((var('wet scroll') - 80) / 512))
                set_('wet x', var('wet slot') * 512 - (var('wet scroll') + 160))
                with repeat(2):
                    with if_(lt(var('wet x'), 240)):
                        with if_(eq(var('wet book'), num(1))):
                            set_('wet panel', var('wet slot'))
                            with if_(lt(var('wet panel'), 0)):
                                set_('wet panel', num(0))
                            set_(
                                'wet panel',
                                item('Island wet Act 1 panels', 17 * (var('wet row') - 1) + (var('wet panel') + 1)),
                            )
                        switch_costume('49')
                        go_to(var('wet x') - 1024 * (var('wet panel') % 2), var('wet camera') - var('wet top'))
                        switch_costume(67 + floor(var('wet panel') / 2))
                        stamp()
                    change('wet x', 512)
                    change('wet slot', 1)
                change('wet top', var('wet step'))
                change('wet row', 1)


@actor.define(
    'draw IceCap background',
    at=(9780, 80),
    note=Note(
        'Stamp IceCap BG queue filled by Campaign Simulation VM (fence 49). Strip sheets from 145, chunks from '
        '212, pillars from 226. Watercut dyadic sheets: w128 from 298, w256 from 310, w512 from 341.',
        at=(10340, 80),
        size=(360, 115),
        minimized=True,
    ),
)
def draw_icecap_background():
    with if_(eq(var('campaign zone'), num(5))):
        set_('IceCap draw i', num('1'))
        with repeat(length('IceCap sky draw') / 3):
            switch_costume('49')
            go_to(
                item('IceCap sky draw', var('IceCap draw i') + 1),
                item('IceCap sky draw', var('IceCap draw i') + 2),
            )
            switch_costume(item('IceCap sky draw', var('IceCap draw i')))
            stamp()
            change('IceCap draw i', 3)


@actor.define(
    'draw Marble Garden Act 2 background',
    at=(9780, 1724),
    note=Note(
        'Stamps queued MGZ2 Act 2 background (bands 230..252, static floor cols 253..258, bottom 259; fence 49) '
        'published by Campaign Simulation for modes 0/8/12/16.',
        at=(10340, 1724),
        size=(320, 84),
    ),
)
def draw_marble_garden_act_2_background():
    with if_(eq(var('campaign act index'), num(6))):
        set_('BG scene', num(0))
        set_('MGZ2 bg cursor', num('1'))
        set_('MGZ2 fade delta', num(0))
        set_('sunset strength', num(0))
        with if_(and_(gt(item('scene registers', 612), 0), eq(var('s3k_transition_state'), num(2)))):
            set_('sunset step', num('1'))
            with repeat(15):
                with if_(gt(var('s3k_transition_ticks'), item('sunset starts', var('sunset step') + 1))):
                    change('sunset step', 1)
            set_('sunset strength', item('sunset strengths', var('sunset step')))
            set_('sunset shift', num(133))
            with if_(gt(var('sunset step'), 10)):
                set_('MGZ2 fade delta', num(133))
                set_('sunset shift', num(156))
        note(
            'During the act results the sky follows the 16 native sunset steps. Each band stamps the earlier '
            'picture, then a see-through copy of the next one. Daylight blends into sunset, then sunset into '
            'night. The ghost effect must return to 0 here because every zone shares this sprite.',
            at=(10700, 2728),
            size=(320, 84),
        )
        with repeat(length('lbzf site image')):
            switch_costume('49')
            go_to(item('lbzf site x', var('MGZ2 bg cursor')), item('lbzf site y', var('MGZ2 bg cursor')))
            set_('BG image', item('lbzf site image', var('MGZ2 bg cursor')))
            switch_costume(var('BG image') + var('MGZ2 fade delta') * lt(var('BG image'), 253))
            stamp()
            with if_(and_(gt(var('sunset strength'), 0), lt(var('BG image'), 253))):
                set_effect('GHOST', 100 - var('sunset strength'))
                switch_costume(var('BG image') + var('sunset shift'))
                stamp()
                set_effect('GHOST', 0)
            change('MGZ2 bg cursor', 1)


@actor.define(
    'draw Launch Base skyline',
    at=(9780, 5612),
    note=Note(
        'The skyline repeats above the tower. The trees repeat below it. Only the machinery band changes phase.',
        at=(10340, 5612),
        size=(360, 130),
    ),
)
def draw_launch_base_skyline():
    set_('Launch Base sky camera', var('camera_x') - 160)
    set_('Launch Base sky shake', num(0))
    with if_(and_(eq(item('scene registers', 66), num(1)), eq(var('s3k_dead'), num(0)))):
        set_('Launch Base sky shake', item('scene registers', 821))
    set_(
        'Launch Base sky top',
        112 + floor((-112 - var('camera_y') - var('Launch Base sky shake')) / 16) + var('Launch Base sky shake'),
    )
    set_(
        'Launch Base sky phase',
        (floor(var('Launch Base sky camera') / 32) - floor(var('Launch Base sky camera') / 16)) % 32,
    )
    set_('Launch Base sky row', num('1'))
    with repeat(7):
        set_(
            'BG x',
            sub(
                768,
                mod(
                    add(
                        floor(
                            div(
                                mul(
                                    var('Launch Base sky camera'),
                                    item('Launch Base sky numerator', var('Launch Base sky row')),
                                ),
                                128,
                            ),
                        ),
                        item('Launch Base sky edge', var('Launch Base sky row')),
                    ),
                    1536,
                ),
            ),
        )
        set_('BG y', var('Launch Base sky top') - item('Launch Base sky start', var('Launch Base sky row')))
        set_(
            'BG image',
            add(
                item('Launch Base sky image', var('Launch Base sky row')),
                var('Launch Base sky phase') % item('Launch Base sky frames', var('Launch Base sky row')),
            ),
        )
        call('stamp one background strip')
        change('Launch Base sky row', 1)


@actor.define(
    'draw Carnival Night city',
    at=(12280, 80),
    note=Note(
        'Draws the Carnival Night 1 and 2 city from back to front. Each layer follows the camera at its own speed. '
        'Act 1 stays dry; Act 2 switches between dry, wet, dark and bright art. Keep the layer order: it hides the '
        'other poses on each sheet.',
        at=(12840, 80),
        size=(360, 130),
    ),
)
def draw_carnival_night_city():
    set_(
        'city horizon',
        sub(
            112 + floor((-112 - (var('camera_y') - item('scene registers', 67))) * 13 / 128),
            item('scene registers', 67),
        ),
    )
    set_('city light', num(0))
    with if_(eq(var('campaign act index'), num(8))):
        with if_(lt(var('cnz_light_fx'), 0)):
            set_('city light', num(16))
        with if_(gt(var('cnz_light_fx'), 0)):
            set_('city light', num(24))
    set_('city layer', num('1'))
    with repeat(8):
        set_('BG y', var('city horizon') - item('city layer row', var('city layer')))
        with if_(gt(var('BG y'), -180)):
            set_('city look', var('city layer') + var('city light'))
            with if_(
                and_(
                    eq(var('campaign act index'), num(8)),
                    lt(
                        var('city horizon') + var('camera_y') - item('city layer middle', var('city layer')),
                        var('s3k_water_visual_y'),
                    ),
                ),
            ):
                set_('city look', var('city layer') + 8)
            set_(
                'city pose',
                add(
                    item('city layer pose', var('city look')),
                    floor(floor(var('stage_ticks') / 4) % 16 * item('city layer pace', var('city look'))),
                ),
            )
            set_(
                'BG x',
                sub(
                    sub(
                        -240,
                        mod(
                            floor((var('camera_x') - 160) * item('city layer speed', var('city layer')) / 32) - 80,
                            512,
                        ),
                    ),
                    var('city pose') % 2 * 992,
                ),
            )
            change(
                'BG y',
                mul(
                    floor(var('city pose') / 2) % item('city layer rows', var('city layer')),
                    item('city layer height', var('city layer')),
                ),
            )
            set_(
                'BG image',
                add(
                    item('city layer image', var('city layer')),
                    floor(var('city pose') / (2 * item('city layer rows', var('city layer')))),
                ),
            )
            call('stamp one background strip')
        change('city layer', 1)


@actor.define(
    'scroll Launch Base harbor',
    at=(12280, 5668),
    note=Note(
        'The clouds drift as the clock runs. The machinery turns with the camera. Move the sheet left to show its '
        'underwater half below the waterline.',
        at=(12840, 5668),
        size=(360, 130),
    ),
)
def scroll_launch_base_harbor():
    set_('harbor camera', floor(var('camera_x') - 160))
    set_(
        'harbor horizon',
        sub(
            816 + floor(floor(-1632 + item('scene registers', 67) - var('camera_y')) * '0.421875'),
            item('scene registers', 67),
        ),
    )
    set_('harbor clock', (var('stage_ticks') - 1) * '0.0546875')
    set_('harbor phase', (floor(var('harbor camera') * '0.4375') - floor(var('harbor camera') * '0.5')) % 16)
    set_('harbor row', num('1'))
    with repeat(51):
        set_('BG y', var('harbor horizon') - item('harbor top', var('harbor row')))
        with if_(and_(gt(var('BG y'), -180), lt(var('BG y') - item('harbor height', var('harbor row')), 180))):
            set_(
                'harbor left',
                floor(
                    add(
                        var('harbor camera') * item('harbor speed', var('harbor row')),
                        var('harbor clock') * item('harbor drift', var('harbor row')),
                    ),
                ),
            )
            set_('BG x', num(752))
            with if_(
                lt(
                    var('BG y') + var('camera_y') - item('harbor height', var('harbor row')) * '0.5',
                    var('s3k_water_visual_y'),
                ),
            ):
                change('BG x', -992)
                with if_(
                    and_(
                        gt(item('harbor top', var('harbor row')), 751),
                        lt(item('harbor top', var('harbor row')), 976),
                    ),
                ):
                    change(
                        'harbor left',
                        item(
                            'harbor wave',
                            add(
                                mod(
                                    add(
                                        floor(var('stage_ticks') * '0.25'),
                                        item('harbor top', var('harbor row')) - 976,
                                    ),
                                    64,
                                ),
                                1,
                            ),
                        ),
                    )
            change('BG x', 0 - (var('harbor left') - 80) % 512)
            set_(
                'BG image',
                add(
                    item('harbor image', var('harbor row')),
                    item('harbor moving', var('harbor row')) * var('harbor phase'),
                ),
            )
            call('stamp one background strip')
        change('harbor row', 1)
