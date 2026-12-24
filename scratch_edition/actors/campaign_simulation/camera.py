# scratch_edition/actors/campaign_simulation/camera.py
# campaign simulation custom blocks: camera limits and scrolling

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, and_, arg, call, change, else_, eq, gt, if_, item, lt, not_, num, or_, replace, set_, text, var,
)

# where the camera sits while it is locked on the arena
ARENA_VIEW_X, ARENA_VIEW_Y = actor_data.baked_list('campaign_simulation.camera', 'locked arena view')


@actor.define('camera limits', at=(16261, 158627))
def camera_limits():
    set_('cached 1', item('scene registers', 47))
    set_('cached 2', item('scene registers', 54))
    set_('cached 6', item('scene registers', 46))
    with if_(lt(var('camera_x'), var('cached 2'))):
        with if_(and_(eq(var('cached 6'), 1), lt(var('cached 1') + 2, var('cached 2')))):
            with if_(lt(var('camera_x'), var('cached 1') + 2)):
                set_('camera_x', var('cached 1') + 2)
        with else_():
            set_('camera_x', var('cached 2'))
    set_('cached 3', item('scene registers', 55))
    with if_(gt(var('camera_x'), var('cached 3'))):
        with if_(and_(eq(var('cached 6'), 1), gt(var('cached 1') - 2, var('cached 3')))):
            with if_(gt(var('camera_x'), var('cached 1') - 2)):
                set_('camera_x', var('cached 1') - 2)
        with else_():
            set_('camera_x', var('cached 3'))
    set_('cached 1', item('scene registers', 48))
    set_('cached 4', item('scene registers', 57))
    with if_(gt(var('camera_y'), var('cached 4'))):
        with if_(and_(eq(var('cached 6'), 1), gt(var('cached 1') - 2, var('cached 4')))):
            with if_(gt(var('camera_y'), var('cached 1') - 2)):
                set_('camera_y', var('cached 1') - 2)
        with else_():
            set_('camera_y', var('cached 4'))
    set_('cached 5', item('scene registers', 56))
    with if_(lt(var('camera_y'), var('cached 5'))):
        with if_(and_(eq(var('cached 6'), 1), lt(var('cached 1') + 2, var('cached 5')))):
            with if_(lt(var('camera_y'), var('cached 1') + 2)):
                set_('camera_y', var('cached 1') + 2)
        with else_():
            set_('camera_y', var('cached 5'))
    with if_(lt(var('camera_native_x'), var('cached 2'))):
        set_('camera_native_x', var('cached 2'))
    with if_(gt(var('camera_native_x'), var('cached 3'))):
        set_('camera_native_x', var('cached 3'))
    with if_(eq(var('archive act'), num(1))):
        with if_(gt(var('camera_x'), 12176)):
            set_('camera_x', num(12176))
        with if_(gt(var('camera_native_x'), 12176)):
            set_('camera_native_x', num(12176))
    with if_(gt(item('scene registers', 45), var('cached 4'))):
        replace('scene registers', 45, var('cached 4'))
    with if_(lt(item('scene registers', 45), var('cached 5'))):
        replace('scene registers', 45, var('cached 5'))
    with if_(eq(item('scene registers', 51), 1)):
        set_('camera_x', ARENA_VIEW_X)
        set_('camera_y', ARENA_VIEW_Y)
        replace('scene registers', 40, 0)
        set_('camera_native_x', ARENA_VIEW_X)
        replace('scene registers', 45, ARENA_VIEW_Y)


