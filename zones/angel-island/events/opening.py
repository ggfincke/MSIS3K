# zones/angel-island/events/opening.py
# angel island's opening family: Obj_AIZPlaneIntro's screen-space flight, CutsceneKnux_AIZ1, its rock & the emeralds

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, call, floor, list_, procedure, repeat, scalar, when
from engine.core.js_compat import js_round
from engine.objects.rows import abs_, all_, get, put
from engine.objects.runtime import hold_pose
from zones.angel_island.objects.common import PIECE_STATE, floor_distance, rows_of, spawn_piece
from zones.angel_island.events.opening_timeline import PLANE_AT, TRIGGERS, WAVE_AT, opening_timeline
from zones.angel_island.objects.traversal_a import CORK_SPEED

# the opening places no object: its rows are objects.py's tail rows, spawned by the opening's own clock
owns = []
# the interface the opening's game controller (game.py) owns: its tick (tick 1 is the level's first),
# sub_67A08's pushed Player_1 x, & the knockout & release this family raises
T_NOW = V.aiz_opening_t
PLAYER_X = V.aiz_sonic_x
# the knocked-back Player_1's pose (prepare-polish-assets.py knockout_pose, drawn by presentation.py)
KNOCKOUT_POSE = 'aizKnockout'
KNOCKOUT_POSE_TICKS = 27

# the story rows' kinds, each drawing one native library kind (intake_objects.py story_objects)
KIND = {'sonic': 'aiz-intro-sonic', 'plane': 'aiz-intro-plane', 'part': 'aiz-intro-plane-part', 'wave': 'aiz-intro-wave',
        'knuckles': 'aiz-cutscene-knuckles', 'rock': 'aiz-intro-rock', 'emerald': 'aiz-intro-emerald'}
LIBRARY = {KIND['sonic']: 'intro-sonic', KIND['plane']: 'intro-plane', KIND['part']: 'intro-plane',
           KIND['wave']: 'intro-waves', KIND['knuckles']: 'cutscene-knuckles', KIND['rock']: 'cork-floor',
           KIND['emerald']: 'intro-emeralds'}
# the rows w/ their source priority words & art_tile bits: the intro object & the plane (loc_674AC, loc_6777A,
# loc_67824, loc_67862), the waves (loc_678A0, h-flipped), Knuckles (ObjSlot_CutsceneKnux, its bit cleared
# by loc_61DBE), the rock (ObjDat3_66432) & the emeralds (ObjDat3_67A4E); slot order is source creation order
T = opening_timeline()
WAVE_ROWS = 3
# each screen row's [name, kind, priority, flip]
SCREEN = [
    [name + str(i) if kind == 'wave' else name, KIND[kind], priority, flip]
    for name, kind, priority, flip in read_table('zones/angel-island/assets/tables/events-opening.json', 'SCREEN_ROWS', tuple, 5)
    for i in range(WAVE_ROWS if kind == 'wave' else 1)
]
EMERALDS = 7


def _template(kind, priority, flip, screen=False):
    return {'kind': kind, 'x': 0, 'y': 0, 'origin_x': 0, 'origin_y': 0, 'flip': flip, 'flip_y': 1, 'active': 0,
            'visible': 0, 'frame': 0, 'width': 0x20, 'top': 0x20, 'priority': priority, 'high': 0, 'source': -6,
            **({'screen': 1} if screen else {})}


OPENING_ROWS = [
    *[_template(kind, priority, flip, True) for _, kind, priority, flip in SCREEN],
    *[_template(KIND[name], priority, flip)
      for name, priority, flip in read_table('zones/angel-island/assets/tables/events-opening.json', 'OPENING_ROWS', tuple, 3)
      for _ in range(EMERALDS if name == 'emerald' else 1)],
]


# the flight's waves on WAVE_ROWS rows, each taking the first row free at its spawn
def _wave_rows():
    free, rows = [0] * WAVE_ROWS, []
    for wave in T['waves']:
        r = next((i for i, until in enumerate(free) if until < wave['start']), -1)
        if r < 0:
            raise ValueError('The opening needs more than ' + str(WAVE_ROWS) + ' wave rows')
        free[r] = wave['start'] + len(wave['path']) - 1
        rows.append(r)
    return rows


