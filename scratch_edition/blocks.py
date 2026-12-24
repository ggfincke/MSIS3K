# scratch_edition/blocks.py
# block vocabulary for the scratch edition: reporters, statements & c-blocks recorded as sb3 block dicts

import json
import re
import string
from contextlib import contextmanager

# sb3 primitive kinds: the box a literal sits in, or the declaration a primitive names
NUMBER, POSITIVE, WHOLE, INTEGER, ANGLE, COLOR, TEXT = 4, 5, 6, 7, 8, 9, 10
BROADCAST, VARIABLE, LIST = 11, 12, 13

ID_ALPHABET = string.ascii_letters + string.digits + '!#$()*+,-./:;=?@^_`{|}~'
# * ids never start with a digit: JS hoists integer-like keys, which would reorder hats
ID_HEAD = ID_ALPHABET.translate(str.maketrans('', '', string.digits))
# static block & shadow ids in scratch-gui & turbowarp toolboxes; pack-compact checks the live toolkit set
# source: agentic-scratch packages/ir/src/project/compact-project-ids.ts (RESERVED_TOOLBOX_BLOCK_IDS)
RESERVED_TOOLBOX_IDS = (
    'answer', 'askandwait', 'backdropnumbername', 'current', 'forever',
    'glidex', 'glidey', 'loudness', 'motion_glideto', 'movex', 'movey',
    'of', 'online', 'operator_contains', 'repeat_until',
    'sensing_of_object_menu', 'sensing_setdragmode', 'setx', 'sety',
    'timer', 'wait_until', 'while',
)

# sockets that hold a boolean or nothing, so they never carry a shadow box
BOOLEAN_SOCKETS = {
    ('control_if', 'CONDITION'), ('control_if_else', 'CONDITION'), ('control_repeat_until', 'CONDITION'),
    ('control_wait_until', 'CONDITION'), ('operator_and', 'OPERAND1'), ('operator_and', 'OPERAND2'),
    ('operator_or', 'OPERAND1'), ('operator_or', 'OPERAND2'), ('operator_not', 'OPERAND'),
}
# the box a bare python literal lands in, per socket; other kinds are spelled with num(), text() & co
LITERAL_KINDS = {
    ('data_setvariableto', 'VALUE'): TEXT, ('data_replaceitemoflist', 'ITEM'): TEXT,
    ('data_deleteoflist', 'INDEX'): TEXT, ('data_itemnumoflist', 'ITEM'): TEXT, ('operator_equals', 'OPERAND2'): TEXT,
    ('operator_lt', 'OPERAND1'): TEXT, ('operator_gt', 'OPERAND1'): TEXT, ('operator_join', 'STRING1'): TEXT,
    ('operator_join', 'STRING2'): TEXT, ('operator_letter_of', 'STRING'): TEXT, ('operator_length', 'STRING'): TEXT,
    ('looks_switchcostumeto', 'COSTUME'): TEXT, ('looks_say', 'MESSAGE'): TEXT, ('looks_sayforsecs', 'MESSAGE'): TEXT,
    ('sensing_askandwait', 'QUESTION'): TEXT, ('sensing_keypressed', 'KEY_OPTION'): TEXT,
    ('sound_setvolumeto', 'VOLUME'): TEXT, ('operator_letter_of', 'LETTER'): WHOLE,
    ('sensing_coloristouchingcolor', 'COLOR'): COLOR, ('sensing_coloristouchingcolor', 'COLOR2'): COLOR,
}
# menu sockets: the shadow block a menu() value becomes, and its default when a reporter covers it
MENUS = {
    ('looks_switchcostumeto', 'COSTUME'): ('looks_costume', 'COSTUME'),
    ('sound_play', 'SOUND_MENU'): ('sound_sounds_menu', 'SOUND_MENU'),
    ('sound_playuntildone', 'SOUND_MENU'): ('sound_sounds_menu', 'SOUND_MENU'),
    ('sensing_keypressed', 'KEY_OPTION'): ('sensing_keyoptions', 'KEY_OPTION'),
    ('control_create_clone_of', 'CLONE_OPTION'): ('control_create_clone_of_menu', 'CLONE_OPTION'),
    ('sensing_of', 'OBJECT'): ('sensing_of_object_menu', 'OBJECT'),
}
# fields that name a declaration rather than hold a menu choice
DECLARATION_FIELDS = {'VARIABLE': VARIABLE, 'LIST': LIST, 'BROADCAST_OPTION': BROADCAST}
PARAMETER = re.compile(r'%[snb]')


