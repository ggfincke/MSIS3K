# zones/mushroom-hill/world/act2_custom.py
# synchronize act 2's late-arena custom layout and chunks across state 8, checkpoint 13 and respawn rollback

import struct
from pathlib import Path

from engine.core.blocks import L, V, call, floor, list_, procedure, repeat, when
from engine.core.js_compat import js_loads
from zones.mushroom_hill.manifest import manifest

ROOT = Path(__file__).resolve().parents[3]
ACT2_DECODED = ROOT / manifest['decoded'] / 'act2'
# synthetic chunk ids where custom chunks ($45-$57) sit above normal chunks (0-255) in act2_chunk_tiles & cellTable
CUSTOM_CHUNK_BASE = 256
# MHZ2_BackgroundInit / MHZ2_BackgroundEvent (loc_551EE, loc_55250, loc_5527A) thresholds in positive source coordinates
STATE8_X = 0x3700
STATE8_Y_CANCEL = 0x500
STATE8_Y_COMMIT = 0x420


def _custom_chunk_span():
    level = js_loads((ACT2_DECODED / 'level.json').read_text(encoding='utf-8'))
    loads = level['artSets']['custom']['loads']
    entry = next(item for item in loads if item['kind'] == 'chunks')
    return entry['offset'], entry['offset'] + entry['count']


def _remap_chunk(chunk_id, cus_lo, cus_hi):
    if cus_lo <= chunk_id < cus_hi:
        return CUSTOM_CHUNK_BASE + (chunk_id - cus_lo)
    return chunk_id


def append_custom_chunks(data):
    """Append act 2's 19 custom late-arena chunks ($45-$57) onto collision_data(2)['tiles'] at ids 256-274."""
    cus_lo, cus_hi = _custom_chunk_span()
    custom_bytes = (ACT2_DECODED / 'art/custom/chunks/combined.bin').read_bytes()
    chunk_slice = custom_bytes[cus_lo * 128:cus_hi * 128]
    if len(chunk_slice) != (cus_hi - cus_lo) * 128:
        raise ValueError('Unexpected Mushroom Hill act 2 custom chunk table size')
    extra_words = list(struct.unpack(f'>{len(chunk_slice) // 2}H', chunk_slice))
    if any((word & 1023) >= 768 for word in extra_words):
        raise ValueError('MHZ act 2 custom chunk collision reference exceeds Solid_MHZ block range')
    if len(data['tiles']) != CUSTOM_CHUNK_BASE * 64:
        raise ValueError('Unexpected Mushroom Hill act 2 base chunk count before custom append')
    return {**data, 'tiles': [*data['tiles'], *extra_words]}


def late_arena_edits(normal_layout):
    """Derive every late-arena cell that changes when MHZ_Custom_Layout and Chunks/Custom.kos load."""
    width = manifest['acts']['2']['widthChunks']
    height = manifest['acts']['2']['heightChunks']
    if len(normal_layout) != width * height:
        raise ValueError('Mushroom Hill act 2 foreground layout dimensions disagree with manifest')
    cus_lo, cus_hi = _custom_chunk_span()
    custom_fg = js_loads((ACT2_DECODED / 'art/custom/layout.json').read_text(encoding='utf-8'))['foreground']
    rows = custom_fg['rows']
    if custom_fg['widthChunks'] != width or len(rows) > height:
        raise ValueError('Mushroom Hill act 2 custom layout dimensions disagree with normal layout')
    # MHZ_Custom_Layout zeroes columns west of $3600 (col 108); keep west columns intact for wide-view overscan
    first_col = min(c for row in rows for c, chunk in enumerate(row) if chunk != 0)
    if first_col != 0x3600 // 128:
        raise ValueError(f'Unexpected Mushroom Hill custom layout start column {first_col}')
    edits = []
    for r, row in enumerate(rows):
        for c in range(first_col, width):
            old_chunk = normal_layout[r * width + c]
            new_chunk = _remap_chunk(row[c], cus_lo, cus_hi)
            if old_chunk != new_chunk:
                edits.append((r * width + c + 1, r, c, old_chunk, new_chunk))
    return edits


def declarations(normal_layout):
    """Stage lists holding the 1-based act2_layout cell indices and their normal/custom chunk ids."""
    edits = late_arena_edits(normal_layout)
    return [
        list_('mhz2_custom_cell', [cell for cell, *_ in edits]),
        list_('mhz2_custom_old', [old for *_, old, _ in edits]),
        list_('mhz2_custom_new', [new for *_, new in edits]),
    ]