WAVE_ROW_OF = _wave_rows()
# sonic's table holds y before routine $18's raise (loc_676F6: y -= $20), which the runtime applies on aiz_sonic_x
RAISE = 0x20
# sonic's screen y while routines $14-$18 hold him (y $130)
HOLD_Y = 0x130 - 0x80


# each screen row's {x, y, frame} per tick (None: not drawn) in view coordinates: a free object takes the view's scale
# around its centre (sx, sy), a child keeps its unscaled source offset from its parent (the plane carries sonic until
# routine 8, the parts ride it, a wave starts $18 below sonic), then each moves on at the scaled speed
def _screen_paths(sx, sy):
    events = T['events']

    def scale(p):
        return {'x': (p['x'] - 0xa0) * sx, 'y': (p['y'] - 0x70) * sy}

    def raised(p, t):
        return {**p, 'y': p['y'] + RAISE} if t >= events['raise'] else p

    sonic = [None if p is None else {**scale(raised(p, t)), 'frame': p['frame']} for t, p in enumerate(T['sonic'])]
    plane = []
    for t, p in enumerate(T['plane']):
        if p is None:
            plane.append(None)
            continue
        prev = T['plane'][t - 1] if t > 0 else None
        if t < events['planeFree'] or prev is None:
            plane.append({'x': sonic[t]['x'] + PLANE_AT[0], 'y': sonic[t]['y'] + PLANE_AT[1], 'frame': p['frame']})
        else:
            last = plane[t - 1]
            plane.append({'x': last['x'] + (p['x'] - prev['x']) * sx, 'y': last['y'] + (p['y'] - prev['y']) * sy,
                          'frame': p['frame']})

    # the parts draw on the plane's spawn tick, which loc_6777A's init leaves undrawn at sonic's offset
    def plane_at(t, path, own):
        drawn = path[t] if t < len(path) else None
        return drawn if drawn is not None else {'x': own[t]['x'] + PLANE_AT[0], 'y': own[t]['y'] + PLANE_AT[1]}

    parts = [[], []]
    for i, path in enumerate([T['partA'], T['partB']]):
        for t, p in enumerate(path):
            if p is None:
                parts[i].append(None)
                continue
            scaled, native = plane_at(t, plane, sonic), plane_at(t, T['plane'], T['sonic'])
            parts[i].append({'x': scaled['x'] + p['x'] - native['x'], 'y': scaled['y'] + p['y'] - native['y'],
                             'frame': p['frame']})
    waves = [[None] * (T['ticks'] + 1) for _ in range(WAVE_ROWS)]
    for w, wave in enumerate(T['waves']):
        start = scale(wave['at'])
        x0, y0 = wave['at']['x'] + WAVE_AT[0], wave['at']['y'] + WAVE_AT[1]
        for i, p in enumerate(wave['path']):
            waves[WAVE_ROW_OF[w]][wave['start'] + i] = {'x': start['x'] + WAVE_AT[0] + (p['x'] - x0) * sx,
                                                        'y': start['y'] + WAVE_AT[1] + (p['y'] - y0) * sy,
                                                        'frame': p['frame']}
    return {'sonic': sonic, 'plane': plane, 'partA': parts[0], 'partB': parts[1],
            **{'wave' + str(r): path for r, path in enumerate(waves)}}


# CutsceneKnux_AIZ1's raw animation bytes as the source lays them out: byte_666A9 (the run), byte_666AF (the jump),
# byte_666B9 & byte_666BF (the laugh); the run starts w/o resetting anim_frame, so its first cycle can read on into
# byte_666AF
KNUX_BYTES = [*read_frames('zones/angel-island/assets/tables/events-opening.json', 'KNUX_RUN_FRAMES', 5), 0xfc,
              *read_frames('zones/angel-island/assets/tables/events-opening.json', 'KNUX_JUMP_FRAMES', 9), 0xfc,
              *read_frames('zones/angel-island/assets/tables/events-opening.json', 'KNUX_LAUGH_INTRO_FRAMES', 4), 0xf8, 6,
              *read_frames('zones/angel-island/assets/tables/events-opening.json', 'KNUX_LAUGH_LOOP_FRAMES', 3), 0xfc]