# inverse of raw short_id: None when a reserved string cannot be emitted by the encoder
def _short_id_index(token: str) -> int | None:
    if not token or token[0] not in ID_HEAD or (len(token) > 1 and token[-1] == ID_ALPHABET[0]):
        return None
    quotient = 0
    for char in reversed(token[1:]):
        digit = ID_ALPHABET.find(char)
        if digit < 0:
            return None
        quotient = quotient * len(ID_ALPHABET) + digit
    return quotient * len(ID_HEAD) + ID_HEAD.index(token[0])


_RESERVED_INDEXES = tuple(sorted({
    index for token in RESERVED_TOOLBOX_IDS if (index := _short_id_index(token)) is not None
}))


def short_id(index: int) -> str:
    """Encode a build-order counter as a short Scratch id, skipping reserved toolbox ids."""
    for reserved in _RESERVED_INDEXES:
        if index < reserved:
            break
        index += 1
    index, head = divmod(index, len(ID_HEAD))
    digits = [ID_HEAD[head]]
    while index:
        index, digit = divmod(index, len(ID_ALPHABET))
        digits.append(ID_ALPHABET[digit])
    return ''.join(digits)


class Expr:
    """A reporter: arithmetic operators build the matching operator blocks."""

    __slots__ = ()

    def __add__(self, other):
        return add(self, other)

    def __radd__(self, other):
        return add(other, self)

    def __sub__(self, other):
        return sub(self, other)

    def __rsub__(self, other):
        return sub(other, self)

    def __mul__(self, other):
        return mul(self, other)

    def __rmul__(self, other):
        return mul(other, self)

    def __truediv__(self, other):
        return div(self, other)

    def __rtruediv__(self, other):
        return div(other, self)

    def __mod__(self, other):
        return mod(self, other)

    def __rmod__(self, other):
        return mod(other, self)

    def __bool__(self):
        raise TypeError('a block has no truth value; use if_(...) with eq, lt, gt, and_, or_ or not_')


class Block(Expr):
    """One block: opcode, inputs by socket name, fields by name and an optional mutation."""

    __slots__ = ('opcode', 'inputs', 'fields', 'mutation', 'note', 'tail')

    def __init__(self, opcode, inputs=None, fields=None, mutation=None):
        self.opcode = opcode
        self.inputs = inputs or {}
        self.fields = fields or {}
        self.mutation = mutation
        self.note = None
        self.tail = self


class Ref(Expr):
    """A variable, list or broadcast named in source and resolved to an id at build time."""

    __slots__ = ('kind', 'name')

    def __init__(self, kind, name):
        self.kind = kind
        self.name = name


class Lit:
    """A literal in an explicit box kind, for values that differ from their socket's usual box."""

    __slots__ = ('kind', 'value')

    def __init__(self, kind, value):
        self.kind = kind
        self.value = value


class Menu:
    """A menu choice, stored as the socket's own shadow menu block."""

    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


class Loose:
    """A literal dropped into a socket as its own block, leaving the socket's menu underneath."""

    __slots__ = ('literal',)

    def __init__(self, literal):
        self.literal = literal


class Note:
    """A Scratch comment: text, top-left corner, size and whether it starts minimized."""

    __slots__ = ('text', 'x', 'y', 'width', 'height', 'minimized')

    def __init__(self, text, at, size, minimized=False):
        self.text = text
        self.x, self.y = at
        self.width, self.height = size
        self.minimized = minimized

    def record(self, block_id):
        return {'blockId': block_id, 'x': self.x, 'y': self.y, 'width': self.width, 'height': self.height,
                'minimized': self.minimized, 'text': self.text}


