# zones/marble-garden/events/story.py
# the act clear, end sign, hidden monitors, act 1 -> act 2 switch & act 2 events (quakes, chunk rewrites, rising floor)

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import V, add, broadcast, call, floor, list_, procedure, repeat, replace, scalar, when
from engine.objects.end_sign import act_switch, end_sign, hidden_monitors
from engine.game import act_bounds, bound_left, bound_right, level_bound
from engine.objects.rows import all_, any_, get, item, put
from zones.marble_garden.bosses.miniboss import ARENA_Y
from zones.marble_garden.manifest import manifest


# Obj_HiddenMonitor: a monitor row w/ range 1 waits inactive & unseen until the landed sign reveals it; its state is 0
# waiting, 1 popping out, 2 inert (the sign landed outside its window), 3 a plain monitor
def _hidden_monitor():
    return get('kind').eq('monitor') & get('range').eq(1)


# MGZ1BGE_Transition subtracts ($2E00, $600) from everything in world coordinates (manifest.json actShift); scratch y
# points up
SHIFT_X, SHIFT_Y = manifest['actShift']['x'], manifest['actShift']['y']
# the miniboss arena's camera y (boss.py ARENA_Y: Camera_max_Y $E10) after the shift
ARENA_Y_SHIFTED = ARENA_Y + SHIFT_Y

# the miniboss's end sign w/ the hidden monitors: while it falls a popped monitor rises & settles, and its landing
# reveals one or sends the others inert
monitors = hidden_monitors(rows=lambda c: c['z']['hiddenMonitorRows'], window_gate=False)
sign = end_sign(prefix='mgz', sign_x=lambda c: get('x', c['z']['minibossRow']), shift=[SHIFT_X, SHIFT_Y],
                falling=monitors['falling'], landed=monitors['landed'])


# the quake's two chunks (catalog act2.quake.chunks) & their own level words (act 2's decoded chunk words, 64 a chunk),
# which a reset or respawn puts back (MGZ2_ChunkEventReset writes the $5C reset images instead, whose solidity differs)
def _chunk_words(quake, tiles):
    return [tiles[chunk * 64 + k] for chunk in quake['chunks'] for k in range(64)]


# a chunk's first word in act2_chunk_tiles & its mgz2_chunk_art item
def _tile_base(chunk):
    return chunk * 64 + 1


def _art_item(chunk):
    return chunk + 1


# both chunks' 64 words from a tile list at two 1-based bases (a step's images, or the level's own)
def _write_chunks(chunks, source, base_a, base_b):
    chunk_a, chunk_b = chunks
    return [V.mgz_chunk_j.set(0), repeat(64, [
        replace('act2_chunk_tiles', _tile_base(chunk_a) + V.mgz_chunk_j, item(source, base_a + V.mgz_chunk_j)),
        replace('act2_chunk_tiles', _tile_base(chunk_b) + V.mgz_chunk_j, item(source, base_b + V.mgz_chunk_j)),
        V.mgz_chunk_j.change(1),
    ])]


# the reset images draw as the level's own chunks, so a reset points both art items back at them
def _identity_art(chunks):
    chunk_a, chunk_b = chunks
    return [replace('mgz2_chunk_art', _art_item(chunk_a), chunk_a), replace('mgz2_chunk_art', _art_item(chunk_b), chunk_b)]


def _restore_chunks(chunks):
    return [_write_chunks(chunks, 'mgz2_quake_level', 1, 65), *_identity_art(chunks)]


