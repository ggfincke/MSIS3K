# scratch_edition/actors/campaign_simulation/level_data.py
# campaign simulation custom blocks: level records, archive pages and decoded field tables

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import UNCOMMON_LIST_FIELDS, actor
from scratch_edition.blocks import (
    add, and_, append, arg, broadcast_and_wait, call, change, clear, elif_, else_, eq, floor, gt, if_, index_of,
    item, join, length, letter_of, lt, mul, not_, Note, note, num, or_, random, repeat, repeat_until, replace, say,
    set_, show, sub, text, var, wait_until,
)

# object table columns read in source order by the three strided passes, one list per column
ACTIVE_OBJECT_COLUMNS = (
    'obj_active', 'obj_contact_face', 'obj_contact_tick', 'obj_cooldown', 'obj_dx', 'obj_dy', 'obj_enemy', 'obj_flip',
    'obj_flip_y', 'obj_frame',
)
HOME_OBJECT_COLUMNS = (
    'obj_home_flip', 'obj_home_frame', 'obj_home_state', 'obj_home_x', 'obj_home_y', 'obj_is_face', 'obj_is_platform',
    'obj_is_solid', 'obj_is_target',
)
PLACED_OBJECT_COLUMNS = (
    'obj_kind_id', 'obj_origin_x', 'obj_origin_y', 'obj_parent', 'obj_range', 'obj_sheet', 'obj_state', 'obj_subtype',
    'obj_timer', 'obj_top', 'obj_visible', 'obj_vx', 'obj_vy', 'obj_width',
    # skip the four window fields but advance over each in the stored row
    None, None, None, None,
    'obj_x', 'obj_y',
)
# collision tables copied whole, as pack field name -> destination list
COLLISION_FIELD_LISTS = (
    ('collision/layout', 'act1_layout'),
    ('collision/tiles', 'act1_chunk_tiles'),
    ('collision/indices', 'act1_collision_indices'),
    ('collision/heights', 's3k_heights'),
    ('collision/rotated', 's3k_rotated_heights'),
    ('collision/angles', 's3k_angles'),
)


def _clear_object_columns(columns):
    """Record a clear for every kept column list, in column order."""
    for list_name in columns:
        if list_name is not None:
            clear(list_name)


def _copy_object_columns(columns):
    """Record one strided pass that copies each row across the columns, then leaves the cursor past the last column."""
    jumps = len(columns) - 1
    with repeat(var('level entry')):
        for place, list_name in enumerate(columns, 1):
            if list_name is not None:
                append(list_name, item('level values', var('level value index')))
            if place < len(columns):
                change('level value index', var('level entry'))
        change('level value index', 1 + -jumps * var('level entry'))
    change('level value index', jumps * var('level entry'))


def _use_uncommon_list_group(group):
    """Record the call that picks one entry from this 1-based group of eight uncommon lists."""
    lists = UNCOMMON_LIST_FIELDS[8 * group - 8:8 * group]
    call(
        'use value %s of %s %s %s %s %s %s %s %s',
        var('field place'),
        *(item(name, var('left input')) for _, name in lists),
    )


@actor.define('read level digit', at=(12932, 202685))
def read_level_digit():
    set_('level symbol', item('level encoded bytes', var('level position')))
    change('level position', 1)


@actor.define('read level number', at=(14449, 202685))
def read_level_number():
    set_('level number', 0)
    with repeat(var('level digits needed')):
        call('read level digit')
        set_('level number', var('level number') * 255 + var('level symbol'))


@actor.define('open level stream', at=(15930, 202685))
def open_level_stream():
    set_('level width', item('pack widths', var('level stream')))
    set_('level low', item('pack lows', var('level stream')))
    set_('level count', item('pack counts', var('level stream')))
    set_('level scale', item('pack scales', var('level stream')))
    set_('level uses text', item('pack text flags', var('level stream')))
    set_('level position', var('level symbol offset'))