def include_custom(hooks, normal_layout):
    """Register every custom late-arena chunk in terrain runs and invalidate the stamp cache on toggle."""
    by_cell = {(r, c): new for _, r, c, _, new in late_arena_edits(normal_layout)}
    previous = hooks.get('drawnAt')

    def drawn_at(row, column):
        chunks = list(previous(row, column)) if previous else []
        extra = by_cell.get((row, column))
        if extra is not None and extra not in chunks:
            chunks.append(extra)
        return chunks

    return {**hooks, 'drawnAt': drawn_at, 'key': [*hooks.get('key', []), V.mhz2_custom_active]}


def stage_state(c):
    if not c['has'](2):
        return {}
    return {'mhz2_bg_routine': 0, 'mhz2_custom_active': 0, 'mhz2_custom_i': 0}


def _rewrite_layout(source_list, active_flag, next_routine):
    i = V.mhz2_custom_i
    return [
        i.set(1),
        repeat(L.mhz2_custom_cell.length, [
            L.act2_layout.replace(L.mhz2_custom_cell[i], L[source_list][i]),
            i.change(1),
        ]),
        V.mhz2_custom_active.set(active_flag),
        V.mhz2_bg_routine.set(next_routine),
    ]


def procedures(c):
    if not c['has'](2):
        return []
    # game y is negative downwards, so source y = floor(0 - player_y)
    px = floor(V.player_x)
    py = floor(0 - V.player_y)
    in_entry = ~(px < STATE8_X) & (py < STATE8_Y_CANCEL)
    commit_now = ~(py > STATE8_Y_COMMIT) | V.grounded.eq(1)
    # checkpoint load runs before physics moves the player back from the death location
    saved_y = 0 - V.checkpoint_y
    saved_entry = ~(V.checkpoint_x < STATE8_X) & (saved_y < STATE8_Y_CANCEL)

    apply_custom = procedure(
        'mhz2_apply_custom', _rewrite_layout('mhz2_custom_new', 1, 16),
        label='apply act 2 custom arena',
        comment='Write MHZ_Custom_Layout late-arena chunks ($45-$57 remapped to 256-274) into act2_layout so collision and terrain update together.',
    )
    restore_normal = procedure(
        'mhz2_restore_normal', _rewrite_layout('mhz2_custom_old', 0, 0),
        label='restore act 2 normal layout',
        comment='Roll back MHZ_Custom_Layout cells to normal act 2 chunks on stage load or respawn before checkpoint 13.',
    )
    sync_custom = procedure(
        'mhz2_sync_custom', [
            when(saved_entry, [
                # post 13 at $2e8 saves the player 24 pixels higher, inside the custom arena
                when(~(saved_y > STATE8_Y_COMMIT), [
                    when(~V.mhz2_custom_active.eq(1), [call('mhz2_apply_custom')], else_=[V.mhz2_bg_routine.set(16)]),
                ], else_=[
                    when(V.mhz2_custom_active.eq(1), [call('mhz2_restore_normal')]),
                    V.mhz2_bg_routine.set(8),
                ]),
            ], else_=[
                when(V.mhz2_custom_active.eq(1), [call('mhz2_restore_normal')], else_=[V.mhz2_bg_routine.set(0)]),
            ]),
        ],
        label='sync act 2 arena layout',
        comment='Match MHZ2_BackgroundInit on load and respawn: commit custom at checkpoint 13, arm state 8 in the upper shaft, or roll back to normal.',
    )
    bg_event_tick = procedure(
        'mhz2_bg_event_tick', [
            when(V.mhz2_bg_routine.eq(0), [
                when(in_entry, [V.mhz2_bg_routine.set(8)]),
            ], else_=[
                when(V.mhz2_bg_routine.eq(8), [
                    when(~(py < STATE8_Y_CANCEL), [V.mhz2_bg_routine.set(0)], else_=[
                        when(commit_now, [call('mhz2_apply_custom')]),
                    ]),
                ]),
            ]),
        ],
        label='update act 2 arena state',
        comment='MHZ2_BackgroundEvent state 8: arm at x >= $3700 & y < $500, cancel at y >= $500, or commit custom layout at y <= $420 or when grounded.',
    )
    return [apply_custom, restore_normal, sync_custom, bg_event_tick]
