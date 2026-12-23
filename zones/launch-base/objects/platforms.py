# zones/launch-base/objects/platforms.py
# launch base deck motion, bridge leaves, trigger response and pillar motion

from engine.core.tables import read_table
from typing import NamedTuple

from engine.player.assist import CARRY, CPU
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, when
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.kinds import oscillator
from engine.objects.rows import abs_, all_, get, near, on_screen, put
from engine.objects.runtime import carried_by_tails

DECK = 'moving-platform'
TRIGGER = 'exploding-trigger'
BRIDGE = 'trigger-bridge'
LEAF = 'trigger-bridge-leaf'
CRUSHER = 'smashing-pillar'
GIRDER = 'knux-pillar'
KINDS = {17: DECK, 19: TRIGGER, 20: BRIDGE, 32: CRUSHER, 200: GIRDER}
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_mecha_land': 'mecha-land', 'sfx_break': 'break'}
SWITCH_BYTES = 'lbz_level_switches'
# death egg scenery owns this stage scalar: Events_bg+$14 in native positive-down pixels
SCENERY_DY = 'lbz_water_dy'
# a spike hit inside physics_substep can scatter P1's rings; the pool and its cursors belong to the stage
PHYSICS_SHARED = ['obj_ring_count', 'obj_ring_ticks', 'obj_ring_row', 'obj_ring_spawned', 'obj_ring_accum']
WAIT_LOAD, WAIT_EXIT = -1, -2
OSC = {64: oscillator(2, 0x20), 128: oscillator(4, 0x40)}
# GetSineCosine at angles 0, 4, ..., $40 followed by asr.w #6
SAG = read_table('zones/launch-base/assets/tables/objects-platforms.json', 'SAG', tuple, 17)


class Leaf(NamedTuple):
    x: int
    y_down: int
    width: int
    height: int
    idle_frame: int
    entering_frame: int


# byte_25F2A, in subtype-high-nibble order; state 0 waits for set, state 6 for clear
LEAVES = tuple(Leaf(*spec) for spec in read_table('zones/launch-base/assets/tables/objects-platforms.json', 'LEAVES', tuple, 8))


def init_row(row, placement, act, **_):
    kind = row['kind']
    if kind == DECK:
        # status.x selects the phase, while render_flags is overwritten to face the artwork forward
        subtype = placement['subtype']
        row.update(width=32, top=9, frame=int(subtype == 0x92), flip=1, flip_y=1,
                   state=int(placement['flipX']), range=(subtype & 127) * 16 if subtype & 128 else 0)
    elif kind == BRIDGE:
        row.update(visible=0, flip=1, flip_y=1)
    elif kind == CRUSHER:
        row.update(width=16, top=16, range=placement['subtype'] * 8, flip=1, flip_y=1)
    elif kind == GIRDER:
        # save the draw queue and tile priority bits before clearing both render flips
        row.update(frame=1, width=16, top=128, range=int(placement['flipX']) + 2 * int(placement['flipY']),
                   flip=1, flip_y=1)


def child_rows(row, placement, act, *, rows, **_):
    if row['kind'] != BRIDGE:
        return
    parent = len(rows)
    for side in (0, 1):
        spec = LEAVES[(placement['subtype'] >> 4) ^ (side * 4)]
        x, y = row['x'] + spec.x, row['y'] - spec.y_down
        rows.append({**row, 'kind': LEAF, 'source': -1, 'x': x, 'y': y, 'origin_x': x, 'origin_y': y,
                     'width': spec.width, 'top': spec.height, 'parent': parent, 'range': spec.idle_frame,
                     'frame': spec.idle_frame, 'active': 1 - side, 'visible': 1})


def declarations():
    return [list_(SWITCH_BYTES, [0] * 16), list_('lbz_deck_sag', list(SAG)),
            *(list_(f'lbz_deck_wave_{span}', wave) for span, wave in OSC.items())]


def _wave(span):
    return L[f'lbz_deck_wave_{span}'][V.stage_ticks % len(OSC[span]) + 1]


def _partner_playing():
    return V.s3k_sidekick.eq(CPU) | V.s3k_sidekick.eq(CARRY)


