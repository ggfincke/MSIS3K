# scratch_edition/actors/world/object_and_story_stamps.py
# the object and story stamps sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, add, and_, call, change, clear, direction, else_, eq, go_to, gt, if_, item, length, lt, menu, mul, not_,
    Note, note, num, or_, point_in_direction, repeat, round_, set_, set_effect, set_rotation_style, stamp,
    switch_costume, var,
)

actor = Sprite('Object and story stamps', layer=10, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'media draw index': 0,
    'media draw selected': 0,
    'media common index': 0,
    'media common slot': 0,
    'object pose to stamp': 1,
    'object pose stage y': 0,
    'object pose vertical direction': 1,
    'object pose stage x': 0,
    'stamp sheet': 0,
    'stamp hdir': 1,
    'stamp x': 0,
    'stamp y': 0,
    'fence slot': 146,
    'hcz stamp i': 0,
    'hcz stamp pose 2': 0,
    'CNZ barrier stamp i': 0,
    'CNZ barrier stamp pose': 0,
    'cached 1 2': 0,
    'cached 2 2': 0,
}
actor.lists = actor_data.lists('world.object_and_story_stamps')
actor.costumes = actor_data.costumes('world.object_and_story_stamps')


@actor.define('media stamp published rings and posts', at=(0, 440))
def media_stamp_published_rings_and_posts():
    set_('media common index', '1')
    set_rotation_style('left-right')
    set_('object pose vertical direction', num('1'))
    point_in_direction(90)
    with repeat(length('campaign render frame')):
        set_(
            'media common slot',
            item('campaign render frame', var('media common index')) + (var('s3k_act') - 1) * 168,
        )
        set_(
            'cached 1 2',
            add(
                item('campaign render x', var('media common index')) - var('camera_x'),
                item('media common offset x', var('media common slot')),
            ),
        )
        set_(
            'cached 2 2',
            add(
                item('campaign render y', var('media common index')) - var('camera_y'),
                item('media common offset y', var('media common slot')),
            ),
        )
        with if_(
            and_(
                gt(item('media common pose', var('media common slot')), 0),
                and_(lt(abs_(var('cached 1 2')), 270), lt(abs_(var('cached 2 2')), 225)),
            ),
        ):
            set_('object pose stage x', var('cached 1 2'))
            set_('object pose stage y', var('cached 2 2'))
            set_('object pose to stamp', item('media common pose', var('media common slot')) + 1)
            call('stamp packed object pose')
        change('media common index', 1)


@actor.define('media stamp ordered native objects', at=(0, 790))
def media_stamp_ordered_native_objects():
    with if_(eq(var('media queue owns common'), num(0))):
        call('media stamp published rings and posts')
    set_('media draw index', '1')
    with repeat(length('media draw pose')):
        set_('media draw selected', item('media draw pose', var('media draw index')))
        with if_(
            and_(
                gt(var('media draw selected'), 0),
                lt(var('media draw selected'), var('media native pose count') + 1),
            ),
        ):
            with if_(eq(item('media draw style', var('media draw index')), 'all around')):
                set_rotation_style('all around')
                set_('object pose vertical direction', num(-1))
            with else_():
                set_rotation_style('left-right')
                set_('object pose vertical direction', num('1'))
            point_in_direction(item('media draw direction', var('media draw index')))
            set_('object pose stage x', item('media draw x', var('media draw index')))
            set_('object pose stage y', item('media draw y', var('media draw index')))
            set_('object pose to stamp', var('media draw selected') + 1)
            with if_(not_(eq(var('cnz_light_fx'), num(0)))):
                note(
                    'Only cylinders, balloons, bumpers and hover fans use the flashing palette lines.',
                    at=(2760, 1850),
                    size=(340, 100),
                    minimized=True,
                )
                set_effect(
                    'BRIGHTNESS',
                    mul(
                        var('cnz_light_fx'),
                        and_(
                            gt(var('object pose stage y') + var('camera_y'), var('s3k_water_visual_y')),
                            or_(
                                and_(gt(var('object pose to stamp'), 466), lt(var('object pose to stamp'), 475)),
                                and_(gt(var('object pose to stamp'), 568), lt(var('object pose to stamp'), 631)),
                            ),
                        ),
                    ),
                )
            call('stamp packed object pose')
        note(
            'Stamp LBZ collapse-bridges and falling debris (dry/wet) with fence-before-move.',
            at=(1240, 2050),
            size=(320, 84),
            minimized=True,
        )
        with if_(
            and_(lt(var('media draw selected'), 0), eq(item('media draw style', var('media draw index')), 'lbz_cb')),
        ):
            set_rotation_style('left-right')
            switch_costume(var('fence slot'))
            point_in_direction(item('media draw direction', var('media draw index')))
            go_to(item('media draw x', var('media draw index')), item('media draw y', var('media draw index')))
            switch_costume(0 - var('media draw selected'))
            stamp()
        change('media draw index', 1)
    set_effect('BRIGHTNESS', 0)
    clear('media draw pose')
    clear('media draw x')
    clear('media draw y')
    clear('media draw direction')
    clear('media draw style')


