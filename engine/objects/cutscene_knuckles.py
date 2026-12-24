# engine/objects/cutscene_knuckles.py
# the cutscene knuckles actor: its shared dimensions, animation operands & the moves a zone's script table runs

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal, TypedDict

from engine.core.blocks import V, broadcast, call, declare, procedure, receive, stamp, when
from engine.core.js_compat import js_entries, js_string, js_truthy
from engine.core.tables import read_table
from engine.objects.rows import abs_, all_, any_, get, put
from engine.objects.runtime import settle_on_floor
from engine.objects.terrain import FLOOR, object_tile_point
from engine.world.terrain import active, sprite

if TYPE_CHECKING:
    from engine.core.blocks import Block
    from engine.presentation.stage import PresentationContext


def _validate_size(size: dict[str, int]) -> dict[str, int]:
    if set(size) != {'width', 'height'} or any(type(v) is not int or not 0 < v <= 64 for v in size.values()):
        raise ValueError('Invalid cutscene knuckles slot size')
    return dict(size)


def _validate_operands(values: list[int], name: str) -> list[int]:
    if any(type(v) is not int or not 0 <= v < 0x40 for v in values):
        raise ValueError(f'Invalid cutscene knuckles {name}')
    return list(values)


# inert bounding-box and animation frame/delay operands read by cutscene leaves and zone callers
_SLOT_SIZE = _validate_size(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'SLOT_SIZE', dict, 2),
)
_RUN_FRAMES = _validate_operands(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'RUN_FRAMES', list, 8),
    'RUN_FRAMES',
)
_LAUGH_INTRO_FRAMES = _validate_operands(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'LAUGH_INTRO_FRAMES', list, 3),
    'LAUGH_INTRO_FRAMES',
)
_LAUGH_LOOP_FRAMES = _validate_operands(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'LAUGH_LOOP_FRAMES', list, 2),
    'LAUGH_LOOP_FRAMES',
)
_THROW_FRAMES = _validate_operands(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'THROW_FRAMES', list, 7),
    'THROW_FRAMES',
)
_THROW_DELAYS = _validate_operands(
    read_table('assets/tables/engine-objects-cutscene_knuckles.json', 'THROW_DELAYS', list, 7),
    'THROW_DELAYS',
)

# compatibility view for zones/hydrocity/game.py (slot width) & zones/launch-base/events/tower_cutscene.py
CUTSCENE_KNUCKLES = {
    'slot': _SLOT_SIZE,
    'animations': {
        'byte_6669F': {'frames': _RUN_FRAMES},
        'byte_666B9': {'frames': _LAUGH_INTRO_FRAMES},
        'byte_666BF': {'frames': _LAUGH_LOOP_FRAMES},
        'byte_666C3': {'multiDelay': [[frame, delay] for frame, delay in zip(_THROW_FRAMES, _THROW_DELAYS, strict=True)]},
    },
}

# the cutscene's state (0 idle, then one per step) & its ticks in that state, which the zone's objects descriptor hands
# engine/objects/runtime.py as its knuckles field: the declarations & objects_reset's clear
knuckles_state = {
    'declarations': [{**declare(id), 'name': id} for id in ['s3k_cutscene', 's3k_cutscene_ticks']],
    'reset': [V.s3k_cutscene.set(0), V.s3k_cutscene_ticks.set(0)],
}


# sub_65DD6 & Obj_Song_Fade_ToLevelMusic: cmd_FadeOut, then the next track 121 ticks later; 'fade' holds the music silent
def MUSIC_FADE():
    return [V.s3k_music_override.set('fade'), broadcast('boss_music_fade')]


# a jump takes one cutscene state per bounce (one by default) plus the landing one, every other move one
def _states(step):
    if step['move'] != 'jump':
        return 1
    return len(step.get('bounces', [None])) + 1


# js Number(t) for a wait's tick key: a json case keys it '121', a zone twin may key it 121; a blank key is 0, a decimal
# one its value (-0 kept) & any other text NaN (hex & 'Infinity' keys aren't handled; no table writes one)
_DECIMAL = re.compile(r'[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?')


def _tick(t):
    if isinstance(t, (int, float)):
        return t
    text = t.strip()
    if not text:
        return 0
    if not _DECIMAL.fullmatch(text):
        return float('nan')
    value = float(text)
    return int(value) if value.is_integer() and not (value == 0 and text.startswith('-')) else value


