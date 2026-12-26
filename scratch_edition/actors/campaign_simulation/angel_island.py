# scratch_edition/actors/campaign_simulation/angel_island.py
# campaign simulation custom blocks: angel island systems and art loading

from scratch_edition import actor_data, stored
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, broadcast, broadcast_and_wait, call, change, clear, elif_, else_, eq, floor, gt,
    if_, item, join, length, lt, not_, Note, num, or_, repeat, repeat_until, replace, say_for, set_, show, stop,
    text, var,
)

ART_CURSOR_1, ART_COUNT_1 = stored.art_window(1)
ART_CURSOR_2, ART_COUNT_2 = stored.art_window(2)


@actor.define('enter Angel Island opening', at=(6001, 177649))
def enter_angel_island_opening():
    call('run act %s at %s', '1', 2772)


@actor.define('push Angel Island hidden player', at=(7143, 177649))
def push_angel_island_hidden_player():
    call('run act %s at %s', '1', 2894)
    with if_(eq(var('campaign act index'), num(1))):
        call('bound Angel Island act 1 player')


@actor.define('resolve Angel Island rock', at=(22899, 199339))
def resolve_angel_island_rock():
    with if_(eq(item('obj_kind', var('obj_platform_row')), 'rock')):
        call('read route resolve breakable surfaces or')
        set_('cached 3', item('obj_width', var('obj_platform_row')))
        with if_(
            and_(
                eq(item('obj_state', var('obj_platform_row')), num(1)),
                and_(
                    or_(
                        eq(var('rolling'), num(1)),
                        eq(var('result read route resolve breakable surfaces or'), 'true'),
                    ),
                    and_(
                        and_(
                            gt(item('obj_active', var('obj_platform_row')), 0),
                            and_(
                                not_(
                                    lt(
                                        var('player_x'),
                                        item('obj_x', var('obj_platform_row')) - (var('cached 3') + 8),
                                    ),
                                ),
                                lt(var('player_x'), item('obj_x', var('obj_platform_row')) + (var('cached 3') + 8)),
                            ),
                        ),
                        and_(
                            not_(and_(gt(var('vy'), item('obj_dy', var('obj_platform_row'))), gt(var('vy'), 0))),
                            and_(
                                gt(var('previous_y') - var('collision_radius'), var('obj_platform_top') - 4),
                                lt(var('player_y') - var('collision_radius'), var('obj_platform_top') + 3),
                            ),
                        ),
                    ),
                ),
            ),
        ):
            replace('simulation registers', 208, var('obj_platform_row'))
            set_('aiz_tb_way', num(0))
            call('aiz tb rock break')
            replace('scene registers', 9, num('1'))
            replace('scene registers', 8, 3 / var('environment_speed'))
            call('physics launch')
        call('read route resolve breakable surfaces or')
        with if_(
            and_(
                and_(
                    eq(item('obj_state', var('obj_platform_row')), num(3)),
                    gt(item('obj_active', var('obj_platform_row')), 0),
                ),
                and_(
                    eq(var('result read route resolve breakable surfaces or'), 'true'),
                    lt(
                        abs_(var('player_y') - (var('obj_platform_top') - item('obj_top', var('obj_platform_row')))),
                        item('obj_top', var('obj_platform_row')) + var('collision_radius'),
                    ),
                ),
            ),
        ):
            set_('obj_ax', item('obj_x', var('obj_platform_row')) - (var('cached 3') + var('collision_radius')))
            with if_(and_(not_(gt(var('previous_x'), var('obj_ax'))), gt(var('player_x'), var('obj_ax')))):
                set_('player_x', var('obj_ax') - 4)
                replace('simulation registers', 208, var('obj_platform_row'))
                set_('aiz_tb_way', num(2))
                call('aiz tb rock break')
            set_('obj_ax', item('obj_x', var('obj_platform_row')) + (var('cached 3') + var('collision_radius')))
            with if_(
                and_(
                    gt(item('obj_active', var('obj_platform_row')), 0),
                    and_(not_(lt(var('previous_x'), var('obj_ax'))), lt(var('player_x'), var('obj_ax'))),
                ),
            ):
                set_('player_x', var('obj_ax') + 4)
                replace('simulation registers', 208, var('obj_platform_row'))
                set_('aiz_tb_way', num('1'))
                call('aiz tb rock break')


@actor.define('aiz tb rock break', at=(64, 202685))
def aiz_tb_rock_break():
    set_('cached 1', item('simulation registers', 208))
    replace(
        'simulation registers',
        209,
        item('aiz_tb_rock_start', 3 * var('aiz_tb_way') + item('obj_frame', var('cached 1')) + 1),
    )
    with repeat(item('aiz_tb_rock_count', item('obj_frame', var('cached 1')) + 1)):
        call('break Angel Island cork floors / aiz_piece_slot')
        with repeat_until(
            not_(
                and_(
                    eq(item('obj_active', var('aiz_piece_slot')), num(1)),
                    eq(item('obj_state', var('aiz_piece_slot')), num(5)),
                ),
            ),
        ):
            call('break Angel Island cork floors / aiz_piece_slot')
        replace('obj_state', var('aiz_piece_slot'), num(2))
        set_('cached 2', item('simulation registers', 209))
        replace('obj_frame', var('aiz_piece_slot'), item('aiz_tb_rock_frame', var('cached 2')))
        replace('obj_flip', var('aiz_piece_slot'), num('1'))
        replace('obj_range', var('aiz_piece_slot'), num('0.09375'))
        replace('obj_timer', var('aiz_piece_slot'), num(0))
        replace('obj_cooldown', var('aiz_piece_slot'), num(0))
        replace('obj_vx', var('aiz_piece_slot'), item('aiz_tb_rock_vx', var('cached 2')))
        replace('obj_visible', var('aiz_piece_slot'), num('1'))
        replace(
            'obj_x',
            var('aiz_piece_slot'),
            item('obj_x', var('cached 1')) + item('aiz_tb_rock_dx', var('cached 2')),
        )
        replace(
            'obj_y',
            var('aiz_piece_slot'),
            item('obj_y', var('cached 1')) + item('aiz_tb_rock_dy', var('cached 2')),
        )
        replace('obj_vy', var('aiz_piece_slot'), item('aiz_tb_rock_vy', var('cached 2')))
        replace('obj_active', var('aiz_piece_slot'), num('1'))
        with if_(lt(item('scene registers', 229), 600)):
            replace('scene registers', 229, num(600))
        replace('simulation registers', 209, item('simulation registers', 209) + 1)
    call('break Angel Island cork floors / obj_active %s', var('cached 1'))
    broadcast('sfx_collapse')