# literal boxes
def num(value):
    return Lit(NUMBER, value)


def positive(value):
    return Lit(POSITIVE, value)


def whole(value):
    return Lit(WHOLE, value)


def integer(value):
    return Lit(INTEGER, value)


def angle(value):
    return Lit(ANGLE, value)


def color(value):
    return Lit(COLOR, value)


def text(value):
    return Lit(TEXT, value)


def menu(value):
    return Menu(value)


def loose(literal):
    return Loose(literal)


# recording: statements append to the innermost open stack while a script body runs
class _Recorder:
    def __init__(self):
        self.frames = []
        self.pending = None


_recorder = _Recorder()


@contextmanager
def recording():
    """Collect the statements a script body records, as a list of blocks."""
    outer = _recorder.frames, _recorder.pending
    _recorder.frames, _recorder.pending = [[]], None
    try:
        yield _recorder.frames[0]
        if _recorder.pending is not None:
            raise ValueError('note() must come right before the statement it annotates: ' + _recorder.pending.text[:60])
    finally:
        _recorder.frames, _recorder.pending = outer


def _record(block):
    if not _recorder.frames:
        raise RuntimeError(f'{block.opcode} recorded outside a script body')
    block.note, _recorder.pending = _recorder.pending, None
    _recorder.frames[-1].append(block)
    return block


def note(text, *, at, size, minimized=False):
    """Attach a Scratch comment to the next statement."""
    if _recorder.pending is not None:
        raise ValueError('two notes for one statement: ' + text[:60])
    _recorder.pending = Note(text, at, size, minimized)


@contextmanager
def _body(block, socket):
    _recorder.frames.append([])
    try:
        yield
    finally:
        stack = _recorder.frames.pop()
    if stack:
        block.inputs[socket] = stack


def _statement(opcode, inputs=None, fields=None, mutation=None):
    _record(Block(opcode, inputs, fields, mutation))


# c-blocks
def if_(condition):
    block = _record(Block('control_if', {'CONDITION': condition}))
    return _body(block, 'SUBSTACK')


def _open_else(head):
    if head.opcode not in ('control_if', 'control_if_else'):
        raise ValueError('elif_ and else_ must follow an if_ block')
    tail = head.tail
    if tail.opcode != 'control_if':
        raise ValueError('this if_ chain already has an else_')
    tail.opcode = 'control_if_else'
    return tail


def elif_(condition):
    """Open the else branch of the last if_ with a single nested if_ (an else-if chain)."""
    head = _recorder.frames[-1][-1]
    tail = _open_else(head)
    inner = Block('control_if', {'CONDITION': condition})
    inner.note, _recorder.pending = _recorder.pending, None
    tail.inputs['SUBSTACK2'] = [inner]
    head.tail = inner
    return _body(inner, 'SUBSTACK')


def else_():
    if _recorder.pending is not None:
        raise ValueError('a note cannot attach to else_')
    tail = _open_else(_recorder.frames[-1][-1])
    return _body(tail, 'SUBSTACK2')


def repeat(times):
    return _body(_record(Block('control_repeat', {'TIMES': times})), 'SUBSTACK')


def repeat_until(condition):
    return _body(_record(Block('control_repeat_until', {'CONDITION': condition})), 'SUBSTACK')


def forever():
    return _body(_record(Block('control_forever')), 'SUBSTACK')


# variables & lists
def var(name):
    return Ref(VARIABLE, name)


def set_(name, value):
    _statement('data_setvariableto', {'VALUE': value}, {'VARIABLE': Ref(VARIABLE, name)})


def change(name, by):
    _statement('data_changevariableby', {'VALUE': by}, {'VARIABLE': Ref(VARIABLE, name)})


def item(list_name, index):
    return Block('data_itemoflist', {'INDEX': index}, {'LIST': Ref(LIST, list_name)})