# MGZ2_QuakeEventArray: the player rectangle (native x & y), the camera's max Y & the x bound (max X for site 1, min X
# for 2 & 3)
QUAKE_SITES = read_table('zones/marble-garden/assets/tables/events-story.json', 'QUAKE_SITES', list, 3)
# MGZ2_BGEventTrigger's, MGZ2_BackgroundInit's & Obj_MGZ2BGMoveSonic's thresholds (native) & the rise a tick
BG = read_table('zones/marble-garden/assets/tables/events-story.json', 'BG', dict, 12)
# the scalars every reset or respawn zeroes: the quake & chunk events, the rising floor & the act 2 background
EVENT_SCALARS = [
    'mgz_quake', 'mgz_quake_done_1', 'mgz_quake_done_2', 'mgz_quake_done_3', 'mgz_quake_shake', 'mgz_quake_lock',
    'mgz_quake_site', 'mgz_quake_ease', 'mgz_quake_min_y', 'mgz_chunk', 'mgz_chunk_step', 'mgz_chunk_timer',
    'mgz_bg_rise', 'mgz_bg_acc', 'mgz_bg_fast', 'mgz_bg_delta', 'mgz_bg_floor_on', 'mgz2_bg_mode', 'mgz2_bg_offset',
    'mgz2_bg_fly_x', 'mgz2_bg_drift_stop',
]


def _init_row(row, o, act=None, **_):
    if o['id'] == 128:
        row.update({'range': 1, 'active': 0, 'visible': 0})


# the level restart also clears Object_RAM & Object_respawn_table (loc_1B6CA): the end sign & its stub go (the sign's
# own respawn tail) and act 1's hidden monitors wait hidden again, for the reloaded miniboss's next defeat (boss.py
# s3k_boss_reset)
def _respawn_tail(c):
    return [call('mgz_events_reset'), sign['objects']['respawnTail'](c),
            for_act(c['acts'], 1, monitors['reset'](c))]


# the story family (objects.py concatenates the families per field): hidden monitors (id 128) are range-1 monitor rows
# that start & reload inactive & unseen (neither targets nor solids) until the landed sign reveals them; the end sign
# is engine/objects/end_sign.py's in act 1 art, and the 4 bg-floor tail rows stand in for act 2's mode 8 bg collision
story = {
    'kinds': {128: 'monitor'},
    'solidKinds': ['bg-floor'],
    'initRow': _init_row,
    'homeResets': lambda c: when(_hidden_monitor(), [put('active', 0), put('visible', 0)]),
    # the quake chunks, the camera locks & the rising floor return to the original level on a reset or respawn
    'resetTail': lambda c: call('mgz_events_reset'),
    'respawnTail': _respawn_tail,
    # the end sign (10) & its stub (11)
    'spawnEffectTail': lambda c: sign['objects']['spawnEffectTail'](c),
    'projectileTail': lambda c: sign['objects']['projectileTail'](c),
    'proceduresAfterEffects': lambda c: sign['objects']['proceduresAfterEffects'](c),
}


