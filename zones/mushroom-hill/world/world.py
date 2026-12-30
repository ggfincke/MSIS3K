# zones/mushroom-hill/world/world.py
# mushroom hill terrain, animated parallax backgrounds, seasons, ordinary camera limits, cap clock and pollen

from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, call, declare, floor, list_, procedure, receive, set_, until, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.world import act2_custom, pollen

NATIVE = {'halfWidth': 160, 'halfHeight': 112}
ACT2_LIMITS = {'maxX': cx(0x3C90), 'maxY': cy(0x620), 'minY': cy(0x9A0)}


def collision_data(act):
    """Read MHZ S&K interleaved collision and append act 2's 19 custom late-arena chunks at ids 256-274."""
    fresh = read_collision_data(decoded=manifest['decoded'], code='MHZ', act=act)
    return act2_custom.append_custom_chunks(fresh) if act == 2 else fresh


def object_season():
    """Map world season (0 green, 1 autumn, 2 gold) to objects/registry.py SEASONS palette set 1..3."""
    return V.mhz_season + 1


def _min_x_bound(source_left, half):
    return max(cx(source_left), half)


def act2_start_bounds(half):
    return [
        V.s3k_cam_min_x.set(_min_x_bound(0x98, half)),
        V.s3k_cam_max_x.set(ACT2_LIMITS['maxX']),
        V.s3k_cam_max_y.set(ACT2_LIMITS['maxY']),
        V.s3k_cam_min_y.set(ACT2_LIMITS['minY']),
    ]


def _ordinary_camera_open():
    return V.s3k_boss_camera_lock.eq(0) & V.mhz_screen_lock.eq(0) & V.s3k_transition_state.eq(0) & V.s3k_cam_ease.eq(0)


def _act1_bounds(half):
    """Apply MHZ1_ScreenEvent ordinary camera limits (lock-on mode: SK_alone_flag = 0)."""
    px, py = V.mhz_px, V.mhz_py
    return [
        px.set(floor(V.player_x)),
        py.set(floor(0 - V.player_y)),
        # sub_54B80: Camera_min_X_pos = $C0 while y < $580, else 0
        when(py < 0x580, [V.s3k_cam_min_x.set(_min_x_bound(0xC0, half))], else_=[V.s3k_cam_min_x.set(half)]),
        # MHZ1_ScreenEvent: Camera_max_Y_pos = $710 once player x >= $4100, else $AA0
        when(~(px < 0x4100), [V.s3k_cam_min_y.set(cy(0x710))], else_=[V.s3k_cam_min_y.set(cy(0xAA0))]),
    ]


def _checkpoint_load(c):
    """Rebuild MHZ2_ScreenInit from the saved position before any object or player probes."""
    px, py = V.checkpoint_x, 0 - V.checkpoint_y
    return for_act(c['acts'], 2, [
        call('mhz2_sync_custom'),
        when(~(px < 0x2940), [V.mhz_season.set(2)], else_=[
            when(~(px < 0x9C0) | (py < 0x600), [V.mhz_season.set(1)], else_=[V.mhz_season.set(0)]),
        ]),
    ])


def _act2_season_triggers():
    """Port sub_55008 / word_5513E: five axis-split regions toggling green <-> autumn <-> gold."""
    triggers = read_table('zones/mushroom-hill/assets/tables/world-world.json', 'SEASON_TRIGGERS', tuple, 5)
    px, py = V.mhz_px, V.mhz_py
    blocks = [px.set(floor(V.player_x)), py.set(floor(0 - V.player_y))]
    for x0, x1, y0, y1, split, axis, direction, other_season in triggers:
        in_box = ~(px < x0) & ~(px > x1) & ~(py < y0) & (py < y1)
        coord = py if axis == 'y' else px
        to_autumn = (coord < split) if direction == 'lt_to_autumn' else ~(coord < split)
        to_other = ~(coord < split) if direction == 'lt_to_autumn' else (coord < split)
        blocks.append(when(in_box, [
            when(~V.mhz_season.eq(1), [when(to_autumn, [V.mhz_season.set(1)])],
                 else_=[when(to_other, [V.mhz_season.set(other_season)])]),
        ]))
    return blocks


