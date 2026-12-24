# scratch_edition/actors/campaign_simulation/drowning.py
# campaign simulation custom blocks: the underwater air countdown

from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, broadcast, call, change, contains, elif_, else_, eq, floor, gt, if_, integer, item, lt, not_,
    or_, repeat, replace, set_, text, var, whole,
)


@actor.define('s3k air reset', at=(64, 158627))
def s3k_air_reset():
    with if_(not_(gt(var('s3k_air_left'), text(12)))):
        broadcast('music_air_restore')
    set_('s3k_air_left', 30)


@actor.define('s3k air animate', at=(1311, 158627))
def s3k_air_animate():
    set_('cached 1', item('s3k_air_anim', var('s3k_air_i')))
    with if_(not_(eq(var('cached 1'), item('s3k_air_prev', var('s3k_air_i'))))):
        replace('s3k_air_prev', var('s3k_air_i'), var('cached 1'))
        replace('s3k_air_index', var('s3k_air_i'), 0)
        replace('s3k_air_delay', var('s3k_air_i'), 0)
    replace('s3k_air_delay', var('s3k_air_i'), item('s3k_air_delay', var('s3k_air_i')) - 1)
    with if_(lt(item('s3k_air_delay', var('s3k_air_i')), text(0))):
        set_('s3k_air_at', item('s3k_air_anim_start', var('cached 1') + 1))
        replace('s3k_air_delay', var('s3k_air_i'), item('s3k_air_anim_bytes', var('s3k_air_at')))
        set_(
            's3k_air_code',
            item('s3k_air_anim_bytes', var('s3k_air_at') + 1 + item('s3k_air_index', var('s3k_air_i'))),
        )
        with if_(eq(var('s3k_air_code'), 252)):
            replace('s3k_air_routine', var('s3k_air_i'), item('s3k_air_routine', var('s3k_air_i')) + 2)
            replace('s3k_air_delay', var('s3k_air_i'), 0)
        with else_():
            replace('s3k_air_frame', var('s3k_air_i'), var('s3k_air_code'))
        replace('s3k_air_index', var('s3k_air_i'), item('s3k_air_index', var('s3k_air_i')) + 1)


@actor.define('s3k air show number', at=(3311, 158627))
def s3k_air_show_number():
    with if_(gt(item('s3k_air_count', var('s3k_air_i')), text(0))):
        replace('s3k_air_count', var('s3k_air_i'), item('s3k_air_count', var('s3k_air_i')) - 1)
        with if_(
            and_(
                eq(item('s3k_air_count', var('s3k_air_i')), 0),
                lt(item('s3k_air_anim', var('s3k_air_i')), text(7)),
            ),
        ):
            replace('s3k_air_count', var('s3k_air_i'), 15)
            replace('s3k_air_routine', var('s3k_air_i'), 12)
            replace('s3k_air_x', var('s3k_air_i'), item('s3k_air_x', var('s3k_air_i')) - var('camera_x'))
            replace('s3k_air_y', var('s3k_air_i'), item('s3k_air_y', var('s3k_air_i')) - var('camera_y'))


@actor.define('s3k air make item', at=(5323, 158627))
def s3k_air_make_item():
    call('s3k random number')
    set_('s3k_air_next', var('s3k_rng_word') % 16 + 8)
    set_('s3k_air_s', 0)
    set_('s3k_air_i', 1)
    with repeat(whole(16)):
        with if_(and_(eq(var('s3k_air_s'), 0), eq(item('s3k_air_routine', var('s3k_air_i')), 0))):
            set_('s3k_air_s', var('s3k_air_i'))
        change('s3k_air_i', 1)
    with if_(gt(var('s3k_air_s'), text(0))):
        set_('s3k_air_i', var('s3k_air_s'))
        change('s3k_air_live', 1)
        replace('s3k_air_routine', var('s3k_air_i'), 1)
        replace('s3k_air_x', var('s3k_air_i'), var('player_x') + 6)
        replace('s3k_air_y', var('s3k_air_i'), var('player_y'))
        replace('s3k_air_angle', var('s3k_air_i'), 0)
        replace('s3k_air_anim', var('s3k_air_i'), 6)
        replace('s3k_air_prev', var('s3k_air_i'), 0)
        replace('s3k_air_index', var('s3k_air_i'), 0)
        replace('s3k_air_delay', var('s3k_air_i'), 0)
        replace('s3k_air_frame', var('s3k_air_i'), 0)
        replace('s3k_air_count', var('s3k_air_i'), 0)
        with if_(lt(var('facing'), text(0))):
            replace('s3k_air_x', var('s3k_air_i'), var('player_x') - 6)
            replace('s3k_air_angle', var('s3k_air_i'), 64)
        with if_(gt(var('s3k_air_drown'), text(0))):
            set_('s3k_air_next', var('s3k_air_next') % 8)
            replace('s3k_air_y', var('s3k_air_i'), var('player_y') + 12)
            call('s3k random number')
            replace('s3k_air_angle', var('s3k_air_i'), var('s3k_rng_word') % 256)
            with if_(eq(var('stage_ticks') % 4, 0)):
                replace('s3k_air_anim', var('s3k_air_i'), 14)
        with elif_(and_(eq(var('s3k_air_due'), 1), lt(var('s3k_air_left'), text(12)))):
            call('s3k random number')
            with if_(
                and_(or_(eq(var('s3k_rng_word') % 4, 0), eq(var('s3k_air_extra'), 0)), eq(var('s3k_air_made'), 0)),
            ):
                set_('s3k_air_made', 1)
                replace('s3k_air_anim', var('s3k_air_i'), floor(var('s3k_air_left') / 2))
                replace('s3k_air_count', var('s3k_air_i'), 28)
        change('s3k_air_extra', -1)
        with if_(lt(var('s3k_air_extra'), text(0))):
            set_('s3k_air_make', 0)
            set_('s3k_air_due', 0)
            set_('s3k_air_made', 0)


