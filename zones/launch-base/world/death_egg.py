# zones/launch-base/world/death_egg.py
# advance the launch and platform fall in source camera coordinates

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, broadcast, call, clipping, declare, floor, list_, procedure, receive, repeat, until, when
from engine.core.fence import stamper
from engine.world.shake import SCREEN_SHAKE_ARRAY2
from engine.world.terrain import active, art_list, sprite


# LBZ2_DeathEggDeform's band runs; bit 15 marks a band w/ one scroll word per line
DEFORM_RUNS = read_table('zones/launch-base/assets/tables/world-death_egg.json', 'DEFORM_RUNS', tuple, 24)
CLOUD_OFFSETS = read_table('zones/launch-base/assets/tables/world-death_egg.json', 'CLOUD_OFFSETS', tuple, 13)


# the screen event latches belong to the stage so objects can signal before the camera tick
EFFECTS = {'sfx_egg_rise_loud': 'death-egg-rise-loud'}
SHARED = ('lbz_ship_rise', 'lbz_ship_dy', 'lbz_egg_detach', 'lbz_egg_camera_rise')
FIELDS = ('swapped', 'rumble', 'shake', 'lock', 'cam_x', 'cam_y', 'copy_x', 'copy_y', 'delay',
          'ship_rate', 'bg_rate', 'ship_scroll', 'bg_scroll', 'old_ship', 'old_bg', 'depth', 'scaled',
          'top', 'page', 'wrapped', 'equilibrium', 'vint', 'window_row', 'window', 'platform', 'erased',
          'index', 'count', 'belts', 'bank_a', 'bank_b', 'phase', 'lower_bank', 'upper_bank', 'water_side', 'previous_equilibrium', 'boarded',
          'saved_min_x', 'saved_max_x', 'saved_min_y', 'saved_max_y')
NORMAL_RUNS = read_table('zones/launch-base/assets/tables/world-death_egg.json', 'NORMAL_RUNS', tuple, 18)
PLATFORM_CELLS = read_table('zones/launch-base/assets/tables/world-death_egg.json', 'PLATFORM_CELLS', tuple, 6)
WINDOW_LEFT, WINDOW_TOP = read_table('zones/launch-base/assets/tables/world-death_egg.json', 'WINDOW_AT', tuple, 2)


def egg(name):
    return V['lbz_egg_' + name]


def _act(c, body):
    return for_act(c['acts'], 2, body) if c['has'](2) else []


def _stage_state(c):
    return dict.fromkeys((*SHARED, *('lbz_egg_' + n for n in FIELDS)), 0) if c['has'](2) else {}


def _swap_words(bank):
    index = egg('index')
    save = bank == 'alternate'
    return [
        L.lbz_egg_original.clear() if save else [], index.set(1),
        repeat(L.lbz_egg_alternate.length, [
            L.lbz_egg_original.append(L.act2_chunk_tiles[index]) if save else [],
            L.act2_chunk_tiles.replace(index, L['lbz_egg_' + bank][index]), index.change(1),
        ]),
        [] if save else L.lbz_egg_original.clear(),
    ]


def _layout_index(row, column):
    return V.s3k_width_chunks * row + column + 1


def _erase_platform():
    return [L.act2_layout.replace(_layout_index(row, col), 0) for row, col in PLATFORM_CELLS]


def _reload():
    return [
        when(egg('swapped'), _swap_words('original')),
        when(egg('erased'), [L.act2_layout.replace(_layout_index(r, c), L.lbz_egg_saved_cells[i])
                             for i, (r, c) in enumerate(PLATFORM_CELLS, 1)]),
        [V[name].set(0) for name in SHARED], [egg(n).set(0) for n in FIELDS], V.lbz2_bg_mode.set(0),
        L.lbz_egg_hscroll.clear(), repeat(241, [L.lbz_egg_hscroll.append(0)]),
    ]


def _launch():
    return [
        [egg('saved_' + bound).set(V['s3k_cam_' + bound]) for bound in ('min_x', 'max_x', 'min_y', 'max_y')],
        V.lbz_ship_rise.set(0), V.lbz2_bg_mode.set(12), egg('lock').set(1), egg('rumble').set(1),
        egg('delay').set(60), egg('ship_rate').set(0x1E00), egg('bg_rate').set(0x6200),
        V.s3k_cam_max_x.set(WINDOW_LEFT + 160), V.s3k_cam_min_y.set(-WINDOW_TOP - 112),
    ]