def _act2_bounds(half, *, init=False):
    """Apply MHZ2_ScreenEvent (loc_54DBE) ordinary camera limits for live ticks and checkpoint restore."""
    cam_x, cam_y, px, py = V.mhz_cam_x, V.mhz_cam_y, V.mhz_px, V.mhz_py
    if init:
        # estimate native camera left/top from checkpoint position before camera_reset snaps
        seed_cam = [
            cam_x.set(floor(V.player_x) - 0xA0),
            when(cam_x < 0x98, [cam_x.set(0x98)]),
            when(cam_x > 0x3C90, [cam_x.set(0x3C90)]),
            cam_y.set(floor(0 - V.player_y) - 0x60),
        ]
    else:
        seed_cam = [
            cam_x.set(floor(V.camera_native_x) - 0xA0),
            cam_y.set(floor(0 - V.camera_native_y) - 0x70),
        ]
    normal_bounds = [
        # loc_54E00: top bound (Camera_min_Y_pos)
        when(cam_x < 0x380, [V.s3k_cam_max_y.set(cy(0x620))], else_=[
            when(cam_x < 0x3600, [V.s3k_cam_max_y.set(-180)], else_=[V.s3k_cam_max_y.set(cy(0x1A8))]),
        ]),
        # loc_54E24: left bound (Camera_min_X_pos) while cam_x < $3600 and story lock (Events_bg+$16) is clear
        when((cam_x < 0x3600) & V.mhz_screen_lock.eq(0), [
            when(py < 0x5C0, [V.s3k_cam_min_x.set(_min_x_bound(0x380, half))],
                 else_=[V.s3k_cam_min_x.set(_min_x_bound(0x98, half))]),
        ]),
        # loc_54E4C: bottom bound (Camera_max_Y_pos)
        when(px < 0x3A97, [V.s3k_cam_min_y.set(cy(0x9A0))], else_=[
            when(~(px < 0x3AC0) | (py < 0x300), [V.s3k_cam_min_y.set(cy(0x280))],
                 else_=[V.s3k_cam_min_y.set(cy(0x9A0))]),
        ]),
    ]
    return [
        px.set(floor(V.player_x)),
        py.set(floor(0 - V.player_y)),
        *seed_cam,
        when(cam_x < 0x3C90, normal_bounds, else_=[
            # loc_54DDC: lock min_x = $3C90 (and min_y = $280 once down to $280) at the arena threshold
            when(cam_x.eq(0x3C90), [
                V.s3k_cam_min_x.set(cx(0x3C90)),
                when(~(cam_y < 0x280), [V.s3k_cam_max_y.set(cy(0x280))]),
            ]),
        ]),
    ]


def _bg_loop_track():
    """Track -$200 boss loop seams (Adjust_BGDuringLoop) so parallax scrolls continuously across loops."""
    dx = V.mhz_bg_dx
    return [
        dx.set(V.camera_x - V.mhz_bg_prev_x),
        V.mhz_bg_prev_x.set(V.camera_x),
        when((dx > -544) & (dx < -384), [V.mhz_bg_loop_offset.change(0x200)]),
    ]


def _act_swap(c):
    # move the last sample with the camera but keep the unwrapped background position through the results
    dx = manifest['actShift']['x']
    return [V.mhz_bg_prev_x.change(dx), V.mhz_bg_loop_offset.change(-dx), *pollen.shift_blocks(c)]