# every step may name the poses role knuckles_sprite draws through its states, in place of its move's own poses
class _Posed(TypedDict, total=False):
    pose: str


# Check_CameraInRange: the first tick w/ the native camera's top-left x & y in [x0, x1] & [y0, y1]
class CutsceneArm(_Posed, total=False):
    move: Literal['arm']
    x: list[int]
    y: list[int]
    then: list


# loc_62194: sonic at native x >= x, standing on an object & free of object control, or the script's own ready test
class CutsceneAwait(_Posed, total=False):
    move: Literal['await']
    x: int
    # a reporter that replaces the x test (CNZ2B's loc_6254E: x >= $4728 & airborne)
    ready: Block
    then: list
    # each tick sonic isn't there yet
    otherwise: list


# Obj_Wait: at[t]'s blocks on tick t, then's after ticks
class CutsceneWait(_Posed, total=False):
    move: Literal['wait']
    ticks: int
    # tick (a number or its decimal text) -> blocks
    at: dict[int | str, list]
    then: list


# loc_62200: dx px a tick for ticks
class CutsceneWalk(_Posed):
    move: Literal['walk']
    dx: int
    ticks: int


# loc_62216 & loc_62232: a still frame for ticks, then a turn (bchg) & loc_62080's hop at vx, vy
class CutsceneHold(_Posed):
    move: Literal['hold']
    ticks: int
    vx: float
    vy: float


# one floor contact's new speeds (px a tick, y up: vy > 0, or the next tick is a contact too) & whether it turns him
# (bchg), as word_623DA's pairs
class CutsceneBounce(TypedDict, total=False):
    vx: float
    vy: float
    flip: bool


# loc_620AA: MoveSprite w/ $38 gravity; falling feet in the floor bounce both speeds once (bset #2), then land. bounces
# (CNZ2A's loc_6237C) sets the speeds of each contact in turn instead, & the contact after the last lands him
class CutsceneJump(_Posed, total=False):
    move: Literal['jump']
    bounces: list[CutsceneBounce]
    # the landing's blocks
    then: list


# loc_62242: once off screen (its slot's width & height past the view) he goes; dx moves him dx px a tick meanwhile
# (CNZ2B's loc_625E2) & fall moves him by his speeds under $38 gravity (CNZ2A's loc_623FE MoveSprite)
class CutsceneLeave(_Posed, total=False):
    move: Literal['leave']
    dx: float
    fall: bool
    then: list


# Obj_Song_Fade_ToLevelMusic's next track after ticks, the cutscene done
class CutsceneRestore(_Posed, total=False):
    move: Literal['restore']
    ticks: int
    then: list


type CutsceneStep = (CutsceneArm | CutsceneAwait | CutsceneWait | CutsceneWalk | CutsceneHold | CutsceneJump
                     | CutsceneLeave | CutsceneRestore)


# Obj_CutsceneButton, the child button knuckles lands on
class CutsceneButton(TypedDict, total=False):
    row: int
    x: int
    y: int
    # the blocks the press runs
    press: list


class CutsceneScript(TypedDict, total=False):
    """A zone's knuckles cutscene script table (CutsceneKnux_HCZ2's is zones/hydrocity/game.py knuckles_hcz2).

    An act w/ several cutscenes (CNZ2A & CNZ2B) passes a list of them: each has its own actor row, button, centre
    mapping & restart, its states follow the previous script's, and its arm (its first step) fires from the idle
    state or any earlier script's done state (engine/NOTES.md knuckles_script).
    """

    # the actor's obj_* row
    row: int
    act: int
    # the native camera mapping: a source x or y -> this view's
    centreX: Callable[[int], int]
    centreY: Callable[[int], int]
    button: CutsceneButton
    # whether a respawn starts the cutscene over
    restart: Callable[[], Block]
    # the move whose first state starts the draw (default: drawn from the arm on)
    drawnFrom: str
    steps: list[CutsceneStep]


# the cutscene state tests & transitions every move shares
def _at(n):
    return V.s3k_cutscene.eq(n)


# any of the count states from n
def _in(n, count):
    return any_(*(_at(n + k) for k in range(count)))


def _next(n):
    return [V.s3k_cutscene.set(n), V.s3k_cutscene_ticks.set(0)]


def _ticks():
    return V.s3k_cutscene_ticks


