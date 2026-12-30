# zones/doomsday/game.py
# carry sonic through the opening, playable flight and locked boss transitions

from engine.core.blocks import L, V, abs_, broadcast, call, clamp, floor, held, procedure, repeat, when
from engine.game import create_game
from engine.objects.rows import get, put
from engine.player.physics import record_input
from engine.player.super_forms import DRAIN_TICKS
from engine.session.endings import ENDING_PART
from zones.doomsday import encounter
from zones.doomsday.manifest import manifest

# loc_81554 already scrolls once while the level loads, so the view starts a tick in.
# get_levelsizestart puts its top 96 px above sonic's start row of 256
STATE = {
    'left': 33 / 32, 'top': 160, 'scroll': 33 / 32, 'sky': 1, 'step': 0, 'dash_x': 0, 'dash_y': 0,
    'axis_y': 0, 'pace': 0, 'edge': 0, 'stun': 0, 'flight': 0, 'fall': 0, 'age': 0, 'anchor': 0, 'low': 0,
    'high': 0, 'hull_x': 0, 'hull_y': 0, 'wreck_x': 0, 'wreck_y': 0, 'sink': 0, 'cool': 0, 'arm': 0, 'shot': 0,
    'flame_tick': 0,
    'slot': 0, 'spread': 0, 'turn': 0, 'salvo': 0, 'fragment': 0, 'side': 0, 'aim_0': 0, 'aim_1': 0, 'aim_2': 0,
}
LEFT, TOP = V.ddz_left, V.ddz_top
PHASE, AGE = V.obj_boss_phase, V.ddz_age


def camera(c):
    return [
        V.camera_native_x.set(LEFT + 160), V.camera_native_y.set(0 - TOP - 112),
        V.camera_x.set(V.camera_native_x), V.camera_y.set(V.camera_native_y),
    ]


def launch(c):
    # objects_reset and the same-map respawn sync both run after physics_reset
    return [
        [V['ddz_' + key].set(value) for key, value in STATE.items()],
        V.obj_boss_controlled.set(1), V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
        PHASE.set(0), V.obj_boss_hp.set(0), V.s3k_ctrl_locked.set(1), V.s3k_sidekick.set(0),
        V.s3k_assist.set(0), V.s3k_assist_trigger.set(0), V.invulnerable_ticks.set(0),
        V.s3k_player_priority.set(1),
        V.s3k_super_active.set(1), V.s3k_super_ticks.set(DRAIN_TICKS), V.rings.set(50),
        V.player_x.set(-31), V.player_y.set(0 - TOP - 32), V.facing.set(1), V.grounded.set(0),
        V.player_pose.set('roll'), V.s3k_card_at.set(V.stage_ticks), camera(c),
    ]


def _brake(speed):
    return when(speed < 0, [speed.change(0.25), when(speed > 0, [speed.set(0)])],
                else_=[speed.change(-0.25), when(speed < 0, [speed.set(0)])])


def _move():
    # sub_828b2 tests where each axis would land. a step outside the box is dropped whole, not trimmed, and one
    # past the right side leaves the flag that lets a dash raise the speed
    spot = V.ddz_turn
    return [
        when(~V.vx.eq(0), [
            spot.set(floor(V.player_x + V.vx) - floor(LEFT)),
            when(spot > 191, [V.ddz_edge.set(1)], else_=[
                when(spot > 31, [V.ddz_edge.set(0), V.player_x.change(V.vx)]),
            ]),
        ]),
        when(~V.vy.eq(0), [
            spot.set(floor(0 - V.player_y - V.vy) - TOP),
            when((spot > 31) & (spot < 192), [V.player_y.change(V.vy)]),
        ]),
    ]


