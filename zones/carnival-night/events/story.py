# zones/carnival-night/events/story.py
# act 2's story as a game part: knuckles' two cutscene scripts, the lights' flash, the 2A camera pin & the screen events

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, add, broadcast, call, procedure, replace, when
from engine.player.characters import CHAR, characters_live
from engine.game import level_bound
from engine.objects.cutscene_knuckles import MUSIC_FADE
from engine.objects.rows import all_, any_, get, put
from engine.world.water import mean_water_jump, water_target

# the story's row kinds (kinds/act2_story.py): Obj_CutsceneKnuckles, Obj_CutsceneButton & Obj_CNZWaterLevelButton
KNUX, BUTTON, WATER_BUTTON = 'cutscene-knuckles', 'cutscene-button', 'water-button'
# Obj_CutsceneKnuckles' subtypes in act 2's layout (CutsceneKnuckles_Index 3 & 4): CNZ2A & CNZ2B
KNUX_2A, KNUX_2B = 0xC, 0x10
# word_62296: where loc_85CA4 pins the native camera's top-left; s3air right-anchors a wider view, so
# its right edge sits on the native screen's & knuckles leaves the view on the rom's tick
PIN_LEFT, PIN_TOP = read_table('zones/carnival-night/assets/tables/events-story.json', 'PIN_AT', tuple, 2)
# word_6228E & word_62520: the native camera's top-left ranges that arm CNZ2A & CNZ2B (Check_CameraInRange)
ARM_2A = read_table('zones/carnival-night/assets/tables/events-story.json', 'ARM_2A', dict, 2)
ARM_2B = read_table('zones/carnival-night/assets/tables/events-story.json', 'ARM_2B', dict, 2)
# CNZ2_ScreenEvent's Camera_min_Y_pos: $580 while sonic is left of $940 (the old arena), written left of $4600 only
SCREEN_TOP, SCREEN_TOP_X, SCREEN_EVENT_X = 0x580, 0x940, 0x4600
# word_624D0: each lights step lasts its entry + 1 ticks, bright (Pal_CNZFlash+0) then dark (+$40) in turn
FLASH_STEPS = read_table('zones/carnival-night/assets/tables/events-story.json', 'FLASH_STEPS', list, 6)
# loc_65CAC: the fg column's chunks, each (row, original, written)
LAYOUT_2B = read_table('zones/carnival-night/assets/tables/events-story.json', 'LAYOUT_2B', list, 4)
LAYOUT_COLUMN, ACT2_WIDTH = 0x8E, 152
# the music waits: loc_85D70's 2 s to mus_Knuckles (2A), Obj_Song_Fade_Transition's 90 ticks (2B) &
# Obj_Song_Fade_ToLevelMusic's 2 s back to mus_CNZ2
MUSIC_2A, MUSIC_2B, MUSIC_BACK = 121, 90, 120
# the part's own scalars (NOTES.md#story): the music wait & its track, the flash (on, step, wait, restore), the 2A pin
# (on, x & y locked, the camera's side at the arm), 2B's forced walk (1 right, -1 left, sampleInput) & layout write
SCALARS = ['cnz_music_wait', 'cnz_music_next', 'cnz_flash', 'cnz_flash_index', 'cnz_flash_wait', 'cnz_flash_restore',
           'cnz_pin', 'cnz_pin_x', 'cnz_pin_y', 'cnz_pin_below', 'cnz_pin_right', 'cnz_story_input',
           'cnz_knux_layout', 's3k_shake_timed', 's3k_shake_offset']


# the story's rows by number (1-based) in a row table (the objects' rows or the receipt's), as kinds/act2_story.py
# builds them: each knuckles row is followed by its own rows (2A's wall, 2B's two tubes)
def story_rows(rows):
    found = {}
    for n, row in enumerate(rows, 1):
        kind, subtype = row['kind'], row.get('subtype')
        if kind == KNUX:
            found['knux2a' if subtype == KNUX_2A else 'knux2b'] = n
        elif kind == BUTTON:
            found['button2a' if subtype == 4 else 'button2b'] = n
        elif kind == WATER_BUTTON:
            found['waterButton'] = n
    if 'knux2a' in found:
        found['wall'] = found['knux2a'] + 1
    if 'knux2b' in found:
        found['tubes'] = [found['knux2b'] + 1, found['knux2b'] + 2]
    return found


def _music(wait, track):
    return [*MUSIC_FADE(), V.cnz_music_wait.set(wait), V.cnz_music_next.set(track)]