@actor.define('append level field', at=(17406, 202685))
def append_level_field():
    call('open level stream')
    set_('level origin', length('level values') + var('level count'))
    with if_(eq(var('level width'), num(0))):
        set_('level decoded', var('level low'))
        with repeat(var('level count')):
            call('append decoded level value')
    with else_():
        with repeat_until(eq(length('level values'), var('level origin'))):
            call('read level digit')
            with if_(eq(var('level symbol'), num(255))):
                set_('level digits needed', 2)
                call('read level number')
                set_('level length', var('level number'))
                set_('level digits needed', 3)
                call('read level number')
                set_('level distance', var('level number'))
                with repeat(var('level length')):
                    append('level values', item('level values', length('level values') - var('level distance') + 1))
            with else_():
                set_('level decoded', var('level symbol'))
                with repeat(var('level width') - 1):
                    call('read level digit')
                    set_('level decoded', var('level decoded') * 255 + var('level symbol'))
                change('level decoded', var('level low'))
                call('append decoded level value')


@actor.define('unpack active fields', at=(19282, 202685))
def unpack_active_fields():
    clear('level values')
    clear('level field starts')
    clear('level field sizes')
    set_('level field index', '1')
    with repeat(length('pack field names')):
        set_('cached 1', (var('active level') - 1) * length('pack field names') + var('level field index'))
        set_('level symbol offset', item('pack field offsets', var('cached 1')))
        set_('level stream', item('pack field streams', var('cached 1')))
        with if_(gt(var('level stream'), 0)):
            append('level field starts', length('level values') + 1)
            call('append level field')
            append('level field sizes', var('level count'))
        with else_():
            append('level field starts', 0)
            append('level field sizes', 0)
        change('level field index', 1)


@actor.define('collect level byte batch', at=(21427, 202685))
def collect_level_byte_batch():
    with if_(not_(eq(length('level page buffer'), var('packed byte count')))):
        set_('record good', num(0))
    set_('level transfer row', '1')
    with repeat(length('level page buffer')):
        append('level encoded bytes', item('level page buffer', var('level transfer row')))
        change('check sum', item('level page buffer', var('level transfer row')))
        change('check weight', var('check sum'))
        change('level transfer row', 1)
    clear('level page buffer')
    change('level transfer cursor', var('packed byte count'))
    set_('level transfer remaining', var('level transfer remaining') - var('packed byte count'))


@actor.define('read record once', warp=False, at=(23029, 202685))
def read_record_once():
    clear('level encoded bytes')
    clear('level page buffer')
    with repeat_until(eq(var('level transfer remaining'), num(0))):
        set_('packed byte start', var('level transfer cursor'))
        set_('packed byte count', var('level transfer remaining'))
        with if_(gt(var('packed byte count'), 1024)):
            set_('packed byte count', 1024)
        broadcast_and_wait('fetch level data symbols')
        call('collect level byte batch')


@actor.define('load selected level', warp=False, at=(7615, 64))
def load_selected_level():
    with if_(eq(var('level busy'), num(0))):
        set_('level entry', index_of('pack acts', join(join(var('level zone'), '/'), var('level act'))))
        with if_(gt(var('level entry'), 0)):
            set_('level busy', '1')
            set_('level status', 'loading')
            set_('active level', var('level entry'))
            with if_(not_(eq(var('resident terrain'), var('active level')))):
                set_('level transfer cursor', item('pack act starts', var('active level')))
                set_('level transfer remaining', item('pack act sizes', var('active level')))
                call('fetch active level bytes')
                call('unpack active fields')
                clear('level encoded bytes')
                set_('art backup level transfer cursor', var('level transfer cursor'))
                set_('art backup level transfer row', var('level transfer row'))
                call('load Angel Island art')
                call('install active terrain')
                set_('level transfer cursor', var('art backup level transfer cursor'))
                set_('level transfer row', var('art backup level transfer row'))
            broadcast_and_wait('hide level data page')
            set_('packed byte start', 0)
            set_('packed byte count', 0)
            set_('level page number', 0)
            set_('level busy', 0)
            set_('level status', 'ready')
        with else_():
            set_('level status', 'unknown act')


