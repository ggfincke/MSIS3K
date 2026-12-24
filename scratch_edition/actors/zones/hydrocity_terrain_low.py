# scratch_edition/actors/zones/hydrocity_terrain_low.py
# the hydrocity terrain low sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, call, ceiling, change, clear, create_clone, else_, eq, floor, go_to, gt, if_,
    index_of, item, join, length, length_of, letter_of, lt, menu, mul, not_, Note, num, or_, repeat, repeat_until,
    replace, set_, stamp, switch_costume, var,
)

actor = Sprite('Hydrocity Terrain low', layer=62, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'hcz tables loaded': 0,
    'hcz slot offset': 0,
    'hcz run row offset': 0,
    'hcz runs offset': 0,
    'hcz cached key': '',
    'hcz key now': '',
    'hcz first col': 0,
    'hcz first row': 0,
    'hcz low anim end': 0,
    'hcz low line end': 0,
    'hcz low stamp end': 0,
    'hcz text': '',
    'hcz cursor': 0,
    'hcz limit': 0,
    'hcz digit': 0,
    'hcz value': 0,
    'hcz end col': 0,
    'hcz row': 0,
    'hcz col': 0,
    'hcz row stride': 0,
    'hcz act run row': 0,
    'hcz act slot': 0,
    'hcz chunk row': 0,
    'hcz chunk col': 0,
    'hcz row base': 0,
    'hcz variant': 0,
    'hcz row part': 0,
    'hcz run': 0,
    'hcz span': 0,
    'hcz run start': 0,
    'hcz stop': 0,
    'hcz chunk end': 0,
    'hcz chunk': 0,
    'hcz slot base': 0,
    'hcz line from': 0,
    'hcz index': 0,
    'hcz stamp': 0,
    'hcz line': 0,
    'hcz anim cursor': 0,
    'hcz anim count': 0,
    'hcz line count': 0,
    'hcz seq': 0,
    'hcz draw y': 0,
    'hcz draw y base': 0,
    'hcz row stamps': 0,
    'terrain worker': 0,
}
actor.lists = actor_data.lists('zones.hydrocity_terrain_low')
actor.costumes = actor_data.costumes('zones.hydrocity_terrain_low')


@actor.define('unpack hydrocity stream %s width %s', 'stream', 'width', at=(1560, 0))
def unpack_hydrocity_stream_width():
    set_('hcz text', item('archive rows', arg('stream')))
    set_('hcz cursor', num('1'))
    set_('hcz limit', length_of(var('hcz text')))
    with repeat_until(gt(var('hcz cursor'), var('hcz limit'))):
        set_('hcz digit', index_of('hcz terrain alphabet', letter_of(var('hcz cursor'), var('hcz text'))) - 1)
        change('hcz cursor', 1)
        with if_(eq(var('hcz digit'), num(64))):
            set_('hcz value', index_of('hcz terrain alphabet', letter_of(var('hcz cursor'), var('hcz text'))) - 1)
            change('hcz cursor', 1)
            with repeat(var('hcz value')):
                append('hcz table', 0)
        with else_():
            set_('hcz value', var('hcz digit'))
            with repeat(arg('width') - 1):
                set_(
                    'hcz value',
                    add(
                        var('hcz value') * 64,
                        index_of('hcz terrain alphabet', letter_of(var('hcz cursor'), var('hcz text'))) - 1,
                    ),
                )
                change('hcz cursor', 1)
            append('hcz table', var('hcz value'))


@actor.define(
    'unpack hydrocity terrain tables',
    at=(1560, 680),
    note=Note(
        "Unpacks the active Hydrocity act's 4 streams from Stage archive rows during install Hydrocity records, "
        'clears hcz text, and records archive act in hcz tables loaded.',
        at=(1920, 680),
        size=(320, 120),
        minimized=True,
    ),
)
def unpack_hydrocity_terrain_tables():
    clear('hcz table')
    call('unpack hydrocity stream %s width %s', '1', 2)
    set_('hcz slot offset', length('hcz table'))
    call('unpack hydrocity stream %s width %s', 2, 2)
    set_('hcz run row offset', length('hcz table'))
    call('unpack hydrocity stream %s width %s', 3, 2)
    set_('hcz runs offset', length('hcz table'))
    call('unpack hydrocity stream %s width %s', 4, 3)
    set_('hcz text', '')
    set_('hcz tables loaded', var('archive act'))