@actor.define(
    'Angel Island first encounter / aiz encounter motion',
    at=(25223, 205936),
    note=Note(
        'Fire encounter cue player: interactive trigger, contact, live projectiles, support & map swap stay live; '
        '6 crafts, 12 launches, 3 arms & 48 craft clears run via native warp helpers.',
        at=(25776, 205936),
        size=(360, 130),
    ),
)
def angel_island_first_encounter_aiz_encounter_motion():
    call('run code at %s', 31955)


@actor.define('mark Angel Island cork underside', at=(13714, 219591))
def mark_angel_island_cork_underside():
    set_('cached 1', var('player_x') - item('obj_x', var('obj_platform_row')))
    with if_(eq(item('obj_kind', var('obj_platform_row')), 'collapsing-platform')):
        replace('simulation registers', 265, floor(var('cached 1') + 60))
        with if_(eq(item('obj_flip', var('obj_platform_row')), num(-1))):
            replace('simulation registers', 265, 119 - item('simulation registers', 265))
        replace('simulation registers', 265, floor(item('simulation registers', 265) / 2))
        with if_(lt(item('simulation registers', 265), 0)):
            replace('simulation registers', 265, num(0))
        with if_(gt(item('simulation registers', 265), 59)):
            replace('simulation registers', 265, num(59))
        set_(
            'obj_platform_top',
            add(
                var('obj_platform_top') - item('obj_top', var('obj_platform_row')),
                item('aiz_ta_collapse_slope', item('simulation registers', 265) + 1),
            ),
        )
    with if_(
        and_(
            and_(
                eq(item('obj_kind', var('obj_platform_row')), 'cork-floor'),
                eq(item('obj_subtype', var('obj_platform_row')), num(0)),
            ),
            and_(
                eq(item('obj_state', var('obj_platform_row')), num(0)),
                and_(
                    gt(item('obj_active', var('obj_platform_row')), 0),
                    lt(abs_(var('cached 1')), item('obj_width', var('obj_platform_row')) + var('collision_radius')),
                ),
            ),
        ),
    ):
        set_(
            'cached 2',
            var('obj_platform_top') - 2 * item('obj_top', var('obj_platform_row')) - var('collision_radius'),
        )
        replace('simulation registers', 211, var('cached 2'))
        with if_(and_(not_(gt(var('previous_y'), var('cached 2'))), gt(var('player_y'), var('cached 2')))):
            replace('obj_state', var('obj_platform_row'), num('1'))
            replace('obj_vy', var('obj_platform_row'), var('vy'))


@actor.define('break Angel Island cork floors / aiz_piece_slot', at=(64, 221295))
def break_angel_island_cork_floors_aiz_piece_slot():
    set_('aiz_piece_slot', item('aiz rock pool starts', var('s3k_act')) + item('scene registers', 228))
    replace('scene registers', 228, (item('scene registers', 228) + 1) % 48)


@actor.define('break Angel Island cork floors / obj_active %s', 'value', at=(26373, 221295))
def break_angel_island_cork_floors_obj_active():
    replace('obj_active', arg('value'), num(0))
    with if_(eq(var('obj_standing'), arg('value'))):
        set_('obj_standing', num(0))


@actor.define('read art u16', at=(22305, 222636))
def read_art_u16():
    set_(
        'art out',
        item('level encoded bytes', var('art pos')) * 256 + item('level encoded bytes', var('art pos') + 1),
    )
    change('art pos', 2)


@actor.define('verify Angel Island art checksum', at=(24324, 222636))
def verify_angel_island_art_checksum():
    set_('art err', 'header')
    with if_(not_(lt(length('level encoded bytes'), 12))):
        with if_(
            and_(
                and_(eq(item('level encoded bytes', 1), num(70)), eq(item('level encoded bytes', 2), num(76))),
                and_(eq(item('level encoded bytes', 3), num(1)), eq(item('level encoded bytes', 4), var('art act'))),
            ),
        ):
            set_('art pos', num(5))
            call('read art u16')
            with if_(eq(var('art out'), var('art lists'))):
                call('read art u16')
                set_('art end', var('art out') + 12)
                with if_(eq(length('level encoded bytes'), var('art end'))):
                    call('read art u16')
                    set_('art dist', var('art out'))
                    call('read art u16')
                    set_('art count', var('art dist') * 65536 + var('art out'))
                    set_('art s1', num('1'))
                    set_('art s2', num(0))
                    set_('art pos', num('1'))
                    with repeat(var('art end')):
                        with if_(or_(lt(var('art pos'), 9), gt(var('art pos'), 12))):
                            set_('art s1', (var('art s1') + item('level encoded bytes', var('art pos'))) % 65521)
                            set_('art s2', (var('art s2') + var('art s1')) % 65521)
                        change('art pos', 1)
                    with if_(eq(var('art s2') * 65536 + var('art s1'), var('art count'))):
                        set_('art err', '')
                        set_('art pos', num(13))
                    with else_():
                        set_('art err', 'checksum')
                with else_():
                    set_('art err', 'truncated')