@actor.define('set active level geometry', at=(25625, 202685))
def set_active_level_geometry():
    set_(
        's3k_width_chunks',
        item('level values', item('level field starts', index_of('pack field names', 'meta/foreground width'))),
    )
    set_('s3k_width_px', var('s3k_width_chunks') * 128)
    set_(
        's3k_height_px',
        mul(
            item('level values', item('level field starts', index_of('pack field names', 'meta/foreground height'))),
            128,
        ),
    )
    set_('stage_length', var('s3k_width_px'))
    replace(
        'scene registers',
        161,
        item('level values', item('level field starts', index_of('pack field names', 'meta/first native row'))),
    )
    set_(
        'campaign wrap',
        item('level values', item('level field starts', index_of('pack field names', 'meta/wrap'))),
    )
    set_('cached 1', item('level field starts', index_of('pack field names', 'meta/engine act shift')))
    replace('simulation registers', 10, item('level values', var('cached 1')))
    replace('simulation registers', 11, item('level values', var('cached 1') + 1))
    set_('campaign first spill', item('campaign spill starts', var('campaign act index')))
    replace('simulation registers', 8, var('campaign first spill') - 16)
    replace('simulation registers', 22, num(0))
    replace(
        'simulation registers',
        9,
        add(
            sub(
                item('level values', item('level field starts', index_of('pack field names', 'meta/native rings'))),
                item('scene registers', 161),
            ),
            1,
        ),
    )
    replace('scene registers', 54, num(240))
    replace('scene registers', 55, var('s3k_width_px') - 240)
    replace('scene registers', 56, 180 - var('s3k_height_px'))
    replace('scene registers', 57, num(-180))
    set_('s3k_wrap_px', num(1000000000))
    replace('scene registers', 37, -128 - var('s3k_height_px'))
    with if_(eq(var('campaign wrap'), num(1))):
        set_('s3k_wrap_px', var('s3k_height_px'))
        replace('scene registers', 56, num(-1000000000))
        replace('scene registers', 57, num(1000000000))
        replace('scene registers', 37, num(-1000000000))
    replace('scene registers', 49, num(-100000))
    with if_(gt(item('level field sizes', index_of('pack field names', 'meta/engine water')), 0)):
        replace(
            'scene registers',
            49,
            item('level values', item('level field starts', index_of('pack field names', 'meta/engine water'))),
        )
    set_('cached 1', item('scene registers', 49))
    set_('s3k_water_visual_y', var('cached 1'))
    replace('scene registers', 165, var('cached 1'))
    replace('scene registers', 167, num(0))
    replace('scene registers', 166, num('1'))
    replace('scene registers', 164, num(0))
    clear('water_left')
    append('water_left', 0)
    clear('water_right')
    append('water_right', var('s3k_width_px'))
    clear('water_bottom')
    append('water_bottom', -100000)
    clear('water_surface')
    append('water_surface', var('cached 1'))
    clear('campaign sparkle rows')
    clear('campaign attracted rows')
    replace('simulation registers', 3, num(-1))
    set_('s3k_act_request', var('s3k_act'))
    set_('s3k_zone_index', var('campaign zone'))


@actor.define(
    'refresh placement window',
    at=(8800, 205936),
    note=Note(
        'Each horizontal bucket expands runs of original act-local row numbers in their source order.',
        at=(9169, 205936),
        size=(310, 100),
        minimized=True,
    ),
)
def refresh_placement_window():
    call('run code at %s', 26921)


