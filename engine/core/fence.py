# engine/core/fence.py
# move world sprites past vanilla scratch's fence through an oversized costume

import hashlib

from engine.core.blocks import V, block, costume, go, stamp

# scratch fences a move by the current costume's bounds, and a costume switch never re-fences, so a
# sprite that switches to this costume, moves, then switches back can sit partly or wholly off stage
# * the costume is never drawn: every placement restores the real costume inside one warp procedure
FENCE_COSTUME = 'hydro-fence'
SIZE = 2048
_SVG = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}" viewBox="0 0 {SIZE} {SIZE}">'
        f'<path fill="#000" d="M0 0h{SIZE}v{SIZE}H0z"/></svg>').encode()
_ASSET_ID = hashlib.md5(_SVG).hexdigest()
fence_costume = {
    'record': {'name': FENCE_COSTUME, 'assetId': _ASSET_ID, 'md5ext': _ASSET_ID + '.svg', 'dataFormat': 'svg',
               'rotationCenterX': SIZE // 2, 'rotationCenterY': SIZE // 2},
    'bytes': _SVG,
}

# placements run one at a time inside warp procedures, so every sprite can share one stage slot
HELD = 's3k_fence_costume'


def fence_declarations(view):
    return [{'id': HELD, 'kind': 'variable', 'name': HELD, 'initialValue': 0}] if view['fencing'] else []


# * the build appends the fence as every fenced sprite's last costume, and scratch wraps costume number 0 to the last
# one, so switching to the number 0 reaches the fence by index instead of scanning every costume name for it
def placer(view):
    if not view['fencing']:
        return go

    def place(x, y):
        current = block('looks_costumenumbername', {}, {'NUMBER_NAME': 'number'})
        return [V[HELD].set(current), costume(0), go(x, y), costume(V[HELD])]

    return place


# a stamp of costume index at (x,y): a fenced build moves w/ the fence costume, then switches to the real one to stamp
# * the stamping sprite stays hidden, so the fence costume never shows
def stamper(view):
    if not view['fencing']:
        return lambda x, y, index: [costume(index), go(x, y), stamp()]
    return lambda x, y, index: [costume(0), go(x, y), costume(index), stamp()]