# one script's place in the cutscene state: its arm's state, the states its arm fires from (idle, then each earlier
# script's done state), its done state & each step w/ its first state
class _Numbered(TypedDict):
    script: CutsceneScript
    base: int
    idle: list[int]
    done: int
    steps: list[tuple[CutsceneStep, int]]


# a script or a list of them, numbered in table order across the list; a listed script's arm, which fires from its
# idle states, must be its first step
def _number(scripts) -> list[_Numbered]:
    numbered, state, idle = [], 0, [0]
    for script in scripts if isinstance(scripts, list) else [scripts]:
        if isinstance(scripts, list) and script['steps'][0]['move'] != 'arm':
            raise ValueError('a listed cutscene script must start with its arm')
        base, steps = state, []
        for step in script['steps']:
            steps.append((step, state))
            state += _states(step)
        numbered.append({'script': script, 'base': base, 'idle': idle, 'done': state, 'steps': steps})
        idle = [*idle, state]
    return numbered


# builds each move's per-tick blocks for one script's actor row; move_for picks the builder a step's move names
class _CutsceneMoves:
    def __init__(self, view, script, idle):
        self.view, self.row, self.idle = view, script['row'], idle
        self.centre_x, self.centre_y = script['centreX'], script['centreY']
        self.by_name = {'arm': self.arm, 'await': self.await_, 'wait': self.wait, 'walk': self.walk, 'hold': self.hold,
                        'jump': self.jump, 'leave': self.leave, 'restore': self.restore}

    def knux(self, name):
        return get(name, self.row)

    def knux_put(self, name, value):
        return put(name, value, self.row)

    def move_for(self, step):
        return self.by_name[step['move']]

    def arm(self, step, n):
        x0, x1 = step['x']
        y0, y1 = step['y']
        in_range = all_(
            ~(V.camera_native_x < self.centre_x(x0)), ~(V.camera_native_x > self.centre_x(x1)),
            ~(V.camera_native_y < self.centre_y(y1)), ~(V.camera_native_y > self.centre_y(y0)),
        )
        return when(any_(*(_at(s) for s in self.idle)), [when(in_range, [*_next(n + 1), step.get('then')])])

    def await_(self, step, n):
        ready = step['ready'] if 'ready' in step else all_(
            ~(V.player_x < step['x']), V.obj_standing > 0, ~V.obj_controlled)
        return when(_at(n), [when(ready, [*_next(n + 1), step.get('then')], else_=step.get('otherwise'))])

    def wait(self, step, n):
        events = step.get('at', {})
        return when(_at(n), [
            *(when(_ticks().eq(_tick(t)), blocks) for t, blocks in js_entries(events)),
            when(_ticks().eq(step['ticks']), [*_next(n + 1), step.get('then')]),
        ])

    def _moved_x(self, dx):
        return self.knux('x') - (-dx) if dx < 0 else self.knux('x') + dx

    def walk(self, step, n):
        return when(_at(n), [self.knux_put('x', self._moved_x(step['dx'])),
                             when(_ticks().eq(step['ticks']), _next(n + 1))])

    def hold(self, step, n):
        knux, knux_put = self.knux, self.knux_put
        return when(_at(n) & _ticks().eq(step['ticks']), [
            *_next(n + 1), knux_put('flip', 0 - knux('flip')), knux_put('vx', step['vx']), knux_put('vy', step['vy']),
        ])

    # MoveSprite w/ $38 gravity on the row's speeds
    def _move_sprite(self):
        knux, knux_put = self.knux, self.knux_put
        return [knux_put('x', knux('x') + knux('vx')), knux_put('y', knux('y') + knux('vy')),
                knux_put('vy', knux('vy') - 0x38 / 256)]

    # a floor contact k of a jump from state n: the default bounce negates both speeds, a bounces entry sets them
    def _bounce(self, step, n, k):
        knux, knux_put = self.knux, self.knux_put
        if 'bounces' not in step:
            return [*_next(n + 1), knux_put('vx', 0 - knux('vx')), knux_put('vy', 0 - knux('vy'))]
        bounce = step['bounces'][k]
        return [*_next(n + k + 1), knux_put('vx', bounce['vx']), knux_put('vy', bounce['vy']),
                knux_put('flip', 0 - knux('flip')) if bounce.get('flip') else []]

    def jump(self, step, n):
        knux, knux_put = self.knux, self.knux_put
        contacts = _states(step) - 1
        land = [
            settle_on_floor(lambda: knux('y'), lambda y: knux_put('y', y), 0x13),
            knux_put('vx', 0), knux_put('vy', 0), *_next(n + contacts + 1), step.get('then'),
        ]
        # each contact before the last bounces; the one after lands him
        contact = land
        for k in reversed(range(contacts)):
            contact = [when(_at(n + k), self._bounce(step, n, k), else_=contact)]
        return when(_in(n, contacts + 1), [
            *self._move_sprite(),
            when(~(knux('vy') > 0), [
                V.s3k_probe_x.set(knux('x')), V.s3k_probe_y.set(knux('y') - 0x13), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, contact),
            ]),
        ])

    # render_flags bit 7 is last frame's draw, so the off-screen test reads his place before this tick's move
    def leave(self, step, n):
        slot = CUTSCENE_KNUCKLES['slot']
        off_screen = any_(
            abs_(self.knux('x') - V.camera_x) > self.view['halfWidth'] + slot['width'],
            abs_(self.knux('y') - V.camera_y) > 180 + slot['height'],
        )
        gone = when(_at(n) & off_screen, [*_next(n + 1), self.knux_put('active', 0), step.get('then')])
        motion = [
            self.knux_put('x', self._moved_x(step['dx'])) if 'dx' in step else [],
            self._move_sprite() if step.get('fall') else [],
        ]
        return [gone, when(_at(n), motion)]

    def restore(self, step, n):
        return when(_at(n) & _ticks().eq(step['ticks']), [step.get('then'), V.s3k_cutscene.set(n + 1)])

    # loc_454C2: knuckles' centre within [-$18,$18) of the button presses it, on the tick after his airborne step
    def button_press(self, button):
        knux = self.knux
        on_button = all_(
            get('frame', button['row']).eq(0), ~(knux('x') < button['x'] - 0x18), knux('x') < button['x'] + 0x18,
            ~(knux('y') > button['y'] + 0x18), knux('y') > button['y'] - 0x18,
        )
        return when(on_button, [put('frame', 1, button['row']), button.get('press')])

    # a respawn mid-cutscene drops its camera clamp & theme & recentres the camera the respawn clamped to it, as
    # hcz_boss2_respawn does; restart() starts it over, as s3's level restart would, else it is done
    def respawn(self, restart, base, done):
        view, knux, knux_put = self.view, self.knux, self.knux_put
        start_over = [
            *(knux_put(name, knux('home_' + name)) for name in ['x', 'y', 'flip']),
            knux_put('vx', 0), knux_put('vy', 0), knux_put('active', 1), *_next(base),
        ]
        return when((V.s3k_cutscene > base) & (V.s3k_cutscene < done), [
            V.s3k_cam_min_x.set(view['halfWidth']), V.s3k_cam_max_x.set(V.s3k_width_px - view['halfWidth']),
            V.s3k_cam_max_y.set(-180), V.s3k_cam_ease.set(0), V.s3k_music_override.set(''), call('camera_reset'),
            when(restart(), start_over, else_=[knux_put('active', 0), *_next(done)]),
        ])