def _accelerate():
    return when(egg('ship_rate') > 0, [egg('ship_rate').change(-256)], else_=[
        when(egg('bg_rate') > -0x18000, [egg('bg_rate').change(-256)]),
    ])


def _advance_flight():
    x, y = egg('cam_x'), egg('cam_y')
    ship, bg = egg('ship_scroll'), egg('bg_scroll')
    ship_delta = floor(ship / 65536) - egg('old_ship')
    return [
        when(egg('lock'), [
            when(~((floor(V.player_x) - x) % 65536 < 160), [x.set((floor(V.player_x) - 160) % 65536)]),
            when(~(x < WINDOW_LEFT) | ~(y < WINDOW_TOP), [egg('lock').set(0)]),
        ]),
        when(egg('delay') > 0, [egg('delay').change(-1)], else_=[
            when(~(x < WINDOW_LEFT), [V.s3k_cam_min_x.set(V.s3k_cam_max_x)]),
            when(~(y < WINDOW_TOP), [V.s3k_cam_max_y.set(V.s3k_cam_min_y)]),
            egg('old_ship').set(floor(ship / 65536)), egg('old_bg').set(floor(bg / 65536)),
            ship.change(egg('ship_rate')), when(egg('lock'), [
                bg.change(0x2200), V.lbz_ship_dy.set(0 - ship_delta), y.change(ship_delta),
            ], else_=[bg.change(egg('bg_rate'))]),
            V.lbz_water_dy.set(ship_delta + floor(bg / 65536) - egg('old_bg')),
        ]),
    ]


def _vertical():
    depth, scaled, top = egg('depth'), egg('scaled'), egg('top')
    return [
        depth.set((egg('copy_y') - 0x5F0 - floor(egg('ship_scroll') / 65536)
                   - floor(egg('bg_scroll') / 65536) + 32768) % 65536 - 32768),
        scaled.set(floor(depth * 27 / 64)),
        top.set(scaled + 0x2C0 - egg('page') + egg('shake')),
        when(top < 0, [egg('wrapped').set(1)]),
        when(egg('page').eq(0) & top.eq(256), [egg('page').set(256)]),
        when(egg('wrapped'), [top.set(top % 256)]),
        egg('equilibrium').set(scaled - depth),
        when((V.lbz2_bg_mode > 0) & ((egg('bg_rate') < 0) | (scaled < depth)), [egg('equilibrium').set(32767)]),
    ]


