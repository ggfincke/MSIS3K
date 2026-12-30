# engine/objects/animals.py
# the animal a defeated badnik frees & its score popup (Obj_Explosion loc_1E5F6 -> Obj_Animal -> Obj_EnemyScore)

from engine.core.tables import read_table
from engine.core.blocks import V, abs_, call, floor, procedure, repeat, scalar, when
from engine.objects.kinds import in_source_range, source_range_offset
from engine.objects.rows import all_, get, item, on_screen, put
from engine.objects.terrain import FLOOR, object_tile_point
from engine.player import sidekick, sidekick_ai, super_forms
from engine.player.characters import P2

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
def _animal_floor(radius=12):
    px, py, l, h, r, d1 = (animal(name) for name in ['px', 'py', 'l', 'h', 'r', 'd1'])
    return [
        px.set(floor(get('x'))), py.set(floor(0 - get('y')) + radius), l.set(py % 16),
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


# ChildObjDat_86B9A fans out in pairs, reversing the middle pair, then fills the gap at the center
def _capsule_offset(index, offset):
    return [
        offset.set(8 * floor((index + 1) / 2)),
        when(index > 6, [offset.set(4)]),
        when(offset.eq(16), [offset.set(0 - offset)]),
        when((index % 2).eq(1), [offset.set(0 - offset)]),
    ]


# loc_6EFB2 & loc_89DC4 use the same prison children. both spread right first, then left
def _prison(c, parent):
    kinds = [kind for kind in ('hatch', 'gapsule') if c['live'](kind)]
    return c['rowIs'](*kinds, index=parent) if kinds else None


# sub_86A7A & sub_89DEE alternate the zone pair and release a child every eight ticks, after the init draw & the
# tick the countdown underflows. keep the child index in range above the three badnik phases. count siblings,
# since freed slots need not be adjacent
def _rescue(c, pool):
    slot, other, index = animal('a'), animal('j'), animal('r')
    offset = animal('x')
    spread = _capsule_offset(index, offset)
    prison = _prison(c, V.obj_i)
    if prison is not None:
        # ChildObjDat_89ED0 starts at center, then pairs at the button edges & just inside the hull
        distance = 16 * (index > 0) + 12 * (index > 2)
        spread = [when(prison, [
            offset.set(distance * (2 * (index % 2) - 1)), put('frame', 0, slot),
        ], else_=spread)]
    flying = c['view'].get('zoneId') == 'lava-reef'
    # the switch sits above the hull. child positions are relative to the hull itself
    switches = [kind for kind in ('hatch', 'exit-button') if c['live'](kind)]
    return procedure('s3k_rescue_animal', [
        index.set(0), other.set(pool[0]),
        repeat(len(pool), [
            when(all_(get('active', other).eq(1), get('range', other) > 2, get('parent', other).eq(V.obj_i)),
                 [index.change(1)]),
            other.change(1),
        ]),
        put('parent', V.obj_i, slot), put('range', 3 + index, slot), put('timer', 8 * index + 2, slot),
        *spread,
        put('x', floor(get('x')) + offset, slot), put('y', 4 - floor(0 - get('y')), slot),
        when(c['rowIs'](*switches), [put('y', get('y', get('parent')) + 4, slot)]) if switches else [],
        # flying children keep child_dx in subtype. the ordinary dx column changes every row tick
        put('subtype', offset, slot) if flying else [],
        put('dx', offset, slot) if c['view'].get('zoneId') == 'flying-battery' else [],
        put('state', ANIMAL_STATE['first'] + index % 2, slot),
        put('flip', 1 - 2 * (offset < 0), slot), put('vx', 2 * get('flip', slot), slot),
        put('vy', 0 if flying else 3.5 - (index % 4) / 2, slot),
    ], label='release a capsule animal',
        comment='Count only this capsule’s children. They take turns coming out and never create a score popup.')


# loc_86854 turns toward the nearest player on landing during the clear. loc_89D18 keeps the prison's direction
def _rescue_hop(c, index):
    x, target = floor(get('x')), animal('px')
    # loc_70870 & loc_778DA set _unkFAA8 before results; loc_2DCF8 clears it before the post-results walk (soz 5/6)
    if c['view'].get('zoneId') == 'flying-battery':
        clearing = V.fbz_phase.eq(7)
    else:
        clearing = (V.obj_boss_phase.eq(5) & V.s3k_transition_state.eq(0)) | V.s3k_transition_state.eq(2)
    # Find_SonicTails compares both players' x strictly (bls keeps P1); include mode 2 fly-in (routine 4) & scripted
    # mode 3, while excluding no-partner (0), parked/spectator (5), and mode 2 off-map respawn wait (routine != 4)
    partner = (sidekick.passing() | V.s3k_sidekick.eq(3)
               | (V.s3k_sidekick.eq(2) & V.s3k_cpu_routine.eq(sidekick_ai.ROUTINE['fly_in'])))
    turn = [
        target.set(floor(V.player_x)),
        when(partner & (abs_(floor(P2.player_x) - x) < abs_(target - x)),
             [target.set(floor(P2.player_x))]) if c['chars'] else [],
        put('flip', 2 * ((x < target) & clearing) - 1), put('vx', 2 * get('flip')),
    ]
    prison = _prison(c, get('parent'))
    if prison is not None:
        turn = [when(~prison, turn)]
    return [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0x20 / 256),
        call('s3k_animal_floor'),
        when(animal('d1') < 0, [
            put('y', get('y') - animal('d1')), put('vy', 3.5 - (index % 4) / 2), *turn,
        ]),
    ]


