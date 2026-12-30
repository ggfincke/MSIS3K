# zones/sandopolis/events/pyramid.py
# restore the late cork route before probes and advance the shared light, sand and gate clocks

from engine.core.blocks import L, V, call, floor, procedure, repeat, when
from engine.game import bound_left, bound_right, level_bound
from zones.sandopolis.manifest import manifest
from zones.sandopolis.objects.threats import settle_ghost_contact

SAVED = ('darkness', 'light_ticks', 'released', 'flood', 'rise', 'open', 'corks')
TRANSIENT = ('arena', 'door', 'age', 'boss_x', 'boss_y', 'boss_vx', 'boss_vy', 'exposed', 'beam',
             'boss_wait', 'hit_wait', 'ghost_ticks', 'ghost_delay', 'ghost_touch', 'ghost_partner',
             'burst', 'channel', 'sand_y', 'sand_index', 'entry_dy')


def state(c):
    return {
        **{f'soz_{name}': 0 for name in (*TRANSIENT, *SAVED, *('saved_' + field for field in SAVED))},
        'soz_boss_awarded': 0,
    }


def _gates(action):
    channel = V.soz_channel
    return [channel.set(1), repeat(16, [action, channel.change(1)])]


def start(c, act):
    result = [V['soz_' + name].set(0) for name in (*TRANSIENT, *SAVED, 'boss_awarded')]
    if act == 2:
        result += [
            V.soz_darkness.set(5), V.soz_light_ticks.set(1800), V.soz_released.set(0 + V.s3k_character.eq(3)),
            call('soz_route'), _gates([L.soz_gate.replace(V.soz_channel, 0), L.soz_fast.replace(V.soz_channel, 0)]),
        ]
    else:
        result += [V.s3k_cam_max_x.set(0x43B0), V.s3k_cam_min_y.set(-0xB90)]
    return result


def _capsule_checkpoint():
    # set_Hyudoro uses SOZ2_Start and Save_Level_Data always reads player one, even on a partner press
    x, y = manifest['acts']['2']['start']
    return procedure('soz_capsule_checkpoint', [
        V.obj_checkpoint_number.set(1), V.checkpoint_x.set(x), V.checkpoint_y.set(y),
        V.s3k_checkpoint_timer.set(V.s3k_timer_ticks),
        when(V.s3k_p2_pass, [
            V.s3k_checkpoint_plane.set(V.s3k_p1_s3k_collision_plane),
            V.obj_checkpoint_priority.set(V.s3k_p1_s3k_player_priority),
        ], else_=[
            V.s3k_checkpoint_plane.set(V.s3k_collision_plane),
            V.obj_checkpoint_priority.set(V.s3k_player_priority),
        ]),
        call('s3k_checkpoint_save'),
    ], label='save the ghost capsule checkpoint',
        comment='Save the open capsule now. Checkpoint 1 leaves the restart point at the pyramid entrance.')


def save(c):
    channel = V.soz_channel
    return [
        [V[f'soz_saved_{field}'].set(V['soz_' + field]) for field in SAVED],
        _gates([L.soz_saved_gate.replace(channel, L.soz_gate[channel]),
                L.soz_saved_fast.replace(channel, L.soz_fast[channel])]) if c['has'](2) else [],
    ]


def restore(c):
    channel = V.soz_channel
    return [
        [V['soz_' + field].set(V[f'soz_saved_{field}']) for field in SAVED],
        [V['soz_' + name].set(0) for name in TRANSIENT],
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_phase.set(0), V.obj_boss_hp.set(0),
        V.s3k_boss_camera_lock.set(0), V.s3k_cam_min_x.set(c['half']), V.s3k_cam_max_y.set(-180),
        when(V.s3k_sidekick.eq(3), [V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(0)]),
        when(V.s3k_act.eq(1), [
            V.s3k_cam_max_x.set(0x43B0), V.s3k_cam_min_y.set(-0xB90),
            V.s3k_player_hold.set(0 + V.obj_checkpoint_number.eq(0)),
        ]),
        when(V.s3k_act.eq(2), [
            V.s3k_cam_max_x.set(180 * 128 - c['half']), V.s3k_cam_min_y.set(-1e9), V.s3k_cam_max_y.set(1e9),
            # Level (loc_60DE) clears SOZ_darkness_level & Hyudoro_count; SOZ2_BackgroundInit clears rising sand
            V.soz_darkness.set(0), V.soz_light_ticks.set(900), V.soz_flood.set(0), V.soz_rise.set(0),
            V.soz_released.set(0 + ((V.obj_checkpoint_number > 0) | V.s3k_character.eq(3))),
            V.soz_open.set(0 + ~(V.checkpoint_x < 0x4E80)),
            call('soz_route'),
            _gates([L.soz_gate.replace(channel, L.soz_saved_gate[channel]),
                    L.soz_fast.replace(channel, L.soz_saved_fast[channel])]),
        ]) if c['has'](2) else [],
    ]


