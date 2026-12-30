# zones/mushroom-hill/world/pollen.py
# spawn, flutter and stamp mushroom hill's pollen and autumn/gold falling leaves (Obj_MHZ_Pollen_Spawner / Obj_MHZ_Pollen)

from engine.core.acts import for_act
from engine.core.blocks import L, V, abs_, add, call, declare, floor, list_, procedure, receive, repeat, until, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.objects.rows import all_
from engine.player.characters import CHAR, P1, P2, characters_live, source_radius
from engine.world.terrain import active, art_list, detailed, sprite
from zones.mushroom_hill.manifest import manifest

# Obj_MHZ_Pollen_Spawner gates once at $10 (16) before P1 & P2, then allocates from Dynamic_object_RAM
# so P1 (6) + P2 (6) from 15 active can reach 27 live slots w/o re-gating or unbounded lists
SPAWN_LIMIT = 16
MAX_PARTICLES = SPAWN_LIMIT - 1 + 12
ACT_SHIFT_X = manifest['actShift']['x']
POOL_LISTS = ('state', 'x', 'y', 'vx', 'vy', 'grav', 'angle', 'timer', 'frame', 'kind')


def stage_state():
    state = dict.fromkeys((
        'mhz_pollen_count', 'mhz_pollen_seq', 'mhz_pollen_p1_vy', 'mhz_pollen_p2_vy',
        'mhz_pollen_i', 'mhz_pollen_slot', 'mhz_pollen_k',
        'mhz_pollen_px', 'mhz_pollen_py', 'mhz_pollen_pvy',
        'mhz_pollen_p2_invuln', 'mhz_pollen_p2_hurt', 'mhz_pollen_was_dead',
        'mhz_pollen_camera_x', 'mhz_pollen_camera_y', 'mhz_pollen_coarse_x', 'mhz_pollen_seen',
        'mhz_pollen_style', 'mhz_pollen_rng',
    ), 0)
    # Tails_Init sets render_flags to $84 (bit 7 on-screen) before the initial object pass
    state['mhz_pollen_p2_seen'] = 1
    return state


def declarations():
    return [
        *(list_('mhz_pollen_' + name, [0] * MAX_PARTICLES) for name in POOL_LISTS),
        list_('mhz_pollen_burst_vx', read_table('zones/mushroom-hill/assets/tables/world-pollen.json', 'BURST_VX', list, 6)),
        list_('mhz_pollen_burst_vy', read_table('zones/mushroom-hill/assets/tables/world-pollen.json', 'BURST_VY', list, 6)),
        list_('mhz_pollen_leaf_sizes', read_table('zones/mushroom-hill/assets/tables/world-pollen.json', 'LEAF_SIZES', list, 8)),
    ]


def _pick_style():
    """Choose pollen (0), small autumn/gold leaf (1) or big autumn/gold leaf (2) per sub_3DB68."""
    return [
        when(V.mhz_season.eq(0), [V.mhz_pollen_style.set(0)], else_=[
            when(L.mhz_pollen_leaf_sizes[V.mhz_pollen_seq % 8 + 1].eq(0),
                 [V.mhz_pollen_style.set(2)], else_=[V.mhz_pollen_style.set(1)]),
            V.mhz_pollen_seq.set((V.mhz_pollen_seq + 1) % 8),
        ]),
    ]


def _find_free_slot():
    slot = V.mhz_pollen_slot
    return [
        slot.set(1),
        until((slot > MAX_PARTICLES) | L.mhz_pollen_state[slot].eq(0), [slot.change(1)]),
    ]


def _init_slot(state_value, y_drop, vx_expr, vy_expr, grav_expr, angle_expr):
    slot = V.mhz_pollen_slot
    return [
        *_pick_style(),
        L.mhz_pollen_state.replace(slot, state_value),
        L.mhz_pollen_x.replace(slot, V.mhz_pollen_px),
        L.mhz_pollen_y.replace(slot, V.mhz_pollen_py - y_drop),
        L.mhz_pollen_vx.replace(slot, vx_expr),
        L.mhz_pollen_vy.replace(slot, vy_expr),
        L.mhz_pollen_grav.replace(slot, grav_expr),
        L.mhz_pollen_angle.replace(slot, angle_expr),
        L.mhz_pollen_timer.replace(slot, 0),
        L.mhz_pollen_frame.replace(slot, 0),
        L.mhz_pollen_kind.replace(slot, V.mhz_pollen_style),
        V.mhz_pollen_count.change(1),
    ]