def _procedures(c):
    half = c['half']
    procs = [*act2_custom.procedures(c), *pollen.procedures(c)]
    if c['has'](1):
        procs.append(procedure('mhz1_screen_init', [
            V.mhz_screen_lock.set(0),
            V.mhz_season.set(0),
            V.s3k_cam_max_x.set(cx(0x4298)),
            V.s3k_cam_max_y.set(-180),
            *_act1_bounds(half),
        ], label='init act 1 camera and season',
           comment='MHZ1_ScreenInit (lock-on): green palette, xEnd $4298, sub_54B80 left bound and $AA0/$710 floor bound.'))
        procs.append(procedure('mhz1_screen_tick', [
            when(_ordinary_camera_open(), _act1_bounds(half)),
        ], label='update act 1 camera limits',
           comment='MHZ1_ScreenEvent ordinary bounds; yields to miniboss/story when boss or screen lock is active.'))
    if c['has'](2):
        procs.append(procedure('mhz2_screen_init', [
            V.mhz_screen_lock.set(0),
            V.s3k_cam_max_x.set(cx(0x3C90)),
            V.s3k_cam_min_x.set(_min_x_bound(0x98, half)),
            *_act2_bounds(half, init=True),
        ], label='init act 2 camera',
           comment='Snap to the restored terrain after the checkpoint has selected the layout and season.'))
        procs.append(procedure('mhz2_screen_tick', [
            when(_ordinary_camera_open(), _act2_bounds(half, init=False)),
            *_act2_season_triggers(),
            call('mhz2_bg_event_tick'),
        ], label='update act 2 camera and seasons',
           comment='MHZ2_ScreenEvent bounds, five season trigger regions (sub_55008) and MHZ2_BackgroundEvent state 8.'))
    procs.append(procedure('mhz_world_tick', [
        # AnimateTiles_MHZ: Anim_Counters+$F steps by 2 modulo $58 (44 ticks, 0..43) for mushroom caps
        V.mhz_cap_clock.set((V.mhz_cap_clock + 1) % 44),
        *_bg_loop_track(),
        for_act(c['acts'], 1,
                [call('mhz1_screen_tick')] if c['has'](1) else [],
                [call('mhz2_screen_tick')] if c['has'](2) else []),
    ], label='advance mushroom hill world',
       comment='Step cap clock 0..43, unwrap boss loop scroll and run the live act screen event.'))
    return procs


def _stage_state(c):
    return {
        'mhz_cap_clock': 0,
        'mhz_season': 0,
        'mhz_screen_lock': 0,
        'mhz_bg_prev_x': 0,
        'mhz_bg_loop_offset': 0,
        'mhz_cam_x': 0, 'mhz_cam_y': 0, 'mhz_px': 0, 'mhz_py': 0, 'mhz_bg_dx': 0,
        **act2_custom.stage_state(c),
        **pollen.stage_state(),
    }


def _load_extra(c, act):
    half = c['half']
    common = [
        V.mhz_cap_clock.set(0),
        V.mhz_screen_lock.set(0),
        V.mhz_season.set(0),
        when(V.mhz2_custom_active.eq(1), [call('mhz2_restore_normal')], else_=[V.mhz2_bg_routine.set(0)])
        if c['has'](2) else [],
    ]
    if act == 1:
        return [
            *common,
            V.s3k_cam_min_x.set(half),
            V.s3k_cam_max_x.set(cx(0x4298)),
            V.s3k_cam_max_y.set(-180),
            V.s3k_cam_min_y.set(cy(0xAA0)),
        ]
    return [
        *common,
        *act2_start_bounds(half),
    ]


def _camera_reset(c):
    """Restore camera bounds, pollen and snapped camera on start or respawn."""
    return [
        V.mhz_bg_loop_offset.set(0),
        *pollen.reset_blocks(),
        for_act(c['acts'], 1,
                [call('mhz1_screen_init')] if c['has'](1) else [],
                [call('mhz2_screen_init')] if c['has'](2) else []),
        # re-snap camera to the restored bounds (e.g. checkpoint 11/13 sit above act 2's initial $620 top bound)
        V.camera_x.set(V.player_x),
        V.camera_y.set(V.player_y + c['view']['cameraGroundOffset']),
        V.camera_native_x.set(V.player_x),
        V.camera_native_y.set(V.player_y - 0x10),
        call('camera_limits'),
        V.s3k_camera_follow_y.set(V.camera_y),
        V.mhz_bg_prev_x.set(V.camera_x),
    ]


