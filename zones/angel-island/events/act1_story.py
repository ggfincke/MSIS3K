# zones/angel-island/events/act1_story.py
# angel island's act 1 story family: the scripted fire breath encounter (Obj_AIZMinibossCutscene, $90)

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx
from engine.core.blocks import V, add, append, broadcast, call, change, list_, procedure, replace, scalar, set_, until, when
from engine.core.blocks import item as list_item
from engine.objects.rows import all_, any_, get, put
from zones.angel_island.bosses.fire_breath import (BOSS_FLAG, ENCOUNTER_KIND, ENCOUNTER_T0, FIRE_REQUEST, FIRST_ARM, boss_piece, hide_body,
                                     jet_frame, part_x, part_y, parts_on, place_parts, show_body, start_blasts)
from zones.angel_island.objects.common import PIECE_ROW, PIECE_STATE, level_frame, rows_of
from zones.angel_island.bosses.encounter_timeline import ARMS, encounter_timeline
from zones.angel_island.objects.native_draw import NATIVE_PART, NATIVE_PART_ROW

# Obj_AIZMinibossCutscene, the green map's scripted encounter that starts the fire
owns = [0x90]
_T = encounter_timeline()
_EVENTS = _T['events']
# T0 is the first tick the camera reaches $2F10 (loc_6852C); sonic's x there is $2FB0 ($A0 into the screen), which the
# wider view's camera, stopped at the map's end (game.py cameraLock), never reaches, so the encounter reads him
LOCK_X = 0x2f10
TRIGGER_X = cx(LOCK_X)
# Load_Sprites brings the body at $3020 in once its window, $280 past the camera's 128 px column, passes it: the tick
# after the camera's $2E00, when loc_68508 sets Boss_flag
LOAD_X = cx(0x2e00)


# an arm's last tick off its idle frame 3 (-1 when it never leaves it)
def _last_moving(frames):
    return max((t for t, frame in enumerate(frames) if frame != 3), default=-1)


# the body's native y from its first drawn tick to the fire, & each arm's frame from the swing (frame 3 before & after)
Y_FROM, ARM_FROM = _EVENTS['shown'], _EVENTS['swing']
ARM_TO = max(_last_moving(frames) for frames in _T['armFrame']) + 1
# loc_68DFA's six craft: x from the camera's left (word_68E48), y (word_68E54), the speed in 8.8 that is also the wait
# (word_68E60) & the frame (byte_68E78)
CRAFT = read_table('zones/angel-island/assets/tables/events-act1_story.json', 'CRAFT', list, 6)
# sub_68ED4's word_68F28: a B bomb's hang at its drop by arm
B_HANG = read_table('zones/angel-island/assets/tables/events-act1_story.json', 'B_HANG', list, 3)
S = PIECE_STATE
# Obj_AIZTransitionFloor's place & SolidObjectTop's half width & height
FLOOR = read_table('zones/angel-island/assets/tables/events-act1_story.json', 'FLOOR', dict, 4)


def _init_row(row, o, act=None, **_):
    if o['id'] == 0x90:
        row.update(priority=0x200, visible=0)


def _declarations_after_springs(c):
    if not c['has'](1):
        return []
    return [
        scalar('aiz_floor_row'), scalar('aiz_floor_visible'),
        list_('aiz_encounter_y', _T['bodyY'][Y_FROM:_EVENTS['fire'] + 1]),
        *[list_('aiz_encounter_arm_' + str(a), _T['armFrame'][a][ARM_FROM:ARM_TO + 1]) for a in range(len(ARMS))],
    ]


# the joinFamilies descriptor (engine/objects/runtime.py FAMILY_FIELDS only): the encounter's row keeps ObjDat_AIZMiniboss's
# priority $200 & starts hidden (the source draws nothing until the descent); it moves once a tick by row number in
# aiz_encounter_motion, and boss.py's aiz_boss_contacts takes its hits
family = {
    'kinds': {0x90: ENCOUNTER_KIND},
    'retained': lambda row, rows=None: row['kind'] == ENCOUNTER_KIND,
    'initRow': _init_row,
    'declarationsAfterSprings': _declarations_after_springs,
    'afterWindow': lambda c: for_act(c['acts'], 1, [call('aiz_encounter_motion'), call('aiz_transition_floor')]) if c['has'](1) else [],
}
# the native draw policy: the encounter's row draws the miniboss (boss.py's palette kinds & parts)
draw = {'drawAlias': {ENCOUNTER_KIND: 'aiz-miniboss'}}


