# zones/doomsday/world.py
# scroll the seven sky bands and move the two foreground hulls with their weapons

from engine.core.animate import flicker
from engine.core.blocks import L, V, block, cos, declare, floor, list_, receive, repeat, sin, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.objects.rows import get
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.doomsday.encounter import SINKING
from zones.doomsday.field import BLAST, DEBRIS, SMOKE, STRUCK
from zones.doomsday.manifest import manifest
from zones.doomsday.shots import BLAST as RACK_BLAST
from zones.doomsday.shots import SMOKE as RACK_SMOKE
from zones.doomsday.shots import GUNS, UPPER_LAUNCH_TICKS, muzzle, seeker_high

PHASE, AGE = V.obj_boss_phase, V.ddz_age
X, Y = V.ddz_hull_x - V.camera_x, V.ddz_hull_y - V.camera_y
# loc_81d72, loc_81cc6 and loc_81f42 only set up the robot's parts, emerald and exhausts on the tick that makes them.
# phase 6 keeps the same parts, so its own age 0 still draws
ROBOT_READY = (PHASE > 4) & ~(PHASE.eq(5) & (AGE < 1))
# process_sprites stops every object the tick after sonic dies and redraws what last showed. loc_82184 marks an
# unlit flame hidden, so flames keep their last state. jets and loose parts never do, so they stay on
FLAME_LIT = V.opt_flash | (((V.ddz_flame_tick - 1) % 4) < 2)
STOPPED = (V.s3k_dead > 0) & (V.stage_ticks > V.ddz_flame_tick)
JET_LIT = FLAME_LIT | STOPPED


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='DDZ', act=act)


def _hull(c, collision):
    width = collision['widthChunks']
    robot = PHASE > 4

    def cell(get, put, _priority=None):
        column = floor(get('column') / 4)
        chunk = L.act1_layout[get('base') + column]
        # both ships share a plane. the wider display can reach the other ship's storage rectangle
        return [put('lookup', 1 + chunk * (column > 8).eq(robot))]

    hooks = {
        'chunkAt': lambda r, col: collision['layout'][r * width + col],
        'locals': ['base'], 'clock': V.stage_ticks,
        'row': lambda get, put, priority=None: [put('base', floor(get('row') / 4) * width + 1)],
        'cell': cell, 'key': [robot],
        'active': (PHASE > 1) & ~PHASE.eq(4) & (PHASE < 8),
        'camera': (512 + 1024 * robot - X, 0 - Y - 256),
    }
    return terrain_acts([(1, c['catalog'], hooks)], manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])


