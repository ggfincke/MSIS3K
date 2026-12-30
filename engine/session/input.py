# engine/session/input.py
# sample remapped keyboard and gamepad actions, resolve the super chord and supply each tick's held controls

from engine.core.blocks import DEFAULT_KEYS, L, V, call, gamepad, gt, key, list_, lt, named, procedure, repeat, when
from engine.player.characters import characters_live
from engine.player.tails_carry import CARRYING

# the standard mapping's buttons as the gamepad extension numbers them (from 1): A & B jump, X, Y & RT boost, Start acts
# as enter, A confirms and B or Select backs in the menus
PAD = {'a': 1, 'b': 2, 'x': 3, 'y': 4, 'rt': 8, 'select': 9, 'start': 10, 'up': 13, 'down': 14, 'left': 15, 'right': 16}
# the left stick moves once past half its travel
PAD_STICK = 0.5
# the left stick's vertical axis (2) reads negative pushed up: gamepad.js passes the browser's standard-mapping axes as is
PAD_STICK_Y_UP = -1

ACTIONS = list(DEFAULT_KEYS)
# cap the backlog even if the display keeps sampling while the simulation stalls
MAX_TAPS = 8
DIRECTIONS = ('left', 'right', 'up', 'down')
# the pad's menu stand-ins for keyboard keys; the rest (q, r, m, o, f, space) stay keyboard-only
PAD_FOR = {'z': ['a'], 'x': ['b', 'select'], 'enter': ['start'], 'up arrow': ['up'], 'down arrow': ['down'],
           'left arrow': ['left'], 'right arrow': ['right']}


def _button(name):
    return gamepad.button(PAD[name])


# past PAD_STICK on axis b toward sign (-1 or 1)
def _stick(b, sign):
    if sign < 0:
        return lt(gamepad.axis(b), -PAD_STICK)
    return gt(gamepad.axis(b), PAD_STICK)


# doomsday uses x for its flight dash (sub_82772), independent of the hfr boost toggle
def _boost_toggle(view):
    return view['interpolated'] and view.get('zoneId') != 'doomsday'


def _boost_steers(view, player_hold, stomp, down_held):
    if view['zoneId'] == 'doomsday':
        # flight uses boss control & its own dash (sub_82772), independent of sonic's gauge; ddz_stun decrements
        # before ddz_steer checks it, so a tick starting at 1 still dashes
        live = V.ddz_flight & (V.ddz_stun < 2)
    else:
        # a fresh tap ends a spring hold. releasing down spends the spin charge before the ground boost
        ground = V.grounded & (V.boost > 0)
        air = ~V.grounded & V.air_boost_used.eq(0) & ~(V.boost < 20)
        if down_held is not None:
            ground = ground & (V.spin_charge.eq(0) | ~down_held)
            air = air & ~stomp
        live = V.obj_controlled.eq(0) & V.obj_boss_controlled.eq(0) & (ground | air)
        if view['zoneId'] == 'sandopolis':
            # a grip sets the row one poll before machinery marks the player controlled
            live = live & V.obj_tunnel.eq(0)
    if characters_live(view):
        live = live & V.s3k_char.eq(0) & ~V.s3k_assist.eq(CARRYING)
    if player_hold:
        live = live & V.s3k_player_hold.eq(0)
    if _boost_toggle(view):
        live = live & V.hfr_allow_boost
    return live


def _ordinary_boost(view):
    if not characters_live(view):
        return V.s3k_boost_fresh & V.hfr_allow_boost if _boost_toggle(view) else V.s3k_boost_fresh
    enabled = V.s3k_char.eq(0)
    if _boost_toggle(view):
        enabled = enabled & V.hfr_allow_boost
    return V.s3k_boost_fresh & enabled


