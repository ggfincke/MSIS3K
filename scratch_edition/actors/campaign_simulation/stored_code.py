# scratch_edition/actors/campaign_simulation/stored_code.py
# campaign simulation custom blocks: the stored command interpreter and its tables

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import COUNTED_LIST_FIELDS, actor
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, broadcast, call, ceiling, change, clear, cos, elif_, else_, eq, floor, gt, if_,
    index_of, insert, item, join, length, length_of, letter_of, lt, mathop, not_, Note, note, num, or_, remove,
    repeat, repeat_until, replace, round_, set_, sin, sqrt, stop, text, var,
)

# variables pushed by stored field number 1-141, grouped by eight as the push branches select them
PUSHED_VARIABLES = (
    # group 1: fields 1-8
    'BG cue act', 'BG cue scene', 'air_boost_ticks', 'air_dash_ticks', 'aiz_fg1', 'aiz_intro_bg', 'aiz_piece_slot',
    'aiz_world_state',
    # group 2: fields 9-16
    'art loaded act', 'boost', 'boost_active', 'camera_native_x', 'camera_step', 'camera_x', 'camera_y',
    'campaign act index',
    # group 3: fields 17-24
    'campaign first spill', 'campaign wrap', 'campaign zone', 'collision_radius', 'deaths', 'environment_speed',
    'facing', 'ground_speed',
    # group 4: fields 25-32
    'grounded', 'homing_active', 'hurt_active', 'icz route avalanche', 'icz route gate opened', 'icz_act2_cave',
    'icz_entry_age', 'icz_entry_board_crash',
    # group 5: fields 33-40
    'icz_entry_board_launched', 'icz_entry_board_x', 'icz_entry_board_y', 'icz_entry_phase', 'icz_entry_ramp',
    'icz_entry_snow_offset', 'in_water', 'input_axis',
    # group 6: fields 41-48
    'invulnerable_ticks', 'launch_vx', 'lbz2_bg_mode', 'lbz_egg_swapped', 'lbz_elevator_rider', 'lbz_grapple_row',
    'lbz_intro', 'lbz_intro_pose',
    # group 7: fields 49-56
    'lives', 'mgz_button_y', 'mgz_capsule', 'mgz_capsule_x', 'mgz_collapse', 'mgz_tails', 'mgz_tails_carry', 'mgz_zoom',
    # group 8: fields 57-64
    'mgz_zoom_scale', 'mode', 'mode_active', 'obj_ax', 'obj_boss_controlled', 'obj_boss_defeated', 'obj_boss_started',
    'obj_controlled',
    # group 9: fields 65-72
    'obj_face_row', 'obj_i', 'obj_invincibility_ticks', 'obj_j', 'obj_platform_row', 'obj_player_dy',
    'obj_projectile_slot', 'obj_ring_ticks',
    # group 10: fields 73-80
    'obj_shield', 'obj_standing', 'opt_detail', 'opt_flash', 'player_x', 'player_y', 'previous_y',
    'result read Angel Island first encounter pre physics or',
    # group 11: fields 81-88
    'result read physics tick mathop', 'rings', 'rolling', 's3k_act', 's3k_act_shown', 's3k_air_left',
    's3k_camera_follow_y', 's3k_char',
    # group 12: fields 89-96
    's3k_code_n', 's3k_collision_plane', 's3k_dead', 's3k_display_act', 's3k_height_px', 's3k_held_boost',
    's3k_held_down', 's3k_held_jump',
    # group 13: fields 97-104
    's3k_intro_palette', 's3k_level_started', 's3k_look_offset', 's3k_over', 's3k_player_hold', 's3k_probe_height',
    's3k_probe_solid', 's3k_probe_solidity',
    # group 14: fields 105-112
    's3k_results_ring', 's3k_results_time', 's3k_results_total', 's3k_ring_hold', 's3k_rng_word', 's3k_sensor_angle',
    's3k_sensor_distance', 's3k_timer_ticks',
    # group 15: fields 113-120
    's3k_transition_lock', 's3k_transition_state', 's3k_transition_ticks', 's3k_wall_mode', 's3k_wall_offset',
    's3k_water_visual_y', 's3k_width_chunks', 's3k_width_px',
    # group 16: fields 121-128
    's3k_wrap_px', 'skid_facing', 'spin_charge', 'stage_ticks', 'stomp_active', 'surface_angle', 'target_index',
    'traversal cnz cylinder',
    # group 17: fields 129-136
    'traversal obj ay', 'traversal obj i', 'traversal tr family', 'vx', 'vy', 'water_splash_ticks', 'icz_debris_index',
    'icz_entry_board_frame',
    # group 18: fields 137-141
    'mgz_zoom_x', 'mgz_zoom_y', 'obj_enemy_defeats', 's3k_hurt_ticks', 'target_y',
)
# Launch Base 2 command patches, flat pairs of command address & dictionary index
LAUNCH_BASE_PATCHES = actor_data.baked_list('campaign_simulation.stored_code', 'Launch Base 2 patches')


def _use_counted_length_group(group):
    """Record the call that picks one length from this 1-based group of eight counted lists, padded with blanks."""
    lists = COUNTED_LIST_FIELDS[8 * group - 8:8 * group]
    call(
        'use value %s of %s %s %s %s %s %s %s %s',
        var('field place'),
        *(length(name) for _, name in lists),
        *(text('') for _ in range(8 - len(lists))),
    )


def _push_variable_group(group):
    """Record the call that pushes one variable from this 1-based group of eight, padded with blanks."""
    names = PUSHED_VARIABLES[8 * group - 8:8 * group]
    call(
        'push field %s of %s %s %s %s %s %s %s %s',
        var('field index'),
        *(var(name) for name in names),
        *(text('') for _ in range(8 - len(names))),
    )


@actor.define(
    'apply traversal row commands %s',
    'ride entry',
    at=(2586, 202685),
    note=Note(
        'Traversal row operations. Each command uses the original live field.\n'
        '1  return\n'
        '2  jump\n'
        '3  read row obj_timer traversal obj i\n'
        '4  read traversal obj ax\n'
        '5  read traversal obj ay\n'
        '6  read row obj_subtype traversal obj i\n'
        '7  read traversal obj j\n'
        '8  read row obj_state traversal obj i\n'
        '9  read traversal obj i\n'
        '10  read row obj_y traversal obj i\n'
        '11  read obj_ax\n'
        '12  read row obj_flip traversal obj i\n'
        '13  read row obj_x traversal obj i\n'
        '14  read row obj_y obj_i\n'
        '15  read obj_ay\n'
        '16  read traversal aiz ta b\n'
        '17  read mgz_carry_a\n'
        '18  read s3k_wrap_px\n'
        '19  read row mgz_top_rail obj_j\n'
        '20  read obj_standing\n'
        '21  read row obj_range traversal obj i\n'
        '22  read row obj_vy traversal obj i\n'
        '23  read hcz_route_current\n'
        '24  read player_x\n'
        '25  read row obj_origin_x traversal obj i\n'
        '26  read row obj_x obj_i\n'
        '27  read mgz_carry_row\n'
        '28  read row obj_origin_y traversal obj i\n'
        '29  read row obj_vx traversal obj i\n'
        '30  read traversal aiz ta h\n'
        '31  read row obj_vx obj_i\n'
        '32  read s3k_held_jump\n'
        '33  read row mgz_top_gvel obj_j\n'
        '34  read player_y\n'
        '35  read traversal obj phase\n'
        '36  read s3k_sensor_distance\n'
        '37  read traversal aiz vine\n'
        '38  read traversal icz lift speed\n'
        '39  read row mgz_top_rail_t obj_j\n'
        '40  read row obj_top obj_i\n'
        '41  read obj_i\n'
        '42  read stage_ticks\n'
        '43  read traversal aiz ta l\n'
        '44  read traversal mgz carry row\n'
        '45  read vx\n'
        '46  read mgz_rail_scan\n'
        '47  read row obj_home_y traversal obj i\n'
        '48  read row obj_vy obj_i\n'
        '49  read row obj_width obj_i\n'
        '50  read obj_bar_y\n'
        '51  read environment_speed\n'
        '52  read grounded\n'
        '53  read traversal icz lift distance\n'
        '54  read traversal obj fan family\n'
        '55  read traversal obj player dy\n'
        '56  read row obj_flip obj_i\n'
        '57  read row obj_home_state traversal obj i\n'
        '58  read collision_radius\n'
        '59  read obj_player_dx\n'
        '60  read obj_player_dy\n'
        '61  read s3k_sensor_found\n'
        '62  read traversal mgz pulley\n'
        '63  read traversal obj player dx\n'
        '64  read vy\n'
        '65  read row mgz_top_rail_phase obj_j\n'
        '66  read row mgz_top_spin obj_j\n'
        '67  read row obj_frame traversal obj i\n'
        '68  read row obj_timer obj_i\n'
        '69  read camera_x\n'
        '70  read camera_y\n'
        '71  read edge_z\n'
        '72  read facing\n'
        '73  read obj_bar\n'
        '74  read obj_distance\n'
        '75  read obj_tunnel\n'
        '76  read obj_tunnel_previous\n'
        '77  read s3k_held_down\n'
        '78  read s3k_held_up\n'
        '79  read traversal icz bridge load\n'
        '80  read traversal icz lift acceleration\n'
        '81  read traversal obj fan family previous\n'
        '82  read traversal obj grab\n'
        '83  read row mgz_top_angle obj_j\n'
        '84  read row obj_frame obj_i\n'
        '85  read row obj_parent traversal obj i\n'
        '86  read row obj_subtype obj_i\n'
        '87  read row obj_top traversal obj i\n'
        '88  read row obj_width obj_platform_row\n'
        '89  read row obj_x obj_platform_row\n'
        '90  read campaign first native row\n'
        '91  read hit_request\n'
        '92  read homing_active\n'
        '93  read hurt_active\n'
        '94  read input_axis\n'
        '95  read mgz_top_floor_d\n'
        '96  read obj_bar_facing\n'
        '97  read obj_platform_row\n'
        '98  read obj_tunnel_vx\n'
        '99  read obj_tunnel_vy\n'
        '100  read s3k_sensor_angle\n'
        '101  read target_index\n'
        '102  read traversal aiz ta k\n'
        '103  read traversal aiz ta step\n'
        '104  read traversal cnz cyl angle\n'
        '105  read row obj_contact_face traversal obj i\n'
        '106  read row obj_home_x obj_i\n'
        '107  read row obj_home_x traversal obj i\n'
        '108  read row obj_state obj_i\n'
        '109  read boost_active\n'
        '110  read deaths\n'
        '111  read deaths_before\n'
        '112  read hcz_intro_flow\n'
        '113  read hcz_tunnel_axis\n'
        '114  read hcz_tunnel_steps\n'
        '115  read invulnerable_ticks\n'
        '116  read mgz_top_floor_a\n'
        '117  read mgz_top_floor_f\n'
        '118  read s3k_held_left\n'
        '119  read s3k_held_right\n'
        '120  read s3k_shoes_ticks',
        at=(3132, 202685),
        size=(440, 270),
        minimized=True,
    ),
)
def apply_traversal_row_commands():
    call('run stored %s count %s with %s %s %s %s', 18607, '1', arg('ride entry'), text(''), text(''), text(''))