def _riding(c):
    standing = V.obj_standing.eq(V.obj_i)
    if characters_live(c['view']):
        standing = standing | (_partner_playing() & P2.obj_standing.eq(V.obj_i))
    return standing


def _release(player, row, fall_speed=None):
    blocks = [player.obj_standing.set(0), player.grounded.set(0)]
    if fall_speed is not None:
        blocks.append(player.vy.set(fall_speed))
    return when(player.obj_standing.eq(row), blocks)


def release_riders(c, row, fall_speed=None):
    release = [_release(V, row, fall_speed)]
    if characters_live(c['view']):
        release.append(_release(P2, row, fall_speed))
    return release


def _above_span(player, row):
    # SolidObjectTop_1P checks the half-open x span before applying the old-to-new x displacement
    delta = player.player_x - get('x', row)
    width = get('width', row)
    return ~(delta < 0 - width) & (delta < width)


# SolidObjectTop turns away only a negative object_control (loc_1E45A), so a player tails carries ($3) still lands
def free_to_land(c):
    free = ~V.obj_controlled
    return free | carried_by_tails() if characters_live(c['view']) else free


def deck_landing(player, row):
    # loc_1E42E / loc_1E45A, in y-up coordinates; caller gates on render, player control and death
    foot = player.player_y - player.collision_radius
    surface = get('y', row) + get('top', row)
    return all_(~(player.vy > 0), ~(foot > surface + 4), ~(foot < surface - 12))


def deck_out_of_range(native_home_x, native_camera_left, long_window):
    # loc_24F1C compares unsigned aligned words; the delayed fall shares the long horizontal window
    anchor = floor((native_home_x + long_window * 0x100) / 128) * 128
    back = floor((native_camera_left - 0x80) / 128) * 128
    return (anchor - back) % 65536 > 0x280 + long_window * 0x100


def crusher_bottom_contact(c):
    # sub_24280 backs out the player's post-solid vertical speed before HurtCharacter; caller owns the bottom result
    eligible = all_(V.obj_invincibility_ticks.eq(0), V.invulnerable_ticks.eq(0), ~V.hurt_active, V.s3k_dead.eq(0))
    return when(c['rowIs'](CRUSHER, index=V.obj_platform_row) & eligible, [
        V.player_y.change(0 - V.vy), V.damage_source_x.set(get('x', V.obj_platform_row)), call('physics_damage'),
    ])


def _sag(c):
    depth = get('timer')
    return [
        when(_riding(c), [when(depth < 16, [put('timer', depth + 1)])],
             else_=[when(depth > 0, [put('timer', depth - 1)])]),
        put('y', get('origin_y') - L.lbz_deck_sag[depth + 1]),
    ]


def _oscillate():
    mode, mirror = get('subtype'), get('home_state').eq(1)
    offset, span = V.obj_ax, V.obj_ay
    diagonal = [
        offset.set(_wave(128)), when(mode.eq(6), [offset.set(128 - offset)]),
        when(mirror, [offset.set(128 - offset)]), put('x', get('origin_x') + offset),
        offset.set(floor(_wave(128) / 2)), when(mirror, [offset.set(64 - offset)]),
        put('y', get('origin_y') + offset),
    ]
    axis = [
        offset.set(_wave(64)), span.set(64),
        when(mode.eq(2) | mode.eq(4), [offset.set(_wave(128)), span.set(128)]),
        when(mirror, [offset.set(span - offset)]),
        when(mode < 3, [put('x', get('origin_x') + offset)], else_=[put('y', get('origin_y') + offset)]),
    ]
    return when(mode < 5, axis, else_=diagonal)


def _lift(c):
    travel, limit = get('timer'), get('range')
    return [
        when(_riding(c), [put('timer', travel + 2), when(travel > limit, [put('timer', limit)])],
             else_=[put('timer', travel - 4), when(travel < 0, [put('timer', 0)])]),
        put('x', get('origin_x') - travel), put('y', get('origin_y') + floor(travel / 2)),
    ]