def _tap_queue(declarations, view, player_hold):
    queue, waiting = L.s3k_input_taps, V.s3k_tap_wait
    declarations.extend([list_(queue.id, []), named('s3k_tap_wait')])
    jump, boost = V.s3k_jump_fresh, _ordinary_boost(view)
    down = V.s3k_sample_down & ~V.s3k_down_raw
    # doomsday's stun can expire while another tap waits ahead of x. check it only when the dash plays
    steer_tap = boost if view['zoneId'] == 'doomsday' else (
        V.s3k_boost_fresh & _boost_steers(view, player_hold, down, V.s3k_sample_down)
    )
    directions = [V['s3k_sample_' + direction] for direction in DIRECTIONS]
    row = [jump, boost, steer_tap, *directions, down, 0]
    room = queue.length < MAX_TAPS * len(row)
    # a disabled boost can still complete a pair without reserving a delivery tick
    enqueue = [waiting.set(0), when(jump | boost | down, [
        when(room, [
            [queue.append(value) for value in row],
            V.s3k_jump_queued.change(jump), V.s3k_boost_queued.change(boost), V.s3k_down_queued.change(down),
            waiting.set(V.s3k_pair_ready & (jump | boost)),
        ], else_=[
            when(jump, [V.s3k_jump_spent.set(1)]), when(boost, [V.s3k_boost_spent.set(1)]),
        ]),
    ])]
    # the web host can lose the jump controller before delivery. keep the boost's own steering sample
    chord_steer = steer_tap if view['interpolated'] else 0
    # only the unplayed tail can belong to this chord. keep any down edge in that row
    pair = [
        when(waiting, [
            queue.replace(queue.length, 1),
            when(V.s3k_boost_fresh, [queue.replace(queue.length - 6, steer_tap)]) if view['interpolated'] else [],
            V.s3k_jump_queued.change(0 - V.s3k_jump_wait), V.s3k_boost_queued.change(0 - V.s3k_boost_wait),
            when(down, [queue.replace(queue.length - 1, 1), V.s3k_down_queued.change(1)]),
            V.s3k_pair_queued.change(1),
        ], else_=[when(room, [
            [queue.append(value) for value in [0, 0, chord_steer, *directions, down, 1]],
            V.s3k_down_queued.change(down), V.s3k_pair_queued.change(1),
        ])]),
        waiting.set(0),
    ]
    take = _take_tap(view, player_hold, len(row))
    return [queue.clear(), waiting.set(0)], enqueue, pair, take


def _take_tap(view, player_hold, width):
    queue = L.s3k_input_taps
    restore = [V['s3k_held_' + direction].set(queue[index]) for index, direction in enumerate(DIRECTIONS, 4)]
    # a disconnect can leave a down press from the other half of a chord. it still holds down on delivery
    down_held = queue[7] | queue[8] if view['interpolated'] else queue[7]
    boost_steers = _boost_steers(view, player_hold, queue[8], down_held)
    ordinary = [
        when(queue[1], [V.s3k_held_jump.set(1), V.z_prev.set(0), V.s3k_jump_queued.change(-1)]),
        when(queue[2], [
            # a queued edge proves the release even if the previous tick missed it or pause reseeded x_prev
            V.s3k_spring_boost_block.set(0),
            when(V.air_boost_ticks.eq(0), [V.s3k_boost_direction.set(0)]),
            V.s3k_held_boost.set(1), V.x_prev.set(0), V.s3k_boost_queued.change(-1),
        ]),
        when(queue[1] | (queue[3] & boost_steers), [restore, V.down_prev.set(queue[7])]),
    ]
    return when((queue.length > 0) & (~V.s3k_tap_wait | (queue.length > width)), [
        when(queue[9], [
            V.s3k_super_chord.set(V.s3k_pair_ready), V.s3k_pair_queued.change(-1),
            V.s3k_held_jump.set(0), V.s3k_held_boost.set(0),
        ], else_=ordinary),
        when(queue[8], [V.s3k_held_down.set(1), V.down_prev.set(0), V.s3k_down_queued.change(-1)]),
        repeat(width, [queue.remove(1)]),
    ])


def _release_sample(pad_live):
    release = [V['s3k_sample_' + action].set(0) for action in ACTIONS]
    if pad_live:
        native = [V['s3k_sample_' + action].set(V['s3k_pad_' + action]) for action in ACTIONS]
        return [when(V.s3k_input_cancel.eq(3), native, else_=release)]
    return release


