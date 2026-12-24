# scratch_edition/actors/zones/lbz_site_finale_actors.py
# the lbz site finale actors sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, call, change, direction, else_, eq, go_to, gt, if_, item, length, lt, Note, num, point_in_direction,
    repeat, round_, set_, stamp, switch_costume, var,
)

actor = Sprite('LBZ site finale actors', layer=53, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'original pose to stamp': 1,
    'original pose stage y': 0,
    'original pose stage x': 0,
    'stamp sheet': 0,
    'raw sheet': 0,
    'stamp hdir': 1,
    'fence slot': 25,
}
actor.lists = actor_data.lists('zones.lbz_site_finale_actors')
actor.costumes = actor_data.costumes('zones.lbz_site_finale_actors')


@actor.define('LBZ finale site draw actors', at=(48, 544))
def lbz_finale_site_draw_actors():
    set_('lbzf_render_row', num(1))
    with repeat(length('lbzf site image')):
        set_('original pose stage x', item('lbzf site x', var('lbzf_render_row')) - var('camera_x'))
        set_('original pose stage y', item('lbzf site y', var('lbzf_render_row')) - var('camera_y'))
        point_in_direction(90 * item('lbzf site face', var('lbzf_render_row')))
        set_('original pose to stamp', item('lbzf site image', var('lbzf_render_row')))
        call('stamp original pose from sheet')
        change('lbzf_render_row', 1)


@actor.when_received('objects_render', at=(32, 24))
def on_objects_render():
    with if_(eq(var('campaign act index'), num(12))):
        call('LBZ finale site draw actors')


@actor.define(
    'stamp original pose from sheet',
    at=(0, 360),
    note=Note(
        actor_data.baked_text('zones.lbz_site_finale_actors', 'stamp_original_pose_from_sheet'),
        at=(440, 360),
        size=(380, 115),
    ),
)
def stamp_original_pose_from_sheet():
    set_('original pose to stamp', 1 + (round_(var('original pose to stamp')) - 1) % 127)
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