def _long_traverse():
    # Platform_Horizontal256 uses the high byte of a private 8.8 accumulator, with a $7f flip pivot
    velocity, accumulator = get('vx'), get('timer')
    return [
        put('vx', velocity + 4 - 8 * get('vy')), put('timer', (accumulator + velocity) % 65536),
        V.obj_ax.set(floor(accumulator / 256)), put('vy', ~(V.obj_ax < 127)),
        when(get('home_state').eq(1), [V.obj_ax.set(127 - V.obj_ax)]),
        put('x', get('origin_x') + V.obj_ax),
    ]


def _falling(c, camera_max_y):
    # timer counts the attached fall ticks; vx holds native displacement in 1/256 px, vy is native 8.8 speed
    timer, speed, distance = get('timer'), get('vy'), get('vx')
    advance = [
        put('vx', distance + speed), put('y', get('origin_y') - floor(distance / 256)), put('vy', speed + 0x38),
        when(0 - get('y') > camera_max_y + 0x120, [
            *release_riders(c, V.obj_i), call('s3k_object_home'), put('state', WAIT_EXIT),
        ]),
    ]
    return when(get('state') < 2, [
        when(timer.eq(0), [when(_riding(c), [put('timer', 30)])], else_=[
            put('timer', timer - 1), when(timer.eq(0), [put('state', 2), put('timer', 32)]),
        ]),
    ], else_=[
        when(get('state').eq(2), [
            put('timer', timer - 1), when(timer.eq(0), [
                put('contact_tick', V.obj_standing.eq(V.obj_i) + 2 * P2.obj_standing.eq(V.obj_i)
                    if characters_live(c['view']) else V.obj_standing.eq(V.obj_i)),
                *release_riders(c, V.obj_i, 0 - speed / 256), put('state', 3),
            ]),
        ]), *advance,
    ])


def deck_motion(c, camera_max_y):
    mode = get('subtype')
    return [
        when(get('state').eq(3), [*release_riders(c, V.obj_i), put('is_platform', 0)],
             else_=[put('is_platform', get('contact_face'))]),
        when(mode.eq(0), _sag(c)), when((mode > 0) & (mode < 7), [_oscillate()]),
        when(mode.eq(0x92), _lift(c)), when(mode.eq(12), _long_traverse()),
        when(mode.eq(13), [_falling(c, camera_max_y)]),
        put('contact_face', ~(get('state') < 0) & on_screen(c, 32, 8)),
    ]


def crusher_motion(c):
    # loc_2927C stores only the high word on clamp and rise, preserving the fraction for the next fall
    distance, speed, limit = get('timer'), get('vy'), get('range')
    return [
        when(get('state').eq(0), [
            put('timer', distance + speed), put('vy', speed + 128),
            when(~(floor(distance / 256) < limit), [
                put('timer', limit * 256 + distance % 256), put('vy', 0), put('state', 1),
                when(on_screen(c, 16, 16), [broadcast('sfx_mecha_land')]),
            ]),
        ], else_=[when(distance < 256, [put('state', 0)], else_=[put('timer', distance - 256)])]),
        put('y', get('origin_y') - floor(distance / 256)),
    ]


def girder_motion(c, native_event_dy):
    # the ordinary draw window extends 70 px vertically; this mapping reaches 128 px from its pivot
    return [
        put('y', get('y') - native_event_dy),
        when(on_screen(c, 80, 128) & ~on_screen(c, 80, 70), [L.obj_slots.append(V.obj_i)]),
    ]


def girder_layer(c):
    # all eight placements pair low tiles with the ordinary queue or high tiles with sprite priority zero
    return 2 * (c['rowIs'](GIRDER, index=V.obj_row) & get('range', V.obj_row).eq(3))


def bridge_motion(c, switch_byte):
    # both leaves stay at their own fixed centres; only visibility, collision and frames change
    side, timer = get('state'), get('timer')
    incoming, outgoing = V.obj_i + 1 + side, V.obj_i + 2 - side
    advance = [
        put('timer', timer - 1),
        put('frame', get('range', incoming) + timer, incoming),
        when(timer.eq(0), [
            *release_riders(c, outgoing), put('active', 0, outgoing),
        ], else_=[put('frame', get('range', outgoing) + (8 - timer), outgoing)]),
    ]
    return when(timer > 0, advance, else_=[
        when((side.eq(0) & ~switch_byte.eq(0)) | (side.eq(1) & switch_byte.eq(0)), [
            put('state', 1 - side), put('timer', 8), put('active', 1, incoming), *advance,
        ]),
    ])