game = {
    'stageState': _stage_state,
    'gameProcedures': _procedures,
    'loadExtra': _load_extra,
    'checkpointLoad': _checkpoint_load,
    'actSwap': _act_swap,
    'easeTargets': lambda c: ACT2_LIMITS,
    'cameraReset': _camera_reset,
    # save the first act's view before the miniboss wraps the camera
    'cameraTick': lambda c: [call('mhz_world_tick'), for_act(c['acts'], 1, pollen.visibility_blocks())],
    'afterPlayers': lambda c: pollen.tick_blocks(),
    'renderOrder': pollen.render_order(),
}


def _terrain_hooks(act, layout):
    size = manifest['acts'][str(act)]
    width = size['widthChunks']

    def row(get, put, _priority=None):
        return [put('row_base', floor(get('row') / 4) * width + 1)]

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('row_base') + floor(get('column') / 4)]
        lookup = chunk * 3 + V.mhz_season + 1 if act == 2 else chunk + 1
        return [put('lookup', lookup)]

    hooks = {
        'chunkAt': lambda r, c: layout[r * width + c],
        'locals': ['row_base'],
        'clock': V.stage_ticks,
        'row': row,
        'cell': cell,
        **({'key': [V.mhz_season]} if act == 2 else {}),
    }
    if act == 2:
        hooks = act2_custom.include_custom(hooks, layout)
    return hooks


def _bg_tables(bands, art):
    """Flatten background piece strips: for each (piece, variant), contiguous costume run of length 1, 32 or 64."""
    variants = bands['variants']
    pieces = bands['pieces']
    tops, bottoms, kinds, firsts, costumes = [], [], [], [], []
    kind_code = {'static': 0, 'bg1': 1, 'bg2': 2}
    for piece in pieces:
        tops.append(piece['top'])
        bottoms.append(piece['top'] + piece['height'])
        kinds.append(kind_code[piece['phaseKind']])
        for label in variants:
            firsts.append(len(costumes) + 1)
            costumes.extend(art['number'](name) for name in piece['art'][label])
    return {
        'top': tops, 'bottom': bottoms, 'kind': kinds, 'first': firsts, 'costume': costumes,
        'variants': len(variants),
    }