# loc_62480 started: 2A's runs the tick knuckles presses (the play tail's flash follows the cutscene), the drain
# button's (subtype $FF) from the tick after its contact & ends w/ Pal_CNZ+$20 (lit)
def flash_start(*, drain=False):
    return [V.cnz_flash.set(1), V.cnz_flash_index.set(0), V.cnz_flash_wait.set(0), V.cnz_flash_restore.set(1 if drain else 0)]


# loc_65C78: the shake, Mean_water_level at the camera's top + $100, the target $350, the drain armed, sfx_Geyser &
# the lights' flash
def _press_2a():
    return [V.s3k_shake_timed.set(0x14), mean_water_jump(0x100), water_target(0x350), V.cnz_drain_armed.set(1),
            broadcast('sfx_geyser'), *flash_start()]


def _layout_item(row):
    return row * ACT2_WIDTH + LAYOUT_COLUMN + 1


# loc_65CAC's layout bytes (collision & the terrain stampers both read act2_layout), or w/ undo the originals back;
# world.py's band key takes cnz_layout_epoch
def layout_2b(undo=False):
    return [
        *(replace('act2_layout', _layout_item(row), add(0, before if undo else after)) for row, before, after in LAYOUT_2B),
        V.cnz_knux_layout.set(0 if undo else 1), V.cnz_layout_epoch.change(1),
    ]


# the shake & the two Obj_CNZVacuumTube loc_65CAC allocates (kinds/act2_story.py's reserved rows)
def _press_2b(tubes):
    return [V.s3k_shake_timed.set(0x14), *layout_2b(), *([put('active', 1, n) for n in tubes])]


# the 2A wall child (loc_62458) lives while knuckles does
def _wall(rows, on):
    return [put('active', on, rows['wall'])] if 'wall' in rows else []


# CutsceneKnux_CNZ2A (word_6228E, the source's 320x224 camera mapped onto the view by its centre); routine 2's
# loc_85CA4 is an await on the pin (cnz_pin_x & _y) & its 2 s; the hops bset & the landing bclr the flip
# (row flip 1 is render_flags bit 0 set, -1 clear) & the third floor contact lands him (word_623DA)
def cnz2a(rows, half):
    row = rows.get('knux2a')
    exit_bounds = [V.s3k_cam_min_x.set(half), V.s3k_cam_ease.set(1), V.cnz_pin.set(0), V.cnz_pin_x.set(0)]
    return {
        'act': 2, 'row': row, 'centreX': cx, 'centreY': cy,
        # a death reloads the level, so every respawn starts it over (kinds/act2_story.py)
        'restart': lambda: ~V.s3k_cutscene.eq(-1),
        'steps': [
            {'move': 'arm', **ARM_2A,
             'then': [*_music(MUSIC_2A, 'knuckles'), V.cnz_line2.set(1), *_wall(rows, 1), *pin_start()]},
            {'move': 'await', 'ready': (V.s3k_cutscene_ticks > MUSIC_2A - 1) & V.cnz_pin_x & V.cnz_pin_y,
             'then': [V.cnz_pin.set(0)], 'pose': 'taunt'},
            {'move': 'wait', 'ticks': 0x40, 'pose': 'taunt',
             'then': [put('flip', 1, row), put('vx', 0x140 / 256, row), put('vy', 6, row)]},
            {'move': 'jump', 'bounces': read_table('zones/carnival-night/assets/tables/events-story.json', 'CNZ2A_BOUNCES', list, 2),
             'then': [put('flip', -1, row)], 'pose': 'jump'},
            {'move': 'wait', 'ticks': 0x40, 'pose': 'laugh',
             'then': [put('flip', 1, row), put('vx', 4, row), put('vy', 6, row)]},
            # loc_623FE: ChildObjDat_66568 eases the bounds back (hydrocity's s3k_cam_ease adaptation), line 2 back
            {'move': 'leave', 'fall': True, 'pose': 'jump',
             'then': [*exit_bounds, *_wall(rows, 0), V.cnz_line2.set(0), *_music(MUSIC_BACK, '')]},
        ],
    }