def home_resets(c):
    # a waiting row must keep ticking in the engine window to see native readmission
    return [
        when(c['rowIs'](*KINDS.values()), [
            put('state', WAIT_LOAD), put('visible', 0), put('is_platform', 0),
        ]),
        when(c['rowIs'](LEAF), [put('active', 0)]),
    ]


def reload_bridge():
    # the respawn entry keeps the placement subtype; the full-byte probe cannot carry into bit 4 for placed channels
    base, other = V.obj_i + 1, V.obj_i + 2
    return [
        put('state', 0), put('timer', 0),
        put('frame', get('range', base), base), put('active', 1, base),
        put('frame', get('range', other), other), put('active', 0, other),
    ]


def trigger_touch(c, player_bit, native_y_radius):
    # the engine has no insta-shield move; use Touch_NoInstaShield with the character centre above the foot
    dx = abs_(V.obj_player_dx)
    dy = abs_(V.obj_player_dy - (native_y_radius - V.collision_radius))
    normal = ~(dx > 24) & ~(dy > native_y_radius + 13)
    return c['onKind'](TRIGGER, [
        when(get('state').eq(0) & normal, [
            when((floor(get('timer') / player_bit) % 2).eq(0), [put('timer', get('timer') + player_bit)]),
        ]),
    ])


def trigger_motion(c, switches, roll_anim):
    # loc_25CF0 reads P1 before P2; a successful hit clears both pending contacts
    index = get('subtype') % 16 + 1
    switch = switches[index]

    def react(player, pending):
        return when(pending & roll_anim(player), [
            player.vx.set(0 - player.vx), player.vy.set(0 - player.vy),
            switches.replace(index, switch + 1 - 2 * (switch % 2)), put('timer', 0), put('state', 1),
        ])

    pending = get('timer')
    return [when(get('state').eq(1), [
        V.obj_effect_type.set(4), call('s3k_spawn_effect'), broadcast('sfx_break'), put('active', 0),
        put('visible', 0),
    ], else_=[
        react(V, (pending % 2).eq(1)),
        react(P2, _partner_playing() & (floor(pending / 2) % 2).eq(1)) if characters_live(c['view']) else [], put('timer', 0),
    ])]


def motion_procedures(c, *, camera_max_y, native_event_dy, switches, roll_anim):
    switch = switches[get('subtype') % 16 + 1]
    moves = [
        procedure('lbz_move_deck', deck_motion(c, camera_max_y), label='move platform',
                  comment='A falling deck waits 30 ticks, then carries its riders for 32 falling ticks.'),
        procedure('lbz_switch_bridge', [bridge_motion(c, switch)], label='switch bridge',
                  comment='Both leaves keep their full collision box while one retracts and the other extends.'),
        procedure('lbz_hit_trigger', trigger_motion(c, switches, roll_anim), label='check trigger hit'),
    ]
    if c['live'](CRUSHER):
        moves.append(procedure('lbz_move_crusher', crusher_motion(c), label='move spiked pillar'))
    if c['live'](GIRDER):
        moves.append(procedure('lbz_move_girder', girder_motion(c, native_event_dy), label='move Death Egg girder'))
    return moves


def machinery_motion(c, kinds=None):
    return [c['onKind'](kind, [when(~(get('state') < 0), [call(block)])]) for kind, block in (
        (DECK, 'lbz_move_deck'), (BRIDGE, 'lbz_switch_bridge'), (TRIGGER, 'lbz_hit_trigger'),
        (CRUSHER, 'lbz_move_crusher'), (GIRDER, 'lbz_move_girder'),
    )]