def physics_reset(acts):
    # the first Process_Sprites runs after the roster is set but before control, at zero speed
    # loc_693E starts only knuckles airborne. Tails_Init copies the saved plane from player one
    falling = V.s3k_act.eq(1) & V.obj_checkpoint_number.eq(0) & V.s3k_char.eq(CHAR['knuckles'])
    eligible = V.s3k_checkpoint_plane.eq(0)
    if 1 in acts:
        eligible = eligible & ~falling
    return {'releases': {'reset': [when(eligible, [
        call('s3k_random_number'),
        when(V.s3k_sidekick > 0, [call('s3k_random_number')]),
    ])]}}


def _center_y(rec):
    # the opening already stores tails at his source centre and hands sonic back there on landing
    if rec is P2:
        lift = (15 - rec.rolling - rec.collision_radius) * V.mhz_intro_mode.eq(0)
    else:
        lift = (source_radius(True) - rec.collision_radius) * ~V.mhz_intro_release.eq(2)
    return rec.player_y + lift


def _spawn_for_player(rec, saved_vy):
    """Port sub_3DA24 for one player record: landing burst (6 particles) or fast-run kick (1 particle)."""
    on_plane_a = rec.s3k_collision_plane.eq(0) & rec.s3k_dead.eq(0)
    run_speed = abs_(rec.vx)
    burst_loop = [
        V.mhz_pollen_k.set(1),
        repeat(6, [
            *_find_free_slot(),
            when(~(V.mhz_pollen_slot > MAX_PARTICLES), [
                V.mhz_pollen_rng.set(floor(V.s3k_rng_seed / 65536)),
                when((V.s3k_rng_seed % 65536).eq(0), [V.mhz_pollen_rng.set(0x2A6D)]),
                call('s3k_random_number'),
                *_init_slot(
                    2, 24,
                    L.mhz_pollen_burst_vx[V.mhz_pollen_k] + ((V.s3k_rng_word % 512) - 256) / 256,
                    (256 + (V.mhz_pollen_rng % 256)) / 256 - L.mhz_pollen_burst_vy[V.mhz_pollen_k],
                    (V.s3k_rng_word % 4) + 2,
                    floor(V.s3k_rng_word / 256),
                ),
            ]),
            V.mhz_pollen_k.change(1),
        ]),
    ]
    run_spawn = when(~(run_speed < 5), [
        *_find_free_slot(),
        when(~(V.mhz_pollen_slot > MAX_PARTICLES), [
            *_init_slot(
                1, 16, 0,
                floor((run_speed - 5) * 16) / 256 + 2,
                (V.mhz_pollen_rng % 4) + 2,
                0,
            ),
        ]),
    ])
    # sub_3DA24 compares saved y_vel unsigned against $400 (bhs), so negative rising vy also bursts
    # ignore sub-1/512 float dust around zero so 0.0 never passes the negative branch
    fast_land = ~(V.mhz_pollen_pvy < 4) | (V.mhz_pollen_pvy < -1 / 512)
    grounded_step = [
        V.mhz_pollen_rng.set(floor(V.s3k_rng_seed / 65536)),
        when((V.s3k_rng_seed % 65536).eq(0), [V.mhz_pollen_rng.set(0x2A6D)]),
        call('s3k_random_number'),
        when((V.s3k_rng_word % 4).eq(0), [
            V.mhz_pollen_px.set(floor(rec.player_x)),
            V.mhz_pollen_py.set(0 - floor(0 - _center_y(rec))),
            V.mhz_pollen_pvy.set(saved_vy),
            when(~V.mhz_pollen_pvy.eq(0), [
                saved_vy.set(0),
                when(rec.obj_standing.eq(0) & fast_land, burst_loop, else_=[run_spawn]),
            ], else_=[run_spawn]),
        ]),
    ]
    return when(on_plane_a, [
        when(~rec.grounded, [saved_vy.set(0 - rec.vy)], else_=grounded_step),
    ])