@actor.define('decode Angel Island art list', at=(64, 224928))
def decode_angel_island_art_list():  # noqa: PLR0915
    clear('art buf')
    with if_(gt(var('art pos') + 5, var('art end'))):
        set_('art err', 'truncated')
    with elif_(
        and_(
            eq(item('level encoded bytes', var('art pos')), var('art slot')),
            lt(item('level encoded bytes', var('art pos') + 1), 2),
        ),
    ):
        change('art pos', 1)
        set_('art scale', item('level encoded bytes', var('art pos')) + 1)
        change('art pos', 1)
        call('read art u16')
        set_('art count', var('art out'))
        call('read art u16')
        set_('art low', var('art out') - 32768)
        set_('art prev', num(0))
        with repeat_until(or_(not_(lt(length('art buf'), var('art count'))), gt(var('art pos'), var('art end')))):
            set_('art op', item('level encoded bytes', var('art pos')))
            change('art pos', 1)
            with if_(lt(var('art op'), 128)):
                change('art prev', var('art op') - 64)
                append('art buf', var('art prev') / var('art scale'))
            with elif_(or_(lt(var('art op'), 192), eq(var('art op'), num(240)))):
                with if_(gt(length('art buf'), 0)):
                    with if_(lt(var('art op'), 192)):
                        set_('art n', var('art op') - 126)
                    with else_():
                        call('read art u16')
                        set_('art n', var('art out'))
                    set_('art out', item('art buf', length('art buf')))
                    with repeat(var('art n')):
                        append('art buf', var('art out'))
                with else_():
                    set_('art err', 'invalid art copy')
                    set_('art pos', var('art end') + 1)
            with elif_(or_(lt(var('art op'), 240), eq(var('art op'), num(241)))):
                with if_(lt(var('art op'), 240)):
                    set_('art n', var('art op') - 190)
                with else_():
                    call('read art u16')
                    set_('art n', var('art out'))
                with repeat(var('art n')):
                    change('art prev', 1)
                    append('art buf', var('art prev') / var('art scale'))
            with elif_(or_(eq(var('art op'), num(242)), eq(var('art op'), num(243)))):
                with if_(eq(var('art op'), num(242))):
                    set_('art out', item('level encoded bytes', var('art pos')))
                    change('art pos', 1)
                with else_():
                    call('read art u16')
                set_('art prev', var('art low') + var('art out'))
                append('art buf', var('art prev') / var('art scale'))
            with elif_(or_(eq(var('art op'), num(244)), eq(var('art op'), num(245)))):
                with if_(eq(var('art op'), num(245))):
                    set_('art dist', item('level encoded bytes', var('art pos')))
                    change('art pos', 1)
                    set_('art n', item('level encoded bytes', var('art pos')) + 3)
                    change('art pos', 1)
                with else_():
                    set_('art n', item('level encoded bytes', var('art pos')) + 3)
                    change('art pos', 1)
                    call('read art u16')
                    set_('art dist', var('art out'))
                with if_(and_(gt(var('art dist'), 0), not_(gt(var('art dist'), length('art buf'))))):
                    with repeat(var('art n')):
                        append('art buf', item('art buf', length('art buf') - var('art dist') + 1))
                    set_('art prev', item('art buf', length('art buf')) * var('art scale'))
                with else_():
                    set_('art err', 'invalid art copy')
                    set_('art pos', var('art end') + 1)
            with else_():
                set_('art err', 'opcode')
                set_('art pos', var('art end') + 1)
        with if_(and_(eq(var('art err'), ''), not_(eq(length('art buf'), var('art count'))))):
            set_('art err', 'count')
    with else_():
        set_('art err', 'slot')


@actor.define('fail Angel Island art load', warp=False, at=(7190, 224928))
def fail_angel_island_art_load():
    clear('level encoded bytes')
    clear('art buf')
    clear('active Island artwork')
    broadcast_and_wait('hide level data page')
    set_('packed byte start', 0)
    set_('packed byte count', 0)
    set_('level page number', 0)
    set_('level busy', 0)
    set_('art loaded act', num(0))
    set_('art ready', num(0))
    set_('art status', join('error: ', var('art err')))
    set_('level status', var('art status'))
    set_('campaign phase', 'error')
    show()
    say_for(join('Angel Island art load failed: ', var('art err')), '5')
    stop('all')


@actor.define('load active Angel Island art', warp=False, at=(8644, 224928))
def load_active_angel_island_art():
    set_('art ready', num(0))
    set_('art loaded act', num(0))
    set_('art status', 'loading')
    clear('active Island artwork')
    call('fetch active level bytes')
    call('verify Angel Island art checksum')
    with if_(eq(var('art err'), '')):
        set_('art slot', num('1'))
        with repeat_until(or_(gt(var('art slot'), var('art lists')), not_(eq(var('art err'), '')))):
            call('decode Angel Island art list')
            with if_(eq(var('art err'), '')):
                call('commit Angel Island art buffer')
                change('art slot', 1)
        clear('level encoded bytes')
        clear('art buf')
        with if_(and_(eq(var('art err'), ''), not_(eq(var('art pos'), var('art end') + 1)))):
            set_('art err', 'trailing')
        with if_(eq(var('art err'), '')):
            set_('art loaded act', var('art act'))
            set_('art ready', num('1'))
            set_('art status', 'ready')
        with else_():
            call('fail Angel Island art load')
    with else_():
        call('fail Angel Island art load')


@actor.define(
    'load Angel Island art',
    warp=False,
    at=(10279, 224928),
    note=Note(
        'Loads read-only Angel Island art tables from appended optical sheets into clone-private lists. Verifies '
        'magic FL v1 + Adler-32 before writing any list; halts visibly on damaged pages. Original target lists '
        'stay empty on save.',
        at=(11065, 224928),
        size=(360, 150),
    ),
)
def load_angel_island_art():
    with if_(eq(var('level zone'), 'angel-island')):
        with if_(eq(var('level act'), num(1))):
            with if_(not_(and_(eq(var('art loaded act'), num(1)), eq(var('art ready'), num(1))))):
                set_('art act', num('1'))
                set_('art lists', num(18))
                set_('level transfer cursor', num(ART_CURSOR_1))
                set_('level transfer remaining', num(ART_COUNT_1))
                call('load active Angel Island art')
        with if_(eq(var('level act'), num(2))):
            with if_(not_(and_(eq(var('art loaded act'), num(2)), eq(var('art ready'), num(1))))):
                set_('art act', num(2))
                set_('art lists', num(24))
                set_('level transfer cursor', num(ART_CURSOR_2))
                set_('level transfer remaining', num(ART_COUNT_2))
                call('load active Angel Island art')
    with elif_(gt(var('art loaded act'), 0)):
        clear('active Island artwork')
        set_('art loaded act', num(0))
        set_('art ready', num(0))
        set_('art status', 'idle')


@actor.define(
    'Angel Island first encounter / gfire step launch cue',
    at=(11875, 224928),
    note=Note(
        actor_data.baked_text('campaign_simulation.angel_island', 'launch cue note'),
        at=(12428, 224928),
        size=(360, 130),
    ),
)
def angel_island_first_encounter_gfire_step_launch_cue():
    call('run code at %s', 89056)


