# zones/angel-island/bosses/encounter_timeline.py
# the fire breath encounter's scripted timeline, simulated from the source routines at build time

from engine.core.tables import read_frames, read_table
from typing import Literal, TypedDict

from engine.core.animate import signed_swing


# a byte's signed value (anim_frame_timer, $39)
def _signed_byte(n):
    return ((n & 255) ^ 128) - 128


# T0 = the first tick the camera reaches $2F10 (loc_6852C); the object locks the screen on the next (objects run
# before the camera), and the timeline runs until loc_686A2 deletes it
END = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'EVENTS', dict, 7)['deleted']
# object $90's place, where the descent starts: native x & y
START = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'START', dict, 2)
# Map_AIZMiniboss's cutscene arms by subtype / 2: ChildObjDat_69072's offsets & loc_68EC0's word_68ECE start waits
ARMS = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'ARMS', list, 3)
# ChildObjDat_6905C: the jet (loc_686BE) & the nozzle (loc_6870A)
JET, NOZZLE = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'JET', dict, 2), read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'NOZZLE', dict, 2)
# byte_6912F (open), byte_69136 (close), byte_6913F (the launch flash), byte_69126's jet loop & byte_6914C's bomb loop
ARM_OPEN = [*read_frames('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'ARM_OPEN_FRAMES', 6), 0xf4]
ARM_CLOSE = [*read_frames('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'ARM_CLOSE_FRAMES', 8), 0xf4]
FLASH = [*read_frames('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'FLASH_FRAMES', 12), 0xf4]
JET_LOOP = [*read_frames('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'JET_LOOP_FRAMES', 3), 0xfc]
# sub_68EE4's columns: byte_68F2E indexes word_68F4E by arm + (the arm's $39 + 4) & $C; word_68F28 is a B bomb's wait
COLUMN_INDEX = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'COLUMN_INDEX', list, 16)
COLUMNS = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'COLUMNS', list, 5)
B_WAIT = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'B_WAIT', list, 3)


# Animate_RawMultiDelay on o ({frame, af, timer}): returns the script command it reached ($F4), else None
def _multi_delay(o, script):
    o['timer'] = _signed_byte(o['timer'] - 1)
    if o['timer'] >= 0:
        return None
    o['af'] += 2
    frame = script[o['af']]
    # $F4 (loc_84600) clears the timer before its callback; the caller clears anim_frame
    if frame >= 0x80:
        o['af'], o['timer'] = 0, 0
        return frame
    o['frame'], o['timer'] = frame, script[o['af'] + 1]
    return None


# Animate_Raw on o ({frame, af, timer}): [delay, frames..., $FC restart]
def _animate_raw(o, script):
    o['timer'] = _signed_byte(o['timer'] - 1)
    if o['timer'] >= 0:
        return
    o['af'] += 1
    frame = script[o['af'] + 1]
    if frame == 0xfc:
        o['af'], frame = 0, script[1]
    o['timer'], o['frame'] = script[0], frame


# Swing_UpAndDown w/ Swing_Setup1's $C0 maximum & $10 step on s ({vy, down}): returns 1 on a turn
def _swing_up_and_down(s):
    s['vy'], s['down'], turned = signed_swing(s['vy'], s['down'], 0xc0, 0x10)
    return turned


class _Arm:
    """One cutscene arm's state machine over the timeline: idle, its wait, open, the four launches & the close."""

    def __init__(self, arm, index):
        self.arm, self.index = arm, index
        self.o = {'frame': 3, 'af': 0, 'timer': 0}
        self.mode, self.wait, self.count = 'idle', 0, 0

    def launch(self, t, launches):
        self.wait = 0x1c
        self.count -= 1
        launches.append({'t': t, 'arm': self.index, 'type': 'B' if self.count == 1 else 'A'})

    def step(self, t, events, launches):
        if self.mode == 'idle' and t == events['swing']:
            self.mode, self.wait = 'wait', self.arm['wait']
        elif self.mode == 'wait':
            self.wait -= 1
            if self.wait < 0:
                self.mode = 'open-next'
        elif self.mode == 'open-next':
            self.mode = 'open'
        if self.mode == 'open' and _multi_delay(self.o, ARM_OPEN):
            # loc_687A2 runs loc_687B6 at once
            self.count, self.mode = 3, 'launch'
            self.launch(t, launches)
        elif self.mode == 'launch':
            self.wait -= 1
            if self.wait < 0:
                self.launch(t, launches)
            # loc_687DC: the fourth launch leaves $39 negative and the arm turns to its close on the same tick, which
            # animates from the next
            if self.count < 0:
                self.mode = 'close'
        elif self.mode == 'close' and _multi_delay(self.o, ARM_CLOSE):
            self.mode = 'done'


# one arm's bomb launch
class EncounterLaunch(TypedDict):
    # the launch tick
    t: int
    # the arm's index in ARMS
    arm: int
    # an arm's second launch is B, the rest A
    type: Literal['A', 'B']
    # the drop's x (COLUMNS)
    column: int
    # the tick the bomb drops
    drop: int
    # the tick it falls: a B hangs at the drop for word_68F28 + 1 ticks first
    fall: int


# the timeline by t = ticks since T0; the per-tick lists run t 0 to END
class EncounterTimeline(TypedDict):
    # the script's milestones (lock, descent, shown, swing, explosions, fire, deleted) -> their tick
    events: dict[str, int]
    # the body's y & x in px
    bodyY: list[int]
    bodyX: list[int]
    jetFrame: list[int]
    # per arm, its frames by tick
    armFrame: list[list[int]]
    # by tick, then arm
    launches: list[EncounterLaunch]
    # the launch flash's frame by its age
    flash: list[int]


# Obj_AIZMinibossCutscene's script after T0, tick by tick: nothing in it reads the player (its hits only flash & its 96
# never run out), so it's a function of t = ticks since T0
def encounter_timeline() -> EncounterTimeline:
    events = read_table('zones/angel-island/assets/tables/bosses-encounter_timeline.json', 'EVENTS', dict, 7).copy()
    body_y, body_x = [], []
    # loc_6857A's descent (sub_6859C under MoveWaitTouch), then loc_685BE's swing and loc_6862E's few ticks more; loc_68646
    # stops the swing & flies right (loc_68690)
    y, x = START['y'] * 65536, START['x']
    s = {'vy': 0, 'down': 0}
    for t in range(END + 1):
        if events['shown'] <= t <= events['swing']:
            y += 0x100 * 256
        if t == events['swing']:
            s['vy'], s['down'] = 0xc0, 0
        if events['swing'] < t <= events['fire']:
            _swing_up_and_down(s)
            y += s['vy'] * 256
        if t > events['fire']:
            x += 4
        body_y.append(y // 65536)
        body_x.append(x)
    # the jet's byte_69126 loop from its first Animate_Raw (the tick after its init at the descent, frame 2)
    jet_frame, jet = [], {'frame': 2, 'af': 0, 'timer': 0}
    for t in range(END + 1):
        if t > events['descent']:
            _animate_raw(jet, JET_LOOP)
        jet_frame.append(jet['frame'])
    # the arms: loc_6875E sees $38 bit 1 on the swing tick, waits word_68ECE + 1, opens (byte_6912F), launches every
    # $1C + 1 ticks while $39 counts 3 -> -1 (B on the second), then closes (byte_69136) & idles at frame 3
    arm_frame, launches = [], []
    for a, arm in enumerate(ARMS):
        state, frames = _Arm(arm, a), []
        for t in range(END + 1):
            state.step(t, events, launches)
            frames.append(state.o['frame'] if t >= events['shown'] else 3)
        arm_frame.append(frames)
    # each drop (A: loc_688B0, B: loc_68D1C, both 97 + 9 ticks after the launch) writes $39 + 4 back into its arm, which
    # the fourth launch left at -1, so an arm's drops in launch order take rotor steps 0, 4, 8 & $C
    launches.sort(key=lambda launch: (launch['t'], launch['arm']))
    drops = [-1 for _ in ARMS]
    for launch in launches:
        drops[launch['arm']] = (drops[launch['arm']] + 4) & 255
        launch['column'] = COLUMNS[COLUMN_INDEX[launch['arm'] + (drops[launch['arm']] & 0xc)]]
        launch['drop'] = launch['t'] + 106
        # a B bomb hangs at the drop for word_68F28 + 1 ticks before loc_68D48 lets it fall
        launch['fall'] = launch['drop'] + B_WAIT[launch['arm']] + 1 if launch['type'] == 'B' else launch['drop']
    # byte_6913F from the flash's init frame 7; Go_Delete_Sprite still draws its last tick
    flash, f = [7], {'frame': 7, 'af': 0, 'timer': 0}
    while not _multi_delay(f, FLASH):
        flash.append(f['frame'])
    flash.append(f['frame'])
    return {'events': events, 'bodyY': body_y, 'bodyX': body_x, 'jetFrame': jet_frame, 'armFrame': arm_frame,
            'launches': launches, 'flash': flash}