def _visible(x, y, extent):
    # render_sprites reads whole words, y down, including the left & top edges only
    dx = floor(x) - V.mhz_pollen_camera_x
    dy = floor(0 - y) - V.mhz_pollen_camera_y
    return all_(~(dx < -160 - extent), dx < 160 + extent, ~(dy < -112 - extent), dy < 112 + extent)


def _partner_present():
    waiting = V.s3k_sidekick.eq(2) & V.s3k_cpu_routine.eq(2)
    return all_(V.s3k_sidekick > 0, ~V.s3k_sidekick.eq(5), ~waiting)


def _visibility(c):
    # MHZ2_ScreenEvent adds Screen_shake_offset to Camera_X_pos_copy before Render_Sprites
    cam_x = [V.mhz_pollen_camera_x.set(floor(V.camera_native_x))]
    if c['has'](2):
        cam_x.append(for_act(c['acts'], 2, [V.mhz_pollen_camera_x.change(V.s3k_shake_offset)]))
    # Tails_Display tests invulnerability_timer before decrementing; loc_1569C (hurt & hurt-landing) always draws
    partner = []
    if characters_live(c['view']):
        passing = V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(4)
        just_expired = V.mhz_pollen_p2_invuln.eq(1) & passing
        pre_invuln = P2.invulnerable_ticks + add(0, passing)
        partner = [when(_partner_present(), [
            V.mhz_pollen_seen.set(0),
            when(V.mhz_pollen_p2_hurt.eq(1), [V.mhz_pollen_seen.set(1)], else_=[
                when(P2.hurt_active | P2.invulnerable_ticks.eq(0), [
                    when(~just_expired, [V.mhz_pollen_seen.set(1)]),
                ], else_=[
                    when((pre_invuln % 8) > 3, [V.mhz_pollen_seen.set(1)]),
                ]),
            ]),
            when(V.mhz_pollen_seen.eq(1), [
                V.mhz_pollen_p2_seen.set(add(0, _visible(P2.player_x, _center_y(P2), 24))),
            ]),
            V.mhz_pollen_p2_invuln.set(P2.invulnerable_ticks),
            V.mhz_pollen_p2_hurt.set(P2.hurt_active),
        ], else_=[
            V.mhz_pollen_p2_seen.set(0),
            V.mhz_pollen_p2_invuln.set(0),
            V.mhz_pollen_p2_hurt.set(0),
        ])]
    return procedure('mhz_pollen_visibility', [
        *cam_x,
        V.mhz_pollen_camera_y.set(floor(0 - V.camera_native_y)),
        *partner,
        V.mhz_pollen_was_dead.set(add(0, V.s3k_dead > 0)),
    ], label='remember the pollen view',
       comment='Save the native 320 by 224 view (with Act 2 crash shake) after camera movement each game tick, even at '
               'low detail. Check Tails before the blink timer decrements, and remember death for next tick.')


