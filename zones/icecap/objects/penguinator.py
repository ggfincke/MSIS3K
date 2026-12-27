# zones/icecap/objects/penguinator.py
# follow penguinator's native walk, dive, slide and recovery routines

from engine.core.tables import read_table
from engine.core.blocks import V, broadcast, call, floor, when
from engine.objects.rows import abs_, get, put
from zones.icecap.objects.terrain import object_sensor

# states 0 & 1 are the badniks' off-screen wait
WALK, DIVE, FALL, SLIDE, RISE, BRAKE, WAIT, TURN_WAIT = range(2, 10)
# ObjSlot_Penguinator reserves four DPLC art slots shared across active Penguinators in an act
SLOTS = 4
SNOWDUST = 'icz-penguinator-snowdust'
DUST_STATE = 64

# the animations at byte_8BE0A, byte_8BE11 & byte_8BE16
WALK_FRAMES = read_table('zones/icecap/assets/tables/objects-penguinator.json', 'WALK_FRAMES', tuple, 4)
DIVE_FRAMES = read_table('zones/icecap/assets/tables/objects-penguinator.json', 'DIVE_FRAMES', tuple, 3)
RISE_FRAMES = read_table('zones/icecap/assets/tables/objects-penguinator.json', 'RISE_FRAMES', tuple, 7)


def _turn(reverse=True):
    return [put('flip', 0 - get('flip')), put('vx', 0 - get('vx')) if reverse else []]


# obj_ax is the floor's distance & obj_ay its angle in the source's units, which run opposite to the sensor's
def _floor(x, radius):
    return [
        V.s3k_sensor_x.set(floor(x)), V.s3k_sensor_y.set(0 - floor(0 - get('y')) - radius),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(12), object_sensor(),
        V.obj_ax.set(V.s3k_sensor_distance - 1),
        V.obj_ay.set(floor((0 - V.s3k_sensor_angle) * 256 / 360 + 0.5) % 256),
    ]


def _step():
    return put('x', get('x') + get('vx'))


def _snap():
    return put('y', get('y') - V.obj_ax)


# Animate_Raw steps to the next frame before it reads one, so the dive's first listed frame never shows
def _dive_start():
    return [put('state', DIVE), put('vx', 2 * get('flip')), put('timer', 2), put('parent', 1)]


def _show_frame(frames):
    return [when(get('parent').eq(index), [put('frame', frame)]) for index, frame in enumerate(frames)]


def _walk():
    # parent holds the raw animation frame index
    delay, index = get('range'), get('parent')
    animation_advanced = V.obj_ray_step
    return [
        animation_advanced.set(get('timer') < 1),
        when(animation_advanced, [
            put('parent', (index + 1) % len(WALK_FRAMES)),
            when(index.eq(0), [put('range', delay - 1)]),
            *_show_frame(WALK_FRAMES), put('timer', delay + 1),
        ]),
        put('timer', get('timer') - 1),
        when(animation_advanced & (delay < 3), [*_floor(get('x'), 15),
            when(V.obj_ay.eq(0) | (floor(V.obj_ay / 64) % 2).eq(get('flip') < 0), _dive_start(),
                 else_=[put('state', TURN_WAIT), put('timer', 64), _turn()]),
        ], else_=[
            put('vx', get('vx') + get('flip') / 128), _step(), *_floor(get('x') + get('vx'), 15),
            when((V.obj_ax < -1) | (V.obj_ax > 11), _turn(), else_=[_snap()]),
        ]),
    ]


def _fall_start():
    return [put('state', FALL), put('vy', 0)]


def _fall():
    steep = (V.obj_ay > 7) & (V.obj_ay < 249)
    downhill = (floor(V.obj_ay / 64) % 2).eq(get('vx') < 0)
    return [
        _step(), put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
        *_floor(get('x'), 11),
        when((get('vy') < 0) & (V.obj_ax < 1), [
            _snap(), when(steep & ~downhill, _turn()), put('state', SLIDE), put('timer', 32), put('vy', 0),
        ]),
    ]


def _slide_frame():
    angle = floor(V.obj_ay / 8) % 16
    slope = 7.5 - abs_(angle - 7.5)
    return put('frame', 4 + (slope > 0) + (slope > 1) + (slope > 3) + (slope > 5))


# the rise starts one past the slope's own frame, as Animate_Raw steps first
def _slide(dust):
    return [
        *_floor(get('x') + get('vx'), 11),
        when(V.obj_ax < -2, _turn(), else_=[
            when(V.obj_ax > 11, _fall_start(), else_=[
                _snap(), _slide_frame(),
                when((get('timer') % 4).eq(0), [
                    broadcast('sfx_slide_skid_quiet'), dust,
                ]),
                _step(), put('timer', get('timer') - 1),
                when(get('timer') < 0, [put('state', RISE), put('timer', 0), put('parent', 9 - get('frame'))]),
            ]),
        ]),
    ]


def _animate(frames, finish):
    return [
        when(get('timer') < 1, [
            *_show_frame(frames),
            put('parent', get('parent') + 1), put('timer', 4),
        ]),
        put('timer', get('timer') - 1), when(get('parent') > len(frames), finish),
    ]


def _rise():
    return [
        *_floor(get('x') + get('vx'), 11),
        when(V.obj_ax < -2, _turn(), else_=[
            when(V.obj_ax > 11, _fall_start(), else_=[
                _snap(), _step(),
                _animate(RISE_FRAMES, [put('state', BRAKE), put('frame', 0), put('y', get('y') + 4)]),
            ]),
        ]),
    ]


def _brake():
    return [
        put('vx', get('vx') - get('flip') / 4), *_floor(get('x') + get('vx'), 15),
        when(get('vx').eq(0) | (V.obj_ax < -2) | (V.obj_ax > 11), [
            put('state', WAIT), put('timer', get('subtype')), _turn(reverse=False),
        ], else_=[_snap(), _step()]),
    ]


def reset():
    return [put('range', 7), put('parent', 0)]


# obj_phase is the state the tick began in, which the off-screen wait before this sets
def motion(dust):
    phase = V.obj_phase
    return [
        when(phase.eq(WALK), _walk()),
        when(phase.eq(DIVE), [_step(), _animate(DIVE_FRAMES, _fall_start())]),
        when(phase.eq(FALL), _fall()),
        when(phase.eq(SLIDE), _slide(dust)),
        when(phase.eq(RISE), _rise()),
        when(phase.eq(BRAKE), _brake()),
        when((phase.eq(WAIT) | phase.eq(TURN_WAIT)), [
            put('timer', get('timer') - 1),
            when(get('timer') < 0, [
                when(phase.eq(TURN_WAIT), _dive_start(), else_=[
                    put('state', WALK), put('vy', 0), put('timer', 0), reset(),
                ]),
            ]),
        ]),
    ]
