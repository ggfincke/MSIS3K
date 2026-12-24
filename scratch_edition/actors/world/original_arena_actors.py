# scratch_edition/actors/world/original_arena_actors.py
# the original arena actors sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, call, change, direction, else_, eq, go_to, gt, hide, if_, item, length, loose, lt, mul, Note,
    num, point_in_direction, repeat, round_, set_, set_rotation_style, set_size, show, stamp, switch_costume, var,
)

actor = Sprite('Original arena actors', layer=1, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'arena draw index': 0,
    'original pose to stamp': 1,
    'original pose stage y': 0,
    'original pose vertical direction': 1,
    'original pose stage x': 0,
    'stamp sheet': 0,
    'stamp hdir': 1,
    'fence slot': 123,
}
actor.lists = actor_data.lists('world.original_arena_actors')
actor.costumes = actor_data.costumes('world.original_arena_actors')


@actor.when_received('objects_render', at=(0, 10))
def on_objects_render():
    call('stamp Original arena back poses')


@actor.define('stamp Original arena back poses', at=(1400, 1320))
def stamp_original_arena_back_poses():
    with if_(gt(length('Original arena back poses'), 0)):
        show()
        switch_costume(loose(num('1')))
        set_size(200)
        set_('arena draw index', num('1'))
        with repeat(length('Original arena back poses') / 5):
            set_rotation_style('left-right')
            set_('original pose vertical direction', num('1'))
            point_in_direction(90 * item('Original arena back poses', var('arena draw index') + 3))
            with if_(eq(item('Original arena back poses', var('arena draw index') + 4), num(1))):
                set_rotation_style('all around')
                set_('original pose vertical direction', num(-1))
                point_in_direction(-90)
            set_('original pose stage x', item('Original arena back poses', var('arena draw index') + 1))
            set_('original pose stage y', item('Original arena back poses', var('arena draw index') + 2))
            set_('original pose to stamp', item('Original arena back poses', var('arena draw index')))
            call('stamp original pose from sheet')
            change('arena draw index', 5)
        hide()


@actor.when_received('zone_front_render', at=(0, 380))
def on_zone_front_render():
    call('stamp Original arena front poses')


@actor.define('stamp Original arena front poses', at=(0, 740))
def stamp_original_arena_front_poses():
    with if_(gt(length('Original arena front poses'), 0)):
        show()
        switch_costume(loose(num('1')))
        set_size(200)
        set_('arena draw index', num('1'))
        with repeat(length('Original arena front poses') / 5):
            set_rotation_style('left-right')
            set_('original pose vertical direction', num('1'))
            point_in_direction(90 * item('Original arena front poses', var('arena draw index') + 3))
            with if_(eq(item('Original arena front poses', var('arena draw index') + 4), num(1))):
                set_rotation_style('all around')
                set_('original pose vertical direction', num(-1))
                point_in_direction(-90)
            set_('original pose stage x', item('Original arena front poses', var('arena draw index') + 1))
            set_('original pose stage y', item('Original arena front poses', var('arena draw index') + 2))
            set_('original pose to stamp', item('Original arena front poses', var('arena draw index')))
            call('stamp original pose from sheet')
            change('arena draw index', 5)
        hide()


@actor.define(
    'stamp original pose from sheet',
    at=(1400, 370),
    note=Note(
        actor_data.baked_text('world.original_arena_actors', 'stamp_original_pose_from_sheet'),
        at=(1400, 200),
        size=(380, 115),
    ),
)
def stamp_original_pose_from_sheet():
    set_('original pose to stamp', 1 + (round_(var('original pose to stamp')) - 1) % 909)
    set_('stamp sheet', item('sheet for original pose', var('original pose to stamp')))
    with if_(
        and_(
            gt(var('stamp sheet'), 0),
            and_(
                lt(abs_(var('original pose stage x')), item('sheet cull x', var('stamp sheet'))),
                lt(abs_(var('original pose stage y')), item('cull y for original pose sheet', var('stamp sheet'))),
            ),
        ),
    ):
        with if_(lt(direction(), 0)):
            set_('stamp hdir', num(-1))
        with else_():
            set_('stamp hdir', num('1'))
        switch_costume(var('fence slot'))
        go_to(
            var('original pose stage x') + item('pose x offset', var('original pose to stamp')) * var('stamp hdir'),
            add(
                var('original pose stage y'),
                mul(
                    item('vertical offset for original pose', var('original pose to stamp')),
                    var('original pose vertical direction'),
                ),
            ),
        )
        switch_costume(var('stamp sheet'))
        stamp()