def length(list_name):
    return Block('data_lengthoflist', None, {'LIST': Ref(LIST, list_name)})


def index_of(list_name, value):
    return Block('data_itemnumoflist', {'ITEM': value}, {'LIST': Ref(LIST, list_name)})


def contains(list_name, value):
    return Block('data_listcontainsitem', {'ITEM': value}, {'LIST': Ref(LIST, list_name)})


def append(list_name, value):
    _statement('data_addtolist', {'ITEM': value}, {'LIST': Ref(LIST, list_name)})


def insert(list_name, index, value):
    _statement('data_insertatlist', {'INDEX': index, 'ITEM': value}, {'LIST': Ref(LIST, list_name)})


def replace(list_name, index, value):
    _statement('data_replaceitemoflist', {'INDEX': index, 'ITEM': value}, {'LIST': Ref(LIST, list_name)})


def remove(list_name, index):
    _statement('data_deleteoflist', {'INDEX': index}, {'LIST': Ref(LIST, list_name)})


def clear(list_name):
    _statement('data_deletealloflist', None, {'LIST': Ref(LIST, list_name)})


# operators
def add(a, b):
    return Block('operator_add', {'NUM1': a, 'NUM2': b})


def sub(a, b):
    return Block('operator_subtract', {'NUM1': a, 'NUM2': b})


def mul(a, b):
    return Block('operator_multiply', {'NUM1': a, 'NUM2': b})


def div(a, b):
    return Block('operator_divide', {'NUM1': a, 'NUM2': b})


def mod(a, b):
    return Block('operator_mod', {'NUM1': a, 'NUM2': b})


def eq(a, b):
    return Block('operator_equals', {'OPERAND1': a, 'OPERAND2': b})


def lt(a, b):
    return Block('operator_lt', {'OPERAND1': a, 'OPERAND2': b})


def gt(a, b):
    return Block('operator_gt', {'OPERAND1': a, 'OPERAND2': b})


def and_(a, b):
    return Block('operator_and', {'OPERAND1': a, 'OPERAND2': b})


def or_(a, b):
    return Block('operator_or', {'OPERAND1': a, 'OPERAND2': b})


def not_(a):
    return Block('operator_not', {'OPERAND': a})


def round_(n):
    return Block('operator_round', {'NUM': n})


def join(a, b):
    return Block('operator_join', {'STRING1': a, 'STRING2': b})


def letter_of(index, text_value):
    return Block('operator_letter_of', {'LETTER': index, 'STRING': text_value})


def length_of(text_value):
    return Block('operator_length', {'STRING': text_value})


def random(low, high):
    return Block('operator_random', {'FROM': low, 'TO': high})


def mathop(operator, n):
    return Block('operator_mathop', {'NUM': n}, {'OPERATOR': operator})


def abs_(n):
    return mathop('abs', n)


def floor(n):
    return mathop('floor', n)


def ceiling(n):
    return mathop('ceiling', n)


def sqrt(n):
    return mathop('sqrt', n)


def sin(n):
    return mathop('sin', n)


def cos(n):
    return mathop('cos', n)


def tan(n):
    return mathop('tan', n)


def asin(n):
    return mathop('asin', n)


def acos(n):
    return mathop('acos', n)


def atan(n):
    return mathop('atan', n)


def ln(n):
    return mathop('ln', n)


def log(n):
    return mathop('log', n)


def e_to(n):
    return mathop('e ^', n)


def ten_to(n):
    return mathop('10 ^', n)


# events & control
# a message name, or a reporter that works one out at run time
def _message(message):
    return Ref(BROADCAST, message) if isinstance(message, str) else message


def broadcast(message):
    _statement('event_broadcast', {'BROADCAST_INPUT': _message(message)})


def broadcast_and_wait(message):
    _statement('event_broadcastandwait', {'BROADCAST_INPUT': _message(message)})


def wait_until(condition):
    _statement('control_wait_until', {'CONDITION': condition})


