# zones/launch-base/world/act2_layout.py
# prepare the launch site's foreground and close the passage left by the act handoff

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, call, floor, list_, procedure, repeat, when
from engine.player.characters import MODE, characters_live

WIDTH = 154
PASSAGE_COLUMN, TEMPLATE_COLUMN, SIZE = read_table(
    'zones/launch-base/assets/tables/world-act2_layout.json', 'PASSAGE', tuple, 3)
SEAM_FRAME, APPROACH, CLOSED = 0, 1, 2


def _offset(column, row):
    return row * WIDTH + column


def adjust_foreground(data):
    """Apply the seven permanent Adjust_LBZ2Layout writes to the freshly decoded foreground."""
    if data['widthChunks'] != WIDTH:
        raise ValueError('Launch Base act 2 foreground stride changed')
    layout = data['layout'].copy()
    # the copies run first, since one reads a cell the writes then replace
    for column, row, from_column, from_row in read_table('zones/launch-base/assets/tables/world-act2_layout.json', 'COPIES', tuple, 4):
        layout[_offset(column, row)] = layout[_offset(from_column, from_row)]
    for column, row, chunk in read_table('zones/launch-base/assets/tables/world-act2_layout.json', 'WRITES', tuple, 3):
        layout[_offset(column, row)] = chunk
    return {**data, 'layout': layout}


def handoff_cells(layout):
    """Keep the original entrance for a later act handoff in the same project."""
    cells = [layout[_offset(PASSAGE_COLUMN + column, row)] for row in range(SIZE) for column in range(SIZE)]
    return list_('lbz2_handoff_passage', cells)


def include_passage(hooks, layout):
    """Include both passage layouts in each priority's occupied cells and redraw on a change."""
    previous = hooks.get('drawnAt')

    def drawn_at(row, column):
        chunks = previous(row, column) if previous else []
        if row < SIZE and PASSAGE_COLUMN <= column < PASSAGE_COLUMN + SIZE:
            return [*chunks, layout[_offset(TEMPLATE_COLUMN + column - PASSAGE_COLUMN, row)]]
        return chunks

    return {**hooks, 'drawnAt': drawn_at, 'key': [*hooks.get('key', []), V.lbz2_entrance_phase.eq(CLOSED)]}


def _passage(restore_handoff):
    read, write = V.lbz2_passage_source, V.lbz2_passage_destination
    source = L.lbz2_handoff_passage if restore_handoff else L.act2_layout
    next_row = [] if restore_handoff else [read.change(WIDTH - SIZE)]
    return [
        read.set(1 if restore_handoff else TEMPLATE_COLUMN + 1), write.set(PASSAGE_COLUMN + 1),
        repeat(SIZE, [
            repeat(SIZE, [L.act2_layout.replace(write, source[read]), read.change(1), write.change(1)]),
            *next_row, write.change(WIDTH - SIZE),
        ]),
        V.lbz2_entrance_phase.set(SEAM_FRAME if restore_handoff else CLOSED),
    ]


def _procedures(c):
    if not c['has'](2):
        return []
    closing = procedure('lbz2_close_passage', _passage(False), label='close the act entrance',
                        comment='Copy six rows from the far-right foreground template into the entrance. Both collision paths read this map.')
    if not c['both']:
        return [closing]
    return [closing, procedure('lbz2_restore_passage', _passage(True), label='restore the handoff entrance',
                               comment='Keep the original act entrance in place while the players arrive from the first act.')]


def _screen_tick(c):
    if not c['both']:
        return []
    crossed = ~((floor(V.player_x) % 65536) < 0x60A)
    if characters_live(c['view']):
        crossed = V.s3k_character.eq(MODE['knuckles']) | crossed
    phase = V.lbz2_entrance_phase
    # the native handoff runs in the background event, after that frame's foreground event
    return for_act(c['acts'], 2, [when(phase.eq(SEAM_FRAME), [phase.set(APPROACH)], else_=[
        when(phase.eq(APPROACH) & crossed, [call('lbz2_close_passage')]),
    ])])


game = {
    'stageState': lambda c: dict.fromkeys(('lbz2_entrance_phase', 'lbz2_passage_source',
                                           'lbz2_passage_destination'), 0) if c['has'](2) else {},
    'gameProcedures': _procedures,
    'cameraTick': _screen_tick,
    'afterSwap': lambda c: [call('lbz2_restore_passage')] if c['both'] else [],
}