# CutsceneKnux_CNZ2B (word_62520): the lock (Ctrl_1_locked, logical 0) ends boost & air moves (s3air), the walk
# right to $4760 once sonic is airborne past $4728, loc_62080's hop & one bounce onto the button, the laugh, the run
# off the view, then forced left until he is $160 under the camera's top
def cnz2b(rows):
    row = rows.get('knux2b')
    lock = [
        V.s3k_ctrl_locked.set(1), call('s3k_cancel_air_moves'), V.boost_active.set(0), V.s3k_boost_direction.set(0),
        V.cnz_line2.set(1), *_music(MUSIC_2B, 'knuckles'),
    ]
    stop = [V.cnz_story_input.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0)]
    return {
        'act': 2, 'row': row, 'centreX': cx, 'centreY': cy,
        'restart': lambda: ~V.s3k_cutscene.eq(-1),
        'steps': [
            {'move': 'arm', **ARM_2B, 'then': lock},
            {'move': 'await', 'ready': ~(V.player_x < 0x4728) & ~V.grounded, 'pose': 'stand'},
            {'move': 'await', 'ready': ~(V.player_x < 0x4760), 'then': stop, 'otherwise': [V.cnz_story_input.set(1)],
             'pose': 'stand'},
            {'move': 'wait', 'ticks': 0x20, 'pose': 'stand', 'then': [put('vx', -1, row), put('vy', 4, row)]},
            {'move': 'jump', 'pose': 'jump'},
            {'move': 'wait', 'ticks': 0x80, 'pose': 'laugh'},
            {'move': 'leave', 'dx': 4, 'pose': 'run', 'then': [V.cnz_line2.set(0), *_music(MUSIC_BACK, '')]},
            {'move': 'await', 'ready': get('y', row) < V.camera_native_y - 0xF0,
             'then': [V.s3k_ctrl_locked.set(0), V.cnz_story_input.set(0)], 'otherwise': [V.cnz_story_input.set(-1)]},
        ],
    }


# both scripts in table order (engine/objects/cutscene_knuckles.py numbers 2B's states after 2A's)
def story_scripts(rows, half):
    return [cnz2a(rows, half), cnz2b(rows)]


# Obj_CutsceneButton (loc_65C04): knuckles' centre within [-$18, $18) of the button (Check_InMyRange, word_65C48)
# presses it once. the capture shows both presses a tick after his move enters the box, so the button runs ahead of
# his move (its slot before his), here before the cutscene tick in place of the script's button (engine/objects/cutscene_knuckles.py)
def button_presses(rows):
    presses = []
    first, second = read_table('zones/carnival-night/assets/tables/events-story.json', 'BUTTON_AT', tuple, 2)
    for knux, button, (x, y), press in [('knux2a', 'button2a', first, _press_2a),
                                        ('knux2b', 'button2b', second, lambda: _press_2b(rows['tubes']))]:
        if knux not in rows or button not in rows:
            continue
        at = rows[knux]
        inside = all_(get('active', at) > 0, get('frame', rows[button]).eq(0), ~(get('x', at) < x - 0x18),
                      get('x', at) < x + 0x18, ~(get('y', at) > y + 0x18), get('y', at) > y - 0x18)
        presses.append(when(inside, [put('frame', 1, rows[button]), *press()]))
    return presses


# a playable knuckles gets no cutscene (CutsceneKnux_CNZ2A & _CNZ2B delete themselves for him), but he runs sonic's
# route, which needs the buttons: each one's effects run on the tick the native camera would have armed its cutscene
# detail: zones/carnival-night/docs/NOTES.md#story
def knuckles_buttons(rows):
    presses = []
    for button, arm, press in [('button2a', ARM_2A, _press_2a), ('button2b', ARM_2B, lambda: _press_2b(rows['tubes']))]:
        if button not in rows:
            continue
        (x0, x1), (y0, y1) = arm['x'], arm['y']
        armed = all_(get('frame', rows[button]).eq(0), ~(V.camera_native_x < cx(x0)), ~(V.camera_native_x > cx(x1)),
                     ~(V.camera_native_y < cy(y1)), ~(V.camera_native_y > cy(y0)))
        presses.append(when(armed, [put('frame', 1, rows[button]), *press()]))
    return presses


# the pin's centre for this view: the native one w/ the right edge on the native screen's
def _pin_x(half):
    return PIN_LEFT + 320 - half


# Check_CameraInRange keeps whether the native camera sat below & right of the pin for loc_85CA4
def pin_start():
    return [V.cnz_pin.set(1), V.cnz_pin_x.set(0), V.cnz_pin_y.set(0),
            V.cnz_pin_below.set(add(0, V.camera_native_y < cy(PIN_TOP))),
            V.cnz_pin_right.set(add(0, V.camera_native_x > cx(PIN_LEFT)))]