def _environment():
    channel = V.soz_channel
    elapsed = (V.stage_ticks % 10).eq(0) | L.soz_fast[channel].eq(1)
    return [
        settle_ghost_contact(),
        _gates(when((L.soz_gate[channel] > 0) & elapsed, [
            L.soz_gate.replace(channel, L.soz_gate[channel] - 1),
        ])),
        when(V.soz_burst.eq(1), [V.soz_burst.set(2)], else_=[
            when(V.soz_burst.eq(2), [V.soz_burst.set(0)]),
        ]),
        when(V.obj_checkpoint_number > 0, [V.soz_released.set(1)]),
        when(V.soz_darkness < 5, [
            V.soz_light_ticks.change(-1),
            when(V.soz_light_ticks < 1, [V.soz_darkness.change(1), V.soz_light_ticks.set(900)]),
        ]),
        when(V.soz_flood > 0, [
            when(V.soz_rise < 0x400 + 0x600 * V.soz_flood.eq(2), [V.soz_rise.change(0.625)]),
            when(~(V.player_x < 0x2A00) & (V.player_y > -0x181) & ~(V.player_y > -0x140),
                 [V.soz_flood.set(0)]),
        ]),
    ]


def _surface():
    # loc_569BA moves the background 5/8 px a tick. fold the surface into each player's local copy
    depth = V.soz_sand_y - (V.player_y - V.collision_radius)
    return [
        V.soz_sand_index.set(floor((V.player_x - 0x1D30) / 4) + 1),
        when((V.soz_sand_index > 0) & ~(V.soz_sand_index > L.soz_sand_profile.length), [
            V.soz_sand_y.set(L.soz_sand_profile[V.soz_sand_index]),
            when(~(V.soz_sand_y < 0), [
                V.soz_sand_y.set(0x2E0 + floor(V.soz_rise) - V.soz_sand_y),
                V.soz_sand_y.set(V.player_y + (V.soz_sand_y - V.player_y + 1024) % 2048 - 1024),
                when((depth > -1) & (depth < 80) & ~(V.vy > 0), [
                    V.s3k_probe_x.set(V.player_x), V.s3k_probe_y.set(V.soz_sand_y + V.collision_radius * 2),
                    call('s3k_tile_point'),
                    when(V.s3k_probe_solid & (depth > 12), [
                        call('physics_respawn'),
                        when(~V.s3k_p2_pass, [V.s3k_death_cause.set('crush')]),
                    ], else_=[
                        V.player_y.set(V.soz_sand_y + V.collision_radius), V.vy.set(0),
                        V.grounded.set(1), V.ground_speed.set(V.vx), V.surface_angle.set(0),
                        V.obj_standing.set(0), V.air_action_used.set(0),
                    ]),
                ]),
            ]),
        ]),
    ]


def procedures(patches):
    replacements = [
        L.act2_layout.replace(row * 180 + col + 1, before + (after - before) * V.soz_open)
        for (row, col), (before, after) in patches.items()
    ]
    return [
        _capsule_checkpoint(),
        procedure('soz_route', replacements, label='open or restore the buried passage',
                  comment='Copy the chunks stored at the far right into the same map the tile sensors read.'),
        procedure('soz_pyramid', _environment(), label='dim the lights and return the switches',
                  comment='Both players have moved. A shared ghost hit goes to Tails. The lights dim every 900 ticks '
                          'and only the fifth step lets ghosts dive.'),
        procedure('soz_surface', _surface(), label='ride the rising sand',
                  comment='The sand moves behind the foreground. Check the ceiling before lifting this player.'),
    ]


def contacts(c, normal, *, sidekick=False):
    return [
        *normal,
        when((V.soz_flood > 0) & V.s3k_dead.eq(0) & V.obj_tunnel.eq(0), [call('soz_surface')])
        if c['has'](2) else [],
        when(V.soz_arena & V.s3k_dead.eq(0), level_bound(bound_left(), bound_right())),
    ]