SCRIPT = {'run': 0, 'jump': 6, 'laugh': 16}
# knuckles' routines (CutsceneKnux_AIZ1_Index) & the run's two legs; 14 is the wider view's exit after the release
K = {'wait': 2, 'jump': 4, 'hold': 6, 'run': 8, 'laugh': 10, 'exit': 12, 'leave': 14}
# ObjSlot_CutsceneKnux & loc_61DBE: the spawn, y radius & width_pixels; ChildObjDat_6659A's rock below him
KNUX = read_table('zones/angel-island/assets/tables/events-opening.json', 'KNUX', dict, 12)
ROCK_AT = 0x18
# the most the drawn camera moves in a tick while it follows sonic (the leave leg goes w/ such a step; a larger one is
# a jump, which leaves him behind)
VIEW_STEP = 0x20
# loc_67900: the emeralds at Player_1, Obj_VelocityIndex's entries by subtype (x) & y, y radius 4
EMERALD_VX, EMERALD_VY, EMERALD_RADIUS = read_table('zones/angel-island/assets/tables/events-opening.json', 'EMERALD_VX', list, 7), -0x700, 4
GRAVITY = 0x38
# the hidden Player_1's y through the flight (loc_1BE46's start, object_control $53) & sub_67A08's push on the
# knockout tick (its speed $10 from routine $14 on), which the emeralds' x takes
PLAYER_Y, LAST_PUSH = 0x420, 0x10
# the intro routines the runtime steps on aiz_sonic_x (1 the table's flight, $1C the knockout's)
R = {'idle': 0, 'flight': 1, 'waitKnuckles': 0x16, 'raise': 0x18, 'knock': 0x1a, 'done': 0x1c}


# the opening's own scalars & lists, each named aiz_op_<name>
def _s(name):
    return 'aiz_op_' + name


def _op(name):
    return V[_s(name)]


def _op_list(name):
    return L[_s(name)]


SCALARS = ['last', 't', 'routine', 'raised', 'knock_t', 'i', 'j', 'row', 'index', 'frame', 'k_x', 'k_y', 'k_vx', 'k_vy',
           'k_routine', 'k_wait', 'k_leg', 'k_af', 'k_timer', 'k_script', 'k_frame', 'k_flip', 'k_old', 'k_byte', 'k_cam',
           'e_old']

# the native draw policy: each row kind draws its library kind (the words & bits ride on the rows)
draw = {'drawAlias': LIBRARY}


def exclude(*_):
    return None


player_poses = {'names': [KNOCKOUT_POSE]}


# the nth row number of a kind, or None past the end (js's undefined), which the row helpers take as their obj_i
# default; never real, since objects.py's tail always holds the story rows
def _nth_row(c, kind, n=0):
    rows = rows_of(c, kind)
    return rows[n] if n < len(rows) else None


# each screen row's row number by name: the nth row of its kind, n its rank among the SCREEN entries of that kind
def _screen_rows(c):
    rows, seen = {}, {}
    for name, kind, *_ in SCREEN:
        rows[name] = _nth_row(c, kind, seen.get(kind, 0))
        seen[kind] = seen.get(kind, 0) + 1
    return rows


def _story_rows(c):
    return [row for kind in KIND.values() for row in rows_of(c, kind)]


def _declarations_after_springs(c):
    if not c['has'](1):
        return []
    return [
        *[scalar(_s(name)) for name in SCALARS],
        list_(_s('screen_rows'), list(_screen_rows(c).values())),
        *_screen_tables(c['view']),
        list_(_s('knux_bytes'), KNUX_BYTES),
        list_(_s('emerald_rows'), rows_of(c, KIND['emerald'])), list_(_s('emerald_vx'), [n / 256 for n in EMERALD_VX]),
        *[list_(_s(name), [0] * EMERALDS) for name in ['e_x', 'e_y', 'e_vx', 'e_vy', 'e_state']],
    ]


def _poses(c):
    if not c['has'](1):
        return []
    knocked = all_(_op('knock_t') > 0, ~(T_NOW < _op('knock_t')), T_NOW < _op('knock_t') + KNOCKOUT_POSE_TICKS,
                   V.s3k_dead.eq(0))
    return for_act(c['acts'], 1, [
        when(knocked, [*hold_pose(KNOCKOUT_POSE, 0, 1, V.player_x, V.player_y)]),
    ])