@actor.define(
    'Angel Island first encounter / gfire update encounter arms',
    at=(13215, 224928),
    note=Note(
        'Arms 0..2 share one rotation curve staggered by 16 ticks, read from aiz_encounter_arm_0 with idle frame 3 '
        'before each arm opens.',
        at=(13824, 224928),
        size=(360, 130),
    ),
)
def angel_island_first_encounter_gfire_update_encounter_arms():
    call('run code at %s', 89119)


@actor.define('check Island artwork', at=(20288, 8792))
def check_island_artwork():
    replace('simulation registers', 561, item('Island art cached source rows', item('simulation registers', 560)))
    with if_(gt(item('obj_active', item('simulation registers', 561)), 0)):
        change('program counter', 8)
    with else_():
        change('program counter', 38)


@actor.define('advance Island artwork row', at=(22349, 8792))
def advance_island_artwork_row():
    replace('simulation registers', 560, item('simulation registers', 560) + 1)
    call('step counted loop jump %s', text(-38))


@actor.define(
    'step Island act 2 exit',
    at=(31500, 80),
    note=Note(
        'Post-Fire Breath exit (Change_Act2Sizes): clears boss lock on relabel, skips absent Act 2 title card, '
        'eases min_y->-1536 (cy 0x590, keeping -1696) & max_x->18144 (cx 0x4640).',
        at=(32040, 80),
        size=(380, 130),
    ),
)
def step_island_act_2_exit():
    with if_(eq(var('s3k_transition_state'), num(3))):
        replace('scene registers', 462, num(0))
        set_('s3k_transition_state', num(0))
        replace('scene registers', 64, num('1'))
    with elif_(gt(item('scene registers', 64), 0)):
        set_('camera_step', item('scene registers', 56))
        with if_(gt(var('camera_step'), -1536)):
            set_('camera_step', var('camera_step') - floor(item('scene registers', 64) / 2))
            with if_(lt(var('camera_step'), -1536)):
                set_('camera_step', num(-1536))
            replace('scene registers', 56, var('camera_step'))
        set_('camera_step', item('scene registers', 55) + floor(item('scene registers', 64) / 4))
        with if_(lt(var('camera_step'), 18144)):
            replace('scene registers', 55, var('camera_step'))
            replace('scene registers', 64, item('scene registers', 64) + 1)
        with else_():
            replace('scene registers', 55, num(18144))
            replace('scene registers', 64, num(0))


@actor.define(
    'restore horizontal spring launch',
    at=(31500, 2828),
    note=Note(
        actor_data.baked_text('campaign_simulation.angel_island', 'spring launch note'),
        at=(32040, 2828),
        size=(340, 110),
    ),
)
def restore_horizontal_spring_launch():
    set_('spring patch cursor', num('1'))
    with repeat(14):
        set_('spring patch slot', item('spring patch slots', var('spring patch cursor')))
        replace('ride operations', var('spring patch slot'), item('spring patch ops', var('spring patch cursor')))
        replace(
            'ride destinations',
            var('spring patch slot'),
            item('spring patch dsts', var('spring patch cursor')),
        )
        replace('ride left inputs', var('spring patch slot'), item('spring patch lhs', var('spring patch cursor')))
        replace('ride right inputs', var('spring patch slot'), item('spring patch rhs', var('spring patch cursor')))
        change('spring patch cursor', 1)


@actor.define(
    'reset Angel Island vine grab',
    at=(31500, 4168),
    note=Note(
        'Fresh AIZ vine/pulley grabs cancel homing and air moves, re-arm air/boost/shield moves, and clear pose to '
        'fall; carried ticks also record input history after control gate.',
        at=(32040, 4168),
        size=(340, 96),
    ),
)
def reset_angel_island_vine_grab():
    with if_(
        and_(
            eq(var('campaign zone'), num(1)),
            and_(eq(var('Island vine before'), num(0)), gt(item('simulation registers', 77), 0)),
        ),
    ):
        call('s3k cancel air moves')
        set_('air_action_used', num(0))
        replace('scene registers', 4, num(0))
        set_('s3k_shield_used', num(0))
        set_('player_pose', 'fall')
        replace('simulation registers', 87, num(0))
        set_('Island forced roll', num(0))


@actor.define(
    'step AIZ2 drain walls',
    at=(31500, 5444),
    note=Note(
        'AIZ2 drain family: step releases button standers and clears latched trigger walls; touch latches '
        's3k_water_latch with sfx_switch; publish queues walls (prio 640) then buttons (prio 512).',
        at=(32040, 5444),
        size=(280, 64),
        minimized=True,
    ),
)
def step_aiz2_drain_walls():
    with if_(eq(var('campaign act index'), num(2))):
        with if_(eq(item('obj_kind', var('obj_standing')), 'button')):
            set_('obj_standing', var('obj_standing') * (var('grounded') * lt(abs_(var('player_x') - 10424), 28)))
        with if_(gt(item('scene registers', 167), 0)):
            with if_(eq(item('obj_kind', var('obj_standing')), 'breakable-wall')):
                set_('obj_standing', num(0))
            set_('drain i', num('1'))
            with repeat(10):
                replace('obj_active', item('drain rows', var('drain i')), num(0))
                change('drain i', 1)


@actor.define('touch AIZ2 drain buttons', at=(31500, 7424))
def touch_aiz2_drain_buttons():
    with if_(eq(var('campaign act index'), num(2))):
        replace('obj_frame', 709, num(0))
        replace('obj_frame', 710, num(0))
        with if_(eq(item('obj_kind', var('obj_standing')), 'button')):
            with if_(eq(item('scene registers', 167), num(0))):
                broadcast('sfx_switch')
                replace('scene registers', 167, num('1'))
            replace('obj_frame', var('obj_standing'), num('1'))


@actor.define('publish AIZ2 drain poses', at=(31500, 8764))
def publish_aiz2_drain_poses():
    with if_(eq(var('campaign act index'), num(2))):
        set_('drain i', num('1'))
        with repeat(12):
            set_('drain row', item('drain rows', var('drain i')))
            with if_(gt(item('obj_active', var('drain row')), 0)):
                append(
                    'Island source poses low behind',
                    item('drain poses', var('drain i')) + item('obj_frame', var('drain row')),
                )
                append('Island source poses low behind', item('obj_x', var('drain row')) - var('camera_x'))
                append('Island source poses low behind', item('obj_y', var('drain row')) - var('camera_y'))
                append('Island source poses low behind', 90)
            change('drain i', 1)


