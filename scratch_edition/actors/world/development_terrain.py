# scratch_edition/actors/world/development_terrain.py
# the development terrain sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, angle, arg, call, change, clear_effects, contains, create_clone, elif_, else_, eq, floor,
    go_to, gt, hide, if_, index_of, item, length, letter_of, loose, lt, menu, mod, not_, Note, note, num, or_,
    point_in_direction, repeat, set_, set_effect, set_size, show, stamp, sub, switch_costume, text, var,
)

actor = Sprite('Development terrain', layer=52, visible=False, rotation_style='left-right')
actor.variables = {
    'terrain column': 0,
    'terrain row': 0,
    'terrain first column': 0,
    'terrain priority': 0,
    'terrain cut': 0,
    'terrain phase': 0,
    'terrain modes': 0,
    'terrain stride': 0,
    'terrain base': 0,
    'terrain chunk': 0,
    'terrain costume': 0,
    'native stamp x': 0,
    'native stamp y': 0,
    'native stamp fence': 555,
    'terrain worker': 0,
    'remaining chunk columns': 5,
    'crossing centre x': 0,
    'Island terrain slot': 0,
    'Island water offset': 0,
    'opening canopy x': 0,
    'opening canopy count': 0,
    'IceCap terrain slot': 0,
    'IceCap sheet column': 0,
    'MGZ2 quake slot': 0,
    'CNZ cell index': 0,
    'CNZ stamp x': 0,
    'CNZ stamp y': 0,
    'LBZ tower stamp index': 0,
    'CNZ line2 slot': 0,
    'IC slot': 0,
    'IC idx': 0,
    'IC bank': 0,
    'IC eff': 0,
    'cached 1 10': 0,
    'motion slot': 0,
    'motion frame': 0,
    'motion center': 0,
    'CNZ2 lighting slot': 0,
}
actor.lists = actor_data.lists('world.development_terrain')
actor.costumes = actor_data.costumes('world.development_terrain')

# these stay out of world.development_terrain, whose lists all become Scratch lists
CROSSING_1_X, CROSSING_2_X, CROSSING_Y = actor_data.baked_list('world.development_terrain_centres', 'crossing')
HIGH_CANOPY_X, LOW_CANOPY_X, CANOPY_Y = actor_data.baked_list('world.development_terrain_centres', 'canopy')
RISING_FLOOR_X, RISING_FLOOR_DEPTH = actor_data.baked_list('world.development_terrain_centres', 'rising floor')
# one digit per IceCap colour bank
IC_BANK_TICKS = int(actor_data.baked_text('world.development_terrain', 'IC bank ticks'))


@actor.when_received('terrain_low_render', at=(0, 10))
def on_terrain_low_render():
    call('draw terrain at priority %s', text(0))


@actor.when_received('terrain_high_render', at=(0, 40))
def on_terrain_high_render():
    call('draw terrain at priority %s', text('1'))