def _advance_particles(c):
    """Advance all active pollen/leaf particles (Obj_MHZ_Pollen / loc_3DBE0 / loc_3DC18 / sub_3DC3A)."""
    i = V.mhz_pollen_i
    state = L.mhz_pollen_state[i]
    vx = L.mhz_pollen_vx[i]
    vy = L.mhz_pollen_vy[i]
    grav = L.mhz_pollen_grav[i]
    angle = L.mhz_pollen_angle[i]
    timer = L.mhz_pollen_timer[i]

    # Load_Sprites sets Camera_X_pos_coarse_back = (Camera_X_pos - $80) & $FF80 after SpecialEvents (loc_5560C)
    coarse_setup = [V.mhz_pollen_coarse_x.set(floor((floor(V.camera_native_x) - 288) / 128) * 128)]
    if c['has'](2):
        coarse_setup.append(for_act(c['acts'], 2, [
            when(V.mhz_end_scroll > 0, [
                V.mhz_pollen_coarse_x.set(floor((floor(V.mhz_end_left) - 128) / 128) * 128),
            ]),
        ]))
    coarse_dx = floor(L.mhz_pollen_x[i] / 128) * 128 - V.mhz_pollen_coarse_x
    out_of_range = (coarse_dx < 0) | (coarse_dx > 640)

    animate = [
        L.mhz_pollen_timer.replace(i, timer - 1),
        when(L.mhz_pollen_timer[i] < 0, [
            L.mhz_pollen_timer.replace(i, 7),
            L.mhz_pollen_frame.replace(i, (L.mhz_pollen_frame[i] + 1) % 2 + 2 * (L.mhz_pollen_vx[i] < 0)),
        ]),
    ]
    rising = [
        L.mhz_pollen_x.replace(i, L.mhz_pollen_x[i] + vx),
        L.mhz_pollen_y.replace(i, L.mhz_pollen_y[i] + vy),
        L.mhz_pollen_vy.replace(i, vy - grav * 4 / 256),
        when(~(L.mhz_pollen_vy[i] > 0), [
            when(state.eq(1), [L.mhz_pollen_angle.replace(i, (V.stage_ticks + 1) % 256)]),
            L.mhz_pollen_state.replace(i, 3),
        ]),
    ]
    flutter = [
        V.mhz_pollen_seen.set(add(0, _visible(L.mhz_pollen_x[i], L.mhz_pollen_y[i], 4))),
        L.mhz_pollen_vx.replace(i, L.mhz_mush_sine[angle + 1] / 256),
        L.mhz_pollen_angle.replace(i, (angle + 4) % 256),
        L.mhz_pollen_x.replace(i, L.mhz_pollen_x[i] + L.mhz_pollen_vx[i]),
        L.mhz_pollen_y.replace(i, L.mhz_pollen_y[i] + vy),
        L.mhz_pollen_vy.replace(i, vy - grav / 256),
        when(~V.mhz_pollen_seen, [
            L.mhz_pollen_state.replace(i, 0),
            V.mhz_pollen_count.change(-1),
        ], else_=[
            # Sprite_OnScreen_Test deletes out-of-range fluttering particles w/o decrementing MHZ_pollen_counter
            when(out_of_range, [L.mhz_pollen_state.replace(i, 0)]),
        ]),
    ]
    return [
        *coarse_setup,
        i.set(1),
        repeat(MAX_PARTICLES, [
            when(state > 0, [
                when(state.eq(3), flutter, else_=rising),
                when(L.mhz_pollen_state[i] > 0, animate),
            ]),
            i.change(1),
        ]),
    ]


def procedures(c):
    reset = procedure('mhz_pollen_reset', [
        V.mhz_pollen_count.set(0), V.mhz_pollen_seq.set(0),
        V.mhz_pollen_p1_vy.set(0), V.mhz_pollen_p2_vy.set(0),
        V.mhz_pollen_p2_seen.set(1), V.mhz_pollen_p2_invuln.set(0), V.mhz_pollen_p2_hurt.set(0),
        V.mhz_pollen_was_dead.set(0),
        V.mhz_pollen_i.set(1),
        repeat(MAX_PARTICLES, [L.mhz_pollen_state.replace(V.mhz_pollen_i, 0), V.mhz_pollen_i.change(1)]),
    ], label='clear pollen particles',
       comment='Drop active pollen and leaf particles on stage load or respawn, keeping Tails initially on-screen '
               'as Tails_Init sets render_flags to $84.')
    p2_spawn = []
    if characters_live(c['view']):
        p2_spawn = [when(_partner_present() & V.mhz_pollen_p2_seen, [_spawn_for_player(P2, V.mhz_pollen_p2_vy)])]
    # Process_Sprites picks its path before P1 runs: allow the fatal-contact tick, freeze dead ticks & skip respawn tick
    started_alive = (V.s3k_dead.eq(0) & V.deaths.eq(V.deaths_before)) | (
        V.s3k_dead.eq(1) & ~V.deaths.eq(V.deaths_before) & V.mhz_pollen_was_dead.eq(0)
    )
    live = [
        when(V.mhz_pollen_count < SPAWN_LIMIT, [
            _spawn_for_player(P1, V.mhz_pollen_p1_vy),
            *p2_spawn,
        ]),
        when(V.mhz_pollen_count > 0, _advance_particles(c)),
        when(V.s3k_dead > 0, [V.mhz_pollen_was_dead.set(1)]),
    ]
    tick = procedure('mhz_pollen_tick', [when(started_alive, live)],
                     label='update pollen and leaves',
                     comment='Freeze after the tick P1 dies (Process_Sprites picks its path before P1 runs). '
                             'Check 16 once before both players, allowing two bursts from 15. Fluttering particles '
                             'move, then retire on the previous view (decrementing) or coarse X range (no decrement).')
    procs = [reset, tick, _visibility(c)]
    if c.get('both', len(c['acts']) > 1):
        # MHZ1_BackgroundEvent + sub_54CF4 preserve active particles and shift them $4200 left on Act 1 -> Act 2 swap
        procs.append(procedure('mhz_pollen_shift', [
            V.mhz_pollen_camera_x.change(ACT_SHIFT_X),
            when(V.mhz_pollen_count > 0, [
                V.mhz_pollen_i.set(1),
                repeat(MAX_PARTICLES, [
                    when(L.mhz_pollen_state[V.mhz_pollen_i] > 0, [
                        L.mhz_pollen_x.replace(V.mhz_pollen_i, L.mhz_pollen_x[V.mhz_pollen_i] + ACT_SHIFT_X),
                    ]),
                    V.mhz_pollen_i.change(1),
                ]),
            ]),
        ], label='shift pollen into act 2',
           comment='Preserve active pollen across the Act 1 to Act 2 handoff and move particles and saved view '
                   '16896 px left.'))
    return procs