# the objects descriptor's `story` slot: the event reset, the quake's chunk step & the rising floor's boxes, from the
# catalog's act 2 quake & rising floor and act 2's decoded chunk words
def create_mgz_story(c):
    has, acts, view, z, catalog, decoded = c['has'], c['acts'], c['view'], c['z'], c['catalog'], c['decoded']
    half = view['halfWidth']
    declarations = []
    # a reset ends any shake & its mute, as the original's level restart clears Screen_shake_flag, and its drawn offset
    # (a number, as mgz_shake_tick writes it)
    shake_reset = [V.s3k_shake_hold.set(0), V.s3k_shake_timed.set(0), V.s3k_shake_offset.set(add(0, 0)),
                   V.s3k_shake_mute.set(0)]
    if not has(2):
        return {'declarations': declarations, 'procedures': [procedure('mgz_events_reset', shake_reset)]}
    quake, bg_floor = catalog['act2']['quake'], catalog['act2']['bgFloor']
    chunks = quake['chunks']
    chunk_a, chunk_b = chunks
    rows, boxes = z['bgFloorRows'], bg_floor['boxes']
    if len(rows) != 4 or any(n != rows[0] + k for k, n in enumerate(rows)):
        raise ValueError('Marble Garden bg-floor rows must be 4 consecutive tail rows')
    if any(k and box['left'] != boxes[k - 1]['right'] for k, box in enumerate(boxes)):
        raise ValueError('Marble Garden rising floor boxes must be contiguous')
    if any(len(image['tiles']) != 64 for image in quake['images']) or len(quake['steps']) != 23:
        raise ValueError('Marble Garden quake images must be 23 steps of 64-word images')
    declarations += [
        # the quake (0 check, 1-3 armed at site k, 4-6 its continuation), the sites done, the quake's continuous shake,
        # the player bound while the robotnik holds the screen, the site whose robotnik it is, the release ease's count &
        # the camera's min Y ease (Events_fg_2)
        *map(scalar, ['mgz_quake', 'mgz_quake_done_1', 'mgz_quake_done_2', 'mgz_quake_done_3', 'mgz_quake_shake',
                      'mgz_quake_lock', 'mgz_quake_site', 'mgz_quake_ease', 'mgz_quake_min_y']),
        # the chunk event (0 check, 1-3 running site k, 4 waiting for the reset, 5 idle), its step (d0 / 4), its 7-tick
        # timer, the step's images & the copy loop's word
        *map(scalar, ['mgz_chunk', 'mgz_chunk_step', 'mgz_chunk_timer', 'mgz_chunk_a', 'mgz_chunk_b', 'mgz_chunk_j']),
        # the rising floor's object (0 none, 1 waiting for sonic, 2 rising), its 16.16 accumulator, the 1 px rise ($39),
        # the rise this tick, the boxes switched on, a box & the first of the four, a camera bound moved by an event, and
        # sonic's native y
        *map(scalar, ['mgz_bg_rise', 'mgz_bg_acc', 'mgz_bg_fast', 'mgz_bg_delta', 'mgz_bg_floor_on', 'mgz_bg_box',
                      'mgz_bg_first', 'mgz_bounds_moved', 'mgz_ny']),
        list_('mgz2_quake_tiles', [word for image in quake['images'] for word in image['tiles']]),
        list_('mgz2_quake_step_a', [step[0] for step in quake['steps']]),
        list_('mgz2_quake_step_b', [step[1] for step in quake['steps']]),
        list_('mgz2_quake_level', _chunk_words(quake, decoded['act2']['collision']['tiles'])),
        list_('mgz2_floor_x', [(box['left'] + box['right']) / 2 for box in boxes]),
        list_('mgz2_floor_w', [(box['right'] - box['left']) / 2 for box in boxes]),
        list_('mgz2_floor_h', [(box['bottom'] - box['top']) / 2 for box in boxes]),
        list_('mgz2_floor_mid', [(box['top'] + box['bottom']) / 2 for box in boxes]),
    ]
    floor_off = [[put('active', 0, n), put('dx', 0, n), put('dy', 0, n)] for n in rows]
    bounds, x, ny = act_bounds(half), V.player_x, 0 - V.player_y

    # the original restarts the level on a death, so a reset or respawn starts every act 2 event over: the chunks, the
    # bounds (& the camera clamped to them), the quake flags & the bg, which MGZ2_BackgroundInit re-derives from sonic's
    # place: mode 8 (risen past risenX, else waiting to rise) or mode $C w/ the clouds stopped
    # * this reset owns the shake & the mgz2_bg_* scalars, boss2.py's mgz_boss2_reset the drill handshake & the collapse
    events_reset = procedure('mgz_events_reset', [
        *shake_reset, *_restore_chunks(chunks),
        [V[id].set(0) for id in EVENT_SCALARS],
        floor_off,
        for_act(acts, 2, [
            when(V.mgz_bounds_moved, [bounds['minX'], bounds['maxX'], bounds['minY'], bounds['maxY'], call('camera_reset')]),
            when(~(ny < BG['top']) & ~(x < BG['left']), [
                V.mgz2_bg_mode.set(8),
                when(x < BG['risenX'], [V.mgz_bg_rise.set(1)], else_=[V.mgz2_bg_offset.set(BG['end'])]),
            ], else_=[
                when(~(ny < BG['frozenTop']) & ~(x < BG['frozen']), [
                    V.mgz2_bg_mode.set(0xc), V.mgz2_bg_offset.set(BG['end']), V.mgz2_bg_drift_stop.set(1),
                ]),
            ]),
        ]),
        V.mgz_bounds_moved.set(0),
    ])
    # MGZ2_ModifyChunk: step mgz_chunk_step's two images over the quake's chunks, and their art through mgz2_chunk_art
    # (image k draws as synthetic chunk id syntheticChunkBase + k)
    quake_step = procedure('mgz_quake_step', [
        V.mgz_chunk_a.set(item('mgz2_quake_step_a', V.mgz_chunk_step + 1)),
        V.mgz_chunk_b.set(item('mgz2_quake_step_b', V.mgz_chunk_step + 1)),
        replace('mgz2_chunk_art', _art_item(chunk_a), quake['syntheticChunkBase'] + V.mgz_chunk_a),
        replace('mgz2_chunk_art', _art_item(chunk_b), quake['syntheticChunkBase'] + V.mgz_chunk_b),
        _write_chunks(chunks, 'mgz2_quake_tiles', V.mgz_chunk_a * 64 + 1, V.mgz_chunk_b * 64 + 1),
        V.mgz_chunk_step.change(1),
    ])
    # Background_collision_flag: in mode 8 the four boxes nearest sonic (the one under him, its neighbours & the next on
    # his nearer side) stand where the background plane's floor is, top = box top - mgz2_bg_offset (native); box b keeps
    # row (b - 1) mod 4, so the box under sonic never changes rows; out of mode 8 they switch off
    # * the row tick recomputes dx & dy before the standing carry reads them, so the rise carries sonic itself (as
    # Obj_MGZ2BGMoveSonic does); dy here only feeds this tick's landing test
    last_first = len(boxes) - 3
    floor_tick = procedure('mgz_bg_floor_tick', [
        when(V.mgz2_bg_mode.eq(8), [
            V.mgz_bg_floor_on.set(1), V.mgz_bg_box.set(1),
            [when(~(V.player_x < box['left']), [V.mgz_bg_box.set(k + 2)]) for k, box in enumerate(boxes[1:])],
            V.mgz_bg_first.set(V.mgz_bg_box - 1 - (V.player_x < item('mgz2_floor_x', V.mgz_bg_box))),
            when(V.mgz_bg_first < 1, [V.mgz_bg_first.set(1)]),
            when(V.mgz_bg_first > last_first, [V.mgz_bg_first.set(last_first)]),
            repeat(4, [
                V.mgz_bg_box.set(rows[0] + (V.mgz_bg_first - 1) % 4),
                put('x', item('mgz2_floor_x', V.mgz_bg_first), V.mgz_bg_box),
                put('y', V.mgz2_bg_offset - item('mgz2_floor_mid', V.mgz_bg_first), V.mgz_bg_box),
                put('width', item('mgz2_floor_w', V.mgz_bg_first), V.mgz_bg_box),
                put('top', item('mgz2_floor_h', V.mgz_bg_first), V.mgz_bg_box),
                put('dx', 0, V.mgz_bg_box), put('dy', V.mgz_bg_delta, V.mgz_bg_box), put('active', 1, V.mgz_bg_box),
                V.mgz_bg_first.change(1),
            ]),
        ], else_=[V.mgz_bg_floor_on.set(0), floor_off]),
    ])
    return {'declarations': declarations, 'procedures': [events_reset, quake_step, floor_tick]}