def _steer():
    # sub_82772 adds the held direction to a decaying impulse. the diagonal entries are 8.8 words
    x, y, pace = V.input_axis, V.ddz_axis_y, V.ddz_pace
    dx, dy = V.ddz_dash_x, V.ddz_dash_y
    return [
        # the falling robot pushes sonic after each of his moves, so the push counts before the next one
        when(PHASE.eq(7) & (AGE > 40) & (AGE < 98), [V.player_x.change(8)]),
        y.set(held('up') - held('down')), pace.set(3),
        when(~x.eq(0) & ~y.eq(0), [pace.set(0x21F / 256)]),
        # both direction tables give opposing buttons zero speed, even with a third direction held
        when((held('left') & held('right')) | (held('up') & held('down')), [pace.set(0)]),
        _brake(dx), _brake(dy),
        when((V.edge_z | V.edge_x) & V.ddz_stun.eq(0), [
            dx.set(2 * x * pace), dy.set(2 * y * pace),
            when(x.eq(0) & y.eq(0), [dx.set(2 * pace)]),
        ]),
        V.vx.set(dx + x * pace), V.vy.set(dy + y * pace),
        when(V.ddz_stun > 29, [
            dx.set(0), dy.set(0), V.vx.set(0 - floor(V.ddz_scroll * 256) / 256), V.vy.set(0),
        ]),
        _move(),
    ]


def _follow(edge, place, near, low, high):
    # sub_829d2 moves the view by whole pixels once sonic leaves a 32 px band
    gap = place - floor(edge)
    return when(gap < near, [
        edge.change(gap - near), when(floor(edge) < low, [edge.change(low - floor(edge))]),
    ], else_=[when(gap > near + 32, [
        edge.change(gap - near - 32), when(floor(edge) > high, [edge.change(high - floor(edge))]),
    ])])


def _opened(ticks, rate):
    # obj_inclevendxgradual moves a limit by a step that grows a pixel every few ticks
    step = floor(ticks / rate)
    return step * (ticks + 1 - rate * (step + 1) / 2)


def _bounds():
    # obj_inclevendxgradual and obj_declevstartxgradual keep opening the ship's x limits even while sonic falls
    low, high, anchor, ticks = V.ddz_low, V.ddz_high, V.ddz_anchor, V.ddz_turn
    return [
        # both limits have long since opened when the ship breaks up and restarts the clock
        ticks.set(AGE + 999 * (PHASE > 2)),
        when(ticks > 0, [
            low.set(anchor), high.set(anchor + _opened(ticks, 4)), clamp('ddz_high', anchor, anchor + 320),
            when(ticks > 143, [low.change(0 - _opened(ticks - 143, 4)), clamp('ddz_low', anchor - 256, anchor)]),
        ]),
    ]


def _view():
    low, high, anchor = V.ddz_low, V.ddz_high, V.ddz_anchor
    return [
        when((PHASE > 0) & (PHASE < 5) | PHASE.eq(6), [
            low.set(0), high.set(288),
            # loc_81a28 pins the view for the escape, then loc_81a9c lets it go again
            when(PHASE.eq(6), [
                low.set(anchor - _opened(AGE + 1, 4)), clamp('ddz_low', 0, 288),
                # do_resizeevents adds two more pixels a tick, after the 288 test. 289 can last for a tick
                high.set(anchor + _opened(AGE + 1, 2) + 2 * (AGE + 1)), when(high > 289, [high.set(288)]),
            ]),
            _follow(TOP, floor(0 - V.player_y), 96, low, high),
        ]),
        # the ship reads these two limits afterwards
        when((PHASE > 1) & (PHASE < 5), [
            call('ddz_bounds'),
            when(V.ddz_turn > 0, [
                # shots still measure their far edge from the view before this move
                V.ddz_step.set(0 - floor(LEFT)), _follow(LEFT, floor(V.player_x), 128, low, high),
                V.ddz_step.change(floor(LEFT)),
            ]),
        ]),
    ]