@actor.define(
    'step Angel Island log bridges',
    at=(33700, 80),
    note=Note(
        'AIZ2 collapsing & fire-log bridges: runs after prepare source platform rows and Flame Mobile so '
        'aiz_fire_bridge_burn starts the arena shrink and burning log drop on the same tick.',
        at=(34240, 80),
        size=(320, 84),
    ),
)
def step_angel_island_log_bridges():
    call('when %s = %s run code at %s', var('campaign act index'), text(2), text(91568))


@actor.define(
    'draw Angel Island log bridges',
    at=(33700, 780),
    note=Note(
        'Runs after Island art publish (74023): queues collapsing logs low behind (wet below waterline) and arena '
        'fire-bridge logs high behind in right-to-left overlap order.',
        at=(34240, 780),
        size=(320, 84),
    ),
)
def draw_angel_island_log_bridges():
    call('when %s = %s run code at %s', var('campaign act index'), text(2), text(91794))


@actor.define(
    'step flipping bridges',
    at=(33700, 1480),
    note=Note(
        'AIZ2 flipping bridge motion (766, 821; sub_2AA7E).',
        at=(34240, 1480),
        size=(260, 64),
        minimized=True,
    ),
)
def step_flipping_bridges():
    with if_(lt(abs_(var('player_x') - 11584), 736)):
        set_('flip seg', (item('obj_timer', 766) - 1) % 6)
        replace('obj_timer', 766, var('flip seg'))
        with if_(eq(var('flip seg'), num(5))):
            with if_(eq(var('stage_ticks') % 8, num(4))):
                broadcast('sfx_glide_land')
            set_('flip seg', num(766))
            with repeat(2):
                with repeat(8):
                    change('flip seg', 1)
                    replace('obj_frame', var('flip seg'), (item('obj_frame', var('flip seg')) - 1) % 18)
                change('flip seg', 47)


@actor.define(
    'draw flipping bridges',
    at=(33700, 3524),
    note=Note('Queue AIZ2 flipping bridges (poses 1054..1089).', at=(34240, 3524), size=(260, 64), minimized=True),
)
def draw_flipping_bridges():
    set_('flip seg', num(766))
    with repeat(2):
        with repeat(8):
            change('flip seg', 1)
            append(
                'Island source poses low behind',
                add(
                    1054 + item('obj_frame', var('flip seg')),
                    18 * lt(item('obj_y', var('flip seg')), var('s3k_water_visual_y')),
                ),
            )
            append('Island source poses low behind', item('obj_x', var('flip seg')) - var('s3k_view_x'))
            append('Island source poses low behind', item('obj_y', var('flip seg')) - var('s3k_view_y'))
            append('Island source poses low behind', -90)
        change('flip seg', 47)


@actor.define(
    'publish Island rocks',
    at=(33700, 5248),
    note=Note(
        'Publish live intact rocks to rock stamps [art,x,y,dir] (base 514: dry 0..6, wet +7, act2 +3).',
        at=(34240, 5248),
        size=(380, 120),
        minimized=True,
    ),
)
def publish_island_rocks():
    clear('rock stamps')
    with if_(eq(var('campaign zone'), num(1))):
        set_('rock i', num('1'))
        with repeat(length('obj_nearby')):
            set_('rock row', item('obj_nearby', var('rock i')))
            with if_(eq(item('obj_kind', var('rock row')), 'rock')):
                with if_(gt(item('obj_active', var('rock row')), 0)):
                    set_('rock x', item('obj_x', var('rock row')) - var('camera_x'))
                    with if_(lt(abs_(var('rock x')), 280)):
                        set_('rock y', item('obj_y', var('rock row')) - var('camera_y'))
                        with if_(lt(abs_(var('rock y')), 230)):
                            set_('rock art', item('obj_frame', var('rock row')))
                            with if_(eq(var('campaign act index'), num(2))):
                                with if_(lt(item('obj_flip_y', var('rock row')), 0)):
                                    set_('rock art', num(3))
                                change('rock art', 3)
                            with if_(lt(item('obj_y', var('rock row')), var('s3k_water_visual_y'))):
                                change('rock art', 7)
                            append('rock stamps', var('rock art') + 368)
                            append('rock stamps', var('rock x'))
                            append('rock stamps', var('rock y'))
                            append('rock stamps', 90 * item('obj_flip', var('rock row')))
            change('rock i', 1)


@actor.define(
    'step campaign spikes',
    at=(33700, 8764),
    note=Note(
        'Clears spike hit before physics and steps per-act moving spikes on the 129-tick sub_242F6 cycle (vertical '
        'or sideways), parking at home outside source range. CNZ runs natively (count 0).',
        at=(34240, 8764),
        size=(320, 120),
    ),
)
def step_campaign_spikes():
    set_('spike hit', num(0))
    set_('spike i', item('moving spike starts', var('campaign act index')))
    with repeat(item('moving spike counts', var('campaign act index'))):
        set_('spike row', item('moving spike rows', var('spike i')))
        with if_(gt(item('obj_active', var('spike row')), 0)):
            with if_(
                lt(abs_(floor(item('obj_home_x', var('spike row')) / 128) - floor((var('camera_x') + 16) / 128)), 4),
            ):
                set_('spike phase', item('obj_timer', var('spike row')) % 129 + 1)
                replace('obj_timer', var('spike row'), var('spike phase'))
                set_('spike offset', item('moving spike offsets', var('spike phase')))
                with if_(
                    and_(
                        eq(var('spike phase') % 65, num(64)),
                        and_(
                            lt(
                                abs_(item('obj_x', var('spike row')) - var('camera_x')),
                                240 + item('obj_width', var('spike row')),
                            ),
                            lt(
                                abs_(item('obj_y', var('spike row')) - var('camera_y')),
                                180 + item('obj_top', var('spike row')),
                            ),
                        ),
                    ),
                ):
                    broadcast('sfx_spike_move')
            with else_():
                replace('obj_timer', var('spike row'), num(0))
                set_('spike offset', num(0))
            with if_(eq(item('moving spike sideways', var('spike i')), num(1))):
                replace('obj_x', var('spike row'), item('obj_home_x', var('spike row')) + var('spike offset'))
            with else_():
                replace('obj_y', var('spike row'), item('obj_home_y', var('spike row')) - var('spike offset'))
        change('spike i', 1)