@actor.define('copy active collision and placement fields', at=(16574, 205936))
def copy_active_collision_and_placement_fields():
    set_('level entry', index_of('pack field names', 'native/obj_active'))
    set_('level value index', item('level field starts', var('level entry')))
    set_('level entry', item('level field sizes', var('level entry')))
    _clear_object_columns(ACTIVE_OBJECT_COLUMNS)
    note(
        'The source holds columns one after another. Each pass copies one entry into every list, jumping a whole '
        'column between lists. The other long loops here work the same way.',
        at=(17620, 206668),
        size=(360, 150),
        minimized=True,
    )
    _copy_object_columns(ACTIVE_OBJECT_COLUMNS)
    clear('obj_front')
    with repeat(item('level field sizes', index_of('pack field names', 'native/obj_front'))):
        append('obj_front', item('level values', var('level value index')))
        change('level value index', 1)
    _clear_object_columns(HOME_OBJECT_COLUMNS)
    _copy_object_columns(HOME_OBJECT_COLUMNS)
    clear('obj_kind')
    clear('Hydrocity machinery by row')
    clear('Marble machinery by row')
    with repeat(var('level entry')):
        append('obj_kind', item('level values', var('level value index')))
        append('Hydrocity machinery by row', index_of('Hydrocity machinery kinds', item('obj_kind', text('last'))))
        append('Marble machinery by row', index_of('Marble machinery kinds', item('obj_kind', text('last'))))
        change('level value index', 1)
    _clear_object_columns(PLACED_OBJECT_COLUMNS)
    _copy_object_columns(PLACED_OBJECT_COLUMNS)
    for field_name, list_name in COLLISION_FIELD_LISTS:
        set_('level entry', index_of('pack field names', field_name))
        clear(list_name)
        set_('level value index', item('level field starts', var('level entry')))
        with repeat(item('level field sizes', var('level entry'))):
            append(list_name, item('level values', var('level value index')))
            change('level value index', 1)
    note(
        actor_data.baked_text('campaign_simulation.level_data', 'ice lift speeds note'),
        at=(17620, 214900),
        size=(320, 96),
        minimized=True,
    )
    with if_(eq(var('campaign act index'), num(10))):
        set_('ice lift i', num('1'))
        with repeat(length('ice lift rows')):
            replace(
                'obj_range',
                item('ice lift rows', var('ice lift i')),
                item('ice lift speeds', var('ice lift i')),
            )
            change('ice lift i', 1)


