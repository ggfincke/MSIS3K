# scratch_edition/actors/zones/icecap_swing_and_collapsing_ledge.py
# the icecap swing and collapsing ledge sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, call, change, direction, else_, eq, floor, go_to, gt, hide, if_, item, length, lt, menu, not_,
    Note, note, num, or_, point_in_direction, repeat, round_, set_, show, stamp, sub, switch_costume, var,
)

actor = Sprite('IceCap swing and collapsing ledge', layer=49, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'ice paint cursor': 0,
    'ice paint layer': 0,
    'ice paint palette': 0,
    'ice paint image': 0,
    'ice paint orientation': 0,
    'ice paint offset': 0,
    'original pose to stamp': 1,
    'original pose stage y': 0,
    'original pose stage x': 0,
    'stamp sheet': 0,
    'stamp hdir': 1,
    'stamp x': 0,
    'stamp y': 0,
    'fence slot': 124,
    'icz snow draw i': 0,
    'icz snow costume': 0,
    'cached 1 8': 0,
    'cached 2 5': 0,
}
actor.lists = actor_data.lists('zones.icecap_swing_and_collapsing_ledge')
actor.costumes = actor_data.costumes('zones.icecap_swing_and_collapsing_ledge')


@actor.define('stamp current ice ride piece', at=(3900, 700))
def stamp_current_ice_ride_piece():
    set_('cached 1 8', item('ice ride pose', var('ice paint cursor')))
    note(
        'Pose 192 is the frozen ice shell; stamp it on layer 3 over Sonic.',
        at=(6620, 880),
        size=(340, 110),
        minimized=True,
    )
    with if_(
        or_(
            and_(eq(var('ice paint layer'), num(1)), eq(var('cached 1 8'), num(1))),
            or_(
                and_(
                    eq(var('ice paint layer'), num(2)),
                    and_(gt(var('cached 1 8'), 2), not_(eq(var('cached 1 8'), num(192)))),
                ),
                and_(
                    eq(var('ice paint layer'), num(3)),
                    or_(eq(var('cached 1 8'), num(2)), eq(var('cached 1 8'), num(192))),
                ),
            ),
        ),
    ):
        with if_(
            and_(
                eq(var('campaign act index'), num(10)),
                lt(item('ice ride y', var('ice paint cursor')), var('s3k_water_visual_y')),
            ),
        ):
            set_('ice paint palette', num(2))
        with else_():
            set_('ice paint palette', 3 + floor(var('stage_ticks') / 6) % 16)
        set_(
            'ice paint image',
            item(
                'ice ride costumes',
                item('ice ride palette offsets', var('cached 1 8')) + var('ice paint palette'),
            ),
        )
        set_('ice paint orientation', item('ice ride facing', var('ice paint cursor')))
        set_('ice paint offset', item('ice pivot x', var('cached 1 8')))
        with if_(lt(var('ice paint image'), 0)):
            set_('ice paint image', 0 - var('ice paint image'))
            set_('ice paint orientation', 0 - item('ice ride facing', var('ice paint cursor')))
            set_('ice paint offset', item('ice pivot width', var('cached 1 8')) - var('ice paint offset'))
        point_in_direction(var('ice paint orientation') * 90)
        set_(
            'original pose stage x',
            sub(
                item('ice ride x', var('ice paint cursor')) - var('camera_x'),
                var('ice paint orientation') * var('ice paint offset'),
            ),
        )
        set_('cached 2 5', item('ice ride y', var('ice paint cursor')) - var('camera_y'))
        set_(
            'original pose stage y',
            add(
                var('cached 2 5') - var('s3k_wrap_px') * round_(var('cached 2 5') / var('s3k_wrap_px')),
                item('ice pivot y', var('cached 1 8')),
            ),
        )
        set_('original pose to stamp', var('ice paint image'))
        call('stamp original pose from sheet')


@actor.define('draw ice ride layer', at=(0, 790))
def draw_ice_ride_layer():
    set_('ice paint cursor', num('1'))
    show()
    with repeat(length('ice ride pose')):
        call('stamp current ice ride piece')
        change('ice paint cursor', 1)
    hide()


@actor.when_received('zone_mid_render', at=(0, 800))
def on_zone_mid_render():
    with if_(gt(length('ice ride pose'), 0)):
        set_('ice paint layer', num('1'))
        call('draw ice ride layer')


@actor.when_received('objects_render', at=(0, 860))
def on_objects_render():
    with if_(gt(length('ice ride pose'), 0)):
        set_('ice paint layer', num(2))
        call('draw ice ride layer')
    with if_(and_(eq(var('campaign act index'), num(10)), gt(length('ice ride pose'), 0))):
        call('draw IceCap snow')


@actor.when_received('campaign foreground', at=(0, 920))
def on_campaign_foreground():
    with if_(gt(length('ice ride pose'), 0)):
        set_('ice paint layer', num(3))
        call('draw ice ride layer')


@actor.define(
    'stamp original pose from sheet',
    at=(0, 360),
    note=Note(
        actor_data.baked_text('zones.icecap_swing_and_collapsing_ledge', 'stamp_original_pose_from_sheet'),
        at=(440, 360),
        size=(380, 115),
    ),
)
def stamp_original_pose_from_sheet():
    set_(
        'original pose to stamp',
        1 + (round_(var('original pose to stamp')) - 1) % length('sheet for original pose'),
    )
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
        set_(
            'stamp x',
            var('original pose stage x') + item('pose x offset', var('original pose to stamp')) * var('stamp hdir'),
        )
        set_(
            'stamp y',
            var('original pose stage y') + item('vertical offset for original pose', var('original pose to stamp')),
        )
        with if_(or_(gt(var('stamp sheet'), 33), or_(gt(abs_(var('stamp x')), 220), gt(abs_(var('stamp y')), 160)))):
            switch_costume(var('fence slot'))
            go_to(var('stamp x'), var('stamp y'))
            switch_costume(var('stamp sheet'))
        with else_():
            switch_costume(var('stamp sheet'))
            go_to(var('stamp x'), var('stamp y'))
        stamp()


@actor.define(
    'draw IceCap snow',
    at=(2400, 80),
    note=Note(
        'Stamp Act 2 snow poses (-501..-506) from ice ride lists at 200% with dry/wet costumes.',
        at=(2960, 80),
        size=(320, 96),
        minimized=True,
    ),
)
def draw_icecap_snow():
    show()
    point_in_direction(90)
    set_('icz snow draw i', num('1'))
    with repeat(length('ice ride pose')):
        set_('cached 1 8', item('ice ride pose', var('icz snow draw i')))
        with if_(and_(lt(var('cached 1 8'), -500), gt(var('cached 1 8'), -507))):
            set_(
                'icz snow costume',
                add(
                    -362 - var('cached 1 8'),
                    6 * lt(item('ice ride y', var('icz snow draw i')), var('s3k_water_visual_y')),
                ),
            )
            switch_costume(menu('hydro-fence'))
            go_to(
                item('ice ride x', var('icz snow draw i')) - var('camera_x'),
                item('ice ride y', var('icz snow draw i')) - var('camera_y'),
            )
            switch_costume(var('icz snow costume'))
            stamp()
        change('icz snow draw i', 1)
    hide()