@actor.define('camera reset', at=(18523, 158627))
def camera_reset():
    with if_(eq(var('campaign zone'), num(1))):
        call('reset Island state')
    replace('scene registers', 46, 0)
    replace('scene registers', 40, 0)
    replace('scene registers', 42, 0)
    set_('camera_x', var('player_x'))
    set_('camera_y', var('player_y') + 55)
    set_('camera_native_x', var('player_x'))
    replace('scene registers', 45, var('player_y') - 16)
    call('reset Island ship chase')
    call('camera limits')
    call('when %s = %s run code at %s', var('campaign zone'), text(5), text(96846))
    set_('s3k_camera_follow_y', var('camera_y'))
    set_('s3k_look_state', 0)
    set_('s3k_look_ticks', 0)
    set_('s3k_look_offset', 0)
    set_('s3k_intro_palette', 0)
    replace('scene registers', 60, 0)
    with if_(eq(var('campaign zone'), num(1))):
        call('run 2 stored routines %s %s', text(1228), text(1228))
    replace('scene registers', 44, var('camera_x') - var('player_x'))


@actor.define('camera tick', at=(20019, 158627))
def camera_tick():  # noqa: PLR0915
    call('run code at %s', 88219)
    with if_(
        and_(
            eq(var('campaign act index'), num(11)),
            or_(
                eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                gt(item('scene registers', 834), 0),
            ),
        ),
    ):
        call('run code at %s', 58664)
    with else_():
        call('run code at %s', 88219)
        with if_(
            and_(
                eq(var('campaign act index'), num(10)),
                or_(
                    eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                    gt(item('scene registers', 765), 0),
                ),
            ),
        ):
            call('run code at %s', 55377)
        with else_():
            call('run code at %s', 88219)
            with if_(
                and_(
                    eq(var('campaign act index'), num(8)),
                    or_(
                        eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                        gt(item('scene registers', 737), 0),
                    ),
                ),
            ):
                call('run code at %s', 51873)
            with else_():
                call('run code at %s', 88219)
                with if_(
                    and_(
                        eq(var('campaign act index'), num(7)),
                        or_(
                            eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                            gt(item('scene registers', 653), 0),
                        ),
                    ),
                ):
                    call('run code at %s', 48908)
                with else_():
                    call('run code at %s', 88219)
                    with if_(
                        and_(
                            eq(var('campaign act index'), num(6)),
                            or_(
                                eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                                gt(item('scene registers', 598), 0),
                            ),
                        ),
                    ):
                        call('run code at %s', 45535)
                    with else_():
                        call('run code at %s', 88219)
                        with if_(
                            and_(
                                eq(var('campaign act index'), num(5)),
                                or_(
                                    eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                                    gt(item('scene registers', 540), 0),
                                ),
                            ),
                        ):
                            call('run code at %s', 41850)
                        with else_():
                            call('run code at %s', 88219)
                            with if_(
                                and_(
                                    eq(var('campaign act index'), num(3)),
                                    or_(
                                        eq(var('result read Angel Island first encounter pre physics or'), 'true'),
                                        gt(item('scene registers', 538), 0),
                                    ),
                                ),
                            ):
                                call('run code at %s', 40443)
                            with else_():
                                replace('scene registers', 46, 1)
                                replace('scene registers', 47, var('camera_x'))
                                replace('scene registers', 48, var('camera_y'))
                                with if_(lt(var('camera_native_x'), var('player_x'))):
                                    set_('camera_native_x', var('player_x'))
                                with if_(gt(var('camera_native_x'), var('player_x') + 16)):
                                    set_('camera_native_x', var('player_x') + 16)
                                with if_(eq(var('grounded'), 1)):
                                    replace('scene registers', 45, var('player_y') - 16)
                                with else_():
                                    with if_(lt(item('scene registers', 45), var('player_y') - 48)):
                                        replace('scene registers', 45, var('player_y') - 48)
                                    with if_(gt(item('scene registers', 45), var('player_y') + 16)):
                                        replace('scene registers', 45, var('player_y') + 16)
                                replace('scene registers', 41, var('vx') * 16)
                                with if_(lt(item('scene registers', 41), text(-112))):
                                    replace('scene registers', 41, -112)
                                with if_(gt(item('scene registers', 41), text(112))):
                                    replace('scene registers', 41, 112)
                                set_(
                                    'camera_step',
                                    (item('scene registers', 41) - item('scene registers', 40)) * 0.1,
                                )
                                call('camera tick / camera_step %s %s', text(-2), text(2))
                                set_('read subtract in camera tick', 0 - var('vx'))
                                with if_(gt(var('vx'), text(0))):
                                    with if_(lt(var('camera_step'), var('read subtract in camera tick'))):
                                        set_('camera_step', var('read subtract in camera tick'))
                                with if_(lt(var('vx'), text(0))):
                                    with if_(gt(var('camera_step'), var('read subtract in camera tick'))):
                                        set_('camera_step', var('read subtract in camera tick'))
                                with if_(lt(abs_(var('vx')), text(0.1))):
                                    set_('camera_step', 0)
                                replace('scene registers', 40, item('scene registers', 40) + var('camera_step'))
                                with if_(lt(item('scene registers', 40), text(-112))):
                                    replace('scene registers', 40, -112)
                                with if_(gt(item('scene registers', 40), text(112))):
                                    replace('scene registers', 40, 112)
                                set_('camera_step', item('scene registers', 40) - item('scene registers', 44))
                                with if_(lt(abs_(var('camera_step')), text(160))):
                                    call('camera tick / camera_step %s %s', text(-8), text(8))
                                set_('camera_x', var('player_x') + item('scene registers', 44) + var('camera_step'))
                                set_('camera_step', 0)
                                with if_(and_(not_(eq(var('grounded'), 1)), lt(var('vy'), text(0)))):
                                    set_('camera_step', var('vy') * 6)
                                    with if_(lt(var('camera_step'), text(-64))):
                                        set_('camera_step', -64)
                                change('camera_step', 0 - item('scene registers', 42))
                                set_('cached 1', abs_(var('player_y') + 55 - var('s3k_camera_follow_y')))
                                with if_(lt(var('cached 1'), text(160))):
                                    call('camera tick / camera_step %s %s', text(-2), text(2))
                                replace('scene registers', 42, item('scene registers', 42) + var('camera_step'))
                                set_('cached 3', var('player_y') + 55 + item('scene registers', 42))
                                replace('scene registers', 43, var('cached 3'))
                                set_('camera_step', 0)
                                set_('cached 2', var('cached 3') - var('s3k_camera_follow_y'))
                                with if_(gt(var('cached 2'), text(24))):
                                    set_('camera_step', var('cached 3') - 24 - var('s3k_camera_follow_y'))
                                with if_(lt(var('cached 2'), text(-24))):
                                    set_('camera_step', var('cached 3') + 24 - var('s3k_camera_follow_y'))
                                with if_(lt(var('cached 1'), text(160))):
                                    with if_(
                                        or_(
                                            or_(
                                                not_(
                                                    and_(
                                                        eq(var('grounded'), 1),
                                                        lt(abs_(var('ground_speed')), text(8)),
                                                    ),
                                                ),
                                                eq(var('obj_controlled'), 1),
                                            ),
                                            eq(var('obj_boss_controlled'), 1),
                                        ),
                                    ):
                                        call('camera tick / camera_step %s %s', text(-24), text(24))
                                    with else_():
                                        call('camera tick / camera_step %s %s', text(-6), text(6))
                                change('s3k_camera_follow_y', var('camera_step'))
                                set_('camera_y', var('s3k_camera_follow_y'))
                                call('camera limits')
                                set_('s3k_camera_follow_y', var('camera_y'))
                                set_('camera_y', var('s3k_camera_follow_y') + var('s3k_look_offset'))
                                call('camera limits')
                                replace('scene registers', 46, 0)
                                replace('scene registers', 44, var('camera_x') - var('player_x'))
                                call('run code at %s', 130050)


@actor.define('camera tick / camera_step %s %s', 'value', 'value 2', at=(11528, 221295))
def camera_tick_camera_step():
    with if_(lt(var('camera_step'), arg('value'))):
        set_('camera_step', arg('value'))
    with if_(gt(var('camera_step'), arg('value 2'))):
        set_('camera_step', arg('value 2'))