@actor.define('step stored procedure', at=(16560, 224928))
def step_stored_procedure():  # noqa: PLR0915
    with if_(lt(var('operation id'), 17)):
        with if_(lt(var('operation id'), 16)):
            with if_(lt(var('operation id'), 15)):
                with if_(lt(var('operation id'), 14)):
                    broadcast(var('field index'))
                with else_():
                    with if_(gt(var('field index'), 33)):
                        set_('right input', item('value stack', text('last')))
                        remove('value stack', 'last')
                        with if_(gt(var('field index'), 37)):
                            set_('left input', item('value stack', text('last')))
                            remove('value stack', 'last')
                            with if_(gt(var('field index'), 39)):
                                set_('stored call arg 3', item('value stack', text('last')))
                                remove('value stack', 'last')
                    with if_(lt(var('field index'), 28)):
                        with if_(lt(var('field index'), 17)):
                            with if_(lt(var('field index'), 10)):
                                with if_(lt(var('field index'), 9)):
                                    with if_(lt(var('field index'), 5)):
                                        with if_(lt(var('field index'), 4)):
                                            with if_(lt(var('field index'), 3)):
                                                with if_(not_(lt(var('field index'), 2))):
                                                    call('break Angel Island cork floors / aiz_piece_slot')
                                            with else_():
                                                call('camera limits')
                                        with else_():
                                            call('camera reset')
                                    with elif_(lt(var('field index'), 7)):
                                        with if_(lt(var('field index'), 6)):
                                            call('enc patrol')
                                        with else_():
                                            call('hcz boss2 motion / vx')
                                    with elif_(lt(var('field index'), 8)):
                                        call('icz spawn traversal debris')
                                    with else_():
                                        call('physics air input / air_dash_ticks')
                                with else_():
                                    call('physics damage')
                            with elif_(lt(var('field index'), 15)):
                                with if_(lt(var('field index'), 12)):
                                    with if_(lt(var('field index'), 11)):
                                        call('physics enemy hit')
                                    with else_():
                                        call('physics ground input')
                                with elif_(lt(var('field index'), 14)):
                                    with if_(lt(var('field index'), 13)):
                                        call('physics jump')
                                    with else_():
                                        call('physics launch')
                                with else_():
                                    call('physics respawn')
                            with elif_(lt(var('field index'), 16)):
                                call('physics spring launch')
                            with else_():
                                call('physics update water')
                        with elif_(lt(var('field index'), 27)):
                            with if_(lt(var('field index'), 23)):
                                with if_(lt(var('field index'), 22)):
                                    with if_(lt(var('field index'), 20)):
                                        with if_(lt(var('field index'), 19)):
                                            with if_(lt(var('field index'), 18)):
                                                call('read physics tick mathop')
                                            with else_():
                                                call('route step active currents by x')
                                        with else_():
                                            call('s3k arctan / s3k_arctan, s3k_arctan_ax')
                                    with elif_(lt(var('field index'), 21)):
                                        call('s3k arctan / s3k_arctan, s3k_arctan_ax')
                                    with else_():
                                        call('s3k body contacts')
                                with else_():
                                    call('s3k cancel air moves')
                            with elif_(lt(var('field index'), 25)):
                                with if_(lt(var('field index'), 24)):
                                    call('s3k checkpoint save')
                                with else_():
                                    call('s3k directional face')
                            with elif_(lt(var('field index'), 26)):
                                call('s3k directional sweep')
                            with else_():
                                call('s3k extra life')
                        with else_():
                            call('s3k object delta')
                    with elif_(lt(var('field index'), 34)):
                        with if_(lt(var('field index'), 33)):
                            with if_(lt(var('field index'), 31)):
                                with if_(lt(var('field index'), 30)):
                                    with if_(lt(var('field index'), 29)):
                                        call('s3k path tick')
                                    with else_():
                                        call('s3k random number')
                                with else_():
                                    call('s3k sensor')
                            with elif_(lt(var('field index'), 32)):
                                call('s3k shield object motion')
                            with else_():
                                call('s3k target los')
                        with else_():
                            call('s3k tile point')
                    with elif_(lt(var('field index'), 40)):
                        with if_(lt(var('field index'), 39)):
                            with if_(lt(var('field index'), 37)):
                                with if_(lt(var('field index'), 35)):
                                    call('break Angel Island cork floors / obj_active %s', var('right input'))
                                with elif_(lt(var('field index'), 36)):
                                    call('hcz boss2 motion / obj_x 2 %s', var('right input'))
                                with else_():
                                    call('icz crumble cork / obj_active %s', var('right input'))
                            with elif_(lt(var('field index'), 38)):
                                call('s3k air landing / facing %s', var('right input'))
                            with else_():
                                call(
                                    'Drill Mobile / mgz boss2 player tick / s3k_probe_x %s %s',
                                    var('left input'),
                                    var('right input'),
                                )
                        with else_():
                            call('physics air input / vx %s %s', var('left input'), var('right input'))
                    with else_():
                        call(
                            'hcz boss2 motion / obj_vx %s %s %s',
                            var('stored call arg 3'),
                            var('left input'),
                            var('right input'),
                        )
            with else_():
                set_('left input', var('field index') % 16)
                append('stored argument counts', var('left input'))
                with repeat(var('left input')):
                    append(
                        'procedure argument frames',
                        item('value stack', length('value stack') - var('left input') + 1),
                    )
                    change('left input', -1)
                call('run code at %s', floor(var('field index') / 16))
                with repeat(item('stored argument counts', text('last'))):
                    remove('procedure argument frames', 'last')
                    remove('value stack', 'last')
                remove('stored argument counts', 'last')
        with else_():
            call('run code at %s', var('field index'))
    with elif_(lt(var('operation id'), 19)):
        with if_(lt(var('operation id'), 18)):
            set_('left input', item('value stack', text('last')))
            set_('private array', item('append array slots', var('field index')))
            with if_(eq(var('field index'), num(1901))):
                append('IceCap sky draw', var('left input'))
            with elif_(gt(var('private array'), 0)):
                with if_(eq(item('array sizes', var('private array')), item('array space', var('private array')))):
                    call('expand a private array')
                replace('array sizes', var('private array'), item('array sizes', var('private array')) + 1)
                replace(
                    'private values',
                    item('array starts', var('private array')) + item('array sizes', var('private array')),
                    var('left input'),
                )
            with elif_(lt(var('field index'), 63)):
                with if_(lt(var('field index'), 36)):
                    with if_(lt(var('field index'), 17)):
                        with if_(lt(var('field index'), 7)):
                            with if_(lt(var('field index'), 5)):
                                with if_(lt(var('field index'), 4)):
                                    append('Carnival points age', var('left input'))
                                with else_():
                                    append('Carnival points x', var('left input'))
                            with elif_(lt(var('field index'), 6)):
                                append('Carnival points y', var('left input'))
                            with else_():
                                append('Hydrocity boss front stamps', var('left input'))
                        with else_():
                            append('Hydrocity boss rear stamps', var('left input'))
                    with else_():
                        append('Island 1 art obj_slots', var('left input'))
                with elif_(lt(var('field index'), 44)):
                    with if_(lt(var('field index'), 39)):
                        with if_(lt(var('field index'), 38)):
                            append('Island 2 art obj_slots', var('left input'))
                        with else_():
                            append('Island 2 source motion draw rows', var('left input'))
                    with elif_(lt(var('field index'), 42)):
                        with if_(lt(var('field index'), 41)):
                            with if_(lt(var('field index'), 40)):
                                append('Island art cached source rows', var('left input'))
                            with else_():
                                append('Island source poses high behind', var('left input'))
                        with else_():
                            append('Island source poses high front', var('left input'))
                    with elif_(lt(var('field index'), 43)):
                        append('Island source poses low behind', var('left input'))
                    with else_():
                        append('Island source poses low front', var('left input'))
                with elif_(lt(var('field index'), 51)):
                    with if_(lt(var('field index'), 46)):
                        with if_(lt(var('field index'), 45)):
                            append('Original arena back poses', var('left input'))
                        with else_():
                            append('Original arena front poses', var('left input'))
                    with else_():
                        append('aiz_native_high', var('left input'))
                with elif_(lt(var('field index'), 60)):
                    with if_(lt(var('field index'), 56)):
                        with if_(lt(var('field index'), 53)):
                            append('aiz_native_priority', var('left input'))
                        with else_():
                            append('campaign attracted rows', var('left input'))
                    with elif_(lt(var('field index'), 59)):
                        append('campaign nearby rows', var('left input'))
                    with else_():
                        append('campaign render frame', var('left input'))
                with elif_(lt(var('field index'), 62)):
                    with if_(lt(var('field index'), 61)):
                        append('campaign render x', var('left input'))
                    with else_():
                        append('campaign render y', var('left input'))
                with else_():
                    append('campaign solid rows', var('left input'))
            with elif_(lt(var('field index'), 88)):
                with if_(lt(var('field index'), 81)):
                    with if_(lt(var('field index'), 74)):
                        with if_(lt(var('field index'), 68)):
                            append('campaign sparkle rows', var('left input'))
                        with elif_(lt(var('field index'), 72)):
                            with if_(lt(var('field index'), 70)):
                                with if_(lt(var('field index'), 69)):
                                    append('enc stamps flip', var('left input'))
                                with else_():
                                    append('enc stamps slot', var('left input'))
                            with elif_(lt(var('field index'), 71)):
                                append('enc stamps x', var('left input'))
                            with else_():
                                append('enc stamps y', var('left input'))
                        with else_():
                            append('enemy working object rows', var('left input'))
                    with elif_(lt(var('field index'), 76)):
                        with if_(lt(var('field index'), 75)):
                            append('ice ride facing', var('left input'))
                        with else_():
                            append('ice ride pose', var('left input'))
                    with elif_(lt(var('field index'), 77)):
                        append('ice ride x', var('left input'))
                    with else_():
                        append('ice ride y', var('left input'))
                with elif_(lt(var('field index'), 85)):
                    with if_(lt(var('field index'), 84)):
                        with if_(lt(var('field index'), 83)):
                            with if_(lt(var('field index'), 82)):
                                append('lbz_wait_x', var('left input'))
                            with else_():
                                append('lbz_wait_y', var('left input'))
                        with else_():
                            append('lbzf site face', var('left input'))
                    with else_():
                        append('lbzf site image', var('left input'))
                with elif_(lt(var('field index'), 87)):
                    with if_(lt(var('field index'), 86)):
                        append('lbzf site x', var('left input'))
                    with else_():
                        append('lbzf site y', var('left input'))
                with else_():
                    append('media draw direction', var('left input'))
            with elif_(lt(var('field index'), 110)):
                with if_(lt(var('field index'), 98)):
                    with if_(lt(var('field index'), 91)):
                        with if_(lt(var('field index'), 90)):
                            with if_(lt(var('field index'), 89)):
                                append('media draw pose', var('left input'))
                            with else_():
                                append('media draw style', var('left input'))
                        with else_():
                            append('media draw x', var('left input'))
                    with elif_(lt(var('field index'), 93)):
                        with if_(lt(var('field index'), 92)):
                            append('media draw y', var('left input'))
                        with else_():
                            append('media view lbz_drum_cell', var('left input'))
                    with elif_(lt(var('field index'), 96)):
                        with if_(lt(var('field index'), 95)):
                            with if_(lt(var('field index'), 94)):
                                append('media view lbz_drum_rider', var('left input'))
                            with else_():
                                append('media view lbz_elevator_angle', var('left input'))
                        with else_():
                            append('media view lbz_grapple_angle', var('left input'))
                    with elif_(lt(var('field index'), 97)):
                        append('media view lbz_grapple_hang_cells', var('left input'))
                    with else_():
                        append('media view s3k_air_frame', var('left input'))
                with elif_(lt(var('field index'), 109)):
                    with if_(lt(var('field index'), 100)):
                        with if_(lt(var('field index'), 99)):
                            append('media view s3k_air_routine', var('left input'))
                        with else_():
                            append('media view s3k_air_x', var('left input'))
                    with else_():
                        append('media view s3k_air_y', var('left input'))
                with else_():
                    append('obj_nearby', var('left input'))
            with elif_(lt(var('field index'), 117)):
                with if_(lt(var('field index'), 113)):
                    with if_(lt(var('field index'), 112)):
                        with if_(lt(var('field index'), 111)):
                            append('obj_nearby_paths', var('left input'))
                        with else_():
                            append('obj_platforms', var('left input'))
                    with else_():
                        append('obj_slots', var('left input'))
                with else_():
                    append('opening obj_slots', var('left input'))
            with elif_(lt(var('field index'), 122)):
                with if_(lt(var('field index'), 119)):
                    append('traversal draw flip', var('left input'))
                with elif_(lt(var('field index'), 121)):
                    with if_(lt(var('field index'), 120)):
                        append('traversal draw frame', var('left input'))
                    with else_():
                        append('traversal draw kind', var('left input'))
                with else_():
                    append('traversal draw row', var('left input'))
            with elif_(lt(var('field index'), 125)):
                with if_(lt(var('field index'), 123)):
                    append('traversal draw x', var('left input'))
                with else_():
                    append('traversal draw y', var('left input'))
            with elif_(lt(var('field index'), 127)):
                append('traversal near move', var('left input'))
            with else_():
                append('visible Marble Garden collapse heights', var('left input'))
            remove('value stack', 'last')
        with else_():
            set_('private array', item('clear array slots', var('field index')))
            with if_(gt(var('private array'), 0)):
                replace('array sizes', var('private array'), num(0))
            with elif_(lt(var('field index'), 50)):
                with if_(lt(var('field index'), 24)):
                    with if_(lt(var('field index'), 5)):
                        with if_(lt(var('field index'), 4)):
                            clear('Carnival points age')
                        with else_():
                            clear('Carnival points x')
                    with elif_(lt(var('field index'), 7)):
                        with if_(lt(var('field index'), 6)):
                            clear('Carnival points y')
                        with else_():
                            clear('Hydrocity boss front stamps')
                    with else_():
                        clear('Hydrocity boss rear stamps')
                with elif_(lt(var('field index'), 35)):
                    clear('Island 1 art obj_slots')
                with elif_(lt(var('field index'), 43)):
                    with if_(lt(var('field index'), 39)):
                        with if_(lt(var('field index'), 38)):
                            pass
                        with else_():
                            clear('Island 2 art obj_slots')
                    with elif_(lt(var('field index'), 41)):
                        with if_(lt(var('field index'), 40)):
                            clear('Island 2 source motion draw rows')
                        with else_():
                            clear('Island art cached source rows')
                    with elif_(lt(var('field index'), 42)):
                        clear('Island source poses high behind')
                    with else_():
                        clear('Island source poses high front')
                with elif_(lt(var('field index'), 46)):
                    with if_(lt(var('field index'), 45)):
                        with if_(lt(var('field index'), 44)):
                            clear('Island source poses low behind')
                        with else_():
                            clear('Island source poses low front')
                    with else_():
                        clear('Original arena back poses')
                with elif_(lt(var('field index'), 47)):
                    clear('Original arena front poses')
                with else_():
                    clear('aiz_native_high')
            with elif_(lt(var('field index'), 81)):
                with if_(lt(var('field index'), 69)):
                    with if_(lt(var('field index'), 59)):
                        with if_(lt(var('field index'), 53)):
                            clear('aiz_native_priority')
                        with elif_(lt(var('field index'), 56)):
                            clear('campaign nearby rows')
                        with elif_(lt(var('field index'), 58)):
                            with if_(lt(var('field index'), 57)):
                                clear('campaign render frame')
                            with else_():
                                clear('campaign render x')
                        with else_():
                            clear('campaign render y')
                    with elif_(lt(var('field index'), 65)):
                        with if_(lt(var('field index'), 62)):
                            clear('campaign solid rows')
                        with else_():
                            clear('enc stamps flip')
                    with elif_(lt(var('field index'), 68)):
                        with if_(lt(var('field index'), 67)):
                            with if_(lt(var('field index'), 66)):
                                clear('enc stamps slot')
                            with else_():
                                clear('enc stamps x')
                        with else_():
                            clear('enc stamps y')
                    with else_():
                        clear('enemy working object rows')
                with elif_(lt(var('field index'), 75)):
                    with if_(lt(var('field index'), 73)):
                        with if_(lt(var('field index'), 72)):
                            with if_(lt(var('field index'), 71)):
                                clear('ice active fragments')
                            with else_():
                                clear('ice ride facing')
                        with else_():
                            clear('ice ride pose')
                    with elif_(lt(var('field index'), 74)):
                        clear('ice ride x')
                    with else_():
                        clear('ice ride y')
                with elif_(lt(var('field index'), 79)):
                    clear('lbz_wait_x')
                with elif_(lt(var('field index'), 80)):
                    clear('lbz_wait_y')
                with else_():
                    clear('lbzf site face')
            with elif_(lt(var('field index'), 102)):
                with if_(lt(var('field index'), 92)):
                    with if_(lt(var('field index'), 87)):
                        with if_(lt(var('field index'), 84)):
                            with if_(lt(var('field index'), 83)):
                                with if_(lt(var('field index'), 82)):
                                    clear('lbzf site image')
                                with else_():
                                    clear('lbzf site x')
                            with else_():
                                clear('lbzf site y')
                        with elif_(lt(var('field index'), 86)):
                            with if_(lt(var('field index'), 85)):
                                clear('media view lbz_drum_cell')
                            with else_():
                                clear('media view lbz_drum_rider')
                        with else_():
                            clear('media view lbz_elevator_angle')
                    with elif_(lt(var('field index'), 90)):
                        with if_(lt(var('field index'), 89)):
                            with if_(lt(var('field index'), 88)):
                                clear('media view lbz_grapple_angle')
                            with else_():
                                clear('media view lbz_grapple_hang_cells')
                        with else_():
                            clear('media view s3k_air_frame')
                    with elif_(lt(var('field index'), 91)):
                        clear('media view s3k_air_routine')
                    with else_():
                        clear('media view s3k_air_x')
                with elif_(lt(var('field index'), 97)):
                    clear('media view s3k_air_y')
                with else_():
                    clear('obj_nearby')
            with elif_(lt(var('field index'), 110)):
                with if_(lt(var('field index'), 107)):
                    with if_(lt(var('field index'), 104)):
                        with if_(lt(var('field index'), 103)):
                            clear('obj_nearby_paths')
                        with else_():
                            clear('obj_platforms')
                    with else_():
                        clear('opening obj_slots')
                with else_():
                    clear('s3k_code_out')
            with elif_(lt(var('field index'), 115)):
                with if_(lt(var('field index'), 113)):
                    with if_(lt(var('field index'), 112)):
                        with if_(lt(var('field index'), 111)):
                            clear('traversal draw flip')
                        with else_():
                            clear('traversal draw frame')
                    with else_():
                        clear('traversal draw kind')
                with elif_(lt(var('field index'), 114)):
                    clear('traversal draw row')
                with else_():
                    clear('traversal draw x')
            with elif_(lt(var('field index'), 118)):
                clear('traversal draw y')
            with elif_(lt(var('field index'), 119)):
                clear('traversal near move')
            with else_():
                clear('visible Marble Garden collapse heights')
    with elif_(lt(var('operation id'), 21)):
        with if_(lt(var('operation id'), 20)):
            set_('left input', item('value stack', text('last')))
            with if_(lt(var('field index'), 13)):
                with if_(lt(var('field index'), 8)):
                    with if_(lt(var('field index'), 6)):
                        with if_(lt(var('field index'), 4)):
                            with if_(lt(var('field index'), 3)):
                                with if_(lt(var('field index'), 2)):
                                    remove('Carnival points age', var('left input'))
                                with else_():
                                    remove('Carnival points x', var('left input'))
                            with else_():
                                remove('Carnival points y', var('left input'))
                        with elif_(lt(var('field index'), 5)):
                            remove('Island 1 source motion draw rows', var('left input'))
                        with else_():
                            remove('Island 2 source motion draw rows', var('left input'))
                    with elif_(lt(var('field index'), 7)):
                        remove('campaign attracted rows', var('left input'))
                    with else_():
                        remove('campaign solid rows', var('left input'))
                with elif_(lt(var('field index'), 11)):
                    with if_(lt(var('field index'), 10)):
                        with if_(lt(var('field index'), 9)):
                            remove('campaign sparkle rows', var('left input'))
                        with else_():
                            remove('ice active fragments', var('left input'))
                    with else_():
                        remove('lbz_wait_x', var('left input'))
                with elif_(lt(var('field index'), 12)):
                    remove('lbz_wait_y', var('left input'))
                with else_():
                    remove('lbzf obj_slots', var('left input'))
            with else_():
                remove('obj_slots', var('left input'))
        with else_():
            set_('right input', item('value stack', text('last')))
            remove('value stack', 'last')
            set_('left input', item('value stack', text('last')))
            with if_(lt(var('field index'), 2)):
                insert('lbzf obj_slots', var('right input'), var('left input'))
            with else_():
                insert('s3k_code_out', var('right input'), var('left input'))
        remove('value stack', 'last')
    with else_():
        set_('left input', item('value stack', text('last')))
        with if_(lt(var('field index'), 431)):
            set_('right input', item('stored lookup offsets', var('field index')))
            set_('simulation dictionary index', item('stored lookup lengths', var('field index')))
            set_('lookup scan index', num(1))
            with repeat_until(
                or_(
                    gt(var('lookup scan index'), var('simulation dictionary index')),
                    eq(item('stored lookup data', var('right input') + var('lookup scan index')), var('left input')),
                ),
            ):
                change('lookup scan index', 1)
            with if_(gt(var('lookup scan index'), var('simulation dictionary index'))):
                set_('left input', num(0))
            with else_():
                set_('left input', var('lookup scan index'))
        with elif_(lt(var('field index'), 440)):
            with if_(lt(var('field index'), 439)):
                with if_(lt(var('field index'), 437)):
                    with if_(lt(var('field index'), 436)):
                        with if_(lt(var('field index'), 435)):
                            with if_(lt(var('field index'), 433)):
                                with if_(lt(var('field index'), 432)):
                                    set_('left input', index_of('Island 1 art obj_slots', var('left input')))
                                with else_():
                                    set_(
                                        'left input',
                                        index_of('Island 1 source motion draw rows', var('left input')),
                                    )
                            with elif_(lt(var('field index'), 434)):
                                set_('left input', index_of('Island 2 art obj_slots', var('left input')))
                            with else_():
                                set_('left input', index_of('Island 2 source motion draw rows', var('left input')))
                        with else_():
                            set_('left input', index_of('campaign solid rows', var('left input')))
                    with else_():
                        set_('left input', index_of('lbzf obj_slots', var('left input')))
                with elif_(lt(var('field index'), 438)):
                    set_('left input', index_of('obj_kind', var('left input')))
                with else_():
                    set_('left input', index_of('obj_nearby', var('left input')))
            with else_():
                set_('left input', index_of('obj_slots', var('left input')))
        with else_():
            set_('left input', index_of('pack field names', var('left input')))
        replace('value stack', text('last'), var('left input'))