def _scroll():
    speed = V.ddz_scroll
    # a new boss routine only changes the scrolling on the tick after its first
    rolling = (PHASE < 2) | (PHASE > 6) | PHASE.eq(2) & (AGE < 1) | PHASE.eq(6) & (AGE > 0)
    # loc_818b4 turns the gain into a slow loss until the robot takes over
    gain = (64 - 65 * ((PHASE > 2) & (PHASE < 6))) / 2048
    return [
        when(rolling, [
            when(~(LEFT < 0x7400), [call('ddz_wrap')]), speed.change(1 / 32),
            when(V.ddz_edge & (V.ddz_dash_x > 0), [
                speed.change(V.ddz_dash_x / 16), clamp('ddz_scroll', 1, 8),
            ], else_=[clamp('ddz_scroll', 1, 6)]),
            V.ddz_step.set(floor(LEFT + speed) - floor(LEFT)), LEFT.change(speed),
            V.player_x.change(V.ddz_step), V.ddz_sky.set((V.ddz_sky + floor(speed)) % 65536),
        ], else_=[
            # sub_829a0 spends a speed over six on the sky without keeping the change
            speed.change(gain), V.ddz_sky.set((V.ddz_sky + floor(speed)) % 65536),
            when(speed > 6, [speed.change(0 - gain)]),
        ]),
        _view(),
    ]


def _drain():
    # loc_814b8 and loc_816fc replace the drop routine on the transition tick. state 2 gives the new
    # controller one last steering step before gravity, with super and contacts already off
    changing = (PHASE.eq(2) | PHASE.eq(6)) & AGE.eq(0)
    return [
        V.s3k_super_ticks.change(-1),
        when(V.s3k_super_ticks < 1, [V.s3k_super_ticks.set(DRAIN_TICKS), V.rings.change(-1)]),
        when(V.rings < 1, [
            V.rings.set(0), V.s3k_super_active.set(0), V.ddz_fall.set(1 + changing),
            V.ddz_dash_x.set(0), V.ddz_dash_y.set(0),
        ]),
    ]


def _rings():
    # test_ring_collisions runs in sonic_control on pre-movement whole pixels after sonicknux_superhyper.
    # strip ring rows from obj_nearby so object_contacts keeps hazards on the post-movement pass
    px, py, left = V.ddz_turn, V.ddz_slot, V.ddz_pace
    in_window = ~(get('x') < left - 8) & (get('x') < left + 328)
    hit = get('active').eq(1) & in_window & (abs_(get('x') - px) < 15) & (abs_(0 - get('y') - py) < 23)
    return [
        px.set(floor(V.player_x)), py.set(floor(0 - V.player_y)), left.set(floor(LEFT)), V.obj_n.set(1),
        repeat(L.obj_nearby.length, [
            V.obj_i.set(L.obj_nearby[V.obj_n]),
            when(get('kind').eq('ring'), [
                when((V.ddz_stun < 90) & hit, [
                    put('active', 2), put('timer', 24), put('flip', 1),
                    when(L.obj_slots.index_of(V.obj_i) > 0, [L.obj_slots.remove(L.obj_slots.index_of(V.obj_i))]),
                    V.rings.change(1), V.boost.change(8), when(V.boost > 100, [V.boost.set(100)]),
                    broadcast('sfx_ring'),
                ]),
                L.obj_nearby.remove(V.obj_n),
            ], else_=[V.obj_n.change(1)]),
        ]),
    ]


def _drop():
    # loc_8179e lets sonic fall out of the stopped view before it kills him. its compare is unsigned, so a last
    # dash that carries him above the top of the map kills him at once
    return [
        when((PHASE > 1) & (PHASE < 5), [call('ddz_bounds')]),
        V.player_x.change(V.ddz_dash_x), V.player_y.change(V.ddz_dash_y), V.ddz_dash_y.change(-0x38 / 256),
        # Kill_Character requests the sound before the remaining projectile slots can explode
        when(V.s3k_dead.eq(0) & ((floor(0 - V.player_y) > TOP + 240) | (V.player_y > 0)), [
            call('physics_respawn'), V.s3k_death_cause.set('rings'), broadcast('s3k_watch_death'),
        ]),
    ]