@actor.define('s3k air between', at=(7354, 158627))
def s3k_air_between():
    with if_(or_(or_(eq(var('s3k_air_make'), 1), eq(var('s3k_air_due'), 1)), eq(var('s3k_air_made'), 1))):
        change('s3k_air_next', -1)
        with if_(lt(var('s3k_air_next'), text(0))):
            call('s3k air make item')


@actor.define('s3k air tick', at=(9188, 158627))
def s3k_air_tick():
    with if_(eq(var('s3k_dead'), 0)):
        with if_(not_(eq(var('in_water'), var('s3k_air_wet')))):
            set_('s3k_air_wet', var('in_water'))
            call('s3k air reset')
        with if_(and_(eq(var('obj_shield'), 7), not_(eq(var('s3k_air_shield'), 7)))):
            call('s3k air reset')
        set_('s3k_air_shield', var('obj_shield'))
    with if_(and_(eq(var('s3k_transition_state'), 3), not_(eq(var('s3k_air_card'), 3)))):
        set_('s3k_air_left', 30)
    set_('s3k_air_card', var('s3k_transition_state'))
    with if_(gt(var('s3k_air_drown'), text(0))):
        change('s3k_air_drown', -1)
        with if_(eq(var('s3k_air_drown'), 0)):
            set_('s3k_dead', 1)
        with else_():
            call('s3k air between')
    with elif_(and_(and_(eq(var('s3k_dead'), 0), not_(eq(var('obj_shield'), 7))), eq(var('in_water'), 1))):
        change('s3k_air_second', -1)
        with if_(lt(var('s3k_air_second'), text(0))):
            set_('s3k_air_second', 59)
            set_('s3k_air_make', 1)
            set_('s3k_air_due', 0)
            set_('s3k_air_made', 0)
            call('s3k random number')
            set_('s3k_air_extra', var('s3k_rng_word') % 2)
            set_('s3k_air_read', var('s3k_air_left'))
            with if_(contains('match s3k_air_read choices', var('s3k_air_read'))):
                broadcast('sfx_air_ding')
            with if_(not_(gt(var('s3k_air_read'), text(12)))):
                with if_(eq(var('s3k_air_read'), 12)):
                    broadcast('music_drowning')
                change('s3k_air_gap', -1)
                with if_(lt(var('s3k_air_gap'), text(0))):
                    set_('s3k_air_gap', 1)
                    set_('s3k_air_due', 1)
            change('s3k_air_left', -1)
            with if_(lt(var('s3k_air_left'), text(0))):
                set_('s3k_air_left', 30)
                set_('s3k_air_extra', 10)
                set_('s3k_air_make', 1)
                set_('s3k_air_due', 0)
                set_('s3k_air_made', 0)
                set_('s3k_air_drown', 120)
                set_('s3k_death_cause', 'drown')
                change('deaths', 1)
                call('s3k kill clear')
                set_('s3k_dead', -1)
                set_('vx', 0)
                set_('vy', 0)
                replace('scene registers', 103, 1)
                set_('player_pose', 'death')
            with else_():
                call('s3k air make item')
        with else_():
            call('s3k air between')


@actor.define('s3k air sink', at=(11039, 158627))
def s3k_air_sink():
    set_('player_pose', 'death')
    with if_(gt(var('water_splash_ticks'), text(0))):
        change('water_splash_ticks', -1)
    change('player_x', var('vx'))
    change('player_y', var('vy'))
    change('vy', -0.0625)
    call('physics record input')