@actor.define('stamp foreground chunk', at=(0, 640))
def stamp_foreground_chunk():
    with if_(
        and_(
            and_(gt(var('terrain column'), -1), lt(var('terrain column'), var('s3k_width_chunks'))),
            or_(
                lt(var('s3k_wrap_px'), 100000),
                and_(gt(var('terrain row'), -1), lt(var('terrain row'), var('s3k_height_px') / 128)),
            ),
        ),
    ):
        set_(
            'terrain chunk',
            item(
                'act1_layout',
                add(
                    var('terrain row') % (var('s3k_height_px') / 128) * var('s3k_width_chunks'),
                    var('terrain column') + 1,
                ),
            ),
        )
        with if_(lt(var('archive act'), 3)):
            call('stamp Island terrain chunk')
        with elif_(
            and_(
                eq(var('archive act'), num(6)),
                and_(
                    gt(item('scene registers', 567), 0),
                    or_(eq(var('terrain chunk'), num(177)), eq(var('terrain chunk'), num(234))),
                ),
            ),
        ):
            call('stamp MGZ2 quake chunk')
        with elif_(or_(eq(var('archive act'), num(9)), eq(var('archive act'), num(10)))):
            call('stamp IceCap terrain chunk')
        with else_():
            set_('terrain cut', num(0))
            with if_(gt(var('terrain modes'), 1)):
                set_('terrain cut', floor((0 - var('s3k_water_visual_y') - var('terrain row') * 128) / 32))
                with if_(lt(var('terrain cut'), 0)):
                    set_('terrain cut', num(0))
                with if_(gt(var('terrain cut'), 4)):
                    set_('terrain cut', num(4))
                with if_(eq(var('terrain modes'), num(2))):
                    set_('terrain cut', floor((var('terrain cut') + 2) / 4))
            with if_(
                and_(
                    gt(var('terrain base'), '0'),
                    and_(gt(var('terrain chunk'), '-1'), lt(var('terrain chunk'), var('terrain stride'))),
                ),
            ):
                set_(
                    'terrain costume',
                    item(
                        'terrain strip slots',
                        var('terrain base') + (var('terrain cut') * var('terrain stride') + var('terrain chunk')),
                    ),
                )
            with else_():
                set_('terrain costume', num('0'))
            with if_(
                and_(
                    eq(var('archive act'), num(11)),
                    or_(eq(var('terrain column'), num(118)), eq(var('terrain column'), num(119))),
                ),
            ):
                set_('terrain costume', num(0))
            with if_(not_(eq(var('cnz_light_fx'), num(0)))):
                set_effect('BRIGHTNESS', var('cnz_light_fx') * eq(var('terrain cut'), num(1)))
            with if_(eq(var('archive act'), num(7))):
                call('stamp CNZ arena chunk')
            with if_(eq(var('archive act'), num(8))):
                set_(
                    'terrain costume',
                    item(
                        'CNZ2 terrain strips',
                        (var('terrain priority') * 2 + var('terrain cut')) * 252 + (var('terrain chunk') + 1),
                    ),
                )
                call('stamp CNZ line2 chunk')
                with if_(not_(eq(var('cnz_light_fx') * var('terrain cut'), num(0)))):
                    call('choose CNZ2 lighting strip')
                with if_(gt(var('terrain costume'), 0)):
                    call('stamp Carnival Night Act 2 chunk')
            with if_(gt(var('terrain costume'), 0)):
                call('stamp terrain strip')