def _background(c, act, section, parts):
    view, blank = c['view'], c['blank']
    draw = stamper(view)
    half_height = view['height'] / 2
    view_top = half_height - NATIVE['halfHeight']
    bands = section['backgroundBands']
    pieces = bands['pieces']
    art = art_list([r for r in section['background'] if r.get('layer') == 'strip'], blank)
    tables = _bg_tables(bands, art)
    variants = tables['variants']
    bg = 'mhz_background' if act == 1 else 'mhz2_background'
    target_name = 'Mushroom Hill Background' + ('' if act == 1 else ' 2')

    def get(name):
        return V[f'{bg}_{name}']

    def put(name, value):
        return set_(f'{bg}_{name}', value)

    def at(key, p):
        return L[f'{bg}_piece_{key}'][p]

    parts['declarations'] += [
        list_(f'{bg}_piece_top', tables['top']),
        list_(f'{bg}_piece_bottom', tables['bottom']),
        list_(f'{bg}_piece_kind', tables['kind']),
        list_(f'{bg}_first', tables['first']),
        list_(f'{bg}_costume', tables['costume']),
    ]

    def stamp_piece(p):
        slot = (p - 1) * variants + (V.mhz_season + 1 if act == 2 else 1)
        kind = at('kind', p)
        offset = kind.eq(1) * get('phase1') + kind.eq(2) * get('phase2')
        costume_num = L[f'{bg}_costume'][L[f'{bg}_first'][slot] + offset]
        return [
            put('col_x', -view['halfWidth'] - get('left') % 512),
            until(~(get('col_x') < view['halfWidth']), [
                draw(get('col_x'), half_height - (at('top', p) - get('top')), costume_num),
                V[f'{bg}_col_x'].change(512),
            ]),
        ]

    # MHZ_Deform & sub_554B8: bg_x = floor(src * 3 / 8), ev10 = floor(src * 5 / 16), ev12 = floor(src / 4)
    # AnimateTiles_MHZ: phase1 = (ev12 - bg_x) & 31 (BG 1), phase2 = (ev10 - bg_x) & 63 (BG 2)
    native_top = 0 - V.camera_y - NATIVE['halfHeight']
    unwrapped_left = V.camera_x - NATIVE['halfWidth'] + V.mhz_bg_loop_offset
    draw_x = get('bg_x')
    scroll_setup = []
    scroll_note = None
    if act == 1:
        locate_y = [put('top', floor(native_top * 5 / 32) + 0x76 - view_top)]
    else:
        arena = V.mhz2_bg_routine > 0
        scroll_setup = [put('crash_shift', V.s3k_shake_offset * (arena & V.opt_shake))]
        unwrapped_left = unwrapped_left - get('crash_shift')
        draw_x = draw_x + get('crash_shift')
        scroll_note = ('sub_554B8 moves all three scrolls by the full crash offset. Remove it before scaling and '
                       'restore it only for drawing, since it cancels in both strip differences. Boost stays scaled.')
        locate_y = [when(arena,
                         [put('top', floor((native_top - 0x280) * 5 / 32) + 0x180 - view_top)],
                         else_=[put('top', floor(native_top * 5 / 32) + 0x76 - view_top)])]

    first_h, last_h, last = pieces[0]['height'], pieces[-1]['height'], len(pieces)
    view_bottom = get('top') + view['height']
    script = [
        *scroll_setup,
        put('source', unwrapped_left),
        put('bg_x', floor(get('source') * 3 / 8)),
        put('left', draw_x + NATIVE['halfWidth'] - view['halfWidth']),
        put('phase1', (floor(get('source') / 4) - get('bg_x')) % 32),
        put('phase2', (floor(get('source') * 5 / 16) - get('bg_x')) % 64),
        *locate_y,
        when(get('top') < 0, [
            put('row', floor(get('top') / first_h) * first_h),
            until(~(get('row') < 0), [
                put('shift', get('row')),
                put('top', get('top') - get('shift')),
                *stamp_piece(1),
                put('top', get('top') + get('shift')),
                V[f'{bg}_row'].change(first_h),
            ]),
        ]),
        put('piece', 1),
        until((get('piece') > last) | (at('bottom', get('piece')) > get('top')), [V[f'{bg}_piece'].change(1)]),
        until((get('piece') > last) | ~(at('top', get('piece')) < view_bottom), [
            *stamp_piece(get('piece')),
            V[f'{bg}_piece'].change(1),
        ]),
        when(view_bottom > bands['planeHeight'], [
            put('row', bands['planeHeight']),
            until(~(get('row') < view_bottom), [
                put('shift', get('row') - pieces[-1]['top']),
                put('top', get('top') - get('shift')),
                *stamp_piece(last),
                put('top', get('top') + get('shift')),
                V[f'{bg}_row'].change(last_h),
            ]),
        ]),
    ]
    names = ['source', 'bg_x', 'left', 'top', 'phase1', 'phase2', 'piece', 'row', 'shift', 'col_x']
    if act == 2:
        names.append('crash_shift')
    parts['targets'].append(sprite(bg, target_name, [declare(f'{bg}_{n}') for n in names], [
        receive(f'{bg}_render', 'background_render', [when(active() & detailed(), [for_act(c['acts'], act, script)])],
                comment=scroll_note),
    ], [], {'size': 200}))
    parts['media'].append({'targetName': target_name, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    """Build Mushroom Hill's terrain passes, animated parallax backgrounds and pollen stamper."""
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    held = []
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        layout = decoded[f'act{act}']['collision']['layout']
        hooks = _terrain_hooks(act, layout)
        if act == 2:
            parts['declarations'] += act2_custom.declarations(layout)
        held.append((act, section, hooks))
        _background(c, act, section, parts)
    parts['declarations'] += pollen.declarations()
    pollen.build_sprite(c, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] = terrain[key] + parts[key]
    return parts
