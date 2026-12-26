# zones/icecap/objects/badniks.py
# tick icecap's badniks, orbiting spikes and enemy effects

from pathlib import Path
import struct

from engine.core.acts import for_act
from engine.core.animate import arctan_declarations, arctan_procedure
from engine.core.blocks import L, V, call, floor, list_, math, procedure, repeat, scalar, when
from engine.core.tables import read_table
from engine.objects.rows import abs_, all_, any_, damage, get, hit_request, on_screen, put, touch
from engine.objects.runtime import effect_slot_start, free_slot_search
from engine.player import knuckles as knux
from engine.player.assist import CARRY
from engine.player.characters import CHAR, P2, characters_live
from zones.icecap.manifest import manifest
from zones.icecap.objects import penguinator
from zones.icecap.objects.terrain import on_primary_path

KINDS = ('penguinator', 'star-pointer')
SPIKE = 'star-spike'
CRUISE, ARMED = 2, 3
ATTACHED, THROWN, IMPACT, SPENT = range(4)
STATE_KINDS = {0: SPIKE, 1: SPIKE, penguinator.DUST_STATE: penguinator.SNOWDUST}
_SINE_BIN = Path(__file__).resolve().parents[3] / manifest['decoded'] / 'act1' / 'Levels' / 'Misc' / 'sine.bin'
# the note for the engine's enemy motion block, which holds this family's bare state numbers
STATE_NOTE = (
    'Penguinator: 2 walks, 3 dives, 4 falls, 5 slides, 6 gets up, 7 brakes, 8 and 9 wait. At most four stay active '
    'per act, and obj_parent counts animation frames.\n'
    'Star Pointer: 2 drifts, 3 throws its spikes.\n'
    'Spikes: 0 circle, 1 fly, 2 break up, 3 are spent. obj_range 0 means a shield already deflected the spike.'
)


def _read_sine():
    return struct.unpack('>320h', _SINE_BIN.read_bytes())