@actor.define('draw visible source chunks', at=(0, 990))
def draw_visible_source_chunks():
    switch_costume(loose(num('1')))
    set_size('200')
    show()
    set_('terrain modes', item('terrain modes', var('archive act')))
    set_('terrain stride', item('terrain strides', var('archive act')))
    set_('terrain phase', floor(var('stage_ticks') / 4) % item('terrain phases', var('archive act')))
    set_('terrain base', item('terrain strip starts', var('archive act')))
    with if_(gt(var('terrain base'), '0')):
        change(
            'terrain base',
            (var('terrain phase') * '2' + var('terrain priority')) * (var('terrain modes') * var('terrain stride')),
        )
    set_('terrain first column', floor((var('camera_x') - 240) / 128))
    set_('terrain row', floor((-180 - var('camera_y')) / 128))
    set_('remaining chunk columns', num(5))
    with if_(and_(gt(var('terrain row'), 1), lt(var('terrain row'), 7))):
        with if_(and_(eq(var('archive act'), num(1)), gt(var('terrain first column'), 86))):
            set_('remaining chunk columns', 91 - var('terrain first column'))
            set_('crossing centre x', num(CROSSING_1_X))
            set_('terrain costume', num(690))
        with if_(and_(eq(var('archive act'), num(2)), lt(var('terrain first column'), 11))):
            set_('remaining chunk columns', var('terrain first column') - 6)
            set_('terrain first column', num(11))
            set_('crossing centre x', num(CROSSING_2_X))
            set_('terrain costume', 691 + var('terrain priority'))
        with if_(
            and_(
                lt(var('remaining chunk columns'), 5),
                or_(eq(var('terrain priority'), num(0)), eq(var('archive act'), num(2))),
            ),
        ):
            point_in_direction(90)
            call(
                'go to x %s y %s as terrain costume %s',
                var('crossing centre x') - var('camera_x'),
                CROSSING_Y - var('camera_y'),
                var('terrain costume'),
            )
            stamp()
    call('stamp CNZ rising floor %s', 0)
    with repeat(4):
        set_('terrain column', var('terrain first column'))
        with repeat(var('remaining chunk columns')):
            note(
                'The eight chunks at the tree change during the climb. Draw each 256-pixel row once per layer. '
                'Frame 57 stays open until the map resets.',
                at=(2080, 2914),
                size=(330, 130),
                minimized=True,
            )
            with if_(
                and_(
                    and_(
                        and_(
                            and_(gt(var('Island tree opening'), 0), gt(var('terrain column'), 88)),
                            lt(var('terrain column'), 91),
                        ),
                        gt(var('terrain row'), 4),
                    ),
                    lt(var('terrain row'), 9),
                ),
            ):
                with if_(or_(eq(var('terrain column'), num(89)), eq(var('terrain first column'), num(90)))):
                    set_(
                        'terrain costume',
                        item(
                            'Tree bands by layer and frame',
                            add(
                                var('terrain priority') * 228,
                                var('Island tree opening') * 4 + (var('terrain row') - 8),
                            ),
                        ),
                    )
                    with if_(gt(var('terrain costume'), 0)):
                        point_in_direction(angle(90))
                        call(
                            'go to x %s y %s as terrain costume %s',
                            11520 - var('camera_x'),
                            -64 - var('terrain row') * 128 - var('camera_y'),
                            var('terrain costume'),
                        )
                        stamp()
            with else_():
                call('stamp foreground chunk')
            change('terrain column', '1')
        change('terrain row', '1')
    call('stamp CNZ rising floor %s', '1')
    call('draw opening canopy')
    call('draw LBZ tower columns')
    set_effect('BRIGHTNESS', '0')
    hide()


@actor.when_flag(at=(2580, 200))
def when_flag_clicked():
    create_clone(menu('_myself_'))


@actor.when_cloned(at=(2580, 420))
def when_cloned():
    set_('terrain worker', num('1'))


