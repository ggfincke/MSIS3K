# scratch_edition/actors/campaign_simulation/hydrocity.py
# campaign simulation custom blocks: hydrocity systems

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, and_, arg, broadcast, call, change, elif_, else_, eq, gt, if_, item, lt, not_, Note, num, or_, repeat,
    replace, set_, text, var,
)


@actor.define('route start Hydrocity wall', at=(64, 199339))
def route_start_hydrocity_wall():
    call('run act %s at %s', 4, 12680)


@actor.define('route restore Hydrocity camera', at=(4609, 199339))
def route_restore_hydrocity_camera():
    with if_(not_(eq(item('simulation registers', 165), num(0)))):
        change('camera_y', item('simulation registers', 165))
        replace('simulation registers', 165, num(0))


@actor.define('route check Hydrocity breakable wall', at=(6095, 199339))
def route_check_hydrocity_breakable_wall():
    call('read route resolve breakable surfaces or')
    with if_(
        and_(
            and_(
                eq(item('obj_kind', var('obj_platform_row')), 'breakable-wall'),
                and_(
                    gt(item('obj_active', var('obj_platform_row')), 0),
                    not_(eq(item('obj_frame', var('obj_platform_row')), num(2))),
                ),
            ),
            and_(
                eq(var('result read route resolve breakable surfaces or'), 'true'),
                and_(
                    lt(
                        abs_(var('player_x') - item('obj_x', var('obj_platform_row'))),
                        item('obj_width', var('obj_platform_row')) + var('collision_radius') + 1,
                    ),
                    lt(
                        abs_(var('player_y') - item('obj_y', var('obj_platform_row'))),
                        item('obj_top', var('obj_platform_row')) + var('collision_radius') + 1,
                    ),
                ),
            ),
        ),
    ):
        set_('obj_i', var('obj_platform_row'))
        call('hcz wall break')


@actor.define('hcz wall break', at=(12522, 199339))
def hcz_wall_break():
    replace('obj_active', var('obj_i'), num(0))
    broadcast('sfx_collapse')
    call('run code at %s', 104111)


@actor.define('hcz boss2 motion / obj_x 2 %s', 'value', at=(4605, 221295))
def hcz_boss2_motion_obj_x_2():
    replace('obj_x', arg('value'), item('obj_x', arg('value')) + item('obj_vx', arg('value')))
    replace('obj_y', arg('value'), item('obj_y', arg('value')) + item('obj_vy', arg('value')))


@actor.define('hcz boss2 motion / vx', at=(27723, 221295))
def hcz_boss2_motion_vx():
    set_('vx', 0)
    set_('vy', 0)
    set_('ground_speed', 0)


@actor.define('hcz boss2 motion / obj_vx %s %s %s', 'value', 'value 2', 'value 3', at=(16319, 222636))
def hcz_boss2_motion_obj_vx():
    replace('obj_vx', arg('value'), arg('value 2'))
    replace('obj_vy', arg('value'), arg('value 3'))


@actor.define(
    'step Hydrocity bridges',
    at=(56700, 7340),
    note=Note(
        actor_data.baked_text('campaign_simulation.hydrocity', 'step Hydrocity bridges note'),
        at=(57260, 7340),
        size=(320, 108),
    ),
)
def step_hydrocity_bridges():
    call('when %s = %s run code at %s', var('campaign act index'), text(3), text(100745))


@actor.define(
    'draw Hydrocity bridges',
    at=(56700, 7964),
    note=Note(
        'Queues intact Hydrocity 1 bridges and closed-form falling fragments into Object and story stamps with '
        'live wet/dry waterline selection, before Blastoids so enemies draw on top.',
        at=(57260, 7964),
        size=(320, 108),
    ),
)
def draw_hydrocity_bridges():
    call('when %s = %s run code at %s', var('campaign act index'), text(3), text(100781))


@actor.define(
    'reset Hydrocity bridges',
    at=(56700, 8588),
    note=Note(
        'Restores all 7 Hydrocity 1 collapsing bridges and the 4 trigger-linked Blastoids on act entry and death '
        'respawn, clearing active fragment motion.',
        at=(57260, 8588),
        size=(320, 108),
    ),
)
def reset_hydrocity_bridges():
    call('when %s = %s run code at %s', var('campaign act index'), text(3), text(100803))


@actor.define(
    'step Hydrocity Knuckles cutscene',
    at=(59200, 80),
    note=Note(
        'HCZ2 CutsceneKnux_HCZ2 after wall chase, before camera tick: runs VM states 8..0, probes floor via s3k '
        'tile point, presses row 667 to drop row 655 into the duct, and eases camera bounds back.',
        at=(59760, 80),
        size=(320, 84),
    ),
)
def step_hydrocity_knuckles_cutscene():
    with if_(and_(eq(var('campaign act index'), num(4)), eq(var('s3k_dead'), num(0)))):
        call('run code at %s', text(103118))
        with if_(eq(item('scene registers', 89), num(1))):
            call('s3k tile point')
            call('run code at %s', text(103225))
            with if_(eq(item('scene registers', 89), num(2))):
                with repeat(16):
                    call('s3k tile point')
                    call('run code at %s', text(103258))
                call('run code at %s', text(103275))
        call('run code at %s', text(103288))
        set_('hcz tension phase', item('scene registers', 89))


@actor.define(
    'respawn Hydrocity tension bridges',
    at=(59200, 1996),
    note=Note(
        'HCZ2 death respawn: re-normalizes 56 tension-log parents, restores camera/music if mid-cutscene, restarts '
        'Knuckles before the switch or keeps row 655 dropped after it.',
        at=(59760, 1996),
        size=(320, 84),
    ),
)
def respawn_hydrocity_tension_bridges():
    with if_(eq(var('campaign act index'), num(4))):
        set_('obj_ax', var('hcz tension phase'))
        call('run code at %s', text(103949))
        with if_(eq(item('scene registers', 89), num(1))):
            call('camera reset')
        with if_(gt(var('hcz tension phase'), 1)):
            set_('hcz tension phase', num(3))
        with else_():
            set_('hcz tension phase', num(0))
    with elif_(or_(eq(var('hcz tension phase'), num(1)), eq(var('hcz tension phase'), num(2)))):
        set_('s3k_music_override', '')
        set_('hcz tension phase', num(0))
