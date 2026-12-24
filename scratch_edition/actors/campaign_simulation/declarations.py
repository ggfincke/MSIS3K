# scratch_edition/actors/campaign_simulation/declarations.py
# the campaign simulation sprite: declarations, media & workspace notes

from scratch_edition import actor_data, stored
from scratch_edition.actor import Sprite

DIRECTORY = stored.directory()

# stored field numbers of the rarely read lists, most used first, each beside the list it selects;
# 'read an uncommon list' finds a field's place here and reads its group of eight
UNCOMMON_LIST_FIELDS = (
    # group 1: places 1-8
    (474, 'active Island artwork'),
    (552, 'obj_home_frame'),
    (551, 'obj_home_flip'),
    (544, 'obj_dx'),
    (545, 'obj_dy'),
    (541, 'obj_contact_face'),
    (542, 'obj_contact_tick'),
    (561, 'obj_kind_id'),
    # group 2: places 9-16
    (553, 'obj_home_state'),
    (617, 'traversal draw x'),
    (473, 'act1_layout'),
    (562, 'obj_nearby'),
    (557, 'obj_is_platform'),
    (485, 'aiz_native_high'),
    (507, 'campaign nearby rows'),
    (546, 'obj_enemy'),
    # group 3: places 17-24
    (559, 'obj_is_target'),
    (601, 'ride values'),
    (490, 'aiz_native_priority'),
    (525, 'lbz_wait_x'),
    (597, 'ride destinations'),
    (472, 'act1_chunk_tiles'),
    (508, 'campaign solid rows'),
    (598, 'ride left inputs'),
    # group 4: places 25-32
    (433, 'Carnival points age'),
    (435, 'Carnival points y'),
    (526, 'lbz_wait_y'),
    (556, 'obj_is_face'),
    (600, 'ride right inputs'),
    (615, 'traversal draw kind'),
    (622, 'traversal row families'),
    (475, 'aiz_badnik_cat_dy'),
    # group 5: places 33-40
    (476, 'aiz_badnik_sine'),
    (503, 'campaign bin offsets'),
    (516, 'ice active fragments'),
    (550, 'obj_front'),
    (592, 'original enemy rows'),
    (595, 'ribot_swing_offset'),
    (609, 'snale_reflect_speed'),
    (613, 'traversal draw flip'),
    # group 6: places 41-48
    (614, 'traversal draw frame'),
    (618, 'traversal draw y'),
    (621, 'traversal row expected kinds'),
    (623, 'traversal row ids'),
    (434, 'Carnival points x'),
    (456, 'Island 1 art obj_slots'),
    (465, 'Island 1 source motion draw rows'),
    (467, 'Island 2 art obj_slots'),
    # group 7: places 49-56
    (470, 'Island 2 source motion draw rows'),
    (471, 'Island art cached source rows'),
    (501, 'campaign attracted rows'),
    (502, 'campaign bin first rows'),
    (504, 'campaign bin run lengths'),
    (509, 'campaign sparkle rows'),
    (515, 'enemy working object rows'),
    (527, 'level field sizes'),
    # group 8: places 57-64
    (558, 'obj_is_solid'),
    (587, 'original art token'),
    (588, 'original enemy left reach'),
    (591, 'original enemy right reach'),
    (596, 'ride const tables'),
    (599, 'ride operations'),
    (602, 's3k_air_frame'),
    (603, 's3k_air_routine'),
    # group 9: places 65-72
    (604, 's3k_air_x'),
    (605, 's3k_air_y'),
    (606, 's3k_heights'),
    (616, 'traversal draw row'),
    (500, 'aiz_world_s2_1_foreground_layout_0'),
    (524, 'lbz_egg_saved_cells'),
    (528, 'level field starts'),
    (529, 'level values'),
    # group 10: places 73-80
    (579, 'opening flight run lengths'),
    (580, 'opening flight starts'),
    (581, 'opening flight steps'),
    (582, 'opening obj_active'),
    (583, 'opening obj_state'),
    (584, 'opening obj_visible'),
    (585, 'opening obj_x'),
    (586, 'opening obj_y'),
)