@actor.define(
    'queue campaign spikes',
    at=(35900, 80),
    note=Note(
        'Queues spikes from campaign solid rows onto media draw lists using existing dry/wet poses (frames 0..7). '
        'Only upright Y-flipped spikes rotate 180 all-around; sideways spikes mirror left-right. Skips CNZ.',
        at=(36440, 80),
        size=(320, 120),
    ),
)
def queue_campaign_spikes():
    with if_(not_(eq(var('campaign zone'), num(4)))):
        set_('spike i', num('1'))
        with repeat(length('campaign solid rows')):
            set_('spike row', item('campaign solid rows', var('spike i')))
            with if_(
                and_(
                    eq(item('obj_kind', var('spike row')), 'spikes'),
                    and_(
                        gt(item('obj_active', var('spike row')), 0),
                        eq(item('obj_visible', var('spike row')), num(1)),
                    ),
                ),
            ):
                append(
                    'media draw pose',
                    item(
                        'spike poses',
                        add(
                            1 + 2 * item('obj_frame', var('spike row')),
                            lt(item('obj_y', var('spike row')), var('s3k_water_visual_y')),
                        ),
                    ),
                )
                append('media draw x', item('obj_x', var('spike row')) - var('camera_x'))
                append(
                    'media draw y',
                    (item('obj_y', var('spike row')) - var('camera_y') + 512) % var('s3k_wrap_px') - 512,
                )
                with if_(
                    and_(
                        eq(item('obj_flip_y', var('spike row')), num(-1)),
                        lt(item('obj_frame', var('spike row')), 4),
                    ),
                ):
                    append('media draw direction', -90)
                    append('media draw style', text('all around'))
                with else_():
                    append('media draw direction', 90 * item('obj_flip', var('spike row')))
                    append('media draw style', text('left-right'))
            change('spike i', 1)


@actor.define(
    'step Angel Island twisted ramps',
    at=(35900, 3596),
    note=Note(
        actor_data.baked_text('campaign_simulation.angel_island', 'twisted ramps note'),
        at=(36440, 3596),
        size=(320, 120),
        minimized=True,
    ),
)
def step_angel_island_twisted_ramps():
    with if_(eq(var('campaign zone'), num(1))):
        with if_(eq(var('grounded'), num(1))):
            call('run code at %s', 91813)
            with if_(eq(var('grounded'), num(0))):
                set_('aiz_tumble', num('1'))
        with if_(gt(var('aiz_tumble'), 0)):
            set_(
                'aiz_tumble',
                (var('aiz_tumble') + 4) * and_(eq(var('grounded'), num(0)), lt(var('aiz_tumble'), 252)),
            )


@actor.define(
    'step Island ship autoscroll',
    at=(35900, 5128),
    note=Note(
        'AIZ2 ship autoscroll: +4 px/tick, -512 wrap at aiz_loop_at ($4440/$46C0) for rows 17..96 & 1452..1456, '
        'clamp player_x to [left+$18, left+$A0].',
        at=(36440, 5128),
        size=(360, 90),
        minimized=True,
    ),
)
def step_island_ship_autoscroll():
    with if_(eq(var('campaign act index'), num(2))):
        replace('scene registers', 842, num(0))
        with if_(and_(eq(item('scene registers', 838), num(1)), eq(var('s3k_dead'), num(0)))):
            set_('ship lead', var('camera_x') - var('camera_native_x'))
            with if_(gt(var('ship lead'), 30)):
                change('ship lead', -3)
            with elif_(lt(var('ship lead'), -30)):
                change('ship lead', 3)
            with else_():
                set_('ship lead', var('ship lead') * '0.9')
            with if_(not_(lt(var('camera_native_x') - 156, item('scene registers', 836)))):
                replace('scene registers', 842, num(512))
                replace('scene registers', 480, item('scene registers', 480) + 512)
                change('player_x', -512)
                change('previous_x', -512)
                change('camera_native_x', -512)
                change('target_x', -512)
                set_('obj_i', num(17))
                with repeat(85):
                    replace('obj_x', var('obj_i'), item('obj_x', var('obj_i')) - 512)
                    change('obj_i', 1)
                    with if_(eq(var('obj_i'), num(97))):
                        set_('obj_i', num(1452))
            change('camera_native_x', 4)
            replace('scene registers', 54, var('camera_native_x'))
            replace('scene registers', 55, var('camera_native_x'))
            with if_(lt(var('player_x'), var('camera_native_x') - 136)):
                set_('player_x', var('camera_native_x') - 136)
                set_('ground_speed', num(4))
            with elif_(gt(var('player_x'), var('camera_native_x'))):
                set_('player_x', var('camera_native_x'))
            set_('camera_x', var('camera_native_x') + var('ship lead'))


@actor.define(
    'step Island ship camera',
    at=(38100, 80),
    note=Note(
        'AIZ2 ship camera: hold scroll lead during autoscroll; after small-boss release follow Sonic without lead '
        'until boss lock ($4880).',
        at=(38640, 80),
        size=(360, 90),
        minimized=True,
    ),
)
def step_island_ship_camera():
    with if_(eq(item('scene registers', 838), num(1))):
        call('camera limits')
        set_('camera_x', var('camera_native_x') + var('ship lead'))
        replace('scene registers', 40, var('camera_x') - var('player_x'))
    with else_():
        call('camera tick')
        with if_(and_(eq(item('scene registers', 478), num(1)), eq(item('scene registers', 490), num(0)))):
            replace('scene registers', 40, num(0))
            set_('camera_x', var('player_x'))
            call('camera limits')
    replace('scene registers', 44, var('camera_x') - var('player_x'))


@actor.define(
    'reset Island ship chase',
    at=(38100, 1868),
    note=Note(
        'Act 2 camera reset: clear ship/arena registers & restore bounds ($4640 max x, -180 max y); tick 1 hides '
        'old ship rows.',
        at=(38640, 1868),
        size=(360, 90),
        minimized=True,
    ),
)
def reset_island_ship_chase():
    with if_(eq(var('campaign act index'), num(2))):
        replace('water_surface', 1, item('scene registers', 49))
        set_('ship lead', num(0))
        set_('obj_i', num('1'))
        with repeat(42):
            replace('scene registers', item('ship reset', var('obj_i')), item('ship reset', var('obj_i') + 1))
            change('obj_i', 2)
        set_('aiz_world_state', num('1'))
        call('restore Island ship layout')


