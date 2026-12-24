# engine/objects/animals.py
# the animal a defeated badnik frees & its score popup (Obj_Explosion loc_1E5F6 -> Obj_Animal -> Obj_EnemyScore)

from engine.core.tables import read_table
from engine.core.blocks import V, call, floor, procedure, repeat, scalar, when
from engine.objects.rows import all_, get, item, on_screen, put
from engine.objects.terrain import FLOOR, object_tile_point

# the pool's rows, appended after the zone's own pools so no earlier row moves: AllocateObject's first free slot takes
# the animal & the next one its score, and a full pool skips them as a failed allocation does
ANIMAL_KIND = 'animal'
ANIMAL_ROWS = 16
# * rows draw by state after obj_sheet_by_state's twelve (engine/objects/draw.py): 12 & 13 the byte_2C7BA pair, 14 the
#   score; range is the routine (0 init loc_2C924, 1 release fall loc_2C9E0, 2 the type's own), timer anim_frame_timer
ANIMAL_STATE = {'first': 12, 'score': 14}
# Obj_Animal's $300 behind most objects w/ low art (make_art_tile(ArtTile_Animals1/2,0,0)), Obj_EnemyScore's $80 in front
# w/ high art (make_art_tile(ArtTile_StarPost,0,1))
# * keyed by state number, as js's integer-like keys
ANIMAL_PRIORITY = read_table('assets/tables/engine-objects-animals.json', 'ANIMAL_PRIORITY', dict, 3)
ANIMAL_HIGH = {14: 1}
# word_2C7EA's $32 & $34 by type, the x & y speeds the release landing sets (px/tick, x negative leftward, y up), and
# the routine Animal_Index runs from that landing ($30 * 2 + 4): hop is loc_2CA7C (MoveSprite2 then $18, the frame
# toggling every 2 ticks), run is loc_2CA3C (MoveSprite, frame 1 rising & 0 falling)
TYPES = [{'vx': vx, 'vy': vy, 'routine': routine} for vx, vy, routine in
         read_table('assets/tables/engine-objects-animals.json', 'animal_types', list, 12)]
SCALARS = ['s3k_animal_' + name for name in ['a', 's', 'j', 'px', 'py', 'l', 'x', 'h', 'r', 'd1']]


# one of the pool's scalars by its short name
def animal(name):
    return V['s3k_animal_' + name]


# the pool rows, hidden until a defeat frees them; source -6 marks them in the row pin
def animal_rows():
    return [{'kind': ANIMAL_KIND, 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'frame': 0, 'state': ANIMAL_STATE['first'],
             'width': 8, 'top': 8, 'source': -6} for _ in range(ANIMAL_ROWS)]


# the art each state draws: a zone's pair is [{type, art}, {type, art}], its byte_2C7BA row & the library kind of the
# animal its PLC_Animals loads at ArtTile_Animals1 & 2
def animal_state_kinds(pair):
    first = ANIMAL_STATE['first']
    return {first: pair[0]['art'], first + 1: pair[1]['art'], ANIMAL_STATE['score']: 'enemy-score'}


# a costume zone's draw pass for row obj_row (engine/objects/runtime.py's drawPasses hook): the animals 1, behind every object,
# and the score 2, after the player group & high terrain; any other row 0
def animal_pass():
    return get('kind', V.obj_row).eq(ANIMAL_KIND) * (2 - (get('state', V.obj_row) < ANIMAL_STATE['score']))


# one chunk cell for FindFloor at source row `row` & column s3k_animal_px: s3k_animal_h is its height after both flips,
# or 0 where the source takes the cell as empty (tile index 0, no bit $C top solidity, or collision index 0). bit $C is
# ObjCheckFloorDist's d5, & the shapes are the main path's too, not the path sonic last took (Collision_addr)
def _floor_cell(row):
    word = V.s3k_tile_word
    return [
        word.set(0), V.s3k_tile_shape.set(0), V.s3k_probe_x.set(animal('px')), V.s3k_probe_y.set(0 - row),
        object_tile_point(FLOOR),
        animal('h').set(0),
        when(all_(word % 1024 > 0, (floor(word / 4096) % 2).eq(1), V.s3k_tile_shape > 0), [
            animal('x').set(animal('px') % 16),
            when((floor(word / 1024) % 2).eq(1), [animal('x').set(15 - animal('x'))]),
            animal('h').set(item('s3k_heights', V.s3k_tile_shape * 16 + animal('x') + 1)),
            when((floor(word / 2048) % 2).eq(1), [animal('h').set(0 - animal('h'))]),
        ]),
    ]


# ObjCheckFloorDist on row obj_i (y_radius $C) as FindFloor (sub_F264) & FindFloor2 (sub_F30C) compute it: d1 in
# s3k_animal_d1, the rows to move so the probe sits on the last free row above the floor. only d1 < 0 matters to the
# animal, so the cell below (FindFloor's empty path, never negative) is not read
def _animal_floor():
    px, py, l, h, r, d1 = (animal(name) for name in ['px', 'py', 'l', 'h', 'r', 'd1'])
    return [
        px.set(floor(get('x'))), py.set(floor(0 - get('y')) + 12), l.set(py % 16),
        d1.set(0), _floor_cell(py),
        when((h > 0) & (h < 16), [d1.set(15 - (l + h))], else_=[
            # a full cell, or a ceiling cell whose solid top holds the probe, reads the cell above (loc_F2FE)
            when(h.eq(16) | ((h < 0) & (l + h < 0)), [
                _floor_cell(py - 16), r.set(15 - l),
                when(h > 0, [r.set(15 - (l + h))], else_=[when(l + h < 0, [r.set(0 - (l + h) - 1)])]),
                d1.set(r - 16),
            ]),
        ]),
    ]