# the act 2 events after the player & water tick: MGZ2SE_Normal runs the quake & chunk events until the end boss's
# collapse starts, and MGZ2_BGEventTrigger & Obj_MGZ2BGMoveSonic run in modes 0, 8 & $C (never the boss's fly mode)
# * playTail calls it only in act 2 ticks; the quake & chunk phases also wait out the collapse (calm)
def _events(c):
    half, quake = c['view']['halfWidth'], c['catalog']['act2']['quake']
    x, ny = V.player_x, V.mgz_ny

    def in_x(span):
        lo, hi = span
        return ~(x < lo) & (x < hi)

    def in_y(span):
        lo, hi = span
        return ~(ny < lo) & (ny < hi)

    calm = V.mgz_collapse.eq(0)
    bounds = act_bounds(half)
    moved = V.mgz_bounds_moved.set(1)
    # loc_3CD66: a retreat before the lock gives back the act's bounds
    revert = [bounds['minY'], bounds['minX'], bounds['maxX'], V.mgz_quake.set(0)]

    # the lock: the screen holds at the bound, the continuous shake starts & the robotnik comes (boss2.py's drill
    # request); the done flag a previous site's robotnik left clears w/ the request, so only this robotnik releases it
    def lock(k):
        return [
            V.s3k_cam_min_x.set(V.s3k_cam_max_x) if k == 1 else V.s3k_cam_max_x.set(V.s3k_cam_min_x),
            V['mgz_quake_done_' + str(k)].set(1), V.mgz_quake.set(k + 3), V.mgz_quake_shake.set(1),
            V.mgz_quake_lock.set(1), V.mgz_quake_site.set(k), V.mgz_quake_ease.set(0), V.mgz_drill_request.set(k),
            V.mgz_drill_done.set(0),
        ]

    # MGZ2_QuakeEvent2 (loc_515B4): once the camera sits at its max Y, its min Y (scratch max y) holds there & Events_fg_2
    # is set; a retreat sets min Y $1DF first
    hold = when(V.camera_native_y.eq(V.s3k_cam_min_y) & ~V.s3k_cam_max_y.eq(V.s3k_cam_min_y), [
        V.s3k_cam_max_y.set(V.s3k_cam_min_y), V.mgz_quake_min_y.set(1), moved,
    ])
    mode = V.mgz2_bg_mode

    # MGZ2_QuakeEventCheck's arming of site i: the camera's max Y & the x bound
    def arm_site(i, site):
        armed = all_(~V['mgz_quake_done_' + str(i + 1)], V.mgz_quake.eq(0), in_x(site['x']), in_y(site['y']))
        bound = V.s3k_cam_min_x.set(cx(site['bound'])) if i else V.s3k_cam_max_x.set(cx(site['bound']))
        return when(armed, [V.mgz_quake.set(i + 1), moved, V.s3k_cam_min_y.set(cy(site['maxY'])), bound])

    # MGZ2_ChunkEventCheck's start of site i (site 1 only under a continuous shake)
    def start_chunks(i, site):
        shaking = [] if i else [V.s3k_shake_hold > 0]
        started = all_(V.mgz_chunk.eq(0), in_x(site['playerX']), in_y(site['playerY']), *shaking)
        return when(started, [V.mgz_chunk.set(i + 1), V.mgz_chunk_step.set(0), V.mgz_chunk_timer.set(0)])

    reset_images = _write_chunks(quake['chunks'], 'mgz2_quake_tiles', quake['reset'][0] * 64 + 1,
                                 quake['reset'][1] * 64 + 1)
    return [
        V.mgz_ny.set(0 - V.player_y),
        # MGZ2_QuakeEvent: while Events_fg_2 is positive the camera's min Y eases back to the act's top 2 px a tick, held
        # while it is $1E0 (quake 2's hold) or at the top (act_bounds' -180); a negative one (the drill's exit) waits out
        # the art queue, taken here as the exit tick
        when(all_(calm, V.mgz_quake_min_y > 0), [when(~V.s3k_cam_max_y.eq(-180) & ~V.s3k_cam_max_y.eq(cy(0x1e0)), [
            V.s3k_cam_max_y.change(2),
            when(~(V.s3k_cam_max_y < -180), [bounds['maxY'], V.mgz_quake_min_y.set(0)]),
        ])]),
        when(V.mgz_quake_min_y < 0, [V.mgz_quake_min_y.set(1)]),
        # MGZ2_QuakeEventCheck: entering a site's rectangle sets the camera's max Y & its x bound (site 1 forces right,
        # 2 & 3 left); each site fires once
        when(all_(calm, V.mgz_quake.eq(0), any_(*(in_x(site['x']) for site in QUAKE_SITES))), [
            [arm_site(i, site) for i, site in enumerate(QUAKE_SITES)],
        ]),
        when(all_(calm, V.mgz_quake > 0), [
            # MGZ2_QuakeEvent1-3: the lock once the camera reaches the bound, or the revert on a retreat
            when(V.mgz_quake.eq(1), [when(x < 0x780, revert, else_=[
                when(~(V.camera_native_x < V.s3k_cam_max_x), lock(1)),
            ])]),
            when(V.mgz_quake.eq(2), [when(~(x < 0x3200), [V.s3k_cam_max_y.set(cy(0x1df)), *revert], else_=[
                hold, when(~(V.camera_native_x > V.s3k_cam_min_x), lock(2)),
            ])]),
            when(V.mgz_quake.eq(3), [when(~(x < 0x3480), revert, else_=[
                when(~(V.camera_native_x > V.s3k_cam_min_x), lock(3)),
            ])]),
            # MGZ2_QuakeEvent1-3Cont: the camera's max Y opens (site 2 also its right edge) once sonic moves on
            when(V.mgz_quake.eq(4), [when(~(x < 0x980), [bounds['minY'], V.mgz_quake.set(0)])]),
            when(V.mgz_quake.eq(5), [when((ny < 0x100) & ~(x < 0x2f80), [
                bounds['maxX'], bounds['minY'], V.mgz_quake.set(0),
            ])]),
            when(V.mgz_quake.eq(6), [when(x < 0x3200, [bounds['minY'], V.mgz_quake.set(0)])]),
        ]),
        when(all_(calm, V.mgz_quake_lock | (V.mgz_quake_ease > 0)), [
            # loc_4A04A: the robotnik gone (boss2.py's mgz_drill_done), Child6_IncLevX eases max X back to $6000 (site 1)
            # or Child6_DecLevX min X to 0 (sites 2 & 3), by the whole part of a speed gaining $4000 a tick
            when(V.mgz_quake_lock & V.mgz_drill_done.eq(1), [V.mgz_quake_lock.set(0), V.mgz_quake_ease.set(1)]),
            when(V.mgz_quake_ease > 0, [
                when(V.mgz_quake_site.eq(1), [
                    V.s3k_cam_max_x.change(floor(V.mgz_quake_ease / 4)),
                    when(~(V.s3k_cam_max_x < V.s3k_width_px - half), [bounds['maxX'], V.mgz_quake_ease.set(-1)]),
                ], else_=[
                    V.s3k_cam_min_x.change(0 - floor(V.mgz_quake_ease / 4)),
                    when(~(V.s3k_cam_min_x > half), [bounds['minX'], V.mgz_quake_ease.set(-1)]),
                ]),
                V.mgz_quake_ease.change(1),
            ]),
            # Sonic_LevelBound while the robotnik holds the screen: the original screen's left edge + $10 & + $128
            when(V.mgz_quake_lock, level_bound(bound_left(), bound_right())),
        ]),
        # MGZ2_ScreenEvent: while Events_fg_0 (mgz_quake_shake) is set the continuous shake (ScreenShakeArray2) is held
        # each tick, after the objects, so a trigger platform finishing its move does not end it
        when(all_(calm, V.mgz_quake_shake), [V.s3k_shake_hold.set(1)]),
        # MGZ2_ChunkEventCheck: a site's rectangle (site 1 only under a continuous shake) starts its 23 steps
        when(all_(calm, V.mgz_chunk.eq(0), any_(*(in_x(site['playerX']) for site in quake['sites']))), [
            [start_chunks(i, site) for i, site in enumerate(quake['sites'])],
        ]),
        when(all_(calm, V.mgz_chunk > 0, V.mgz_chunk < 5), [
            # MGZ2_ChunkEvent1 & 2_3: a step every 7 ticks from the first; the tick after the last, site 1 stops the
            # shake & frees min X (then waits for the reset), sites 2 & 3 free max X (then idle) & leave the quake's
            # shake on until the rising floor's crash
            when(V.mgz_chunk < 4, [
                when(~(V.mgz_chunk_step < len(quake['steps'])), [
                    when(V.mgz_chunk.eq(1), [
                        V.mgz_quake_shake.set(0), V.s3k_shake_hold.set(0), bounds['minX'], V.mgz_chunk.set(4),
                    ], else_=[bounds['maxX'], V.mgz_chunk.set(5)]),
                ], else_=[
                    V.mgz_chunk_timer.change(-1),
                    when(V.mgz_chunk_timer < 0, [V.mgz_chunk_timer.set(quake['stepTicks'] - 1), call('mgz_quake_step')]),
                ]),
            ], else_=[
                # MGZ2_ChunkEventReset: past x $2A00 both chunks take the $5C entry's reset images (their art the
                # level's own, their solidity not quite: resetSolidityDiffers) & the check re-arms
                when(~(x < 0x2a00), [reset_images, *_identity_art(quake['chunks']), V.mgz_chunk.set(0)]),
            ]),
        ]),
        when(all_(calm, mode.eq(8)), [
            # MGZ2_BGEventTrigger in mode 8: above top right of frozen -> $C (the clouds stop); back between top
            # & bottom left of left -> 0
            when(ny < BG['top'], [
                when(~(x < BG['frozen']), [V.mgz2_bg_mode.set(0xc), V.mgz2_bg_drift_stop.set(1)]),
            ], else_=[
                when((ny < BG['bottom']) & (x < BG['left']), [V.mgz2_bg_mode.set(0)]),
            ]),
            # Obj_MGZ2BGMoveSonic waits in mode 8 (it deletes itself in another) for sonic below waitY right of waitX,
            # then locks the camera's min X & starts rising the same tick
            V.mgz_bg_delta.set(0),
            when(V.mgz_bg_rise.eq(1), [when(mode.eq(8), [
                when((ny > BG['waitY']) & (x > BG['waitX']), [
                    V.mgz_bg_rise.set(2), moved, V.s3k_cam_min_x.set(V.camera_native_x),
                ]),
            ], else_=[V.mgz_bg_rise.set(0)])]),
        ]),
        # once rising it ignores the mode: the offset gains BG's speed a tick, 1 px a tick once sonic passes fastX,
        # moving sonic's y by the whole pixels it rose; at its end sfx_Crash & a $E-tick timed shake end it
        when(all_(calm, V.mgz_bg_rise.eq(2)), [
            when(~(V.mgz2_bg_offset < BG['end']), [
                V.mgz_bg_rise.set(0), V.mgz_bg_delta.set(0), broadcast('sfx_crash'), V.mgz_quake_shake.set(0),
                V.s3k_shake_timed.set(0xe),
            ], else_=[
                when(V.mgz_bg_fast, [V.mgz_bg_delta.set(1)], else_=[
                    when(~(x < BG['fastX']), [V.mgz_bg_fast.set(1)]),
                    V.mgz_bg_acc.change(BG['speed']), V.mgz_bg_delta.set(floor(V.mgz_bg_acc) - V.mgz2_bg_offset),
                ]),
                V.mgz2_bg_offset.change(V.mgz_bg_delta), V.player_y.change(V.mgz_bg_delta),
            ]),
        ]),
        when(all_(calm, mode.eq(8)), [call('mgz_bg_floor_tick')]),
        # MGZ2_BGEventTrigger in mode 0: between top & bottom right of left -> 8 (offset 0 & a waiting object), and in
        # mode $C: below top right of back -> 8
        when(all_(calm, mode.eq(0), in_y([BG['top'], BG['bottom']]), ~(x < BG['left'])), [
            V.mgz2_bg_mode.set(8), V.mgz2_bg_offset.set(0), V.mgz_bg_rise.set(1), V.mgz_bg_acc.set(0),
            V.mgz_bg_fast.set(0),
        ]),
        when(all_(calm, mode.eq(0xc), ~(ny < BG['top']), ~(x < BG['back'])), [V.mgz2_bg_mode.set(8)]),
        # the boxes switch off once the mode leaves 8 (a rise already started carries on)
        when(V.mgz_bg_floor_on & ~mode.eq(8), [call('mgz_bg_floor_tick')]),
    ]


