# zones/angel-island/events/act2_events.py
# angel island's act 2 ending family: the flying egg capsule & its animals, cutscene knuckles & his button

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.animate import flicker
from engine.core.blocks import (V, add, append, broadcast, call, change, floor, list_, procedure, repeat, replace, scalar,
                           set_, when)
from engine.core.blocks import item as list_item
from engine.player.characters import CHAR, characters_live
from engine.objects.cutscene_knuckles import MUSIC_FADE
from engine.objects.rows import abs_, all_, get, put
from zones.angel_island.bosses.fire_breath import move_row, start_blasts, swing_setup, swing_step
from zones.angel_island.objects.common import PIECE_STATE, floor_distance, level_frame, rows_of, spawn_piece
from zones.angel_island.objects.native_draw import NATIVE_HIGH, NATIVE_PRIORITY

# Obj_CutsceneButton
owns = [0x83]
# * the interface w/ the game: the end boss raises CAPSULE (_unkFAA8), the game RESULTS & END, the button BUTTON & DROP
# detail: zones/angel-island/docs/NOTES.md#act2_events.CAPSULE
CAPSULE, RESULTS, END, BUTTON, DROP = 'aiz_boss_capsule', 'aiz_results_done', 'aiz_end', 'aiz_button', 'aiz_drawbridge_drop'

KIND = {'capsule': 'aiz-capsule', 'button': 'aiz-capsule-button', 'propeller': 'aiz-capsule-propeller',
        'flicky': 'aiz-capsule-flicky', 'chicken': 'aiz-capsule-chicken', 'wall': 'aiz-knuckles-wall',
        'press': 'aiz-cutscene-button'}
LIBRARY = {KIND['capsule']: 'egg-capsule', KIND['button']: 'egg-capsule', KIND['propeller']: 'egg-capsule',
           KIND['flicky']: 'capsule-animal-blue-flicky', KIND['chicken']: 'capsule-animal-chicken',
           KIND['press']: 'cutscene-button'}
# the opening's cutscene knuckles row (kinds/opening.py), free on act 2's map; the opening's row is low (loc_61DBE
# clears its bit), but act 2's ObjSlot_CutsceneKnux is make_art_tile(ArtTile_CutsceneKnux,1,1), high over the
# arena's waterfall tiles, so the spawn sets its bit & a reset clears it
KNUX_KIND = 'aiz-cutscene-knuckles'
# the capsule's pieces in the aiz-piece pool: loc_867D6's Obj_FlickerMove w/ ObjDat3_86B44 ($180, Map_EggCapsule)
S_PIECE = PIECE_STATE['capsule-piece']

# loc_86592: the capsule off the native camera, Swing_Setup1, sweeping across the view & easing toward its height; its
# button (ChildObjDat_86B64) below & its two propellers (ChildObjDat_86B6C), spinning byte_86BF6
CAP = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'CAP', dict, 8)
# word_867C2: the player within its box of the button, moving up
PRESS = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'PRESS', list, 4)
# sub_865DE: $40 ticks (one more w/ sub_868F8's own decrement) before the results wait, ChildObjDat_86B7A's pieces
# (byte_86A74's frames, Obj_VelocityIndex under MoveSprite's gravity), the animals of ChildObjDat_86B9A &
# Child6_CreateBossExplosion subtype 8 (CreateBossExp08)
OPEN_TICKS = 0x40
PIECES = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'PIECES', list, 5)
ANIMALS = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'ANIMALS', list, 9)
# sub_86A7A on the flipped capsule: each animal waits under loc_8689C by its subtype w/ word_86B50's frame, then homes
# above sonic (sub_869F6) w/ MoveSprite2; subtype bit 1 picks byte_2C7BA's second animal, and once _unkFAA8 clears it
# flies off to the left
ANIMAL = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'ANIMAL', dict, 6)
GRAVITY = 0x38 / 256
# CutsceneKnux_AIZ2: ObjSlot_CutsceneKnux facing left, its wait, the walk left (byte_6669F), the laugh's wait
# (byte_666B9), the hop (byte_666AF) w/ one bounce & the laugh forever; loc_620EA's solid (SolidObjectFull2)
# * the spawn tick runs only loc_61FC2's init, so the wait & the music's count each take one more there
KNUX = read_table('zones/angel-island/assets/tables/events-act2_events.json', 'KNUX', dict, 12)
# sub_65DD6's Obj_Song_Fade_Transition: the fade at the spawn & mus_Knuckles 90 ticks on
KNUX_MUSIC = 90
# knuckles' raw animation bytes (Animate_Raw & Animate_RawNoSST read them alike): byte_6669F (the walk), byte_666AF
# (the hop), byte_666B9 & byte_666BF (the laugh)
KNUX_BYTES = [*read_frames('zones/angel-island/assets/tables/events-act2_events.json', 'KNUX_WALK_FRAMES', 9), 0xfc,
              *read_frames('zones/angel-island/assets/tables/events-act2_events.json', 'KNUX_HOP_FRAMES', 9), 0xfc,
              *read_frames('zones/angel-island/assets/tables/events-act2_events.json', 'KNUX_LAUGH_INTRO_FRAMES', 4), 0xf8, 6,
              *read_frames('zones/angel-island/assets/tables/events-act2_events.json', 'KNUX_LAUGH_LOOP_FRAMES', 3), 0xfc]
