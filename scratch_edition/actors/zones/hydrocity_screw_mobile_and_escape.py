# scratch_edition/actors/zones/hydrocity_screw_mobile_and_escape.py
# the hydrocity screw mobile and escape sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, call, change, direction, else_, go_to, gt, hide, if_, item, length, loose, lt, Note, num,
    point_in_direction, repeat, round_, set_, set_rotation_style, set_size, show, stamp, switch_costume, var,
)

actor = Sprite('Hydrocity Screw Mobile and escape', layer=25, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'boss ink cursor': 0,
    'original pose to stamp': 1,
    'original pose stage y': 0,
    'original pose stage x': 0,
    'stamp sheet': 0,
    'raw sheet': 0,
    'stamp hdir': 1,
    'fence slot': 43,
}
actor.lists = actor_data.lists('zones.hydrocity_screw_mobile_and_escape')
actor.costumes = actor_data.costumes('zones.hydrocity_screw_mobile_and_escape')


@actor.when_received('objects_render', at=(0, 10))
def on_objects_render():
    call('stamp Hydrocity boss rear stamps')


@actor.define('stamp Hydrocity boss rear stamps', at=(0, 310))
def stamp_hydrocity_boss_rear_stamps():
    with if_(gt(length('Hydrocity boss rear stamps'), 0)):
        show()
        switch_costume(loose(num('1')))
        set_size(200)
        set_('boss ink cursor', num('1'))
        with repeat(length('Hydrocity boss rear stamps') / 4):
            set_rotation_style('left-right')
            point_in_direction(90 * item('Hydrocity boss rear stamps', var('boss ink cursor') + 3))
            set_('original pose stage x', item('Hydrocity boss rear stamps', var('boss ink cursor') + 1))
            set_('original pose stage y', item('Hydrocity boss rear stamps', var('boss ink cursor') + 2))
            set_('original pose to stamp', item('Hydrocity boss rear stamps', var('boss ink cursor')))
            switch_costume(num('1'))
            with if_(and_(gt(var('original pose to stamp'), 226), lt(var('original pose to stamp'), 255))):
                set_size('212.5')
            with else_():
                set_size(200)
            call('stamp original pose from sheet')
            change('boss ink cursor', 4)
        hide()


@actor.when_received('zone_front_render', at=(0, 320))
def on_zone_front_render():
    call('stamp Hydrocity boss front stamps')


@actor.define('stamp Hydrocity boss front stamps', at=(0, 620))
def stamp_hydrocity_boss_front_stamps():
    with if_(gt(length('Hydrocity boss front stamps'), 0)):
        show()
        switch_costume(loose(num('1')))
        set_size(200)
        set_('boss ink cursor', num('1'))
        with repeat(length('Hydrocity boss front stamps') / 4):
            set_rotation_style('left-right')
            point_in_direction(90 * item('Hydrocity boss front stamps', var('boss ink cursor') + 3))
            set_('original pose stage x', item('Hydrocity boss front stamps', var('boss ink cursor') + 1))
            set_('original pose stage y', item('Hydrocity boss front stamps', var('boss ink cursor') + 2))
            set_('original pose to stamp', item('Hydrocity boss front stamps', var('boss ink cursor')))
            call('stamp original pose from sheet')
            change('boss ink cursor', 4)
        hide()


@actor.define(
    'stamp original pose from sheet',
    at=(1400, 360),
    note=Note(
        '55 costumes (slots 1..42 base/strip sheets, slot 43 fence, slots 44..55 HCZ2 bridge/button & Knuckles '
        'sheets). Cull-first X/Y, numeric costume IDs, no post-stamp restore.',
        at=(1840, 360),
        size=(380, 115),
    ),
)
def stamp_original_pose_from_sheet():
    set_(
        'original pose to stamp',
        1 + (round_(var('original pose to stamp')) - 1) % length('sheet for original pose'),
    )
    set_('raw sheet', item('sheet for original pose', var('original pose to stamp')))
    set_('stamp sheet', abs_(var('raw sheet')))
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
        with if_(lt(var('raw sheet'), 0)):
            set_('stamp hdir', 0 - var('stamp hdir'))
            point_in_direction(90 * var('stamp hdir'))
        switch_costume(var('fence slot'))
        go_to(
            var('original pose stage x') + item('pose x offset', var('original pose to stamp')) * var('stamp hdir'),
            var('original pose stage y') + item('vertical offset for original pose', var('original pose to stamp')),
        )
        switch_costume(var('stamp sheet'))
        stamp()