def _chord_input(declarations, procedures, eligible, unlocked, taps, view, player_hold):
    chord, cancel = V.s3k_super_chord, V.s3k_input_cancel
    ready, pair = V.s3k_pair_ready, V.s3k_pair_queued
    down, down_queued = V.s3k_down_raw, V.s3k_down_queued
    declarations.extend(named(name) for name in ('s3k_super_chord', 's3k_input_cancel', 's3k_pair_ready',
                                                 's3k_pair_queued', 's3k_down_raw', 's3k_down_queued'))
    discard, enqueue, promote, take = taps
    expire = [chord.set(0), pair.set(0), down_queued.set(0), discard]
    # seed physics too, even if a chord was masking a held button when focus changed
    reset = [cancel.set(0), ready.set(0), down.set(V.s3k_sample_down), V.down_prev.set(V.s3k_sample_down),
             V.z_prev.set(V.s3k_sample_jump), V.x_prev.set(V.s3k_sample_boost)]
    sample, candidates, consume, singles = [], [], [promote], [enqueue]
    # a carrier can skip the transformation check. never forward the last tick's chord
    deliver = [chord.set(0), when(down_queued > 0, [V.s3k_held_down.set(0)]), V.down_prev.set(V.s3k_held_down)]
    for action in ('boost', 'jump'):
        held = V['s3k_held_' + action]
        physical = V['s3k_sample_' + action]
        fields = ['s3k_' + action + '_' + suffix for suffix in ('raw', 'fresh', 'wait', 'queued', 'spent')]
        declarations.extend(named(field) for field in fields)
        raw, fresh, wait, queued, spent = (V[field] for field in fields)
        reset.extend([raw.set(physical), fresh.set(0), spent.set(spent & physical)])
        sample.extend([fresh.set(physical & ~raw), raw.set(physical), when(~raw, [spent.set(0)])])
        candidates.append(raw & (fresh | wait))
        singles.append(wait.set(fresh & ready & ~spent))
        clear_button = [wait.set(0), queued.set(0)]
        expire.extend(clear_button)
        consume.extend([spent.set(1), wait.set(0)])
        deliver.append(when((queued > 0) | spent, [held.set(0)]))
    # the web host can remove a controller's down press after sampling a keyboard boost
    if _boost_toggle(view):
        declarations.extend([named('s3k_boost_without_down'), named('s3k_replacement_steer')])
        # a held pad can hide a fresh keyboard boost while a pair waits for delivery
        masked = V.hfr_web_menu & V.s3k_boost_spent & (pair > 0)
        sample.append(when(V.s3k_boost_fresh | masked, [
            V.s3k_boost_without_down.set(_boost_steers(view, player_hold, None, None)),
            V.s3k_replacement_steer.set(_boost_steers(view, player_hold, V.s3k_sample_down & ~down, V.s3k_sample_down)),
        ]))
    candidate = candidates[0] | candidates[1] | (pair > 0)
    check = [ready.set(candidate & eligible)]
    if _boost_toggle(view):
        # a pad can mask a replacement jump for one more sample after a full queue spent both buttons.
        # save eligibility before this frame's ticks without making the masked press a real candidate
        replacement = V.s3k_replacement_ready
        declarations.append(named('s3k_replacement_ready'))
        reset.append(replacement.set(0))
        sample.insert(0, replacement.set(V.hfr_web_menu & V.s3k_boost_fresh & V.s3k_jump_spent & V.s3k_boost_spent))
        check = [replacement.set((candidate | replacement) & eligible), ready.set(candidate & replacement)]
    deliver.append(take)
    read, clear = call('s3k_read_controls'), call('s3k_clear_input')
    procedures.extend([
        procedure('s3k_clear_input', [
            when(cancel > 1, _release_sample(view['gamepad'])),
            expire, reset,
        ], comment='Web release (2) drops all inputs. Native blur (3) keeps the gamepad. Reset (1) keeps held keys.'),
        procedure('s3k_input_reset', [read, cancel.set(0), clear, call('s3k_input_poll')],
                  comment='A button held through a reset is not a fresh press.'),
        procedure('s3k_input_sample', [
            when(cancel > 1, [clear]),
            read,
            when(cancel.eq(1), [clear], else_=[
                sample,
                when(unlocked, [
                    check,
                    when(ready & candidates[0] & candidates[1], consume, else_=singles),
                ], else_=expire),
                down.set(V.s3k_sample_down),
            ]),
        ], comment='Sample once per display frame, even with no ticks. Give a fresh airborne button one more '
                   'sample to overlap the other. Rows save Jump, Boost, Boost steering, Left, Right, Up, Down, '
                   'a new Down press and a chord flag. Only the last waiting row can become a chord. '
                   f'Keep the first {MAX_TAPS} rows if ticks stall. A pair spends both buttons until release.'),
    ])
    return [when(cancel > 0, [clear]),
            [V['s3k_held_' + action].set(V['s3k_sample_' + action]) for action in ACTIONS],
            when(unlocked, deliver, else_=expire)]


def _unlocked(control_lock, level_started):
    # carriers, tails assists and the sand arrival still read ordinary presses. only eligible() excludes those holds
    live = V.mode.eq('play') & V.s3k_dead.eq(0) & V.s3k_over.eq(0) & V.s3k_transition_lock.eq(0)
    live = live & V.s3k_ring_hold.eq(0) & ~V.hurt_active & V.s3k_time_over.eq(0)
    if control_lock:
        live = live & ~V.s3k_ctrl_locked
    if level_started:
        # the timer isn't a lock. death egg's escape stops it & he still runs
        live = live & V.s3k_level_started.eq(1)
    return live