# both badniks start hidden in Obj_WaitOffscreen. width & top are their Touch_Sizes boxes ($1A & $0B)
def _init_row(row, placement, act, **_):
    if row['kind'] == 'penguinator':
        row.update(width=12, top=12, range=7, visible=0)
    if row['kind'] == 'star-pointer':
        row.update(width=8, top=8, visible=0,
                   range=read_table('zones/icecap/assets/tables/objects-badniks.json', 'STAR_POINTER_SPEEDS', tuple, 4)[(placement['subtype'] & 6) // 2])


def _child_rows(row, placement, act, *, rows):
    if row['kind'] == 'star-pointer':
        parent = len(rows)
        for phase in range(0, 256, 64):
            rows.append({**row, 'kind': SPIKE, 'parent': parent, 'subtype': phase, 'visible': 0,
                         'range': 1, 'enemy': 0, 'source': -1})


# a star pointer that goes home takes back its four spikes (the rows after it), even one still in flight
def _home_resets(c):
    spikes = [V.obj_i + n for n in range(1, 5)]
    return [
        when(c['rowIs'](*KINDS, SPIKE), [put('visible', 0)]),
        when(c['rowIs']('penguinator'), [put('range', 7), put('parent', 0)]) if c['live']('penguinator') else [],
        when(c['rowIs'](SPIKE), [put('range', 1)]) if c['live'](SPIKE) else [],
        when(c['rowIs']('star-pointer'), [
            [put('state', ATTACHED, spike), put('visible', 0, spike), put('frame', 0, spike),
             put('vx', 0, spike), put('vy', 0, spike), put('timer', 0, spike), put('range', 1, spike)]
            for spike in spikes
        ]) if c['live']('star-pointer') else [],
    ]


def _penguinator_act_rows(c, act):
    if not c['has'](act):
        return []
    first, last = c['spans'][act]['objects']
    return [n for n in range(first, last + 1) if c['rows'][n - 1]['kind'] == 'penguinator']


def _penguinator_span(c):
    # Sprite_CheckDeleteTouchSlotted keeps coarse x within $280 of coarse camera left - $80, widened for this view
    return ((320 + 2 * c['view']['halfWidth']) // 128 + 1) * 128


def _penguinator_left(c):
    return floor((V.camera_x - c['view']['halfWidth']) / 128 - 1) * 128


def _penguinator_walk(c, body):
    act1, act2 = _penguinator_act_rows(c, 1), _penguinator_act_rows(c, 2)
    select = for_act(
        c['acts'], 1,
        [V.obj_j.set(1), V.obj_ax.set(len(act1))],
        [V.obj_j.set(len(act1) + 1), V.obj_ax.set(len(act2))],
    )
    return [select, repeat(V.obj_ax, [*body, V.obj_j.change(1)])]


def _declarations(c):
    decls = []
    if c['live']('penguinator'):
        act1, act2 = _penguinator_act_rows(c, 1), _penguinator_act_rows(c, 2)
        decls.extend([
            *(scalar(name) for name in ('icz_penguinator_count', 'icz_penguinator_left', 'icz_penguinator_row')),
            list_('icz_penguinator_rows', [*act1, *act2]),
        ])
    if c['live'](SPIKE):
        sine = _read_sine()
        decls.extend([
            *(scalar(name) for name in ('icz_wall_width', 'icz_wall_depth', 'icz_wall_distance',
                                        'icz_spike_view_dx', 'icz_spike_view_dy', 'icz_spike_player_radius')),
            list_('icz_spike_shield_tick', [-1, -1]),
            list_('icz_spike_reflect_speed', [s / 32 for s in sine[:256]]),
            *arctan_declarations(),
        ])
    return decls


def _reset_shields(c):
    return [L.icz_spike_shield_tick.replace(player, -1) for player in (1, 2)] if c['live'](SPIKE) else []


def _respawn_tail(c):
    return [
        *([call('icz_penguinator_respawn')] if c['live']('penguinator') else []),
        *_reset_shields(c),
    ]


# Obj_WaitOffscreen: state 0 waits for the screen & state 1 is its restore tick
def _wait_procedure(c):
    return procedure('icz_badnik_wait', [
        V.obj_phase.set(get('state')),
        when(V.obj_phase.eq(0), [when(on_screen(c, 32, 32), [put('state', 1)])]),
    ], label='wait for the screen',
       comment='State 0 waits off screen. The tick that sees the screen only moves to state 1, and the next one sets the '
               'badnik up in state 2. obj_phase keeps the state this tick began in.')


def _penguinator_slots_procedure(c):
    row, left = V.icz_penguinator_row, V.icz_penguinator_left
    span = _penguinator_span(c)
    in_range = ~(get('x', row) < left) & (get('x', row) < left + span)
    holding = all_(get('active', row).eq(1), get('state', row) > 1, in_range)
    return procedure('icz_penguinator_slots', [
        V.icz_penguinator_count.set(0),
        left.set(_penguinator_left(c)),
        *_penguinator_walk(c, [
            row.set(L.icz_penguinator_rows[V.obj_j]),
            when(holding, [V.icz_penguinator_count.change(1)]),
        ]),
    ], label='count active penguinators',
       comment='ObjSlot_Penguinator allows four active Penguinators at once in the current act. Only initialized '
               'Penguinators still inside the horizontal load range hold a slot.')


def _penguinator_bounds_procedure(c):
    left = V.icz_penguinator_left
    span = _penguinator_span(c)
    return procedure('icz_penguinator_bounds', [
        left.set(_penguinator_left(c)),
        when((get('x') < left) | ~(get('x') < left + span), [call('s3k_object_home')]),
    ], label='unload a distant penguinator',
       comment='Sprite_CheckDeleteTouchSlotted unloads a Penguinator and frees its slot once it leaves the horizontal '
               'load range, so it can reload when the camera returns.')


def _penguinator_respawn_procedure(c):
    # restore surviving active penguinators and ones skipped at the 4-slot cap; keep defeated ones (state > 1, active 0) spent
    restore = (get('active').eq(1) & (get('state') > 0)) | (get('active').eq(0) & get('state').eq(1))
    return procedure('icz_penguinator_respawn', _penguinator_walk(c, [
        V.obj_i.set(L.icz_penguinator_rows[V.obj_j]),
        when(restore, [call('s3k_object_home')]),
    ]), label='reset penguinators on respawn',
       comment='Free Penguinator slots on checkpoint respawn and allow ones skipped by the four-slot cap to load again, '
               'while keeping defeated Penguinators gone.')


def _player_radius(c):
    radius = V.icz_spike_player_radius
    blocks = [radius.set(19)]
    if characters_live(c['view']):
        compact = V.s3k_char_state.eq(knux.GLIDE) | (V.s3k_char_state > knux.FALL)
        blocks.extend([
            when(V.s3k_char.eq(CHAR['tails']), [radius.set(15)]),
            when(V.s3k_char.eq(CHAR['knuckles']) & compact, [radius.set(10)]),
        ])
    return [*blocks, when(V.rolling | (V.spin_charge > 0), [radius.set(14)])]


def _spike_reflect_procedure():
    angle = V.s3k_arctan
    player_y = floor(0 - V.player_y + V.collision_radius - V.icz_spike_player_radius)
    spike_y = floor(0 - (V.player_y + V.obj_player_dy))
    return procedure('icz_spike_reflect', [
        V.s3k_arctan_x.set(floor(V.player_x) - floor(get('x'))),
        V.s3k_arctan_y.set(player_y - spike_y),
        call('s3k_arctan'),
        put('vx', 0 - L.icz_spike_reflect_speed[(angle + 64) % 256 + 1]),
        put('vy', L.icz_spike_reflect_speed[angle % 256 + 1]),
        put('range', 0),
    ], label='deflect the spike',
       comment='Bounce the spike away at 8 pixels per tick along the angle from the player and clear obj_range to 0 so '
               'it cannot hurt or deflect again before shattering.')


def _spike_contact_procedure(c):
    shield = V.obj_shield > 0
    player = V.s3k_p2_pass + 1 if characters_live(c['view']) else 1
    dx = floor(get('x')) - floor(V.player_x)
    dy = floor(0 - (V.player_y + V.obj_player_dy)) - floor(0 - V.player_y + V.collision_radius - V.icz_spike_player_radius)
    outer_box = all_(~L.icz_spike_shield_tick[player].eq(V.stage_ticks), ~(abs_(dx) > 32), ~(abs_(dy) > 32))
    body = ~(abs_(dx) > 16) & ~(abs_(dy) > V.icz_spike_player_radius + 5)
    return procedure('icz_spike_contact', [
        when(shield, [
            *_player_radius(c),
            when(outer_box, [
                L.icz_spike_shield_tick.replace(player, V.stage_ticks), call('icz_spike_reflect'),
            ], else_=[when(body, [call('icz_spike_reflect')])]),
        ], else_=[when(touch(8, 8), damage())]),
    ], label='touch a star pointer spike',
       comment='ShieldTouchResponse deflects one spike per player per tick in a 24 pixel box around the player. A '
               'shielded body touch also deflects; an unshielded player takes damage.')


def _procedures(c):
    return [
        *([_wait_procedure(c)] if any(c['live'](kind) for kind in KINDS) else []),
        *([_penguinator_slots_procedure(c), _penguinator_bounds_procedure(c), _penguinator_respawn_procedure(c)]
          if c['live']('penguinator') else []),
        *([_wall_procedure(), _bounds_procedure(c), _spent_procedure(),
           _spike_reflect_procedure(), _spike_contact_procedure(c), arctan_procedure()] if c['live'](SPIKE) else []),
    ]


def _wait_then_init(init):
    return [call('icz_badnik_wait'), when(V.obj_phase.eq(1), [put('state', 2), *init])]


# a badnik shows, hurts & can be homed on from the same tick
def _target_exclusions(c):
    bodies = [kind for kind in KINDS if c['live'](kind)]
    return [~(c['is'](*bodies) & (get('visible') < 1))] if bodies else []


def _drone(c):
    target_dx = V.obj_ax
    sidekick_dx = floor(get('x')) - floor(P2.player_x)
    sidekick_present = V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)
    # Find_SonicTails compares horizontal distance and keeps player 1 on ties
    choose_target = when(sidekick_present & (abs_(sidekick_dx) < abs_(target_dx)), [
        target_dx.set(sidekick_dx),
    ]) if characters_live(c['view']) else []
    return [
        # Set_VelocityXTrackSonic faces player 1 only. init ends by making the spikes, so the body first shows a tick later
        *_wait_then_init([
            target_dx.set(floor(get('x')) - floor(V.player_x)),
            put('flip', 2 * (target_dx < 0) - 1),
            put('vx', get('range') * get('flip')),
        ]),
        when(V.obj_phase > 1, [
            put('visible', 1), put('x', get('x') + get('vx')),
            when(get('state').eq(CRUISE), [
                target_dx.set(floor(get('x')) - floor(V.player_x)), choose_target,
                when((abs_(target_dx) < 128) & (target_dx < 0).eq(get('flip') > 0), [put('state', ARMED)]),
            ]),
            when((V.stage_ticks % 2).eq(0), [put('timer', (get('timer') + get('flip')) % 256)]),
        ]),
    ]


# a spike orbits while its star pointer shows, until that dies or throws it
def _orbiting():
    parent = get('parent')
    return get('active', parent).eq(1) & get('visible', parent).eq(1)


# MoveSprite_CircularSimple adds the sine to x & the cosine to y, so phase 0 is right below the parent
def _orbit():
    parent = get('parent')
    phase = V.obj_ax
    angle = phase * 360 / 256
    return [
        put('visible', _orbiting()),
        when(get('visible'), [
            phase.set((get('subtype') + get('timer', parent)) % 256),
            put('x', get('x', parent) + floor(math('sin', angle) * 256 + 0.5) / 16),
            put('y', get('y', parent) - floor(math('cos', angle) * 256 + 0.5) / 16),
            when(phase.eq(0) & get('state', parent).eq(ARMED) & (V.stage_ticks % 2).eq(0), [
                put('state', THROWN), put('vx', 2 * get('vx', parent)), put('vy', 0), put('flip', 1),
            ]),
            # sub_8BF80: a shield-deflected orbiting spike shatters on its next tick (loc_8BF64 -> loc_8BF74)
            when(get('range').eq(0), [put('state', IMPACT), put('timer', 10)]),
        ]),
    ]


# loc_8BF4C moves by velocity, checks the throw-side wall, then sub_8BF80 shatters a deflected spike (or retires it if
# the wall hit already swapped $34 to Go_Delete_Sprite)
def _thrown():
    return [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        call('icz_spike_wall'),
        when(get('range').eq(0), [
            when(get('state').eq(IMPACT), [put('state', SPENT)], else_=[put('state', IMPACT), put('timer', 10)]),
        ]),
    ]


# byte_8BFA8 shows the first break frame 4 ticks & the second 5
def _break_up():
    return [
        put('timer', get('timer') - 1), put('frame', 1 + (get('timer') < 6)),
        when(get('timer') < 1, [put('state', SPENT)]),
    ]


# the window then reloads both together w/ all four spikes
def _spent_procedure():
    parent = get('parent')
    return procedure('icz_spike_spent', [
        put('visible', 0), put('active', get('active', parent)),
        put('x', get('x', parent)), put('y', get('y', parent)),
    ], label='hide the spent spike',
       comment='A spent spike follows its Star Pointer unseen, so both leave and reload together. It stops for good once '
               'the Star Pointer is destroyed.')


def _spike():
    state = V.obj_phase
    return [
        state.set(get('state')),
        when(state.eq(ATTACHED), _orbit()),
        when(state.eq(THROWN), _thrown()),
        when(state.eq(IMPACT), _break_up()),
        when(state.eq(THROWN) | state.eq(IMPACT), [call('icz_spike_bounds')]),
        when(get('state').eq(SPENT), [call('icz_spike_spent')]),
    ]


def _dust(c):
    slot = V.obj_projectile_slot
    return [
        *free_slot_search(c['firstProjectile']),
        when(slot > 0, [
            V.obj_effect_type.set(penguinator.DUST_STATE), *effect_slot_start(),
            put('y', get('y') - 12, slot), put('flip', get('flip'), slot),
            put('timer', 13, slot), put('frame', 0, slot),
        ]),
    ]


def _row_each(c):
    if not c['live']('penguinator'):
        return []
    return [c['onKind']('penguinator', [when(get('state') > 0, [call('icz_penguinator_bounds')])])]


def _penguinator_motion(c):
    # SetUp_ObjAttributesSlotted admits up to four active Penguinators; a fifth is removed without clearing its respawn bit
    admit = [
        call('icz_penguinator_slots'),
        when(V.icz_penguinator_count < penguinator.SLOTS, [
            put('state', penguinator.WALK), put('visible', 1), *penguinator.reset(),
        ], else_=[put('active', 0)]),
    ]
    return [
        call('icz_badnik_wait'),
        when(V.obj_phase.eq(1), admit),
        *penguinator.motion(_dust(c)),
    ]


def _motion(c):
    return [
        c['onKind']('penguinator', _penguinator_motion(c)),
        c['onKind']('star-pointer', _drone(c)),
        c['onKind'](SPIKE, _spike()),
    ]


def _contact(c):
    if not any(c['live'](kind) for kind in KINDS):
        return []
    return [
        when(c['is'](*KINDS) & get('visible').eq(1) & (touch(get('width'), get('top')) | hit_request()), [
            when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
        ]),
        c['onKind'](SPIKE, [when(
            all_(get('visible').eq(1), get('range').eq(1), ~get('state').eq(ATTACHED) | _orbiting()),
            [call('icz_spike_contact')],
        )]),
    ]


# the solid width of the spike's row in the tile at x, from the tile's far side (HeightMapsRot mirrored for a leftward
# spike): 16 fills the row & a negative width hangs from the near side
def _read_wall_tile(x, leftward):
    width = V.icz_wall_width
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(get('y')), call('s3k_tile_point'),
        width.set(V.s3k_probe_rotated * (floor(V.s3k_probe_solidity / 2) % 2)),
        when(leftward, [width.set(0 - width)]),
    ]


# ObjHitWall_DoRoutine & ObjHitWall2_DoRoutine through FindWall, which reads this tile & the one behind it.
# s3k_sensor also finds a face behind an empty probe, so it can't stand in here
def _wall_procedure():
    width, depth, distance = V.icz_wall_width, V.icz_wall_depth, V.icz_wall_distance
    # loc_8BF06 fixes the wall routine and +-8 probe from the launch direction, which stays in the parent's flip
    leftward = get('flip', get('parent')) < 0
    ahead = V.s3k_sensor_x
    # solid from the near side past the probe
    covered = width.eq(16) | (width + depth < 0)
    return procedure('icz_spike_wall', [
        ahead.set(floor(get('x')) + 8 - 16 * leftward), depth.set(ahead % 16),
        when(leftward, [depth.set(15 - depth)]),
        distance.set(0),
        *on_primary_path([
            *_read_wall_tile(ahead, leftward),
            when(covered, [
                *_read_wall_tile(ahead - 16 + 32 * leftward, leftward),
                when(covered, [width.set(16)]), when(width < 0, [width.set(0)]),
                distance.set(-1 - depth - width),
            ], else_=[when(width > 0, [distance.set(15 - depth - width)])]),
        ]),
        when(distance < 0, [put('x', get('x') + distance), put('state', IMPACT), put('timer', 10)]),
    ], label='break the spike on a wall',
       comment='Width counts solid pixels from the tile\'s far side. 16 is full, and below 0 it counts from the near side. '
               'A distance below 0 is inside the wall. Sonic 3 adds it to x either way, so a left wall pulls the spike '
               'in. State 2 breaks it up.')


# Sprite_CheckDeleteTouchXY keeps a sprite while its coarse x is within $280 of the coarse camera & its y within $80 above
# & $180 below the camera top
def _bounds_procedure(c):
    view = c['view']
    dx, dy = V.icz_spike_view_dx, V.icz_spike_view_dy
    return procedure('icz_spike_bounds', [
        dx.set(floor(get('x') / 128) * 128 - floor((V.camera_x - view['halfWidth']) / 128 - 1) * 128),
        dy.set(get('y') - V.camera_y), dy.set(c['wdy'](dy)),
        when(any_(dx < 0, dx > 320 + 2 * view['halfWidth'],
                  dy > view['height'] / 2 + 128, dy < -(view['height'] / 2 + 160)), [put('state', SPENT)]),
    ], label='retire a distant spike',
       comment='Sonic 3 deletes a thrown spike in 128 pixel steps past the screen edges. These limits are measured from '
               'this wider view. State 3 is a spent spike.')


def _projectile_tail(c):
    age = 12 - get('timer')
    return when(get('state').eq(penguinator.DUST_STATE), [
        put('frame', 5 - abs_(age - 6) + age.eq(0)),
    ])


family = {
    'kinds': {173: 'penguinator', 174: 'star-pointer'},
    'enemies': list(KINDS),
    'travel': {'penguinator': 106, 'star-pointer': 160},
    'initRow': _init_row,
    'childRows': _child_rows,
    'homeResets': _home_resets,
    'resetTail': _reset_shields,
    'respawnTail': _respawn_tail,
    'rowEach': _row_each,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterEffects': _procedures,
    'targetExclusions': _target_exclusions,
    'enemyMotion': _motion,
    'enemyContact': _contact,
    'projectileTail': _projectile_tail,
}