# MGZ1BGE_Transition & loc_2CFD4: act 2 loads under the arena, the world moves by (-$2E00, -$600) & the in-level card
# restarts the clock & rings (Obj_EndSignControlAwaitStart). adaptation: the swap waits for the results, as hydrocity's
# does, w/ the wider view held at act 2's left edge, where _transition_tail's pan took act 1's camera
# * objects_reset (in mgz_act_switch_objects) clears the switches, the boss flags, the background & the shake; act
# 1's boss reset does not run in act 2, so the camera lock clears here
def _after_results_start(c):
    if not c['both']:
        return []
    half = c['half']
    return [act_switch(
        prefix='mgz', shift=[SHIFT_X, SHIFT_Y], free=True,
        keep=[V.s3k_boss_camera_lock.set(0)],
        then=[V.s3k_cam_min_x.set(half), V.s3k_cam_max_x.set(half), V.s3k_cam_min_y.set(ARENA_Y_SHIFTED),
              V.s3k_cam_max_y.set(ARENA_Y_SHIFTED)],
    )]


# Obj_EndSignControlDoStart: the card holds 120 ticks, then Change_Act2Sizes eases the bounds out; Sonic_LevelBound
# keeps sonic in loc_51268's shifted [16, 296] meanwhile, not the view-clamped camera's [176, 456]
# detail: zones/marble-garden/docs/NOTES.md#_transition_tail
def _transition_tail(c):
    if not c['both']:
        return []
    pan_x = c['half'] - SHIFT_X
    return [for_act(c['acts'], 1, [when(V.s3k_transition_state.eq(2) & V.s3k_transition_lock.eq(1), [
        when(V.s3k_boss_camera_lock, [
            V.s3k_boss_camera_lock.set(0), V.s3k_cam_min_x.set(V.camera_x), V.s3k_cam_min_y.set(ARENA_Y),
            V.s3k_cam_max_y.set(ARENA_Y),
        ]),
        when(V.s3k_cam_min_x < pan_x, [
            V.s3k_cam_min_x.change(2), when(V.s3k_cam_min_x > pan_x, [V.s3k_cam_min_x.set(pan_x)]),
        ]),
        V.s3k_cam_max_x.set(V.s3k_cam_min_x),
    ])]), when(V.s3k_transition_state.eq(3), [
        *level_bound(cx(0) - 0x90, cx(0) + 0x88),
        when(V.s3k_transition_ticks > 120, [
            V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0), V.s3k_cam_ease.set(1),
        ]),
    ])]


# the story's game fragments (game.py merges them): the act clear, the sign, the act switch & the act 2 events
story_game = {
    # MGZ2_QuakeEvent, MGZ2_ChunkEvent & MGZ2_BGEventTrigger after the player moves; act 1 has no events, so an act 1
    # build keeps the shell w/ one harmless statement
    'gameProcedures': lambda c: [
        procedure('mgz_events_tick', _events(c) if c['has'](2) else [V.s3k_shake_hold.change(0)]),
    ],
    'playTail': lambda c: for_act(c['acts'], 2, [call('mgz_events_tick')]),
    # world.py's terrain animation clock restarts w/ the stage clock (begin_stage & the act switch load an act first)
    'loadExtra': lambda c, act: V.mgz_anim_ticks.set(0),
    # the miniboss's defeat (act 1) fades the music & waits for the sign, whose face starts the results; act 2's capsule
    # goes straight to the results, and act 1's results switch to act 2 in a build holding both
    **sign['game'],
    'afterResultsStart': _after_results_start,
    'transitionTail': _transition_tail,
}
