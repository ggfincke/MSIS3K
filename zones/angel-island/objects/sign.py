# zones/angel-island/objects/sign.py
# angel island's one end sign: the fire breath fight's (engine/objects/end_sign.py), its hidden monitors & the act 1 results on act 2's map

from engine.core.tables import read_table
from engine.core.blocks import V
from engine.objects.end_sign import end_sign, hidden_monitors
from engine.objects.rows import get

# Obj_HiddenMonitor's act 2 rows in the fight's window (placements 162-174): the landed sign reveals the one it lands in
# & sends the rest inert w/ sfx_GroundSlide ($7E)
HIDDEN_MONITORS = read_table('zones/angel-island/assets/tables/objects-sign.json', 'HIDDEN_MONITORS', list, 6)


def _monitor_rows(c):
    if not c['has'](2):
        return []
    # a zone twin keys spans by int act, a json case by '2'
    spans = c['spans']
    first, last = (spans[2] if 2 in spans else spans['2'])['objects']
    return [first + i for i, row in enumerate(c['rows'][first - 1:last])
            if row['kind'] == 'monitor' and row.get('source') in HIDDEN_MONITORS]


_monitors = hidden_monitors(rows=_monitor_rows)


# the sign drops at the defeated body's x (the boss row, aiz_boss_row; Obj_EndSignControlDoSign)
def _sign_x(c=None):
    return get('x', V.aiz_boss_row)


# the fight's end sign, shared by the objects (SIGN['objects']: boss.py's family places its spawn, fall & landing) and
# the game (SIGN['game']: game.py's act clear, sign drop & results end). it keys on the shown act (apparent_act), so act
# 1's clear on act 2's map drops it and its results end in aiz_act_relabel (engine/objects/end_sign.py act_relabel, game.py's)
SIGN = end_sign(prefix='aiz', sign_x=_sign_x, apparent_act=True, falling=_monitors['falling'], landed=_monitors['landed'])


# the level restart's respawn tail: the sign & its stub go and every hidden monitor waits hidden again
def sign_respawn(c):
    return [SIGN['objects']['respawnTail'](c), *_monitors['reset'](c)] if c['has'](2) else []
