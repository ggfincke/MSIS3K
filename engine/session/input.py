# engine/session/input.py
# poll the keyboard & turbowarp's gamepad once a tick into the held actions, and give the menus pad-aware keys

from engine.core.blocks import DEFAULT_KEYS, V, gamepad, gt, key, lt, named, procedure, when
from engine.player.characters import characters_live

# the standard mapping's buttons as the gamepad extension numbers them (from 1): A & B jump, X, Y & RT boost, Start acts
# as enter, A confirms and B or Select backs in the menus
PAD = {'a': 1, 'b': 2, 'x': 3, 'y': 4, 'rt': 8, 'select': 9, 'start': 10, 'up': 13, 'down': 14, 'left': 15, 'right': 16}
# the left stick moves once past half its travel
PAD_STICK = 0.5
# the left stick's vertical axis (2) reads negative pushed up: gamepad.js passes the browser's standard-mapping axes as is
PAD_STICK_Y_UP = -1

ACTIONS = list(DEFAULT_KEYS)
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


# pad_live: only a build whose view loads the gamepad extension (engine/core/view.py) reads the pad
def create_input(view):
    pad_live = view['gamepad']
    # a & b first, so jump reads them back
    pads = ['a', 'b', 'start', 'select', *ACTIONS]
    declarations = [named('s3k_held_' + action, False) for action in ACTIONS]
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
            [V['s3k_held_' + action].set(key(V['s3k_key_' + action]) | V['s3k_pad_' + action]) for action in ACTIONS],
        ]
    else:
        poll = [V['s3k_held_' + action].set(key(V['s3k_key_' + action])) for action in ACTIONS]
    # only sonic boosts: a characters build reads the boost key as released for tails & knuckles (engine/player/characters.py)
    if characters_live(view):
        poll = [poll, when(~V.s3k_char.eq(0), [V.s3k_held_boost.set(0)])]
    if view['interpolated']:
        poll.append(when(~V.hfr_allow_boost, [V.s3k_held_boost.set(0)]))
    procedures = [procedure('s3k_input_poll', poll)]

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
