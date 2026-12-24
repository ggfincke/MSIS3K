# scratch_edition/actors/world/encounter_poses.py
# the encounter poses sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, call, change, direction, else_, go_to, gt, hide, if_, item, length, loose, lt, Note, num,
    point_in_direction, repeat, round_, set_, set_size, show, stamp, switch_costume, var,
)

actor = Sprite('Encounter poses', layer=51, visible=False, rotation_style='left-right')
actor.variables = {
    'enc stamp cursor': 0,
    'original pose to stamp': 1,
    'original pose stage y': 0,
    'original pose stage x': 0,
    'stamp sheet': 0,
    'raw sheet': 0,
    'stamp hdir': 1,
    'fence slot': 98,
}
actor.lists = actor_data.lists('world.encounter_poses')
actor.costumes = actor_data.costumes('world.encounter_poses')


@actor.when_received('objects_render', at=(0, 10))
def on_objects_render():
    call('enc stamp actors')


@actor.define('enc stamp actors', at=(0, 240))
def enc_stamp_actors():
    show()
    switch_costume(loose(num('1')))
    set_size(200)
    set_('enc stamp cursor', num('1'))
    with repeat(length('enc stamps slot')):
        point_in_direction(90 * item('enc stamps flip', var('enc stamp cursor')))
        set_('original pose stage x', item('enc stamps x', var('enc stamp cursor')) - var('camera_x'))
        set_('original pose stage y', item('enc stamps y', var('enc stamp cursor')) - var('camera_y'))
        set_('original pose to stamp', item('enc physical pose', item('enc stamps slot', var('enc stamp cursor'))))
        call('stamp original pose from sheet')
        change('enc stamp cursor', 1)
    hide()


@actor.define(
    'stamp original pose from sheet',
    at=(0, 360),
    note=Note(
        actor_data.baked_text('world.encounter_poses', 'stamp_original_pose_from_sheet'),
        at=(440, 360),
        size=(380, 115),
    ),
)
def stamp_original_pose_from_sheet():
    set_('original pose to stamp', 1 + (round_(var('original pose to stamp')) - 1) % 500)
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
