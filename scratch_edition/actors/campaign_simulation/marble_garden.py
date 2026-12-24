# scratch_edition/actors/campaign_simulation/marble_garden.py
# campaign simulation custom blocks: marble garden systems

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, arg, call, change, div, eq, floor, gt, if_, item, lt, not_, Note, num, replace, set_, sub,
    text, var,
)


@actor.define('use Marble Garden wheel slope', at=(26411, 169085))
def use_marble_garden_wheel_slope():
    with if_(eq(item('obj_kind', var('obj_face_row')), 'dash-trigger')):
        set_(
            'obj_face_index',
            add(
                floor(
                    div(
                        sub(
                            var('obj_face_half_x') + var('obj_face_dx') * item('obj_flip', var('obj_face_row')),
                            lt(item('obj_flip', var('obj_face_row')), text(0)),
                        ),
                        2,
                    ),
                ),
                1,
            ),
        )
        with if_(lt(var('obj_face_index'), text(1))):
            set_('obj_face_index', 1)
        with if_(gt(var('obj_face_index'), text(28))):
            set_('obj_face_index', 28)
        set_('obj_face_top_x', var('obj_face_half_x'))
        set_(
            'obj_face_top',
            add(
                var('player_y') - var('obj_face_dy'),
                item('obj_face_slope_dash-trigger', var('obj_face_index')) + var('collision_radius'),
            ),
        )
        set_(
            'obj_face_bottom',
            var('obj_face_top') - 2 * (item('obj_top', var('obj_face_row')) + var('collision_radius')),
        )


@actor.define('ride Marble Garden wheel slope', at=(64, 177649))
def ride_marble_garden_wheel_slope():
    with if_(
        and_(
            and_(
                eq(item('obj_kind', var('obj_face_row')), 'dash-trigger'),
                eq(var('obj_standing'), var('obj_face_row')),
            ),
            and_(eq(var('s3k_step_was_grounded'), 1), lt(abs_(var('obj_face_dx')), var('obj_face_half_x'))),
        ),
    ):
        set_('obj_face_result', 1)


@actor.define('Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s', 'value', 'value 2', at=(17724, 222636))
def drill_mobile_mgz_boss2_player_tick_s3k_probe_x():
    replace('scene registers', 23, arg('value'))
    replace('scene registers', 24, arg('value 2'))
    call('s3k tile point')


@actor.define(
    'enter Marble Garden mud and tunnelbots',
    at=(59200, 3776),
    note=Note(
        actor_data.baked_text('campaign_simulation.marble_garden', 'enter Marble Garden mud and tunnelbots note'),
        at=(59760, 3776),
        size=(320, 84),
    ),
)
def enter_marble_garden_mud_and_tunnelbots():
    set_('mud_last_act', var('campaign act index'))
    set_('mud_last_respawn', item('scene registers', 12))
    set_('mud_tb_done', num(0))
    call('when %s = %s run code at %s', var('campaign act index'), text(5), text(106014))


@actor.define(
    'step Marble Garden mud and tunnelbots',
    at=(59200, 4672),
    note=Note(
        'Pre-physics after MGZ gates & miniboss: sinks/recovers all 13 mud pits (1 down, 2 up, kill at 48, '
        'adjacent sync, top drop) and steps Act 1 Tunnelbots (bob, spin-up, ceiling drill, 192-tick shake + rocks, '
        'trigger 9 + pillars).',
        at=(59760, 4672),
        size=(320, 84),
    ),
)
def step_marble_garden_mud_and_tunnelbots():
    with if_(eq(var('campaign zone'), num(3))):
        with if_(not_(eq(var('mud_last_act'), var('campaign act index')))):
            call('enter Marble Garden mud and tunnelbots')
        with if_(not_(eq(var('mud_last_respawn'), item('scene registers', 12)))):
            set_('mud_last_respawn', item('scene registers', 12))
            replace('scene registers', 89, var('mud_tb_done'))
            call('run code at %s', text(106365))
        call('run code at %s', text(106345))
        with if_(gt(item('scene registers', 89), 0)):
            change('mud_tb_done', item('scene registers', 89))


@actor.define(
    'touch Marble Garden tunnelbots',
    at=(59200, 6588),
    note=Note(
        'Act 1 Tunnelbot contacts after miniboss contacts: unkillable 32-tick rebound on attack, body & drill '
        'damage.',
        at=(59760, 6588),
        size=(320, 84),
    ),
)
def touch_marble_garden_tunnelbots():
    with if_(and_(eq(var('campaign act index'), num(5)), eq(var('s3k_dead'), num(0)))):
        call('run code at %s', text(106664))


@actor.define(
    'draw Marble Garden tunnelbots',
    at=(59200, 7484),
    note=Note(
        'After arena pose publish (59680): queues visible Tunnelbots (poses 187/189/191) into Original arena back '
        'poses; shaking rocks (active=2 in mgz-piece) are already published by 59379.',
        at=(59760, 7484),
        size=(320, 84),
    ),
)
def draw_marble_garden_tunnelbots():
    call('when %s = %s run code at %s', var('campaign act index'), text(5), text(106674))


@actor.define(
    'tick Marble Garden shake and drift',
    at=(59200, 8108),
    note=Note(
        'MGZ2 rising floor (VM 112296/112513/112627): steps triggers, carrying, rows 1076..1079 into '
        'obj_platforms, BG queue, and deduplicated mgz_shake_tick (45542).',
        at=(59760, 8108),
        size=(320, 84),
    ),
)
def tick_marble_garden_shake_and_drift():
    with if_(eq(var('campaign act index'), num(6))):
        call('when %s = %s run code at %s', item('scene registers', 554), var('MGZ rising anim sync'), text(112583))
        set_('MGZ rising anim sync', item('scene registers', 554))


@actor.define(
    'step Marble Garden bridge re-entry',
    at=(61700, 80),
    note=Note(
        'Before MGZ gates (12009): clears mgz-piece pool and restores bridge fields on respawn, and reloads '
        'collapsed bridges whose home_x left Load_Sprites window [-1024, +1152].',
        at=(62260, 80),
        size=(340, 84),
    ),
)
def step_marble_garden_bridge_re_entry():
    call('when %s = %s run code at %s', var('campaign zone'), text(3), text(114051))


@actor.define(
    'step Marble Garden pieces',
    at=(61700, 704),
    note=Note(
        'After physics tick and MGZ bosses: advances active mgz-piece rows once per tick with gravity and wrapped '
        'off-screen culling (+96 px margin).',
        at=(62260, 704),
        size=(340, 84),
    ),
)
def step_marble_garden_pieces():
    call('when %s = %s run code at %s', var('campaign zone'), text(3), text(114172))


@actor.define(
    'publish Marble Garden frame 2 walls',
    at=(61700, 1328),
    note=Note(
        'Queues active Marble Garden frame-2 breakable walls using shared wall pose 502 without mutating obj_frame '
        'or range-2 break rules.',
        at=(62260, 1328),
        size=(340, 84),
    ),
)
def publish_marble_garden_frame_2_walls():
    call('when %s = %s run code at %s', var('campaign zone'), text(3), text(114333))


@actor.define(
    'reset Marble Garden walls and bridges',
    at=(61700, 1952),
    note=Note(
        'On MGZ act entry: clears lingering mgz-piece slots and restores bridge visible/top/home fields.',
        at=(62260, 1952),
        size=(340, 84),
    ),
)
def reset_marble_garden_walls_and_bridges():
    call('when %s = %s run code at %s', var('campaign zone'), text(3), text(113923))
    call('run code at %s', 149605)