@actor.define(
    'run code at %s',
    'command address',
    at=(64, 8792),
    note=Note(
        'Direct rows cover shared command addresses only. Each simulation clone builds its own index. All other '
        'commands read the original dictionary.',
        at=(740, 8792),
        size=(390, 150),
    ),
)
def run_code_at():  # noqa: PLR0915
    with if_(eq(var('pack ready'), num(0))):
        call('unpack stored command tables')
    append('stored procedure return addresses', var('program counter'))
    set_('program counter', arg('command address'))
    with repeat_until(eq(var('program counter'), num(0))):
        with if_(eq(item('direct instruction starts', var('program counter')), num(1))):
            with if_(lt(var('program counter'), 70904)):
                with if_(lt(var('program counter'), 10199)):
                    with if_(lt(var('program counter'), 305)):
                        call('check target eligibility')
                    with elif_(lt(var('program counter'), 9997)):
                        call('advance targeting row')
                    with else_():
                        call('check a nearby rider')
                with elif_(lt(var('program counter'), 18264)):
                    call('advance rider row')
                with elif_(lt(var('program counter'), 18628)):
                    note(
                        'Tree entry starts at frame 105. Skip both commands replaced by this distance reset.',
                        at=(740, 9901),
                        size=(290, 120),
                        minimized=True,
                    )
                    replace('simulation registers', 212, 0)
                    replace('simulation registers', 214, num(105))
                    change('program counter', 2)
                with elif_(eq(var('program counter'), num(27038))):
                    call('sync nearby platform rows')
                    call('prepare contact platforms')
                    set_('program counter', num(92983))
                with else_():
                    call('advance a traversal instruction')
            with elif_(lt(var('program counter'), 90962)):
                with if_(lt(var('program counter'), 70940)):
                    call('check enemy cooldown')
                with elif_(lt(var('program counter'), 90847)):
                    call('check active enemy')
                with else_():
                    call('check a moving platform for drawing')
            with elif_(lt(var('program counter'), 91045)):
                call('advance platform drawing row')
            with elif_(lt(var('program counter'), 91083)):
                call('check Island artwork')
            with else_():
                call('advance Island artwork row')
        with else_():
            set_('simulation dictionary index', item('command indices', var('program counter')))
            set_('operation id', item('native command program', var('simulation dictionary index')))
            set_('field index', item('native command operands', var('simulation dictionary index')))
            with if_(lt(var('operation id'), 32)):
                with if_(lt(var('operation id'), 13)):
                    set_('right input', item('value stack', text('last')))
                    remove('value stack', 'last')
                    set_('left input', item('value stack', text('last')))
                    with if_(lt(var('operation id'), 7)):
                        with if_(lt(var('operation id'), 6)):
                            with if_(lt(var('operation id'), 3)):
                                with if_(lt(var('operation id'), 2)):
                                    change('left input', var('right input'))
                                with else_():
                                    set_('left input', var('left input') - var('right input'))
                            with elif_(lt(var('operation id'), 4)):
                                set_('left input', var('left input') * var('right input'))
                            with elif_(lt(var('operation id'), 5)):
                                set_('left input', var('left input') / var('right input'))
                            with else_():
                                set_('left input', var('left input') % var('right input'))
                        with else_():
                            set_('left input', eq(var('left input'), var('right input')))
                    with elif_(lt(var('operation id'), 8)):
                        set_('left input', lt(var('left input'), var('right input')))
                    with elif_(lt(var('operation id'), 9)):
                        set_('left input', gt(var('left input'), var('right input')))
                    with elif_(lt(var('operation id'), 10)):
                        set_('left input', and_(eq(var('left input'), 'true'), eq(var('right input'), 'true')))
                    with elif_(lt(var('operation id'), 11)):
                        set_('left input', or_(eq(var('left input'), 'true'), eq(var('right input'), 'true')))
                    with elif_(lt(var('operation id'), 12)):
                        set_('left input', join(var('left input'), var('right input')))
                    with else_():
                        set_('left input', letter_of(var('left input'), var('right input')))
                    replace('value stack', text('last'), var('left input'))
                with elif_(lt(var('operation id'), 23)):
                    with if_(lt(var('operation id'), 22)):
                        call('step stored procedure')
                    with else_():
                        set_('left input', item('value stack', text('last')))
                        set_('private array', item('get array slots', var('field index') - 430))
                        with if_(eq(var('field index'), num(1901))):
                            set_('left input', item('IceCap sky data', var('left input')))
                        with elif_(gt(var('private array'), 0)):
                            call('find the array position')
                            with if_(
                                and_(
                                    gt(var('array position'), 0),
                                    not_(gt(var('array position'), item('array sizes', var('private array')))),
                                ),
                            ):
                                set_(
                                    'left input',
                                    item(
                                        'private values',
                                        item('array starts', var('private array')) + var('array position'),
                                    ),
                                )
                            with else_():
                                set_('left input', '')
                        with elif_(lt(var('field index'), 570)):
                            with if_(lt(var('field index'), 550)):
                                with if_(lt(var('field index'), 540)):
                                    with if_(lt(var('field index'), 433)):
                                        with if_(eq(var('left input'), 'last')):
                                            set_('right input', item('stored lookup lengths', var('field index')))
                                        with else_():
                                            set_('right input', floor(var('left input')))
                                        with if_(
                                            and_(
                                                gt(var('right input'), 0),
                                                not_(
                                                    gt(
                                                        var('right input'),
                                                        item('stored lookup lengths', var('field index')),
                                                    ),
                                                ),
                                            ),
                                        ):
                                            set_(
                                                'left input',
                                                item(
                                                    'stored lookup data',
                                                    add(
                                                        item('stored lookup offsets', var('field index')),
                                                        var('right input'),
                                                    ),
                                                ),
                                            )
                                        with else_():
                                            set_('left input', '')
                                    with else_():
                                        call('read an uncommon list')
                                with elif_(lt(var('field index'), 544)):
                                    with if_(lt(var('field index'), 541)):
                                        set_('left input', item('obj_active', var('left input')))
                                    with elif_(lt(var('field index'), 543)):
                                        call('read an uncommon list')
                                    with else_():
                                        set_('left input', item('obj_cooldown', var('left input')))
                                with elif_(lt(var('field index'), 548)):
                                    with if_(lt(var('field index'), 547)):
                                        call('read an uncommon list')
                                    with else_():
                                        set_('left input', item('obj_flip', var('left input')))
                                with elif_(lt(var('field index'), 549)):
                                    set_('left input', item('obj_flip_y', var('left input')))
                                with else_():
                                    set_('left input', item('obj_frame', var('left input')))
                            with elif_(lt(var('field index'), 565)):
                                with if_(lt(var('field index'), 560)):
                                    with if_(lt(var('field index'), 554)):
                                        call('read an uncommon list')
                                    with elif_(lt(var('field index'), 555)):
                                        set_('left input', item('obj_home_x', var('left input')))
                                    with elif_(lt(var('field index'), 556)):
                                        set_('left input', item('obj_home_y', var('left input')))
                                    with else_():
                                        call('read an uncommon list')
                                with elif_(lt(var('field index'), 561)):
                                    set_('left input', item('obj_kind', var('left input')))
                                with elif_(lt(var('field index'), 564)):
                                    with if_(lt(var('field index'), 563)):
                                        call('read an uncommon list')
                                    with else_():
                                        set_('left input', item('obj_origin_x', var('left input')))
                                with else_():
                                    set_('left input', item('obj_origin_y', var('left input')))
                            with elif_(lt(var('field index'), 569)):
                                with if_(lt(var('field index'), 567)):
                                    with if_(lt(var('field index'), 566)):
                                        set_('left input', item('obj_parent', var('left input')))
                                    with else_():
                                        set_('left input', item('obj_platforms', var('left input')))
                                with elif_(lt(var('field index'), 568)):
                                    set_('left input', item('obj_range', var('left input')))
                                with else_():
                                    set_('left input', item('obj_sheet', var('left input')))
                            with else_():
                                set_('left input', item('obj_state', var('left input')))
                        with elif_(lt(var('field index'), 577)):
                            with if_(lt(var('field index'), 571)):
                                set_('left input', item('obj_subtype', var('left input')))
                            with elif_(lt(var('field index'), 573)):
                                with if_(lt(var('field index'), 572)):
                                    set_('left input', item('obj_timer', var('left input')))
                                with else_():
                                    set_('left input', item('obj_top', var('left input')))
                            with elif_(lt(var('field index'), 575)):
                                with if_(lt(var('field index'), 574)):
                                    set_('left input', item('obj_visible', var('left input')))
                                with else_():
                                    set_('left input', item('obj_vx', var('left input')))
                            with elif_(lt(var('field index'), 576)):
                                set_('left input', item('obj_vy', var('left input')))
                            with else_():
                                set_('left input', item('obj_width', var('left input')))
                        with elif_(lt(var('field index'), 578)):
                            set_('left input', item('obj_x', var('left input')))
                        with elif_(lt(var('field index'), 579)):
                            set_('left input', item('obj_y', var('left input')))
                        with else_():
                            call('read an uncommon list')
                        replace('value stack', text('last'), var('left input'))
                with elif_(lt(var('operation id'), 29)):
                    with if_(lt(var('operation id'), 26)):
                        with if_(lt(var('operation id'), 25)):
                            with if_(lt(var('operation id'), 24)):
                                set_('private array', item('count array slots', var('field index')))
                                with if_(gt(var('private array'), 0)):
                                    set_('left input', item('array sizes', var('private array')))
                                with else_():
                                    set_('field place', index_of('counted list fields', var('field index')))
                                    with if_(lt(var('field place'), 9)):
                                        _use_counted_length_group(1)
                                    with elif_(lt(var('field place'), 17)):
                                        _use_counted_length_group(2)
                                    with else_():
                                        _use_counted_length_group(3)
                                append('value stack', var('left input'))
                            with else_():
                                set_('left input', item('value stack', text('last')))
                                set_('right input', item('stored lookup offsets', var('field index')))
                                set_('simulation dictionary index', num(0))
                                with repeat(item('stored lookup lengths', var('field index'))):
                                    change('right input', 1)
                                    with if_(eq(item('stored lookup data', var('right input')), var('left input'))):
                                        set_('simulation dictionary index', num('1'))
                                replace('value stack', text('last'), eq(var('simulation dictionary index'), num(1)))
                        with else_():
                            set_('right input', item('value stack', text('last')))
                            remove('value stack', 'last')
                            set_('left input', item('value stack', text('last')))
                            set_('private array', item('put array slots', var('field index')))
                            with if_(gt(var('private array'), 0)):
                                call('find the array position')
                                with if_(
                                    and_(
                                        gt(var('array position'), 0),
                                        not_(gt(var('array position'), item('array sizes', var('private array')))),
                                    ),
                                ):
                                    replace(
                                        'private values',
                                        item('array starts', var('private array')) + var('array position'),
                                        var('right input'),
                                    )
                            with elif_(eq(var('field index'), num(87))):
                                replace('ride values', var('left input'), var('right input'))
                            with elif_(lt(var('field index'), 69)):
                                with if_(lt(var('field index'), 56)):
                                    with if_(lt(var('field index'), 51)):
                                        with if_(lt(var('field index'), 48)):
                                            with if_(lt(var('field index'), 45)):
                                                with if_(lt(var('field index'), 13)):
                                                    with if_(lt(var('field index'), 5)):
                                                        with if_(lt(var('field index'), 2)):
                                                            replace(
                                                                'Carnival points age',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                        with else_():
                                                            replace(
                                                                'Carnival points y',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                    with elif_(lt(var('field index'), 6)):
                                                        replace(
                                                            'act1_chunk_tiles',
                                                            var('left input'),
                                                            var('right input'),
                                                        )
                                                    with else_():
                                                        replace(
                                                            'act1_layout',
                                                            var('left input'),
                                                            var('right input'),
                                                        )
                                                with elif_(lt(var('field index'), 29)):
                                                    with if_(lt(var('field index'), 21)):
                                                        with if_(lt(var('field index'), 17)):
                                                            replace(
                                                                'aiz_native_high',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                        with else_():
                                                            replace(
                                                                'aiz_native_priority',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                    with else_():
                                                        replace(
                                                            'aiz_world_s2_1_foreground_layout_0',
                                                            var('left input'),
                                                            var('right input'),
                                                        )
                                                with elif_(lt(var('field index'), 33)):
                                                    replace(
                                                        'cnz_terrain_low_cell',
                                                        var('left input'),
                                                        var('right input'),
                                                    )
                                                with elif_(lt(var('field index'), 35)):
                                                    replace(
                                                        'lbz_egg_saved_cells',
                                                        var('left input'),
                                                        var('right input'),
                                                    )
                                                with elif_(lt(var('field index'), 36)):
                                                    replace(
                                                        'lbz_egg_window_cells',
                                                        var('left input'),
                                                        var('right input'),
                                                    )
                                                with else_():
                                                    replace('mgz2_chunk_art', var('left input'), var('right input'))
                                            with else_():
                                                replace('obj_active', var('left input'), var('right input'))
                                        with elif_(lt(var('field index'), 49)):
                                            replace('obj_contact_face', var('left input'), var('right input'))
                                        with elif_(lt(var('field index'), 50)):
                                            replace('obj_contact_tick', var('left input'), var('right input'))
                                        with else_():
                                            replace('obj_cooldown', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 52)):
                                        replace('obj_dx', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 53)):
                                        replace('obj_dy', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 54)):
                                        replace('obj_enemy', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 55)):
                                        replace('obj_flip', var('left input'), var('right input'))
                                    with else_():
                                        replace('obj_flip_y', var('left input'), var('right input'))
                                with elif_(lt(var('field index'), 57)):
                                    replace('obj_frame', var('left input'), var('right input'))
                                with elif_(lt(var('field index'), 67)):
                                    with if_(lt(var('field index'), 66)):
                                        with if_(lt(var('field index'), 64)):
                                            with if_(lt(var('field index'), 63)):
                                                with if_(lt(var('field index'), 60)):
                                                    with if_(lt(var('field index'), 59)):
                                                        with if_(lt(var('field index'), 58)):
                                                            replace(
                                                                'obj_is_platform',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                        with else_():
                                                            replace(
                                                                'obj_is_solid',
                                                                var('left input'),
                                                                var('right input'),
                                                            )
                                                    with else_():
                                                        replace(
                                                            'obj_is_target',
                                                            var('left input'),
                                                            var('right input'),
                                                        )
                                                with elif_(lt(var('field index'), 61)):
                                                    replace('obj_origin_x', var('left input'), var('right input'))
                                                with elif_(lt(var('field index'), 62)):
                                                    replace('obj_origin_y', var('left input'), var('right input'))
                                                with else_():
                                                    replace('obj_parent', var('left input'), var('right input'))
                                            with else_():
                                                replace('obj_range', var('left input'), var('right input'))
                                        with elif_(lt(var('field index'), 65)):
                                            replace('obj_state', var('left input'), var('right input'))
                                        with else_():
                                            replace('obj_subtype', var('left input'), var('right input'))
                                    with else_():
                                        replace('obj_timer', var('left input'), var('right input'))
                                with elif_(lt(var('field index'), 68)):
                                    replace('obj_top', var('left input'), var('right input'))
                                with else_():
                                    replace('obj_visible', var('left input'), var('right input'))
                            with elif_(lt(var('field index'), 73)):
                                with if_(lt(var('field index'), 72)):
                                    with if_(lt(var('field index'), 70)):
                                        replace('obj_vx', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 71)):
                                        replace('obj_vy', var('left input'), var('right input'))
                                    with else_():
                                        replace('obj_width', var('left input'), var('right input'))
                                with else_():
                                    replace('obj_x', var('left input'), var('right input'))
                            with elif_(lt(var('field index'), 74)):
                                replace('obj_y', var('left input'), var('right input'))
                            with elif_(lt(var('field index'), 86)):
                                with if_(lt(var('field index'), 81)):
                                    with if_(lt(var('field index'), 75)):
                                        replace('opening obj_active', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 78)):
                                        with if_(lt(var('field index'), 77)):
                                            with if_(lt(var('field index'), 76)):
                                                replace(
                                                    'opening obj_cooldown',
                                                    var('left input'),
                                                    var('right input'),
                                                )
                                            with else_():
                                                replace('opening obj_flip', var('left input'), var('right input'))
                                        with else_():
                                            replace('opening obj_frame', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 79)):
                                        replace('opening obj_range', var('left input'), var('right input'))
                                    with elif_(lt(var('field index'), 80)):
                                        replace('opening obj_state', var('left input'), var('right input'))
                                    with else_():
                                        replace('opening obj_timer', var('left input'), var('right input'))
                                with elif_(lt(var('field index'), 82)):
                                    replace('opening obj_visible', var('left input'), var('right input'))
                                with elif_(lt(var('field index'), 85)):
                                    with if_(lt(var('field index'), 84)):
                                        with if_(lt(var('field index'), 83)):
                                            replace('opening obj_vx', var('left input'), var('right input'))
                                        with else_():
                                            replace('opening obj_vy', var('left input'), var('right input'))
                                    with else_():
                                        replace('opening obj_x', var('left input'), var('right input'))
                                with else_():
                                    replace('opening obj_y', var('left input'), var('right input'))
                            with else_():
                                replace('water_surface', var('left input'), var('right input'))
                            remove('value stack', 'last')
                    with elif_(lt(var('operation id'), 27)):
                        set_('left input', item('value stack', text('last')))
                        with if_(eq(var('field index'), num(76))):
                            set_('obj_i', var('left input'))
                        with elif_(lt(var('field index'), 147)):
                            with if_(lt(var('field index'), 80)):
                                with if_(lt(var('field index'), 54)):
                                    with if_(lt(var('field index'), 17)):
                                        with if_(lt(var('field index'), 14)):
                                            with if_(lt(var('field index'), 3)):
                                                with if_(lt(var('field index'), 2)):
                                                    set_('BG cue act', var('left input'))
                                                with else_():
                                                    set_('BG cue scene', var('left input'))
                                            with elif_(lt(var('field index'), 10)):
                                                with if_(lt(var('field index'), 5)):
                                                    with if_(lt(var('field index'), 4)):
                                                        set_('air_action_used', var('left input'))
                                                    with else_():
                                                        set_('air_boost_ticks', var('left input'))
                                                with elif_(lt(var('field index'), 6)):
                                                    set_('air_dash_ticks', var('left input'))
                                                with elif_(lt(var('field index'), 7)):
                                                    set_('aiz_fg1', var('left input'))
                                                with elif_(lt(var('field index'), 8)):
                                                    set_('aiz_intro_bg', var('left input'))
                                                with elif_(lt(var('field index'), 9)):
                                                    set_('aiz_pal_shift', var('left input'))
                                                with else_():
                                                    set_('aiz_piece_slot', var('left input'))
                                            with elif_(lt(var('field index'), 13)):
                                                with if_(lt(var('field index'), 12)):
                                                    with if_(lt(var('field index'), 11)):
                                                        set_('aiz_world_state', var('left input'))
                                                    with else_():
                                                        set_('boost', var('left input'))
                                                with else_():
                                                    set_('boost_active', var('left input'))
                                            with else_():
                                                set_('camera_native_x', var('left input'))
                                        with elif_(lt(var('field index'), 15)):
                                            set_('camera_step', var('left input'))
                                        with elif_(lt(var('field index'), 16)):
                                            set_('camera_x', var('left input'))
                                        with else_():
                                            set_('camera_y', var('left input'))
                                    with elif_(lt(var('field index'), 31)):
                                        with if_(lt(var('field index'), 24)):
                                            with if_(lt(var('field index'), 19)):
                                                with if_(lt(var('field index'), 18)):
                                                    set_('coyote_ticks', var('left input'))
                                                with else_():
                                                    set_('dash_recovery_ticks', var('left input'))
                                            with elif_(lt(var('field index'), 22)):
                                                with if_(lt(var('field index'), 21)):
                                                    with if_(lt(var('field index'), 20)):
                                                        set_('edge_down', var('left input'))
                                                    with else_():
                                                        set_('facing', var('left input'))
                                                with else_():
                                                    set_('flying Tails flip', var('left input'))
                                            with elif_(lt(var('field index'), 23)):
                                                set_('flying Tails x', var('left input'))
                                            with else_():
                                                set_('flying Tails y', var('left input'))
                                        with elif_(lt(var('field index'), 26)):
                                            with if_(lt(var('field index'), 25)):
                                                set_('ground_speed', var('left input'))
                                            with else_():
                                                set_('grounded', var('left input'))
                                        with elif_(lt(var('field index'), 27)):
                                            set_('homing_active', var('left input'))
                                        with elif_(lt(var('field index'), 29)):
                                            with if_(lt(var('field index'), 28)):
                                                set_('hurt_active', var('left input'))
                                            with else_():
                                                set_('icz route avalanche', var('left input'))
                                        with elif_(lt(var('field index'), 30)):
                                            set_('icz route gate opened', var('left input'))
                                        with else_():
                                            set_('icz_act2_cave', var('left input'))
                                    with elif_(lt(var('field index'), 52)):
                                        with if_(lt(var('field index'), 41)):
                                            with if_(lt(var('field index'), 34)):
                                                with if_(lt(var('field index'), 33)):
                                                    with if_(lt(var('field index'), 32)):
                                                        set_('icz_act2_seam_palette', var('left input'))
                                                    with else_():
                                                        set_('icz_debris_index', var('left input'))
                                                with else_():
                                                    set_('icz_entry_age', var('left input'))
                                            with elif_(lt(var('field index'), 37)):
                                                with if_(lt(var('field index'), 35)):
                                                    set_('icz_entry_board_crash', var('left input'))
                                                with elif_(lt(var('field index'), 36)):
                                                    set_('icz_entry_board_frame', var('left input'))
                                                with else_():
                                                    set_('icz_entry_board_launched', var('left input'))
                                            with elif_(lt(var('field index'), 39)):
                                                with if_(lt(var('field index'), 38)):
                                                    set_('icz_entry_board_x', var('left input'))
                                                with else_():
                                                    set_('icz_entry_board_y', var('left input'))
                                            with elif_(lt(var('field index'), 40)):
                                                set_('icz_entry_phase', var('left input'))
                                            with else_():
                                                set_('icz_entry_ramp', var('left input'))
                                        with elif_(lt(var('field index'), 49)):
                                            with if_(lt(var('field index'), 45)):
                                                with if_(lt(var('field index'), 43)):
                                                    with if_(lt(var('field index'), 42)):
                                                        set_('icz_entry_snow_offset', var('left input'))
                                                    with else_():
                                                        set_('in_water', var('left input'))
                                                with elif_(lt(var('field index'), 44)):
                                                    set_('input_axis', var('left input'))
                                                with else_():
                                                    set_('launch_vx', var('left input'))
                                            with elif_(lt(var('field index'), 47)):
                                                with if_(lt(var('field index'), 46)):
                                                    set_('lbz2_bg_mode', var('left input'))
                                                with else_():
                                                    set_('lbz_egg_swapped', var('left input'))
                                            with elif_(lt(var('field index'), 48)):
                                                set_('lbz_intro', var('left input'))
                                            with else_():
                                                set_('lbz_intro_pose', var('left input'))
                                        with elif_(lt(var('field index'), 50)):
                                            set_('lbz_water_full', var('left input'))
                                        with elif_(lt(var('field index'), 51)):
                                            set_('lbzf platform scene', var('left input'))
                                        with else_():
                                            set_('lbzf scene slot', var('left input'))
                                    with elif_(lt(var('field index'), 53)):
                                        set_('media obj_active at target_index', var('left input'))
                                    with else_():
                                        set_('media obj_kind at lbz_elevator_rider', var('left input'))
                                with elif_(lt(var('field index'), 71)):
                                    with if_(lt(var('field index'), 70)):
                                        with if_(lt(var('field index'), 56)):
                                            with if_(lt(var('field index'), 55)):
                                                set_('media obj_kind at lbz_grapple_row', var('left input'))
                                            with else_():
                                                set_('media obj_range at lbz_elevator_rider', var('left input'))
                                        with elif_(lt(var('field index'), 57)):
                                            set_('media obj_range at lbz_grapple_row', var('left input'))
                                        with elif_(lt(var('field index'), 62)):
                                            with if_(lt(var('field index'), 59)):
                                                with if_(lt(var('field index'), 58)):
                                                    set_('mgz_button_y', var('left input'))
                                                with else_():
                                                    set_('mgz_capsule', var('left input'))
                                            with elif_(lt(var('field index'), 60)):
                                                set_('mgz_capsule_frame', var('left input'))
                                            with elif_(lt(var('field index'), 61)):
                                                set_('mgz_capsule_x', var('left input'))
                                            with else_():
                                                set_('mgz_capsule_y', var('left input'))
                                        with elif_(lt(var('field index'), 66)):
                                            with if_(lt(var('field index'), 64)):
                                                with if_(lt(var('field index'), 63)):
                                                    set_('mgz_collapse', var('left input'))
                                                with else_():
                                                    set_('mgz_tails', var('left input'))
                                            with elif_(lt(var('field index'), 65)):
                                                set_('mgz_tails_carry', var('left input'))
                                            with else_():
                                                set_('mgz_zoom', var('left input'))
                                        with elif_(lt(var('field index'), 68)):
                                            with if_(lt(var('field index'), 67)):
                                                set_('mgz_zoom_scale', var('left input'))
                                            with else_():
                                                set_('mgz_zoom_x', var('left input'))
                                        with elif_(lt(var('field index'), 69)):
                                            set_('mgz_zoom_y', var('left input'))
                                        with else_():
                                            set_('move_lock', var('left input'))
                                    with else_():
                                        set_('obj_ax', var('left input'))
                                with elif_(lt(var('field index'), 78)):
                                    with if_(lt(var('field index'), 75)):
                                        with if_(lt(var('field index'), 74)):
                                            with if_(lt(var('field index'), 73)):
                                                with if_(lt(var('field index'), 72)):
                                                    set_('obj_boss_controlled', var('left input'))
                                                with else_():
                                                    set_('obj_boss_defeated', var('left input'))
                                            with else_():
                                                set_('obj_boss_started', var('left input'))
                                        with else_():
                                            set_('obj_controlled', var('left input'))
                                    with elif_(lt(var('field index'), 77)):
                                        set_('obj_face_row', var('left input'))
                                    with else_():
                                        set_('obj_invincibility_ticks', var('left input'))
                                with elif_(lt(var('field index'), 79)):
                                    set_('obj_j', var('left input'))
                                with else_():
                                    set_('obj_platform_row', var('left input'))
                            with elif_(lt(var('field index'), 81)):
                                set_('obj_player_dy', var('left input'))
                            with elif_(lt(var('field index'), 91)):
                                with if_(lt(var('field index'), 90)):
                                    with if_(lt(var('field index'), 86)):
                                        with if_(lt(var('field index'), 85)):
                                            with if_(lt(var('field index'), 84)):
                                                with if_(lt(var('field index'), 82)):
                                                    set_('obj_player_pose', var('left input'))
                                                with elif_(lt(var('field index'), 83)):
                                                    set_('obj_projectile_slot', var('left input'))
                                                with else_():
                                                    set_('obj_shield', var('left input'))
                                            with else_():
                                                set_('obj_standing', var('left input'))
                                        with else_():
                                            set_('player_pose', var('left input'))
                                    with elif_(lt(var('field index'), 88)):
                                        with if_(lt(var('field index'), 87)):
                                            set_('player_x', var('left input'))
                                        with else_():
                                            set_('player_y', var('left input'))
                                    with elif_(lt(var('field index'), 89)):
                                        set_('previous_x', var('left input'))
                                    with else_():
                                        set_('previous_y', var('left input'))
                                with else_():
                                    set_(
                                        'result read Angel Island first encounter pre physics or',
                                        var('left input'),
                                    )
                            with elif_(lt(var('field index'), 135)):
                                with if_(lt(var('field index'), 127)):
                                    with if_(lt(var('field index'), 104)):
                                        with if_(lt(var('field index'), 98)):
                                            with if_(lt(var('field index'), 93)):
                                                with if_(lt(var('field index'), 92)):
                                                    set_('rings', var('left input'))
                                                with else_():
                                                    set_('rolling', var('left input'))
                                            with elif_(lt(var('field index'), 97)):
                                                with if_(lt(var('field index'), 95)):
                                                    with if_(lt(var('field index'), 94)):
                                                        set_('s3k_act_shown', var('left input'))
                                                    with else_():
                                                        set_('s3k_air_left', var('left input'))
                                                with elif_(lt(var('field index'), 96)):
                                                    set_('s3k_arctan_x', var('left input'))
                                                with else_():
                                                    set_('s3k_arctan_y', var('left input'))
                                            with else_():
                                                set_('s3k_boost_direction', var('left input'))
                                        with elif_(lt(var('field index'), 99)):
                                            set_('s3k_camera_follow_y', var('left input'))
                                        with elif_(lt(var('field index'), 103)):
                                            with if_(lt(var('field index'), 101)):
                                                with if_(lt(var('field index'), 100)):
                                                    set_('s3k_code_n', var('left input'))
                                                with else_():
                                                    set_('s3k_collision_plane', var('left input'))
                                            with elif_(lt(var('field index'), 102)):
                                                set_('s3k_death_cause', var('left input'))
                                            with else_():
                                                set_('s3k_display_act', var('left input'))
                                        with else_():
                                            set_('s3k_held_boost', var('left input'))
                                    with elif_(lt(var('field index'), 114)):
                                        with if_(lt(var('field index'), 109)):
                                            with if_(lt(var('field index'), 106)):
                                                with if_(lt(var('field index'), 105)):
                                                    set_('s3k_held_down', var('left input'))
                                                with else_():
                                                    set_('s3k_held_jump', var('left input'))
                                            with elif_(lt(var('field index'), 107)):
                                                set_('s3k_hurt_facing', var('left input'))
                                            with elif_(lt(var('field index'), 108)):
                                                set_('s3k_hurt_ticks', var('left input'))
                                            with else_():
                                                set_('s3k_idle_ticks', var('left input'))
                                        with elif_(lt(var('field index'), 110)):
                                            set_('s3k_intro_palette', var('left input'))
                                        with elif_(lt(var('field index'), 112)):
                                            with if_(lt(var('field index'), 111)):
                                                set_('s3k_level_started', var('left input'))
                                            with else_():
                                                set_('s3k_music_once_name', var('left input'))
                                        with elif_(lt(var('field index'), 113)):
                                            set_('s3k_music_override', var('left input'))
                                        with else_():
                                            set_('s3k_player_hold', var('left input'))
                                    with elif_(lt(var('field index'), 122)):
                                        with if_(lt(var('field index'), 118)):
                                            with if_(lt(var('field index'), 116)):
                                                with if_(lt(var('field index'), 115)):
                                                    set_('s3k_results_rank', var('left input'))
                                                with else_():
                                                    set_('s3k_results_ring', var('left input'))
                                            with elif_(lt(var('field index'), 117)):
                                                set_('s3k_results_time', var('left input'))
                                            with else_():
                                                set_('s3k_results_total', var('left input'))
                                        with elif_(lt(var('field index'), 120)):
                                            with if_(lt(var('field index'), 119)):
                                                set_('s3k_rng_word', var('left input'))
                                            with else_():
                                                set_('s3k_sensor_angle', var('left input'))
                                        with elif_(lt(var('field index'), 121)):
                                            set_('s3k_sensor_direction', var('left input'))
                                        with else_():
                                            set_('s3k_sensor_distance', var('left input'))
                                    with elif_(lt(var('field index'), 125)):
                                        with if_(lt(var('field index'), 124)):
                                            with if_(lt(var('field index'), 123)):
                                                set_('s3k_sensor_x', var('left input'))
                                            with else_():
                                                set_('s3k_sensor_y', var('left input'))
                                        with else_():
                                            set_('s3k_shield_action', var('left input'))
                                    with elif_(lt(var('field index'), 126)):
                                        set_('s3k_shield_ticks', var('left input'))
                                    with else_():
                                        set_('s3k_shield_used', var('left input'))
                                with elif_(lt(var('field index'), 134)):
                                    with if_(lt(var('field index'), 128)):
                                        set_('s3k_timer_ticks', var('left input'))
                                    with elif_(lt(var('field index'), 133)):
                                        with if_(lt(var('field index'), 131)):
                                            with if_(lt(var('field index'), 129)):
                                                set_('s3k_transition_lock', var('left input'))
                                            with elif_(lt(var('field index'), 130)):
                                                set_('s3k_transition_state', var('left input'))
                                            with else_():
                                                set_('s3k_transition_ticks', var('left input'))
                                        with elif_(lt(var('field index'), 132)):
                                            set_('s3k_wall_mode', var('left input'))
                                        with else_():
                                            set_('s3k_wall_offset', var('left input'))
                                    with else_():
                                        set_('s3k_water_running', var('left input'))
                                with else_():
                                    set_('s3k_water_visual_y', var('left input'))
                            with elif_(lt(var('field index'), 143)):
                                with if_(lt(var('field index'), 142)):
                                    with if_(lt(var('field index'), 139)):
                                        with if_(lt(var('field index'), 136)):
                                            set_('skid_active', var('left input'))
                                        with elif_(lt(var('field index'), 138)):
                                            with if_(lt(var('field index'), 137)):
                                                set_('skid_facing', var('left input'))
                                            with else_():
                                                set_('skid_ticks', var('left input'))
                                        with else_():
                                            set_('spin_charge', var('left input'))
                                    with elif_(lt(var('field index'), 141)):
                                        with if_(lt(var('field index'), 140)):
                                            set_('stomp_active', var('left input'))
                                        with else_():
                                            set_('surface_angle', var('left input'))
                                    with else_():
                                        set_('target_index', var('left input'))
                                with else_():
                                    set_('target_valid', var('left input'))
                            with elif_(lt(var('field index'), 146)):
                                with if_(lt(var('field index'), 144)):
                                    set_('target_x', var('left input'))
                                with elif_(lt(var('field index'), 145)):
                                    set_('target_y', var('left input'))
                                with else_():
                                    set_('traversal cnz cylinder', var('left input'))
                            with else_():
                                set_('traversal obj ay', var('left input'))
                        with elif_(lt(var('field index'), 148)):
                            set_('traversal obj i', var('left input'))
                        with elif_(lt(var('field index'), 149)):
                            set_('traversal tr family', var('left input'))
                        with elif_(lt(var('field index'), 151)):
                            with if_(lt(var('field index'), 150)):
                                set_('vx', var('left input'))
                            with else_():
                                set_('vy', var('left input'))
                        with elif_(lt(var('field index'), 153)):
                            with if_(lt(var('field index'), 152)):
                                set_('collision_radius', var('left input'))
                            with else_():
                                set_('invulnerable_ticks', var('left input'))
                        with elif_(lt(var('field index'), 154)):
                            set_('obj_enemy_defeats', var('left input'))
                        with else_():
                            set_('water_splash_ticks', var('left input'))
                        remove('value stack', 'last')
                    with elif_(lt(var('operation id'), 28)):
                        set_('left input', round_(item('value stack', text('last'))))
                        remove('value stack', 'last')
                        with if_(gt(var('left input'), 0)):
                            append('counted loop frames', var('left input'))
                        with else_():
                            change('program counter', var('field index'))
                    with else_():
                        with if_(eq(item('value stack', text('last')), 'true')):
                            change('program counter', var('field index'))
                        remove('value stack', 'last')
                with elif_(lt(var('operation id'), 31)):
                    with if_(lt(var('operation id'), 30)):
                        set_('program counter', num(-1))
                    with else_():
                        replace(
                            'scene registers',
                            var('field index'),
                            item('scene registers', var('field index')) + item('value stack', text('last')),
                        )
                        remove('value stack', 'last')
                with else_():
                    replace(
                        'simulation registers',
                        var('field index'),
                        item('simulation registers', var('field index')) + item('value stack', text('last')),
                    )
                    remove('value stack', 'last')
            with elif_(lt(var('operation id'), 39)):
                with if_(lt(var('operation id'), 33)):
                    append('value stack', var('field index'))
                with elif_(lt(var('operation id'), 38)):
                    with if_(lt(var('operation id'), 37)):
                        with if_(lt(var('operation id'), 34)):
                            set_('left input', item('value stack', text('last')))
                            call(
                                'use value %s of %s %s %s %s %s %s %s %s',
                                var('field index'),
                                abs_(var('left input')),
                                ceiling(var('left input')),
                                cos(var('left input')),
                                floor(var('left input')),
                                mathop('round', var('left input')),
                                sin(var('left input')),
                                sqrt(var('left input')),
                                text(''),
                            )
                            replace('value stack', text('last'), var('left input'))
                        with elif_(lt(var('operation id'), 36)):
                            with if_(lt(var('operation id'), 35)):
                                replace(
                                    'value stack',
                                    text('last'),
                                    not_(eq(item('value stack', text('last')), 'true')),
                                )
                            with else_():
                                replace('value stack', text('last'), round_(item('value stack', text('last'))))
                        with else_():
                            append(
                                'value stack',
                                item(
                                    'procedure argument frames',
                                    length('procedure argument frames') - var('field index'),
                                ),
                            )
                    with else_():
                        append('value stack', item('scene registers', var('field index')))
                with else_():
                    append('value stack', item('simulation registers', var('field index')))
            with elif_(lt(var('operation id'), 43)):
                with if_(lt(var('operation id'), 42)):
                    with if_(lt(var('operation id'), 40)):
                        with if_(gt(item('counted loop frames', text('last')), 1)):
                            replace(
                                'counted loop frames',
                                text('last'),
                                item('counted loop frames', text('last')) - 1,
                            )
                            change('program counter', var('field index'))
                        with else_():
                            remove('counted loop frames', 'last')
                    with elif_(lt(var('operation id'), 41)):
                        change('program counter', var('field index'))
                    with else_():
                        replace('scene registers', var('field index'), item('value stack', text('last')))
                        remove('value stack', 'last')
                with else_():
                    replace('simulation registers', var('field index'), item('value stack', text('last')))
                    remove('value stack', 'last')
            with elif_(lt(var('operation id'), 44)):
                with if_(eq(item('value stack', text('last')), 'false')):
                    change('program counter', var('field index'))
                remove('value stack', 'last')
            with elif_(lt(var('field index'), 65)):
                with if_(lt(var('field index'), 9)):
                    _push_variable_group(1)
                with elif_(lt(var('field index'), 17)):
                    _push_variable_group(2)
                with elif_(lt(var('field index'), 57)):
                    with if_(lt(var('field index'), 25)):
                        _push_variable_group(3)
                    with elif_(lt(var('field index'), 33)):
                        _push_variable_group(4)
                    with elif_(lt(var('field index'), 41)):
                        _push_variable_group(5)
                    with elif_(lt(var('field index'), 49)):
                        _push_variable_group(6)
                    with else_():
                        _push_variable_group(7)
                with else_():
                    _push_variable_group(8)
            with elif_(lt(var('field index'), 73)):
                _push_variable_group(9)
            with elif_(lt(var('field index'), 89)):
                with if_(lt(var('field index'), 81)):
                    _push_variable_group(10)
                with else_():
                    _push_variable_group(11)
            with elif_(lt(var('field index'), 121)):
                with if_(lt(var('field index'), 105)):
                    with if_(lt(var('field index'), 97)):
                        _push_variable_group(12)
                    with else_():
                        _push_variable_group(13)
                with elif_(lt(var('field index'), 113)):
                    _push_variable_group(14)
                with else_():
                    _push_variable_group(15)
            with elif_(lt(var('field index'), 129)):
                _push_variable_group(16)
            with elif_(lt(var('field index'), 137)):
                _push_variable_group(17)
            with else_():
                _push_variable_group(18)
            change('program counter', 1)
    set_('program counter', item('stored procedure return addresses', text('last')))
    remove('stored procedure return addresses', 'last')


