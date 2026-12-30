# scratch_edition/sk/runtime.py
# generate the stock-Scratch optical loader, clone wrapper and bytecode VM blocks for &K

from dataclasses import dataclass
import json
from typing import Any

from scratch_edition import actor as base_actor
from scratch_edition import blocks as B
from scratch_edition.sk import bytecode as BC
from scratch_edition.sk import stored

PRINTABLE_ASCII = (
    ' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~'
)
PACK_ALPHABET = stored.PACK_ALPHABET
SHEETS_SPRITE = 'Level data sheets'
PROBE_SPRITE = 'Level byte probe'


@dataclass(frozen=True)
class RuntimeLayout:
    """Record IDs and field lists wired into the injected SK compact runtime."""

    shared_record_ids: tuple[int, ...]
    table_archive_id: int
    command_archive_id: int
    map_fields: dict[str, tuple[str, ...]]
    all_field_names: tuple[str, ...]
    record_directory: dict[str, list]
    pack_acts: dict[str, list]
    sheet_costumes: list[dict]
    probe_costume: dict


class _ExistingScope:
    """Declaration & ID scope backed by live Stage and target dicts in an sb3 project."""

    def __init__(self, stage: dict, target: dict, used_ids: set[str]):
        self.stage = stage
        self.target = target
        self.used_ids = used_ids
        self._counter = 0
        self.ids: dict[tuple[str, int, str], str] = {}
        self._index_target(stage)
        if target is not stage:
            self._index_target(target)

    def _index_target(self, owner: dict) -> None:
        tname = owner['name']
        for vid, (name, _) in (owner.get('variables') or {}).items():
            self.ids[(tname, B.VARIABLE, name)] = vid
            self.used_ids.add(vid)
        for lid, (name, _) in (owner.get('lists') or {}).items():
            self.ids[(tname, B.LIST, name)] = lid
            self.used_ids.add(lid)
        for bid, name in (owner.get('broadcasts') or {}).items():
            self.ids[(tname, B.BROADCAST, name)] = bid
            self.used_ids.add(bid)

    def alloc_id(self) -> str:
        while True:
            cand = B.short_id(self._counter)
            self._counter += 1
            if cand not in self.used_ids:
                self.used_ids.add(cand)
                return cand

    def ensure_var(self, owner: dict, name: str, initial: Any = 0) -> str:
        key = (owner['name'], B.VARIABLE, name)
        if key in self.ids:
            return self.ids[key]
        vid = self.alloc_id()
        owner.setdefault('variables', {})[vid] = [name, initial]
        self.ids[key] = vid
        return vid

    def ensure_list(self, owner: dict, name: str, items: list | None = None) -> str:
        key = (owner['name'], B.LIST, name)
        if key in self.ids:
            if items is not None:
                owner['lists'][self.ids[key]][1] = list(items)
            return self.ids[key]
        lid = self.alloc_id()
        owner.setdefault('lists', {})[lid] = [name, list(items or [])]
        self.ids[key] = lid
        return lid

    def ensure_broadcast(self, name: str) -> str:
        key = (self.stage['name'], B.BROADCAST, name)
        if key in self.ids:
            return self.ids[key]
        bid = self.alloc_id()
        self.stage.setdefault('broadcasts', {})[bid] = name
        self.ids[key] = bid
        return bid

    def declaration(self, kind: int, name: str) -> str:
        for owner in (self.target['name'], self.stage['name']):
            if (owner, kind, name) in self.ids:
                return self.ids[(owner, kind, name)]
        what = {B.VARIABLE: 'variable', B.LIST: 'list', B.BROADCAST: 'broadcast'}[kind]
        raise KeyError(f'{self.target["name"]}: undeclared {what} {name!r}')

    def first_message(self) -> str:
        for (_, kind, name) in self.ids:
            if kind == B.BROADCAST:
                return name
        return ''

    def menu_default(self, opcode: str, socket: str) -> str:
        if socket == 'COSTUME' and self.target.get('costumes'):
            return self.target['costumes'][0]['name']
        if socket == 'SOUND_MENU' and self.target.get('sounds'):
            return self.target['sounds'][0]['name']
        return base_actor.MENU_DEFAULTS.get(socket, '')


class _LiveEmitter(B.Emitter):
    """Emitter that allocates collision-free IDs directly into an existing sb3 target."""

    def __init__(self, scope: _ExistingScope):
        self.scope = scope
        self.blocks = scope.target.setdefault('blocks', {})
        self.comments = scope.target.setdefault('comments', {})

    def new_id(self) -> str:
        return self.scope.alloc_id()


def _collect_all_ids(project: dict) -> set[str]:
    used: set[str] = set()
    for target in project.get('targets', ()):
        for bucket in ('blocks', 'variables', 'lists', 'broadcasts', 'comments'):
            used.update((target.get(bucket) or {}).keys())
    return used


def _emit_proc(emitter: _LiveEmitter, proccode: str, *arguments: str, body, warp: bool = True,
               at: tuple[int, int] = (0, 0), note: B.Note | None = None) -> str:
    script = base_actor.Script(
        hat='procedures_definition', body=body, at=at, note=note,
        proccode=proccode, arguments=arguments, warp=warp,
    )
    with B.recording() as statements:
        script.body()
    top = base_actor._emit_definition(emitter, script)
    if script.note is not None:
        emitter.attach(top, script.note)
    emitter.blocks[top]['next'] = emitter.stack(statements, top)
    return top


def _binary_dispatch(selector_var: str, items: list[Any], emit_leaf, lo: int = 0, hi: int | None = None) -> None:
    """Emit a balanced binary decision tree over 1-based selector indices lo+1..hi."""
    if hi is None:
        hi = len(items)
    if lo >= hi:
        return
    if hi - lo == 1:
        emit_leaf(items[lo], lo + 1)
        return
    mid = (lo + hi) // 2
    with B.if_(B.lt(B.var(selector_var), mid + 1)):
        _binary_dispatch(selector_var, items, emit_leaf, lo, mid)
    with B.else_():
        _binary_dispatch(selector_var, items, emit_leaf, mid, hi)


def _push_8_dispatch(selector_var: str, exprs: list[Any]) -> None:
    """Dispatch up to N value-stack pushes in 8-way batches using a single custom block."""
    groups = [exprs[i:i + 8] for i in range(0, len(exprs), 8)]
    if not groups:
        return

    def emit_group(group, _group_idx):
        padded = [*group, *(B.text('') for _ in range(8 - len(group)))]
        B.call('push value %s %s %s %s %s %s %s %s %s', B.var(selector_var), *padded)

    if len(groups) == 1:
        emit_group(groups[0], 1)
        return
    B.set_('sk_vm_tmp', B.floor((B.var(selector_var) - 1) / 8) + 1)
    _binary_dispatch('sk_vm_tmp', groups, emit_group)


# --- optical sheet & byte probe sprites ---


def _build_sheets_sprite(stage: dict, layout: RuntimeLayout, used_ids: set[str], layer: int) -> dict:
    sprite = {
        'isStage': False, 'name': SHEETS_SPRITE, 'variables': {}, 'lists': {}, 'broadcasts': {},
        'blocks': {}, 'comments': {}, 'currentCostume': 0,
        'costumes': [dict(c) for c in layout.sheet_costumes],
        'sounds': [], 'volume': 100, 'layerOrder': layer,
        'visible': False, 'x': -204, 'y': 170, 'size': 200, 'direction': 90,
        'draggable': False, 'rotationStyle': 'all around',
    }
    scope = _ExistingScope(stage, sprite, used_ids)
    for name in ('sheet tile zero', 'sheet tile slot', 'sheet tile col', 'sheet tile row'):
        scope.ensure_var(sprite, name, 0)
    emitter = _LiveEmitter(scope)

    def on_show():
        B.set_('sheet tile zero', B.var('level page number') - 1)
        with B.if_(B.lt(B.var('sheet tile zero'), '0')):
            B.set_('sheet tile zero', B.num('0'))
        B.set_('sheet tile slot', B.var('sheet tile zero') % 15)
        B.set_('sheet tile col', B.var('sheet tile slot') % 5)
        B.set_('sheet tile row', B.floor(B.var('sheet tile slot') / 5))
        B.clear_effects()
        B.switch_costume(B.floor(B.var('sheet tile zero') / 15) + 1)
        B.go_to(-204 - B.var('sheet tile col') * 408, 170 + B.var('sheet tile row') * 340)
        B.show()
        B.go_to_layer('front')
        B.broadcast('sample the displayed data')
        B.broadcast('hide level data page')

    def on_hide():
        B.hide()
        B.switch_costume(B.num('1'))
        B.set_('level page number', B.num('0'))

    base_actor._emit_script(emitter, base_actor.Script(
        hat='event_whenbroadcastreceived', body=on_show, at=(48, 48),
        fields={'BROADCAST_OPTION': 'show level data page'},
        note=B.Note(
            '2048x1024 4-bit optical sheet at size=200%, rc=(1,1). 5x3 tiles of 408x340 (69,360 B/tile, '
            '1,040,400 B/sheet). Queue the probe and then hide in the same scheduler pass, even if the probe yields.',
            at=(480, 48), size=(360, 120),
        ),
    ))
    base_actor._emit_script(emitter, base_actor.Script(
        hat='event_whenbroadcastreceived', body=on_hide, at=(48, 680),
        fields={'BROADCAST_OPTION': 'hide level data page'},
    ))
    return sprite