def _tick():
    # sub_82742 clears both impulse words each time it sees the super flag down
    flight = [
        V.ddz_step.set(0),
        when(V.ddz_fall.eq(2), [
            V.ddz_fall.set(1), V.ddz_dash_x.set(0), V.ddz_dash_y.set(0),
        ], else_=[
            # the whistle starts the drain and the last hit ends it
            when((PHASE > 0) & (PHASE < 7) | PHASE.eq(0) & (AGE > 23), [call('ddz_drain')]),
            when(V.ddz_flight | (PHASE.eq(0) & AGE.eq(49)), [call('ddz_rings')]),
        ]),
        when(PHASE > 0, [call('ddz_steer')]), call('ddz_scroll'),
    ]
    return [
        V.facing.set(1), V.air_boost_ticks.set(1), V.player_pose.set('fall'),
        when(V.s3k_ring_hold.eq(0) & V.s3k_over.eq(0) & V.s3k_time_over.eq(0) & V.s3k_transition_state.eq(0)
             & V.s3k_transition_lock.eq(0) & V.s3k_player_hold.eq(0), [
                 # sonic counts a hit down before the chase reads it
                 when(V.ddz_stun > 0, [V.ddz_stun.change(-1)]),
                 when(V.ddz_fall.eq(1), [call('ddz_drop')], else_=flight),
             ]),
        when(V.ddz_stun > 0, [V.air_boost_ticks.set(0), V.player_pose.set('roll')]),
        when(V.ddz_fall & V.s3k_dead.eq(0), [V.air_boost_ticks.set(0), V.player_pose.set('hurt')]),
        # process_sprites finishes the tick that kills sonic, even if no frame is drawn until several ticks later
        V.ddz_flame_tick.set(V.stage_ticks + 1), call('ddz_encounter'),
        record_input(),
    ]


def _contacts(c, normal, **kw):
    # process_sprites picked the living path before the fall could kill sonic. finish the field even on that tick
    return [when(V.ddz_flight, [
        when(V.ddz_fall > 0, [call('ddz_field')], else_=[when(V.s3k_dead.eq(0), normal)]),
    ])]


def _procedures(c):
    return [
        procedure('ddz_steer', _steer(), label='steer and dash',
                  comment='Tap jump or boost to dash. With no direction the dash goes forward. '
                          'Holding opposite directions cancels the dash.'),
        procedure('ddz_bounds', _bounds(), label='open the ship arena limits',
                  comment='The gradual horizontal bounds keep widening the ship arena even while Sonic falls.'),
        procedure('ddz_scroll', _scroll(), label='scroll through the asteroid field',
                  comment='Push against the right edge to raise the speed limit from six to eight.'),
        procedure('ddz_drain', _drain(), label='spend flight rings',
                  comment='The original counter spends a ring on underflow. Scripted holds pause the countdown.'),
        procedure('ddz_rings', _rings(), label='collect rings before moving',
                  comment='Collect rings on the pre-movement position right after ring drain, matching the '
                          'original order. Removing ring rows from obj_nearby keeps asteroids and shots on '
                          'the post-movement contact pass.'),
        procedure('ddz_drop', _drop(), label='fall with no rings left'),
        *encounter.procedures(),
    ]


def create_ddz_game(**kwargs):
    zone = {
        **ENDING_PART, 'titleCard': True, 'playerHold': True, 'startNewLevel': True,
        'stageState': lambda c: {**ENDING_PART['stageState'](c), **{'ddz_' + key: v for key, v in STATE.items()}},
        'stageStart': lambda c: [V.obj_checkpoint_number.set(0)],
        'renderOrder': {
            'before': {'zone_mid_render': ['ddz_launch_render']},
            'after': {
                'objects_render': ['ddz_propellers_render'],
                'terrain_high_render': ['ddz_weapons_render', 'ddz_shots_render'],
            },
        },
        'cameraLock': camera, 'bossPlayerTick': lambda c: _tick(), 'gameProcedures': _procedures,
        'playerContacts': _contacts,
        'blend': lambda c: {'scalars': ['ddz_hull_x', 'ddz_hull_y', 'ddz_wreck_x', 'ddz_wreck_y', 'ddz_sky']},
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