@actor.define('run act %s at %s', 'act', 'entry', at=(20669, 224928))
def run_act_at():
    call('when %s = %s run code at %s', var('campaign act index'), arg('act'), arg('entry'))


@actor.define(
    'run stored %s count %s with %s %s %s %s',
    'entry',
    'count',
    'arg 1',
    'arg 2',
    'arg 3',
    'arg 4',
    at=(21925, 224928),
)
def run_stored_count_with():
    append('procedure argument frames', arg('arg 1'))
    with if_(gt(arg('count'), 1)):
        append('procedure argument frames', arg('arg 2'))
        with if_(gt(arg('count'), 2)):
            append('procedure argument frames', arg('arg 3'))
            with if_(gt(arg('count'), 3)):
                append('procedure argument frames', arg('arg 4'))
    call('run code at %s', arg('entry'))
    with repeat(arg('count')):
        remove('procedure argument frames', 'last')


@actor.define('read packed int %s', 'n', at=(23853, 224928))
def read_packed_int():
    set_('pack out', num(0))
    with repeat(arg('n')):
        set_(
            'pack out',
            var('pack out') * 67 + (index_of('pack alphabet', letter_of(var('pack pos'), var('pack buf'))) - 1),
        )
        change('pack pos', 1)


@actor.define('unpack stored value table %s', 't', at=(25804, 224928))
def unpack_stored_value_table():  # noqa: PLR0915
    set_('pack prev', num(0))
    set_('pack pos', num('1'))
    set_('pack end', length_of(var('pack buf')))
    with repeat_until(gt(var('pack pos'), var('pack end'))):
        set_('pack sym', index_of('pack alphabet', letter_of(var('pack pos'), var('pack buf'))))
        change('pack pos', 1)
        set_('pack len', num('1'))
        set_('pack step', num(0))
        with if_(lt(var('pack sym'), 46)):
            change('pack prev', var('pack sym') - 23)
            set_('pack val', var('pack prev'))
        with elif_(lt(var('pack sym'), 62)):
            call('read packed int %s', '1')
            change('pack prev', (var('pack sym') - 46) * 67 + var('pack out') - 535)
            set_('pack val', var('pack prev'))
        with elif_(lt(var('pack sym'), 64)):
            call('read packed int %s', 2)
            change('pack prev', (var('pack sym') - 62) * 4489 + var('pack out') - 4488)
            set_('pack val', var('pack prev'))
        with elif_(lt(var('pack sym'), 66)):
            call('read packed int %s', '1')
            set_('pack len', var('pack out') + 1)
            with if_(eq(var('pack sym'), num(64))):
                set_('pack val', var('pack prev'))
            with else_():
                set_('pack step', num('1'))
        with else_():
            call('read packed int %s', '1')
            with if_(eq(var('pack sym'), num(66))):
                change('pack out', 1)
            set_('pack val', '')
            with repeat(var('pack out')):
                set_('pack val', join(var('pack val'), letter_of(var('pack pos'), var('pack buf'))))
                change('pack pos', 1)
            with if_(eq(var('pack sym'), num(66))):
                change('pack val', 0)
                set_('pack prev', var('pack val'))
        with repeat(var('pack len')):
            with if_(eq(var('pack step'), num(1))):
                change('pack prev', 1)
                set_('pack val', var('pack prev'))
            with if_(lt(arg('t'), 3)):
                with if_(lt(arg('t'), 2)):
                    append('native command program', var('pack val'))
                with else_():
                    append('native command operands', var('pack val'))
            with elif_(lt(arg('t'), 4)):
                append('stored lookup data', var('pack val'))
            with elif_(lt(arg('t'), 5)):
                append('stored lookup offsets', var('pack val'))
            with elif_(lt(arg('t'), 6)):
                append('stored lookup lengths', var('pack val'))
            with elif_(lt(arg('t'), 10)):
                with if_(lt(arg('t'), 9)):
                    with if_(lt(arg('t'), 8)):
                        with if_(lt(arg('t'), 7)):
                            append('traversal row ids', var('pack val'))
                        with else_():
                            append('traversal row families', var('pack val'))
                    with else_():
                        append('traversal row expected kinds', var('pack val'))
                with else_():
                    append('pack field streams', var('pack val'))
            with elif_(lt(arg('t'), 13)):
                with if_(lt(arg('t'), 11)):
                    append('pack field offsets', var('pack val'))
                with elif_(lt(arg('t'), 12)):
                    append('pack lows', var('pack val'))
                with else_():
                    append('pack widths', var('pack val'))
            with elif_(lt(arg('t'), 15)):
                with if_(lt(arg('t'), 14)):
                    append('pack scales', var('pack val'))
                with else_():
                    append('pack text flags', var('pack val'))
            with else_():
                append('pack counts', var('pack val'))