def reset_blocks():
    return [call('mhz_pollen_reset')]


def shift_blocks(c=None):
    return [call('mhz_pollen_shift')] if (c is None or c.get('both', len(c['acts']) > 1)) else []


def tick_blocks():
    return [call('mhz_pollen_tick')]


def visibility_blocks():
    return [call('mhz_pollen_visibility')]


def render_order():
    return {'after': {'terrain_high_render': ['mhz_pollen_render']}}


def build_sprite(c, parts):
    """Add the dedicated Mushroom Hill Pollen stamper sprite rendered after high terrain."""
    entries = []
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        entries.extend(r for r in section['background'] if r.get('layer') == 'pollen')
    art = art_list(entries, c['blank'])
    stamp = stamper(c['view'])
    i = V.mhz_pollen_draw_i
    slot_costume = V.mhz_pollen_draw_c

    def act_draw(act):
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        pa = section['pollenArt']
        if act == 1:
            table_id = 'mhz1_pollen_costumes'
            parts['declarations'].append(list_(table_id, [art['number'](n) for n in pa['pollen']]))
            pick = [slot_costume.set(L[table_id][L.mhz_pollen_frame[i] + 1])]
        else:
            # 3 styles (0 pollen, 1 small leaf, 2 big leaf) x 3 seasons (0 green, 1 autumn, 2 gold) x 4 frames
            table_id = 'mhz2_pollen_costumes'
            rows = [
                pa['pollen'], pa['pollen'], pa['pollen'],
                pa['pollen'], pa['smallAutumn'], pa['smallGold'],
                pa['pollen'], pa['bigAutumn'], pa['bigGold'],
            ]
            parts['declarations'].append(list_(table_id, [art['number'](n) for group in rows for n in group]))
            idx = (L.mhz_pollen_kind[i] * 3 + V.mhz_season) * 4 + L.mhz_pollen_frame[i] + 1
            pick = [slot_costume.set(L[table_id][idx])]
        return [
            when(V.mhz_pollen_count > 0, [
                i.set(1),
                repeat(MAX_PARTICLES, [
                    when(L.mhz_pollen_state[i] > 0, [
                        *pick,
                        stamp(L.mhz_pollen_x[i] - V.camera_x, L.mhz_pollen_y[i] - V.camera_y, slot_costume),
                    ]),
                    i.change(1),
                ]),
            ]),
        ]

    act_blocks = for_act(c['acts'], 1, act_draw(1) if c['has'](1) else [], act_draw(2) if c['has'](2) else [])
    target = sprite(
        'mhz_pollen', 'Mushroom Hill Pollen',
        [declare('mhz_pollen_draw_i'), declare('mhz_pollen_draw_c')],
        [receive('mhz_pollen_render', 'mhz_pollen_render', [when(active() & detailed(), [act_blocks])])],
        [], {'size': 200},
    )
    parts['targets'].append(target)
    parts['media'].append({'targetName': 'Mushroom Hill Pollen', 'entries': art['entries'], 'bitmapResolution': 2})