def stop(option):
    hasnext = 'true' if option.startswith('other scripts') else 'false'
    _statement('control_stop', None, {'STOP_OPTION': option},
               {'tagName': 'mutation', 'children': [], 'hasnext': hasnext})


def create_clone(target):
    _statement('control_create_clone_of', {'CLONE_OPTION': target})


def call(proccode, *args):
    """Run a custom block; arguments follow the proccode's %s slots, None leaves a slot empty."""
    slots = len(PARAMETER.findall(proccode))
    if len(args) != slots:
        raise ValueError(f'{proccode!r} takes {slots} arguments, got {len(args)}')
    ids = [short_id(index) for index in range(slots)]
    mutation = {'tagName': 'mutation', 'children': [], 'proccode': proccode,
                'argumentids': json.dumps(ids, separators=(',', ':'))}
    _statement('procedures_call', dict(zip(ids, args)), None, mutation)


def arg(name):
    return Block('argument_reporter_string_number', None, {'VALUE': name})


# looks, motion, pen, sound & sensing
def switch_costume(costume):
    _statement('looks_switchcostumeto', {'COSTUME': costume})


def next_costume():
    _statement('looks_nextcostume')


def show():
    _statement('looks_show')


def hide():
    _statement('looks_hide')


def set_effect(effect, value):
    _statement('looks_seteffectto', {'VALUE': value}, {'EFFECT': effect})


def clear_effects():
    _statement('looks_cleargraphiceffects')


def set_size(size):
    _statement('looks_setsizeto', {'SIZE': size})


def go_to_layer(front_back):
    _statement('looks_gotofrontback', None, {'FRONT_BACK': front_back})


def say(message):
    _statement('looks_say', {'MESSAGE': message})


def say_for(message, seconds):
    _statement('looks_sayforsecs', {'MESSAGE': message, 'SECS': seconds})


def costume_number():
    return Block('looks_costumenumbername', None, {'NUMBER_NAME': 'number'})


def costume_name():
    return Block('looks_costumenumbername', None, {'NUMBER_NAME': 'name'})


def go_to(x, y):
    _statement('motion_gotoxy', {'X': x, 'Y': y})


def change_x(dx):
    _statement('motion_changexby', {'DX': dx})


def change_y(dy):
    _statement('motion_changeyby', {'DY': dy})


def point_in_direction(direction_value):
    _statement('motion_pointindirection', {'DIRECTION': direction_value})


def set_rotation_style(style):
    _statement('motion_setrotationstyle', None, {'STYLE': style})


def x_position():
    return Block('motion_xposition')


def y_position():
    return Block('motion_yposition')


def direction():
    return Block('motion_direction')


def stamp():
    _statement('pen_stamp')


def erase_all():
    _statement('pen_clear')


def play_sound(sound):
    _statement('sound_play', {'SOUND_MENU': sound})


def play_sound_until_done(sound):
    _statement('sound_playuntildone', {'SOUND_MENU': sound})


def stop_all_sounds():
    _statement('sound_stopallsounds')


def set_volume(volume):
    _statement('sound_setvolumeto', {'VOLUME': volume})


def ask(question):
    _statement('sensing_askandwait', {'QUESTION': question})


def answer():
    return Block('sensing_answer')


def key_pressed(key):
    return Block('sensing_keypressed', {'KEY_OPTION': key})


def of(attribute, target):
    return Block('sensing_of', {'OBJECT': target}, {'PROPERTY': attribute})


def color_touching(own_color, other_color):
    return Block('sensing_coloristouchingcolor', {'COLOR': own_color, 'COLOR2': other_color})


