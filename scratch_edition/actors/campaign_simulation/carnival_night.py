# scratch_edition/actors/campaign_simulation/carnival_night.py
# campaign simulation custom blocks: carnival night systems

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    and_, append, call, change, clear, else_, eq, floor, gt, if_, item, not_, Note, note, num, or_, repeat, replace,
    set_, text, var,
)


@actor.define('pose Carnival Night riders', at=(13800, 199339))
def pose_carnival_night_riders():
    with if_(eq(var('campaign zone'), num(4))):
        with if_(gt(item('scene registers', 260), 0)):
            with if_(
                or_(
                    or_(
                        eq(var('grounded'), num(1)),
                        or_(eq(var('hurt_active'), num(1)), eq(var('homing_active'), num(1))),
                    ),
                    or_(
                        eq(var('stomp_active'), num(1)),
                        or_(gt(var('air_boost_ticks'), 0), gt(var('air_dash_ticks'), 0)),
                    ),
                ),
            ):
                replace('scene registers', 260, num(0))
            with else_():
                call(
                    's3k player pose update / obj_player_pose %s %s %s %s %s',
                    text('fan'),
                    item('scene registers', 260),
                    var('facing'),
                    var('player_x'),
                    var('player_y'),
                )
        with if_(gt(var('traversal cnz cylinder'), 0)):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('twirl'),
                var('traversal cnz cylinder'),
                '1',
                var('player_x'),
                var('player_y'),
            )
            set_('obj_previous_pose', 'twirl')
            set_('obj_previous_pose_object', var('traversal cnz cylinder'))
            set_(
                'obj_player_pose_ticks',
                floor(floor((item('simulation registers', 67) + 11) % 256 / 22) * 10 / 12) * 6 - 1,
            )
        set_('cached 1', 2 * item('simulation registers', 170) % 256)
        set_('cached 2', item('simulation registers', 65))
        with if_(and_(gt(var('cached 2'), 0), not_(eq(var('cached 1'), num(0))))):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('twirl'),
                var('cached 2'),
                var('facing'),
                var('player_x'),
                var('player_y'),
            )
            set_('obj_previous_pose', 'twirl')
            set_('obj_previous_pose_object', var('cached 2'))
            set_('obj_player_pose_ticks', floor(var('cached 1') * 10 / 256) * 6 - 1)
        set_('cached 1', item('simulation registers', 64))
        note('The cage angle picks one of twelve turning poses.', at=(14900, 200663), size=(320, 120), minimized=True)
        with if_(gt(var('cached 1'), 0)):
            call(
                's3k player pose update / obj_player_pose %s %s %s %s %s',
                text('wireCage'),
                var('cached 1'),
                '1',
                var('player_x'),
                var('player_y'),
            )
            set_('obj_previous_pose', 'wireCage')
            set_('obj_previous_pose_object', var('cached 1'))
            set_('obj_player_pose_ticks', item('simulation registers', 1046))


@actor.define(
    'step Carnival Night doors and platforms',
    at=(61700, 2644),
    note=Note(
        'CNZ Acts 1 & 2 doors, horizontal tube-cap doors, trapdoor animation, and rising platforms: runs after CNZ '
        'motion (13467) and before prepare source platform rows (27038), preserving cylinder/boss state, carrying '
        'standers by dx/dy, settling on floor via s3k tile point, and resetting to home on far horizontal re-entry.',
        at=(62260, 2644),
        size=(360, 104),
    ),
)
def step_carnival_night_doors_and_platforms():
    call('when %s = %s run code at %s', var('campaign zone'), text(4), text(115230))


@actor.define(
    'check Carnival Night trapdoors',
    at=(61700, 3268),
    note=Note(
        'CNZ Act 1 trapdoor underside trigger (sub_31CFA): runs post-physics when Sonic is alive and unheld, '
        'starting the flap animation and broadcasting sfx_trap_door.',
        at=(62260, 3268),
        size=(360, 104),
    ),
)
def check_carnival_night_trapdoors():
    call('when %s = %s run code at %s', var('campaign act index'), text(7), text(115351))


@actor.define(
    'draw Carnival Night doors and platforms',
    at=(61700, 3892),
    note=Note(
        'Queues visible CNZ doors, horizontal doors, trapdoors, and rising platforms into Island source poses low '
        'behind (after 74023 clear), selecting Act 2 wet art below s3k_water_visual_y.',
        at=(62260, 3892),
        size=(360, 104),
    ),
)
def draw_carnival_night_doors_and_platforms():
    with if_(eq(var('campaign zone'), num(4))):
        call('run code at %s', text(115367))
        note(
            'Draw the cannons and their lamps. The one holding Sonic goes in front of him. Act 2 picks wet, flash '
            'or blackout art.',
            at=(62260, 4088),
            size=(340, 100),
            minimized=True,
        )
        call('run code at %s', text(144990))
        note('Draw the cannon smoke with the explosion art.', at=(62260, 4212), size=(320, 120), minimized=True)
        call('run code at %s', 152194)


@actor.define(
    'prepare CNZ2 story draw',
    at=(61700, 4788),
    note=Note(
        actor_data.baked_text('campaign_simulation.carnival_night', 'prepare CNZ2 story draw note'),
        at=(62260, 4788),
        size=(300, 84),
        minimized=True,
    ),
)
def prepare_cnz2_story_draw():
    clear('cnz_story_draw')
    with if_(eq(var('campaign act index'), num(8))):
        call('run code at %s', 117295)
        set_('CNZ2 draw i', num('1'))
        with repeat(7):
            set_('CNZ2 draw row', item('CNZ2 story draw rows', var('CNZ2 draw i')))
            set_('CNZ2 draw costume', item('obj_contact_face', var('CNZ2 draw row')))
            with if_(gt(var('CNZ2 draw costume'), 0)):
                append('cnz_story_draw', var('CNZ2 draw costume'))
                append('cnz_story_draw', item('obj_x', var('CNZ2 draw row')) - var('camera_x'))
                append('cnz_story_draw', item('obj_y', var('CNZ2 draw row')) - var('camera_y'))
                append('cnz_story_draw', item('obj_contact_tick', var('CNZ2 draw row')))
            change('CNZ2 draw i', 1)
