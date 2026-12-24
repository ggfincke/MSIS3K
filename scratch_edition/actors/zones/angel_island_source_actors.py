# scratch_edition/actors/zones/angel_island_source_actors.py
# the angel island source actors sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    abs_, and_, arg, call, change, direction, elif_, else_, eq, go_to, gt, hide, if_, item, length, lt, menu, not_,
    Note, note, num, point_in_direction, repeat, set_, show, stamp, switch_costume, text, var,
)

actor = Sprite('Angel Island source actors', layer=1, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    'island stamp cursor': 0,
    'island actor sheet': 0,
    'island actor flip': 1,
    'island actor facing': 1,
    'island actor draw x': 0,
    'island actor draw y': 0,
    'island actor mode': 0,
}
actor.lists = actor_data.lists('zones.angel_island_source_actors')
actor.costumes = actor_data.costumes('zones.angel_island_source_actors')


# emit one four-column Island pose layer stamp loop
def _stamp_island_layer(pose_list):
    with if_(gt(length(pose_list), 0)):
        show()
        set_('island stamp cursor', num('1'))
        with repeat(length(pose_list) / 4):
            call(
                'stamp Island actor %s at x %s y %s dir %s',
                item(pose_list, var('island stamp cursor')),
                item(pose_list, var('island stamp cursor') + 1),
                item(pose_list, var('island stamp cursor') + 2),
                item(pose_list, var('island stamp cursor') + 3),
            )
            change('island stamp cursor', 4)
        hide()


@actor.define('stamp Island low back', at=(0, 260))
def stamp_island_low_back():
    _stamp_island_layer('Island source poses low behind')


@actor.when_received('stamp Island low back', at=(0, 270))
def on_stamp_island_low_back():
    call('stamp Island rocks')
    call('stamp Island low back')


@actor.define('stamp Island low front', at=(0, 540))
def stamp_island_low_front():
    _stamp_island_layer('Island source poses low front')


@actor.when_received('stamp Island low front', at=(0, 550))
def on_stamp_island_low_front():
    call('stamp Island low front')


@actor.define('stamp Island high back', at=(0, 820))
def stamp_island_high_back():
    _stamp_island_layer('Island source poses high behind')


@actor.when_received('stamp Island high back', at=(0, 830))
def on_stamp_island_high_back():
    call('stamp Island high back')


@actor.define('stamp Island high front', at=(0, 1100))
def stamp_island_high_front():
    _stamp_island_layer('Island source poses high front')


@actor.when_received('stamp Island high front', at=(0, 1110))
def on_stamp_island_high_front():
    call('stamp Island high front')


@actor.define(
    'stamp Island actor %s at x %s y %s dir %s',
    'id',
    'x',
    'y',
    'dir',
    at=(680, 260),
    note=Note(
        'Sheets 1 to 119 shift vertically, then through 157 horizontally. Negative sheet numbers mirror the art. '
        'Keep separate costumes for poses that shift on the pen layer.',
        at=(1160, 260),
        size=(380, 130),
    ),
)
def stamp_island_actor_at_x_y_dir():
    set_('island actor sheet', item('island actor sheet map', arg('id')) + 0)
    note(
        'Doors and rising platforms have bright and dark sheets for the Act 2 lights.',
        at=(1520, 416),
        size=(340, 100),
        minimized=True,
    )
    with if_(not_(eq(var('cnz_light_fx'), num(0)))):
        with if_(and_(gt(arg('id'), 1192), lt(arg('id'), 1202))):
            change('island actor sheet', 4 + 3 * lt(var('cnz_light_fx'), 0))
    with if_(not_(eq(var('island actor sheet'), 0))):
        with if_(lt(var('island actor sheet'), text(0))):
            set_('island actor sheet', 0 - var('island actor sheet'))
            set_('island actor flip', -1)
        with else_():
            set_('island actor flip', '1')
        set_('island actor draw x', arg('x'))
        set_('island actor draw y', arg('y'))
        set_('island actor mode', 0)
        with if_(gt(var('island actor sheet'), text(157))):
            with if_(and_(lt(abs_(arg('x')), text(290)), lt(abs_(arg('y')), text(246)))):
                set_('island actor mode', '1')
                set_('island actor draw y', arg('y') + item('island actor offset map', arg('id')))
        with elif_(gt(var('island actor sheet'), text(119))):
            with if_(
                and_(
                    lt(abs_(arg('x')), item('island actor cull map', var('island actor sheet'))),
                    lt(abs_(arg('y')), text(246)),
                ),
            ):
                set_('island actor mode', 2)
        with elif_(
            and_(
                lt(abs_(arg('x')), text(290)),
                lt(abs_(arg('y')), item('island actor cull map', var('island actor sheet'))),
            ),
        ):
            set_('island actor draw y', arg('y') + item('island actor offset map', arg('id')))
            set_('island actor mode', '1')
        with if_(gt(var('island actor mode'), text(0))):
            point_in_direction(arg('dir'))
            set_('island actor facing', (1 - 2 * lt(direction(), text(0))) * var('island actor flip'))
            with if_(lt(var('island actor flip'), text(0))):
                point_in_direction(90 * var('island actor facing'))
            with if_(eq(var('island actor mode'), 2)):
                set_(
                    'island actor draw x',
                    arg('x') - var('island actor facing') * item('island actor offset map', arg('id')),
                )
            switch_costume(menu('iP'))
            go_to(var('island actor draw x'), var('island actor draw y'))
            switch_costume(var('island actor sheet'))
            stamp()


@actor.define(
    'stamp Island rocks',
    at=(2980, 80),
    note=Note(
        'Stamp intact rocks from rock stamps on low back using fence iP and left-right flip.',
        at=(3520, 80),
        size=(380, 120),
        minimized=True,
    ),
)
def stamp_island_rocks():
    set_('island stamp cursor', num('1'))
    with repeat(length('rock stamps') / 4):
        point_in_direction(item('rock stamps', var('island stamp cursor') + 3))
        switch_costume(menu('iP'))
        go_to(
            item('rock stamps', var('island stamp cursor') + 1),
            item('rock stamps', var('island stamp cursor') + 2),
        )
        switch_costume(item('rock stamps', var('island stamp cursor')))
        stamp()
        change('island stamp cursor', 4)
