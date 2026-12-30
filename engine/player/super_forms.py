# engine/player/super_forms.py
# gate &k transformations, count playable frames and orient the player under reverse gravity

from engine.core.blocks import V, block, call, eq, floor, named, procedure, when
from engine.core.maps import BY_ID
from engine.objects.rows import all_, any_

DRAIN_TICKS = 61


def enabled(zone_id):
    return zone_id in BY_ID and BY_ID[zone_id]['issuer'] >= BY_ID['mushroom-hill']['issuer']


def inverted_zone(zone_id):
    return zone_id == 'death-egg'


def declarations(zone_id):
    state = {'s3k_super_active': 0, 's3k_super_ticks': 0, 's3k_monitor_stars': 0, 's3k_gravity': 1}
    if zone_id != 'doomsday':
        # s3k_shoes_masked tracks a transform/revert overwrite of shoes; s3k_super_phase splits pre/post motion
        state['s3k_shoes_masked'] = 0
        state['s3k_super_phase'] = 0
    if inverted_zone(zone_id):
        state['s3k_last_gravity'] = 1
    return [named(name, initial) for name, initial in state.items()]


def clear():
    return [V.s3k_super_active.set(0), V.s3k_super_ticks.set(0), V.s3k_super_chord.set(0)]


def shoes_active():
    return (V.s3k_shoes_ticks > 0) & V.s3k_shoes_masked.eq(0)


# Monitor_Give_SpeedShoes overwrites Max_speed/Acceleration/Deceleration even while super or refreshing
def pickup_shoes():
    return [V.s3k_shoes_masked.set(0)]


def pre_motion():
    return [V.s3k_super_phase.set(1), call('s3k_super_tick')]


def post_motion():
    return [V.s3k_super_phase.set(2), call('s3k_super_tick')]


# consume a controlled tick's chord & latch whether it was playable before a hold or release clears its flag
def begin_controlled():
    return [V.s3k_super_phase.set(3), call('s3k_super_tick')]


def finish_controlled():
    return when(V.s3k_super_phase > 1, [call('s3k_super_tick')])


def _playing(control_lock, player_hold, level_started):
    return all_(
        V.mode.eq('play'), V.s3k_dead.eq(0), V.s3k_over.eq(0), V.s3k_time_over.eq(0),
        V.s3k_transition_lock.eq(0), V.s3k_transition_state.eq(0), V.s3k_ring_hold.eq(0),
        V.obj_boss_controlled.eq(0), ~V.s3k_assist.eq(2),
        *([V.s3k_ctrl_locked.eq(0)] if control_lock else []),
        *([V.s3k_player_hold.eq(0)] if player_hold else []),
        *([V.s3k_hud_timer.eq(1), V.s3k_level_started.eq(1)] if level_started else []),
    )


def eligible(zone_id, *, control_lock=True, player_hold=True, level_started=False):
    """Use the game's controlLock, playerHold and levelStarted opt-ins when sampling the chord."""
    if not enabled(zone_id) or zone_id == 'doomsday':
        return eq(0, 1)
    # sonic_jumpheight, tails_jumpheight & knux_jumpheight use the same rise limits.
    # keep the original wet limit independent of the port's higher jump cut on release
    rise = V.vy * V.s3k_gravity if inverted_zone(zone_id) else V.vy
    sonic = all_(
        V.s3k_char.eq(0), V.s3k_character.eq(0) | V.s3k_character.eq(1),
        V.obj_invincibility_ticks.eq(0), ~any_(V.obj_shield.eq(5), V.obj_shield.eq(6), V.obj_shield.eq(7)),
    )
    playable = any_(
        sonic,
        V.s3k_char.eq(1) & V.s3k_character.eq(2), V.s3k_char.eq(2) & V.s3k_character.eq(3),
    )
    return all_(
        _playing(control_lock, player_hold, level_started), playable, V.s3k_p2_pass.eq(0), V.s3k_assist.eq(0),
        V.obj_controlled.eq(0), V.s3k_jumping, ~(rise > 4 - 2 * V.in_water),
        V.s3k_super_active.eq(0), V.s3k_emeralds.eq(127), ~(V.rings < 50),
        ~V.grounded, ~V.hurt_active, ~V.obj_boss_defeated, V.move_lock.eq(0), V.s3k_char_state.eq(0),
        V.obj_player_pose.eq(''), V.obj_standing.eq(0), V.obj_tunnel.eq(0),
        *([V.mhz_tails_alone_glide.eq(0), V.mhz_intro_carry.eq(0)] if zone_id == 'mushroom-hill' else []),
    )