def _build_probe_sprite(stage: dict, layout: RuntimeLayout, used_ids: set[str], layer: int) -> dict:
    sprite = {
        'isStage': False, 'name': PROBE_SPRITE, 'variables': {}, 'lists': {}, 'broadcasts': {},
        'blocks': {}, 'comments': {}, 'currentCostume': 0,
        'costumes': [dict(layout.probe_costume)],
        'sounds': [], 'volume': 100, 'layerOrder': layer,
        'visible': False, 'x': -204, 'y': 170, 'size': 100, 'direction': 90,
        'draggable': False, 'rotationStyle': 'all around',
    }
    scope = _ExistingScope(stage, sprite, used_ids)
    for name, val in (
        ('level byte cursor', 0), ('level byte end', 0), ('level tile end', 0), ('level tile number', 0),
        ('level tile offset', 0), ('scan finished', 0), ('level byte', 0), ('level nibble', 0),
        ('probe mask colour', 16711680),
    ):
        scope.ensure_var(sprite, name, val)
    emitter = _LiveEmitter(scope)

    palette_checks = (
        ('#000000', '0'), ('#0000ff', '3'), ('#000058', '1'), ('#ffffff', '15'),
        ('#0000a8', '2'), ('#00ff00', '4'), ('#00ffa8', '6'), ('#00ffff', '7'),
        ('#00ff58', '5'), ('#ff0000', '8'), ('#ff00a8', '10'), ('#ffffa8', '14'),
        ('#ff0058', '9'), ('#ffff00', '12'), ('#ffff58', '13'),
    )

    def read_nibble():
        first_hex, first_val = palette_checks[0]
        with B.if_(B.color_touching(B.var('probe mask colour'), first_hex)):
            B.set_('level nibble', B.num(first_val))
        for hex_col, val in palette_checks[1:]:
            with B.elif_(B.color_touching(B.var('probe mask colour'), hex_col)):
                B.set_('level nibble', B.num(val))
        with B.else_():
            B.set_('level nibble', B.num('11'))

    def position_probe():
        B.set_('level tile offset', B.var('level byte cursor') % 69360)
        B.go_to(-204 + B.var('level tile offset') % 204 * 2, 170 - B.floor(B.var('level tile offset') / 204))

    def scan_tile():
        position_probe()
        # stock can yield at a loop edge or a custom block call. keep the whole nibble inline
        with B.repeat_until(B.or_(B.eq(B.var('level page number'), 0),
                                  B.eq(B.var('level byte cursor'), B.var('level tile end')))):
            read_nibble()
            with B.if_(B.eq(B.var('probe mask colour'), 16711680)):
                B.set_('level byte', B.var('level nibble') * 16)
                B.set_('probe mask colour', B.num('65280'))
            with B.else_():
                B.append('level page buffer', B.var('level byte') + B.var('level nibble'))
                B.set_('probe mask colour', B.num('16711680'))
                B.change('level byte cursor', 1)
                with B.if_(B.eq(B.var('level byte cursor') % 204, 0)):
                    position_probe()
                with B.else_():
                    B.change_x('2')

    def on_fetch():
        B.clear('level page buffer')
        B.set_('probe mask colour', B.num('16711680'))
        B.set_('level byte cursor', B.var('packed byte start'))
        B.set_('level byte end', B.var('level byte cursor') + B.var('packed byte count'))
        with B.if_(B.gt(B.var('packed byte count'), '2048')):
            B.set_('level byte end', B.var('level byte cursor') + 2048)
        with B.repeat_until(B.eq(B.var('level byte cursor'), B.var('level byte end'))):
            B.set_('level tile number', B.floor(B.var('level byte cursor') / 69360) + 1)
            B.set_('level tile end', B.var('level tile number') * 69360)
            with B.if_(B.gt(B.var('level tile end'), B.var('level byte end'))):
                B.set_('level tile end', B.var('level byte end'))
            B.set_('scan finished', 0)
            B.set_('level page number', B.var('level tile number'))
            B.broadcast('show level data page')
            B.wait_until(B.eq(B.var('scan finished'), 1))

    def on_sample():
        B.call('scan level tile')
        B.set_('scan finished', 1)

    _emit_proc(emitter, 'scan level tile', body=scan_tile, at=(48, 48), note=B.Note(
        'Read the red and green masks in turn. If Scratch pauses after a nibble, the sheet hides and clears '
        'the page number. Keep the high nibble and resume with the same mask when the sheet returns.',
        at=(980, 48), size=(340, 150),
    ))
    base_actor._emit_script(emitter, base_actor.Script(
        hat='event_whenbroadcastreceived', body=on_fetch, at=(1020, 1160),
        fields={'BROADCAST_OPTION': 'fetch level data symbols'},
    ))
    base_actor._emit_script(emitter, base_actor.Script(
        hat='event_whenbroadcastreceived', body=on_sample, at=(1760, 1160),
        fields={'BROADCAST_OPTION': 'sample the displayed data'},
        note=B.Note(
            'Wait for this scan to return before requesting another page, even if the sheet has already hidden.',
            at=(2180, 1160), size=(340, 110),
        ),
    ))
    return sprite


# --- optical loader procedures injected on Simulation ---