@actor.define(
    'decode shared numeric tables',
    at=(64, 284727),
    note=Note(
        "Populates shared numeric tables once in the clone from 1-based 'level encoded bytes' before game/command "
        'code runs. Per table: u16 count, u8 power-of-2 scale. Opcodes: 0..127 delta [-64,+63], 128..191 repeat '
        '2..65, 192..254 2-byte delta [-8064,+8063], 255 s24 literal [-8388608,+8388607]; prev/scale emits exact '
        'numbers.',
        at=(2071, 284727),
        size=(360, 170),
    ),
)
def decode_shared_numeric_tables():  # noqa: PLR0915
    set_('bank pos', num('1'))
    set_('bank slot', num(0))
    with repeat(25):
        change('bank slot', 1)
        set_('bank prev', num(0))
        set_('bank run', num(0))
        set_(
            'bank len',
            item('level encoded bytes', var('bank pos')) * 256 + item('level encoded bytes', var('bank pos') + 1),
        )
        set_('bank scale', item('level encoded bytes', var('bank pos') + 2))
        change('bank pos', 3)
        with repeat(var('bank len')):
            with if_(gt(var('bank run'), 0)):
                change('bank run', -1)
            with else_():
                set_('bank op', item('level encoded bytes', var('bank pos')))
                change('bank pos', 1)
                with if_(lt(var('bank op'), 128)):
                    change('bank prev', var('bank op') - 64)
                with elif_(lt(var('bank op'), 192)):
                    set_('bank run', var('bank op') - 127)
                with elif_(lt(var('bank op'), 255)):
                    change(
                        'bank prev',
                        (var('bank op') - 192) * 256 + (item('level encoded bytes', var('bank pos')) - 8064),
                    )
                    change('bank pos', 1)
                with else_():
                    set_(
                        'bank prev',
                        add(
                            mul(
                                add(
                                    item('level encoded bytes', var('bank pos')) * 256,
                                    item('level encoded bytes', var('bank pos') + 1),
                                ),
                                256,
                            ),
                            item('level encoded bytes', var('bank pos') + 2) - 8388608,
                        ),
                    )
                    change('bank pos', 3)
            set_('bank val', var('bank prev') / var('bank scale'))
            with if_(lt(var('bank slot'), 13)):
                with if_(lt(var('bank slot'), 7)):
                    with if_(lt(var('bank slot'), 4)):
                        with if_(lt(var('bank slot'), 2)):
                            append('original art token', var('bank val'))
                        with elif_(lt(var('bank slot'), 3)):
                            append('ride operations', var('bank val'))
                        with else_():
                            append('aiz_world_s2_1_foreground_layout_0', var('bank val'))
                    with elif_(lt(var('bank slot'), 5)):
                        append('ride right inputs', var('bank val'))
                    with elif_(lt(var('bank slot'), 6)):
                        append('ride destinations', var('bank val'))
                    with else_():
                        append('cnz_terrain_low_cell', var('bank val'))
                with elif_(lt(var('bank slot'), 10)):
                    with if_(lt(var('bank slot'), 8)):
                        append('ride left inputs', var('bank val'))
                    with elif_(lt(var('bank slot'), 9)):
                        append('original enemy left reach', var('bank val'))
                    with else_():
                        append('campaign bin first rows', var('bank val'))
                with elif_(lt(var('bank slot'), 11)):
                    append('original enemy right reach', var('bank val'))
                with elif_(lt(var('bank slot'), 12)):
                    append('original enemy rows', var('bank val'))
                with else_():
                    append('opening flight starts', var('bank val'))
            with elif_(lt(var('bank slot'), 19)):
                with if_(lt(var('bank slot'), 16)):
                    with if_(lt(var('bank slot'), 14)):
                        append('campaign bin run lengths', var('bank val'))
                    with elif_(lt(var('bank slot'), 15)):
                        append('ride const tables', var('bank val'))
                    with else_():
                        append('opening flight steps', var('bank val'))
                with elif_(lt(var('bank slot'), 17)):
                    append('aiz_badnik_cat_dy', var('bank val'))
                with elif_(lt(var('bank slot'), 18)):
                    append('opening flight run lengths', var('bank val'))
                with else_():
                    append('campaign bin offsets', var('bank val'))
            with elif_(lt(var('bank slot'), 22)):
                with if_(lt(var('bank slot'), 20)):
                    append('aiz_badnik_sine', var('bank val'))
                with elif_(lt(var('bank slot'), 21)):
                    append('snale_reflect_speed', var('bank val'))
                with else_():
                    append('aiz_native_priority', var('bank val'))
            with elif_(lt(var('bank slot'), 24)):
                with if_(lt(var('bank slot'), 23)):
                    append('aiz_native_high', var('bank val'))
                with else_():
                    append('mgz2_chunk_art', var('bank val'))
            with elif_(lt(var('bank slot'), 25)):
                append('s3k_arctan_table', var('bank val'))
            with else_():
                append('ribot_swing_offset', var('bank val'))


@actor.define('stop on damaged record', warp=False, at=(3004, 284727))
def stop_on_damaged_record():
    clear('level page buffer')
    clear('archive rows')
    clear('level encoded bytes')
    clear('decoded records')
    broadcast_and_wait('hide level data page')
    set_('archive act', num(0))
    set_('level busy', num(0))
    set_('level status', 'error: archive')
    set_('campaign phase', 'error')
    show()
    say('Level data damaged. Restart with the green flag.')
    wait_until(eq(0, num(1)))


@actor.define('try reading a complete record', warp=False, at=(4314, 284727))
def try_reading_a_complete_record():
    set_('level transfer cursor', var('record start'))
    set_('level transfer remaining', var('record length'))
    set_('record good', num('1'))
    set_('check sum', num('1'))
    set_('check weight', num(0))
    call('read record once')
    with if_(
        not_(
            and_(
                eq(var('record length'), length('level encoded bytes')),
                eq(
                    item('record adler directory', var('record id')),
                    var('check weight') % 65521 * 65536 + var('check sum') % 65521,
                ),
            ),
        ),
    ):
        set_('record good', num(0))