# loc_8689C -> loc_868B6: follow the swinging hull until release, then steer above player one
def _rescue_flight(index):
    def steer(axis, negative, limit):
        speed = 'v' + axis
        candidate = get(speed) + (1 - 2 * negative) / 16
        return when(~(abs_(candidate) > limit), [put(speed, candidate)])

    # sub_869F6 compares unsigned words, including the target just above the top of the map
    target_y = (floor(0 - V.player_y) - 48 - 2 * index) % 65536
    return [
        steer('x', floor(get('x')) % 65536 > floor(V.player_x) % 65536, 3),
        steer('y', ~(floor(0 - get('y')) % 65536 > target_y), 1),
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('flip', 1 - 2 * (get('vx') < 0)),
        # loc_2DCF8 clears _unkFAA8. loc_868B6 finishes this move before handing off to loc_868F2
        when(V.lrz_phase.eq(5), [put('timer', -1), put('flip', -1)]),
    ]


# loc_86820 & loc_89CE2 only draw on their first tick. every later tick ends in Sprite_CheckDelete, which tests x after
# the move and never y. a badnik's animal goes by its on-screen bit instead
def _rescue_motion(c):
    index = get('range') - 3
    parent = get('parent')
    view, column = c['view'], animal('x')
    flying = view.get('zoneId') == 'lava-reef'
    first, waiting = [], []
    if flying:
        waiting.extend([
            put('x', floor(get('x', parent)) + get('subtype')),
            put('y', 0 - floor(0 - get('y', parent)) - 4),
        ])
        move = [when(get('timer') < 0, [put('x', get('x') - 2)], else_=_rescue_flight(index))]
        note = 'Follow the hull until launch. After results, steer once more. A negative timer keeps flying left.'
    else:
        if view.get('zoneId') == 'flying-battery':
            # the boss lays out a temporary row after spawning. restore child_dx before the first draw
            first.append(put('x', get('x', parent) + get('dx')))
        move = _rescue_hop(c, index)
        note = 'Keep the launch pose through the countdown. Only end capsules turn on landing, toward the nearest ' \
               'active or returning player during clearing.'
    # Sprite_CheckDelete (loc_85094) hides at once & writes Delete_Current_Sprite for the next dispatch;
    # Process_Sprites (loc_1AB0E) skips dynamic slots (from Dynamic_object_RAM+object_size) on ordinary death
    # (s3k_dead > 0), keeping drowning (routine $C, s3k_dead -1) running
    retire = [put('active', 0), put('visible', 1), put('range', 0), put('parent', 0),
              *([put('subtype', 0)] if flying else [])]
    return procedure('s3k_capsule_motion', [
        when(~(V.s3k_dead > 0), [
            when(get('active').eq(2), retire, else_=[
                when(get('timer').eq(8 * index + 2), [put('timer', get('timer') - 1), *first], else_=[
                    when(get('timer') > 0, [put('timer', get('timer') - 1), *waiting], else_=[
                        *move, put('frame', 1 - floor(V.stage_ticks / 8) % 2),
                    ]),
                    column.set(source_range_offset(view, get('x'))),
                    when(~in_source_range(view, column), [put('active', 2), put('visible', 0)]),
                ]),
            ]),
        ]),
    ], label='move rescued animals',
        comment=note + ' Animals leave by their distance to the side. Falling or flying out of view keeps them. '
                       'An out-of-range animal hides at once and frees its slot on the next tick; ordinary death '
                       'pauses both motion and pending deletion until respawn.')