# the opening family (objects.py FAMILIES): Obj_AIZPlaneIntro from the level's first tick to the release on its clock
# (aiz_opening_t), once a tick before sub_67A08's push (game.py playTail), so its triggers read the pre-push x
# detail: zones/angel-island/docs/NOTES.md#opening.family
family = {
    'retained': lambda row, rows=None: row['kind'] in KIND.values(),
    'declarationsAfterSprings': _declarations_after_springs,
    'afterWindow': lambda c: for_act(c['acts'], 1, [call(_s('story'))]) if c['has'](1) else [],
    'resetTail': lambda c: _reset(c) if c['has'](1) else [],
    # a death before the forced checkpoint replays the opening (game.py _camera_reset), which keeps the rows & the story's
    # state, so an act 1 respawn idles the story as a new run does & the replay starts the flight again (act 2's ending
    # resets the shared knuckles row in its own respawnTail, kinds/act2_events.py)
    'respawnTail': lambda c: for_act(c['acts'], 1, _reset(c)) if c['has'](1) else [],
    'poses': _poses,
    'proceduresAfterContacts': lambda c: [procedure(_s('story'), _story(c))] if c['has'](1) else [],
}


# the screen rows' tables: x, y & frame (-1 not drawn) per row & tick, row r's tick t at (r - 1) * ticks + t
def _screen_tables(view):
    paths = _screen_paths(view['halfWidth'] * 2 / 320, 1)

    def at(read):
        values = []
        for name, *_ in SCREEN:
            for i in range(T['ticks']):
                p = paths[name][i + 1]
                values.append(-1 if p is None else read(p))
        return values

    return [
        list_(_s('screen_x'), at(lambda p: js_round(p['x']))),
        list_(_s('screen_y'), at(lambda p: js_round(-p['y']))),
        list_(_s('screen_frame'), at(lambda p: p['frame'])),
    ]


def _replace_item(name, index, value):
    return _op_list(name).replace(index, value)


# a new run (objects_reset) or a respawn leaves the opening idle w/ every story row gone
def _reset(c):
    return [
        _op('last').set(0), _op('routine').set(R['idle']), _op('knock_t').set(0), _op('k_routine').set(0),
        *[[put('active', 0, row), put('visible', 0, row)] for row in _story_rows(c)],
        *[_replace_item('e_state', i + 1, 0) for i in range(EMERALDS)],
    ]