SCRIPT = {'walk': 0, 'hop': 10, 'laugh': 20}
K = {'wait': 2, 'walk': 4, 'laugh': 6, 'hop': 8, 'end': 10}
# Obj_CutsceneButton: ObjDat_CutsceneButton's $100, 4 px lower; Knuckles (_unkFAA4) inside word_65C48 (x & y in
# [-$18, $18)) presses it
BUTTON_DY, BUTTON_RANGE = 4, 0x18


# the family's own scalars & lists: their ids, reads & writes
def _s(name):
    return 'aiz_ae_' + name


def _v(name):
    return V[_s(name)]


def _set(name, value):
    return set_(_s(name), value)


SCALARS = ['cap', 'cap_age', 'cap_dir', 'cap_timer', 'cap_pressed', 'cap_ox', 'cap_oy', 'k_t', 'k_routine', 'k_wait',
           'k_af', 'k_timer', 'k_script', 'k_byte', 'k_bounced', 'k_vx', 'k_vy', 'k_x', 'k_y', 'k_frame', 'k_flip',
           'k_music']

# the native draw policy: the rows draw their library kinds (their words & bits ride on the rows), the capsule & its
# button y-flipped (their rows' flip_y); the pieces are an aiz-piece state
POOL = 'aiz-piece:'
draw = {
    'drawAlias': LIBRARY,
    'stateKinds': {'aiz-piece': {S_PIECE: 'egg-capsule'}},
    'priority': {
        POOL + str(PIECE_STATE[state]): word
        for state, word in read_table('zones/angel-island/assets/tables/events-act2_events.json', 'POOL_PRIORITY', dict, 1).items()
    },
    'high': {
        POOL + str(PIECE_STATE[state]): bit
        for state, bit in read_table('zones/angel-island/assets/tables/events-act2_events.json', 'POOL_HIGH', dict, 1).items()
    },
}


def exclude(*_):
    return None


player_poses = {'names': []}


# act 2's tail rows: the capsule (make_art_tile(ArtTile_EggCapsule,0,1)) w/ its button & propellers, the 9 animals
# (word_86B50, ArtTile_Animals 0,1) & Knuckles' unseen wall
def _template(kind, **fields):
    return {'kind': kind, 'x': 0, 'y': 0, 'origin_x': 0, 'origin_y': 0, 'flip': 1, 'flip_y': 1, 'active': 0, 'visible': 0,
            'frame': 0, 'width': 8, 'top': 8, 'priority': 0, 'high': 0, 'source': -8, **fields}