@actor.define(
    'stamp Island terrain chunk',
    at=(13000, 80),
    note=Note(
        'Angel Island acts 1-2 stamp supplied dry/wet and waterline-split chunks from four-cell vertical strips '
        '(528px pitch keeps neighbor cells off-stage). Negative profile entries check per-world-state overrides '
        'first.',
        at=(13540, 80),
        size=(380, 170),
    ),
)
def stamp_island_terrain_chunk():
    note(
        'Extend AIZ2 ending waterfall across cols 151..152 on rows 0..3 using existing baked chunks 137, 243 and '
        '244 (matching showcase act2_waterfall_override). The 1-in-4 red slits in chunk 137 are authentic Genesis '
        'Plane B bleed-through.',
        at=(13760, 280),
        size=(360, 110),
        minimized=True,
    )
    with if_(and_(eq(var('archive act'), num(2)), gt(var('terrain column'), 150))):
        with if_(lt(var('terrain row'), 3)):
            set_('terrain chunk', num(137))
        with elif_(eq(var('terrain row'), num(3))):
            with if_(eq(var('terrain column'), num(151))):
                set_('terrain chunk', num(243))
            with else_():
                set_('terrain chunk', num(244))
    set_(
        'Island terrain slot',
        item(
            'Island terrain profiles',
            ((var('archive act') - 1) * 2 + var('terrain priority')) * 254 + (var('terrain chunk') + 1),
        ),
    )
    with if_(lt(var('Island terrain slot'), 0)):
        set_(
            'terrain costume',
            index_of(
                'Island terrain override keys',
                add(
                    (var('aiz_world_state') + var('archive act') * 8) * 1000,
                    var('terrain priority') * 500 + var('terrain chunk'),
                ),
            ),
        )
        with if_(gt(var('terrain costume'), 0)):
            set_('Island terrain slot', item('Island terrain override values', var('terrain costume')))
        with else_():
            set_('Island terrain slot', -1 - var('Island terrain slot'))
    with if_(gt(var('Island terrain slot'), 396)):
        set_('Island water offset', 0 - var('s3k_water_visual_y') - var('terrain row') * 128)
        set_('terrain cut', num('1'))
        with if_(lt(var('Island water offset'), 85)):
            set_('terrain cut', num(2))
            with if_(gt(var('Island water offset'), 0)):
                set_('terrain cut', num(3))
            with if_(gt(var('Island water offset'), 14)):
                set_('terrain cut', num(4))
            with if_(gt(var('Island water offset'), 32)):
                set_('terrain cut', num(5))
        set_(
            'Island terrain slot',
            item('Island terrain water slots', (var('Island terrain slot') - 397) * 5 + var('terrain cut')),
        )
    with if_(gt(var('Island terrain slot'), 0)):
        change('Island terrain slot', -1)
        set_('terrain costume', item('Island terrain sheets', floor(var('Island terrain slot') / 4) + 1))
        set_('Island terrain slot', var('Island terrain slot') % 4)
        point_in_direction(90)
        call('stamp terrain chunk from sheet slot %s', var('Island terrain slot'))


@actor.define(
    'draw opening canopy',
    at=(13000, 5324),
    note=Note(
        actor_data.baked_text('world.development_terrain', 'draw_opening_canopy note'),
        at=(13540, 5324),
        size=(340, 130),
        minimized=True,
    ),
)
def draw_opening_canopy():
    with if_(
        and_(
            and_(eq(var('campaign act index'), num(1)), gt(var('terrain first column'), 13)),
            and_(gt(var('aiz_world_state'), 1), lt(var('aiz_world_state'), 4)),
        ),
    ):
        with if_(eq(var('terrain priority'), num(1))):
            set_('terrain costume', num(875))
            set_('opening canopy x', num(HIGH_CANOPY_X))
            set_('opening canopy count', num(2))
        with else_():
            set_('terrain costume', num(877))
            set_('opening canopy x', num(LOW_CANOPY_X))
            set_('opening canopy count', var('aiz_world_state') - 2)
        point_in_direction(90)
        with repeat(var('opening canopy count')):
            call(
                'go to x %s y %s as terrain costume %s',
                var('opening canopy x') - var('camera_x'),
                CANOPY_Y - var('camera_y'),
                var('terrain costume'),
            )
            stamp()
            change('terrain costume', '1')
            change('opening canopy x', 1280)