def _window_vblank():
    row, vint = egg('window_row'), egg('vint')
    # each of the 28 tile rows captures the current five chunks spanning the circular 64-column name table
    capture = [L.lbz_egg_window_cells.replace(row * 5 + col + 1, L.act2_layout[
        _layout_index(floor((WINDOW_TOP + row * 8) / 128), WINDOW_LEFT // 128 + col)])
        for col in range(5)]
    return when(vint.eq(16), [
        capture, row.change(-1), when(row < 0, [vint.set(20)]),
    ], else_=[when(vint.eq(20), [egg('window').set(1), vint.set(0)], else_=[
        when(vint.eq(24), [vint.set(28)], else_=[
            when(vint.eq(28), [vint.set(0), egg('window').set(0)]),
        ]),
    ])])


def _detach_tick():
    return [
        when(egg('vint').eq(0) & (V.stage_ticks % 4).eq(0), [
            when(egg('platform') < 40, [egg('platform').change(1)], else_=[
                egg('platform').set(0), egg('vint').set(24), egg('erased').set(1), V.lbz2_bg_mode.set(20),
                [L.lbz_egg_saved_cells.replace(i, L.act2_layout[_layout_index(r, c)])
                 for i, (r, c) in enumerate(PLATFORM_CELLS, 1)],
                _erase_platform(),
            ]),
        ]),
        _accelerate(),
    ]


# normal uses 0 here instead of LBZ2BGE_Normal's 8. launch, detach & fall keep 12, 16 & 20
def _phase_tick():
    return when(V.lbz2_bg_mode.eq(12), [
        when(egg('rumble') & (V.stage_ticks % 16).eq(1), [broadcast('sfx_egg_rise_loud')]),
        when(V.lbz_egg_detach, [
            _accelerate(), when(egg('bg_rate') < 0, [
                V.lbz_egg_detach.set(0), V.lbz2_bg_mode.set(16), egg('vint').set(16), egg('window_row').set(27),
            ]),
        ]),
    ], else_=[when(V.lbz2_bg_mode.eq(16), _detach_tick(), else_=[
        when(V.lbz2_bg_mode.eq(20) & ~V.lbz_egg_camera_rise, [_accelerate()]),
    ])])


def _water_art():
    level, side = egg('equilibrium'), egg('water_side')
    lower, upper = egg('lower_bank'), egg('upper_bank')
    return [
        when(~level.eq(egg('previous_equilibrium')) & (level > -65) & (level < 65), [
            when(level.eq(0), [lower.set(0), upper.set(0), side.set(1)], else_=[
                when(level < 0, [lower.set(level), when(~side.eq(0), [upper.set(0)]), side.set(0)], else_=[
                    upper.set(level), when(~(side < 0), [lower.set(0)]), side.set(-1),
                ]),
            ]),
        ]),
        egg('previous_equilibrium').set(level),
    ]


def _screen_tick():
    x, y = egg('cam_x'), egg('cam_y')
    rise = V.lbz2_bg_mode.eq(20) & V.lbz_egg_camera_rise
    return [
        V.lbz_ship_dy.set(0), V.lbz_water_dy.set(0), when(V.lbz_ship_riding, [egg('boarded').set(1)]),
        when(~egg('lock'), [x.set(floor(V.camera_native_x - 160)), y.set(floor(0 - V.camera_native_y - 112))]),
        when(~egg('swapped') & ~(x < 0x3BC0) & ~(y < 0x500), [
            call('lbz_egg_install_bank'), egg('swapped').set(1), egg('phase').set(-1),
            egg('lower_bank').set(65), egg('upper_bank').set(65),
            egg('water_side').set(V.lbz_water_bank.eq(0) - (V.lbz_water_bank > 0)),
        ]),
        when(V.lbz2_bg_mode.eq(0) & V.lbz_ship_rise, _launch()),
        when(egg('swapped') | (V.lbz2_bg_mode > 0), [
            egg('shake').set(0),
            when(egg('rumble') & V.s3k_dead.eq(0) & V.opt_shake, [
                egg('shake').set(L.lbz_egg_shakes[V.stage_ticks % 64 + 1]),
            ]),
            _window_vblank(), egg('copy_x').set(x), egg('copy_y').set(y), _phase_tick(),
            when(rise, [egg('lock').set(1), y.change(-2)], else_=[
                when((V.lbz2_bg_mode > 0) & V.s3k_dead.eq(0), [call('lbz_egg_move_screen')]),
                call('lbz_egg_deform_height'), _water_art(),
                when(~egg('boarded'), [
                    egg('phase').set((floor(x * 7 / 16) - floor(x / 2)) % 16),
                    when((V.stage_ticks % 4).eq(0), [egg('belts').set(1 + floor(V.stage_ticks / 4) % 16)]),
                    when((V.stage_ticks % 8).eq(0), [
                        egg('bank_a').set(1 + floor(V.stage_ticks / 8) % 4),
                        egg('bank_b').set(1 + floor(V.stage_ticks / 8) % 6),
                    ]),
                ]),
                when(V.lbz2_bg_mode > 0, [call('lbz_egg_flight_scroll')], else_=[call('lbz_egg_normal_scroll')]),
            ]),
            when(V.lbz2_bg_mode > 0, [
                V.camera_native_x.set(x + 160), V.camera_native_y.set(0 - y - 112),
                V.camera_x.set(egg('copy_x') + 160), V.camera_y.set(0 - egg('copy_y') - 112),
                V.s3k_camera_follow_y.set(V.camera_y),
            ]),
        ], else_=[egg('previous_equilibrium').set(floor((y - 0x5F0) * 27 / 64) - (y - 0x5F0))]),
    ]


def _scroll_loop(count, *body):
    index = egg('index')
    return [index.set(0), repeat(count, [*body, index.change(1)])]


def _cloud_words(base):
    x = egg('copy_x')
    return [L.lbz_egg_hscroll.replace(base + offset // 2 + 1,
            floor((i + 1) * (x / 64 + V.lbz2_bg_drift)) % 65536) for i, offset in enumerate(CLOUD_OFFSETS)]


def _flight_scroll():
    i, x, water = egg('index'), egg('copy_x'), egg('equilibrium')
    words = L.lbz_egg_hscroll
    wave = L.lbz_egg_waves[96 + floor(V.stage_ticks / 4) % 64 - i]
    return [
        _scroll_loop(64, words.replace(86 - i, floor(x * (512 - 7 * i) / 512))),
        # at zero the native remap underflows; the following fill overwrites its entire visible result
        when((water > 0) & (water < 64), [
            _scroll_loop(water, words.replace(23 + i, words[23 + L.lbz_egg_water[(64 - water) * 64 + i + 1]])),
        ]),
        when(water < 96, [_scroll_loop(96 - water, words.replace(118 - i, floor(x / 16)))]),
        _cloud_words(6), _scroll_loop(8, words.replace(i + 1, words[i + 9])),
        _scroll_loop(3, words.replace(20 + i, floor(x * (2 + i) / 32))),
        egg('count').set((95 - water) % 65536 + 1), when(egg('count') > 96, [egg('count').set(96)]),
        _scroll_loop(egg('count'), words.replace(118 - i, (words[118 - i] + wave) % 65536)),
    ]


def _normal_ramp():
    i, x, water = egg('index'), egg('copy_x'), egg('equilibrium')
    words = L.lbz_egg_hscroll
    ramp = floor(x * (512 - 7 * i) / 512)
    return when(~water.eq(0), [
        when(~(water > -64), [_scroll_loop(64, words.replace(16 + i, ramp))], else_=[
            _scroll_loop(64, words.replace(143 - i, ramp)),
            when(water < 64, [
                when(water < 0, [
                    _scroll_loop(0 - water, words.replace(79 - i,
                                 words[80 + L.lbz_egg_water[(64 + water) * 64 + i + 1]])),
                ], else_=[
                    _scroll_loop(water, words.replace(80 + i, words[80 + L.lbz_egg_water[(64 - water) * 64 + i + 1]])),
                ]),
            ]),
        ]),
    ])


def _normal_scroll():
    i, x, water, count = egg('index'), egg('copy_x'), egg('equilibrium'), egg('count')
    words = L.lbz_egg_hscroll
    start = 239
    bottom = []
    for n, length in read_table('zones/launch-base/assets/tables/world-death_egg.json', 'NORMAL_BOTTOM_BANDS', tuple, 5):
        bottom += _scroll_loop(length, words.replace(start - i, floor(x * n / 16)))
        start -= length
    return [
        _normal_ramp(), words.replace(241, floor(x / 2)), words.replace(240, floor(x * 7 / 16)), bottom,
        count.set(64 - water), when(count > 64, [count.set(64)]),
        when(count > 0, [_scroll_loop(count, words.replace(143 - i, floor(x / 16)))]),
        _cloud_words(0), words.replace(14, floor(x / 16)), words.replace(15, floor(x * 3 / 32)),
        count.set(64 + water), when(count > 64, [count.set(64)]),
        when(count > 0, [_scroll_loop(count, when(i < 48, [words.replace(16 + i, floor(x * 3 / 32))],
                                                 else_=[words.replace(16 + i, floor(x / 8))]))]),
        when(water < 64, [
            count.set(160 - water), when(count > 224, [count.set(224)]),
            _scroll_loop(count, words.replace(239 - i, (words[239 - i] + L.lbz_egg_normal_waves[
                224 + floor(V.stage_ticks / 4) % 64 - i]) % 65536)),
        ]),
    ]


def _procedures(c):
    if not c['has'](2):
        return []
    return [
        procedure('lbz_egg_tick', _screen_tick(), label='advance the Death Egg scenery',
                  comment='The ship reads the last screen movement on its next object tick.'),
        procedure('lbz_egg_respawn', [
            when(V.lbz2_bg_mode > 0, [V['s3k_cam_' + bound].set(egg('saved_' + bound))
                                      for bound in ('min_x', 'max_x', 'min_y', 'max_y')]),
            when(egg('swapped') | (V.lbz2_bg_mode > 0), [call('lbz_egg_reload')]),
        ], label='reset the launch site at the checkpoint'),
        procedure('lbz_egg_install_bank', _swap_words('alternate'), label='install the arena collision'),
        procedure('lbz_egg_reload', _reload(), label='restore the launch site'),
        procedure('lbz_egg_move_screen', _advance_flight(), label='move the ship and waterline',
                  comment='Each scroll keeps 16 fractional bits. Only a whole pixel moves the ship or water.'),
        procedure('lbz_egg_deform_height', _vertical(), label='find the Death Egg skyline'),
        procedure('lbz_egg_flight_scroll', _flight_scroll(), label='scroll the launch sky and waves',
                  comment='The water ripple reads the previous frame wherever the current depth leaves a row alone.'),
        procedure('lbz_egg_normal_scroll', _normal_scroll(), label='scroll the approach to the launch site'),
    ]


def _shake(c):
    return _act(c, [when(V.opt_shake & (V.lbz2_bg_mode > 0), [
        V.s3k_shake_y.change(0 - egg('shake')), V.camera_y.change(0 - egg('shake')),
    ])])


game = {
    'stageState': _stage_state,
    'loadExtra': lambda c, act: [call('lbz_egg_reload')] if act == 2 else [],
    'cameraTick': lambda c: _act(c, [call('lbz_egg_tick')]),
    'gameProcedures': _procedures,
    'viewShake': _shake,
}


def _band_words(runs):
    slots, index = [], 1
    for run in runs:
        length = min(run & 0x7FFF, 1536 - len(slots))
        for i in range(length):
            slots.append(index + i if run & 0x8000 else index)
        index += length if run & 0x8000 else 1
    return slots


def _declarations(data):
    tables = {
        'original': [], 'alternate': data['collisionPrefix'],
        'water': data['waterLookup'], 'waves': data['waveWindow'], 'normal_waves': data['normalWaveWindow'],
        'saved_cells': [0] * 6, 'window_cells': [0] * 140, 'hscroll': [0] * 241, 'shakes': SCREEN_SHAKE_ARRAY2,
    }
    for mode, runs in [('flight', DEFORM_RUNS), ('normal', NORMAL_RUNS)]:
        tables[mode + '_words'] = _band_words(runs)
    return [list_('lbz_egg_' + name, values) for name, values in tables.items()]


def _palette_limit(cap):
    native_depth = floor(0 - V.s3k_water_visual_y) - floor(0 - V.camera_y - 112)
    return [
        cap.set(20), when(native_depth > 200, [cap.set(220 - native_depth), when(cap < 0, [cap.set(0)])]),
        when(~(native_depth > 0), [cap.set(0)]), when(V.lbz_water_full, [cap.set(21)]), when(V.lbz2_bg_mode > 12, [cap.set(0)]),
    ]


def _palette_rank(rank, line, cap, height):
    return [
        rank.set(floor(V.s3k_water_visual_y - V.camera_y - height + line) + 1),
        when(rank < 0, [rank.set(0)]), when((rank > cap) | cap.eq(21), [rank.set(cap)]),
    ]


def background(c):
    return [call('lbz_egg_paint_sky')]


def install_background(c, target, art):
    """Share the existing sky stamper and its water scanline costumes across the bank change."""
    prefix = 'lbz_egg_sky_'
    view, sky = c['view'], c['catalog']['act2']['deathEgg']['sky']
    half, height = view['halfWidth'], view['height'] / 2
    fields = ('line', 'sample', 'word', 'plane', 'row', 'rank', 'left', 'base', 'cap', 'costume')
    line, sample, word, plane, row, rank, left, base, cap, costume = [V[prefix + n] for n in fields]
    draw = stamper(view)
    normal = V.lbz2_bg_mode.eq(0)
    locate = [
        sample.set(line + base),
        when(sample < 0, [sample.set(sample % 256)], else_=[
            when(sample > 1535, [sample.set(1504 + sample % 32)]),
        ]),
        when(normal, [word.set(L.lbz_egg_normal_words[sample + 1])], else_=[
            word.set(L.lbz_egg_flight_words[sample + 1]),
        ]),
        row.set(sample), when(~normal & (row < 256), [row.change(256)]),
        plane.set(L.lbz_egg_sky_base_rows[row + 1]),
        when((row > 751) & (row < 880), [
            when(row < 816, [costume.set(egg('lower_bank'))], else_=[costume.set(egg('upper_bank'))]),
            when(~costume.eq(65), [plane.set(L.lbz_egg_sky_warped[(costume + 64) * 128 + row - 751])]),
        ]),
        when((row > 895) & ~(egg('phase') < 0), [
            plane.set(L.lbz_egg_sky_bricks[egg('phase') * 640 + row - 895]),
        ]),
        _palette_rank(rank, line, cap, height),
        plane.set(L.lbz_egg_sky_colours[(plane - 1) * 22 + rank + 1]),
        costume.set(L.lbz_egg_sky_pages[floor(plane / sky['pageHeight']) + 1]),
        clipping.box(-half, height - line - 1, half, height - line),
        left.set(-half - (L.lbz_egg_hscroll[word] + 160 - half) % 512),
        until(~(left < half), [draw(left, height - line + plane % sky['pageHeight'], costume), left.change(512)]), line.change(1),
    ]
    target['declarations'] += [declare(prefix + name) for name in fields]
    target['declarations'] += [list_(prefix + key, sky[name]) for key, name in
                               [('base_rows', 'base'), ('warped', 'warped'), ('bricks', 'bricks')]]
    target['declarations'] += [list_(prefix + 'colours', sky['colours']),
                               list_(prefix + 'pages', [art['number'](n) for n in sky['pages']])]
    target['procedures'] += [
        procedure('lbz_egg_paint_sky', [
            base.set(egg('top') - height + 112), line.set(0), _palette_limit(cap),
            repeat(view['height'], [call('lbz_egg_paint_sky_line')]), clipping.clear(),
        ], label='paint the launch sky'),
        procedure('lbz_egg_paint_sky_line', locate, label='scroll one sky line',
                  comment='The first two chunk rows borrow the following pair when the ship signals launch.'),
    ]


def _foreground_plane(c, data, label, entries):
    prefix = 'lbz_egg_' + label
    view = c['view']
    half, height = view['halfWidth'], view['height'] / 2
    fields = ('line', 'limit', 'sample', 'end', 'column', 'left', 'tile', 'x', 'phase', 'frozen', 'base', 'cap', 'rank', 'first', 'motion', 'saved_row')
    line, limit, sample, end, column, left, tile, x, phase, frozen, base, cap, rank, first, motion, saved_row = [V[prefix + '_' + n] for n in fields]
    draw = stamper(view)
    row = floor(sample / 128)
    image = L[prefix + '_images'][first + rank * 3 + phase]
    # copy from the 512-pixel circular window in the 320-pixel aperture; extend the live plane into the wide margins
    window_y = line - height + 112
    window_start, window_stop = height - 112 + 40, height + 112
    sample_window = L.lbz_egg_window_cells[saved_row * 5 + column - WINDOW_LEFT // 128 + 1]
    def paint(first_slot):
        return [first.set(first_slot), when(first > 0, [draw(x, height - line + sample % 128, image)])]

    column_body = [
        tile.set(0), when((column > -1) & (column < V.s3k_width_chunks) & (row > -1) & (row < 24), [
            tile.set(L.act2_layout[_layout_index(row, column)]),
        ]),
        when(frozen & ~(column < WINDOW_LEFT // 128) & ~(column > WINDOW_LEFT // 128 + 4), [
            tile.set(sample_window),
        ]),
        paint(L[prefix + '_chunk_first'][tile + 1]), motion.set(L[prefix + '_motion_first'][tile + 1]),
        when(motion > 0, [
            paint(L[prefix + '_frames'][motion + egg('belts')]),
            paint(L[prefix + '_frames'][motion + 17 + egg('bank_a')]),
            paint(L[prefix + '_frames'][motion + 22 + egg('bank_b')]),
        ]),
        x.change(128), column.change(1),
    ]
    strip_body = [
        frozen.set(0), sample.set(base + line), end.set(limit), left.set(floor(V.camera_x) - half),
        _palette_rank(rank, line, cap, height),
        when(rank < cap, [
            when(rank.eq(0), [end.set(floor(height + V.camera_y - V.s3k_water_visual_y))], else_=[end.set(line + 1)]),
            when(end > limit, [end.set(limit)]), when(~(end > line), [end.set(line + 1)]),
        ]),
        when(egg('window'), [
            when(line < window_start, [
                sample.change(egg('platform')), when(end > window_start, [end.set(window_start)]),
            ], else_=[when(line < window_stop, [
                frozen.set(1), saved_row.set(floor(window_y / 8)), sample.set(WINDOW_TOP + window_y), left.set(WINDOW_LEFT + 160 - half),
                when(end > line + 8 - sample % 8, [end.set(line + 8 - sample % 8)]),
            ])]),
        ]),
        when(egg('erased') & ~frozen, [
            when((sample < 0x660) & (sample + end - line > 0x660), [end.set(line + 0x660 - sample)]),
            when(~(sample < 0x660) & (sample < 0x690), [
                when(end > line + 0x690 - sample, [end.set(line + 0x690 - sample)]),
                when(egg('vint').eq(24) & ~(window_y < 0), [frozen.set(1), saved_row.set(floor(window_y / 8))]),
            ]),
            when(~egg('window') & ~(sample < 0x690) & (sample < 0x6C0), [
                frozen.set(1), saved_row.set(5), sample.set(0x690 + sample % 8),
                when(end > line + 8 - sample % 8, [end.set(line + 8 - sample % 8)]),
            ]),
        ]),
        when(end > line + 128 - sample % 128, [end.set(line + 128 - sample % 128)]),
        # plane A has six cleared tile lines at VRAM $C900, then another six at $C600
        when(egg('window') & ~frozen, [
            when((sample < 0x690) & (sample + end - line > 0x690), [end.set(line + 0x690 - sample)]),
        ]),
        clipping.box(-half, height - end, half, height - line),
        column.set(floor(left / 128)), x.set(-half - left % 128),
        when(frozen | ~((egg('window') & (line < window_start) & ~(sample < 0x690))
                        | (egg('erased') & ~(sample < 0x660) & (sample < 0x690))),
             [until(~(x < half), column_body)]), line.set(end),
    ]
    script = [
        base.set(0 - floor(V.camera_y) - height), line.set(0), limit.set(2 * height), _palette_limit(cap),
        phase.set(floor(V.stage_ticks / 4) % 3), until(~(line < limit), [call(prefix + '_strip')]), clipping.clear(),
    ]
    table = data['passes'][label]
    art = art_list(entries, c['blank'])
    title = 'Death Egg Terrain ' + label
    declarations = [declare(prefix + '_' + name) for name in fields]
    declarations += [list_(prefix + '_chunk_first', table['first']), list_(prefix + '_motion_first', table['motion']),
                     list_(prefix + '_frames', table['frames']),
                     list_(prefix + '_images', [art['number'](n) for n in table['images']])]
    target = sprite(prefix, title, declarations, [
        receive(prefix + '_render', 'terrain_' + label + '_render', [
            for_act(c['acts'], 2, [when(active() & egg('swapped'), script)]),
        ]),
    ], [], {'size': 200})
    target['procedures'].append(procedure(prefix + '_strip', strip_body, label='draw the platform and its window',
                                          comment='The upper forty native pixels scroll away. The lower window holds '
                                                  'the tiles copied during the preceding twenty-eight video frames.'))
    media = {'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2}
    return target, media


def append_world(c, parts):
    """Install the alternate planes and their stage lists in the existing scenery broadcasts."""
    if 2 not in c['acts']:
        return
    section = c['catalog']['act2']
    data = section['deathEgg']
    records = {e['name']: e for e in section['background']}
    for label in ('low', 'high'):
        names = dict.fromkeys(n for n in data['passes'][label]['images'] if n)
        target, media = _foreground_plane(c, data, label, [records[n] for n in names])
        parts['targets'].append(target)
        parts['media'].append(media)
    parts['declarations'].extend(_declarations(data))