def _stamps(c, parts, name, entries, build):
    art = art_list(entries, c['blank'])
    title = 'Doomsday ' + name
    prefix = 'ddz_' + name
    declarations, passes = build(stamper(c['view']), art['number'])
    parts['targets'].append(sprite(prefix, title, declarations, [
        receive(prefix + '_draw_' + message, message, [when(active(), body)]) for message, body in passes.items()
    ], [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def _sky(c, parts):
    entries = c['catalog']['background']
    half = c['view']['halfWidth']

    def build(draw, number):
        x, y = V.ddz_band_x, V.ddz_band_y
        body = []
        for i, entry in enumerate(entries):
            # sub_596ea leaves the star band fixed and steps the other six speeds by 1/128
            left = floor(V.ddz_sky * (i + 2) / 128) if i else 0
            top = floor((0 - V.camera_y - 112) / 2) + 112 - 180
            body += [
                y.set(180 - (entry['top'] - top + entry['height']) % 384 + entry['height']),
                repeat(2, [
                    when((y > -180) & (y < 180 + entry['height']), [
                        x.set(0 - half - (left + 160 - half) % 512),
                        repeat(2 + int(half * 2 // 512), [
                            draw(x, y, number(entry['name'])), x.change(512),
                        ]),
                    ]), y.change(-384),
                ]),
            ]
        return [declare('ddz_band_x'), declare('ddz_band_y')], {'background_render': [when(detailed(), body)]}

    _stamps(c, parts, 'sky', entries, build)


def _wreck_top():
    # sub_82c86 and sub_82cd6 place a part by the parent's whole pixels, so it breaks loose without the
    # swing's fraction. native y runs down, and the parent's x is already whole
    return 0 - floor(0 - V.ddz_wreck_y) - V.camera_y


def _break_away(draw, view, speeds, ticks, parts):
    # obj_flickermove throws a loose part and lets it fall. it flips the part's own bit each tick, so the part
    # shows as it breaks loose and on every other tick after, whatever the frame count says
    return when(V.opt_flash | STOPPED | flicker(view, ticks).eq(0), [
        draw(x + vx / 256 * ticks, y - vy / 256 * ticks - 7 / 64 * ticks * (ticks - 1), part)
        for (vx, vy), (x, y, part) in zip(speeds, parts, strict=True)
    ])


def _ship(draw, number, view):
    jets = read_table('zones/doomsday/assets/tables/chase.json', 'JETS', tuple, 3)
    breaks = read_table('zones/doomsday/assets/tables/chase.json', 'GUN_BREAKS', tuple, 3)

    def guns(x, y):
        return [(*muzzle(i, x, y), L.ddz_guns[(0 - V['ddz_aim_' + str(i)] / 45) % 8 + 1]) for i in range(len(GUNS))]

    # loc_81e82 and loc_81f42 only set up on the ship's first tick, while its cockpit already shows
    return when(PHASE.eq(2), [when(AGE > 0, [
        when(detailed() & JET_LIT, [draw(X + x, Y - y, number('hull-7')) for x, y in jets]),
        [draw(*gun) for gun in guns(X, Y)],
    ])], else_=[
        # the jets go out with the ship while its guns come loose
        when(AGE < 120, [
            _break_away(draw, view, breaks, AGE, guns(V.ddz_wreck_x - V.camera_x, _wreck_top())),
        ]),
    ])


def _robot(draw, number, view):
    frame = V.ddz_arm_frame
    arm, hip, leg = read_table('zones/doomsday/assets/tables/chase.json', 'ROBOT_PARTS', tuple, 3)
    breaks = read_table('zones/doomsday/assets/tables/chase.json', 'PART_BREAKS', tuple, 3)
    # loc_81dcc stops the arm where it is when the robot goes down, and the emerald keeps that height
    sunk = PHASE.eq(7) & ~(AGE < SINKING)
    swing = (V.ddz_arm + AGE * ~sunk) % 78

    def parts(y):
        return [
            (X + arm[0], y - arm[1], L.ddz_arms[frame + 1]), (X + hip[0], y - hip[1], number('hull-5')),
            (X + leg[0], y - leg[1], L.ddz_legs[frame + 1]),
        ]

    return [
        frame.set(0),
        when(swing > 47, [frame.set(1), when((swing > 57) & (swing < 68), [frame.set(2)])]),
        # the arm passes in front of the emerald until the robot lets go of it
        when(sunk, [
            draw(V.ddz_wreck_x - V.camera_x, V.ddz_wreck_y - V.camera_y - 72 - frame, number('master-emerald-0')),
            when(AGE < SINKING + 120, [
                _break_away(draw, view, breaks, AGE - SINKING, parts(_wreck_top())),
            ]),
        ], else_=[
            draw(X + 128, Y - 72 - frame, number('master-emerald-0')),
            [draw(*part) for part in (parts(Y)[1], parts(Y)[2], parts(Y)[0])],
        ]),
    ]


def _each_row(body):
    cursor, row = V.ddz_exhaust_cursor, V.ddz_exhaust_row
    return when(detailed(), [
        cursor.set(1), repeat(L.obj_slots.length, [
            row.set(L.obj_slots[cursor]), when(get('active', row).eq(1), body), cursor.change(1),
        ]),
    ])


def _missile_flame(draw, *, front):
    row = V.ddz_exhaust_row
    kind, direction = get('kind', row), get('frame', row) - 8
    x, y = get('x', row) - V.camera_x, get('y', row) - V.camera_y
    seeker = kind.eq('seeker') & seeker_high(get('timer', row))
    missile = seeker if front else (kind.eq('missile') | kind.eq('seeker')) & ~seeker
    # createchild6 makes a field missile's flame as the missile loads. the wider view can reach a row before that
    lit = FLAME_LIT & ~(kind.eq('missile') & (get('timer', row) < 1))
    # byte_82af6 places each flame behind its parent, with diagonal offsets of 22 pixels
    return when(lit, [when(missile, [
        draw(x - L.ddz_offset[direction + 1], y + L.ddz_offset[(direction + 2) % 8 + 1], L.ddz_flames[direction + 1]),
    ])])


def _rocket_parts(draw, number, *, launching):
    # the flame shares its rocket's priority and waits for timer 1. the propeller shows at 0 and stays ahead.
    # loc_8253c lifts all three past the robot on the last launch tick
    row = V.ddz_exhaust_row
    x, y, timer = get('x', row) - V.camera_x, get('y', row) - V.camera_y, get('timer', row)
    early = timer < UPPER_LAUNCH_TICKS
    # sub_82c28 beats a flying rocket along with the robot, and both children go before they draw again
    beaten = PHASE.eq(7) & (timer > 0)
    rocket = get('kind', row).eq('barrage') & (get('frame', row) > 48) & (early if launching else ~early) & ~beaten
    # the child starts on frame 51, then advances on the first movement tick and every four ticks after
    prop = floor((timer + 3) / 4) % 7 + 1
    flame = when(FLAME_LIT, [when(rocket & (timer > 0), [draw(x - 24, y, number('hull-18'))])])
    propeller = when(rocket & ~(timer < 0) & (L.ddz_prop[prop] > 0), [draw(x + 8, y, L.ddz_prop[prop])])
    return flame, propeller


def _field_pieces(draw, who, art, shown=None):
    # field.py leaves each loose piece where its own turn put it. at age 0 it holds a slot but has yet to show
    n = V.ddz_piece
    age = L.ddz_field_age[n]
    return [n.set(1), repeat(V.ddz_field_last, [
        when(L.ddz_field[n].eq(who) & (age > 0 if shown is None else shown(L.ddz_field_link[n])), [
            draw(L.ddz_field_x[n] - V.camera_x, L.ddz_field_y[n] - V.camera_y, art(age, L.ddz_field_link[n])),
        ]), n.change(1),
    ])]


def _rack_pieces(draw, who, art):
    # a retiring missile can leave effects after its row is free. stamp earlier slots on top
    n = V.ddz_piece
    age = L.ddz_rack_age[n]
    return [n.set(V.ddz_rack_last), repeat(V.ddz_rack_last, [
        when(L.ddz_rack[n].eq(who) & (age > 0), [
            draw(L.ddz_rack_x[n] - V.camera_x, L.ddz_rack_y[n] - V.camera_y, art(age, 0)),
        ]), n.change(-1),
    ])]


def _field_art(number):
    # byte_832a8, byte_832ae, byte_832b4 and ani_bossexplosion, by the turns each piece has had
    def step(age, *ends):
        return sum(((age > end) for end in ends), 1)

    lists = [
        list_('ddz_debris', [number(f'ddz-{i}') for i in range(41, 49)]),
        list_('ddz_smoke', [number(f'hull-{i}') for i in range(24, 28)]),
    ]
    return (lists, lambda age, link: L.ddz_debris[link + floor((age + 3) / 4) % 4 + 1],
            lambda age, link: L.ddz_smoke[step(age, 4, 8, 13)], lambda age, link: L.ddz_bursts[step(age, 2, 4, 7, 11, 16)])


def _weapons(draw, number, view):
    def frames(name, start, count):
        return list_(name, [number('hull-' + str(i)) for i in range(start, start + count)])

    offsets = read_table('zones/doomsday/assets/tables/world.json', 'FLAME_OFFSETS', list, 8)
    prop_cycle = read_table('zones/doomsday/assets/tables/world.json', 'PROP_CYCLE', tuple, 7)
    exhausts = read_table('zones/doomsday/assets/tables/chase.json', 'EXHAUSTS', tuple, 2)
    lists, debris, smoke, blast = _field_art(number)
    # a rocket's row is free once it hits, so its body shows from the field list for four more ticks
    lower = _field_pieces(draw, STRUCK, lambda age, link: number('ddz-37'), lambda link: link.eq(37))
    upper = _field_pieces(draw, STRUCK, lambda age, link: number('ddz-49') + (number('ddz-50') - number('ddz-49')) * link.eq(50),
                          lambda link: link > 37)
    declarations = [
        *lists, declare('ddz_piece'), declare('ddz_exhaust_cursor'), declare('ddz_exhaust_row'),
        frames('ddz_flames', 16, 8),
        list_('ddz_offset', offsets.copy()),
        list_('ddz_prop', [number(f'hull-{i}') if i else 0 for i in prop_cycle]),
        declare('ddz_arm_frame'), frames('ddz_guns', 28, 8), frames('ddz_arms', 58, 3), frames('ddz_legs', 61, 3),
        list_('ddz_bursts', [number(f'boss-explosion-{i}') for i in range(6)]),
    ]
    hit = (V.ddz_cool > 0) & ((V.ddz_cool % 4) < 2) & ~V.opt_flash
    ship = PHASE.eq(2) | PHASE.eq(3)
    flame, propeller = _rocket_parts(draw, number, launching=False)
    # the cockpit and robot parts tuck under the high tiles. the guns and jets sit above them
    behind = [
        # debris is $300 and smoke $200, both under the rocks, missiles and sonic
        when(detailed(), [
            _field_pieces(draw, DEBRIS, debris), _field_pieces(draw, SMOKE, smoke), _rack_pieces(draw, RACK_SMOKE, smoke),
        ]),
        _each_row([_missile_flame(draw, front=False), *_rocket_parts(draw, number, launching=True)]),
        when(hit, [block('looks_seteffectto', {'VALUE': 60}, {'EFFECT': 'BRIGHTNESS'})]),
        when(ship, [draw(X + 192, Y - 75, number('hull-56'))]),
        when(ROBOT_READY, _robot(draw, number, view)),
        block('looks_cleargraphiceffects'),
        when(PHASE > 5, [_each_row([flame])]),
    ]
    # the objects pass has just drawn the rockets. sonic and the high tiles still cover their propellers
    propellers = [when(PHASE > 5, [upper, _each_row([propeller])])]
    front = [
        # missiles that outlast the ship keep their flames
        when(ship & (V.ddz_salvo > 0), [_each_row([_missile_flame(draw, front=True)])]),
        when(hit, [block('looks_seteffectto', {'VALUE': 60}, {'EFFECT': 'BRIGHTNESS'})]),
        when(ship, _ship(draw, number, view)),
        when(ROBOT_READY & (PHASE < 7) & detailed() & JET_LIT, [
            draw(X - abs(x), Y - y, number('hull-6')) for x, y in exhausts
        ]),
        block('looks_cleargraphiceffects'),
    ]
    bursts = [
        when(PHASE > 5, [lower]), _field_pieces(draw, BLAST, blast), _rack_pieces(draw, RACK_BLAST, blast),
        when((PHASE.eq(3) | PHASE.eq(7)) & detailed() & ~V.opt_flash, [
            draw(X + 64 + 80 * PHASE.eq(3) + 40 * sin(floor(AGE / 16) * 129),
                 Y - 68 + 32 * cos(floor(AGE / 16) * 153), L.ddz_bursts[floor(AGE / 3) % 6 + 1]),
        ]),
    ]
    return declarations, {
        'zone_mid_render': behind, 'ddz_propellers_render': propellers, 'ddz_weapons_render': front,
        'boss_bubble_front_render': bursts,
    }


def create_world(c, decoded):
    parts = _hull(c, decoded['act1']['collision'])
    parts['procedures'] = []
    _sky(c, parts)
    pieces = {f'ddz-{i}' for i in (37, *range(41, 51))}
    entries = [e for e in c['catalog']['objects']
               if e['kind'] in ('hull', 'master-emerald', 'boss-explosion') or e['name'] in pieces]
    _stamps(c, parts, 'weapons', entries, lambda draw, number: _weapons(draw, number, c['view']))
    return parts