def _stream(c):
    # all 87 owned placements use the ordinary (height checked) loader
    state, row = get('state'), V.obj_i
    left = V.camera_native_x - 0xA0
    x_band = floor(left / 128) * 128
    y_band = floor((0 - V.camera_native_y - 0x70) / 128) * 128
    x, y = get('home_x'), 0 - get('home_y')
    admitted = all_(~(x < x_band - 128), x < x_band + 0x280, ~(y < y_band - 128), ~(y > y_band + 512))
    long_window = c['is'](DECK) & (get('subtype').eq(12) | get('subtype').eq(13))
    retire = [
        *release_riders(c, row),
        when(c['is'](BRIDGE), [
            *release_riders(c, row + 1), *release_riders(c, row + 2),
            put('active', 0, row + 1), put('active', 0, row + 2),
        ]),
        call('s3k_object_home'),
    ]
    return when(state < 0, [
        when(state.eq(WAIT_EXIT), [when(~admitted, [put('state', WAIT_LOAD)])], else_=[
            when(admitted, [
                put('state', get('home_state')), put('visible', 1 - c['is'](BRIDGE)),
                put('is_platform', c['is'](CRUSHER)), when(c['is'](BRIDGE), reload_bridge()),
            ]),
        ]),
    ], else_=[when(deck_out_of_range(x, left, long_window), retire)])


def _before_carry(c):
    def edge(player):
        row = player.obj_standing
        return when((row > 0) & c['rowIs'](DECK, index=row), [
            when(~player.grounded | ~_above_span(player, row), [_release(player, row)]),
        ])

    return [edge(V), edge(P2) if characters_live(c['view']) else []]


def platform_top_contact(c, ordinary, land):
    # the shared landing restores ground state and uses the engine's foot radius for every character
    row = V.obj_platform_row
    released = get('contact_tick', row)
    if characters_live(c['view']):
        released = floor(released / (1 + V.s3k_p2_pass))
    rider = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    eligible = all_(get('is_platform', row).eq(1), V.s3k_dead.eq(0), free_to_land(c), _above_span(V, row),
                    ~get('state', row).eq(3) | (released % 2).eq(0), rider | deck_landing(V, row))
    return when(c['rowIs'](DECK, index=row), [
        when(eligible, [
            when(rider, [land], else_=[land, V.player_y.change(1)]),
        ], else_=[_release(V, row)]),
    ], else_=[ordinary])


def _reset_channels(c):
    return [L[SWITCH_BYTES].clear(), repeat(16, [L[SWITCH_BYTES].append(0)]),
            P2.obj_standing.set(0) if characters_live(c['view']) else []]


def _respawn(c):
    return [*_reset_channels(c), V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
        when(c['rowIs'](*KINDS.values(), LEAF), [call('s3k_object_home')]), V.obj_i.change(1),
    ])]


def _contacts(c, player_bit):
    normal_radius = 19
    if characters_live(c['view']):
        normal_radius -= 4 * V.s3k_char.eq(CHAR['tails'])
    radius = normal_radius - (normal_radius - 14) * V.rolling
    return trigger_touch(c, player_bit, radius)


def _ball(player):
    return all_(player.rolling, player.spin_charge.eq(0), ~player.hurt_active)


def _procedures(c):
    blocks = motion_procedures(c, camera_max_y=0 - V.s3k_cam_min_y - 0x70,
                               native_event_dy=V[SCENERY_DY], switches=L[SWITCH_BYTES], roll_anim=_ball)
    return [*blocks, procedure('lbz_stream_platform', [_stream(c)], label='load or retire platform',
                               comment='A sunken deck waits for its layout position to leave and re-enter the load area.')]


def _row_each(c):
    # the engine captures rider deltas in its near motion pass; distant loaded machinery still ticks once
    return when(c['is'](*KINDS.values()), [
        call('lbz_stream_platform'), when(~near(800, 560), machinery_motion(c)),
    ])


family = {
    'kinds': KINDS, 'invisible': [BRIDGE], 'solidKinds': [LEAF, CRUSHER], 'platformKinds': [DECK],
    'motionKinds': list(KINDS.values()), 'travel': {DECK: 288, BRIDGE: 72},
    'initRow': init_row, 'childRows': child_rows, 'homeResets': home_resets,
    'resetTail': _reset_channels, 'respawnHead': _respawn, 'afterWindow': _before_carry, 'rowEach': _row_each,
    'machineryMotion': machinery_motion, 'proceduresAfterContacts': _procedures,
    'machineryContact': lambda c: _contacts(c, 1), 'machineryContactP2': lambda c: _contacts(c, 2),
    'declarationsAfterSprings': lambda c: declarations(),
}