@actor.define('unpack stored command tables', at=(27469, 224928))
def unpack_stored_command_tables():
    set_('pack ready', num('1'))
    set_('pack buf', item('command indices', 1))
    clear('command indices')
    set_('pack pos', num('1'))
    set_('pack end', length_of(var('pack buf')))
    with repeat_until(gt(var('pack pos'), var('pack end'))):
        set_('pack sym', index_of('pack alphabet', letter_of(var('pack pos'), var('pack buf'))))
        change('pack pos', 1)
        with if_(lt(var('pack sym'), 35)):
            append('command indices', var('pack sym'))
        with elif_(lt(var('pack sym'), 63)):
            call('read packed int %s', '1')
            append('command indices', 35 + (var('pack sym') - 35) * 67 + var('pack out'))
        with elif_(lt(var('pack sym'), 65)):
            call('read packed int %s', 2)
            append('command indices', 1911 + (var('pack sym') - 63) * 4489 + var('pack out'))
        with else_():
            call('read packed int %s', var('pack sym') - 64)
            set_('pack prev', length('command indices') - var('pack out') - 1)
            call('read packed int %s', '1')
            set_('pack len', var('pack out') + 3)
            with if_(eq(var('pack sym'), num(67))):
                change('pack len', 1)
            with repeat(var('pack len')):
                change('pack prev', 1)
                append('command indices', item('command indices', var('pack prev')))
    set_('pack buf', item('native command program', 1))
    clear('native command program')
    call('unpack stored value table %s', '1')
    set_('pack buf', item('native command operands', 1))
    clear('native command operands')
    call('unpack stored value table %s', 2)
    set_('pack buf', item('stored lookup data', 1))
    clear('stored lookup data')
    call('unpack stored value table %s', 3)
    set_('pack buf', item('stored lookup offsets', 1))
    clear('stored lookup offsets')
    call('unpack stored value table %s', 4)
    set_('pack buf', item('stored lookup lengths', 1))
    clear('stored lookup lengths')
    call('unpack stored value table %s', 5)
    set_('pack buf', '')
    with repeat(91083):
        append('direct instruction starts', 0)
    set_('field place', num(1))
    with repeat(length('native entry addresses')):
        replace('direct instruction starts', item('native entry addresses', var('field place')), '1')
        change('field place', 1)