@actor.define(
    'stamp IceCap terrain chunk',
    at=(15400, 80),
    note=Note(
        'IceCap acts 1-2 (archive acts 9-10) stamp exact low/high foreground chunks from 3x4 packed sheets '
        '(672x528px pitch keeps neighbor cells off-stage). Band 0 is act 1; act 2 uses band 1 dry (<21), band 2 '
        'row 21 (88px dry / 40px wet), and band 3 wet (>21).',
        at=(15960, 80),
        size=(380, 170),
    ),
)
def stamp_icecap_terrain_chunk():
    set_('terrain cut', num(0))
    with if_(eq(var('archive act'), num(10))):
        set_('terrain cut', num('1'))
        with if_(eq(var('terrain row'), num(21))):
            set_('terrain cut', num(2))
        with if_(gt(var('terrain row'), 21)):
            set_('terrain cut', num(3))
    set_(
        'IceCap terrain slot',
        item(
            'IceCap terrain slots',
            (var('terrain cut') * 2 + var('terrain priority')) * 212 + (var('terrain chunk') + 1),
        ),
    )
    with if_(gt(var('IceCap terrain slot'), 0)):
        set_('IC slot', var('IceCap terrain slot'))
        change('IceCap terrain slot', -1)
        set_('terrain costume', 878 + floor(var('IceCap terrain slot') / 12))
        set_('IceCap terrain slot', var('IceCap terrain slot') % 12)
        set_('IceCap sheet column', floor(var('IceCap terrain slot') / 4))
        set_('IceCap terrain slot', var('IceCap terrain slot') % 4)
        point_in_direction(90)
        call(
            'go to x %s y %s as terrain costume %s',
            var('terrain column') * 128 + 736 - var('IceCap sheet column') * 672 - var('camera_x'),
            var('IceCap terrain slot') * 528 - 856 - (var('terrain row') * 128 + var('camera_y')),
            var('terrain costume'),
        )
        with if_(not_(contains('IC sh', var('IC slot')))):
            stamp()
        call('stamp IceCap foreground cycle')


@actor.define(
    'stamp MGZ2 quake chunk',
    at=(15400, 3968),
    note=Note(
        'MGZ2 quake override for chunks 177 and 234 keyed by mgz_chunk_step (scene[567]): stamps low/high layers '
        'from 4-cell strips (528px pitch, bitmapResolution=2 at 200%). Slot 0 draws nothing (collapsed chunk 177).',
        at=(15960, 3968),
        size=(380, 150),
    ),
)
def stamp_mgz2_quake_chunk():
    set_('cached 1 10', var('terrain priority') * 23 + item('scene registers', 567))
    with if_(eq(var('terrain chunk'), num(177))):
        set_('MGZ2 quake slot', item('MGZ2 quake art slots', var('cached 1 10')))
    with else_():
        set_('MGZ2 quake slot', item('MGZ2 quake art slots', 46 + var('cached 1 10')))
    with if_(gt(var('MGZ2 quake slot'), 0)):
        change('MGZ2 quake slot', -1)
        set_('terrain costume', item('MGZ2 quake art sheets', floor(var('MGZ2 quake slot') / 4) + 1))
        set_('MGZ2 quake slot', var('MGZ2 quake slot') % 4)
        point_in_direction(90)
        call('stamp terrain chunk from sheet slot %s', var('MGZ2 quake slot'))


@actor.define('stamp CNZ piece', at=(15400, 6088))
def stamp_cnz_piece():
    point_in_direction(angle(90))
    call('go to x %s y %s as terrain costume %s', var('CNZ stamp x'), var('CNZ stamp y'), var('terrain costume'))
    stamp()


@actor.define(
    'stamp CNZ arena chunk',
    at=(15400, 6848),
    note=Note(
        'CNZ1 Bowling Spin: draw intact 32x32 cells of chunks 109-111 from CNZ floor mask (dry/boss/flash) and '
        'draw replacement chunk 224 low/high.',
        at=(15960, 6848),
        size=(320, 84),
    ),
)
def stamp_cnz_arena_chunk():
    with if_(eq(var('terrain chunk'), num(224))):
        set_('CNZ stamp x', var('terrain column') * 128 + 64 - var('camera_x'))
        set_('CNZ stamp y', var('terrain row') * -128 - 64 - var('camera_y'))
        set_('terrain costume', 924 + var('terrain priority'))
        call('stamp CNZ piece')
        set_('terrain costume', num(0))
    with elif_(
        and_(
            eq(var('terrain priority'), num(0)),
            and_(gt(var('terrain chunk'), 108), lt(var('terrain chunk'), 112)),
        ),
    ):
        set_('terrain costume', 921 + (item('scene registers', 632) + item('scene registers', 704)))
        set_('CNZ cell index', var('terrain chunk') * 16 - 1743)
        set_('CNZ stamp y', var('terrain row') * -128 - 16 - var('camera_y'))
        with repeat(4):
            set_('CNZ stamp x', var('terrain column') * 128 + 16 - var('camera_x'))
            with repeat(4):
                with if_(not_(eq(letter_of(var('CNZ cell index'), var('CNZ floor mask')), 0))):
                    call('stamp CNZ piece')
                change('CNZ cell index', '1')
                change('CNZ stamp x', 32)
            change('CNZ stamp y', -32)
        set_('terrain costume', num(0))