@actor.when_received('objects_render', at=(0, 800))
def on_objects_render():
    call('stamp Carnival Night barriers')
    call('stamp HCZ effects')
    call('media stamp ordered native objects')


@actor.define(
    'stamp packed object pose',
    at=(560, 40),
    note=Note(
        actor_data.baked_text('world.object_and_story_stamps', 'stamp_packed_object_pose'),
        at=(1000, 40),
        size=(380, 115),
    ),
)
def stamp_packed_object_pose():
    set_('object pose to stamp', 1 + (round_(var('object pose to stamp')) - 1) % 822)
    set_('stamp sheet', item('object pose sheet', var('object pose to stamp')))
    with if_(
        and_(
            gt(var('stamp sheet'), 0),
            and_(
                lt(abs_(var('object pose stage x')), item('object pose cull x', var('stamp sheet'))),
                lt(abs_(var('object pose stage y')), item('object pose sheet cull', var('stamp sheet'))),
            ),
        ),
    ):
        with if_(lt(direction(), 0)):
            set_('stamp hdir', num(-1))
        with else_():
            set_('stamp hdir', num('1'))
        set_(
            'stamp x',
            add(
                var('object pose stage x'),
                item('object pose x offset', var('object pose to stamp')) * var('stamp hdir'),
            ),
        )
        set_(
            'stamp y',
            add(
                var('object pose stage y'),
                mul(
                    item('object pose vertical offset', var('object pose to stamp')),
                    var('object pose vertical direction'),
                ),
            ),
        )
        with if_(or_(gt(var('stamp sheet'), 20), or_(gt(abs_(var('stamp x')), 220), gt(abs_(var('stamp y')), 160)))):
            switch_costume(var('fence slot'))
            go_to(var('stamp x'), var('stamp y'))
            switch_costume(var('stamp sheet'))
        with else_():
            switch_costume(var('stamp sheet'))
            go_to(var('stamp x'), var('stamp y'))
        stamp()


@actor.define(
    'stamp HCZ effects',
    at=(2960, 80),
    note=Note(
        'Stamp HCZ2 wall debris, waterfall splashes, and water drops (costumes 164..189) queued as negative poses '
        'in media draw pose.',
        at=(3520, 80),
        size=(360, 100),
        minimized=True,
    ),
)
def stamp_hcz_effects():
    with if_(eq(var('campaign act index'), num(4))):
        set_rotation_style('left-right')
        point_in_direction(90)
        set_('hcz stamp i', num('1'))
        with repeat(length('media draw pose')):
            set_('hcz stamp pose 2', item('media draw pose', var('hcz stamp i')))
            with if_(and_(lt(var('hcz stamp pose 2'), -163), gt(var('hcz stamp pose 2'), -190))):
                switch_costume(menu('hydro-fence'))
                go_to(item('media draw x', var('hcz stamp i')), item('media draw y', var('hcz stamp i')))
                switch_costume(0 - var('hcz stamp pose 2'))
                stamp()
            change('hcz stamp i', 1)


@actor.define(
    'stamp Carnival Night barriers',
    at=(2960, 2200),
    note=Note(
        'Stamp Carnival Night walls, cork floors, lights, and fragments tagged in media draw pose (-20001 - sheet) '
        'from base 218 using hydro-fence.',
        at=(3520, 2200),
        size=(360, 110),
        minimized=True,
    ),
)
def stamp_carnival_night_barriers():
    with if_(eq(var('campaign zone'), num(4))):
        set_rotation_style('left-right')
        point_in_direction(90)
        set_('CNZ barrier stamp i', num('1'))
        with repeat(length('media draw pose')):
            set_('CNZ barrier stamp pose', item('media draw pose', var('CNZ barrier stamp i')))
            with if_(and_(lt(var('CNZ barrier stamp pose'), -20000), gt(var('CNZ barrier stamp pose'), -20020))):
                switch_costume(menu('hydro-fence'))
                go_to(
                    item('media draw x', var('CNZ barrier stamp i')),
                    item('media draw y', var('CNZ barrier stamp i')),
                )
                note(
                    'The first sheet has bright and dark copies for the Act 2 flash and blackout. Wet art never '
                    'flashes.',
                    at=(4800, 2764),
                    size=(340, 100),
                    minimized=True,
                )
                switch_costume(
                    add(
                        -19783 - var('CNZ barrier stamp pose'),
                        mul(
                            and_(
                                not_(eq(var('cnz_light_fx'), num(0))),
                                eq(var('CNZ barrier stamp pose'), num(-20001)),
                            ),
                            14 + lt(var('cnz_light_fx'), 0),
                        ),
                    ),
                )
                stamp()
            change('CNZ barrier stamp i', 1)