@actor.define('release previous act commands', at=(15293, 284727))
def release_previous_act_commands():
    set_('action cursor', num('1'))
    with repeat(length('installed starts')):
        set_('action address', item('installed starts', var('action cursor')))
        with repeat(item('installed sizes', var('action cursor'))):
            replace('command indices', var('action address'), num(10))
            change('action address', 1)
        change('action cursor', 1)
    clear('installed starts')
    clear('installed sizes')


@actor.define('install active act commands', at=(16802, 284727))
def install_active_act_commands():
    set_('action cursor', num('1'))
    with repeat_until(gt(var('action cursor'), length('level encoded bytes'))):
        set_(
            'action address',
            add(
                add(
                    item('level encoded bytes', var('action cursor') + 0),
                    item('level encoded bytes', var('action cursor') + 1) * 256,
                ),
                item('level encoded bytes', var('action cursor') + 2) * 65536,
            ),
        )
        set_(
            'action count',
            add(
                item('level encoded bytes', var('action cursor') + 3),
                item('level encoded bytes', var('action cursor') + 4) * 256,
            ),
        )
        append('installed starts', var('action address'))
        append('installed sizes', var('action count'))
        change('action cursor', 5)
        with repeat(var('action count')):
            replace(
                'command indices',
                var('action address'),
                add(
                    item('level encoded bytes', var('action cursor') + 0),
                    item('level encoded bytes', var('action cursor') + 1) * 256,
                ),
            )
            change('action address', 1)
            change('action cursor', 2)
    clear('level encoded bytes')
    call('patch Island opening rock fragments')
    note(
        actor_data.baked_text('campaign_simulation.stored_code', 'Launch Base 2 patches note'),
        at=(17340, 285619),
        size=(360, 96),
        minimized=True,
    )
    with if_(eq(var('archive act'), num(12))):
        for address, entry in zip(LAUNCH_BASE_PATCHES[::2], LAUNCH_BASE_PATCHES[1::2], strict=True):
            replace('command indices', address, num(entry))