# the tick & respawn procedures (s3k_cutscene_tick & s3k_cutscene_respawn) for a zone's script or list of scripts,
# whose steps run in order, each one cutscene state ('jump' one per bounce plus one), from 1 once 'arm' fires
# * the states run last to first in one tick, so a state entered this tick starts next tick as an s3 routine change does
def knuckles_script(c, scripts: CutsceneScript | list[CutsceneScript]):
    steps, respawns = [], []
    for entry in _number(scripts):
        script = entry['script']
        moves = _CutsceneMoves(c['view'], script, entry['idle'])
        button = script.get('button')
        press = moves.button_press(button) if js_truthy(button) else []
        steps.extend((moves, press, step, n) for step, n in entry['steps'])
        respawns.append(moves.respawn(script['restart'], entry['base'], entry['done']))
    # every script's steps, the last state first
    tick = [
        V.s3k_cutscene_ticks.change(1),
        *([moves.move_for(step)(step, n), press if step['move'] == 'jump' else []]
          for moves, press, step, n in reversed(steps)),
    ]
    return [procedure('s3k_cutscene_tick', tick), procedure('s3k_cutscene_respawn', respawns)]


# the actor's sprite name, which its media entry targets
KNUCKLES_NAME = 'Hydrocity Knuckles'


# one script's draw: its row's poses by state while the script is live, at the row's place
class _KnucklesDraw:
    def __init__(self, c, knux, entry, several):
        self.c, self.knux, self.entry, self.several = c, knux, entry, several
        self.row = entry['script']['row']

    def knux_get(self, name):
        return get(name, self.row)

    def pose(self, role, ticks):
        return self.c['animationCostume']('s3k_knux_' + role, self.knux[role], ticks, self.knux_get('flip'))

    def frames(self, role):
        return len(self.knux[role]['left']) * self.knux[role]['ticksPerFrame']

    def drawn_for(self, step, n):
        pose, ticks, frames = self.pose, _ticks(), self.frames
        if 'pose' in step:
            return [when(_in(n, _states(step)), [pose(step['pose'], ticks)])]
        if step['move'] == 'walk':
            return [when(_at(n), [pose('walk', ticks)])]
        # the still frame draws ticks 0 to ticks - 1, so the turn fills its last frames
        if step['move'] == 'hold':
            turning = _at(n) & (ticks > step['ticks'] - 1 - frames('turn'))
            return [when(turning, [pose('turn', ticks - (step['ticks'] - frames('turn')))])]
        if step['move'] == 'jump':
            return [when(_in(n, _states(step)), [pose('jump', ticks)])]
        if step['move'] == 'leave':
            landing = _at(n) & (ticks < frames('land') + frames('punch'))
            return [when(landing, [when(ticks < frames('land'), [pose('land', ticks)],
                                        else_=[pose('punch', ticks - frames('land'))])])]
        return []

    # each move's poses, & the first state drawn: the arm's next, or the first state of the script's drawnFrom move;
    # with several scripts the draw also stops at the script's done state
    def render(self):
        script, entry = self.entry['script'], self.entry
        drawn, first = [], None
        for step, n in entry['steps']:
            if first is None and step['move'] == script.get('drawnFrom'):
                first = n
            drawn.extend(self.drawn_for(step, n))
        shown = active()
        if js_truthy(self.c['both']):
            shown = shown & V.s3k_act.eq(script['act'])
        shown = shown & (V.s3k_cutscene > (entry['base'] if first is None else first - 1))
        if self.several:
            shown = shown & (V.s3k_cutscene < entry['done'])
        shown = shown & (self.knux_get('active') > 0)
        return when(shown, [
            self.pose('stand', V.stage_ticks), *drawn,
            self.c['place'](self.knux_get('x') - V.camera_x, self.knux_get('y') - 0x13 - V.camera_y), stamp(),
        ])