# the animal pool's runtime for a zone whose object descriptor sets `animals` (its byte_2C7BA pair): `s3k_animal_spawn`
# (s3k_object_defeat calls it w/ the defeated row as obj_i), `s3k_animal_floor` & `s3k_animal_motion`, the tick
# objects_motion runs on every live animal row. it draws on Random_Number (engine/game.py s3k_random_number)
def create_animals(c, pair):
    rows = c['rows']
    pool = [i + 1 for i, row in enumerate(rows) if row['kind'] == ANIMAL_KIND]
    a, b = (TYPES[animal_type['type']] for animal_type in pair[:2])
    first, score = ANIMAL_STATE['first'], ANIMAL_STATE['score']

    # a $32 or $34 speed by the row's state, the pair's first type at state 12 & its second at 13
    def speed(field):
        return a[field] + (get('state') - first) * (b[field] - a[field])

    # render_flags bit 7: the last drawn place met the view, w/ width_pixels 8 & Render_Sprites' assumed 32 px height
    shown = on_screen(c, 8, 32)

    # a landing once the speed no longer rises: FindFloor's d1 < 0 snaps the row onto the floor, keeping its subpixel
    def land(then):
        return when(~(get('vy') > 0), [
            call('s3k_animal_floor'),
            when(animal('d1') < 0, [put('y', get('y') - animal('d1')), *then]),
        ])

    # loc_2CA7C bounces at $34 on each landing (no turn for a badnik's subtype 0) & flaps frames 0/1 every 2 ticks once its
    # 7-tick timer runs out; loc_2CA3C draws frame 1 rising & 0 falling, bouncing at $34. bounce is the $34 the landing
    # sets
    def routine_of(kind, bounce):
        if kind == 'hop':
            return [
                put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0x18 / 256),
                land([put('vy', bounce)]),
                put('timer', get('timer') - 1), when(get('timer') < 0, [put('timer', 1), put('frame', 1 - get('frame'))]),
            ]
        return [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256),
            put('frame', 1),
            when(~(get('vy') > 0), [
                put('frame', 0), call('s3k_animal_floor'),
                when(animal('d1') < 0, [put('y', get('y') - animal('d1')), put('vy', bounce)]),
            ]),
        ]

    # a pair whose types share a routine (AIZ & MGZ hop, HCZ runs) runs it w/ the speed by state; one whose types run
    # different routines (CNZ's rabbit runs & its flicky hops) branches on the state, each type w/ its own $34
    if a['routine'] == b['routine']:
        routine = routine_of(a['routine'], speed('vy'))
    else:
        routine = when(get('state').eq(first), routine_of(a['routine'], a['vy']),
                       else_=routine_of(b['routine'], b['vy']))

    # loc_1E5F6 & loc_2C924's AllocateObject: the first free row takes the animal, the next the score it spawns. the score
    # frame is objoff_3E / 2 from the chain before this defeat counts: 0-3 along Enemy_Points, then 5 for 10,000 from
    # the 16th
    def at(slot, name, value):
        return put(name, value, animal(slot))

    released = [('active', 1), ('visible', 1), ('state', first), ('range', 0), ('frame', 2), ('x', get('x')),
                ('y', get('y')), ('vx', 0), ('vy', 0), ('flip', -1), ('timer', 0)]
    scored = [('active', 1), ('visible', 1), ('state', score), ('range', 0), ('x', get('x')), ('y', get('y')),
              ('vx', 0), ('vy', 3), ('flip', 1), ('timer', 0)]
    spawn = [
        animal('a').set(0), animal('s').set(0), animal('j').set(pool[0]),
        repeat(len(pool), [
            when(get('active', animal('j')).eq(0), [
                when(animal('a').eq(0), [animal('a').set(animal('j'))], else_=[
                    when(animal('s').eq(0), [animal('s').set(animal('j'))]),
                ]),
            ]),
            animal('j').change(1),
        ]),
        when(animal('a') > 0, [
            *(at('a', name, value) for name, value in released),
            when(animal('s') > 0, [
                *(at('s', name, value) for name, value in scored),
                when(V.s3k_chain < 3, [at('s', 'frame', V.s3k_chain)], else_=[
                    when(V.s3k_chain < 15, [at('s', 'frame', 3)], else_=[at('s', 'frame', 5)]),
                ]),
            ]),
        ]),
    ]

    # one row's tick. the score (loc_2CD0C) rises by MoveSprite2 from -$300, slowing $18 a tick, deleted at speed 0. the
    # animal inits still (frame 2, y_vel -$400) & is deleted once off screen (render_flags bit 7); the fall runs MoveSprite
    # ($38), lands on ObjCheckFloorDist < 0 w/ the type's $32/$34 & frame 1, then runs the type's routine. both face left
    motion = [
        V.obj_phase.set(get('range')),
        when(get('state').eq(score), [
            when(get('vy') > 0, [put('y', get('y') + get('vy')), put('vy', get('vy') - 0x18 / 256)],
                 else_=[put('active', 0)]),
        ], else_=[when(V.obj_phase.eq(0), [
            call('s3k_random_number'), put('state', first + V.s3k_rng_word % 2), put('frame', 2), put('vy', 4),
            put('timer', 7), put('range', 1),
        ], else_=[when(~shown, [put('active', 0)], else_=[
            when(V.obj_phase.eq(1), [
                put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256),
                land([put('vx', speed('vx')), put('vy', speed('vy')), put('frame', 1), put('range', 2)]),
            ], else_=routine),
        ])])]),
    ]
    return {
        'declarations': [scalar(id) for id in SCALARS],
        'procedures': [procedure('s3k_animal_spawn', spawn), procedure('s3k_animal_floor', _animal_floor()),
                       procedure('s3k_animal_motion', motion)],
    }