@actor.define(
    'advance a traversal instruction',
    at=(3526, 9792),
    note=Note(
        'Ride arithmetic, frequent object and player reads, and branches run here. The right input holds the '
        'dispatch code during selection. Other cases resume in the stored reader with the last comparison restored.',
        at=(3460, 9560),
        size=(390, 150),
    ),
)
def advance_a_traversal_instruction():  # noqa: PLR0915
    with if_(eq(var('program counter'), num(20351))):
        replace('simulation registers', 223, item('simulation registers', 223) + 1)
    with if_(eq(item('simulation registers', 223), num(0))):
        set_('program counter', num(20354))
    with else_():
        set_('cached 1', item('ride operations', item('simulation registers', 223)))
        replace('simulation registers', 224, var('cached 1'))
        with if_(and_(gt(var('cached 1'), 314), lt(var('cached 1'), 326))):
            call('update traversal register')
            set_('cached 2', item('ride values', item('ride right inputs', item('simulation registers', 223))))
            replace('simulation registers', 227, var('cached 2'))
            set_('cached 3', item('simulation registers', 228))
            replace('simulation registers', 470, var('cached 3') * var('cached 2'))
            with if_(lt(var('cached 1'), 323)):
                call(
                    'use value %s of %s %s %s %s %s %s %s %s',
                    var('cached 1') - 314,
                    var('cached 3') + var('cached 2'),
                    var('cached 3') - var('cached 2'),
                    eq(var('cached 3'), var('cached 2')),
                    item('simulation registers', 470),
                    lt(var('cached 3'), var('cached 2')),
                    var('cached 3') % var('cached 2'),
                    gt(var('cached 3'), var('cached 2')),
                    and_(eq(var('cached 3'), 'true'), eq(var('cached 2'), 'true')),
                )
            with else_():
                call(
                    'use value %s of %s %s %s %s %s %s %s %s',
                    var('cached 1') - 322,
                    floor(var('cached 3') / var('cached 2')),
                    var('cached 3') / var('cached 2'),
                    or_(eq(var('cached 3'), 'true'), eq(var('cached 2'), 'true')),
                    text(''),
                    text(''),
                    text(''),
                    text(''),
                    text(''),
                )
            replace('simulation registers', 226, var('left input'))
            call('commit traversal ride value')
        with elif_(gt(var('cached 1'), 314)):
            set_('program counter', num(18639))
        with elif_(gt(var('cached 1'), 0)):
            set_('right input', item('stored lookup data', item('stored lookup offsets', 417) + var('cached 1')))
            replace('simulation registers', 548, var('right input'))
            with if_(lt(var('right input'), 48)):
                set_('cached 2', item('stored lookup data', item('stored lookup offsets', 418) + var('cached 1')))
                replace('simulation registers', 550, var('cached 2'))
                with if_(lt(var('cached 2'), 2)):
                    replace('simulation registers', 549, var('traversal obj i'))
                with elif_(lt(var('cached 2'), 5)):
                    with if_(lt(var('cached 2'), 3)):
                        replace('simulation registers', 549, var('obj_i'))
                    with elif_(lt(var('cached 2'), 4)):
                        replace('simulation registers', 549, var('obj_j'))
                    with else_():
                        replace('simulation registers', 549, var('obj_platform_row'))
                with else_():
                    call('update traversal register')
                    replace('simulation registers', 445, var('traversal obj i') + item('simulation registers', 228))
                    with if_(lt(var('cached 2'), 6)):
                        replace('simulation registers', 549, item('simulation registers', 228))
                    with else_():
                        replace('simulation registers', 549, item('simulation registers', 445))
                with if_(lt(var('right input'), 10)):
                    set_('cached 2', item('simulation registers', 549))
                    with if_(lt(var('right input'), 9)):
                        call(
                            'use value %s of %s %s %s %s %s %s %s %s',
                            var('right input'),
                            item('obj_subtype', var('cached 2')),
                            item('obj_timer', var('cached 2')),
                            item('obj_state', var('cached 2')),
                            item('obj_vy', var('cached 2')),
                            item('obj_vx', var('cached 2')),
                            item('obj_y', var('cached 2')),
                            item('obj_flip', var('cached 2')),
                            item('obj_x', var('cached 2')),
                        )
                    with else_():
                        set_('left input', item('obj_origin_x', var('cached 2')))
                    replace('simulation registers', 226, var('left input'))
                    call('commit traversal ride value')
                with elif_(lt(var('right input'), 26)):
                    set_('program counter', num(18952))
                with else_():
                    set_('program counter', num(19080))
            with elif_(lt(var('right input'), 78)):
                with if_(lt(var('right input'), 62)):
                    with if_(lt(var('right input'), 56)):
                        call(
                            'use value %s of %s %s %s %s %s %s %s %s',
                            var('right input') - 47,
                            item('simulation registers', 54),
                            item('simulation registers', 55),
                            var('traversal obj ay'),
                            item('simulation registers', 142),
                            item('simulation registers', 49),
                            item('simulation registers', 50),
                            item('simulation registers', 57),
                            var('traversal obj i'),
                        )
                    with else_():
                        call(
                            'use value %s of %s %s %s %s %s %s %s %s',
                            var('right input') - 55,
                            var('player_x'),
                            var('obj_ax'),
                            item('scene registers', 127),
                            var('player_y'),
                            item('scene registers', 88),
                            item('simulation registers', 113),
                            text(''),
                            text(''),
                        )
                    replace('simulation registers', 226, var('left input'))
                    call('commit traversal ride value')
                with elif_(lt(var('right input'), 71)):
                    set_('program counter', num(19362))
                with else_():
                    set_('program counter', num(19487))
            with elif_(lt(var('right input'), 81)):
                with if_(lt(var('right input'), 79)):
                    call('update traversal register')
                    replace(
                        'simulation registers',
                        225,
                        item('ride destinations', item('simulation registers', 223)),
                    )
                    set_('left input', eq(item('simulation registers', 228), 'true'))
                    with if_(eq(var('left input'), 'false')):
                        set_('left input', item('simulation registers', 225) - 1)
                        replace('simulation registers', 223, var('left input'))
                with elif_(lt(var('right input'), 80)):
                    replace('simulation registers', 223, -1)
                with else_():
                    replace(
                        'simulation registers',
                        225,
                        item('ride destinations', item('simulation registers', 223)),
                    )
                    set_('left input', item('simulation registers', 225) - 1)
                    replace('simulation registers', 223, var('left input'))
                set_('program counter', num(20351))
            with else_():
                set_('program counter', num(19616))
        with else_():
            set_('program counter', num(18821))