class Emitter:
    """Write recorded scripts of one target into sb3 block and comment dicts with short build-order ids."""

    def __init__(self, scope):
        self.scope = scope
        self.blocks = {}
        self.comments = {}
        # palette reporters use their declaration id and the vm looks up a matching script block first
        self.count = len(scope.ids)

    def new_id(self):
        self.count += 1
        return short_id(self.count - 1)

    def add(self, opcode, parent, *, shadow=False, top=False):
        block_id = self.new_id()
        self.blocks[block_id] = {'opcode': opcode, 'next': None, 'parent': parent, 'inputs': {}, 'fields': {},
                                 'shadow': shadow, 'topLevel': top}
        return block_id

    def attach(self, block_id, note):
        comment_id = self.new_id()
        self.blocks[block_id]['comment'] = comment_id
        self.comments[comment_id] = note.record(block_id)

    def workspace_note(self, note):
        self.comments[self.new_id()] = note.record(None)

    def place(self, block_id, at):
        self.blocks[block_id]['x'], self.blocks[block_id]['y'] = at

    def stack(self, statements, parent):
        """Write a statement sequence under `parent` and return its first block id."""
        first = previous = None
        for statement in statements:
            block_id = self.block(statement, previous or parent)
            if previous is None:
                first = block_id
            else:
                self.blocks[previous]['next'] = block_id
            previous = block_id
        return first

    def block(self, node, parent):
        block_id = self.add(node.opcode, parent)
        record = self.blocks[block_id]
        for socket, value in node.inputs.items():
            slot = self.slot(node.opcode, socket, value, block_id)
            if slot is not None:
                record['inputs'][socket] = slot
        for name, value in node.fields.items():
            record['fields'][name] = self.field(name, value)
        if node.mutation is not None:
            record['mutation'] = dict(node.mutation)
        if node.note is not None:
            self.attach(block_id, node.note)
        return block_id

    def field(self, name, value):
        if isinstance(value, Ref):
            return [value.name, self.scope.declaration(value.kind, value.name)]
        if name in DECLARATION_FIELDS:
            raise TypeError(f'field {name} needs a declaration name, got {value!r}')
        return [value]

    def slot(self, opcode, socket, value, parent):
        if value is None:
            return None
        if socket.startswith('SUBSTACK'):
            return [2, self.stack(value, parent)]
        if (opcode, socket) in BOOLEAN_SOCKETS:
            if not isinstance(value, Block):
                raise TypeError(f'{opcode}.{socket} takes a boolean block, got {value!r}')
            return [2, self.block(value, parent)]
        if isinstance(value, Ref) and value.kind == BROADCAST:
            return [1, [BROADCAST, value.name, self.scope.declaration(BROADCAST, value.name)]]
        if isinstance(value, Menu):
            return [1, self.menu(opcode, socket, value.value, parent)]
        if isinstance(value, Block):
            return [3, self.block(value, parent), self.cover(opcode, socket, parent)]
        if isinstance(value, Ref):
            return [3, [value.kind, value.name, self.scope.declaration(value.kind, value.name)],
                    self.cover(opcode, socket, parent)]
        if isinstance(value, Loose):
            return [3, self.literal(opcode, socket, value.literal), self.cover(opcode, socket, parent)]
        return [1, self.literal(opcode, socket, value)]

    def literal(self, opcode, socket, value):
        if isinstance(value, Lit):
            return [value.kind, value.value]
        if isinstance(value, (Expr, Menu, Loose, Note)) or not isinstance(value, (int, float, str)):
            raise TypeError(f'{opcode}.{socket} cannot hold {value!r}')
        return [LITERAL_KINDS.get((opcode, socket), NUMBER), value]

    def menu(self, opcode, socket, value, parent):
        menu_opcode, field = MENUS[(opcode, socket)]
        shadow = self.add(menu_opcode, parent, shadow=True)
        self.blocks[shadow]['fields'][field] = [value]
        return shadow

    # the box a socket shows when the reporter is dragged out; runtime never reads it
    def cover(self, opcode, socket, parent):
        if (opcode, socket) in MENUS:
            return self.menu(opcode, socket, self.scope.menu_default(opcode, socket), parent)
        if socket == 'BROADCAST_INPUT':
            name = self.scope.first_message()
            return [BROADCAST, name, self.scope.declaration(BROADCAST, name)]
        kind = LITERAL_KINDS.get((opcode, socket), NUMBER)
        return [kind, '' if kind == TEXT else '#000000' if kind == COLOR else 0]