# no alternate-character row in this family
def exclude(*_):
    return None


player_poses = {'names': []}


# the encounter's procedure & reset for boss.py create_aiz_boss, scripted by encounter_timeline.py at t = level frame
# - T0 (aiz_boss_t); its 96 hits only flash line 2. adaptation: the craft & bombs are screen-placed in the source, so
# they take the wide view's scale around its centre
def encounter(c):
    view = c['view']
    rows = rows_of(c, ENCOUNTER_KIND) if c['has'](1) else []
    row = rows[0] if rows else 0
    if not row:
        return {'row': 0, 'reset': [], 'procedures': []}
    sx, sy, t = view['halfWidth'] * 2 / 320, view['height'] / 224, V.aiz_boss_t

    # a screen x from the native screen's left, or a native y, at the view's scale around its centre
    def screen_x(x):
        return add(V.camera_x, (x - 0xa0) * sx)

    def screen_y(y):
        return V.camera_y - (y + V.camera_y) * sy

    # loc_6853A: the lock (Camera_min_X = Camera_max_X = $2F10, which Player_LevelBound holds sonic inside; the wider view
    # itself stops at the map's end short of it, game.py cameraLock), cmd_FadeOut, Pal_AIZMiniboss & the six craft, each
    # unseen through its wait & then flying right
    lock = [
        set_(ENCOUNTER_T0, level_frame() - 1), put('state', 1, row),
        V.obj_boss_hp.set(0x60), V.obj_boss_started.set(1), broadcast('boss_music_fade'),
        # the lock owns the bounds from here, so the hollow tree's restore timer (traversal_a) ends unspent
        # detail: zones/angel-island/docs/NOTES.md#act1_story.lock
        *[put('timer', 0, tree) for tree in rows_of(c, 'hollow-tree')],
        V.s3k_cam_min_x.set(cx(LOCK_X)), V.s3k_cam_max_x.set(cx(LOCK_X)),
        V.aiz_boss_hit.set(0), V.aiz_boss_touch.set(0), V.aiz_boss_jet.set(0), V.aiz_boss_row.set(row), set_(NATIVE_PART_ROW, row),
        parts_on(0),
        *[boss_piece(c, state=S['boss-craft'], frame=frame, x=screen_x(x), y=screen_y(y), vx=speed / 256 * sx, hold=speed + 2,
                     visible=0, lifetime=_EVENTS['deleted'] + 8) for x, y, speed, frame in CRAFT],
    ]

    # loc_687B6: an arm's launch: its flash (loc_6880A) & a bomb (A loc_68844, B loc_68C96) at the arm + (0, 4), w/
    # sfx_Projectile; the bomb carries its drop's screen column & a B bomb's hang
    def launch(arm, type, column):
        part = FIRST_ARM + arm
        x, y = part_x(row, part), part_y(row, part) - 4
        return [
            *boss_piece(c, state=S['launch-flash'], frame=7, x=x, y=y, cooldown=18, parent=part, lifetime=32),
            *boss_piece(c, state=S['bomb-rise'], frame=0xc, x=x, y=y, cooldown=0x61,
                        origin=[screen_x(column), B_HANG[arm] + 1 if type == 'B' else 0], lifetime=320),
            broadcast('sfx_projectile'),
        ]

    script = [
        V.aiz_boss_t.set(level_frame() - V[ENCOUNTER_T0]),
        # sub_6859C: mus_Miniboss as the descent starts; the body & its children draw from the next tick
        when(t.eq(_EVENTS['descent']), [broadcast('boss_music_start')]),
        when(t.eq(_EVENTS['shown']), show_body(row)),
        # the descent & swing, then loc_68690's 4 px a tick to the right
        when(t > _EVENTS['fire'], [put('x', get('x', row) + 4, row)], else_=[
            when(~(t < Y_FROM), [put('y', 0 - list_item('aiz_encounter_y', t - Y_FROM + 1), row)]),
        ]),
        when(get('visible', row) > 0, [
            place_parts(row), jet_frame(),
            [when(all_(~(t < ARM_FROM), ~(t > ARM_TO)), [
                replace(NATIVE_PART['frame'], FIRST_ARM + a, list_item('aiz_encounter_arm_' + str(a), t - ARM_FROM + 1)),
            ]) for a in range(len(ARMS))],
        ]),
        [when(t.eq(launch_entry['t']), launch(launch_entry['arm'], launch_entry['type'], launch_entry['column']))
         for launch_entry in _T['launches']],
        # loc_6862E: Obj_BossExplosionSpecial at the screen's centre, its first explosion after Obj_Wait's 2 + 1 ticks
        when(t.eq(_EVENTS['explosions']), start_blasts(count=39, wait=2, x=V.camera_x, y=V.camera_y, range_=0x80)),
        # loc_68646: Pal_AIZMiniboss again (the hit colour goes), cmd_FadeOut, the fly-away untouchable (loc_68690 draws
        # w/o touching), & Events_fg_5 starts the fire, whose timer in game.py restores the music at loc_686A2
        # adaptation: the body stops taking hits on this tick, not the next, so a hit here cannot leave line 2 mid-flash
        when(t.eq(_EVENTS['fire']), [
            set_(FIRE_REQUEST, 1), V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
            V.obj_boss_started.set(0), V.aiz_boss_hit.set(0), V.aiz_boss_touch.set(0), put('cooldown', 0, row),
        ]),
        # loc_686A2: Go_Delete_Sprite_2 (the body, its parts & the craft go)
        when(t.eq(_EVENTS['deleted']), [
            hide_body(row), put('state', 2, row), set_(NATIVE_PART_ROW, 0),
            *[when(get('state', n).eq(S['boss-craft']), [put('active', 0, n)]) for n in rows_of(c, 'aiz-piece')],
        ]),
    ]
    # Obj_AIZTransitionFloor, which AIZ1BGE_FireTransition allocates at bg y $190 (game.py's fire step 3): the first
    # free aiz-piece slot (none: no floor, aiz_floor_row -1) as an unseen platform, joined here as the window already
    # listed this tick's; it holds sonic on y $390 until the swap's objects_reset, a respawn or the pool reusing it
    floor_row, pool = V.aiz_floor_row, rows_of(c, 'aiz-piece')
    # the slot goes back w/ the pool row's own box, no platform & the visibility its last piece left (aiz_floor_visible;
    # sums keep the numbers the row lists hold)
    release = [put('is_platform', add(0, 0), floor_row), put('width', add(PIECE_ROW['width'], 0), floor_row),
               put('top', add(PIECE_ROW['top'], 0), floor_row)]
    floor_end = [when(floor_row > 0, [*release, put('visible', V.aiz_floor_visible, floor_row)]), V.aiz_floor_row.set(0)]
    floor_fields = [['state', S['transition-floor']], ['x', FLOOR['x']], ['y', -FLOOR['y']], ['width', FLOOR['width']],
                    ['top', FLOOR['top']], ['flip', 1], ['frame', 0], ['timer', 0], ['range', 0], ['cooldown', 0], ['vx', 0],
                    ['vy', 0], ['dx', 0], ['dy', 0], ['visible', 0], ['active', 1], ['is_platform', 1]]
    floor = [
        when(all_(V.aiz_fire.eq(3), floor_row.eq(0)), [
            V.aiz_floor_row.set(pool[0]),
            until(any_(floor_row > pool[-1], get('active', floor_row).eq(0)), [change('aiz_floor_row', 1)]),
            when(floor_row > pool[-1], [V.aiz_floor_row.set(-1)], else_=[
                V.aiz_floor_visible.set(get('visible', floor_row)),
                *[put(name, value, floor_row) for name, value in floor_fields],
                append('obj_platforms', floor_row),
            ]),
        ]),
        when(all_(floor_row > 0, ~get('state', floor_row).eq(S['transition-floor'])), [*release, V.aiz_floor_row.set(-1)]),
    ] if pool else []
    motion = [
        when(get('state', row).eq(0), [
            when(all_(V[BOSS_FLAG].eq(0), ~(V.camera_native_x < LOAD_X)), [set_(BOSS_FLAG, 1)]),
            when(all_(get('active', row) > 0, ~(V.player_x < TRIGGER_X), V.s3k_dead.eq(0)), lock),
        ], else_=[when(get('state', row).eq(1), script)]),
    ]
    return {
        'row': row,
        # a level restart reloads act 1's encounter waiting (game.py cameraReset zeroes T0 & the fire's request); the floor
        # ends w/ any reset, the swap's included
        'reset': [for_act(c['acts'], 1, [
            *[put(name, 0, row) for name in ['state', 'visible', 'cooldown', 'is_target']],
            put('x', get('home_x', row), row), put('y', get('home_y', row), row),
        ]), *floor_end],
        'procedures': [procedure('aiz_encounter_motion', motion), procedure('aiz_transition_floor', floor)],
    }