@actor.define(
    'step Act 2 ending',
    at=(38100, 3208),
    note=Note(
        'Clear the boss flash when damage ends. Keep walking after results and face Knuckles left while he waits.',
        at=(38640, 3208),
        size=(280, 84),
    ),
)
def step_act_2_ending():
    with if_(eq(var('campaign act index'), num(2))):
        with if_(eq(item('scene registers', 460), num(1))):
            replace('scene registers', 15, num('1'))
        with if_(eq(item('scene registers', 521), num(2))):
            replace('obj_flip', 1443, num('1'))
        with if_(
            and_(
                and_(
                    and_(eq(item('scene registers', 442), num(2)), gt(item('scene registers', 488), 1)),
                    eq(item('scene registers', 500), num(0)),
                ),
                eq(item('scene registers', 501), num(0)),
            ),
        ):
            replace('scene registers', 442, num(0))


@actor.define(
    'ease Act 2 ending bottom bound',
    at=(38100, 5188),
    note=Note(
        'Post-camera s3k_inc_end_y_ease for HCZ drop: -8 px/tick airborne near bound, else -2. Live pre-camera '
        'Island ending pre camera snaps on arrival.',
        at=(38640, 5188),
        size=(280, 84),
    ),
)
def ease_act_2_ending_bottom_bound():
    with if_(and_(eq(var('campaign act index'), num(2)), lt(item('scene registers', 845), 0))):
        with if_(
            and_(
                not_(gt(item('scene registers', 45) - 8, item('scene registers', 56))),
                eq(var('grounded'), num(0)),
            ),
        ):
            replace('scene registers', 56, item('scene registers', 56) - 8)
        with else_():
            replace('scene registers', 56, item('scene registers', 56) - 2)


@actor.define(
    'reset Island state',
    at=(38100, 6912),
    note=Note(
        'Reset AIZ registers, opening slots and Act 1/2 bounds before centring.',
        at=(38640, 6912),
        size=(300, 96),
    ),
)
def reset_island_state():
    set_('reset cursor', num('1'))
    call('run code at %s', text(98056))
    with repeat(length('Island zero regs')):
        replace('scene registers', item('Island zero regs', var('reset cursor')), num(0))
        replace('opening obj_active', var('reset cursor'), num(0))
        change('reset cursor', 1)
    replace('scene registers', 54, num(240))
    replace('scene registers', 57, num(-180))
    replace('scene registers', 166, num('1'))
    set_('aiz_world_state', num('1'))
    set_('aiz_intro_bg', num(0))
    set_('BG cue act', num(0))
    set_('BG cue scene', num(0))
    with if_(eq(var('s3k_act'), num(1))):
        replace('scene registers', 55, num(12176))
        with if_(eq(item('scene registers', 184), num(1))):
            replace('scene registers', 54, num(5032))
            replace('scene registers', 181, num(2))
        with else_():
            call('enter Angel Island opening')
    with else_():
        replace('scene registers', 55, num(18144))


@actor.define(
    'bound Angel Island act 1 player',
    at=(38100, 8956),
    note=Note(
        'AIZ1 Player_LevelBound via VM 81243 (cam min - 144 to cam max + 136); matches 480 px showcase.',
        at=(38640, 8956),
        size=(360, 96),
        minimized=True,
    ),
)
def bound_angel_island_act_1_player():
    with if_(and_(eq(var('s3k_player_hold'), num(0)), eq(var('s3k_dead'), num(0)))):
        call('run code at %s', 81243)


@actor.define(
    'register Act 1 transition floor',
    at=(40300, 80),
    note=Note(
        'Re-adds pooled AIZ1 transition floor to obj_platforms after prepare source platform rows clears it.',
        at=(40840, 80),
        size=(360, 96),
        minimized=True,
    ),
)
def register_act_1_transition_floor():
    with if_(eq(item('obj_is_platform', item('scene registers', 448)), num(1))):
        append('obj_platforms', item('scene registers', 448))


@actor.define(
    'step Angel Island pushable rock',
    at=(40300, 6532),
    note=Note(
        'S3K sub_200CC: Act 1 row 185 pushes 1 px left on tick 1 & every 17th up to 64 px, then floor-snaps +-16 '
        'px.',
        at=(40840, 6532),
        size=(280, 80),
    ),
)
def step_angel_island_pushable_rock():
    with if_(
        and_(
            and_(
                and_(
                    and_(eq(var('campaign act index'), num(1)), eq(var('obj_platform_row'), num(185))),
                    eq(var('grounded'), num(1)),
                ),
                lt(var('input_axis'), 0),
            ),
            lt(item('obj_range', 185), 64),
        ),
    ):
        with if_(gt(item('obj_timer', 185), 0)):
            replace('obj_timer', 185, item('obj_timer', 185) - 1)
        with else_():
            replace('obj_timer', 185, num(16))
            replace('obj_range', 185, item('obj_range', 185) + 1)
            set_('obj_ax', item('obj_x', 185) - 1)
            replace('obj_x', 185, var('obj_ax'))
            change('player_x', -1)
            set_('s3k_sensor_x', var('obj_ax'))
            set_('s3k_sensor_y', var('campaign platform y') - 15)
            set_('s3k_sensor_direction', num(0))
            replace('scene registers', 27, num('1'))
            replace('scene registers', 29, num(-16))
            replace('scene registers', 30, num(16))
            call('s3k sensor')
            with if_(eq(item('scene registers', 28), num(1))):
                replace('obj_y', 185, var('campaign platform y') - var('s3k_sensor_distance'))


@actor.define(
    'check Angel Island rock prompt',
    at=(42500, 80),
    note=Note(
        'Checks intact Act 1/2 cued rocks (220 px reach, y-80..y+240) and writes 0 or costume slot opt_keys+(0/3).',
        at=(43040, 80),
        size=(280, 80),
    ),
)
def check_angel_island_rock_prompt():
    set_('island rock prompt', num(0))
    with if_(
        and_(
            and_(
                and_(
                    and_(
                        and_(eq(var('campaign zone'), num(1)), eq(var('mode'), 'play')),
                        eq(var('campaign phase'), 'play'),
                    ),
                    eq(var('s3k_dead'), num(0)),
                ),
                eq(var('s3k_over'), num(0)),
            ),
            eq(var('s3k_transition_state'), num(0)),
        ),
    ):
        set_('obj_j', num(0))
        with repeat(2):
            set_('obj_i', item('aiz rock prompt rows', var('campaign act index') + var('obj_j')))
            with if_(
                and_(
                    and_(
                        gt(item('obj_active', var('obj_i')), 0),
                        lt(abs_(var('player_x') - item('obj_x', var('obj_i'))), 220),
                    ),
                    lt(abs_(var('player_y') - item('obj_y', var('obj_i')) - 80), 160),
                ),
            ):
                set_('island rock prompt', var('opt_keys') + var('obj_j'))
            change('obj_j', 3)