@actor.define(
    'build hydrocity terrain layer cache %s',
    'layer',
    at=(720, 0),
    note=Note(
        "Single code path for both priority layers (0=low, 1=high) over the active act's compacted table (96 run "
        'rows/layer, half of slot span/layer). Preserves wet/dry check, Act 1 overflow (chunk_col >= 112), and Act '
        '1 intro swaps (poses 1..10).',
        at=(1140, 0),
        size=(320, 120),
        minimized=True,
    ),
)
def build_hydrocity_terrain_layer_cache():
    set_('hcz end col', var('hcz first col') + 16)
    set_('hcz row', var('hcz first row'))
    set_('hcz row stride', 80 + var('s3k_act') * 32)
    set_('hcz act run row', var('hcz run row offset') + (arg('layer') * 96 + 1))
    set_(
        'hcz act slot',
        var('hcz slot offset') + arg('layer') * ((var('hcz run row offset') - var('hcz slot offset')) / 2),
    )
    with repeat(13):
        with if_(and_(not_(lt(var('hcz row'), 0)), lt(var('hcz row'), 96))):
            set_('hcz chunk row', floor(var('hcz row') / 4))
            set_('hcz row base', var('hcz chunk row') * var('hcz row stride') + 1)
            set_('hcz variant', num(0))
            with if_(not_(gt(var('hcz row') * -32, var('s3k_water_visual_y')))):
                set_('hcz variant', num('1'))
            set_('hcz row part', var('hcz row') % 4 * 4 + 1)
            set_('hcz col', var('hcz first col'))
            set_('hcz run', var('hcz runs offset') + item('hcz table', var('hcz act run row') + var('hcz row')))
            set_('hcz span', item('hcz table', var('hcz run')))
            with repeat_until(
                or_(
                    eq(var('hcz span'), num(0)),
                    gt(floor(var('hcz span') / 465) + var('hcz span') % 465, var('hcz col')),
                ),
            ):
                change('hcz run', 1)
                set_('hcz span', item('hcz table', var('hcz run')))
            set_('hcz chunk end', num(-1))
            set_('hcz line from', length('hcz stamp pose'))
            with repeat_until(
                or_(eq(var('hcz span'), num(0)), not_(lt(floor(var('hcz span') / 465), var('hcz end col')))),
            ):
                set_('hcz run start', floor(var('hcz span') / 465))
                with if_(gt(var('hcz run start'), var('hcz col'))):
                    set_('hcz col', var('hcz run start'))
                set_('hcz stop', var('hcz run start') + var('hcz span') % 465)
                with if_(gt(var('hcz stop'), var('hcz end col'))):
                    set_('hcz stop', var('hcz end col'))
                with repeat(var('hcz stop') - var('hcz col')):
                    with if_(gt(var('hcz col'), var('hcz chunk end'))):
                        set_('hcz chunk col', floor(var('hcz col') / 4))
                        with if_(or_(lt(var('hcz chunk col'), 112), eq(var('s3k_act'), num(2)))):
                            set_('hcz chunk', item('act1_layout', var('hcz row base') + var('hcz chunk col')))
                        with else_():
                            set_('hcz chunk', 180 + (var('hcz chunk row') + var('hcz chunk col')) % 4)
                        set_(
                            'hcz slot base',
                            add(
                                mul(
                                    item(
                                        'hcz table',
                                        var('hcz act slot') + (var('hcz chunk') * 2 + var('hcz variant') + 1),
                                    ),
                                    16,
                                ),
                                var('hcz row part'),
                            ),
                        )
                        set_('hcz chunk end', var('hcz col') - var('hcz col') % 4 + 3)
                    set_('hcz index', item('hcz table', var('hcz slot base') + var('hcz col') % 4))
                    with if_(not_(eq(var('hcz index'), num(0)))):
                        with if_(gt(var('hcz index'), 2041)):
                            append('hcz anim at', length('hcz stamp pose') + 1)
                            append('hcz anim seq', var('hcz index') - 2041)
                            append('hcz stamp pose', 0)
                        with else_():
                            with if_(
                                and_(
                                    and_(eq(var('s3k_act'), num(1)), eq(var('s3k_intro_palette'), num(1))),
                                    lt(var('hcz index'), 11),
                                ),
                            ):
                                set_('hcz index', item('hcz intro swap', var('hcz index')))
                            append('hcz stamp pose', var('hcz index') - 1)
                        append('hcz stamp x', var('hcz col') * 32 + 16)
                    change('hcz col', 1)
                change('hcz run', 1)
                set_('hcz span', item('hcz table', var('hcz run')))
            with if_(gt(length('hcz stamp pose'), var('hcz line from'))):
                append('hcz line y', var('hcz row') * -32 - 16)
                append('hcz line count', length('hcz stamp pose') - var('hcz line from'))
        change('hcz row', 1)


@actor.define('rebuild hydrocity terrain cache', at=(1560, 1080))
def rebuild_hydrocity_terrain_cache():
    clear('hcz stamp pose')
    clear('hcz stamp x')
    clear('hcz anim at')
    clear('hcz anim seq')
    clear('hcz line y')
    clear('hcz line count')
    call('build hydrocity terrain layer cache %s', 0)
    set_('hcz low anim end', length('hcz anim at'))
    set_('hcz low line end', length('hcz line y'))
    set_('hcz low stamp end', length('hcz stamp pose'))
    call('build hydrocity terrain layer cache %s', '1')
    set_('hcz cached key', var('hcz key now'))