@actor.define(
    'stamp CNZ rising floor %s',
    'layer',
    at=(17900, 80),
    note=Note(
        actor_data.baked_text('world.development_terrain', 'stamp_cnz_rising_floor note'),
        at=(18460, 80),
        size=(320, 84),
    ),
)
def stamp_cnz_rising_floor():
    with if_(
        and_(
            and_(eq(var('archive act'), num(7)), eq(var('terrain priority'), num(0))),
            eq(item('scene registers', 629), num(1)),
        ),
    ):
        set_('CNZ stamp x', RISING_FLOOR_X - var('camera_x'))
        set_('CNZ stamp y', item('scene registers', 627) - RISING_FLOOR_DEPTH - var('camera_y'))
        set_('terrain costume', 926 + arg('layer'))
        call('stamp CNZ piece')


@actor.define(
    'draw LBZ tower columns',
    at=(17900, 1860),
    note=Note(
        'Stamps the lowering Launch Base 1 tower strips and exit chunks 218/219 queued by Campaign Simulation.',
        at=(18460, 1860),
        size=(360, 130),
    ),
)
def draw_lbz_tower_columns():
    with if_(and_(eq(var('archive act'), num(11)), gt(length('lbzf site image'), 0))):
        point_in_direction(90)
        set_('LBZ tower stamp index', num('1'))
        with repeat(length('lbzf site image')):
            with if_(eq(item('lbzf site face', var('LBZ tower stamp index')), var('terrain priority'))):
                call(
                    'go to x %s y %s as terrain costume %s',
                    item('lbzf site x', var('LBZ tower stamp index')),
                    item('lbzf site y', var('LBZ tower stamp index')),
                    item('lbzf site image', var('LBZ tower stamp index')),
                )
                stamp()
            change('LBZ tower stamp index', '1')


@actor.define(
    'stamp CNZ line2 chunk',
    at=(17900, 3640),
    note=Note(
        actor_data.baked_text('world.development_terrain', 'stamp_cnz_line2_chunk note'),
        at=(18460, 3640),
        size=(320, 84),
    ),
)
def stamp_cnz_line2_chunk():
    with if_(eq(var('terrain priority') * var('terrain cut'), num(1))):
        set_(
            'CNZ line2 slot',
            index_of('CNZ line2 keys', item('scene registers', 710) * 1000 + var('terrain chunk')),
        )
        with if_(gt(var('CNZ line2 slot'), 0)):
            set_('terrain costume', 941 + var('CNZ line2 slot'))


@actor.define(
    'stamp IceCap foreground cycle',
    at=(17900, 5012),
    note=Note(
        actor_data.baked_text('world.development_terrain', 'stamp_icecap_foreground_cycle note'),
        at=(18460, 5012),
        size=(340, 115),
    ),
)
def stamp_icecap_foreground_cycle():
    set_('IC idx', item('IC starts', var('IC slot')))
    with repeat(item('IC starts', var('IC slot') + 1) - var('IC idx')):
        set_(
            'IC bank',
            letter_of(
                var('IC idx'),
                actor_data.baked_text('world.development_terrain', 'stamp_icecap_foreground_cycle'),
            ),
        )
        set_(
            'IC eff',
            floor(var('stage_ticks') / letter_of(var('IC bank'), IC_BANK_TICKS)) % item('IC frames', var('IC bank')),
        )
        set_('IceCap terrain slot', item('IC cells', var('IC idx')) + var('IC eff') * eq(var('IC bank'), num(1)))
        change('IC eff', item('IC base', var('IC bank')))
        with if_(gt(item('IC bright', var('IC eff')), -200)):
            set_effect('COLOR', item('IC color', var('IC eff')))
            set_effect('BRIGHTNESS', item('IC bright', var('IC eff')))
            switch_costume(menu('ICf'))
            go_to(
                var('terrain column') * 128 + 64 - var('camera_x'),
                var('IceCap terrain slot') % 4 * 490 - 799 - (var('terrain row') * 128 + var('camera_y')),
            )
            switch_costume(951 + floor(var('IceCap terrain slot') / 4))
            stamp()
        change('IC idx', '1')
    clear_effects()