# the actor's sprite, drawn from the active script's row once its cutscene arms (or its drawnFrom move); poses.<role>
# names each role's polish animation, & land then punch replace the laugh loop (loc_62056)
# * the art is foot-anchored, so the row's feet sit $13 below its centre
def knuckles_sprite(c: PresentationContext, scripts: CutsceneScript | list[CutsceneScript], poses, *,
                    name=KNUCKLES_NAME):
    polish, animation_lists = c['polish'], c['animationLists']
    knux = {role: polish['animations'][animation] for role, animation in poses.items()}
    numbered = _number(scripts)
    declarations = [entry for role in knux for entry in animation_lists('s3k_knux_' + role, knux[role])]
    render = receive('s3k_knuckles_render', 'knuckles_render', [
        _KnucklesDraw(c, knux, entry, len(numbered) > 1).render() for entry in numbered
    ])
    return sprite('s3k_knuckles', name, declarations, [render], [], {'size': 2 * 100 * c['sonicScale']})


# the actor's media entry: entries is the zone's knuckles art in its media order, at bitmap resolution 2 for the
# sprite's doubled size & drawn at sonic's scale; every frame the sprite's poses (as knuckles_sprite takes them) name
# must be among them
def knuckles_media(c: PresentationContext, entries, poses, *, name=KNUCKLES_NAME):
    polish = c['polish']
    names = {entry['name'] for entry in entries}
    for role, animation_name in poses.items():
        animation = polish['animations'][animation_name]
        for frame in [*animation['left'], *animation['right']]:
            if frame not in names:
                raise ValueError('Knuckles ' + role + ' frame ' + js_string(frame) + ' is not in the knuckles art')
    return {'targetName': name, 'entries': entries, 'bitmapResolution': 2, 'scale': c['sonicScale']}
