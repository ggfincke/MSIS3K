# zones/icecap/objects/badniks.py
# tick icecap's badniks, orbiting spikes and enemy effects

from engine.core.tables import read_table
from engine.player.assist import CARRY
from engine.core.blocks import V, call, floor, math, procedure, scalar, when
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, any_, damage, get, hit_request, on_screen, put, touch
from engine.objects.runtime import effect_slot_start, free_slot_search
from zones.icecap.objects import penguinator
from zones.icecap.objects.terrain import on_primary_path

KINDS = ('penguinator', 'star-pointer')
SPIKE = 'star-spike'
CRUISE, ARMED = 2, 3
ATTACHED, THROWN, IMPACT, SPENT = range(4)
STATE_KINDS = {0: SPIKE, 1: SPIKE, penguinator.DUST_STATE: penguinator.SNOWDUST}
# the note for the engine's enemy motion block, which holds this family's bare state numbers
STATE_NOTE = (
    'Penguinator: 2 walks, 3 dives, 4 falls, 5 slides, 6 gets up, 7 brakes, 8 and 9 wait. Its obj_parent counts '
    'animation frames.\nStar Pointer: 2 drifts, 3 throws its spikes.\nSpikes: 0 circle, 1 fly, 2 break up, 3 are spent.'
)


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
                         'enemy': 0, 'source': -1})


# a star pointer that goes home takes back its four spikes (the rows after it), even one still in flight
def _home_resets(c):
    spikes = [V.obj_i + n for n in range(1, 5)]
    return [
        when(c['rowIs'](*KINDS, SPIKE), [put('visible', 0)]),
        when(c['rowIs']('star-pointer'), [
            [put('state', ATTACHED, spike), put('visible', 0, spike), put('frame', 0, spike)] for spike in spikes
        ]) if c['live']('star-pointer') else [],
    ]


def _declarations(c):
    return [scalar(name) for name in ('icz_wall_width', 'icz_wall_depth', 'icz_wall_distance',
                                      'icz_spike_view_dx', 'icz_spike_view_dy')] if c['live'](SPIKE) else []


# Obj_WaitOffscreen: state 0 waits for the screen & state 1 is its restore tick
def _wait_procedure(c):
    return procedure('icz_badnik_wait', [
        V.obj_phase.set(get('state')),
        when(V.obj_phase.eq(0), [when(on_screen(c, 32, 32), [put('state', 1)])]),
    ], label='wait for the screen',
       comment='State 0 waits off screen. The tick that sees the screen only moves to state 1, and the next one sets the '
               'badnik up in state 2. obj_phase keeps the state this tick began in.')


def _procedures(c):
    return [
        *([_wait_procedure(c)] if any(c['live'](kind) for kind in KINDS) else []),
        *([_wall_procedure(), _bounds_procedure(c), _spent_procedure()] if c['live'](SPIKE) else []),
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
                put('state', THROWN), put('vx', 2 * get('vx', parent)), put('flip', 1),
            ]),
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
        when(state.eq(THROWN), [put('x', get('x') + get('vx')), call('icz_spike_wall')]),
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


def _motion(c):
    return [
        c['onKind']('penguinator', [*_wait_then_init([put('visible', 1), *penguinator.reset()]),
                                   *penguinator.motion(_dust(c))]),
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
            get('visible').eq(1) & (~get('state').eq(ATTACHED) | _orbiting()) & touch(8, 8), damage(),
        )]),
    ]


# the solid width of the spike's row in the tile at x, from the tile's far side (HeightMapsRot mirrored for a leftward
# spike): 16 fills the row & a negative width hangs from the near side
def _read_wall_tile(x):
    width = V.icz_wall_width
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(get('y')), call('s3k_tile_point'),
        width.set(V.s3k_probe_rotated * (floor(V.s3k_probe_solidity / 2) % 2)),
        when(get('vx') < 0, [width.set(0 - width)]),
    ]


# ObjHitWall_DoRoutine & ObjHitWall2_DoRoutine through FindWall, which reads this tile & the one behind it.
# s3k_sensor also finds a face behind an empty probe, so it can't stand in here
def _wall_procedure():
    width, depth, distance = V.icz_wall_width, V.icz_wall_depth, V.icz_wall_distance
    leftward = get('vx') < 0
    ahead = V.s3k_sensor_x
    # solid from the near side past the probe
    covered = width.eq(16) | (width + depth < 0)
    return procedure('icz_spike_wall', [
        ahead.set(floor(get('x')) + 8 - 16 * leftward), depth.set(ahead % 16),
        when(leftward, [depth.set(15 - depth)]),
        distance.set(0),
        *on_primary_path([
            *_read_wall_tile(ahead),
            when(covered, [
                *_read_wall_tile(ahead - 16 + 32 * leftward),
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
    'declarationsAfterSprings': _declarations,
    'proceduresAfterEffects': _procedures,
    'targetExclusions': _target_exclusions,
    'enemyMotion': _motion,
    'enemyContact': _contact,
    'projectileTail': _projectile_tail,
}