def _emit_loader_procs(emitter: _LiveEmitter, layout: RuntimeLayout, has_bytecode: bool) -> None:
    x0, y0 = 26000, 48

    def read_digit():
        B.set_('sk_lvl_sym', B.item('sk_encoded_bytes', B.var('sk_lvl_pos')))
        B.change('sk_lvl_pos', 1)

    def read_number():
        B.set_('sk_lvl_num', 0)
        with B.repeat(B.var('sk_lvl_digits')):
            B.call('read next byte')
            B.set_('sk_lvl_num', B.var('sk_lvl_num') * 255 + B.var('sk_lvl_sym'))

    def decode_stream():
        B.clear('sk_field_buf')
        B.set_('sk_lvl_width', B.item('pack widths', B.var('sk_lvl_stream')))
        B.set_('sk_lvl_low', B.item('pack lows', B.var('sk_lvl_stream')))
        B.set_('sk_lvl_count', B.item('pack counts', B.var('sk_lvl_stream')))
        B.set_('sk_lvl_scale', B.item('pack scales', B.var('sk_lvl_stream')))
        B.set_('sk_lvl_text', B.item('pack text flags', B.var('sk_lvl_stream')))
        B.set_('sk_lvl_pos', B.var('sk_lvl_offset'))
        with B.if_(B.eq(B.var('sk_lvl_width'), B.num(0))):
            B.set_('sk_lvl_val', B.var('sk_lvl_low'))
            with B.if_(B.eq(B.var('sk_lvl_text'), B.num(stored.FLAG_TEXT))):
                B.set_('sk_lvl_out', B.item('pack strings', B.var('sk_lvl_val')))
            with B.elif_(B.eq(B.var('sk_lvl_text'), B.num(stored.FLAG_FLOAT_TEXT))):
                B.set_('sk_lvl_out', B.item('pack strings', B.var('sk_lvl_val')) + 0)
            with B.else_():
                B.set_('sk_lvl_out', B.var('sk_lvl_val') / B.var('sk_lvl_scale'))
            with B.repeat(B.var('sk_lvl_count')):
                B.append('sk_field_buf', B.var('sk_lvl_out'))
        with B.else_():
            with B.repeat_until(B.eq(B.length('sk_field_buf'), B.var('sk_lvl_count'))):
                B.call('read next byte')
                with B.if_(B.eq(B.var('sk_lvl_sym'), B.num(255))):
                    B.set_('sk_lvl_digits', 2)
                    B.call('read map number')
                    B.set_('sk_lvl_len', B.var('sk_lvl_num'))
                    B.set_('sk_lvl_digits', 3)
                    B.call('read map number')
                    B.set_('sk_lvl_dist', B.var('sk_lvl_num'))
                    with B.repeat(B.var('sk_lvl_len')):
                        B.append('sk_field_buf', B.item('sk_field_buf', B.length('sk_field_buf') - B.var('sk_lvl_dist') + 1))
                with B.else_():
                    B.set_('sk_lvl_val', B.var('sk_lvl_sym'))
                    with B.repeat(B.var('sk_lvl_width') - 1):
                        B.call('read next byte')
                        B.set_('sk_lvl_val', B.var('sk_lvl_val') * 255 + B.var('sk_lvl_sym'))
                    B.change('sk_lvl_val', B.var('sk_lvl_low'))
                    with B.if_(B.eq(B.var('sk_lvl_text'), B.num(stored.FLAG_TEXT))):
                        B.append('sk_field_buf', B.item('pack strings', B.var('sk_lvl_val')))
                    with B.elif_(B.eq(B.var('sk_lvl_text'), B.num(stored.FLAG_FLOAT_TEXT))):
                        B.append('sk_field_buf', B.item('pack strings', B.var('sk_lvl_val')) + 0)
                    with B.else_():
                        B.append('sk_field_buf', B.var('sk_lvl_val') / B.var('sk_lvl_scale'))

    def copy_field_to_list():
        # caller sets sk_copy_i = 1 and sk_copy_len = length(sk_field_buf) once to keep every leaf minimal
        def emit_copy(field_name, _idx):
            with B.repeat(B.var('sk_copy_len')):
                B.append(field_name, B.item('sk_field_buf', B.var('sk_copy_i')))
                B.change('sk_copy_i', 1)

        _binary_dispatch('sk_field_idx', list(layout.all_field_names), emit_copy)

    def unpack_group():
        # geometry pages always precede directory and command pages
        B.set_('sk_field_idx', 1)
        with B.repeat(B.length('pack field names')):
            B.set_('sk_dir_slot', (B.arg('group') - 1) * B.length('pack field names') + B.var('sk_field_idx'))
            B.set_('sk_lvl_stream', B.item('pack field streams', B.var('sk_dir_slot')))
            with B.if_(B.gt(B.var('sk_lvl_stream'), 0)):
                B.set_('sk_lvl_offset', B.item('pack field offsets', B.var('sk_dir_slot')))
                B.call('decode field')
                B.set_('sk_copy_i', 1)
                B.set_('sk_copy_len', B.length('sk_field_buf'))
                B.call('append field to list')
                B.clear('sk_field_buf')
            B.change('sk_field_idx', 1)

    def collect_batch():
        with B.if_(B.not_(B.eq(B.length('level page buffer'), B.var('packed byte count')))):
            B.set_('sk_rec_ok', B.num(0))
        B.set_('sk_xfer_row', 1)
        with B.repeat(B.length('level page buffer')):
            B.set_('sk_lvl_sym', B.item('level page buffer', B.var('sk_xfer_row')))
            B.append('sk_encoded_bytes', B.var('sk_lvl_sym'))
            B.change('sk_adler_a', B.var('sk_lvl_sym'))
            B.change('sk_adler_b', B.var('sk_adler_a'))
            B.change('sk_xfer_row', 1)
        B.set_('sk_adler_a', B.var('sk_adler_a') % 65521)
        B.set_('sk_adler_b', B.var('sk_adler_b') % 65521)
        B.clear('level page buffer')
        B.change('sk_xfer_cur', B.var('packed byte count'))
        B.set_('sk_xfer_rem', B.var('sk_xfer_rem') - B.var('packed byte count'))

    def read_record_once():
        B.clear('sk_encoded_bytes')
        B.clear('level page buffer')
        B.set_('sk_adler_a', 1)
        B.set_('sk_adler_b', 0)
        B.set_('sk_rec_ok', 1)
        B.set_('sk_xfer_cur', B.item('record start directory', B.var('sk_rec_id')))
        B.set_('sk_xfer_rem', B.item('record size directory', B.var('sk_rec_id')))
        with B.repeat_until(B.eq(B.var('sk_xfer_rem'), B.num(0))):
            B.set_('packed byte start', B.var('sk_xfer_cur'))
            B.set_('packed byte count', B.var('sk_xfer_rem'))
            with B.if_(B.gt(B.var('packed byte count'), 2048)):
                B.set_('packed byte count', 2048)
            B.broadcast_and_wait('fetch level data symbols')
            B.call('check probe bytes')
        with B.if_(B.not_(B.eq(B.var('sk_adler_b') * 65536 + B.var('sk_adler_a'),
                              B.item('record adler directory', B.var('sk_rec_id'))))):
            B.set_('sk_rec_ok', B.num(0))

    def fetch_record():
        B.set_('sk_rec_id', B.arg('id'))
        with B.if_(B.gt(B.item('record size directory', B.var('sk_rec_id')), 0)):
            B.set_('sk_rec_ok', 0)
            with B.repeat_until(B.eq(B.var('sk_rec_ok'), 1)):
                B.call('scan record')
                with B.if_(B.eq(B.var('sk_rec_ok'), 0)):
                    B.clear('sk_encoded_bytes')
        with B.else_():
            B.clear('sk_encoded_bytes')

    def split_rows():
        B.clear('sk_decoded_rows')
        B.set_('sk_row_i', 1)
        B.set_('sk_row_txt', '')
        with B.repeat(B.length('sk_encoded_bytes')):
            B.set_('sk_row_ch', B.item('sk_encoded_bytes', B.var('sk_row_i')))
            with B.if_(B.eq(B.var('sk_row_ch'), B.num(0))):
                B.append('sk_decoded_rows', B.var('sk_row_txt'))
                B.set_('sk_row_txt', '')
            with B.else_():
                B.set_('sk_row_txt', B.join(B.var('sk_row_txt'), B.letter_of(B.var('sk_row_ch') - 31, PRINTABLE_ASCII)))
            B.change('sk_row_i', 1)
        B.clear('sk_encoded_bytes')

    def read_pack_int():
        B.set_('sk_pack_num', 0)
        with B.repeat(B.arg('digits')):
            B.set_('sk_pack_digit', B.index_of('sk_pack_alpha', B.letter_of(B.var('sk_pack_pos'), B.var('sk_pack_buf'))))
            B.change('sk_pack_pos', 1)
            B.set_('sk_pack_num', B.var('sk_pack_num') * 67 + (B.var('sk_pack_digit') - 1))

    def unpack_value_table():
        # decodes sk_pack_buf into sk_field_buf (matching scratch_edition/stored.py _encode_values)
        B.clear('sk_field_buf')
        B.set_('sk_pack_pos', 1)
        B.set_('sk_pack_prev', 0)
        with B.repeat_until(B.gt(B.var('sk_pack_pos'), B.length_of(B.var('sk_pack_buf')))):
            B.set_('sk_pack_sym', B.index_of('sk_pack_alpha', B.letter_of(B.var('sk_pack_pos'), B.var('sk_pack_buf'))))
            B.change('sk_pack_pos', 1)
            with B.if_(B.lt(B.var('sk_pack_sym'), 46)):
                B.change('sk_pack_prev', B.var('sk_pack_sym') - 23)
                B.append('sk_field_buf', B.var('sk_pack_prev'))
            with B.elif_(B.lt(B.var('sk_pack_sym'), 62)):
                B.call('read packed digits %s', 1)
                B.change('sk_pack_prev', (B.var('sk_pack_sym') - 46) * 67 + B.var('sk_pack_num') - 535)
                B.append('sk_field_buf', B.var('sk_pack_prev'))
            with B.elif_(B.lt(B.var('sk_pack_sym'), 64)):
                B.call('read packed digits %s', 2)
                B.change('sk_pack_prev', (B.var('sk_pack_sym') - 62) * 4489 + B.var('sk_pack_num') - 4488)
                B.append('sk_field_buf', B.var('sk_pack_prev'))
            with B.elif_(B.eq(B.var('sk_pack_sym'), B.num(64))):
                B.call('read packed digits %s', 1)
                with B.repeat(B.var('sk_pack_num') + 1):
                    B.append('sk_field_buf', B.var('sk_pack_prev'))
            with B.elif_(B.eq(B.var('sk_pack_sym'), B.num(65))):
                B.call('read packed digits %s', 1)
                with B.repeat(B.var('sk_pack_num') + 1):
                    B.change('sk_pack_prev', 1)
                    B.append('sk_field_buf', B.var('sk_pack_prev'))
            with B.else_():
                B.call('read packed digits %s', 1)
                with B.if_(B.eq(B.var('sk_pack_sym'), B.num(66))):
                    B.change('sk_pack_num', 1)
                B.set_('sk_row_txt', '')
                with B.repeat(B.var('sk_pack_num')):
                    B.set_('sk_row_txt', B.join(B.var('sk_row_txt'), B.letter_of(B.var('sk_pack_pos'), B.var('sk_pack_buf'))))
                    B.change('sk_pack_pos', 1)
                with B.if_(B.eq(B.var('sk_pack_sym'), B.num(66))):
                    B.set_('sk_pack_prev', B.var('sk_row_txt') + 0)
                    B.append('sk_field_buf', B.var('sk_pack_prev'))
                with B.else_():
                    B.append('sk_field_buf', B.var('sk_row_txt'))

    directory_columns = (*stored.PACK_TABLES, 'pack strings', 'pack field names')
    command_columns = ('sk_cmd_ops', 'sk_cmd_operands')
    kinds = layout.record_directory['record kinds']

    def unpack_columns(columns):
        for index, name in enumerate(columns, 1):
            B.set_('sk_pack_buf', B.item('sk_decoded_rows', index))
            B.call('decode table values')
            B.set_('sk_copy_i', 1)
            with B.repeat(B.length('sk_field_buf')):
                B.append(name, B.item('sk_field_buf', B.var('sk_copy_i')))
                B.change('sk_copy_i', 1)
        B.clear('sk_field_buf')
        B.clear('sk_decoded_rows')
        B.set_('sk_pack_buf', '')

    def unpack_code_page():
        B.clear('sk_field_buf')
        B.set_('sk_pack_buf', B.item('sk_decoded_rows', 1))
        B.set_('sk_pack_pos', 1)
        with B.repeat_until(B.gt(B.var('sk_pack_pos'), B.length_of(B.var('sk_pack_buf')))):
            B.set_('sk_pack_sym', B.index_of('sk_pack_alpha', B.letter_of(B.var('sk_pack_pos'), B.var('sk_pack_buf'))))
            B.change('sk_pack_pos', 1)
            with B.if_(B.lt(B.var('sk_pack_sym'), 35)):
                B.append('sk_field_buf', B.var('sk_pack_sym'))
            with B.elif_(B.lt(B.var('sk_pack_sym'), 63)):
                B.call('read packed digits %s', 1)
                B.append('sk_field_buf', 35 + (B.var('sk_pack_sym') - 35) * 67 + B.var('sk_pack_num'))
            with B.elif_(B.lt(B.var('sk_pack_sym'), 65)):
                B.call('read packed digits %s', 2)
                B.append('sk_field_buf', 1911 + (B.var('sk_pack_sym') - 63) * 4489 + B.var('sk_pack_num'))
            with B.else_():
                B.call('read packed digits %s', B.var('sk_pack_sym') - 64)
                B.set_('sk_lvl_dist', B.length('sk_field_buf') - B.var('sk_pack_num') - 1)
                B.call('read packed digits %s', 1)
                B.set_('sk_lvl_len', B.var('sk_pack_num') + 3)
                with B.if_(B.eq(B.var('sk_pack_sym'), B.num(67))):
                    B.change('sk_lvl_len', 1)
                with B.repeat(B.var('sk_lvl_len')):
                    B.change('sk_lvl_dist', 1)
                    B.append('sk_field_buf', B.item('sk_field_buf', B.var('sk_lvl_dist')))
        B.set_('sk_code_cursor', B.item('record code starts', B.var('sk_rec_id')))
        B.set_('sk_copy_i', 1)
        with B.repeat(B.length('sk_field_buf')):
            B.replace('sk_cmd_program', B.var('sk_code_cursor'), B.item('sk_field_buf', B.var('sk_copy_i')))
            B.change('sk_code_cursor', 1)
            B.change('sk_copy_i', 1)
        B.clear('sk_field_buf')
        B.clear('sk_decoded_rows')
        B.set_('sk_pack_buf', '')

    def fetch_code():
        # shared code and map loaders occupy fixed PCs. a return can land on a different page
        B.set_('sk_code_page', len(kinds))
        with B.repeat_until(B.not_(B.gt(B.item('record code starts', B.var('sk_code_page')), B.var('sk_vm_pc')))):
            B.change('sk_code_page', -1)
        with B.if_(B.lt(B.item('record code starts', B.var('sk_code_page')), 1)):
            B.stop('all')
        B.call('load checked record %s', B.var('sk_code_page'))
        B.call('split table rows')
        B.call('read command page')

    def load_act():
        B.set_('sk_next_map', B.index_of('pack acts', B.join(
            B.item('pack zones', B.var('s3k_zone_index')), B.join('/', B.var('s3k_act')))))
        with B.if_(B.eq(B.var('sk_next_map'), 0)):
            B.stop('all')
        B.set_('sk_resident_map', 0)
        B.set_('sk_resident_act', 0)
        B.set_('sk_previous_mode', B.var('mode'))
        B.set_('mode', 'loading')
        B.call('clear map data')
        if has_bytecode:
            B.set_('sk_map_page', B.item('pack command records', B.var('sk_next_map')))
            with B.repeat(B.item('pack command counts', B.var('sk_next_map'))):
                first = B.item('record code starts', B.var('sk_map_page'))
                with B.if_(B.eq(B.item('sk_cmd_program', first), 0)):
                    B.call('load checked record %s', B.var('sk_map_page'))
                    B.call('split table rows')
                    B.call('read command page')
                B.change('sk_map_page', 1)
        B.set_('sk_map_page', B.item('pack first records', B.var('sk_next_map')))
        with B.repeat(B.item('pack record counts', B.var('sk_next_map'))):
            B.call('load checked record %s', B.var('sk_map_page'))
            B.call('unpack field group %s', B.var('sk_map_page'))
            B.clear('sk_encoded_bytes')
            B.change('sk_map_page', 1)
        B.set_('packed byte start', 0)
        B.set_('packed byte count', 0)
        B.set_('sk_resident_act', B.var('s3k_act'))
        B.set_('sk_resident_map', B.var('sk_next_map'))
        B.set_('mode', B.var('sk_previous_mode'))

    batches = {}
    for name in sorted({name for fields in layout.map_fields.values() for name in fields}):
        if name.startswith('obj_'):
            group = 'objects'
        elif name.startswith(('act1_', 'act2_', 'act3_')):
            group = 'collision'
        elif '_terrain_' in name:
            group = 'terrain'
        elif name.startswith(('s3k_', 'sk_', 'bird_', 'water_')):
            group = 'shared actors'
        else:
            group = name.partition('_')[0] + ' data'
        batches.setdefault('clear map ' + group, []).append(name)

    def clear_map():
        for label in batches:
            B.call(label)

    def clear_batch(names):
        for name in names:
            B.clear(name)

    def read_columns(kind, start, procedure):
        B.set_('sk_map_page', start)
        with B.repeat(kinds.count(kind)):
            B.call('load checked record %s', B.var('sk_map_page'))
            B.call('split table rows')
            B.call(procedure)
            B.change('sk_map_page', 1)

    def open_archive():
        B.clear('sk_pack_alpha')
        B.set_('sk_copy_i', 1)
        with B.repeat(len(PACK_ALPHABET)):
            B.append('sk_pack_alpha', B.letter_of(B.var('sk_copy_i'), PACK_ALPHABET))
            B.change('sk_copy_i', 1)
        B.clear('level page buffer')
        B.broadcast_and_wait('hide level data page')
        for name in layout.all_field_names:
            if not any(name in fields for fields in layout.map_fields.values()):
                B.clear(name)
        B.call('clear map data')
        read_columns('table archive', layout.table_archive_id, 'read level directory')
        if has_bytecode:
            B.set_('sk_vm_pc', 0)
            read_columns('command archive', layout.command_archive_id, 'read command dictionary')
            with B.repeat(sum(layout.record_directory['record code counts'])):
                B.append('sk_cmd_program', 0)
            B.set_('sk_map_page', layout.command_archive_id + kinds.count('command archive'))
            with B.repeat(kinds.count('shared commands')):
                B.call('load checked record %s', B.var('sk_map_page'))
                B.call('split table rows')
                B.call('read command page')
                B.change('sk_map_page', 1)
        for rec_id in layout.shared_record_ids:
            B.call('load checked record %s', rec_id)
            B.call('unpack field group %s', rec_id)
            B.clear('sk_encoded_bytes')
        B.call('load active map')
        B.set_('sk_map_ready', 1)

    _emit_proc(emitter, 'read next byte', body=read_digit, at=(x0, y0))
    _emit_proc(emitter, 'read map number', body=read_number, at=(x0, y0 + 220))
    _emit_proc(emitter, 'decode field', body=decode_stream, at=(x0, y0 + 480))
    _emit_proc(emitter, 'append field to list', body=copy_field_to_list, at=(x0 + 700, y0))
    _emit_proc(emitter, 'unpack field group %s', 'group', body=unpack_group, at=(x0 + 700, y0 + 600))
    _emit_proc(emitter, 'check probe bytes', body=collect_batch, at=(x0 + 1400, y0))
    _emit_proc(emitter, 'scan record', body=read_record_once, warp=False, at=(x0 + 1400, y0 + 480))
    _emit_proc(emitter, 'load checked record %s', 'id', body=fetch_record, warp=False, at=(x0 + 1400, y0 + 1100))
    _emit_proc(emitter, 'split table rows', body=split_rows, at=(x0 + 2100, y0))
    _emit_proc(emitter, 'read packed digits %s', 'digits', body=read_pack_int, at=(x0 + 2100, y0 + 520))
    _emit_proc(emitter, 'decode table values', body=unpack_value_table, at=(x0 + 2100, y0 + 820))
    _emit_proc(emitter, 'read level directory', body=lambda: unpack_columns(directory_columns), at=(x0 + 2800, y0))
    if has_bytecode:
        _emit_proc(emitter, 'read command dictionary', body=lambda: unpack_columns(command_columns),
                   at=(x0 + 2800, y0 + 3000))
        _emit_proc(emitter, 'read command page', body=unpack_code_page, at=(x0 + 2800, y0 + 4000))
        _emit_proc(emitter, 'find command page', body=fetch_code, warp=False, at=(x0 + 2800, y0 + 6200))
    for label, names in batches.items():
        _emit_proc(emitter, label, body=lambda batch=names: clear_batch(batch))
    _emit_proc(emitter, 'clear map data', body=clear_map, at=(x0 + 4700, y0))
    _emit_proc(emitter, 'load active map', body=load_act, warp=False, at=(x0 + 3500, y0), note=B.Note(
        'Stop the clock while loading. A failed checksum retries the same page before any field on it is decoded.',
        at=(x0 + 4020, y0), size=(340, 100),
    ))
    _emit_proc(emitter, 'open level archive', body=open_archive, warp=False, at=(x0 + 3500, y0 + 960), note=B.Note(
        'Boot-time optical sheet loader. Runs once inside the active Simulation clone so template lists stay empty on save.',
        at=(x0 + 4020, y0 + 960), size=(340, 110),
    ))