@actor.define('s3k air bubbles', at=(12284, 158627))
def s3k_air_bubbles():
    with if_(gt(var('s3k_air_live'), text(0))):
        set_('s3k_air_i', 1)
        with repeat(whole(16)):
            set_('s3k_air_state', item('s3k_air_routine', var('s3k_air_i')))
            with if_(gt(var('s3k_air_state'), text(0))):
                with if_(contains('match s3k_air_state choices 2', var('s3k_air_state'))):
                    replace('s3k_air_routine', var('s3k_air_i'), 0)
                    change('s3k_air_live', -1)
                with if_(eq(var('s3k_air_state'), 1)):
                    replace('s3k_air_routine', var('s3k_air_i'), 2)
                    replace('s3k_air_base', var('s3k_air_i'), item('s3k_air_x', var('s3k_air_i')))
                with if_(contains('match floor choices', var('s3k_air_state'))):
                    call('s3k air animate')
                with if_(contains('match s3k_air_state choices', var('s3k_air_state'))):
                    with if_(lt(item('s3k_air_y', var('s3k_air_i')), item('water_surface', integer(1)))):
                        with if_(gt(item('scene registers', 127), text(0))):
                            replace('s3k_air_base', var('s3k_air_i'), item('s3k_air_base', var('s3k_air_i')) + 4)
                        replace(
                            's3k_air_x',
                            var('s3k_air_i'),
                            add(
                                item('s3k_air_base', var('s3k_air_i')),
                                item('s3k_air_wobble', item('s3k_air_angle', var('s3k_air_i')) % 128 + 1),
                            ),
                        )
                        replace(
                            's3k_air_angle',
                            var('s3k_air_i'),
                            (item('s3k_air_angle', var('s3k_air_i')) + 1) % 256,
                        )
                        call('s3k air show number')
                        with if_(lt(item('s3k_air_routine', var('s3k_air_i')), text(12))):
                            replace('s3k_air_y', var('s3k_air_i'), item('s3k_air_y', var('s3k_air_i')) + 1)
                            with if_(
                                or_(
                                    gt(abs_(item('s3k_air_x', var('s3k_air_i')) - var('camera_x')), text(256)),
                                    gt(abs_(item('s3k_air_y', var('s3k_air_i')) - var('camera_y')), text(196)),
                                ),
                            ):
                                replace('s3k_air_routine', var('s3k_air_i'), 0)
                                change('s3k_air_live', -1)
                    with else_():
                        replace('s3k_air_routine', var('s3k_air_i'), 6)
                        replace('s3k_air_anim', var('s3k_air_i'), item('s3k_air_anim', var('s3k_air_i')) + 7)
                        with if_(gt(item('s3k_air_anim', var('s3k_air_i')), text(13))):
                            replace('s3k_air_anim', var('s3k_air_i'), 13)
                with if_(eq(item('s3k_air_routine', var('s3k_air_i')), 6)):
                    call('s3k air show number')
                    call('s3k air animate')
                with if_(contains('match s3k_air_state choices 3', var('s3k_air_state'))):
                    with if_(gt(var('s3k_air_left'), text(12))):
                        replace('s3k_air_routine', var('s3k_air_i'), 0)
                        change('s3k_air_live', -1)
                    with elif_(eq(var('s3k_air_state'), 12)):
                        replace('s3k_air_count', var('s3k_air_i'), item('s3k_air_count', var('s3k_air_i')) - 1)
                        with if_(eq(item('s3k_air_count', var('s3k_air_i')), 0)):
                            replace('s3k_air_routine', var('s3k_air_i'), 14)
                            replace('s3k_air_anim', var('s3k_air_i'), item('s3k_air_anim', var('s3k_air_i')) + 7)
                            call('s3k air show number')
                            call('s3k air animate')
                        with else_():
                            call('s3k air animate')
                    with else_():
                        call('s3k air show number')
                        call('s3k air animate')
            change('s3k_air_i', 1)


@actor.define('s3k air stage reset', at=(14887, 158627))
def s3k_air_stage_reset():
    set_('s3k_air_left', 30)
    set_('s3k_air_wet', 0)
    set_('s3k_air_shield', 0)
    set_('s3k_air_card', 0)
    set_('s3k_air_live', 0)
    set_('s3k_air_second', 0)
    set_('s3k_air_gap', 0)
    set_('s3k_air_make', 0)
    set_('s3k_air_due', 0)
    set_('s3k_air_made', 0)
    set_('s3k_air_extra', 0)
    set_('s3k_air_next', 0)
    set_('s3k_air_drown', 0)
    set_('s3k_air_i', 1)
    with repeat(whole(16)):
        replace('s3k_air_routine', var('s3k_air_i'), 0)
        change('s3k_air_i', 1)
