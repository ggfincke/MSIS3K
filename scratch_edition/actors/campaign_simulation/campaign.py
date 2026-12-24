# scratch_edition/actors/campaign_simulation/campaign.py
# campaign simulation custom blocks: act flow, selector, pause and the frame driver

from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    add, and_, answer, append, arg, ask, broadcast, broadcast_and_wait, call, change, clear, contains, elif_, else_,
    eq, erase_all, floor, gt, hide, if_, index_of, item, join, key_pressed, length_of, letter_of, lt, not_, Note,
    note, num, or_, remove, repeat, replace, say, set_, show, text, var, whole,
)


@actor.define('s3k input poll', at=(6048, 64))
def s3k_input_poll():
    replace('scene registers', 75, key_pressed(var('s3k_key_left')))
    replace('scene registers', 76, key_pressed(var('s3k_key_right')))
    replace('scene registers', 77, key_pressed(var('s3k_key_up')))
    set_('s3k_held_down', key_pressed(var('s3k_key_down')))
    set_('s3k_held_jump', key_pressed(var('s3k_key_jump')))
    set_('s3k_held_boost', key_pressed(var('s3k_key_boost')))


@actor.define('decode source zone code', at=(3004, 177649))
def decode_source_zone_code():
    set_('s3k_code_n', 0)
    set_('s3k_code_typed', '')
    set_('s3k_code_k', 1)
    with repeat(whole(8)):
        set_('s3k_code_n', var('s3k_code_n') * 32 + (item('s3k_code_entry', var('s3k_code_k')) - 1))
        set_(
            's3k_code_typed',
            join(
                var('s3k_code_typed'),
                letter_of(item('s3k_code_entry', var('s3k_code_k')), 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'),
            ),
        )
        change('s3k_code_k', 1)
    replace('scene registers', 80, var('s3k_code_n') % 256)
    set_('s3k_code_n', floor(var('s3k_code_n') / 256))
    set_('s3k_code_ok', eq(item('scene registers', 80), var('s3k_code_n') % 251) + 0)
    replace('scene registers', 82, var('s3k_code_n') % 1024)
    set_('s3k_code_n', floor(var('s3k_code_n') / 1024))
    set_('s3k_code_e', var('s3k_code_n') % 128)
    set_('s3k_code_n', floor(var('s3k_code_n') / 128))
    set_('cached 1', var('s3k_code_n') % 128)
    replace('scene registers', 81, var('cached 1'))
    set_('s3k_code_n', floor(var('s3k_code_n') / 128))
    set_(
        's3k_code_ok',
        add(
            and_(
                and_(
                    and_(eq(var('s3k_code_ok'), 1), eq(floor(var('s3k_code_n') / 32), 2)),
                    gt(var('cached 1'), text(0)),
                ),
                lt(var('cached 1'), text(100)),
            ),
            0,
        ),
    )
    with if_(and_(eq(var('s3k_code_ok'), 1), not_(eq(var('s3k_code_n') % 32, 1)))):
        set_('s3k_code_ok', -1)


@actor.define('media finish HUD and audio', at=(8330, 177649))
def media_finish_hud_and_audio():
    call('check Angel Island rock prompt')
    broadcast('homing_target_render')
    broadcast('media front HUD')
    broadcast('audio_update')


@actor.define(
    'load campaign tables',
    warp=False,
    at=(24386, 202685),
    note=Note(
        'Optical sheets use broadcast replies. The routing waits for them, then the decoded fields are copied '
        'together without yielding.',
        at=(24847, 202685),
        size=(310, 100),
        minimized=True,
    ),
)
def load_campaign_tables():
    set_('level zone', var('campaign zone slug'))
    set_('level act', var('s3k_act'))
    call('load selected level')
    call('copy active collision and placement fields')


@actor.define('identify active campaign act', at=(64, 205936))
def identify_active_campaign_act():
    set_('campaign zone', floor((var('campaign act index') - 1) / 2) + 1)
    set_('campaign zone slug', item('campaign slugs', var('campaign zone')))
    set_('s3k_act', (var('campaign act index') - 1) % 2 + 1)


@actor.define('enter selected campaign act', warp=False, at=(1704, 205936))
def enter_selected_campaign_act():  # noqa: PLR0915
    set_('campaign phase', 'enter')
    call('identify active campaign act')
    call('load campaign tables')
    call('set active level geometry')
    replace('scene registers', 184, num(0))
    replace('scene registers', 158, num(0))
    replace('scene registers', 157, num(0))
    replace('scene registers', 159, num(0))
    replace('scene registers', 160, num(0))
    set_('s3k_dead', num(0))
    set_('s3k_over', num(0))
    set_('s3k_over_ticks', num(0))
    replace('scene registers', 70, num(0))
    set_('deaths', num(0))
    replace('scene registers', 12, num(0))
    set_('s3k_dead_ticks', num(0))
    replace('scene registers', 69, num(0))
    replace('scene registers', 105, num(0))
    set_('stage_ticks', num(0))
    replace('scene registers', 52, num(0))
    set_('s3k_timer_ticks', num(0))
    set_('s3k_boost_fx_age', num(99))
    set_('boost fx was', num(0))
    replace('scene registers', 19, num(0))
    replace('scene registers', 68, num(0))
    replace('scene registers', 104, num(0))
    replace('scene registers', 11, num(0))
    set_('s3k_collision_plane', num(0))
    replace('scene registers', 103, num(0))
    set_('s3k_transition_state', num(0))
    set_('s3k_transition_lock', num(0))
    set_('s3k_player_hold', num(0))
    set_('obj_controlled', num(0))
    replace('scene registers', 64, num(0))
    set_('obj_invincibility_ticks', num(0))
    set_('obj_shield', num(0))
    replace('scene registers', 13, num(0))
    replace('scene registers', 51, num(0))
    replace('scene registers', 71, num(0))
    set_('obj_ring_ticks', num(0))
    set_('water_index', num(0))
    set_('in_water', num(0))
    set_('obj_standing', num(0))
    replace('scene registers', 100, num(0))
    set_('obj_enemy_defeats', num(0))
    replace('scene registers', 101, num(0))
    replace('scene registers', 133, num(0))
    replace('scene registers', 132, num(0))
    set_('obj_ring_spawned', num(0))
    replace('scene registers', 116, num(0))
    replace('simulation registers', 12, var('campaign act index'))
    replace(
        'scene registers',
        38,
        item('level values', item('level field starts', index_of('pack field names', 'meta/engine start'))),
    )
    replace(
        'scene registers',
        39,
        item('level values', item('level field starts', index_of('pack field names', 'meta/engine start')) + 1),
    )
    set_('checkpoint_facing', num('1'))
    set_('mode', 'play')
    set_('mode_active', num('1'))
    replace('scene registers', 163, num('1'))
    set_('s3k_level_started', num('1'))
    set_('s3k_act_shown', var('s3k_act'))
    set_('s3k_display_act', var('s3k_act'))
    set_('camera_native_x', item('scene registers', 38))
    set_('camera_x', item('scene registers', 38))
    call('run code at %s', 1118)
    call('s3k air stage reset')
    call('s3k keys apply')
    call('s3k input poll')
    call('physics reset')
    call('refresh placement window')
    call('init path sides')
    broadcast_and_wait('stage_load')
    call('enter campaign act systems')
    set_('cnz_light_fx', num(0))
    call('run code at %s', 115689)
    set_('CNZ floor mask', '')
    call('s3k checkpoint save')
    set_('s3k_music_override', '')
    broadcast('campaign music')
    call('sync pause resume inputs')
    set_('campaign phase', 'play')
    change('campaign entry count', 1)


@actor.define(
    'swap active map under play',
    warp=False,
    at=(4048, 205936),
    note=Note(
        'Angel Island and IceCap load the second map under the first displayed act. The source shift moves Sonic '
        'and the camera together.',
        at=(5045, 205936),
        size=(310, 100),
        minimized=True,
    ),
)
def swap_active_map_under_play():
    set_('campaign phase', 'enter')
    set_('campaign saved shift x', item('simulation registers', 10))
    set_('campaign saved shift y', item('simulation registers', 11))
    change('campaign act index', 1)
    call('identify active campaign act')
    call('load campaign tables')
    call('set active level geometry')
    change('player_x', var('campaign saved shift x'))
    change('previous_x', var('campaign saved shift x'))
    change('camera_x', var('campaign saved shift x'))
    change('camera_native_x', var('campaign saved shift x'))
    change('target_x', var('campaign saved shift x'))
    change('player_y', var('campaign saved shift y'))
    change('previous_y', var('campaign saved shift y'))
    change('camera_y', var('campaign saved shift y'))
    replace('scene registers', 45, item('scene registers', 45) + var('campaign saved shift y'))
    change('target_y', var('campaign saved shift y'))
    change('s3k_camera_follow_y', var('campaign saved shift y'))
    with if_(eq(var('campaign zone'), num(1))):
        replace('scene registers', 181, num(0))
        set_('aiz_tumble', num(0))
        replace('scene registers', 54, var('camera_x'))
        replace('scene registers', 55, var('camera_x'))
        replace('scene registers', 56, num(-720))
        replace('scene registers', 57, num(-180))
        set_('obj_standing', num(0))
        call('run code at %s', 140037)
        replace('scene registers', 448, num(0))
    with else_():
        call('run code at %s', 1118)
        with if_(eq(var('campaign zone'), num(5))):
            set_('s3k_slide_active', num(0))
            set_('icz_slide_active', num(0))
            call('run code at %s', 96854)
        with if_(not_(eq(var('campaign zone'), num(5)))):
            broadcast_and_wait('stage_load')
            broadcast('campaign music')
    replace('scene registers', 159, num(0))
    replace('scene registers', 157, num(0))
    replace('simulation registers', 87, num(0))
    set_('Island forced roll', num(0))
    call('refresh placement window')
    call('init path sides')
    call('enter campaign act systems')
    note('Re-scan LBZ elevators on Act 1 -> Act 2 handoff.', at=(5045, 208260), size=(300, 72), minimized=True)
    call('run code at %s', 143122)
    call('run code at %s and read the elevator rider', text(149716))
    call('run 2 stored routines %s %s', text(136740), text(130007))
    set_('campaign phase', 'play')
    change('campaign entry count', 1)


@actor.define(
    'relabel second campaign act',
    at=(5877, 205936),
    note=Note(
        'The miniboss sign starts the second displayed act on the loaded map and saves its native restart point.',
        at=(6263, 205936),
        size=(310, 100),
        minimized=True,
    ),
)
def relabel_second_campaign_act():
    call('run code at %s', 26885)


@actor.define('s3k dead respawn', warp=False, at=(7034, 205936))
def s3k_dead_respawn():  # noqa: PLR0915
    set_('s3k_dead', num(0))
    call('run code at %s', 104055)
    replace('scene registers', 69, num(0))
    replace('scene registers', 11, num(0))
    set_('s3k_transition_state', num(0))
    set_('s3k_transition_lock', num(0))
    replace('scene registers', 70, num(0))
    with if_(lt(item('simulation registers', 12), var('campaign act index'))):
        set_('campaign act index', item('simulation registers', 12))
        call('identify active campaign act')
        call('load campaign tables')
        call('set active level geometry')
        broadcast_and_wait('stage_load')
        replace('scene registers', 38, item('scene registers', 169))
        replace('scene registers', 39, item('scene registers', 170))
        replace('scene registers', 68, var('s3k_saved_timer'))
        replace('scene registers', 104, var('s3k_saved_priority'))
        replace('scene registers', 105, var('s3k_saved_number'))
    with else_():
        with if_(eq(var('campaign zone'), num(1))):
            with if_(eq(var('campaign act index'), num(1))):
                set_('pushed rock x', item('obj_x', 185))
                set_('pushed rock y', item('obj_y', 185))
                set_('pushed rock range', item('obj_range', 185))
            call('copy active collision and placement fields')
            with if_(eq(var('campaign act index'), num(1))):
                replace('obj_x', 185, var('pushed rock x'))
                replace('obj_y', 185, var('pushed rock y'))
                replace('obj_range', 185, var('pushed rock range'))
        with if_(gt(var('campaign zone'), 1)):
            call('reset zone terrain on respawn')
    with if_(contains('match campaign zone choices', var('campaign zone'))):
        set_('s3k_act_shown', var('s3k_saved_shown'))
        set_('s3k_display_act', var('s3k_saved_shown'))
        replace('scene registers', 56, item('scene registers', 171))
        replace('scene registers', 49, item('scene registers', 172))
        replace('water_surface', 1, item('scene registers', 172))
        with if_(eq(var('campaign zone'), num(1))):
            clear('campaign sparkle rows')
            clear('campaign attracted rows')
            call('run 2 stored routines %s %s', text(73822), text(17189))
            set_('s3k_water_visual_y', item('scene registers', 172))
            replace('scene registers', 167, var('s3k_saved_water_latch'))
            replace('scene registers', 165, num(-1320))
    with if_(gt(var('campaign zone'), 1)):
        call('restore zone checkpoint state')
    with if_(eq(var('campaign act index'), num(2))):
        replace('scene registers', 64, num(0))
        replace('scene registers', 54, num(240))
        replace('scene registers', 55, num(18144))
        replace('scene registers', 181, num(0))
    call('s3k air stage reset')
    with if_(eq(var('campaign act index'), num(8))):
        call('run code at %s', 115825)
        set_('cnz_light_fx', num(0))
    call('reset Hydrocity bridges')
    call('run code at %s', 145604)
    call('physics reset')
    call('run act %s at %s', 6, 112513)
    call('respawn Hydrocity tension bridges')
    note(
        'On respawn, clear the tree rider, climb distance, pose, opening progress, completion flag, driver and '
        'visible frame.',
        at=(7980, 209292),
        size=(290, 110),
        minimized=True,
    )
    with if_(eq(var('archive act'), num(1))):
        replace('simulation registers', 210, 0)
        replace('simulation registers', 212, 0)
        replace('simulation registers', 214, 0)
        replace('simulation registers', 215, 0)
        replace('simulation registers', 216, 0)
        replace('simulation registers', 217, 0)
        replace('simulation registers', 218, 0)
    set_('s3k_collision_plane', item('scene registers', 19))
    replace('scene registers', 103, item('scene registers', 104))
    set_('s3k_timer_ticks', floor(item('scene registers', 68) / 60) * 60 - 1)
    with if_(lt(var('s3k_timer_ticks'), 0)):
        set_('s3k_timer_ticks', num(0))
    set_('invulnerable_ticks', num(60))
    replace('scene registers', 12, item('scene registers', 12) + 1)
    set_('obj_standing', num(0))
    call('run 2 stored routines %s %s', text(145344), text(141991))
    call('run code at %s', 141049)
    set_('lbz_grapple_row', item('simulation registers', 868))
    call('run 2 stored routines %s %s', text(140037), text(138385))
    call('run code at %s', 135692)
    call('when %s = %s run code at %s', var('campaign zone'), text(6), text(119687))
    replace('simulation registers', 3, num(-1))
    with if_(gt(var('campaign zone'), 1)):
        call('clear zone respawn queues')
    call('init path sides')
    call('s3k scattered ring reset')
    note('Restore LBZ cup and tube elevators to home layout on retry.', at=(7980, 210748), size=(300, 72), minimized=True)
    call('run code at %s', 143172)
    call('run code at %s and read the elevator rider', text(149716))
    call('run 2 stored routines %s %s', text(111680), text(101806))
    call('run code at %s', 96450)
    broadcast_and_wait('audio_stop')
    broadcast('campaign music')
    call('reset icecap hazards')
    call('run code at %s', 149137)


@actor.define('open campaign selector', at=(9937, 205936))
def open_campaign_selector():
    set_('campaign phase', 'select')
    with if_(eq(var('mode'), 'play')):
        set_('mix_saved_override', var('s3k_music_override'))
        set_('mode', 'pause')
    set_('s3k_music_override', '')
    broadcast('audio_update')
    set_('campaign menu pick', var('campaign act index'))
    call('show campaign selector prompt')


@actor.define('read campaign code', at=(11781, 205936))
def read_campaign_code():
    clear('s3k_code_entry')
    set_('campaign code result', num('1'))
    set_('s3k_code_k', num('1'))
    with repeat(8):
        set_(
            'cached 1',
            index_of('campaign code alphabet', letter_of(var('s3k_code_k'), var('campaign code text'))),
        )
        replace('scene registers', 80, var('cached 1'))
        with if_(lt(var('cached 1'), 1)):
            set_('campaign code result', num(0))
        append('s3k_code_entry', var('cached 1'))
        change('s3k_code_k', 1)
    call('decode source zone code')
    set_('campaign code issuer', var('s3k_code_n') % 32)
    with if_(and_(eq(var('campaign code result'), num(1)), eq(length_of(var('campaign code text')), num(8)))):
        with if_(
            and_(contains('match s3k_code_ok choices', var('s3k_code_ok')), lt(var('campaign code issuer'), 5)),
        ):
            set_('s3k_code_ok', num('1'))
            set_('lives', item('scene registers', 81))
            replace('scene registers', 78, var('s3k_code_e'))
            replace('scene registers', 61, item('scene registers', 82) * 10000)
            set_('s3k_zone_emerald', num(0))
            note(
                'Reset spent giant rings when the destination act finishes loading.',
                at=(12860, 207084),
                size=(320, 110),
                minimized=True,
            )
            replace('simulation registers', 1071, num(-1))
            set_('s3k_emerald_count', num(0))
            set_('s3k_code_k', item('scene registers', 78))
            with repeat(7):
                change('s3k_emerald_count', var('s3k_code_k') % 2)
                set_('s3k_code_k', floor(var('s3k_code_k') / 2))
            set_('s3k_next_life', (floor(item('scene registers', 61) / 50000) + 1) * 50000)
            set_('campaign entry request', var('campaign code issuer') * 2 + 3)
    with else_():
        set_('s3k_code_ok', num(0))


@actor.define('finish current campaign act', warp=False, at=(13863, 205936))
def finish_current_campaign_act():
    with if_(and_(eq(var('s3k_act'), num(2)), eq(var('s3k_act_shown'), num(1)))):
        call('relabel second campaign act')
    with elif_(eq(var('campaign act index'), num(12))):
        set_('campaign phase', 'complete')
        set_('mode', 'clear')
        call('when %s = %s run code at %s', item('scene registers', 79), text(''), text(1044))
        show()
        say(item('scene registers', 79))
        broadcast('audio_stop')
    with else_():
        change('campaign act index', 1)
        call('enter selected campaign act')


@actor.define(
    'run one physics tick',
    warp=False,
    at=(3923, 64),
    note=Note(
        'Poll real keys before the board masks logical buttons. A player hold after movement suppresses contacts '
        'for that tick.',
        at=(5189, 64),
        size=(310, 100),
        minimized=True,
    ),
)
def run_one_physics_tick():  # noqa: PLR0915
    call('s3k input poll')
    with if_(and_(eq(var('campaign zone'), num(1)), eq(item('scene registers', 71), num(1)))):
        call('physics record input')
    call('run code at %s', 2848)
    with if_(and_(eq(var('campaign act index'), num(2)), eq(item('scene registers', 71), num(1)))):
        call('run code at %s', 2856)
        set_('facing', num('1'))
    call('run act hook %s', 3)
    call('run 2 stored routines %s %s', text(1118), text(115654))
    call('step Island ship autoscroll')
    call('physics sample input')
    call('refresh placement window')
    replace('scene registers', 156, num(0))
    replace('scene registers', 53, var('deaths'))
    with if_(gt(var('obj_invincibility_ticks'), 0)):
        change('obj_invincibility_ticks', -1)
    call('run code at %s', 27278)
    call('s3k scattered ring motion')
    call('run 2 stored routines %s %s', text(27474), text(27375))
    call('run code at %s', 7)
    call('run act %s at %s', '1', 2869)
    call('run code at %s', 3066)
    call('run act %s at %s', 9, 3366)
    call('run code at %s', 7059)
    set_('Island vine before', item('simulation registers', 77))
    call('traversal move and ride')
    call('run 2 stored routines %s %s', text(8731), text(11319))
    call('step Marble Garden bridge re-entry')
    call('run 2 stored routines %s %s', text(104728), text(12009))
    note(
        'Step Marble Garden archer arrows, aim eyes, and hit sparkles right after head-trigger motion so newly '
        'fired arrows move on the launch tick, and reset far untriggered statues.',
        at=(4760, 1684),
        size=(340, 110),
        minimized=True,
    )
    call('run code at %s', 149286)
    call('run act %s at %s', 4, 12686)
    call('run 2 stored routines %s %s', text(13467), text(17538))
    call('step Carnival Night doors and platforms')
    note(
        'Ride the Carnival Night wire cages and spiral tubes. A cage turns Sonic 4 of 256 steps each tick until he '
        'jumps or reaches its open end. A tube spins him down, then the ring count picks his exit.',
        at=(4760, 1876),
        size=(320, 120),
        minimized=True,
    )
    with if_(and_(eq(var('campaign zone'), num(4)), eq(var('s3k_dead'), num(0)))):
        call('run code at %s', 151502)
    note(
        'After the Act 2 tally, give Sonic control again. Standing on the last cannon pulls him in. The ending '
        'aims and fires it, and leaving the top of the screen starts IceCap.',
        at=(4760, 2020),
        size=(320, 110),
        minimized=True,
    )
    with if_(and_(eq(var('campaign act index'), num(8)), eq(var('s3k_dead'), num(0)))):
        call('run code at %s', 145351)
    note(
        'Run the five ordinary Carnival Night cannons. Landing on one pulls Sonic in, the barrel sweeps, and jump '
        'fires him the way it points.',
        at=(4760, 2164),
        size=(320, 120),
        minimized=True,
    )
    call('when %s = %s run code at %s', var('campaign zone'), text(4), text(151999))
    call('run act %s at %s', 11, 17622)
    set_('ride control owned', item('scene registers', 156))
    call('tick Island debris cooldowns')
    call('run code at %s', 17786)
    call('run act %s at %s', 12, 22500)
    call('run act %s at %s', 4, 31642)
    call('run 2 stored routines %s %s', text(32751), text(37875))
    call('step Act 2 ending')
    with if_(eq(var('campaign act index'), num(2))):
        call('step flipping bridges')
    call('run act %s at %s', 3, 40476)
    call('run act %s at %s', 5, 41962)
    call('step Marble Garden mud and tunnelbots')
    call('run act hook %s', 4)
    call('run code at %s', 96175)
    call('run act %s at %s', 11, 59172)
    call('run 2 stored routines %s %s', text(136744), text(130085))
    call('reload Island collapse ledges')
    call('run code at %s', 59718)
    call('step campaign spikes')
    call('when %s = %s run code at %s', var('campaign zone'), text(4), text(132868))
    call('step AIZ2 drain walls')
    note('Step LBZ cup/tube motion and anchored rider carry or release.', at=(4760, 3308), size=(300, 72), minimized=True)
    call('run code at %s and read the elevator rider', text(143268))
    call('when %s = %s run code at %s', var('campaign act index'), text(4), text(102973))
    note(
        'Pre-physics LBZ tick: explode hit triggers (type 4 + sfx_break), swing linked bridge leaves, and drive '
        'Act 1 smashing pillars with rider carry.',
        at=(4760, 3404),
        size=(280, 72),
        minimized=True,
    )
    call('run code at %s', 101903)
    note(
        'Tick Launch Base flame-thrower 128-frame bursts and Act 2 gate-laser drops with source SFX cues.',
        at=(4760, 3500),
        size=(320, 96),
        minimized=True,
    )
    call('run code at %s', 150065)
    call('step icecap hazards')
    call('step Angel Island cycling')
    call('step Hydrocity bridges')
    call('when %s = %s run code at %s', var('campaign zone'), text(6), text(118759))
    call('run code at %s', 27038)
    note('Admit active platform-ready LBZ elevators to obj_platforms.', at=(4760, 3740), size=(300, 72), minimized=True)
    call('run code at %s', 144363)
    call('run code at %s', 115488)
    call('run act %s at %s', 6, 112296)
    note(
        'Admit active nearby LBZ bridge leaves and Act 1 smashing pillars to obj_platforms without duplicates.',
        at=(4760, 3828),
        size=(280, 72),
        minimized=True,
    )
    call('run code at %s', 102000)
    note(
        'AIZ1/2 waterfall falling logs + splashes (obj_platforms, obj_dy carry, sfx_waterfall_splash) and AIZ2 '
        'spiked logs (bob, idle/spin); drawn after qM, hurt-checked after t-a, reset on entry/retry.',
        at=(4760, 3916),
        size=(340, 96),
    )
    call('run code at %s', text(97530))
    note(
        'Admit active IceCap path-platforms (e.g. Act 1 row 577 past x=23040) to obj_platforms when absent.',
        at=(4760, 4028),
        size=(340, 104),
        minimized=True,
    )
    call('run code at %s', 93552)
    with if_(eq(var('campaign act index'), num(1))):
        call('register Act 1 transition floor')
    call('step Angel Island log bridges')
    note(
        'Step Hydrocity Act 2 twisting-loop rides via deployed PC 27907 with disjoint owner and hurt guards.',
        at=(4760, 4228),
        size=(320, 76),
        minimized=True,
    )
    call('run code at %s', 142015)
    call('run code at %s', 141173)
    note(
        'Step non-plug Launch Base automatic-tunnel routes with disjoint owner guards and clean outlet release.',
        at=(4760, 4328),
        size=(320, 76),
        minimized=True,
    )
    call('run code at %s', 138427)
    note(
        'Sync LBZ2 pipe-tunnel ownership with obj_tunnel so hurt or kill aborts the duct ride cleanly.',
        at=(4760, 4428),
        size=(320, 76),
        minimized=True,
    )
    call('run code at %s', 135644)
    call('step Island scenery')
    note(
        'Step all 22 IceCap freezers, mist, shards, and carried freeze-shell flight with 3-jump breakout or '
        '128-tick timeout damage. Yields cleanly if another carrier owns Sonic.',
        at=(4760, 4528),
        size=(340, 110),
        minimized=True,
    )
    call('when %s = %s run code at %s', var('campaign zone'), text(5), text(149062))
    note(
        'Form and spin the giant rings. Holding one freezes Sonic for 221 ticks and plays the emerald jingle.',
        at=(5160, 4500),
        size=(320, 110),
        minimized=True,
    )
    call('run code at %s', 152395)
    set_('s3k_ring_hold', item('simulation registers', 1061))
    with if_(eq(item('scene registers', 156), num(0))):
        with if_(eq(var('s3k_dead'), num(0))):
            with if_(
                or_(
                    or_(eq(var('campaign act index'), num(2)), eq(var('campaign act index'), num(10))),
                    and_(eq(var('campaign act index'), num(3)), gt(item('scene registers', 140), 0)),
                ),
            ):
                set_('obj_controlled', num(0))
            call('physics tick')
        with elif_(lt(var('s3k_dead'), 0)):
            call('s3k air sink')
        with else_():
            call('s3k dead tick')
    with if_(and_(eq(var('campaign zone'), num(1)), gt(var('Island vine before'), 0))):
        call('physics record input')
        set_('Island vine before', item('simulation registers', 77))
    call('push Angel Island hidden player')
    call('run act %s at %s', 9, 3415)
    call('run code at %s', 4195)
    call('run act %s at %s', 12, 22551)
    call('run code at %s', 127789)
    call('run act hook %s', 5)
    call('step Marble Garden pieces')
    note(
        'MGZ2 quake events (act 6): 3 quake sites + drill requests, 23-step chunk 177/234 collision writes + '
        'x>=$2A00 reset, post-camera shake tick, drawn shake offset, and same-act respawn reset (preserving boss & '
        'rising floor).',
        at=(4760, 5748),
        size=(360, 140),
    )
    call('run code at %s', 110953)
    call('run act %s at %s', 7, 49008)
    with if_(eq(var('campaign act index'), num(7))):
        call('run code at %s', 115563)
        set_('CNZ floor mask', item('value stack', text('last')))
        remove('value stack', 'last')
    call('run act %s at %s', 8, 51973)
    call('run code at %s', 61325)
    call('run act %s at %s', 10, 61351)
    call('run code at %s', 27681)
    call('refresh placement window')
    call('run code at %s', 139495)
    with if_(
        and_(
            and_(
                and_(eq(var('s3k_player_hold'), num(0)), eq(var('s3k_dead'), num(0))),
                or_(lt(var('campaign zone'), 6), eq(item('scene registers', 127), num(0))),
            ),
            eq(var('s3k_ring_hold'), num(0)),
        ),
    ):
        call('run 2 stored routines %s %s', text(3027), text(7367))
        call('touch AIZ2 drain buttons')
        call('reset Angel Island vine grab')
        call('run 2 stored routines %s %s', text(9989), text(11789))
        call('run 2 stored routines %s %s', text(12458), text(149472))
        call('run act %s at %s', 4, 12868)
        call('run 2 stored routines %s %s', text(14466), text(17560))
        call('check Carnival Night trapdoors')
        note(
            'On a giant wheel, keep Sonic between 4 and 15 pixels a tick to the right and make his feet stick.',
            at=(4760, 6828),
            size=(320, 120),
            minimized=True,
        )
        call('when %s = %s run code at %s', var('campaign zone'), text(4), text(152149))
        call('run code at %s', 18162)
        call('run act %s at %s', 12, 22599)
        call('run code at %s', 142278)
        note(
            'Handle LBZ player-launcher and spin-launcher contacts, guarded disjoint from elevators, grapples, and '
            'tunnels.',
            at=(4760, 7020),
            size=(320, 76),
            minimized=True,
        )
        call('run code at %s', 139508)
        call('run 2 stored routines %s %s', text(138718), text(135632))
        call('run act hook %s', '1')
        call('touch Marble Garden tunnelbots')
        call('run act hook %s', 2)
        call('run code at %s', 95967)
        call('check icecap hazard contacts')
        note(
            'Capture vulnerable Sonic inside an active IceCap freezer mist cloud.',
            at=(4760, 7356),
            size=(340, 110),
            minimized=True,
        )
        call('when %s = %s run code at %s', var('campaign zone'), text(5), text(149067))
        call('run act %s at %s', 11, 59273)
        call('run 4 stored routines %s %s %s %s', text(137549), text(130141), text(59993), text(141486))
        call('when %s = %s run code at %s', var('campaign zone'), text(4), text(134365))
        call('step Angel Island twisted ramps')
        note('Board free Sonic onto LBZ cup-elevator or tube-elevator.', at=(4760, 7596), size=(300, 72), minimized=True)
        call('run code at %s and read the elevator rider', text(144450))
        note(
            'Ride the Launch Base rolling drums. Their angle advances 2 of 256 steps each tick and stays with '
            'Sonic between neighboring drums. Walking off the end or jumping lets go.',
            at=(4760, 7692),
            size=(320, 120),
            minimized=True,
        )
        with if_(eq(var('campaign zone'), num(6))):
            call('run code at %s', 145232)
            with if_(eq(var('obj_ax'), num(1))):
                call('s3k air landing')
                set_('grounded', num('1'))
                with if_(eq(var('ground_speed'), num(0))):
                    set_('ground_speed', num('0.00390625'))
        note(
            'Record Touch_NoInstaShield contact on LBZ exploding triggers for next-tick rolling validation.',
            at=(4760, 8100),
            size=(280, 72),
            minimized=True,
        )
        call('run code at %s', 102131)
        note(
            'Check Launch Base flame-jet (fire-shield immune) and gate-laser-front damage boxes.',
            at=(5320, 8196),
            size=(320, 96),
            minimized=True,
        )
        call('run code at %s', 150231)
        with if_(eq(var('s3k_dead'), num(0))):
            call('run 2 stored routines %s %s', text(27488), text(27102))
            with if_(
                and_(
                    and_(gt(var('spike hit'), 0), not_(eq(var('campaign zone'), num(4)))),
                    eq(var('deaths'), item('scene registers', 53)),
                ),
            ):
                replace('scene registers', 17, item('obj_x', var('spike hit')))
                call('physics damage')
            call('run code at %s', text(97611))
            with if_(gt(var('obj_ax'), 0)):
                call('physics damage')
    note(
        'The first giant ring in a zone gives its emerald. Later ones give 50 rings.',
        at=(4760, 8764),
        size=(320, 110),
        minimized=True,
    )
    call('run code at %s', 152778)
    set_('s3k_ring_hold', item('simulation registers', 1061))
    change('s3k_emerald_count', item('simulation registers', 1062))
    call('run code at %s', 128129)
    note(
        "Step Hydrocity Act 1 conveyor spikes (2 px/tick runs, 24 px end arcs, touch hazard) and both acts' floor "
        'bubblers with rising breathable bubbles that refill air and play sfx_air_bubble.',
        at=(4760, 8956),
        size=(360, 110),
        minimized=True,
    )
    call('when %s = %s run code at %s', var('campaign zone'), text(2), text(146793))
    call('sync ride control')
    replace('scene registers', 7, num(0))
    call('s3k player pose update')
    call('s3k look tick')
    call('s3k air tick')
    call('s3k air bubbles')
    call('s3k progress tick')
    change('stage_ticks', 1)
    replace('scene registers', 52, item('scene registers', 52) + 1)
    call('run 2 stored routines %s %s', text(26903), text(27583))
    with if_(
        and_(eq(var('s3k_transition_state'), num(3)), contains('match campaign zone choices', var('campaign zone'))),
    ):
        change('s3k_transition_ticks', 1)
        with if_(gt(var('s3k_transition_ticks'), 120)):
            set_('s3k_transition_state', num(0))
            set_('s3k_transition_ticks', num(0))
            with if_(eq(var('campaign zone'), num(1))):
                replace('scene registers', 64, num('1'))
    call('run act %s at %s', 4, 13051)
    call('step Hydrocity Knuckles cutscene')
    call('run act hook %s', 6)
    with if_(eq(var('campaign act index'), num(2))):
        call('step Island act 2 exit')
    call('run act hook %s', 7)
    with if_(eq(var('campaign act index'), num(8))):
        call('run code at %s', 115919)
        set_('cnz_light_fx', item('obj_contact_tick', 515))
    call('run act hook %s', 8)
    with if_(eq(var('s3k_dead'), num(0))):
        with if_(eq(var('campaign act index'), num(2))):
            call('step Island ship camera')
        with else_():
            call('camera tick')
    with else_():
        call('run code at %s', '1')
    call('run code at %s', 130468)
    call('tick Marble Garden shake and drift')
    call('run code at %s', 111633)
    call('ease Act 2 ending bottom bound')
    call('run 2 stored routines %s %s', text(2900), text(4209))
    call('run act %s at %s', 12, 23409)
    call('run code at %s', 61341)
    with if_(gt(var('s3k_over'), 0)):
        set_('confirm_edge', item('scene registers', 10))
        call('s3k over tick')
        with if_(eq(var('mode'), 'title')):
            set_('lives', num(3))
            replace('scene registers', 61, num(0))
            replace('scene registers', 78, num(0))
            set_('s3k_emerald_count', num(0))
            set_('s3k_next_life', num(50000))
            set_('campaign act index', num('1'))
            call('open campaign selector')
    set_('menu_x_prev', var('s3k_held_boost'))
    set_('enter_prev', key_pressed('enter'))
    call('run code at %s', 27540)
    with if_(
        and_(
            eq(item('scene registers', 159), num(1)),
            contains('match campaign act index choices', var('campaign act index')),
        ),
    ):
        call('swap active map under play')
    with if_(
        and_(
            eq(item('scene registers', 160), num(1)),
            and_(eq(var('s3k_act'), num(2)), eq(var('s3k_act_shown'), num(1))),
        ),
    ):
        call('relabel second campaign act')
    with if_(eq(item('scene registers', 158), num(1))):
        call('finish current campaign act')


@actor.define(
    'draw current campaign frame',
    warp=False,
    at=(14900, 205936),
    note=Note(
        'The foreground message follows Sonic’s child draw messages. The final draw message removes camera shake.',
        at=(15798, 205936),
        size=(310, 100),
        minimized=True,
    ),
)
def draw_current_campaign_frame():  # noqa: PLR0915
    call('run 4 stored routines %s %s %s %s', text(26853), text(2912), text(3200), text(4035))
    call('prepare CNZ2 story draw')
    call('run 4 stored routines %s %s %s %s', text(7250), text(8253), text(8627), text(10855))
    call('queue icecap hazard art')
    call('when %s = %s run code at %s', var('campaign zone'), text(5), text(149133))
    call('run 4 stored routines %s %s %s %s', text(11285), text(11983), text(12661), text(13283))
    call('run code at %s', 111665)
    note(
        'Keep Sonic and the platform in the last picture. The real camera returns after the frame is drawn.',
        at=(15980, 206365),
        size=(360, 130),
    )
    with if_(
        and_(eq(var('campaign act index') * item('scene registers', 360), num(12)), gt(var('camera_y'), -1692)),
    ):
        replace('simulation registers', 165, var('camera_y') - -1692)
        set_('camera_y', num(-1692))
    call('run 2 stored routines %s %s', text(13302), text(13334))
    call('run code at %s', 105169)
    call('queue campaign spikes')
    note(
        'Queue visible LBZ cup/tube elevator sprites onto Object and story stamps.',
        at=(15980, 206718),
        size=(300, 72),
        minimized=True,
    )
    call('run code at %s', 144710)
    note(
        'Queue visible LBZ triggers, bridge leaves, and Act 1 smashing pillars with live Act 2 wet/dry art.',
        at=(15980, 206814),
        size=(280, 72),
        minimized=True,
    )
    call('run code at %s', 102186)
    call('draw Hydrocity bridges')
    call('run code at %s', 17579)
    call('run act %s at %s', 12, 23433)
    call('when %s = %s run code at %s', var('campaign zone'), text(6), text(119471))
    call('run 2 stored routines %s %s', text(26543), text(31460))
    call('run act %s at %s', 6, 59415)
    call('publish Marble Garden frame 2 walls')
    call('run act %s at %s', 6, 112627)
    call('run 2 stored routines %s %s', text(59680), text(74023))
    call('draw Carnival Night doors and platforms')
    call('run code at %s', 152984)
    note(
        'Queue Hydrocity conveyor spikes (behind Sonic) and floor bubblers with rising bubbles (in front of Sonic) '
        'after the shared Island pose queues are cleared.',
        at=(15980, 207343),
        size=(360, 110),
        minimized=True,
    )
    call('when %s = %s run code at %s', var('campaign zone'), text(2), text(147256))
    call('run code at %s', text(97916))
    call('draw Angel Island log bridges')
    call('draw Angel Island cycling')
    call('publish AIZ2 drain poses')
    call('run 2 stored routines %s %s', text(141653), text(137595))
    call('run code at %s', 132453)
    call('draw Marble Garden tunnelbots')
    call('run code at %s', 149518)
    call('when %s = %s run code at %s', var('campaign act index'), text(4), text(103767))
    erase_all()
    set_('s3k_view_x', var('camera_x'))
    set_('s3k_view_y', var('camera_y'))
    note('Boost onset clock (+2 ticks/30fps frame) for flash & rings.', at=(15980, 207968), size=(300, 84), minimized=True)
    with if_(lt(var('s3k_boost_fx_age'), 99)):
        change('s3k_boost_fx_age', 2)
    with if_(or_(eq(var('boost_active'), num(1)), gt(var('air_boost_ticks'), 0))):
        with if_(eq(var('boost fx was'), num(0))):
            set_('s3k_boost_fx_age', num(0))
            set_('boost fx was', num('1'))
    with else_():
        set_('boost fx was', num(0))
    call('publish Island rocks')
    call('run code at %s', 139838)
    call('when %s = %s run code at %s', var('campaign zone'), text(4), text(135536))
    call('publish LBZ breakables')
    note(
        'Queue visible Launch Base nozzles, jets, and gate-laser halves; gate-laser-front stamps in front of Sonic.',
        at=(15980, 208657),
        size=(320, 96),
        minimized=True,
    )
    call('run code at %s', 150541)
    set_('Island tree opening', item('simulation registers', 218) * eq(var('archive act'), num(1)))
    broadcast('hud_update')
    note(
        'Queue IceCap Act 1/2 BG stamps into IceCap sky draw before background_render (VM PC 92809, regs 563..579, '
        'field 1901).',
        at=(15980, 208818),
        size=(360, 115),
        minimized=True,
    )
    with if_(eq(var('campaign zone'), num(5))):
        clear('IceCap sky draw')
        replace('simulation registers', 563, var('icz_act2_seam_palette'))
        call('run code at %s', 92809)
    broadcast('background_render')
    with if_(eq(var('campaign zone'), num(2))):
        broadcast('water_surface_render')
    broadcast('zone_back_render')
    broadcast('terrain_low_render')
    with if_(not_(eq(var('campaign zone'), num(1)))):
        broadcast('zone_mid_render')
    with if_(eq(var('campaign zone'), num(2))):
        broadcast('wall_render')
    call('run code at %s', 96344)
    broadcast('objects_render')
    with if_(eq(var('campaign act index'), num(2))):
        call('draw flipping bridges')
    broadcast('stamp Island low back')
    with if_(and_(eq(var('campaign zone'), num(1)), eq(item('scene registers', 103), num(1)))):
        broadcast('stamp Island low front')
        broadcast('zone_mid_render')
        broadcast('terrain_high_render')
        broadcast('stamp Island high back')
    note(
        'Beyond Angel Island (zones 2-6), swap terrain_high_render ahead of sonic_render when scene registers[103] '
        '(s3k_player_priority) is 1, and skip the late send in campaign foreground. Island fire/mid/high ordering, '
        'zone overlays, water, and HUD stay untouched.',
        at=(15980, 210180),
        size=(360, 145),
        minimized=True,
    )
    with if_(and_(not_(eq(var('campaign zone'), num(1))), eq(item('scene registers', 103), num(1)))):
        broadcast('terrain_high_render')
    broadcast('sonic_render')
    with if_(not_(eq(var('campaign zone'), num(1)))):
        broadcast('stamp Island low front')
    broadcast('campaign foreground')


@actor.define(
    'campaign clock frame',
    warp=False,
    at=(2557, 64),
    note=Note(
        'Two movement ticks feed one draw. Only the active simulation clone owns this clock.',
        at=(3134, 64),
        size=(310, 100),
        minimized=True,
    ),
)
def campaign_clock_frame():
    call('apply pause menu action')
    with if_(gt(var('campaign entry request'), 0)):
        set_('campaign act index', var('campaign entry request'))
        set_('campaign entry request', num(0))
        call('enter selected campaign act')
    call('step campaign pause')
    with if_(eq(var('campaign phase'), 'play')):
        call('run one physics tick')
        with if_(eq(var('campaign phase'), 'play')):
            call('run one physics tick')
        call('draw current campaign frame')


@actor.define('enter campaign act systems', at=(44700, 1292))
def enter_campaign_act_systems():
    call('enter Angel Island opening')
    call('run 4 stored routines %s %s %s %s', text(3257), text(4151), text(5407), text(8430))
    call('run 2 stored routines %s %s', text(8672), text(11304))
    call('run code at %s', 12002)
    call('route start Hydrocity wall')
    call('run 4 stored routines %s %s %s %s', text(13446), text(17507), text(17581), text(18143))
    call('run act %s at %s', 12, 21733)
    call('run act %s at %s', 4, 31631)
    with if_(eq(var('campaign act index'), num(4))):
        set_('hcz tension phase', num(0))
        call('run code at %s', text(102401))
    call('run act %s at %s', '1', 32743)
    call('run act %s at %s', 2, 37867)
    with if_(eq(var('campaign act index'), num(2))):
        replace('scene registers', 504, num(0))
    call('run act %s at %s', 3, 40468)
    call('run act %s at %s', 5, 41954)
    call('enter Marble Garden mud and tunnelbots')
    call('run act %s at %s', 6, 45594)
    call('reset Marble Garden walls and bridges')
    call('run act %s at %s', 7, 48925)
    call('run act %s at %s', 8, 51894)
    call('IceCap arenas enter')
    call('run act %s at %s', 11, 59163)
    call('init icecap hazards')
    call('run 2 stored routines %s %s', text(149137), text(73822))
    call('run code at %s', 145344)
    note('Scan and reset LBZ cup and tube elevators on act entry.', at=(45360, 2760), size=(300, 72), minimized=True)
    call('run code at %s', 143122)
    note(
        'Reset Launch Base flame-throwers and gate-lasers on act entry, handoff, and checkpoint respawn.',
        at=(45360, 2856),
        size=(320, 96),
        minimized=True,
    )
    call('run code at %s and read the elevator rider', text(149716))
    call('run 2 stored routines %s %s', text(141853), text(140942))
    set_('lbz_grapple_row', item('simulation registers', 868))
    call('run 2 stored routines %s %s', text(140037), text(138205))
    call('run code at %s', 126434)
    note(
        'Reset LBZ switch bits (bridge cooldown), triggers, leaves, and Act 1 smashing pillars.',
        at=(45360, 3048),
        size=(280, 72),
        minimized=True,
    )
    call('run code at %s', 101806)
    call('reset Hydrocity bridges')
    call('run 2 stored routines %s %s', text(145604), text(98056))
    call('run code at %s', 153121)
    set_('s3k_ring_hold', num(0))


@actor.define('show campaign selector prompt', at=(46900, 1800))
def show_campaign_selector_prompt():
    say('')
    hide()
    broadcast('refresh campaign menu')


@actor.define('sync pause resume inputs', at=(49300, 1996))
def sync_pause_resume_inputs():
    call('s3k keys apply')
    call('s3k input poll')
    call('physics record input')
    set_('menu_x_prev', var('s3k_held_boost'))
    set_('enter_prev', key_pressed(join('enter', '')))


@actor.define(
    'apply pause menu action',
    at=(49300, 3096),
    note=Note(
        'Apply resume/keys/restart; restart costs 1 life (Game Over at 0) and reloads displayed act '
        '2*(zone-1)+s3k_act_shown while preserving score/emeralds.',
        at=(49860, 3096),
        size=(320, 84),
        minimized=True,
    ),
)
def apply_pause_menu_action():
    with if_(not_(eq(var('pause_action'), num(0)))):
        with if_(eq(var('pause_action'), num(1))):
            call('sync pause resume inputs')
            set_('mode', 'play')
            set_('campaign phase', 'play')
            broadcast('audio_update')
        with elif_(eq(var('pause_action'), num(2))):
            set_('pause_screen', num(0))
            change('lives', -1)
            with if_(lt(var('lives'), 1)):
                set_('lives', num(0))
                set_('mode', 'play')
                set_('campaign phase', 'play')
                call('s3k kill clear')
                set_('s3k_player_hold', num(0))
                set_('s3k_transition_state', num(0))
                set_('s3k_transition_lock', num(0))
                set_('s3k_music_override', '')
                replace('scene registers', 71, num(0))
                replace('scene registers', 202, num(0))
                replace('scene registers', 178, num(0))
                replace('scene registers', 460, num(0))
                replace('scene registers', 69, num(0))
                replace('scene registers', 158, num(0))
                replace('scene registers', 159, num(0))
                replace('scene registers', 160, num(0))
                replace('scene registers', 157, num(0))
                set_('s3k_dead', num(2))
                set_('s3k_over', num(1))
                call('s3k over start')
                broadcast('audio_update')
                call('sync pause resume inputs')
            with else_():
                broadcast('audio_stop')
                set_('s3k_music_override', '')
                replace('scene registers', 158, num(0))
                set_('mode', 'play')
                set_('campaign phase', 'enter')
                set_('campaign entry request', 2 * (var('campaign zone') - 1) + var('s3k_act_shown'))
        with elif_(eq(var('pause_action'), num(3))):
            call('return to title')
        with else_():
            call('s3k keys apply')
        set_('pause_action', num(0))


@actor.define(
    'step campaign pause',
    at=(49300, 6984),
    note=Note(
        'Own Enter only in play phase (alive, not over); paused phase freezes physics/clock and hides front HUD '
        'sprites.',
        at=(49860, 6984),
        size=(320, 84),
        minimized=True,
    ),
)
def step_campaign_pause():
    with if_(eq(var('campaign phase'), 'paused')):
        broadcast('pause tick')
        broadcast('audio_update')
    with elif_(
        and_(
            and_(
                and_(
                    and_(
                        and_(eq(var('campaign phase'), 'play'), eq(var('mode'), 'play')),
                        eq(var('s3k_dead'), num(0)),
                    ),
                    eq(var('s3k_over'), num(0)),
                ),
                key_pressed(join('enter', '')),
            ),
            not_(eq(var('enter_prev'), num(1))),
        ),
    ):
        set_('campaign phase', 'paused')
        set_('mode', 'pause')
        set_('pause_row', num(1))
        set_('pause_screen', num(0))
        set_('enter_prev', num(1))
        broadcast('pause open')
        broadcast('media front HUD')
        broadcast('audio_update')


@actor.define(
    'prompt campaign code',
    warp=False,
    at=(51800, 80),
    note=Note(
        'Shared code prompt for Title and Selector; restores menu return phase on invalid or cancelled entry.',
        at=(52360, 80),
        size=(300, 80),
        minimized=True,
    ),
)
def prompt_campaign_code():
    set_('menu return phase', var('campaign phase'))
    with if_(eq(var('campaign phase'), 'title')):
        set_('title_row', num(3))
        broadcast('refresh campaign menu')
    set_('campaign phase', 'code')
    ask('Enter the eight-character zone code')
    set_('campaign code text', answer())
    call('read campaign code')
    with if_(gt(var('campaign entry request'), 0)):
        set_('campaign phase', 'enter')
    with else_():
        set_('campaign phase', var('menu return phase'))
    call('show campaign selector prompt')


@actor.define('step campaign menu %s %s', 'title delta', 'zone delta', at=(51800, 1656))
def step_campaign_menu():
    with if_(eq(var('campaign active clone'), num(1))):
        with if_(eq(var('campaign phase'), 'title')):
            set_('title_row', (var('title_row') + arg('title delta')) % 3 + 1)
            broadcast('refresh campaign menu')
        with else_():
            call('move the campaign menu by %s', arg('zone delta'))


@actor.define(
    'reset zone terrain on respawn',
    at=(54200, 1860),
    note=Note(
        'Reload zones 2-6 placement & layout fields on same-act death while preserving earned HCZ2 button and MGZ1 '
        'tunnelbot events.',
        at=(54760, 1860),
        size=(320, 96),
    ),
)
def reset_zone_terrain_on_respawn():
    call('run code at %s', 93068)
    call('copy active collision and placement fields')
    call('run code at %s', 93118)


@actor.define(
    'restore zone checkpoint state',
    at=(54200, 2620),
    note=Note(
        'Restore zones 2-6 checkpoint bounds, water, MGZ2 bg mode and LBZ1 tower/passage layout before physics '
        'reset.',
        at=(54760, 2620),
        size=(320, 96),
    ),
)
def restore_zone_checkpoint_state():
    set_('s3k_act_shown', var('s3k_saved_shown'))
    set_('s3k_display_act', var('s3k_saved_shown'))
    replace('water_surface', 1, item('scene registers', 172))
    call('run code at %s', 93223)


@actor.define(
    'clear zone respawn queues',
    at=(54200, 3516),
    note=Note(
        'Clear stale queues, fragments and cached solids on zones 2-6 death, re-run zone enter resets and rebuild '
        'checkpoint window.',
        at=(54760, 3516),
        size=(320, 96),
    ),
)
def clear_zone_respawn_queues():
    clear('campaign sparkle rows')
    call('run code at %s', 149605)
    clear('campaign attracted rows')
    clear('obj_slots')
    call('run code at %s', 93429)
    with if_(eq(var('campaign act index'), num(4))):
        call('route start Hydrocity wall')


@actor.define(
    'return to title',
    at=(64200, 80),
    note=Note(
        'Exit ends this run. Stop the level music and start a fresh title session with the chosen controls and '
        'sound settings.',
        at=(64760, 80),
        size=(320, 84),
        minimized=True,
    ),
)
def return_to_title():
    broadcast('audio_stop')
    erase_all()
    set_('campaign entry request', num(0))
    call('run shared campaign simulation steps')
    replace('scene registers', 158, num(0))
    set_('campaign menu pick', num(1))
    set_('pause_screen', num(0))
    set_('mode', 'title')
    set_('title_row', num('1'))
    set_('campaign phase', 'title')
    broadcast('refresh campaign menu')


@actor.define('run shared campaign simulation steps', at=(64200, 7200))
def run_shared_campaign_simulation_steps():
    set_('campaign act index', num('1'))
    replace('scene registers', 79, '')
    set_('lives', num(3))
    replace('scene registers', 61, num(0))
    set_('s3k_next_life', num(50000))
    replace('scene registers', 78, num(0))
    set_('s3k_emerald_count', num(0))


@actor.define(
    'move the campaign menu by %s',
    'steps',
    warp=False,
    at=(69200, 5160),
    note=Note(
        'Wraps around the twelve acts. Steps are one less than the distance because menu rows start at one.',
        at=(69760, 5160),
        size=(360, 150),
        minimized=True,
    ),
)
def move_the_campaign_menu_by():
    with if_(eq(var('campaign phase'), 'select')):
        set_('campaign menu pick', (var('campaign menu pick') + arg('steps')) % 12 + 1)
        call('show campaign selector prompt')