@actor.define(
    'stamp Carnival Night Act 2 chunk',
    at=(17900, 8832),
    note=Note(
        'Pick the strip for the layer and water state. Each strip has four phases, 496 px apart. The costume '
        'number is the remainder after dividing by 2048. The quotient picks the center (0), right (1) or left (2) '
        'strip, spaced 610 px apart to keep adjacent art off stage.',
        at=(18460, 8832),
        size=(360, 170),
    ),
)
def stamp_carnival_night_act_2_chunk():
    set_('native stamp x', var('terrain column') * 128 + 64 - var('camera_x'))
    set_('native stamp y', -64 - var('terrain row') * 128 - var('camera_y'))
    with if_(and_(lt(abs_(var('native stamp x')), 304), lt(abs_(var('native stamp y')), 244))):
        point_in_direction(90)
        call(
            'go to x %s y %s as terrain costume %s',
            var('native stamp x') - 610 * ((floor(var('terrain costume') / 2048) + 1) % 3 - 1),
            var('native stamp y') + (var('terrain phase') * 496 - 744),
            var('terrain costume') % 2048,
        )
        stamp()
    set_('terrain costume', num(0))


@actor.define(
    'go to x %s y %s as terrain costume %s',
    'stage x',
    'stage y',
    'costume',
    at=(20400, 80),
    note=Note(
        'The fence costume lets the sprite move past the stage edge before the real costume goes on.',
        at=(20960, 80),
        size=(360, 150),
        minimized=True,
    ),
)
def go_to_x_y_as_terrain_costume():
    switch_costume(var('native stamp fence'))
    go_to(arg('stage x'), arg('stage y'))
    switch_costume(arg('costume'))


@actor.define(
    'draw terrain at priority %s',
    'priority',
    warp=False,
    at=(20400, 1384),
    note=Note(
        'Hydrocity and the Launch Base platform scene draw their own terrain.',
        at=(20960, 1384),
        size=(360, 150),
        minimized=True,
    ),
)
def draw_terrain_at_priority():
    with if_(eq(var('terrain worker'), num(1))):
        with if_(not_(eq(var('campaign zone'), num(2)))):
            with if_(not_(and_(eq(var('archive act'), num(12)), eq(var('lbzf platform scene'), num(1))))):
                set_('terrain priority', arg('priority'))
                call('draw visible source chunks')


@actor.define(
    'stamp terrain chunk from sheet slot %s',
    'sheet slot',
    at=(20400, 2892),
    note=Note(
        'Each sheet holds its chunks in slots 528 pixels apart.',
        at=(20960, 2892),
        size=(360, 150),
        minimized=True,
    ),
)
def stamp_terrain_chunk_from_sheet_slot():
    call(
        'go to x %s y %s as terrain costume %s',
        var('terrain column') * 128 + 64 - var('camera_x'),
        arg('sheet slot') * 528 - 856 - (var('terrain row') * 128 + var('camera_y')),
        var('terrain costume'),
    )
    stamp()