# loc_85CA4 from the tick after the arm, on the native camera: y, a camera at or above the pin ratchets the top bound
# down w/ it until it gets there, one below waits until within $60; x, the left (or right) bound follows it until it
# reaches the pin, then min = max at the view's pin (the drawn camera eases there)
def _pin(half):
    pin_x = _pin_x(half)
    lock_y = [V.s3k_cam_max_y.set(cy(PIN_TOP)), V.s3k_cam_min_y.set(cy(PIN_TOP)), V.cnz_pin_y.set(1)]
    lock_x = [V.s3k_cam_min_x.set(pin_x), V.s3k_cam_max_x.set(pin_x), V.cnz_pin_x.set(1)]
    return when(V.cnz_pin.eq(1), [
        when(~V.cnz_pin_y, [when(V.cnz_pin_below, [
            when(~(V.camera_native_y < cy(PIN_TOP + 0x60)), lock_y),
        ], else_=[when(~(V.camera_native_y > cy(PIN_TOP)), lock_y, else_=[V.s3k_cam_max_y.set(V.camera_native_y)])])]),
        when(~V.cnz_pin_x, [when(V.cnz_pin_right, [
            when(~(V.camera_native_x > cx(PIN_LEFT)), lock_x, else_=[V.s3k_cam_max_x.set(V.camera_native_x)]),
        ], else_=[when(~(V.camera_native_x < cx(PIN_LEFT)), lock_x,
                       else_=[V.s3k_cam_min_x.set(V.camera_native_x)])])]),
    ])


# Player_LevelBound under the pin, as s3air's Character.CheckAgainstMoveBorders holds him in its wider locked area:
# 16 px inside the view's left edge & 24 inside its right ($1E28, the rom's own right) from the x lock to the exit
def _pin_box(half):
    pin_x = _pin_x(half)
    return when(V.cnz_pin_x.eq(1), level_bound(pin_x - half + 16, pin_x + half - 24))


# loc_62480 & sub_624AE: each step writes Pal_CNZFlash+0 (bright) or +$40 (dark) into lines 3-4 & waits its
# word_624D0 entry + 1 ticks; past the sixth the drain's restores Pal_CNZ+$20 & 2A's leaves the dark set. the objects'
# palette set follows the lights (objects.py paletteSets)
def _flash():
    step = [
        *(when(V.cnz_flash_index.eq(k), [V.cnz_flash_wait.set(wait)]) for k, wait in enumerate(FLASH_STEPS)),
        V.cnz_lights.set(1 + V.cnz_flash_index % 2), V.cnz_flash_index.change(1),
    ]
    done = [when(V.cnz_flash_restore, [V.cnz_lights.set(0)]), V.cnz_flash.set(0)]
    return when(V.cnz_flash, [
        V.cnz_flash_wait.change(-1),
        when(V.cnz_flash_wait < 0, [
            when(V.cnz_flash_index < len(FLASH_STEPS), step, else_=done), V.obj_palette_set.set(V.cnz_lights),
        ]),
    ])


# the top bound CNZ2_ScreenEvent holds this tick: $580 while sonic is left of $940 (the old arena), else the act's
# own. a bounds ease (events.py easeTargets) eases the top to it too, so it never holds $580 against the event
def screen_top():
    return -180 - (-180 - cy(SCREEN_TOP)) * (V.player_x < SCREEN_TOP_X)


# CNZ2_ScreenEvent: Camera_min_Y_pos by sonic's side of $940, written whenever it differs & left of $4600 only, so it
# overrides the 2A pin's top bound as the rom's does
def _screen_event():
    return when(V.player_x < SCREEN_EVENT_X, [V.s3k_cam_max_y.set(screen_top())])


# Obj_Song_Fade_Transition's & Obj_Song_Fade_ToLevelMusic's wait, then the next track ('' the act's)
def _music_tick():
    return when(V.cnz_music_wait > 0, [
        V.cnz_music_wait.change(-1), when(V.cnz_music_wait.eq(0), [V.s3k_music_override.set(V.cnz_music_next)]),
    ])


# ShakeScreen_Setup's timed shake (engine/world/shake.py's, w/o the continuous one no story object asks for): the offset
# moves only the drawn camera (view_shake)
def _shake_tick():
    return when(V.s3k_dead > 0, [V.s3k_shake_offset.set(0)], else_=[
        when(V.s3k_shake_timed > 0, [
            V.s3k_shake_timed.change(-1), V.s3k_shake_offset.set(L.s3k_shake_array[V.s3k_shake_timed + 1]),
        ], else_=[V.s3k_shake_offset.set(0)]),
    ])