# pad_live: only a build whose view loads the gamepad extension (engine/core/view.py) reads the pad
def create_input(view, *, super_forms=False, control_lock=False, player_hold=False, level_started=False):
    pad_live = view['gamepad']
    # a & b first, so jump reads them back
    pads = ['a', 'b', 'start', 'select', *ACTIONS]
    declarations = [named('s3k_held_' + action, False) for action in ACTIONS]
    target = 's3k_sample_' if super_forms else 's3k_held_'
    if super_forms:
        declarations.extend(named(target + action, False) for action in ACTIONS)
    if pad_live:
        declarations += [named('s3k_pad_' + id) for id in pads] + [named('menu_start_prev')]
    pad_reads = {
        'left': _button('left') | _stick(1, -1),
        'right': _button('right') | _stick(1, 1),
        'up': _button('up') | _stick(2, PAD_STICK_Y_UP),
        'down': _button('down') | _stick(2, -PAD_STICK_Y_UP),
        'a': _button('a'),
        'b': _button('b'),
        'jump': V.s3k_pad_a | V.s3k_pad_b,
        'boost': _button('x') | _button('y') | _button('rt'),
        'start': _button('start'),
        'select': _button('select'),
    }
    # the pad reads 0 while GAMEPAD is off or none is connected; each action is held when its layout key or its pad
    # input is
    # * key state cannot change within a tick, so every read of an action in the tick sees what the poll saw
    if pad_live:
        # the web shell owns its remapped pad from the first poll, even before the saved options load
        pad_enabled = V.opt_pad & ~V.hfr_web_menu if view['interpolated'] else V.opt_pad
        poll = [
            when(pad_enabled & gamepad.connected('any'),
                 [V['s3k_pad_' + id].set(pad_reads[id]) for id in pads],
                 else_=[V['s3k_pad_' + id].set(0) for id in pads]),
            [V[target + action].set(key(V['s3k_key_' + action]) | V['s3k_pad_' + action]) for action in ACTIONS],
        ]
    else:
        poll = [V[target + action].set(key(V['s3k_key_' + action])) for action in ACTIONS]
    procedures = []
    if super_forms:
        from engine.player.super_forms import eligible

        ready = eligible(view['zoneId'], control_lock=control_lock, player_hold=player_hold, level_started=level_started)
        procedures.append(procedure('s3k_read_controls', poll))
        live = _unlocked(control_lock, level_started)
        taps = _tap_queue(declarations, view, player_hold)
        poll = _chord_input(declarations, procedures, ready, live, taps, view, player_hold)
    # only sonic boosts: a characters build reads the boost key as released for tails & knuckles (engine/player/characters.py)
    if characters_live(view):
        poll = [poll, when(~V.s3k_char.eq(0), [V.s3k_held_boost.set(0)])]
    if _boost_toggle(view):
        poll.append(when(~V.hfr_allow_boost, [V.s3k_held_boost.set(0)]))
    notes = []
    if super_forms:
        notes.append(
            'Read one sample of taps per tick. Only Jump or a usable Boost restores its directions. '
            'Keep Down presses in order. Only the row with a physical Down edge can start a stomp. '
            'A new Boost press picks its own direction unless an air boost is still running.'
        )
    procedures.append(procedure('s3k_input_poll', poll, comment=' '.join(notes) or None))

    # a menu key w/ its pad stand-ins, read from the poll's values
    def menu_key(name):
        read = key(name)
        if pad_live and name in PAD_FOR:
            for id in PAD_FOR[name]:
                read = read | V['s3k_pad_' + id]
        return read

    # a menu key's press edge against the held state the clock recorded last tick
    def edge(name, prev):
        return menu_key(name) & ~V[prev]

    procedures.append(procedure('s3k_menu_keys_record', [
        V.enter_prev.set(menu_key('enter')),
        [V['menu_' + k + '_prev'].set(menu_key(k)) for k in ['z', 'space', 'q', 'r', 'm', 'x']],
        V.menu_f_prev.set(key('f')) if view['interpolated'] else [],
        V.menu_o_prev.set(key('o')),
        [V['menu_' + k + '_prev'].set(menu_key(k + ' arrow')) for k in ['up', 'down', 'left', 'right']],
        V.menu_start_prev.set(V.s3k_pad_start) if pad_live else [],
    ]))

    return {'declarations': declarations, 'procedures': procedures, 'menuKey': menu_key, 'edge': edge, 'padLive': pad_live}