@actor.define(
    'stamp terrain strip',
    at=(20400, 4264),
    note=Note(
        'Marble Garden, Carnival Night 1 and Launch Base use the supplied layers. Choose the phase, low or high '
        'pass, then water state. Divide the slot by 4 for the costume. The remainder picks a row, 496 pixels apart '
        'to keep neighboring art off stage.',
        at=(20960, 4264),
        size=(350, 165),
    ),
)
def stamp_terrain_strip():
    note(
        'At the normal Launch Base water level the first 94 rows stay dry. The bottom 34 use the underwater '
        'palette. Other water levels keep the regular layer lookup.',
        at=(21640, 4460),
        size=(360, 130),
    )
    with if_(
        and_(
            and_(eq(var('archive act'), num('12')), eq(var('terrain row'), num('12'))),
            eq(var('s3k_water_visual_y'), num('-1630')),
        ),
    ):
        set_(
            'terrain costume',
            item('Launch Base shoreline', var('terrain priority') * '252' + (var('terrain chunk') + '1')),
        )
    set_('native stamp x', var('terrain column') * '128' + '64' - var('camera_x'))
    set_('native stamp y', sub('-64', var('terrain row') * '128') - var('camera_y'))
    with if_(and_(lt(abs_(var('native stamp x')), '304'), lt(abs_(var('native stamp y')), '244'))):
        point_in_direction('90')
        call(
            'go to x %s y %s as terrain costume %s',
            var('native stamp x'),
            var('native stamp y') + (var('terrain costume') % '4' * '496' - '744'),
            floor(var('terrain costume') / '4'),
        )
        stamp()
        call('animate terrain strip')


@actor.define(
    'animate terrain strip',
    at=(20400, 7200),
    note=Note(
        'Cover the changing pixels of the strip that was just stamped. All phases share the same location. Each '
        'motion costume holds 4 frames, 490 pixels apart. Skip a patch as it leaves the stage, before a '
        'neighboring frame can appear.',
        at=(20960, 7200),
        size=(350, 130),
    ),
)
def animate_terrain_strip():
    set_('motion slot', index_of('motion strips', var('terrain costume')))
    with if_(gt(var('motion slot'), '0')):
        set_(
            'motion frame',
            mod(
                floor(var('stage_ticks') / item('motion steps', var('motion slot'))),
                item('motion counts', var('motion slot')),
            ),
        )
        with if_(eq(item('motion steps', var('motion slot')), num('11.5'))):
            with if_(gt(var('stage_ticks') % '23', '7')):
                with if_(lt(var('stage_ticks') % '23', '12')):
                    change('motion frame', '1')
        set_('motion center', var('native stamp y') + item('motion y', var('motion slot')))
        with if_(lt(abs_(var('motion center')), '245')):
            change('motion frame', item('motion starts', var('motion slot')))
            call(
                'go to x %s y %s as terrain costume %s',
                var('native stamp x') + item('motion x', var('motion slot')),
                var('motion center') + (var('motion frame') % '4' * '490' - '735'),
                floor(var('motion frame') / '4'),
            )
            stamp()


@actor.define(
    'choose CNZ2 lighting strip',
    at=(22900, 80),
    note=Note(
        'CNZ2 dry dark/bright strips: key=(bright*2+pri)*252+chunk. Hits clear brightness; code 0 keeps dry, >0 '
        'swaps col*2048+costume.',
        at=(23460, 80),
        size=(320, 115),
    ),
)
def choose_cnz2_lighting_strip():
    set_(
        'CNZ2 lighting slot',
        index_of(
            'CNZ2 lighting keys',
            (gt(var('cnz_light_fx'), 0) * 2 + var('terrain priority')) * 252 + var('terrain chunk'),
        ),
    )
    with if_(gt(var('CNZ2 lighting slot'), 0)):
        set_effect('BRIGHTNESS', 0)
        set_('CNZ2 lighting slot', item('CNZ2 lighting strips', var('CNZ2 lighting slot')))
        with if_(gt(var('CNZ2 lighting slot'), 0)):
            set_('terrain costume', var('CNZ2 lighting slot'))