# --- bytecode VM interpreter procedures injected on Simulation ---


def _emit_native_calls(emitter, dispatch, waiting, pop1):
    """Send calls that can wait back to the driver with their arguments still on the stack."""
    def emit_native_call(entry, _idx):
        proccode, arg_ids = entry
        for k in reversed(range(len(arg_ids))):
            pop1(f'sk_vm_p{k}')
        mutation = {
            'tagName': 'mutation', 'children': [], 'proccode': proccode,
            'argumentids': json.dumps(list(arg_ids), separators=(',', ':')),
        }
        B._statement('procedures_call', {aid: B.var(f'sk_vm_p{k}') for k, aid in enumerate(arg_ids)}, None, mutation)

    deferred = [entry for entry in dispatch.native_procs if entry[0] in waiting]
    if dispatch.native_procs:
        def dispatch_native(entry, index):
            if entry in deferred:
                B.set_('sk_vm_pause', deferred.index(entry) + 1)
            else:
                emit_native_call(entry, index)

        _emit_proc(emitter, 'call native procedure',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.native_procs, dispatch_native),
                   at=(35500, 48))
    return deferred, emit_native_call


def _emit_vm_procs(emitter: _LiveEmitter, dispatch: BC.DispatchTables, waiting: set[str]) -> None:
    x0, y0 = 32000, 48

    def pop1(dest: str = 'sk_vm_a'):
        B.set_('sk_vm_len', B.length('sk_vm_stack'))
        B.set_(dest, B.item('sk_vm_stack', B.var('sk_vm_len')))
        B.remove('sk_vm_stack', B.var('sk_vm_len'))

    def pop2():
        pop1('sk_vm_b')
        pop1('sk_vm_a')

    def push_8():
        B.set_('sk_vm_idx', B.arg('row') % 8)
        with B.if_(B.lt(B.var('sk_vm_idx'), 4)):
            with B.if_(B.lt(B.var('sk_vm_idx'), 2)):
                with B.if_(B.lt(B.var('sk_vm_idx'), 1)):
                    B.append('sk_vm_stack', B.arg('eighth'))
                with B.else_():
                    B.append('sk_vm_stack', B.arg('first'))
            with B.elif_(B.lt(B.var('sk_vm_idx'), 3)):
                B.append('sk_vm_stack', B.arg('second'))
            with B.else_():
                B.append('sk_vm_stack', B.arg('third'))
        with B.elif_(B.lt(B.var('sk_vm_idx'), 6)):
            with B.if_(B.lt(B.var('sk_vm_idx'), 5)):
                B.append('sk_vm_stack', B.arg('fourth'))
            with B.else_():
                B.append('sk_vm_stack', B.arg('fifth'))
        with B.elif_(B.lt(B.var('sk_vm_idx'), 7)):
            B.append('sk_vm_stack', B.arg('sixth'))
        with B.else_():
            B.append('sk_vm_stack', B.arg('seventh'))

    _emit_proc(
        emitter, 'push value %s %s %s %s %s %s %s %s %s',
        'row', 'first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth',
        body=push_8, at=(x0, y0),
    )

    # symbol dispatch helpers (emitted only when the corresponding table is non-empty)
    if dispatch.vars_read:
        _emit_proc(emitter, 'read variable',
                   body=lambda: _push_8_dispatch('sk_vm_arg', [B.var(n) for n in dispatch.vars_read]),
                   at=(x0, y0 + 500))
    if dispatch.vars_set:
        _emit_proc(emitter, 'write variable',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.vars_set, lambda n, _: B.set_(n, B.var('sk_vm_a'))),
                   at=(x0 + 700, y0))
    if dispatch.vars_change:
        _emit_proc(emitter, 'change variable',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.vars_change, lambda n, _: B.change(n, B.var('sk_vm_a'))),
                   at=(x0 + 700, y0 + 500))
    if dispatch.lists_item:
        _emit_proc(emitter, 'read list item',
                   body=lambda: _push_8_dispatch('sk_vm_arg', [B.item(n, B.var('sk_vm_a')) for n in dispatch.lists_item]),
                   at=(x0 + 1400, y0))
    if dispatch.lists_replace:
        _emit_proc(emitter, 'replace list item',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.lists_replace,
                                                 lambda n, _: B.replace(n, B.var('sk_vm_a'), B.var('sk_vm_b'))),
                   at=(x0 + 1400, y0 + 500))
    if dispatch.lists_add:
        _emit_proc(emitter, 'append list item',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.lists_add, lambda n, _: B.append(n, B.var('sk_vm_a'))),
                   at=(x0 + 2100, y0))
    if dispatch.lists_delete:
        _emit_proc(emitter, 'delete list item',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.lists_delete, lambda n, _: B.remove(n, B.var('sk_vm_a'))),
                   at=(x0 + 2100, y0 + 400))
    if dispatch.lists_delete_all:
        _emit_proc(emitter, 'clear selected list',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.lists_delete_all, lambda n, _: B.clear(n)),
                   at=(x0 + 2100, y0 + 800))
    if dispatch.lists_insert:
        _emit_proc(emitter, 'insert list item',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.lists_insert,
                                                 lambda n, _: B.insert(n, B.var('sk_vm_b'), B.var('sk_vm_a'))),
                   at=(x0 + 2100, y0 + 1200))
    if dispatch.lists_length:
        _emit_proc(emitter, 'read list length',
                   body=lambda: _push_8_dispatch('sk_vm_arg', [B.length(n) for n in dispatch.lists_length]),
                   at=(x0 + 2800, y0))
    if dispatch.lists_itemnum:
        _emit_proc(emitter, 'find list index',
                   body=lambda: _push_8_dispatch('sk_vm_arg', [B.index_of(n, B.var('sk_vm_a')) for n in dispatch.lists_itemnum]),
                   at=(x0 + 2800, y0 + 400))
    if dispatch.lists_contains:
        _emit_proc(emitter, 'check list membership',
                   body=lambda: _push_8_dispatch('sk_vm_arg', [B.contains(n, B.var('sk_vm_a')) for n in dispatch.lists_contains]),
                   at=(x0 + 2800, y0 + 800))

    deferred, emit_native_call = _emit_native_calls(emitter, dispatch, waiting, pop1)
    if dispatch.broadcasts:
        _emit_proc(emitter, 'send message',
                   body=lambda: _binary_dispatch('sk_vm_arg', dispatch.broadcasts, lambda m, _: B.broadcast(m)),
                   at=(x0 + 3500, y0 + 500))

    def mathop_dispatch():
        _binary_dispatch('sk_vm_arg', list(BC.MATHOP_ORDER),
                         lambda op_name, _: B.append('sk_vm_stack', B.mathop(op_name, B.var('sk_vm_a'))))

    _emit_proc(emitter, 'apply math function', body=mathop_dispatch, at=(x0 + 3500, y0 + 1000))

    def call_native():
        B.call('call native procedure')
        if deferred:
            with B.if_(B.gt(B.var('sk_vm_pause'), 0)):
                B.stop('this script')

    def step_op(op_code: int):
        if op_code == BC.OP_RETURN:
            B.set_('sk_vm_len', B.length('sk_vm_calls'))
            B.set_('sk_vm_pc', B.item('sk_vm_calls', B.var('sk_vm_len')))
            B.remove('sk_vm_calls', B.var('sk_vm_len'))
        elif op_code == BC.OP_PUSH_CONST:
            B.append('sk_vm_stack', B.var('sk_vm_arg'))
        elif op_code == BC.OP_PUSH_SLOT:
            B.append('sk_vm_stack', B.item('simulation registers', B.var('sk_vm_arg')))
        elif op_code == BC.OP_SET_SLOT:
            pop1()
            B.replace('simulation registers', B.var('sk_vm_arg'), B.var('sk_vm_a'))
        elif op_code == BC.OP_CHANGE_SLOT:
            pop1()
            B.replace('simulation registers', B.var('sk_vm_arg'),
                      B.item('simulation registers', B.var('sk_vm_arg')) + B.var('sk_vm_a'))
        elif op_code == BC.OP_PUSH_VAR and dispatch.vars_read:
            B.call('read variable')
        elif op_code == BC.OP_SET_VAR and dispatch.vars_set:
            pop1('sk_vm_a')
            B.call('write variable')
        elif op_code == BC.OP_CHANGE_VAR and dispatch.vars_change:
            pop1('sk_vm_a')
            B.call('change variable')
        elif op_code == BC.OP_LIST_ITEM and dispatch.lists_item:
            pop1('sk_vm_a')
            B.call('read list item')
        elif op_code == BC.OP_LIST_REPLACE and dispatch.lists_replace:
            pop2()
            B.call('replace list item')
        elif op_code == BC.OP_LIST_ADD and dispatch.lists_add:
            pop1('sk_vm_a')
            B.call('append list item')
        elif op_code == BC.OP_LIST_DELETE and dispatch.lists_delete:
            pop1('sk_vm_a')
            B.call('delete list item')
        elif op_code == BC.OP_LIST_DELETE_ALL and dispatch.lists_delete_all:
            B.call('clear selected list')
        elif op_code == BC.OP_LIST_INSERT and dispatch.lists_insert:
            pop2()
            B.call('insert list item')
        elif op_code == BC.OP_LIST_LENGTH and dispatch.lists_length:
            B.call('read list length')
        elif op_code == BC.OP_LIST_ITEMNUM and dispatch.lists_itemnum:
            pop1('sk_vm_a')
            B.call('find list index')
        elif op_code == BC.OP_LIST_CONTAINS and dispatch.lists_contains:
            pop1('sk_vm_a')
            B.call('check list membership')
        elif op_code == BC.OP_ADD:
            pop2()
            B.append('sk_vm_stack', B.var('sk_vm_a') + B.var('sk_vm_b'))
        elif op_code == BC.OP_SUB:
            pop2()
            B.append('sk_vm_stack', B.var('sk_vm_a') - B.var('sk_vm_b'))
        elif op_code == BC.OP_MUL:
            pop2()
            B.append('sk_vm_stack', B.var('sk_vm_a') * B.var('sk_vm_b'))
        elif op_code == BC.OP_DIV:
            pop2()
            B.append('sk_vm_stack', B.var('sk_vm_a') / B.var('sk_vm_b'))
        elif op_code == BC.OP_MOD:
            pop2()
            B.append('sk_vm_stack', B.var('sk_vm_a') % B.var('sk_vm_b'))
        elif op_code == BC.OP_ROUND:
            pop1('sk_vm_a')
            B.append('sk_vm_stack', B.round_(B.var('sk_vm_a')))
        elif op_code == BC.OP_MATHOP:
            pop1('sk_vm_a')
            B.call('apply math function')
        elif op_code == BC.OP_RANDOM:
            pop2()
            B.append('sk_vm_stack', B.random(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_JOIN:
            pop2()
            B.append('sk_vm_stack', B.join(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_LETTER_OF:
            pop2()
            B.append('sk_vm_stack', B.letter_of(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_LENGTH:
            pop1('sk_vm_a')
            B.append('sk_vm_stack', B.length_of(B.var('sk_vm_a')))
        elif op_code == BC.OP_LT:
            pop2()
            B.append('sk_vm_stack', B.lt(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_GT:
            pop2()
            B.append('sk_vm_stack', B.gt(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_EQ:
            pop2()
            B.append('sk_vm_stack', B.eq(B.var('sk_vm_a'), B.var('sk_vm_b')))
        elif op_code == BC.OP_AND:
            pop2()
            B.append('sk_vm_stack', B.and_(B.eq(B.var('sk_vm_a'), 'true'), B.eq(B.var('sk_vm_b'), 'true')))
        elif op_code == BC.OP_OR:
            pop2()
            B.append('sk_vm_stack', B.or_(B.eq(B.var('sk_vm_a'), 'true'), B.eq(B.var('sk_vm_b'), 'true')))
        elif op_code == BC.OP_NOT:
            pop1('sk_vm_a')
            B.append('sk_vm_stack', B.not_(B.eq(B.var('sk_vm_a'), 'true')))
        elif op_code == BC.OP_JUMP:
            B.set_('sk_vm_pc', B.var('sk_vm_arg'))
        elif op_code == BC.OP_JUMP_IF_FALSE:
            pop1('sk_vm_a')
            with B.if_(B.not_(B.eq(B.var('sk_vm_a'), 'true'))):
                B.set_('sk_vm_pc', B.var('sk_vm_arg'))
        elif op_code == BC.OP_JUMP_IF_TRUE:
            pop1('sk_vm_a')
            with B.if_(B.eq(B.var('sk_vm_a'), 'true')):
                B.set_('sk_vm_pc', B.var('sk_vm_arg'))
        elif op_code == BC.OP_REPEAT_PUSH:
            pop1('sk_vm_a')
            B.set_('sk_vm_a', B.round_(B.var('sk_vm_a')))
            with B.if_(B.gt(B.var('sk_vm_a'), 0)):
                B.append('sk_vm_loops', B.var('sk_vm_a'))
            with B.else_():
                B.set_('sk_vm_pc', B.var('sk_vm_arg'))
        elif op_code == BC.OP_REPEAT_NEXT:
            B.set_('sk_vm_len', B.length('sk_vm_loops'))
            B.set_('sk_vm_a', B.item('sk_vm_loops', B.var('sk_vm_len')) - 1)
            with B.if_(B.gt(B.var('sk_vm_a'), 0)):
                B.replace('sk_vm_loops', B.var('sk_vm_len'), B.var('sk_vm_a'))
                B.set_('sk_vm_pc', B.var('sk_vm_arg'))
            with B.else_():
                B.remove('sk_vm_loops', B.var('sk_vm_len'))
        elif op_code == BC.OP_POP_LOOP:
            B.remove('sk_vm_loops', B.length('sk_vm_loops'))
        elif op_code == BC.OP_CALL_BC:
            B.append('sk_vm_calls', B.var('sk_vm_pc'))
            B.set_('sk_vm_pc', B.var('sk_vm_arg'))
        elif op_code == BC.OP_CALL_NATIVE and dispatch.native_procs:
            call_native()
        elif op_code == BC.OP_BROADCAST and dispatch.broadcasts:
            B.call('send message')

    _emit_vm_driver(emitter, step_op, deferred, emit_native_call)


def _emit_vm_driver(emitter, step_op, deferred, emit_native_call):
    """Resume the fast interpreter after the caller handles a page fault or a waiting native call."""
    x0, y0 = 32000, 48

    def run_resident():
        B.set_('sk_vm_pause', 0)
        with B.if_(B.gt(B.arg('entry'), 0)):
            B.append('sk_vm_calls', B.var('sk_vm_pc'))
            B.append('sk_vm_calls', -1)
            B.set_('sk_vm_pc', B.arg('entry'))
        with B.repeat_until(B.lt(B.var('sk_vm_pc'), 1)):
            with B.if_(B.gt(B.var('sk_vm_pc'), B.length('sk_cmd_program'))):
                B.stop('all')
            B.set_('sk_vm_entry', B.item('sk_cmd_program', B.var('sk_vm_pc')))
            with B.if_(B.eq(B.var('sk_vm_entry'), 0)):
                B.set_('sk_vm_pause', -1)
                B.stop('this script')
            B.set_('sk_vm_op', B.item('sk_cmd_ops', B.var('sk_vm_entry')))
            B.set_('sk_vm_arg', B.item('sk_cmd_operands', B.var('sk_vm_entry')))
            B.change('sk_vm_pc', 1)
            _binary_dispatch('sk_vm_op', list(range(1, BC.OP_CHANGE_SLOT + 1)), lambda code, _: step_op(code))
        B.set_('sk_vm_len', B.length('sk_vm_calls'))
        B.set_('sk_vm_pc', B.item('sk_vm_calls', B.var('sk_vm_len')))
        B.remove('sk_vm_calls', B.var('sk_vm_len'))

    def run_code():
        B.call('run ready code %s', B.arg('entry'))
        with B.repeat_until(B.eq(B.var('sk_vm_pause'), 0)):
            with B.if_(B.lt(B.var('sk_vm_pause'), 0)):
                B.call('find command page')
            if deferred:
                with B.else_():
                    _binary_dispatch('sk_vm_pause', deferred, emit_native_call)
            B.call('run ready code %s', 0)
            # don't yield at the loop edge on the way back to the clock
            with B.if_(B.eq(B.var('sk_vm_pause'), 0)):
                B.stop('this script')

    _emit_proc(emitter, 'run ready code %s', 'entry', body=run_resident, at=(x0, y0 + 1800), note=B.Note(
        'Run without refresh until a missing page (-1) or a waiting procedure (positive) returns control to '
        'the loader. Entry zero resumes the saved instruction and stacks.',
        at=(x0 + 520, y0 + 1800), size=(340, 140),
    ))
    _emit_proc(emitter, 'run sk code at %s', 'entry', body=run_code, warp=False, at=(x0, y0 + 1200), note=B.Note(
        'Only wait outside the fast command loop. Scratch inherits no-refresh mode from every caller.',
        at=(x0 + 520, y0 + 1200), size=(340, 100),
    ))


# --- wiring into Simulation hats, stubs, and s3k_load_act ---


def _wrap_hat_with_clone_guard(emitter: _LiveEmitter, hat_id: str) -> None:
    """Wrap an existing hat script body in `if sk_active_clone = 1`."""
    blocks = emitter.blocks
    old_first = blocks[hat_id].get('next')
    if old_first is None:
        return
    zone_start = blocks[hat_id]['fields'].get('BROADCAST_OPTION', [None])[0] == 's3k_zone_start'
    with B.recording() as wrapper:
        with B.if_(B.eq(B.var('sk_active_clone'), B.num(1))):
            if zone_start:
                # a handoff can interrupt a bytecode call. the new clock owns fresh stacks
                B.set_('sk_vm_pc', 0)
                for name in ('sk_vm_calls', 'sk_vm_stack', 'sk_vm_loops'):
                    B.clear(name)
    if_id = emitter.block(wrapper[0], hat_id)
    blocks[hat_id]['next'] = if_id
    if zone_start:
        tail = blocks[if_id]['inputs']['SUBSTACK'][1]
        while blocks[tail].get('next') is not None:
            tail = blocks[tail]['next']
        blocks[tail]['next'] = old_first
        blocks[old_first]['parent'] = tail
    else:
        blocks[if_id]['inputs']['SUBSTACK'] = [2, old_first]
        blocks[old_first]['parent'] = if_id


def _rewire_flag_to_clone(emitter: _LiveEmitter) -> None:
    """Move Simulation's green-flag script onto a fresh clone after loading the archive."""
    blocks = emitter.blocks
    flag_ids = [
        bid for bid, blk in blocks.items()
        if isinstance(blk, dict) and blk.get('topLevel') and blk.get('opcode') == 'event_whenflagclicked'
    ]
    if len(flag_ids) != 1:
        raise ValueError('Expected one campaign clock')
    # guard every non-flag hat on Simulation so only the active clone responds
    for bid, blk in list(blocks.items()):
        if not isinstance(blk, dict) or not blk.get('topLevel'):
            continue
        if blk.get('opcode') in ('event_whenbroadcastreceived', 'event_whenkeypressed'):
            _wrap_hat_with_clone_guard(emitter, bid)

    primary_flag = flag_ids[0]
    original_body = blocks[primary_flag].get('next')

    # original template sprite: hide, signal boot phase before clone loads archive, spawn one clone
    scope = emitter.scope
    stage_name = scope.stage['name']
    has_mode = (stage_name, B.VARIABLE, 'mode') in scope.ids
    has_title_ticks = (stage_name, B.VARIABLE, 'title_ticks') in scope.ids
    with B.recording() as spawn_stmts:
        B.hide()
        if has_mode:
            B.set_('mode', 'boot')
        if has_title_ticks:
            B.set_('title_ticks', B.num(0))
        if (stage_name, B.VARIABLE, 's3k_ddz_entry') in scope.ids:
            B.set_('s3k_ddz_entry', 0)
        B.set_('s3k_zone_index', 1)
        B.set_('s3k_zone_pick', 1)
        B.set_('s3k_zone_act', 1)
        B.set_('s3k_zone_card', 0)
        B.set_('s3k_zone_shown', 0)
        B.set_('s3k_zone_carry', 0)
        B.set_('s3k_act', 1)
        B.set_('sk_active_clone', B.num(0))
        B.create_clone(B.menu('_myself_'))
    blocks[primary_flag]['next'] = emitter.stack(spawn_stmts, primary_flag)

    # active clone: mark active 1, load optical archive, then run original green-flag body
    clone_hat = emitter.add('control_start_as_clone', None, top=True)
    emitter.place(clone_hat, (blocks[primary_flag].get('x', 48) + 520, blocks[primary_flag].get('y', 48)))
    with B.recording() as boot_stmts:
        B.call('open level archive')
        B.set_('sk_active_clone', B.num(1))
    boot_head = emitter.stack(boot_stmts, clone_hat)
    blocks[clone_hat]['next'] = boot_head
    # attach original_body after the last block in boot_head
    tail = boot_head
    while blocks[tail].get('next') is not None:
        tail = blocks[tail]['next']
    if original_body is not None:
        blocks[tail]['next'] = original_body
        blocks[original_body]['parent'] = tail


def _hook_load_act(emitter: _LiveEmitter) -> None:
    """Load once before game_init, then reload pristine data on subsequent engine resets."""
    blocks = emitter.blocks
    hooks = {'prepare zone data', 's3k load act'}
    for bid, blk in list(blocks.items()):
        if not isinstance(blk, dict) or blk.get('opcode') != 'procedures_definition':
            continue
        prototype = blocks[blk['inputs']['custom_block'][1]]
        name = prototype['mutation']['proccode']
        if name not in hooks:
            continue
        hooks.remove(name)
        old_first = blk.get('next')
        with B.recording() as stmts:
            if name == 'prepare zone data':
                B.call('load active map')
                B.set_('sk_map_ready', 1)
            else:
                expected = B.join(B.item('pack zones', B.var('s3k_zone_index')), B.join('/', B.var('s3k_act')))
                same = B.eq(B.item('pack acts', B.var('sk_resident_map')), expected)
                with B.if_(B.not_(B.and_(B.eq(B.var('sk_map_ready'), 1), same))):
                    B.call('load active map')
                B.set_('sk_map_ready', 0)
        first = tail = emitter.stack(stmts, bid)
        blk['next'] = first
        while blocks[tail].get('next') is not None:
            tail = blocks[tail]['next']
        if old_first is not None:
            blocks[tail]['next'] = old_first
            blocks[old_first]['parent'] = tail
    if hooks:
        raise ValueError(f'Missing campaign loader hooks: {sorted(hooks)}')


_WAIT_OPS = {'event_broadcastandwait', 'control_wait', 'control_wait_until'}


def _waiting_procedures(blocks, compiled):
    """Trace callers before the interpreter combines otherwise unrelated native dispatch paths."""
    children = BC._children(blocks)
    calls, owners = {}, {}
    waiting = {'prepare zone data', 's3k load act'}
    for bid, block in blocks.items():
        if not isinstance(block, dict) or block['opcode'] != 'procedures_definition':
            continue
        name = blocks[block['inputs']['custom_block'][1]]['mutation']['proccode']
        calls[name] = set()
        for key in BC._subtree_ids(children, bid):
            owners[key] = name
            node = blocks[key]
            if node['opcode'] == 'procedures_call':
                calls[name].add(node['mutation']['proccode'])
            elif node['opcode'] in _WAIT_OPS:
                waiting.add(name)

    # shared instructions are pinned at boot. only the relocated map tails can fault
    entries = {pc: name for name, pc in compiled.entry_points.items()}
    entries.update({pc: owners[parent] for (parent, _), pc in compiled.branches.items()})
    for pc, _ in getattr(compiled.program, 'pages', {}).values():
        waiting.add(entries[pc])
    for pc, index in enumerate(compiled.program, 1):
        if pc in entries:
            owner = entries[pc]
        op, arg = compiled.dictionary[index - 1]
        if op == BC.OP_CALL_BC:
            calls[owner].add(entries[arg])
        elif op == BC.OP_CALL_NATIVE:
            calls[owner].add(compiled.dispatch.native_procs[arg - 1][0])
    while callers := {name for name, targets in calls.items() if targets & waiting} - waiting:
        waiting.update(callers)
    if any(owners[parent] in waiting for parent, _ in compiled.branches):
        raise ValueError('Object contact loops must use only commands pinned at boot')
    return waiting, owners


def _keep_loop_atomic(emitter, key, owner, waiting):
    """Move a native repeat out of a waiting caller without moving the statements after it."""
    blocks = emitter.blocks
    loop = blocks[key]
    parent, following = loop['parent'], loop['next']
    children = BC._children(blocks)
    children[key] = [child for child in children.get(key, ()) if child != following]
    body = BC._subtree_ids(children, key)
    writes = set()
    for child in body:
        node = blocks[child]
        op = node['opcode']
        if (op in _WAIT_OPS or op == 'control_stop' or op.startswith('argument_reporter_')
                or op == 'procedures_call' and node['mutation']['proccode'] in waiting):
            raise ValueError(f'Cannot isolate waiting loop in {owner}')
        if op == 'data_replaceitemoflist':
            writes.add(node['fields']['LIST'][0])
    label = owner + ' update ' + min(writes, default='counters').replace('_', ' ')
    if any(isinstance(node, dict) and node['opcode'] == 'procedures_prototype'
           and node['mutation']['proccode'] == label for node in blocks.values()):
        raise ValueError(f'Duplicate loop helper {label}')
    top = _emit_proc(emitter, label, body=lambda: None)
    blocks[top]['next'] = key
    loop['next'] = None
    loop['parent'] = top
    with B.recording() as statements:
        B.call(label)
    call = emitter.stack(statements, parent)
    if blocks[parent]['next'] == key:
        blocks[parent]['next'] = call
    else:
        slot = next(slot for slot in blocks[parent]['inputs'].values() if slot[1] == key)
        slot[1] = call
    blocks[call]['next'] = following
    if following:
        blocks[following]['parent'] = call


def _schedule_loads(emitter, compiled):
    blocks = emitter.blocks
    waiting, owners = _waiting_procedures(blocks, compiled)
    for key, block in list(blocks.items()):
        if not isinstance(block, dict):
            continue
        if block['opcode'] in {'procedures_prototype', 'procedures_call'}:
            mutation = block['mutation']
            if mutation['proccode'] in waiting and 'warp' in mutation:
                mutation['warp'] = 'false'
        if block['opcode'] in {'control_repeat', 'control_repeat_until'} and owners.get(key) in waiting:
            _keep_loop_atomic(emitter, key, owners[key], waiting)
    return waiting


def _wire_bytecode_stubs(emitter: _LiveEmitter, compiled: BC.CompiledTarget, waiting: set[str]) -> None:
    """Keep pinned code in warp mode, including the shared object contact branches."""
    blocks = emitter.blocks
    for (parent, key), pc in compiled.branches.items():
        with B.recording() as stmts:
            B.call('run ready code %s', pc)
        blocks[parent]['inputs'][key][1] = emitter.stack(stmts, parent)
    for def_id, proccode in compiled.compiled_defs.items():
        entry_pc = compiled.entry_points[proccode]
        with B.recording() as stmts:
            B.call('run sk code at %s' if proccode in waiting else 'run ready code %s', entry_pc)
        call_id = emitter.stack(stmts, def_id)
        blocks[def_id]['next'] = call_id


def _place_runtime(emitter, existing):
    """Keep generated interpreter stacks clear of native scripts and their editor notes."""
    blocks = emitter.blocks
    roots = {key: block for key, block in blocks.items() if isinstance(block, dict) and block.get('topLevel')}
    left = max((root.get('x', 0) for key, root in roots.items() if key in existing), default=0) + 5000
    children = {}
    for key, block in blocks.items():
        if isinstance(block, dict):
            children.setdefault(block.get('parent'), []).append(key)
    x, y = left, 48
    for key, root in roots.items():
        if key in existing:
            continue
        if y > 30_000:
            x += 4500
            y = 48
        if note := emitter.comments.get(root.get('comment')):
            note.update(x=x + 40, y=y)
            y += note['height'] + 64
        emitter.place(key, (x, y))
        stack = [key]
        while stack:
            item = stack.pop()
            stack.extend(children.get(item, ()))
            y += 96 if blocks[item]['opcode'].startswith('control_') else 56
        y += 200


def install_runtime(
    project: dict,
    sim_target: dict,
    layout: RuntimeLayout,
    compiled: BC.CompiledTarget,
) -> None:
    """Inject optical sheet sprites, loader, clone isolation and bytecode VM into project."""
    stage = next(t for t in project['targets'] if t.get('isStage'))
    used_ids = _collect_all_ids(project)
    scope = _ExistingScope(stage, sim_target, used_ids)

    # shared optical IPC declarations on Stage (kept empty on save)
    for name in ('level page number', 'packed byte start', 'packed byte count'):
        scope.ensure_var(stage, name, 0)
    scope.ensure_list(stage, 'level page buffer', [])
    for name, values in layout.pack_acts.items():
        scope.ensure_list(stage, name, values)
    for msg in ('show level data page', 'sample the displayed data', 'hide level data page', 'fetch level data symbols'):
        scope.ensure_broadcast(msg)

    # Simulation sprite-local declarations (clone-private when running -> 0 bytes saved)
    for name, values in layout.record_directory.items():
        scope.ensure_list(sim_target, name, values)
    for name in (
        'sk_active_clone', 'sk_previous_mode', 'sk_resident_act', 'sk_lvl_sym', 'sk_lvl_pos', 'sk_lvl_num', 'sk_lvl_digits',
        'sk_lvl_stream', 'sk_lvl_width', 'sk_lvl_low', 'sk_lvl_count', 'sk_lvl_scale', 'sk_lvl_text', 'sk_lvl_offset',
        'sk_lvl_val', 'sk_lvl_out', 'sk_lvl_len', 'sk_lvl_dist', 'sk_field_idx', 'sk_dir_slot', 'sk_copy_i', 'sk_copy_len',
        'sk_rec_id', 'sk_rec_ok', 'sk_xfer_cur', 'sk_xfer_rem', 'sk_xfer_row', 'sk_adler_a', 'sk_adler_b',
        'sk_row_i', 'sk_row_txt', 'sk_row_ch', 'sk_pack_buf', 'sk_pack_pos', 'sk_pack_sym', 'sk_pack_digit', 'sk_pack_num',
        'sk_pack_prev', 'sk_map_page', 'sk_code_page', 'sk_code_cursor', 'sk_resident_map', 'sk_next_map', 'sk_map_ready',
    ):
        scope.ensure_var(sim_target, name, 0)
    for name in (
        'sk_encoded_bytes', 'sk_decoded_rows', 'sk_field_buf', 'sk_pack_alpha',
        *stored.PACK_TABLES, 'pack strings', 'pack field names',
    ):
        scope.ensure_list(sim_target, name, [])

    has_bytecode = compiled.compiled_count > 0
    if has_bytecode:
        for name in ('sk_vm_pc', 'sk_vm_pause', 'sk_vm_entry', 'sk_vm_op', 'sk_vm_arg', 'sk_vm_a', 'sk_vm_b',
                     'sk_vm_len', 'sk_vm_idx', 'sk_vm_tmp', 'sk_vm_p0', 'sk_vm_p1', 'sk_vm_p2', 'sk_vm_p3'):
            scope.ensure_var(sim_target, name, 0)
        for name in ('sk_cmd_program', 'sk_cmd_ops', 'sk_cmd_operands', 'sk_vm_stack', 'sk_vm_calls', 'sk_vm_loops'):
            scope.ensure_list(sim_target, name, [])

    scope.ensure_var(stage, 's3k_zone_index', 1)
    if (sim_target['name'], B.VARIABLE, 's3k_act') not in scope.ids and (stage['name'], B.VARIABLE, 's3k_act') not in scope.ids:
        scope.ensure_var(stage, 's3k_act', 1)

    emitter = _LiveEmitter(scope)
    original = set(emitter.blocks)
    waiting = _schedule_loads(emitter, compiled)
    _emit_loader_procs(emitter, layout, has_bytecode)
    if has_bytecode:
        _emit_vm_procs(emitter, compiled.dispatch, waiting)
        _wire_bytecode_stubs(emitter, compiled, waiting)
    _hook_load_act(emitter)
    _rewire_flag_to_clone(emitter)
    _place_runtime(emitter, original)

    if any(t.get('name') in {SHEETS_SPRITE, PROBE_SPRITE} for t in project['targets']):
        raise ValueError('Stock archive already contains optical targets')
    max_layer = max((int(t.get('layerOrder', 0)) for t in project['targets']), default=0)
    project['targets'].append(_build_sheets_sprite(stage, layout, used_ids, max_layer + 1))
    project['targets'].append(_build_probe_sprite(stage, layout, used_ids, max_layer + 2))
