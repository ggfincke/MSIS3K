# zones/angel-island/events/opening_timeline.py
# the opening flight's scripted timeline (Obj_AIZPlaneIntro, its plane, parts & waves), simulated from the source at build time

from engine.core.tables import read_frames, read_table
from typing import TypedDict

from engine.core.animate import signed_swing


# a word's signed value, and a 16.16 position's integer part (the x_pos/y_pos word)
def _signed_word(n):
    return ((n & 0xffff) ^ 0x8000) - 0x8000


def _word(p):
    return (p // 65536) & 0xffff


# a 16.16 position w/ its integer word replaced, its fraction kept
def _with_word(p, w):
    return (w & 0xffff) * 65536 + (p & 0xffff)


# a byte's signed value (anim_frame_timer)
def _signed_byte(n):
    return ((n & 255) ^ 128) - 128


# the player x triggers of routines $16-$1A, the last one loc_67712's knockout
TRIGGERS = read_table('zones/angel-island/assets/tables/events-opening_timeline.json', 'TRIGGERS', dict, 3)
# Sonic_Load_PLC's frames for the flight's own art (intake_objects.py intro_sonic): Map_Sonic $BA standing, the ball's
# four advance phases & Map_SuperSonic $21/$22 per sub_679B8 palette row (pale, mid, deep)
INTRO_FRAME = {'stand': 0, 'ball': 1, 'super': 5}
# byte_67A84 (loc_67A20's ball flicker: delay, count, frames), byte_67A8F & byte_67A97 (the plane's parts) & byte_67A9B
# (a wave's frame, delay pairs, $F4 the end)
BALL = read_table('zones/angel-island/assets/tables/events-opening_timeline.json', 'BALL', dict, 2)
PART_A = [*read_frames('zones/angel-island/assets/tables/events-opening_timeline.json', 'PART_A_FRAMES', 7), 0xfc]
PART_B = [*read_frames('zones/angel-island/assets/tables/events-opening_timeline.json', 'PART_B_FRAMES', 3), 0xfc]
WAVE = [*read_frames('zones/angel-island/assets/tables/events-opening_timeline.json', 'WAVE_FRAMES', 14), 0xf4]
# ChildObjDat_67A5A's plane, ChildObjDat_67A62's parts & ChildObjDat_67A70's wave offsets
PLANE_AT = read_table('zones/angel-island/assets/tables/events-opening_timeline.json', 'PLANE_AT', list, 2)
WAVE_AT = read_table('zones/angel-island/assets/tables/events-opening_timeline.json', 'WAVE_AT', list, 2)
PARTS_AT = read_table('zones/angel-island/assets/tables/events-opening_timeline.json', 'PARTS_AT', list, 2)
# the tick the first palette row shows on screen (sub_679B8's first copy shows in CRAM 2 ticks after routine $E starts)
PALETTE_SHOWN = 352


# Swing_UpAndDown on o ({yv, max, accel, down})
def _swing(o):
    o['yv'], o['down'], _ = signed_swing(o['yv'], o['down'], o['max'], o['accel'])


def _swing_setup(o):
    o.update(yv=0xc0, max=0xc0, accel=0x10, down=0)


def _move_sprite2(o):
    o['x'] += o['xv'] * 256
    o['y'] += o['yv'] * 256


# Animate_RawNoSST on o ({frame, af, timer}) w/ a [delay, frames..., $FC] script
def _animate_raw(o, script):
    o['timer'] = _signed_byte(o['timer'] - 1)
    if o['timer'] >= 0:
        return
    o['af'] += 1
    frame = script[o['af'] + 1]
    if frame == 0xfc:
        o['frame'], o['timer'], o['af'] = script[1], script[0], 0
        return
    o['timer'], o['frame'] = script[0], frame


# Animate_RawNoSSTMultiDelay on o: returns True at the script's $F4
def _multi_delay(o, script):
    o['timer'] = _signed_byte(o['timer'] - 1)
    if o['timer'] >= 0:
        return False
    o['af'] += 2
    frame = script[o['af']]
    if frame >= 0x80:
        o['af'] = 0
        return True
    o['frame'], o['timer'] = frame, script[o['af'] + 1]
    return False


# a drawn object's VDP screen place (x & y minus $80) & frame
class DrawnPose(TypedDict):
    x: int
    y: int
    frame: int


def _drawn(o, frame) -> DrawnPose:
    return {'x': _word(o['x']) - 0x80, 'y': _word(o['y']) - 0x80, 'frame': frame}


class OpeningWave(TypedDict):
    # the tick it first moves
    start: int
    # {x, y}: its screen place at the spawn
    at: dict[str, int]
    # its pose by tick from start
    path: list[DrawnPose]


# the flight by tick; a per-tick list holds None where its object is undrawn
class OpeningTimeline(TypedDict):
    # the knockout's tick
    ticks: int
    sonic: list[DrawnPose | None]
    plane: list[DrawnPose | None]
    partA: list[DrawnPose | None]
    partB: list[DrawnPose | None]
    waves: list[OpeningWave]
    # each milestone (plane, swing, knockout & the rest) -> the first tick it marks
    events: dict[str, int]
    # sub_67A08's pushed x
    playerX: list[int | None]


class _OpeningFlight:
    """Obj_AIZPlaneIntro & its children, stepped one tick at a time from the first tick to the knockout.

    The flight reads only its own clock until routine $16, whose x triggers come from sub_67A08's push here.
    """

    def __init__(self):
        self.intro = {'routine': 2, 'x': 0x60 * 65536, 'y': 0x30 * 65536, 'xv': 0, 'yv': 0, 'wait': 0x40, 'speed': 8,
                      'a3a': 0, 'bits': 0, 'frame': 'stand', 'af': 0, 'timer': 0}
        self.fg1, self.player_x = _signed_word(0xe918 + 8), 0x40
        self.plane = None
        self.parts, self.waves = [], []
        self.sonic, self.planes, self.part_a, self.part_b, self.player_xs = [None], [None], [None], [None], [None]
        self.events = {}
        self.t = 0
        self.knockout = False
        self.routines = {
            2: self._wait_launch, 4: self._rise, 6: self._swing_hold, 8: self._ball_fall, 0xa: self._land_run,
            0xc: self._super_hold, 0xe: self._fly_right, 0x10: self._hold_right, 0x12: self._fly_left,
            0x14: self._hold_centre, 0x16: self._wait_knuckles, 0x18: self._wait_raise, 0x1a: self._wait_knockout}

    def mark(self, name):
        self.events.setdefault(name, self.t)

    # sub_679B8: frame $21, $22 on V_int_run_count bit 1 (here the tick's bit 1)
    def super_tick(self):
        row = (max(self.t, PALETTE_SHOWN) - PALETTE_SHOWN) // 7 % 3
        self.intro['frame'] = INTRO_FRAME['super'] + 2 * row + (1 if self.t & 2 else 0)

    # Obj_Wait w/ intro's $2E & its callback
    def wait(self, callback):
        self.intro['wait'] -= 1
        if self.intro['wait'] < 0:
            callback()

    def spawn_wave(self):
        intro = self.intro
        intro['wait'] = 5
        if _word(intro['x']) >= 0x80:
            self.waves.append({
                'start': None, 'x': intro['x'] + WAVE_AT[0] * 65536, 'y': intro['y'] + WAVE_AT[1] * 65536,
                'at': {'x': _word(intro['x']) - 0x80, 'y': _word(intro['y']) - 0x80}, 'frame': 0, 'af': 0, 'timer': 0,
                'fresh': True, 'path': [], 'done': False, 'ending': False})

    def launch_plane(self):
        intro = self.intro
        intro.update(routine=4, xv=0x300, yv=0x600)
        self.plane = {'x': intro['x'] + PLANE_AT[0] * 65536, 'y': intro['y'] + PLANE_AT[1] * 65536, 'xv': 0,
                      'fresh': True, 'detached': False}
        self.mark('plane')

    def leave_plane(self):
        self.intro.update(routine=8, xv=0x400, yv=-0x400)
        self.intro['bits'] |= 8
        self.mark('ball')
        self.mark('planeFree')

    def _wait_launch(self):
        self.wait(self.launch_plane)

    def _rise(self):
        intro = self.intro
        intro['yv'] -= 0x18
        if intro['yv'] == 0:
            intro.update(routine=6, xv=0, wait=0x5f)
            _swing_setup(intro)
            intro['speed'] = intro['accel']
            self.mark('swing')
        else:
            _move_sprite2(intro)

    def _swing_hold(self):
        intro = self.intro
        intro['accel'] = intro['speed']
        _swing(intro)
        _move_sprite2(intro)
        self.wait(self.leave_plane)

    def _ball_fall(self):
        intro = self.intro
        intro['xv'] -= 0x40
        vy = intro['yv']
        intro['x'] += intro['xv'] * 256
        intro['yv'] += 0x38
        intro['y'] += vy * 256
        if _word(intro['y']) >= 0x130:
            intro.update(routine=0xa, y=_with_word(intro['y'], 0x130), yv=0)
            self.mark('landed')
        else:
            intro['timer'] -= 1
            if intro['timer'] < 0:
                intro.update(timer=BALL['delay'], af=(intro['af'] + 1) % BALL['count'], frame='ball')

    def _land_run(self):
        intro = self.intro
        intro['xv'] -= 0x40
        _move_sprite2(intro)
        if _word(intro['x']) < 0x40:
            intro.update(routine=0xc, x=_with_word(intro['x'], 0x40), wait=5, a3a=0x3f, frame=INTRO_FRAME['super'])
            self.mark('super')

    def _super_hold(self):
        intro = self.intro
        intro['a3a'] -= 1
        if intro['a3a'] < 0:
            intro['routine'] = 0xe
            self.mark('flyRight')

    def _fly_right(self):
        intro = self.intro
        self.super_tick()
        self.wait(self.spawn_wave)
        intro['x'] = _with_word(intro['x'], _word(intro['x']) + 4)
        if _word(intro['x']) >= 0x200:
            intro.update(routine=0x10, a3a=0x1f)
            self.mark('holdRight')

    def _hold_right(self):
        intro = self.intro
        self.super_tick()
        self.wait(self.spawn_wave)
        intro['a3a'] -= 1
        if intro['a3a'] < 0:
            intro.update(routine=0x12, speed=0xc)
            intro['bits'] |= 4
            self.mark('flyLeft')

    def _fly_left(self):
        intro = self.intro
        self.super_tick()
        self.wait(self.spawn_wave)
        intro['x'] = _with_word(intro['x'], _word(intro['x']) - 4)
        if _word(intro['x']) <= 0x120:
            intro.update(routine=0x14, a3a=0x1f, speed=0x10)
            intro['bits'] |= 4
            self.mark('holdCentre')

    def _hold_centre(self):
        intro = self.intro
        self.super_tick()
        self.wait(self.spawn_wave)
        intro['a3a'] -= 1
        if intro['a3a'] < 0:
            intro['routine'] = 0x16
            self.mark('waitKnuckles')

    def _wait_knuckles(self):
        self.super_tick()
        if self.player_x >= TRIGGERS['knuckles']:
            self.intro['routine'] = 0x18
            self.mark('knuckles')
        else:
            self.wait(self.spawn_wave)

    def _wait_raise(self):
        self.super_tick()
        if self.player_x >= TRIGGERS['raise']:
            self.intro['routine'] = 0x1a
            self.intro['y'] -= 0x20 * 65536
            self.mark('raise')

    def _wait_knockout(self):
        self.super_tick()
        if self.player_x >= TRIGGERS['knockout']:
            self.knockout = True
            self.mark('knockout')

    # sub_67A08 (the knockout's Go_Delete_Sprite returns into it), then Draw_Sprite: the last drawn tick is the
    # knockout's
    def _push_player(self):
        if self.fg1 < 0:
            self.fg1 = _signed_word(self.fg1 + self.intro['speed'])
        else:
            self.player_x += self.intro['speed']
        self.player_xs.append(self.player_x)

    def _draw_sonic(self):
        frame = self.intro['frame']
        if frame == 'stand':
            frame = INTRO_FRAME['stand']
        elif frame == 'ball':
            frame = INTRO_FRAME['ball'] + self.intro['af'] % 4
        self.sonic.append(_drawn(self.intro, frame))

    # the plane (loc_6777A's init draws nothing; loc_677CE follows the parent until its bit 3, loc_67800 flies left):
    # returns its drawn pose & whether it left the screen this tick
    def _step_plane(self):
        plane, intro = self.plane, self.intro
        if plane is None:
            return None, False
        if plane['fresh']:
            plane['fresh'] = False
            _swing_setup(plane)
            self.parts = [{'x': plane['x'] + dx * 65536, 'y': plane['y'] + dy * 65536, 'dx': dx, 'dy': dy, 'frame': 0,
                           'af': 0, 'timer': 0, 'script': PART_B if i else PART_A} for i, (dx, dy) in enumerate(PARTS_AT)]
            return None, False
        if plane['detached']:
            _swing(plane)
            _move_sprite2(plane)
            plane['x'] = _with_word(plane['x'], _word(plane['x']) - 4)
            if _word(plane['x']) < 0x20:
                return None, True
            return _drawn(plane, 0), False
        _swing(plane)
        _move_sprite2(plane)
        if intro['bits'] & 4:
            plane['detached'] = True
        if not intro['bits'] & 8:
            plane['x'] = _with_word(plane['x'], _word(intro['x'] + PLANE_AT[0] * 65536))
            plane['y'] = _with_word(plane['y'], _word(intro['y'] + PLANE_AT[1] * 65536))
        return _drawn(plane, 0), False

    # the parts (loc_6784A, Child_Draw_Sprite: gone w/ the plane)
    def _step_parts(self, plane_gone):
        plane = self.plane
        part_drawn = []
        for p in self.parts:
            if plane_gone:
                part_drawn.append(None)
                continue
            _animate_raw(p, p['script'])
            # the child's word is the plane's plus its offset, unmasked as the source adds it
            p['x'] = (_word(plane['x']) + p['dx']) * 65536 + (p['x'] & 0xffff)
            p['y'] = (_word(plane['y']) + p['dy']) * 65536 + (p['y'] & 0xffff)
            part_drawn.append(_drawn(p, p['frame']))
        self.part_a.append(part_drawn[0] if part_drawn else None)
        self.part_b.append(part_drawn[1] if len(part_drawn) > 1 else None)

    # the waves (loc_678DA): gone below x $60, else they move left at the parent's speed & animate; the $F4 tick draws
    def _step_waves(self):
        for w in self.waves:
            if w['done']:
                continue
            if w['ending'] or _word(w['x']) < 0x60:
                w['done'] = True
                continue
            if w['fresh']:
                w['fresh'], w['start'] = False, self.t
            w['x'] = _with_word(w['x'], _word(w['x']) - self.intro['speed'])
            if _multi_delay(w, WAVE):
                w['ending'] = True
            w['path'].append(_drawn(w, w['frame']))

    def _step_children(self):
        plane_drawn, plane_gone = self._step_plane()
        self.planes.append(plane_drawn)
        self._step_parts(plane_gone)
        if plane_gone:
            self.plane = None
            self.parts.clear()
            self.mark('planeGone')
        self._step_waves()

    def run(self) -> OpeningTimeline:
        while not self.knockout:
            self.t += 1
            self.routines[self.intro['routine']]()
            self._push_player()
            self._draw_sonic()
            self._step_children()
        return {'ticks': self.t, 'sonic': self.sonic, 'plane': self.planes, 'partA': self.part_a,
                'partB': self.part_b,
                'waves': [{'start': w['start'], 'at': w['at'], 'path': w['path']} for w in self.waves],
                'events': self.events, 'playerX': self.player_xs}


def opening_timeline() -> OpeningTimeline:
    return _OpeningFlight().run()