def _story(c):
    view = c['view']
    sy = 1
    knux, rock = _nth_row(c, KIND['knuckles']), _nth_row(c, KIND['rock'])
    t = _op('t')

    # Animate_Raw on Knuckles' byte script (k_script the start, k_af anim_frame, k_timer anim_frame_timer)
    def mem(offset):
        return _op_list('knux_bytes')[_op('k_script') + offset]

    animate = [
        _op('k_timer').change(-1),
        when(_op('k_timer') < 0, [
            _op('k_af').change(1), _op('k_byte').set(mem(_op('k_af') + 2)),
            # $F8: AnimateRaw_Jump to the script at the next byte's offset, then $FC's restart
            when(_op('k_byte').eq(0xf8), [
                _op('k_script').set(_op('k_script') + mem(_op('k_af') + 3)), _op('k_byte').set(0xfc),
            ]),
            when(_op('k_byte').eq(0xfc), [_op('k_frame').set(mem(2)), _op('k_timer').set(mem(1)), _op('k_af').set(0)],
                 else_=[_op('k_frame').set(_op('k_byte')), _op('k_timer').set(mem(1))]),
        ]),
    ]
    move_sprite2 = [_op('k_x').change(_op('k_vx')), _op('k_y').change(_op('k_vy'))]

    # ObjCheckFloorDist at (x, y + radius): its d1 is the floor probe's distance less 1 (the probe counts to the solid
    # pixel's top edge, d1 to the free pixel above it)
    def floor_at(x, y, radius):
        return floor_distance(floor(x), 0 - (floor(y) + radius))

    def landed():
        return V.s3k_sensor_found & (V.s3k_sensor_distance < 1)

    def d1():
        return V.s3k_sensor_distance - 1

    rock_y = -(KNUX['y'] + ROCK_AT)
    knux_start = [
        _op('k_routine').set(K['wait']), _op('k_x').set(KNUX['x']), _op('k_y').set(KNUX['y']), _op('k_vx').set(0),
        _op('k_vy').set(0), _op('k_frame').set(KNUX['frame']), _op('k_flip').set(1), _op('k_af').set(0),
        _op('k_timer').set(0), _op('k_script').set(SCRIPT['jump']),
        put('active', 1, rock), put('visible', 0, rock), put('frame', 0, rock), put('x', KNUX['x'], rock),
        put('y', rock_y, rock),
    ]
    # loc_61F82: the rock's frame 1 breaks into 12 pieces at once (BreakObjectToPieces: the rock itself is piece 0 w/
    # its own $80 word), each loc_2A5F8's MoveSprite2 & $18 gravity; common.py piece_tick moves them from this tick
    rock_break = [put('active', 0, rock), put('visible', 0, rock)]
    for k, (vx, vy) in enumerate(CORK_SPEED):
        rock_break.extend(spawn_piece(c, state=PIECE_STATE['cork-fragment'] if k else PIECE_STATE['cork-parent'],
                                      frame=100 + k, x=KNUX['x'], y=rock_y, vx=vx / 256, vy=-vy / 256,
                                      gravity=0x18 / 256, flip=1))
    # loc_67900: each emerald at Player_1 after the knockout's push, its first MoveSprite in the same tick
    emerald_spawn = []
    for i in range(EMERALDS):
        emerald_spawn.extend([
            _replace_item('e_x', i + 1, PLAYER_X + LAST_PUSH + _op_list('emerald_vx')[i + 1]),
            _replace_item('e_y', i + 1, PLAYER_Y + EMERALD_VY / 256),
            _replace_item('e_vx', i + 1, _op_list('emerald_vx')[i + 1]),
            _replace_item('e_vy', i + 1, (EMERALD_VY + GRAVITY) / 256), _replace_item('e_state', i + 1, 1),
        ])
    # the raised sonic's offset on screen, the difference of the two rounded hold heights
    raise_dy = js_round(-(HOLD_Y - RAISE - 0x70) * sy) - js_round(-(HOLD_Y - 0x70) * sy)
    screen_row = _screen_rows(c)
    # the flight's rows from the tables (each row's last tick holding past the table's end)
    flight_rows = [
        _op('i').set(1), repeat(len(SCREEN), [
            _op('row').set(_op_list('screen_rows')[_op('i')]), _op('index').set((_op('i') - 1) * T['ticks'] + t),
            when(t > T['ticks'], [_op('index').set(_op('i') * T['ticks'])]),
            _op('frame').set(_op_list('screen_frame')[_op('index')]),
            when(_op('frame') < 0, [put('active', 0, _op('row')), put('visible', 0, _op('row'))], else_=[
                put('active', 1, _op('row')), put('visible', 1, _op('row')), put('frame', _op('frame'), _op('row')),
                put('x', _op_list('screen_x')[_op('index')], _op('row')),
                put('y', _op_list('screen_y')[_op('index')], _op('row')),
            ]),
            _op('i').change(1),
        ]),
        when(_op('raised').eq(1), [put('y', get('y', screen_row['sonic']) + raise_dy, screen_row['sonic'])]),
    ]
    screen_gone = [[put('active', 0, row), put('visible', 0, row)] for row in screen_row.values()]
    # the flight starts on the opening's first tick, or, after a respawn's reset (whose replay first reaches the story a
    # tick or two into aiz_opening_t), on the first tick the idle story sees the opening running
    intro = [
        when(t.eq(1) | (_op('routine').eq(R['idle']) & V.aiz_opening.eq(1)), [
            _op('routine').set(R['flight']), _op('raised').set(0), _op('knock_t').set(0), _op('k_routine').set(0),
            *[_replace_item('e_state', i + 1, 0) for i in range(EMERALDS)],
        ]),
        when(_op('routine').eq(R['flight']) & ~(t < T['events']['waitKnuckles']), [_op('routine').set(R['waitKnuckles'])]),
        # routines $16-$1A on the player x as it stood before this tick's push
        when(_op('routine').eq(R['knock']), [when(~(PLAYER_X < TRIGGERS['knockout']), [
            _op('routine').set(R['done']), _op('knock_t').set(t), V.aiz_knockout.set(1), *emerald_spawn,
        ])]),
        when(_op('routine').eq(R['raise']), [when(~(PLAYER_X < TRIGGERS['raise']), [
            _op('routine').set(R['knock']), _op('raised').set(1),
        ])]),
        when(_op('routine').eq(R['waitKnuckles']), [when(~(PLAYER_X < TRIGGERS['knuckles']), [
            _op('routine').set(R['raise']), *knux_start,
        ])]),
        # the flight's rows from the tables until the knockout tick, which still draws sonic
        when((_op('routine') > R['idle']) & (~_op('routine').eq(R['done']) | t.eq(_op('knock_t'))), flight_rows,
             else_=[when(_op('routine').eq(R['done']), screen_gone)]),
    ]

    # a knuckles routine that held since last tick
    def stays(routine):
        return _op('k_old').eq(routine) & _op('k_routine').eq(routine)

    knux_row = when(_op('k_routine') > 0, [
        put('active', 1, knux), put('visible', 1, knux), put('x', floor(_op('k_x')), knux),
        put('y', 0 - floor(_op('k_y')), knux), put('frame', _op('k_frame'), knux), put('flip', _op('k_flip'), knux),
    ], else_=[put('active', 0, knux), put('visible', 0, knux)])
    knuckles = [
        _op('k_old').set(_op('k_routine')),
        # loc_61DF4 -> loc_61E02: the intro object's deletion (the knockout, this tick) starts the jump & Pal_CutsceneKnux
        when(_op('k_routine').eq(K['wait']) & _op('knock_t').eq(t), [
            _op('k_routine').set(K['jump']), _op('k_vx').set(KNUX['jump'][0] / 256), _op('k_vy').set(KNUX['jump'][1] / 256),
        ]),
        # loc_61E24: byte_666AF, MoveSprite, the floor only while falling; landing holds frame $16 for $7F + 1 ticks
        when(stays(K['jump']), [
            _op('k_script').set(SCRIPT['jump']), *animate,
            _op('e_old').set(_op('k_vy')), _op('k_x').change(_op('k_vx')), _op('k_y').change(_op('k_vy')),
            _op('k_vy').change(GRAVITY / 256),
            when(~(_op('e_old') < 0), [*floor_at(_op('k_x'), _op('k_y'), KNUX['yRadius']), when(landed(), [
                _op('k_y').change(d1()), _op('k_routine').set(K['hold']), _op('k_frame').set(KNUX['landFrame']),
                _op('k_wait').set(KNUX['hold']),
            ])]),
        ]),
        # loc_61E64's Obj_Wait, whose callback (loc_61E6A) turns him left at -$600 & runs on into loc_61E96 this tick
        when(stays(K['hold']), [_op('k_wait').change(-1), when(_op('k_wait') < 0, [
            _op('k_routine').set(K['run']), _op('k_flip').set(0 - _op('k_flip')), _op('k_script').set(SCRIPT['run']),
            _op('k_vx').set(-KNUX['run'] / 256), _op('k_vy').set(0), _op('k_wait').set(KNUX['leg']), _op('k_leg').set(1),
        ])]),
        # loc_61E96: Animate_Raw, MoveSprite2 & Obj_Wait; loc_61EA8 turns him back, loc_61EC2 stops for the laugh
        # (loc_62056)
        when(_op('k_routine').eq(K['run']), [*animate, *move_sprite2, _op('k_wait').change(-1), when(_op('k_wait') < 0, [
            when(_op('k_leg').eq(1), [
                _op('k_vx').set(0 - _op('k_vx')), _op('k_flip').set(0 - _op('k_flip')), _op('k_wait').set(KNUX['leg']),
                _op('k_leg').set(2),
            ], else_=[
                _op('k_routine').set(K['laugh']), _op('k_wait').set(KNUX['laugh']), _op('k_script').set(SCRIPT['laugh']),
                _op('k_timer').set(0), _op('k_af').set(0), _op('k_frame').set(KNUX['laughFrame']),
            ]),
        ])]),
        # loc_61EE0: the laugh, then loc_61EEC's exit at +$600 (game.py fades to the level music on the same tick)
        when(stays(K['laugh']), [*animate, _op('k_wait').change(-1), when(_op('k_wait') < 0, [
            _op('k_routine').set(K['exit']), _op('k_script').set(SCRIPT['run']), _op('k_vx').set(KNUX['run'] / 256),
        ])]),
        # loc_61F10: on screen (Render_Sprites' 320 px test, from the camera's native left edge) he runs on; off it,
        # loc_61F22's release
        when(stays(K['exit']), [
            when(floor(_op('k_x')) - (V.camera_native_x - 0xa0) < 320 + KNUX['width'], [*animate, *move_sprite2],
                 else_=[_op('k_routine').set(K['leave']), _op('k_cam').set(V.camera_x), V.aiz_release.set(1)]),
        ]),
        knux_row,
        when(_op('knock_t').eq(t), rock_break),
    ]
    # the wider view's exit after the release (routine 14), stepped once a tick w/o the opening's clock: he runs on at
    # $600 & goes w/ a view that follows sonic right, so he always clears its edge
    # detail: zones/angel-island/docs/NOTES.md#opening.leave
    leave = when(stays(K['leave']), [
        when(all_(V.camera_x > _op('k_cam'), V.camera_x - _op('k_cam') < VIEW_STEP),
             [_op('k_x').change(V.camera_x - _op('k_cam'))]),
        _op('k_cam').set(V.camera_x),
        when(abs_(floor(_op('k_x')) - V.camera_x) < view['halfWidth'] + KNUX['width'], [*animate, *move_sprite2],
             else_=[_op('k_routine').set(0)]),
        knux_row,
    ])

    # loc_67938 (MoveSprite, then the floor once falling) & loc_6795C (gone when Knuckles passes it going its way; while
    # he passes it the other way it skips Draw_Sprite)
    def e(name):
        return _op_list(name)[_op('j')]

    def set_e(name, value):
        return _replace_item(name, _op('j'), value)

    # subtype 2 * (j - 1): subtypes 2, 6 & $A (bit 1) take his speed negated
    his_way = _op('k_vx') * (1 - 2 * ((_op('j') - 1) % 2))
    emeralds = [
        _op('j').set(1), repeat(EMERALDS, [
            _op('row').set(_op_list('emerald_rows')[_op('j')]),
            when(e('e_state').eq(1), [when(~_op('knock_t').eq(t), [
                _op('e_old').set(e('e_vy')), set_e('e_x', e('e_x') + e('e_vx')), set_e('e_y', e('e_y') + e('e_vy')),
                set_e('e_vy', e('e_vy') + GRAVITY / 256),
                when(~(_op('e_old') < 0), [*floor_at(e('e_x'), e('e_y'), EMERALD_RADIUS), when(landed(), [
                    set_e('e_y', e('e_y') + d1()), set_e('e_state', 2),
                ])]),
            ])]),
            put('visible', 1, _op('row')),
            when(e('e_state').eq(2), [when(all_(~(floor(_op('k_x')) < floor(e('e_x')) - 8),
                                                floor(_op('k_x')) < floor(e('e_x')) + 8), [
                when(~(his_way < 0), [set_e('e_state', 3)], else_=[put('visible', 0, _op('row'))]),
            ])]),
            when(e('e_state').eq(1) | e('e_state').eq(2), [
                put('active', 1, _op('row')), put('frame', _op('j') - 1, _op('row')), put('x', floor(e('e_x')), _op('row')),
                put('y', 0 - floor(e('e_y')), _op('row')),
            ], else_=[put('active', 0, _op('row')), put('visible', 0, _op('row'))]),
            _op('j').change(1),
        ]),
    ]

    # every objects_motion call admits the live story rows to the draw (the screen rows always, the others near the view)
    def near(row):
        return all_(abs_(get('x', row) - V.camera_x) < view['halfWidth'] + 80,
                    abs_(get('y', row) - V.camera_y) < view['height'] / 2 + 80)

    screen_rows = set(screen_row.values())
    admit = [when(all_(get('active', row).eq(1), get('visible', row).eq(1), *([] if row in screen_rows else [near(row)])),
                  [L.obj_slots.append(row)])
             for row in _story_rows(c)]
    return [
        when((T_NOW > 0) & ~T_NOW.eq(_op('last')), [
            _op('last').set(T_NOW), _op('t').set(T_NOW),
            *intro,
            when(_op('k_routine') > 0, knuckles),
            when(_op('knock_t') > 0, emeralds),
        ]),
        leave,
        when(_op('routine') > R['idle'], admit),
    ]