@actor.define('commit Angel Island art buffer', at=(44700, 5884))
def commit_angel_island_art_buffer():
    set_('art n', num('1'))
    with repeat(length('art buf')):
        set_('art out', item('art buf', var('art n')))
        change('art n', 1)
        append('active Island artwork', var('art out'))
    clear('art buf')


@actor.define(
    'step Angel Island cycling',
    at=(56700, 1952),
    note=Note(
        'AIZ2 disappearing floors (6 parents + splash solids, 256-tick cycle, rider release) and 8 auto-spin '
        'triggers. Runs before prepare source platform rows and mirrors aiz_forced_roll into Island forced roll.',
        at=(57260, 1952),
        size=(340, 84),
    ),
)
def step_angel_island_cycling():
    with if_(eq(var('campaign act index'), num(2))):
        call('run code at %s', text(99157))
        set_('Island forced roll', item('simulation registers', 87))


@actor.define(
    'draw Angel Island cycling',
    at=(56700, 2848),
    note=Note(
        'Queues visible AIZ2 disappearing floors (0x280) behind splash children (0x200) into Island source poses '
        'low behind with wet/dry water-line selection.',
        at=(57260, 2848),
        size=(340, 84),
    ),
)
def draw_angel_island_cycling():
    call('when %s = %s run code at %s', var('campaign act index'), text(2), text(98763))


@actor.define(
    'patch Island opening rock fragments',
    at=(56700, 3472),
    note=Note(
        actor_data.baked_text('campaign_simulation.angel_island', 'rock fragment patch note'),
        at=(57260, 3472),
        size=(360, 96),
        minimized=True,
    ),
)
def patch_island_opening_rock_fragments():
    with if_(eq(var('archive act'), num(1))):
        set_('Island patch cursor', num('1'))
        with repeat(14):
            replace(
                'command indices',
                item('Island opening rock patches', var('Island patch cursor')),
                item('Island opening rock patches', var('Island patch cursor') + 1),
            )
            change('Island patch cursor', 2)


@actor.define(
    'tick Island debris cooldowns',
    at=(56700, 4640),
    note=Note(
        'Count down obj_cooldown for aiz-piece rock debris (state 2) and drawbridge explosions (state 3) before PC '
        '17786.',
        at=(57260, 4640),
        size=(360, 96),
        minimized=True,
    ),
)
def tick_island_debris_cooldowns():
    call('run code at %s', 99274)


@actor.define(
    'reload Island collapse ledges',
    at=(56700, 5264),
    note=Note(
        'Same-life re-entry for AIZ1/2 collapsing ledges (incl. row 144): reset home once home_x +- 60 leaves '
        'Load_Sprites window.',
        at=(57260, 5264),
        size=(360, 96),
        minimized=True,
    ),
)
def reload_island_collapse_ledges():
    call('run code at %s', 99406)


@actor.define(
    'restore Island ship layout',
    at=(56700, 5888),
    note=Note(
        actor_data.baked_text('campaign_simulation.angel_island', 'ship layout note'),
        at=(57260, 5888),
        size=(360, 96),
        minimized=True,
    ),
)
def restore_island_ship_layout():
    with if_(gt(length('act1_layout'), 3051)):
        call('run 2 stored routines %s %s', 61132, 61065)


@actor.define(
    'step Island scenery',
    at=(56700, 6716),
    note=Note(
        'AIZ1 plant parallax & AIZ2 animated-still-sprite timers (VM 99531); scenery draws chained at VM '
        '74061->99643 and 74066->99817 (costumes 452..484, poses 1160+).',
        at=(57260, 6716),
        size=(400, 120),
        minimized=True,
    ),
)
def step_island_scenery():
    call('when %s = %s run code at %s', var('campaign zone'), text(1), text(99531))


@actor.define(
    'check recessed horizontal spring',
    at=(61700, 8348),
    note=Note(
        'S3K Obj_Spring_Horizontal sub_2326C proximity trigger for wall-recessed horizontal springs (e.g. IceCap '
        'Act 1 rows 17 and 63, placed 10 px inside solid walls). When grounded with ground_speed * flip >= 0 '
        'within [0, 40) px ahead and +/-24 px vertically of a fresh ready horizontal spring, stamps its pointed '
        'contact face so object_contacts runs the normal launch.',
        at=(62260, 8348),
        size=(390, 140),
    ),
)
def check_recessed_horizontal_spring():
    with if_(eq(var('grounded'), num(1))):
        with if_(eq(item('obj_state', var('obj_face_row')), num(1))):
            with if_(eq(item('obj_kind', var('obj_face_row')), 'spring')):
                with if_(
                    and_(
                        and_(
                            gt(item('obj_active', var('obj_face_row')), 0),
                            eq(item('obj_cooldown', var('obj_face_row')), num(0)),
                        ),
                        eq(item('obj_contact_face', var('obj_face_row')), num(0)),
                    ),
                ):
                    set_('cached 1', item('obj_flip', var('obj_face_row')))
                    with if_(not_(lt(var('ground_speed') * var('cached 1'), 0))):
                        set_(
                            'recessed spring forward dx',
                            (var('player_x') - item('obj_x', var('obj_face_row'))) * var('cached 1'),
                        )
                        with if_(
                            and_(
                                and_(
                                    not_(lt(var('recessed spring forward dx'), 0)),
                                    lt(var('recessed spring forward dx'), 40),
                                ),
                                lt(abs_(var('player_y') - var('campaign platform y')), 24),
                            ),
                        ):
                            replace('obj_contact_face', var('obj_face_row'), 3 - var('cached 1'))
                            replace('obj_contact_tick', var('obj_face_row'), var('stage_ticks'))