@actor.define(
    'install stored command archive',
    at=(42500, 4424),
    note=Note(
        'Installs the 6 checked printable command and lookup tables from decoded records into the clone before '
        'unpack stored command tables runs. The sprite template keeps those lists empty so saves stay compact.',
        at=(43040, 4424),
        size=(360, 130),
    ),
)
def install_stored_command_archive():
    append('command indices', item('decoded records', 1))
    append('native command program', item('decoded records', 2))
    append('native command operands', item('decoded records', 3))
    append('stored lookup data', item('decoded records', 4))
    append('stored lookup offsets', item('decoded records', 5))
    append('stored lookup lengths', item('decoded records', 6))
    clear('decoded records')


@actor.define('step counted loop jump %s', 'loop offset', at=(44700, 80))
def step_counted_loop_jump():
    with if_(gt(item('counted loop frames', text('last')), text(1))):
        replace('counted loop frames', text('last'), item('counted loop frames', text('last')) - 1)
        change('program counter', arg('loop offset'))
    with else_():
        remove('counted loop frames', 'last')
        change('program counter', 3)


@actor.define('commit traversal ride value', at=(44700, 3144))
def commit_traversal_ride_value():
    set_('left input', item('ride destinations', item('simulation registers', 223)))
    set_('right input', item('simulation registers', 226))
    replace('ride values', var('left input'), var('right input'))
    set_('program counter', num(20351))


@actor.define('read stored opcode and field', at=(44700, 6904))
def read_stored_opcode_and_field():
    set_('operation id', item('native command program', var('simulation dictionary index')))
    set_('field index', item('native command operands', var('simulation dictionary index')))


@actor.define('update traversal register', at=(46900, 80))
def update_traversal_register():
    replace(
        'simulation registers',
        228,
        item('ride values', item('ride left inputs', item('simulation registers', 223))),
    )


@actor.define('run 4 stored routines %s %s %s %s', 'entry 1', 'entry 2', 'entry 3', 'entry 4', at=(46900, 5048))
def run_4_stored_routines():
    call('run code at %s', arg('entry 1'))
    call('run code at %s', arg('entry 2'))
    call('run code at %s', arg('entry 3'))
    call('run code at %s', arg('entry 4'))


@actor.define('run 2 stored routines %s %s', 'entry 1', 'entry 2', at=(46900, 6324))
def run_2_stored_routines():
    call('run code at %s', arg('entry 1'))
    call('run code at %s', arg('entry 2'))


@actor.define(
    'install stored table archive',
    at=(49300, 80),
    note=Note(
        'Unpacks 10 numeric traversal/pack tables (record 52 items 7..16 via unpack stored value table slots '
        '6..15) and copies pack strings and pack field names into clone-private lists before install stored '
        'command archive clears decoded records.',
        at=(49860, 80),
        size=(380, 130),
    ),
)
def install_stored_table_archive():
    with if_(gt(length('pack strings'), 0)):
        stop('this script')
    set_('archive row', num(7))
    with repeat(10):
        set_('pack buf', item('decoded records', var('archive row')))
        call('unpack stored value table %s', var('archive row') - 1)
        change('archive row', 1)
    set_('pack buf', '')
    with repeat(503):
        append('pack strings', item('decoded records', var('archive row')))
        change('archive row', 1)
    with repeat(186):
        append('pack field names', item('decoded records', var('archive row')))
        change('archive row', 1)


@actor.define('run act hook %s', 'slot', at=(64200, 4524))
def run_act_hook():
    with if_(and_(gt(var('campaign act index'), 0), lt(var('campaign act index'), 13))):
        set_('act hook entry', item('act hook entries', (arg('slot') - 1) * 12 + var('campaign act index')))
        with if_(gt(var('act hook entry'), 0)):
            call('run code at %s', var('act hook entry'))


@actor.define('run shared traversal move and ride steps', at=(64200, 6032))
def run_shared_traversal_move_and_ride_steps():
    set_(
        'cached 2',
        floor(item('traversal cnz sine', floor(item('obj_range', var('traversal obj i')) / 256) % 256 + 1) / 4),
    )


@actor.define('when %s = %s run code at %s', 'value', 'expected', 'command address', warp=False, at=(69200, 80))
def when_run_code_at():
    with if_(eq(arg('value'), arg('expected'))):
        call('run code at %s', arg('command address'))


@actor.define(
    'run code at %s and read the elevator rider',
    'command address',
    warp=False,
    at=(69200, 2688),
    note=Note(
        'Refresh the rider after each lift routine. Lift rows store the turn in obj_vx. Cups use 256 steps per '
        'revolution. Tubes use 256 steps per pose.',
        at=(69760, 2688),
        size=(360, 150),
        minimized=True,
    ),
)
def run_code_at_and_read_the_elevator_rider():
    call('run code at %s', arg('command address'))
    set_('lbz_elevator_rider', item('simulation registers', 920))
    with if_(gt(var('lbz_elevator_rider'), '0')):
        set_('Launch Base lift angle', item('obj_vx', var('lbz_elevator_rider')))
