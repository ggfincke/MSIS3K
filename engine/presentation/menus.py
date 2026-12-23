# engine/presentation/menus.py
# the menus' model: the key layouts, the pause slide, the title's & options' rows and which option rows a build can act on

from engine.core.blocks import DEFAULT_KEYS
from engine.session.progress import takes_code_for

# the gameplay actions a key layout binds, and the layouts' keys in that order; layout 1 is the default
# * engine/presentation/stage.py labels the layouts in this order; engine/game.py runs the menus on these
KEY_ACTIONS = list(DEFAULT_KEYS)
KEY_LAYOUTS = [
    [DEFAULT_KEYS[action] for action in KEY_ACTIONS],
    ['a', 'd', 'w', 's', 'j', 'k'],
    ['left arrow', 'right arrow', 'up arrow', 'down arrow', 'a', 's'],
]


# a key's name: an arrow by its direction, anything else as typed, both in capitals
def _key_name(key):
    return key.removesuffix(' arrow').upper()


# a layout's names from its scratch keys in DEFAULT_KEYS order (left, right, up, down, jump, boost): the option label,
# each action's key (move as ARROWS or the letters up-left-down-right as WASD reads) & the controls column (shown)
# * the play page footer (tools/play/player-browser.mjs) & the zones' key cues read the same names
def key_names(layout):
    left, right, up, down, jump, boost = layout[:6]
    arrows = [left, right, up, down] == ['left arrow', 'right arrow', 'up arrow', 'down arrow']
    move = 'ARROWS' if arrows else ''.join(_key_name(key) for key in (up, left, down, right))
    named = {'move': move, 'jump': _key_name(jump), 'boost': _key_name(boost),
             'up': _key_name(up), 'down': _key_name(down),
             'spin': _key_name(down) + ' + ' + _key_name(jump)}
    return {'label': move + ' + ' + named['jump'] + '/' + named['boost'], **named,
            'shown': [move, named['jump'], named['boost'], named['down'], named['spin']]}


# the pause panel's slide in, in ticks; menu_anim counts up to it
PAUSE_SLIDE_TICKS = 10
# the title's rows in screen order
# * engine/presentation/stage.py labels the same rows: START, (ENTER CODE), (ACT SELECT), OPTIONS, CONTROLS & (CHARACTER),
# which shows the picked mode (engine/player/characters.py MODE_LABELS)
TITLE_ROWS = ['start', 'code', 'acts', 'options', 'controls', 'character']


# the rows a build shows: act select needs a build holding both acts, ENTER CODE a build that takes a code
# (engine/session/progress.py takes_code_for, by the zone's manifest id, standalone & the multi-zone project's multi) and
# CHARACTER a characters build (engine/player/characters.py characters_live), last so every older row keeps its number
def title_rows_for(both, id, standalone=False, multi=None, characters=False):
    return [row for row in TITLE_ROWS
            if (both or row != 'acts') and (row != 'code' or takes_code_for(id, standalone, multi))
            and (characters or row != 'character')]


# retain the original ten-point settings and let each channel return to its exact default
VOLUME_DEFAULTS = {'music_volume': 95, 'sfx_volume': 32, 'voice_volume': 46}
VOLUME_STEPS = {name: sorted({*range(0, 101, 10), level}) for name, level in VOLUME_DEFAULTS.items()}

# the options rows in screen order, each the variable it steps
# * engine/presentation/stage.py labels & draws the same rows
OPTION_ROWS = ['hfr_smooth', 'opt_shake', 'opt_flash', 'opt_timer', 'opt_detail', 'opt_keys', 'opt_pad', 'music_volume',
               'sfx_volume', 'opt_voice', 'voice_volume']


# a row is live when the build can act on it: smooth motion only in the display-rate build, the gamepad only where the
# view loads its extension (turbowarp); a dead row is greyed and the cursor skips it
def option_live(id, view):
    if id == 'hfr_smooth':
        return view['interpolated']
    if id == 'opt_pad':
        return view['gamepad']
    return True