# every stage start (either act's, so no act 2 state reaches an act 1 start) & respawn starts lit w/ line 2 as
# Pal_CNZ, the water flags clear (clearRAM _unkFA80), the flash, music wait & its pending fade, pin, forced walk &
# shake off, the 2B layout bytes back & the objects' palette set lit
def story_reset():
    return [
        V.cnz_lights.set(0), V.cnz_line2.set(0), V.cnz_water_cork.set(0), V.cnz_drain_armed.set(0),
        V.cnz_flash.set(0),
        when((V.cnz_music_wait > 0) & V.s3k_music_override.eq('fade'), [V.s3k_music_override.set('')]),
        V.cnz_music_wait.set(0), V.cnz_pin.set(0), V.cnz_pin_x.set(0), V.cnz_story_input.set(0),
        V.s3k_shake_timed.set(0), V.s3k_shake_offset.set(0), V.obj_palette_set.set(0),
        when(V.cnz_knux_layout, layout_2b(undo=True)),
    ]


def _procedures(c):
    if not c['has'](2):
        return []
    half = c['view']['halfWidth']
    return [
        procedure('cnz_story_before', [_music_tick(), _pin(half), _pin_box(half)]),
        procedure('cnz_story_after', [_flash(), _screen_event()]),
        procedure('cnz_shake_tick', [_shake_tick()]),
    ]


# the music wait & pin run before the cutscene (loc_85CA4 from the tick after the arm), then the buttons
# (kinds/act2_story.py's cnz_story_press), the flash after it (2A's loc_62480 runs the tick knuckles presses) & then
# CNZ2_ScreenEvent
def _play_tail(c):
    if not c['has'](2):
        return []
    cutscenes = [call('cnz_story_before'), call('cnz_story_press'), call('s3k_cutscene_tick')]
    # a playable knuckles has only the buttons' effects (kinds/act2_story.py's cnz_knux_buttons)
    if characters_live(c['view']):
        cutscenes = [when(V.s3k_char.eq(CHAR['knuckles']), [call('cnz_knux_buttons')], else_=cutscenes)]
    return for_act(c['acts'], 2, [*cutscenes, call('cnz_story_after')])


# CNZ2_ScreenEvent adds Screen_shake_offset to Camera_Y_pos_copy (engine/world/shake.py view_shake)
def _view_shake(c):
    if not c['has'](2):
        return []
    return [when(V.opt_shake, [V.s3k_shake_y.change(0 - V.s3k_shake_offset), V.camera_y.change(0 - V.s3k_shake_offset)])]


# 2B's loc_6256C & loc_6261A write Ctrl_1_logical under Ctrl_1_locked, which sonic reads next tick (index.py's
# physics sampleInput, as angel island's END_INPUT)
def story_input(acts):
    if 2 not in acts:
        return {}
    return {'sampleInput': [when(~V.cnz_story_input.eq(0), [V.input_axis.set(V.cnz_story_input)])]}


# the part's game fields (game.py PARTS)
story_game = {
    'stageState': lambda c: {id: 0 for id in SCALARS} | {'cnz_music_next': ''} if c['has'](2) else {},
    'gameProcedures': _procedures,
    'playTail': _play_tail,
    'cameraTick': lambda c: for_act(c['acts'], 2, [call('cnz_shake_tick')]) if c['has'](2) else [],
    'viewShake': _view_shake,
    # * a stage start, not act 2's load: a quit from act 2 would else carry the forced walk, lights & shake into act 1
    'stageStart': lambda c: story_reset() if c['has'](2) else [],
}


# the press tests the solid's stander: loc_65D8C frames 0, or 1 while sonic stands; a stander w/ the drain armed
# (_unkFAA3) sets the target $A58, sfx_Geyser & the flash that ends lit
def water_button_contact(on_kind):
    standing = V.obj_standing.eq(V.obj_i)
    return on_kind(WATER_BUTTON, [
        put('frame', add(0, standing)),
        when(standing & V.cnz_drain_armed, [
            V.cnz_drain_armed.set(0), water_target(0xA58), broadcast('sfx_geyser'), *flash_start(drain=True),
        ]),
    ])


# loc_65D46: the first tick a flagged cork floor (range 1) is broken (loc_2A5F8, its row inactive) w/ _unkFAA2 clear
# sets it & the target $958
def cork_water(corks):
    broken = any_(*(get('active', n).eq(0) for n in corks))
    return [when(all_(V.cnz_water_cork.eq(0), broken), [V.cnz_water_cork.set(1), water_target(0x958)])] if corks else []