def _score_row():
    return [('active', 1), ('visible', 1), ('state', ANIMAL_STATE['score']), ('range', 0),
            ('x', get('x')), ('y', get('y')), ('vx', 0), ('vy', 3), ('flip', 1), ('timer', 0)]


# Child6_EndSignScore uses Obj_EnemyScore's first frame without spawning an animal or changing the chain
def sign_score(c):
    pool = [i + 1 for i, row in enumerate(c['rows']) if row['kind'] == ANIMAL_KIND]
    if not pool:
        return []
    slot, other = animal('s'), animal('j')
    return [
        slot.set(0), other.set(pool[0]),
        repeat(len(pool), [
            when(slot.eq(0) & get('active', other).eq(0), [slot.set(other)]),
            other.change(1),
        ]),
        when(slot > 0, [
            *(put(name, value, slot) for name, value in _score_row()),
            put('frame', 0, slot), put('parent', 0, slot),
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
    scored = _score_row()
    # loc_86820 & loc_89CE2 release only animals. only a badnik's loc_2C924 takes a second slot for points
    zone = c['view'].get('zoneId')
    rescue = super_forms.enabled(zone) and any(c['live'](kind) for kind in ('capsule', 'exit-button', 'hatch', 'gapsule'))
    take_score = animal('s').eq(0)
    if rescue:
        take_score = take_score & get('enemy').eq(1)
        released.append(('parent', 0))
        scored.append(('parent', 0))
        if zone == 'lava-reef':
            released.append(('subtype', 0))
            scored.append(('subtype', 0))
    spawn = [
        animal('a').set(0), animal('s').set(0), animal('j').set(pool[0]),
        repeat(len(pool), [
            when(get('active', animal('j')).eq(0), [
                when(animal('a').eq(0), [animal('a').set(animal('j'))], else_=[
                    when(take_score, [animal('s').set(animal('j'))]),
                ]),
            ]),
            animal('j').change(1),
        ]),
        when(animal('a') > 0, [
            *(at('a', name, value) for name, value in released),
            when(get('enemy').eq(0), [call('s3k_rescue_animal')]) if rescue else [],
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
    extra = []
    radius = 12
    if rescue:
        radius = 12 - 4 * (get('range') > 2)
        extra = [_rescue(c, pool), _rescue_motion(c)]
        motion = [when(get('range') > 2, [call('s3k_capsule_motion')], else_=motion)]
    return {
        'declarations': [scalar(id) for id in SCALARS],
        'procedures': [procedure('s3k_animal_spawn', spawn), procedure('s3k_animal_floor', _animal_floor(radius)),
                       procedure('s3k_animal_motion', motion), *extra],
    }