@actor.define('fetch active level bytes', warp=False, at=(7189, 284727))
def fetch_active_level_bytes():
    set_('record start', var('level transfer cursor'))
    set_('record length', var('level transfer remaining'))
    set_('record id', index_of('record start directory', var('record start')))
    with if_(not_(eq(var('record length'), item('record size directory', var('record id'))))):
        call('stop on damaged record')
    call('try reading a complete record')
    with if_(eq(var('record good'), num(0))):
        call('try reading a complete record')
    with if_(eq(var('record good'), num(0))):
        call('stop on damaged record')


@actor.define('split printable archive records', at=(8841, 284727))
def split_printable_archive_records():
    clear('decoded records')
    set_('archive row', num('1'))
    set_('archive text', '')
    with repeat(length('level encoded bytes')):
        set_('archive character', item('level encoded bytes', var('archive row')))
        with if_(eq(var('archive character'), num(0))):
            append('decoded records', var('archive text'))
            set_('archive text', '')
        with else_():
            set_(
                'archive text',
                join(
                    var('archive text'),
                    letter_of(
                        var('archive character') - 31,
                        ' '
                        '!"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~',
                    ),
                ),
            )
        change('archive row', 1)
    clear('level encoded bytes')


@actor.define('load archive record', warp=False, at=(10991, 284727))
def load_archive_record():
    set_('level transfer cursor', item('record start directory', var('record id')))
    set_('level transfer remaining', item('record size directory', var('record id')))
    with if_(gt(var('level transfer remaining'), 0)):
        call('fetch active level bytes')
    with else_():
        clear('level encoded bytes')


@actor.define('publish terrain records', at=(12570, 284727))
def publish_terrain_records():
    clear('archive rows')
    set_('archive row', num('1'))
    with repeat(length('decoded records')):
        append('archive rows', item('decoded records', var('archive row')))
        change('archive row', 1)
    clear('decoded records')


@actor.define('open shared game archive', warp=False, at=(14067, 284727))
def open_shared_game_archive():
    set_('archive act', num(0))
    clear('archive rows')
    clear('level page buffer')
    broadcast_and_wait('hide level data page')
    set_('record id', num(51))
    call('load archive record')
    call('decode shared numeric tables')
    call('restore horizontal spring launch')
    clear('level encoded bytes')
    set_('record id', num(52))
    call('load archive record')
    call('split printable archive records')
    call('install stored table archive')
    set_('record id', num('53'))
    call('load archive record')
    call('split printable archive records')
    call('install stored command archive')
    call('unpack stored command tables')


@actor.define('install active terrain', warp=False, at=(19773, 284727))
def install_active_terrain():
    set_('archive act', var('active level'))
    set_('record id', var('archive act') + 38)
    call('load archive record')
    call('release previous act commands')
    call('install active act commands')
    set_('record id', var('archive act') + 26)
    call('load archive record')
    call('split printable archive records')
    call('publish terrain records')
    broadcast_and_wait('install Hydrocity records')
    clear('archive rows')
    set_('resident terrain', var('archive act'))


@actor.define(
    'expand a private array',
    at=(42500, 2828),
    note=Note(
        'Only lists private to the command reader share storage. Double a full slice and leave eight spare cells. '
        'Clearing keeps its room for the next frame.',
        at=(43040, 2828),
        size=(290, 130),
        minimized=True,
    ),
)
def expand_a_private_array():
    set_('new array start', length('private values'))
    set_('array position', item('array starts', var('private array')))
    with repeat(item('array sizes', var('private array'))):
        change('array position', 1)
        append('private values', item('private values', var('array position')))
    with repeat(item('array sizes', var('private array')) + 8):
        append('private values', 0)
    replace('array starts', var('private array'), var('new array start'))
    replace('array space', var('private array'), length('private values') - var('new array start'))


@actor.define('append decoded level value', at=(46900, 4156))
def append_decoded_level_value():
    with if_(eq(var('level uses text'), num(1))):
        append('level values', item('pack strings', var('level decoded')))
    with else_():
        append('level values', var('level decoded') / var('level scale'))