_WALL = KNUX['wall']
ENDING_ROWS = [
    _template(
        KIND['chicken' if k % 2 else 'flicky'] if name == 'animal' else KIND[name],
        **({'x': _WALL['x'], 'y': -(_WALL['y'] + (_WALL['down'] - _WALL['up']) // 2), 'width': _WALL['width'],
            'top': (_WALL['up'] + _WALL['down']) // 2} if name == 'wall' else {}),
        **fields,
    )
    for name, fields in read_table('zones/angel-island/assets/tables/events-act2_events.json', 'ENDING_ROWS', tuple, 5)
    for k in range({'capsule': 1, 'button': 1, 'propeller': len(CAP['propeller']), 'animal': len(ANIMALS), 'wall': 1}[name])
]


def _init_row(row, o, act=None, **_):
    if o['id'] == 0x83:
        y = row['y'] - BUTTON_DY
        row.update(priority=0x100, y=y, origin_y=y, home_y=y, frame=0)


def _declarations_after_springs(c):
    if not c['has'](2):
        return []
    return [*[scalar(_s(name)) for name in SCALARS], list_(_s('knux_bytes'), KNUX_BYTES)]


def _rows_by_kind(c):
    def first(kind):
        return (rows_of(c, kind) or [None])[0]

    return {
        'capsule': first(KIND['capsule']), 'button': first(KIND['button']), 'propellers': rows_of(c, KIND['propeller']),
        'animals': [i + 1 for i, row in enumerate(c['rows']) if row['kind'] in (KIND['flicky'], KIND['chicken'])],
        'wall': first(KIND['wall']), 'press': first(KIND['press']), 'knux': first(KNUX_KIND),
    }


# a new run (objects_reset) or act 2's respawn (respawnTail: a death reloads the level) empties the ending: no
# capsule, animals or knuckles, the button up
def _reset(c):
    R = _rows_by_kind(c)
    rows = [R['capsule'], R['button'], *R['propellers'], *R['animals'], R['wall'], R['knux']]
    return [
        _set('cap', 0), _set('k_routine', 0), _set('cap_pressed', 0),
        *[[put('active', 0, row), put('visible', 0, row)] for row in rows],
        put('frame', 0, R['press']) if R['press'] else [], replace(NATIVE_HIGH, R['knux'], 0) if R['knux'] else [],
    ]


# word_867C2's press: sonic moving up inside the button's box (native y down; the engine's y is 8 px over the source's
# for the same feet) sets the capsule's $38 bit 1 & moves the button 8 px in
def _press(c):
    button = _rows_by_kind(c)['button']
    dx, dy = V.player_x - get('x', button), get('y', button) - V.player_y - 8
    inside = [~(dx < PRESS[0]), dx < PRESS[0] + PRESS[1], ~(dy < PRESS[2]), dy < PRESS[2] + PRESS[3]]
    return when(all_(_v('cap').eq(1), _v('cap_pressed').eq(0), V.vy > 0, *inside), [
        _set('cap_pressed', 1), put('y', get('y', button) + CAP['press'], button),
    ])


def _tick(c):
    R = _rows_by_kind(c)
    body, button, propellers, animals, wall, press_row, knux = (R['capsule'], R['button'], R['propellers'], R['animals'],
                                                               R['wall'], R['press'], R['knux'])
    # the capsule's x reads Camera_X_pos, the lead-free native camera (engine/README.md native camera): the drawn one
    # holds its look-ahead lead while sonic stands, which would shift the flight w/ how he stopped
    left, top = V.camera_native_x - 0xa0, 0 - V.camera_y - 0x70

    def show(row):
        return [put('active', 1, row), when(get('visible', row).eq(0), [put('visible', 1, row), append('obj_slots', row)])]

    # the capsule's children follow it (Refresh_ChildPosition: unmirrored offsets, native y down)
    follow = [
        put('x', get('x', body), button),
        put('y', get('y', body) - (CAP['button'] - CAP['press'] * _v('cap_pressed')), button),
        *[[
            put('x', get('x', body) + CAP['propeller'][k][0], row), put('y', get('y', body) - CAP['propeller'][k][1], row),
            put('frame', 6 + (_v('cap_age') + 1) % 4, row),
        ] for k, row in enumerate(propellers)],
    ]
    # loc_86592 in _unkFAA8's tick: placed at the native screen's centre ($A0 in) & drawn, its children w/ it
    spawn = [
        _set('cap', 1), _set('cap_age', 0), _set('cap_dir', 1), _set('cap_timer', 0), _set('cap_pressed', 0),
        put('x', V.camera_native_x, body), put('y', 0 - (top + CAP['y']), body), put('frame', 0, body), put('vx', 0, body),
        swing_setup(body),
        *show(body), *show(button), *[block for row in propellers for block in show(row)], *follow,
    ]
    # loc_8662A: the sweep & the ease toward camera y + $40, then the opening (pressed last tick)
    fly = [
        when(~(_v('cap_dir') < 0) & (get('x', body) > left + CAP['right']), [_set('cap_dir', -1)], else_=[
            when((_v('cap_dir') < 0) & ~(get('x', body) > left + CAP['left']), [_set('cap_dir', 1)]),
        ]),
        put('x', get('x', body) + _v('cap_dir'), body),
        when(top + CAP['toward'] > 0 - get('y', body), [put('y', get('y', body) - CAP['ease'], body)],
             else_=[put('y', get('y', body) + CAP['ease'], body)]),
    ]
    # sub_865DE: frame 1, the $40 count, the pieces, the animals & the explosions
    open_ = [
        _set('cap', 2), _set('cap_timer', OPEN_TICKS), put('frame', 1, body),
        *[[
            *spawn_piece(c, state=S_PIECE, frame=frame, x=get('x', body) + dx, y=get('y', body) - dy, vx=vx / 256,
                         vy=-vy / 256, gravity=GRAVITY, hold=1, visible=1, lifetime=300),
            put('subtype', 0, V.aiz_piece_slot), append('obj_slots', V.aiz_piece_slot),
        ] for dx, dy, frame, vx, vy in PIECES],
        *[[
            put('x', get('x', body) + ANIMALS[k], row), put('y', get('y', body) - ANIMAL['dy'], row), put('frame', 2, row),
            replace(NATIVE_PRIORITY, row, 0x280),
            put('vx', -2 if ANIMALS[k] < 0 else 2, row), put('vy', 0, row), put('flip', -1 if ANIMALS[k] < 0 else 1, row),
            put('timer', 2 * k * 4, row), put('state', 1, row), *show(row),
        ] for k, row in enumerate(animals)],
        *start_blasts(count=7, wait=0, x=get('x', body), y=get('y', body), range_=0x20), call('aiz_boss_blasts'),
    ]
    # sub_868F8: the count, then the results once sonic is alive & grounded (the engine's results wait for his feet)
    results_wait = [
        change(_s('cap_timer'), -1),
        when(all_(_v('cap_timer') < 0, V.s3k_dead.eq(0), V.grounded), [_set('cap', 3), call('s3k_act_clear')]),
    ]
    capsule_tick = [
        _set('cap_ox', get('x', body)), _set('cap_oy', get('y', body)), change(_s('cap_age'), 1),
        when(_v('cap').eq(1), [*fly, when(_v('cap_pressed').eq(1), open_)], else_=[when(_v('cap').eq(2), results_wait)]),
        swing_step(body), *move_row(body), *follow,
        put('dx', get('x', body) - _v('cap_ox'), body), put('dy', get('y', body) - _v('cap_oy'), body),
        put('dx', get('dx', body), button), put('dy', get('dy', body), button),
    ]

    # the animals: following the capsule through their wait (loc_8689C), then homing on sonic (sub_869F6) w/ MoveSprite2,
    # or flying left once _unkFAA8 clears; frame 0 or 1 on V_int_run_count bit 3 (here the level frame's), 2 in the wait
    sonic_y = 0 - V.player_y - 8
    homing = [
        when(~(V.player_x < get('x')), [V.obj_ax.set(get('vx') + ANIMAL['accel'])],
             else_=[V.obj_ax.set(get('vx') - ANIMAL['accel'])]),
        when(~(V.obj_ax > ANIMAL['maxX']) & ~(V.obj_ax < -ANIMAL['maxX']), [put('vx', V.obj_ax)]),
        when(~(sonic_y - (ANIMAL['above'] + get('subtype')) < 0 - get('y')), [V.obj_ay.set(get('vy') + ANIMAL['accel'])],
             else_=[V.obj_ay.set(get('vy') - ANIMAL['accel'])]),
        when(~(V.obj_ay > ANIMAL['maxY']) & ~(V.obj_ay < -ANIMAL['maxY']), [put('vy', V.obj_ay)]),
        put('x', get('x') + get('vx')), put('y', get('y') - get('vy')),
        when(get('vx') < 0, [put('flip', -1)], else_=[put('flip', 1)]),
    ]

    def animal_tick(k, row):
        waiting = [
            put('x', get('x', body) + ANIMALS[k]), put('y', get('y', body) - ANIMAL['dy']),
            put('timer', get('timer') - 1),
            when(get('timer') < 0, [put('state', 2), replace(NATIVE_PRIORITY, V.obj_i, 0x80)]),
        ]
        flying = [
            when(get('state').eq(2), [when(V[CAPSULE], homing, else_=[put('state', 3), put('flip', -1)])],
                 else_=[put('x', get('x') - ANIMAL['leave'])]),
            put('frame', add(0, (floor(level_frame() / 8) % 2).eq(0))),
        ]
        return when(get('active', row) > 0, [
            V.obj_i.set(row), put('subtype', 2 * k),
            when(get('state').eq(1), waiting, else_=flying),
            # Sprite_CheckDelete's coarse window
            when(abs_(get('x') - V.camera_x) > c['view']['halfWidth'] + 0x80, [put('active', 0), put('visible', 0)]),
        ])

    # Obj_FlickerMove's draw: the pieces show on their spawn tick & every other tick after (kinds/common.py piece_tick
    # moves them under MoveSprite's $38 & ends them off screen)
    pool = rows_of(c, 'aiz-piece')
    piece_tick = [V.obj_i.set(pool[0]), repeat(len(pool), [
        when(all_(get('active').eq(1), get('state').eq(S_PIECE)),
             [put('subtype', get('subtype') + 1), put('visible', add(0, flicker(c['view'], get('subtype')).eq(0)))]),
        V.obj_i.set(V.obj_i + 1),
    ])] if pool else []

    # knuckles' Animate_Raw on k_script, k_af & k_timer (the opening's, kinds/opening.py)
    def mem(offset):
        return list_item(_s('knux_bytes'), _v('k_script') + offset)

    animate = [
        change(_s('k_timer'), -1),
        when(_v('k_timer') < 0, [
            change(_s('k_af'), 1), _set('k_byte', mem(_v('k_af') + 2)),
            when(_v('k_byte').eq(0xf8), [_set('k_script', _v('k_script') + mem(_v('k_af') + 3)), _set('k_byte', 0xfc)]),
            when(_v('k_byte').eq(0xfc), [_set('k_frame', mem(2)), _set('k_timer', mem(1)), _set('k_af', 0)],
                 else_=[_set('k_frame', _v('k_byte')), _set('k_timer', mem(1))]),
        ]),
    ]
    laugh_start = [_set('k_script', SCRIPT['laugh']), _set('k_timer', 0), _set('k_af', 0),
                   _set('k_frame', KNUX['laughFrame'])]
    knux_spawn = [
        _set('k_routine', K['wait']), _set('k_x', KNUX['x']), _set('k_y', KNUX['y']), _set('k_frame', KNUX['frame']),
        # frame $16 faces left unflipped, so wait keeps k_flip 1 & walk flips to -1 for the right-facing stride frames
        _set('k_flip', 1), _set('k_wait', KNUX['wait'] + 1), _set('k_af', 0), _set('k_timer', 0), _set('k_bounced', 0),
        _set('k_music', 0),
        *MUSIC_FADE(), put('active', 1, wall), replace(NATIVE_HIGH, knux, 1),
    ]
    # loc_620AA: MoveSprite, then ObjCheckFloorDist at (x, y + $13) while falling (d1 = the probe's distance less 1):
    # the first contact turns both speeds, the second lands & laughs
    landing = when(V.s3k_sensor_found & (V.s3k_sensor_distance - 1 < 0), [
        when(_v('k_bounced').eq(0), [
            _set('k_bounced', 1), _set('k_vx', 0 - _v('k_vx')), _set('k_vy', 0 - _v('k_vy')),
        ], else_=[
            _set('k_routine', K['end']), change(_s('k_y'), V.s3k_sensor_distance - 1), *laugh_start,
        ]),
    ])
    hop = [
        *animate, change(_s('k_x'), _v('k_vx')), change(_s('k_y'), _v('k_vy')), change(_s('k_vy'), GRAVITY),
        when(~(_v('k_vy') < 0), [*floor_distance(floor(_v('k_x')), 0 - (floor(_v('k_y')) + KNUX['radius'])), landing]),
    ]
    knux_tick = [
        _set('k_t', _v('k_routine')),
        when(_v('k_t').eq(K['wait']), [
            change(_s('k_wait'), -1),
            when(_v('k_wait') < 0, [_set('k_routine', K['walk']), _set('k_script', SCRIPT['walk'])]),
        ]),
        # loc_62022: left while his next x stays at or past his stop, else the laugh (unflipped)
        when(_v('k_t').eq(K['walk']), [
            when(_v('k_x') - KNUX['step'] < KNUX['stop'],
                 [_set('k_routine', K['laugh']), _set('k_flip', 1), _set('k_wait', KNUX['laugh']), *laugh_start],
                 else_=[change(_s('k_x'), -KNUX['step']), _set('k_flip', -1), *animate]),
        ]),
        when(_v('k_t').eq(K['laugh']), [*animate, change(_s('k_wait'), -1), when(_v('k_wait') < 0, [
            _set('k_routine', K['hop']), _set('k_vx', KNUX['hop'][0] / 256), _set('k_vy', KNUX['hop'][1] / 256),
            _set('k_script', SCRIPT['hop']), _set('k_timer', 0), _set('k_af', 0), _set('k_frame', KNUX['hopFrame']),
        ])]),
        when(_v('k_t').eq(K['hop']), hop),
        when(_v('k_t').eq(K['end']), animate),
        # sub_65DD6's mus_Knuckles
        change(_s('k_music'), 1),
        when(_v('k_music').eq(KNUX_MUSIC + 1), [V.s3k_music_override.set('knuckles'), broadcast('music_start')]),
        put('active', 1, knux), put('x', floor(_v('k_x')), knux), put('y', 0 - floor(_v('k_y')), knux),
        put('frame', _v('k_frame'), knux), put('flip', _v('k_flip'), knux),
        when(get('visible', knux).eq(0), [put('visible', 1, knux), append('obj_slots', knux)]),
    ]
    # Obj_CutsceneButton runs before Knuckles' slot, so it reads his last tick's place
    kdx, kdy = floor(_v('k_x')) - get('x', press_row), get('y', press_row) - (0 - floor(_v('k_y')))
    knux_inside = all_(~(kdx < -BUTTON_RANGE), kdx < BUTTON_RANGE, ~(kdy < -BUTTON_RANGE), kdy < BUTTON_RANGE)
    button_tick = when((_v('k_routine') > 0) & V[BUTTON].eq(0), [
        when(knux_inside, [set_(BUTTON, 1), set_(DROP, 1), put('frame', 1, press_row)]),
    ]) if press_row else []

    # loc_69546 spawns CutsceneKnux_AIZ2 only for a player 1 who isn't knuckles; a knuckles on sonic's route skips the
    # scene & presses the button himself on the stop's tick, so the drawbridge drops & the act ends as sonic's does
    met = [*knux_spawn, *knux_tick]
    if characters_live(c['view']) and press_row:
        met = [when(V.s3k_char.eq(CHAR['knuckles']), [when(V[BUTTON].eq(0), [
            set_(BUTTON, 1), set_(DROP, 1), put('frame', 1, press_row),
        ])], else_=met)]
    return [
        # _unkFAA8's rise spawns the capsule; the results' end clears it
        when(_v('cap').eq(0) & (V[CAPSULE] > 0), spawn, else_=[when(_v('cap') > 0, capsule_tick)]),
        when((V[CAPSULE] > 0) & (V[RESULTS] > 0), [set_(CAPSULE, 0)]),
        *[animal_tick(k, row) for k, row in enumerate(animals)], piece_tick, button_tick,
        when(_v('k_routine') > 0, knux_tick, else_=[when(V[END].eq(2), met)]),
    ]


# the act 2 ending family (objects.py FAMILIES, after the end boss, so the capsule spawns in _unkFAA8's own tick):
# Obj_EggCapsule's flying form, its 9 animals, CutsceneKnux_AIZ2 w/ its wall & Obj_CutsceneButton (placement 749)
# detail: zones/angel-island/docs/NOTES.md#act2_events.family
family = {
    'kinds': {0x83: KIND['press']},
    'retained': lambda row, rows=None: row['kind'] in KIND.values(),
    'solidKinds': [KIND['capsule'], KIND['button'], KIND['wall']],
    'invisible': [KIND['wall']],
    'initRow': _init_row,
    'declarationsAfterSprings': _declarations_after_springs,
    'afterWindow': lambda c: for_act(c['acts'], 2, [call(_s('tick'))]) if c['has'](2) else [],
    # the capsule's button reads sonic after his move, as its child runs after Player_1
    'afterContacts': lambda c: for_act(c['acts'], 2, [call(_s('press'))]) if c['has'](2) else [],
    'resetTail': lambda c: _reset(c) if c['has'](2) else [],
    'respawnTail': lambda c: for_act(c['acts'], 2, _reset(c)) if c['has'](2) else [],
    'proceduresAfterContacts': lambda c: ([procedure(_s('tick'), _tick(c)), procedure(_s('press'), [_press(c)])]
                                          if c['has'](2) else []),
}