@actor.define(
    'render hydrocity terrain layer %s',
    'layer',
    at=(3500, 1500),
    note=Note(
        'Shared Hydrocity low/high layer renderer. Caches both priority slices under one viewport key; hoists '
        'abs(draw_y) < 197 culling per line and stamps 6-pose vertical strips inline (2 O(1) switches, 1 move).',
        at=(3960, 1500),
        size=(320, 120),
        minimized=True,
    ),
)
def render_hydrocity_terrain_layer():
    with if_(eq(var('mode_active'), num(1))):
        with if_(or_(eq(var('s3k_act'), num(1)), eq(var('s3k_act'), num(2)))):
            with if_(eq(var('hcz tables loaded'), var('s3k_act') + 2)):
                set_('hcz first col', floor((var('camera_x') - 240) / 32))
                set_('hcz first row', floor((0 - var('camera_y') - 180) / 32))
                set_(
                    'hcz key now',
                    join(
                        join(
                            join(join(var('hcz first col'), ','), var('hcz first row')),
                            join(',', join(var('s3k_act'), var('s3k_intro_palette'))),
                        ),
                        join(',', ceiling((0 - var('s3k_water_visual_y')) / 32)),
                    ),
                )
                with if_(not_(eq(var('hcz key now'), var('hcz cached key')))):
                    call('rebuild hydrocity terrain cache')
                with if_(eq(arg('layer'), num(0))):
                    set_('hcz anim cursor', num(0))
                    set_('hcz anim count', var('hcz low anim end'))
                    set_('hcz line', num(0))
                    set_('hcz line count', var('hcz low line end'))
                    set_('hcz stamp', num(0))
                with else_():
                    set_('hcz anim cursor', var('hcz low anim end'))
                    set_('hcz anim count', length('hcz anim at') - var('hcz low anim end'))
                    set_('hcz line', var('hcz low line end'))
                    set_('hcz line count', length('hcz line y') - var('hcz low line end'))
                    set_('hcz stamp', var('hcz low stamp end'))
                with repeat(var('hcz anim count')):
                    change('hcz anim cursor', 1)
                    set_('hcz seq', item('hcz anim seq', var('hcz anim cursor')))
                    replace(
                        'hcz stamp pose',
                        item('hcz anim at', var('hcz anim cursor')),
                        add(
                            item('hcz anim base', var('hcz seq')),
                            item(
                                'hcz anim pattern',
                                add(
                                    item('hcz anim start', var('hcz seq')),
                                    var('stage_ticks') % item('hcz anim period', var('hcz seq')),
                                ),
                            ),
                        ),
                    )
                with repeat(var('hcz line count')):
                    change('hcz line', 1)
                    set_('hcz draw y', item('hcz line y', var('hcz line')) - var('camera_y'))
                    set_('hcz row stamps', item('hcz line count', var('hcz line')))
                    with if_(lt(abs_(var('hcz draw y')), 197)):
                        set_('hcz draw y base', var('hcz draw y') - 1000)
                        with repeat(var('hcz row stamps')):
                            change('hcz stamp', 1)
                            set_('hcz index', item('hcz stamp pose', var('hcz stamp')))
                            switch_costume(add(424, 0))
                            go_to(
                                item('hcz stamp x', var('hcz stamp')) - var('camera_x'),
                                var('hcz draw y base') + var('hcz index') % 6 * 400,
                            )
                            switch_costume(floor(var('hcz index') / 6) + 1)
                            stamp()
                    with else_():
                        change('hcz stamp', var('hcz row stamps'))


@actor.when_received(
    'terrain_low_render',
    at=(0, 0),
    note=Note(
        'Handles both terrain_low_render (layer 0) and terrain_high_render (layer 1) for campaign zone 2.',
        at=(0, -140),
        size=(320, 120),
        minimized=True,
    ),
)
def on_terrain_low_render():
    with if_(eq(var('terrain worker'), num(1))):
        with if_(eq(var('campaign zone'), num(2))):
            call('render hydrocity terrain layer %s', 0)


@actor.when_received('terrain_high_render', at=(320, 0))
def on_terrain_high_render():
    with if_(eq(var('terrain worker'), num(1))):
        with if_(eq(var('campaign zone'), num(2))):
            call('render hydrocity terrain layer %s', '1')


@actor.when_received(
    'install Hydrocity records',
    at=(-420, 0),
    note=Note(
        "Runs at the end of load selected level. Clears stale viewport caches, unpacks the active Hydrocity act's "
        '4 streams from archive rows, or empties hcz table on non-Hydrocity acts so live saves stay compact.',
        at=(-420, -140),
        size=(320, 120),
        minimized=True,
    ),
)
def on_install_hydrocity_records():
    with if_(eq(var('terrain worker'), num(1))):
        clear('hcz stamp pose')
        clear('hcz stamp x')
        clear('hcz anim at')
        clear('hcz anim seq')
        clear('hcz line y')
        clear('hcz line count')
        set_('hcz cached key', '')
        with if_(eq(length('archive rows'), num(4))):
            call('unpack hydrocity terrain tables')
        with else_():
            clear('hcz table')
            set_('hcz tables loaded', num(0))


@actor.when_flag(at=(2580, 200))
def when_flag_clicked():
    create_clone(menu('_myself_'))


@actor.when_cloned(at=(2580, 420))
def when_cloned():
    set_('terrain worker', num('1'))