@actor.define(
    'use value %s of %s %s %s %s %s %s %s %s',
    'row',
    'first',
    'second',
    'third',
    'fourth',
    'fifth',
    'sixth',
    'seventh',
    'eighth',
    at=(64200, 8232),
    note=Note(
        'Each call lists up to eight neighbors. The row modulo eight picks one, and zero means the eighth.',
        at=(65090, 8232),
        size=(360, 150),
        minimized=True,
    ),
)
def use_value_of():
    set_('field place', arg('row') % 8)
    with if_(lt(var('field place'), 4)):
        with if_(lt(var('field place'), 2)):
            with if_(lt(var('field place'), 1)):
                set_('left input', arg('eighth'))
            with else_():
                set_('left input', arg('first'))
        with elif_(lt(var('field place'), 3)):
            set_('left input', arg('second'))
        with else_():
            set_('left input', arg('third'))
    with elif_(lt(var('field place'), 6)):
        with if_(lt(var('field place'), 5)):
            set_('left input', arg('fourth'))
        with else_():
            set_('left input', arg('fifth'))
    with elif_(lt(var('field place'), 7)):
        set_('left input', arg('sixth'))
    with else_():
        set_('left input', arg('seventh'))


@actor.define(
    'read an uncommon list',
    at=(66700, 80),
    note=Note(
        'These lists are read rarely. Their stored field numbers are in uncommon list fields, most used first, and '
        'the row number finds the matching group of eight.',
        at=(67260, 80),
        size=(360, 150),
        minimized=True,
    ),
)
def read_an_uncommon_list():
    set_('field place', index_of('uncommon list fields', var('field index')))
    with if_(lt(var('field place'), 9)):
        _use_uncommon_list_group(1)
    with elif_(lt(var('field place'), 17)):
        _use_uncommon_list_group(2)
    with elif_(lt(var('field place'), 33)):
        with if_(lt(var('field place'), 25)):
            _use_uncommon_list_group(3)
        with else_():
            _use_uncommon_list_group(4)
    with elif_(lt(var('field place'), 49)):
        with if_(lt(var('field place'), 41)):
            _use_uncommon_list_group(5)
        with else_():
            _use_uncommon_list_group(6)
    with elif_(lt(var('field place'), 57)):
        _use_uncommon_list_group(7)
    with elif_(lt(var('field place'), 65)):
        _use_uncommon_list_group(8)
    with elif_(lt(var('field place'), 73)):
        _use_uncommon_list_group(9)
    with else_():
        _use_uncommon_list_group(10)


@actor.define(
    'push field %s of %s %s %s %s %s %s %s %s',
    'row',
    'first',
    'second',
    'third',
    'fourth',
    'fifth',
    'sixth',
    'seventh',
    'eighth',
    at=(66700, 8116),
    note=Note(
        'Each call lists up to eight neighbors. The row modulo eight picks one, and zero means the eighth.',
        at=(67590, 8116),
        size=(360, 150),
        minimized=True,
    ),
)
def push_field_of():
    set_('field place', arg('row') % 8)
    with if_(lt(var('field place'), 4)):
        with if_(lt(var('field place'), 2)):
            with if_(lt(var('field place'), 1)):
                append('value stack', arg('eighth'))
            with else_():
                append('value stack', arg('first'))
        with elif_(lt(var('field place'), 3)):
            append('value stack', arg('second'))
        with else_():
            append('value stack', arg('third'))
    with elif_(lt(var('field place'), 6)):
        with if_(lt(var('field place'), 5)):
            append('value stack', arg('fourth'))
        with else_():
            append('value stack', arg('fifth'))
    with elif_(lt(var('field place'), 7)):
        append('value stack', arg('sixth'))
    with else_():
        append('value stack', arg('seventh'))


@actor.define('find the array position', at=(69200, 1248))
def find_the_array_position():
    with if_(eq(var('left input'), 'last')):
        set_('array position', item('array sizes', var('private array')))
    with elif_(or_(eq(var('left input'), 'any'), eq(var('left input'), 'random'))):
        set_('array position', random(1, item('array sizes', var('private array'))))
    with else_():
        set_('array position', floor(var('left input')))