def tick(zone_id, declared):
    # the input poll can precede a capture. recheck the actual roster and locks before spending the event
    locks = {'control_lock': 's3k_ctrl_locked' in declared, 'player_hold': 's3k_player_hold' in declared,
             'level_started': 's3k_level_started' in declared}
    active, remaining, phase = V.s3k_super_active, V.s3k_super_ticks, V.s3k_super_phase
    ended = [V.obj_boss_defeated]
    if locks['level_started']:
        ended.append(V.s3k_hud_timer.eq(0))

    # transform & revert overwrite speed parameters in asm w/o clearing speed_shoes_timer
    def mask_shoes():
        return when(V.s3k_shoes_ticks > 0, [V.s3k_shoes_masked.set(1)])

    transform = [
        call('s3k_cancel_air_moves'), active.set(1), remaining.set(DRAIN_TICKS), mask_shoes(),
        V.edge_z.set(0), V.edge_x.set(0), V.edge_down.set(0), V.coyote_ticks.set(0),
        V.s3k_spring_boost_block.set(V.s3k_held_boost), V.invulnerable_ticks.set(0),
        V.obj_invincibility_ticks.set(0), V.s3k_monitor_stars.set(0),
    ]
    # sonic_chkinvin already ran this frame. one timer unit lasts until the next multiple of eight
    # in level_frame_counter, which advances before objects while stage_ticks advances after them
    revert = [*clear(), V.s3k_monitor_stars.set(0), mask_shoes(),
              V.obj_invincibility_ticks.set(8 - (V.stage_ticks + 1) % 8)]
    end_clear = [*clear(), when(V.s3k_dead.eq(0), [mask_shoes()], else_=[V.s3k_shoes_masked.set(0)])]
    drain = [
        remaining.change(-1),
        when(remaining < 1, [
            # lava reef gas can spend the last ring before the next drain
            when(V.rings > 0, [V.rings.change(-1)]),
            when(V.rings < 1, revert, else_=[remaining.set(DRAIN_TICKS)]),
        ]),
    ]
    pre = [when(V.s3k_super_chord.eq(1), [V.s3k_super_chord.set(0), when(eligible(zone_id, **locks), transform)])]
    post = [
        when(V.s3k_shoes_ticks.eq(0), [V.s3k_shoes_masked.set(0)]),
        when(active.eq(1), [
            when(~V.s3k_dead.eq(0) | (V.s3k_transition_state > 0), end_clear, else_=[
                when(any_(*ended), revert, else_=[when(~phase.eq(4) & _playing(**locks), drain)]),
            ]),
        ]),
    ]
    # phase 0 runs both halves; 1 checks transform pre-motion; 2 drains post-motion;
    # 3 consumes a controlled tick's chord & latches 2 (playable) or 4 (held/locked) for post-motion
    return procedure('s3k_super_tick', [
        when(phase.eq(0) | phase.eq(1) | phase.eq(3), pre),
        when(phase.eq(3), [when(_playing(**locks), [phase.set(2)], else_=[phase.set(4)])], else_=[
            when(~phase.eq(1), post),
            phase.set(0),
        ]),
    ], label='check transformation and spend rings',
        comment='Sonic can transform during a jump once rise is at most 4 pixels per tick, or 2 underwater. '
                'Transformations run before movement; the 61-tick ring drain and reversion run after movement '
                'so final-tick jumps keep Super height and transform or revert overwrites active speed shoes. '
                'Running out of rings or stopping the level timer keeps protection until the next eighth frame.')


def motion():
    # match the transform speed caps ($a00 for sonic, $800 for tails and knuckles) in the port's 6.5 run units
    return when(V.s3k_super_active & ~shoes_active(), [
        V.s3k_air_cap.set(8 + 2 * V.s3k_char.eq(0)), V.s3k_speed_mul.set(V.s3k_air_cap / 6.5),
    ])


def sync_gravity():
    # movesprite_testgravity keeps local y_vel. reverse its world-space equivalent once per player's flip
    return when(~V.s3k_last_gravity.eq(V.s3k_gravity), [
        V.s3k_last_gravity.set(V.s3k_gravity), V.vy.set(0 - V.vy), V.grounded.set(0), V.obj_standing.set(0),
        V.surface_angle.set(0), V.coyote_ticks.set(0), V.jump_cut_possible.set(0), V.s3k_water_running.set(0),
        V.spin_charge.set(0), V.skid_active.set(0),
    ])


def render_angle(angle):
    return angle * V.s3k_gravity + 90 * (1 - V.s3k_gravity)


def player_light(zone_id, active):
    glow = active * 28
    if zone_id != 'sandopolis':
        return glow
    # loc_55be0 fades the players on 22 odd frames, then holds them black while the pyramid fades
    ticks = V.s3k_transition_ticks
    steps = (floor(ticks / 2) + 1) * (ticks < 42) + 22 * ~(ticks < 42)
    return glow - V.s3k_transition_state.eq(7) * steps * (100 + glow) / 22


def appearance(rec, zone_id):
    # a steady tint replaces the cycling palette. the shared character sprite resets both effects for the partner
    active = rec.s3k_super_active
    return [
        block('looks_seteffectto', {'VALUE': active * (108 * rec.s3k_char.eq(0))}, {'EFFECT': 'COLOR'}),
        block('looks_seteffectto', {'VALUE': player_light(zone_id, active)}, {'EFFECT': 'BRIGHTNESS'}),
    ]