# stored field numbers of the counted lists, each beside the list whose length it reports
COUNTED_LIST_FIELDS = (
    # group 1: places 1-8
    (3, 'Carnival points age'),
    (4, 'Carnival points x'),
    (24, 'Island 1 art obj_slots'),
    (28, 'Island 1 source motion draw rows'),
    (29, 'Island 2 art obj_slots'),
    (30, 'Island 2 source motion draw rows'),
    (31, 'Island art cached source rows'),
    (33, 'campaign attracted rows'),
    # group 2: places 9-16
    (36, 'campaign nearby rows'),
    (37, 'campaign solid rows'),
    (38, 'campaign sparkle rows'),
    (40, 'enemy working object rows'),
    (41, 'ice active fragments'),
    (45, 'lbz_wait_x'),
    (46, 'obj_nearby'),
    (47, 'obj_parent'),
    # group 3: places 17-22
    (48, 'obj_platforms'),
    (51, 's3k_air_frame'),
    (52, 's3k_air_routine'),
    (53, 's3k_air_x'),
    (54, 's3k_air_y'),
    (55, 'traversal draw row'),
)

actor = Sprite('Campaign Simulation', layer=1, visible=False)
actor.variables = {
    'campaign first spill': 0,
    'campaign wrap': 0,
    'campaign saved shift x': 0,
    'campaign saved shift y': 0,
    'campaign code result': 0,
    'campaign code text': 0,
    'campaign code issuer': 0,
    'campaign tile row': 0,
    'campaign active clone': 0,
    'campaign face y': 0,
    'campaign platform y': 0,
    'icz shaft landing roll': 0,
    'icz_debris_index': 0,
    's3k_char': 0,
    'traversal obj i': 0,
    'traversal tr family': 0,
    'traversal obj ay': 0,
    'traversal cnz cylinder': 0,
    's3k_arctan_x': 0,
    's3k_arctan_y': 0,
    's3k_arctan_ax': 0,
    's3k_arctan_ay': 0,
    'aiz_tb_way': 0,
    'level zone': 0,
    'level act': 0,
    'level status': 0,
    'active level': 0,
    'level stream': 0,
    'level field index': 0,
    'level symbol': 0,
    'level position': 0,
    'level number': 0,
    'level digits needed': 0,
    'level width': 0,
    'level low': 0,
    'level scale': 0,
    'level uses text': 0,
    'level count': 0,
    'level origin': 0,
    'level length': 0,
    'level distance': 0,
    'level decoded': 0,
    'level symbol offset': 0,
    'level entry': 0,
    'level value index': 0,
    'level busy': 0,
    'level transfer cursor': 0,
    'level transfer remaining': 0,
    'level transfer row': 0,
    'enc cue index': 0,
    'read multiply in s3k keys apply': 0,
    'read mathop in icz spawn traversal debris': 0,
    'read subtract in camera tick': 0,
    'read mathop in s3k directional face': 0,
    'result read route resolve breakable surfaces or': 0,
    'result read Angel Island first encounter pre physics or': 0,
    'result read s3k body contacts step and': 0,
    'result read physics tick mathop': 0,
    'result read s3k ground contact mod': 0,
    'art loaded act': 0,
    'art ready': 0,
    'art status': 'idle',
    'art pos': 0,
    'art end': 0,
    'art slot': 0,
    'art count': 0,
    'art low': 0,
    'art scale': 1,
    'art prev': 0,
    'art op': 0,
    'art n': 0,
    'art dist': 0,
    'art out': 0,
    'art s1': 1,
    'art s2': 0,
    'art act': 0,
    'art lists': 0,
    'art err': '',
    'art backup level transfer cursor': 0,
    'art backup level transfer row': 0,
    'hcz current bucket': 0,
    'hcz current bucket count': 0,
    'hcz current bucket cursor': 0,
    'simulation dictionary index': 0,
    'field index': 0,
    'program counter': 0,
    'left input': 0,
    'operation id': 0,
    'right input': 0,
    'stored call arg 3': 0,
    'lookup scan index': 0,
    'pack ready': 0,
    'pack buf': '',
    'pack pos': 0,
    'pack end': 0,
    'pack sym': 0,
    'pack len': 0,
    'pack out': 0,
    'pack prev': 0,
    'pack val': 0,
    'pack step': 0,
    'bank pos': 0,
    'bank slot': 0,
    'bank len': 0,
    'bank scale': 0,
    'bank prev': 0,
    'bank run': 0,
    'bank op': 0,
    'bank val': 0,
    'record start': 0,
    'record length': 0,
    'record id': 0,
    'record good': 0,
    'check sum': 0,
    'check weight': 0,
    'archive row': 0,
    'archive character': 0,
    'archive text': 0,
    'resident terrain': 0,
    'action cursor': 0,
    'action address': 0,
    'action count': 0,
    'spring patch cursor': 1,
    'spring patch slot': 0,
    'Island vine before': 0,
    'drain i': 0,
    'drain row': 0,
    'flip seg': 0,
    'rock i': 0,
    'rock row': 0,
    'rock x': 0,
    'rock y': 0,
    'rock art': 0,
    'spike hit': 0,
    'spike i': 0,
    'spike row': 0,
    'spike phase': 0,
    'spike offset': 0,
    'ship lead': 0,
    'reset cursor': 0,
    'ice lift i': 0,
    'ice lift stand': 0,
    'ice lift timer': 0,
    'ice plank dx': 0,
    'ice plank dy': 0,
    'ride control owned': 0,
    'pushed rock x': 0,
    'pushed rock y': 0,
    'pushed rock range': 0,
    'boost fx was': 0,
    'private array': 0,
    'array position': 0,
    'new array start': 0,
    'menu return phase': 'select',
    'platform sync cursor': 0,
    'platform sync row': 0,
    'Island forced roll': 0,
    'Island patch cursor': 0,
    'hcz tension phase': 0,
    'mud_last_act': 0,
    'mud_last_respawn': 0,
    'mud_tb_done': 0,
    'MGZ rising anim sync': 0,
    'CNZ2 draw i': 0,
    'CNZ2 draw row': 0,
    'CNZ2 draw costume': 0,
    'recessed spring forward dx': 0,
    'act hook entry': 0,
    'cached 1': 0,
    'cached 2': 0,
    'cached 3': 0,
    'cached 4': 0,
    'cached 5': 0,
    'cached 6': 0,
    'field place': 0,
}
actor.lists = {
    'obj_home_x': [],
    'obj_home_y': [],
    'obj_home_flip': [],
    'obj_home_frame': [],
    'obj_home_state': [],
    'obj_kind': [],
    'obj_kind_id': [],
    'obj_x': [],
    'obj_y': [],
    'obj_origin_x': [],
    'obj_origin_y': [],
    'obj_subtype': [],
    'obj_flip': [],
    'obj_flip_y': [],
    'obj_active': [],
    'obj_cooldown': [],
    'obj_state': [],
    'obj_timer': [],
    'obj_frame': [],
    'obj_vx': [],
    'obj_vy': [],
    'obj_dx': [],
    'obj_dy': [],
    'obj_parent': [],
    'obj_enemy': [],
    'obj_visible': [],
    'obj_width': [],
    'obj_top': [],
    'obj_range': [],
    'obj_contact_face': [],
    'obj_contact_tick': [],
    'obj_sheet': [],
    'obj_is_platform': [],
    'obj_is_solid': [],
    'obj_is_face': [],
    'obj_is_target': [],
    'obj_front': [],
    'obj_nearby': [],
    'obj_nearby_paths': [],
    'obj_slots': [],
    'obj_platforms': [],
    'campaign slugs': actor_data.baked_list('campaign_simulation', 'campaign slugs'),
    'campaign bin offsets': [],
    'campaign bin first rows': [],
    'campaign bin run lengths': [],
    'campaign spill starts': actor_data.baked_list('campaign_simulation', 'campaign spill starts'),
    'campaign nearby rows': [],
    'campaign solid rows': [],
    'campaign sparkle rows': [],
    'campaign attracted rows': [],
    'obj_face_slope_dash-trigger': actor_data.baked_list('campaign_simulation', 'obj_face_slope_dash-trigger'),
    'ice active fragments': [],
    'icz_cork_heights': actor_data.baked_list('campaign_simulation', 'icz_cork_heights'),
    'icz_cube_offset_x': actor_data.baked_list('campaign_simulation', 'icz_cube_offset_x'),
    'icz_cube_offset_y': actor_data.baked_list('campaign_simulation', 'icz_cube_offset_y'),
    'icz_cube_speed_x': actor_data.baked_list('campaign_simulation', 'icz_cube_speed_x'),
    'icz_cube_speed_y': actor_data.baked_list('campaign_simulation', 'icz_cube_speed_y'),
    'icz_wall_offset_x': actor_data.baked_list('campaign_simulation', 'icz_wall_offset_x'),
    'icz_wall_offset_y': actor_data.baked_list('campaign_simulation', 'icz_wall_offset_y'),
    'icz_shard_vx': actor_data.baked_list('campaign_simulation', 'icz_shard_vx'),
    'icz_shard_vy': actor_data.baked_list('campaign_simulation', 'icz_shard_vy'),
    'traversal near move': [],
    's3k_arctan_table': [],
    'Carnival points age': [],
    'Carnival points x': [],
    'Carnival points y': [],
    'aiz_tb_rock_start': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_start'),
    'aiz_tb_rock_count': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_count'),
    'aiz rock pool starts': actor_data.baked_list('campaign_simulation', 'aiz rock pool starts'),
    'aiz_tb_rock_frame': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_frame'),
    'aiz_tb_rock_vx': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_vx'),
    'aiz_tb_rock_dx': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_dx'),
    'aiz_tb_rock_dy': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_dy'),
    'aiz_tb_rock_vy': actor_data.baked_list('campaign_simulation', 'aiz_tb_rock_vy'),
    'opening flight run lengths': [],
    'opening flight starts': [],
    'opening flight steps': [],
    'ride operations': [],
    'ride destinations': [],
    'ride left inputs': [],
    'ride right inputs': [],
    'ride values': actor_data.baked_list('campaign_simulation', 'ride values'),
    'level values': [],
    'level field starts': [],
    'level field sizes': [],
    'level encoded bytes': [],
    'act1_chunk_tiles': [],
    'act1_collision_indices': [],
    's3k_heights': [],
    's3k_rotated_heights': [],
    's3k_angles': [],
    'aiz_native_high': [],
    'aiz_native_priority': [],
    'mgz2_chunk_art': [],
    'cnz_terrain_low_cell': [],
    'aiz_ta_collapse_slope': actor_data.baked_list('campaign_simulation', 'aiz_ta_collapse_slope'),
    'aiz_world_s2_1_foreground_layout_0': [],
    'enc cue kind': actor_data.baked_list('campaign_simulation', 'enc cue kind'),
    'enc cue period': actor_data.baked_list('campaign_simulation', 'enc cue period'),
    'enc cue sound': actor_data.baked_list('campaign_simulation', 'enc cue sound'),
    'aiz_badnik_cat_dy': [],
    'aiz_badnik_sine': [],
    'lbz_wait_x': [],
    'lbz_wait_y': [],
    'ribot_swing_offset': [],
    'snale_reflect_speed': [],
    'original enemy rows': [],
    'original enemy left reach': [],
    'original enemy right reach': [],
    'original art token': [],
    'Island 1 art obj_slots': [],
    'Island 1 source motion draw rows': [],
    'Island 2 art obj_slots': [],
    'Island 2 source motion draw rows': [],
    'match traversal tr family choices': actor_data.baked_list('campaign_simulation', 'match traversal tr family choices'),
    'match enc attack choices': actor_data.baked_list('campaign_simulation', 'match enc attack choices'),
    'match enc attack choices 2': actor_data.baked_list('campaign_simulation', 'match enc attack choices 2'),
    'match floor choices': actor_data.baked_list('campaign_simulation', 'match floor choices'),
    'match s3k_air_read choices': actor_data.baked_list('campaign_simulation', 'match s3k_air_read choices'),
    'match s3k_air_state choices': actor_data.baked_list('campaign_simulation', 'match s3k_air_state choices'),
    'match obj_state choices 2': actor_data.baked_list('campaign_simulation', 'match obj_state choices 2'),
    'match obj_shield choices': actor_data.baked_list('campaign_simulation', 'match obj_shield choices'),
    'match s3k_air_state choices 2': actor_data.baked_list('campaign_simulation', 'match s3k_air_state choices 2'),
    'match s3k_air_state choices 3': actor_data.baked_list('campaign_simulation', 'match s3k_air_state choices 3'),
    'match enc attack choices 3': actor_data.baked_list('campaign_simulation', 'match enc attack choices 3'),
    'match enc attack choices 4': actor_data.baked_list('campaign_simulation', 'match enc attack choices 4'),
    'match campaign zone choices': actor_data.baked_list('campaign_simulation', 'match campaign zone choices'),
    'match campaign phase choices': actor_data.baked_list('campaign_simulation', 'match campaign phase choices'),
    'match s3k_code_ok choices': actor_data.baked_list('campaign_simulation', 'match s3k_code_ok choices'),
    'match campaign act index choices': actor_data.baked_list('campaign_simulation', 'match campaign act index choices'),
    'art buf': [],
    'hcz current bucket starts': actor_data.baked_list('campaign_simulation', 'hcz current bucket starts'),
    'hcz current bucket counts': actor_data.baked_list('campaign_simulation', 'hcz current bucket counts'),
    'hcz current bucket rows': actor_data.baked_list('campaign_simulation', 'hcz current bucket rows'),
    'enemy working object rows': [],
    'ride const tables': [],
    'Island art cached source rows': [],
    'active Island artwork': [],
    'command indices': [],
    'counted loop frames': [],
    'native command operands': [],
    'native command program': [],
    'procedure argument frames': [],
    'value stack': [],
    'simulation registers': actor_data.baked_list('campaign_simulation', 'simulation registers'),
    'stored argument counts': [],
    'stored procedure return addresses': [],
    'stored lookup data': [],
    'stored lookup offsets': [],
    'stored lookup lengths': [],
    'pack alphabet': actor_data.baked_list('campaign_simulation', 'pack alphabet'),
    'record start directory': DIRECTORY['record start directory'],
    'record size directory': DIRECTORY['record size directory'],
    'record adler directory': DIRECTORY['record adler directory'],
    'decoded records': [],
    'installed starts': [],
    'installed sizes': [],
    'direct instruction starts': [],
    'Hydrocity machinery kinds': actor_data.baked_list('campaign_simulation', 'Hydrocity machinery kinds'),
    'Hydrocity machinery by row': [],
    'Marble machinery kinds': actor_data.baked_list('campaign_simulation', 'Marble machinery kinds'),
    'Marble machinery by row': [],
    'Island vine grip ticks': actor_data.baked_list('campaign_simulation', 'Island vine grip ticks'),
    'spring patch slots': actor_data.baked_list('campaign_simulation', 'spring patch slots'),
    'spring patch ops': actor_data.baked_list('campaign_simulation', 'spring patch ops'),
    'spring patch dsts': actor_data.baked_list('campaign_simulation', 'spring patch dsts'),
    'spring patch lhs': actor_data.baked_list('campaign_simulation', 'spring patch lhs'),
    'spring patch rhs': actor_data.baked_list('campaign_simulation', 'spring patch rhs'),
    'drain rows': actor_data.baked_list('campaign_simulation', 'drain rows'),
    'drain poses': actor_data.baked_list('campaign_simulation', 'drain poses'),
    'spike poses': actor_data.baked_list('campaign_simulation', 'spike poses'),
    'moving spike starts': actor_data.baked_list('campaign_simulation', 'moving spike starts'),
    'moving spike counts': actor_data.baked_list('campaign_simulation', 'moving spike counts'),
    'moving spike rows': actor_data.baked_list('campaign_simulation', 'moving spike rows'),
    'moving spike sideways': actor_data.baked_list('campaign_simulation', 'moving spike sideways'),
    'moving spike offsets': actor_data.baked_list('campaign_simulation', 'moving spike offsets'),
    'ship reset': actor_data.baked_list('campaign_simulation', 'ship reset'),
    'Island zero regs': actor_data.baked_list('campaign_simulation', 'Island zero regs'),
    'ice lift rows': actor_data.baked_list('campaign_simulation', 'ice lift rows'),
    'ice lift speeds': actor_data.baked_list('campaign_simulation', 'ice lift speeds'),
    'aiz rock prompt rows': actor_data.baked_list('campaign_simulation', 'aiz rock prompt rows'),
    'private values': actor_data.baked_list('campaign_simulation', 'private values'),
    'array starts': actor_data.baked_list('campaign_simulation', 'array starts'),
    'array sizes': actor_data.baked_list('campaign_simulation', 'array sizes'),
    'array space': actor_data.baked_list('campaign_simulation', 'array space'),
    'append array slots': actor_data.baked_list('campaign_simulation', 'append array slots'),
    'clear array slots': actor_data.baked_list('campaign_simulation', 'clear array slots'),
    'get array slots': actor_data.baked_list('campaign_simulation', 'get array slots'),
    'count array slots': actor_data.baked_list('campaign_simulation', 'count array slots'),
    'put array slots': actor_data.baked_list('campaign_simulation', 'put array slots'),
    'traversal row ids': [],
    'traversal row families': [],
    'traversal row expected kinds': [],
    'pack field streams': [],
    'pack field offsets': [],
    'pack lows': [],
    'pack widths': [],
    'pack scales': [],
    'pack text flags': [],
    'pack counts': [],
    'pack strings': [],
    'pack field names': [],
    'Island opening rock patches': actor_data.baked_list('campaign_simulation', 'Island opening rock patches'),
    'CNZ2 story draw rows': actor_data.baked_list('campaign_simulation', 'CNZ2 story draw rows'),
    'act hook entries': actor_data.baked_list('campaign_simulation', 'act hook entries'),
    'uncommon list fields': [field for field, _ in UNCOMMON_LIST_FIELDS],
    'counted list fields': [field for field, _ in COUNTED_LIST_FIELDS],
    'native entry addresses': actor_data.baked_list('campaign_simulation', 'native entry addresses'),
}
actor.costumes = actor_data.costumes('campaign_simulation')
actor.note(
    'Traversal row operations. Each command uses the original live field.\n'
    '121  read spin_charge\n'
    '122  read traversal aiz vine angle\n'
    '123  read traversal cnz cyl offset\n'
    '124  read traversal cnz cylinder\n'
    '125  read traversal obj trigger bits\n'
    '126  read water_splash_ticks\n'
    '127  write row obj_timer traversal obj i\n'
    '128  data_setvariableto traversal obj ax\n'
    '129  data_setvariableto vx\n'
    '130  data_setvariableto vy\n'
    '131  data_setvariableto traversal obj ay\n'
    '132  write row obj_state traversal obj i\n'
    '133  data_setvariableto ground_speed\n'
    '134  data_setvariableto grounded\n'
    '135  data_setvariableto obj_ax\n'
    '136  write row obj_y traversal obj i\n'
    '137  data_setvariableto rolling\n'
    '138  data_setvariableto obj_ay\n'
    '139  write row obj_x traversal obj i\n'
    '140  write row obj_vy traversal obj i\n'
    '141  data_setvariableto obj_standing\n'
    '142  data_setvariableto player_x\n'
    '143  data_setvariableto player_y\n'
    '144  data_setvariableto traversal aiz ta b\n'
    '145  data_setvariableto z_prev\n'
    '146  write row mgz_top_rail_t obj_j\n'
    '147  write row obj_vx obj_i\n'
    '148  write row obj_vy obj_i\n'
    '149  data_setvariableto edge_z\n'
    '150  write row obj_vx traversal obj i\n'
    '151  data_setvariableto obj_controlled\n'
    '152  data_setvariableto player_pose\n'
    '153  write row obj_timer obj_i\n'
    '154  data_setvariableto facing\n'
    '155  data_setvariableto mgz_carry_a\n'
    '156  data_setvariableto traversal aiz ta l\n'
    '157  data_setvariableto traversal icz lift speed\n'
    '158  write row obj_frame traversal obj i\n'
    '159  write row obj_y obj_i\n'
    '160  data_setvariableto air_boost_ticks\n'
    '161  data_setvariableto air_dash_ticks\n'
    '162  data_setvariableto boost_active\n'
    '163  data_setvariableto homing_active\n'
    '164  data_setvariableto mgz_carry_row\n'
    '165  data_setvariableto obj_bar_y\n'
    '166  data_setvariableto spin_charge\n'
    '167  data_setvariableto stomp_active\n'
    '168  data_setvariableto jump_cut_possible\n'
    '169  write row mgz_top_rail_phase obj_j\n'
    '170  write row obj_x obj_i\n'
    '171  data_changevariableby obj_bar_y\n'
    '172  data_changevariableby vy\n'
    '173  data_setvariableto s3k_jumping\n'
    '174  data_setvariableto traversal aiz ta step\n'
    '175  data_setvariableto traversal aiz vine\n'
    '176  data_setvariableto traversal obj phase\n'
    '177  write row mgz_top_gvel obj_j\n'
    '178  write row mgz_top_launched obj_j\n'
    '179  write row obj_state obj_i\n'
    '180  data_changevariableby traversal icz lift speed\n'
    '181  data_setvariableto air_action_used\n'
    '182  data_setvariableto air_boost_used\n'
    '183  data_setvariableto coyote_ticks\n'
    '184  data_setvariableto dash_recovery_ticks\n'
    '185  data_setvariableto jump_buffer\n'
    '186  data_setvariableto obj_bar\n'
    '187  data_setvariableto skid_active\n'
    '188  data_setvariableto traversal icz bridge load\n'
    '189  write row mgz_top_spin obj_j\n'
    '190  data_changevariableby traversal obj j\n'
    '191  data_setvariableto campaign control owned\n'
    '192  data_setvariableto hcz_tunnel_steps\n'
    '193  data_setvariableto launch_preserve_vx\n'
    '194  data_setvariableto launch_vx\n'
    '195  data_setvariableto launch_vy\n'
    '196  data_setvariableto mgz_top_side\n'
    '197  data_setvariableto obj_bar_facing\n'
    '198  data_setvariableto obj_distance\n'
    '199  data_setvariableto s3k_collision_plane\n'
    '200  data_setvariableto traversal aiz ta k\n'
    '201  data_setvariableto traversal mgz pulley\n'
    '202  data_setvariableto traversal obj grab\n'
    '203  write row mgz_top_angle obj_j\n'
    '204  write row mgz_top_rail obj_j\n'
    '205  write row obj_active obj_i\n'
    '206  write row obj_contact_tick traversal obj i\n'
    '207  write row obj_cooldown traversal obj i\n'
    '208  write row obj_top obj_i\n'
    '209  write row obj_visible obj_i\n'
    '210  data_changevariableby hcz_route_current\n'
    '211  data_changevariableby invulnerable_ticks\n'
    '212  data_changevariableby mgz_rail_scan\n'
    '213  data_changevariableby obj_hand_launches\n'
    '214  data_changevariableby obj_tunnel_entries\n'
    '215  data_changevariableby s3k_shoes_ticks\n'
    '216  data_changevariableby traversal obj fan ticks\n'
    '217  data_changevariableby vx\n'
    '218  data_changevariableby water_splash_ticks\n'
    '219  data_setvariableto hcz_tunnel_axis\n'
    '220  data_setvariableto hit_request\n'
    '221  data_setvariableto input_axis\n'
    '222  data_setvariableto launch_spring_horizontal\n'
    '223  data_setvariableto obj_tunnel\n'
    '224  data_setvariableto obj_tunnel_fan\n'
    '225  data_setvariableto obj_tunnel_vx\n'
    '226  data_setvariableto obj_tunnel_vy\n'
    '227  data_setvariableto s3k_boost_direction\n'
    '228  data_setvariableto s3k_ground_attached\n'
    '229  data_setvariableto s3k_hand_assist_dir\n'
    '230  data_setvariableto s3k_hand_assist_ticks\n'
    '231  data_setvariableto s3k_raw_input_axis\n'
    '232  data_setvariableto s3k_sensor_angle\n'
    '233  data_setvariableto s3k_sensor_direction\n'
    '234  data_setvariableto s3k_sensor_distance\n'
    '235  data_setvariableto s3k_sensor_found\n'
    '236  data_setvariableto s3k_sensor_mask\n'
    '237  data_setvariableto s3k_sensor_max\n'
    '238  data_setvariableto s3k_sensor_min\n'
    '239  data_setvariableto s3k_sensor_x\n'
    '240  data_setvariableto s3k_sensor_y',
    at=(3132, 202985),
    size=(440, 270),
    minimized=True,
)
actor.note(
    'Traversal row operations. Each command uses the original live field.\n'
    '241  data_setvariableto s3k_water_running\n'
    '242  data_setvariableto surface_angle\n'
    '243  data_setvariableto target_valid\n'
    '244  data_setvariableto traversal aiz forced roll\n'
    '245  data_setvariableto traversal aiz ta h\n'
    '246  data_setvariableto traversal aiz vine spin frame\n'
    '247  data_setvariableto traversal cnz cyl angle\n'
    '248  data_setvariableto traversal cnz cylinder\n'
    '249  data_setvariableto traversal icz lift acceleration\n'
    '250  data_setvariableto traversal icz lift distance\n'
    '251  data_setvariableto traversal mgz carry row\n'
    '252  data_setvariableto traversal obj fan family previous\n'
    '253  data_setvariableto traversal obj fan family\n'
    '254  data_setvariableto traversal obj fan\n'
    '255  data_setvariableto traversal obj j\n'
    '256  write row obj_contact_face traversal obj i\n'
    '257  write row obj_visible traversal obj i\n'
    '258  unless\n'
    '259  operator_not\n'
    '260  data_itemoflist mgz_rails\n'
    '261  operator_mathop abs\n'
    '262  read offset row obj_timer traversal obj i\n'
    '263  data_itemoflist traversal aiz sine\n'
    '264  data_itemoflist obj_x\n'
    '265  data_itemoflist obj_y\n'
    '266  read offset row obj_home_x traversal obj i\n'
    '267  data_itemoflist obj_timer\n'
    '268  operator_mathop floor\n'
    '269  data_itemoflist hcz current fan\n'
    '270  data_itemoflist obj_state\n'
    '271  data_itemoflist obj_flip\n'
    '272  data_itemoflist obj_origin_x\n'
    '273  data_itemoflist obj_origin_y\n'
    '274  data_itemoflist traversal lbz deck wave 128\n'
    '275  read offset row obj_state traversal obj i\n'
    '276  read offset row obj_x traversal obj i\n'
    '277  read offset row obj_y traversal obj i\n'
    '278  data_itemoflist hcz current bottom\n'
    '279  data_itemoflist hcz current top\n'
    '280  data_itemoflist obj_vx\n'
    '281  operator_mathop cos\n'
    '282  read offset row obj_vy traversal obj i\n'
    '283  data_itemoflist hcz current axis\n'
    '284  data_itemoflist hcz current center entry\n'
    '285  data_itemoflist hcz current left\n'
    '286  data_itemoflist hcz current right\n'
    '287  data_itemoflist hcz current vx\n'
    '288  data_itemoflist hcz current vy\n'
    '289  data_itemoflist mgz_gate_release\n'
    '290  data_itemoflist traversal aiz ta spin dx\n'
    '291  data_itemoflist traversal aiz ta spin dy\n'
    '292  data_itemoflist traversal aiz ta spin frames\n'
    '293  data_itemoflist traversal lbz deck sag\n'
    '294  data_itemoflist traversal lbz deck wave 64\n'
    '295  operator_mathop ceiling\n'
    '296  operator_mathop sin\n'
    '297  read offset row obj_vx traversal obj i\n'
    '298  write offset row obj_timer traversal obj i\n'
    '299  write offset row obj_x traversal obj i\n'
    '300  write offset row obj_visible traversal obj i\n'
    '301  write offset row obj_y traversal obj i\n'
    '302  data_replaceitemoflist obj_cooldown\n'
    '303  data_replaceitemoflist obj_x\n'
    '304  data_replaceitemoflist obj_y\n'
    '305  data_replaceitemoflist obj_state\n'
    '306  write offset row obj_vy traversal obj i\n'
    '307  data_replaceitemoflist obj_frame\n'
    '308  data_replaceitemoflist obj_origin_x\n'
    '309  data_replaceitemoflist obj_origin_y\n'
    '310  data_replaceitemoflist obj_visible\n'
    '311  data_replaceitemoflist obj_vx\n'
    '312  write offset row obj_frame traversal obj i\n'
    '313  write offset row obj_state traversal obj i\n'
    '314  write offset row obj_vx traversal obj i\n'
    '315  operator_add\n'
    '316  operator_subtract\n'
    '317  operator_equals\n'
    '318  operator_multiply\n'
    '319  operator_lt\n'
    '320  operator_mod\n'
    '321  operator_gt\n'
    '322  operator_and\n'
    '323  row math floor operator_divide\n'
    '324  operator_divide\n'
    '325  operator_or\n'
    '326  row math abs operator_subtract\n'
    '327  row math cos operator_multiply\n'
    '328  row math floor operator_multiply\n'
    '329  row math sqrt operator_add\n'
    '330  row math ceiling operator_divide\n'
    '331  row math floor operator_subtract\n'
    '332  row math sin operator_multiply',
    at=(3132, 203285),
    size=(440, 270),
    minimized=True,
)
