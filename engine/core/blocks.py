# engine/core/blocks.py
# the toolkit's block builders (scratch_agent.blocks) bound to msis3's historical boolean policy, plus game helpers

from scratch_agent.blocks import Block, BooleanPolicy, Builder, ListRef, entity, input_, script, sequence
from scratch_agent.js_compat import flatten_truthy
from scratch_agent.procedures import call, procedure

# the node rules (plain dicts in js key order, operator sugar, == as identity, bool() raising, python-safe names
# like and_ & set_) live in scratch_agent.blocks; engine/NOTES.md#Block covers how msis3 uses them

# * & | ~ bind tighter than comparisons, so parenthesise operands: (V.a > 0) & ~V.b

# the opcodes this project has always treated as booleans & its rule that every CONDITION input takes one; the
# toolkit's catalog policy also counts data_listcontainsitem & a few more, which would drop the `= 1` wrappers
# hydrocity's slide test carries, so the build keeps this set
HISTORICAL_BOOLEANS = BooleanPolicy(
    reporters=frozenset({
        'operator_equals', 'operator_gt', 'operator_lt', 'operator_and', 'operator_or', 'operator_not',
        'sensing_keypressed', 'sensing_touchingobject', 'sensing_touchingcolor', 'Gamepad_buttonDown',
        'Gamepad_gamepadConnected',
    }),
    sockets=frozenset({
        ('operator_and', 'OPERAND1'), ('operator_and', 'OPERAND2'), ('operator_or', 'OPERAND1'),
        ('operator_or', 'OPERAND2'), ('operator_not', 'OPERAND'),
    }),
    any_condition=True,
)
HISTORICAL = Builder(HISTORICAL_BOOLEANS, implicit_declarations=False)

__all__ = [
    'Block', 'CHUNK', 'DEFAULT_KEYS', 'HISTORICAL', 'HISTORICAL_BOOLEANS', 'L', 'ListRef', 'V', 'abs_', 'add', 'and_',
    'append', 'block', 'broadcast', 'call', 'change', 'chunked', 'clamp', 'clear', 'clipping', 'cos', 'costume',
    'costume_frame', 'declare', 'div', 'entity', 'eq', 'erase', 'flag', 'floor', 'forever', 'gamepad', 'go', 'gt',
    'held', 'iff', 'index_of', 'input_', 'insert', 'item', 'join', 'key', 'length', 'list_', 'lt', 'math', 'mod',
    'mul', 'named', 'nest_and_ifs', 'nest_and_procedure', 'not_', 'or_', 'procedure', 'receive', 'remove', 'repeat',
    'replace', 'scalar', 'script', 'sequence', 'set_', 'sin', 'stamp', 'stop', 'storage', 'sub', 'until', 'variable',
    'when',
]

H = HISTORICAL
block, variable, set_, change, V, L = H.block, H.variable, H.set_, H.change, H.V, H.L
item, replace, append, clear, length = H.item, H.replace, H.append, H.clear, H.length
insert, remove, index_of = H.insert, H.remove, H.index_of
add, sub, mul, div, mod = H.add, H.sub, H.mul, H.div, H.mod
eq, lt, gt, and_, or_, not_ = H.eq, H.lt, H.gt, H.and_, H.or_, H.not_
math, floor, join, key = H.math, H.floor, H.join, H.key
iff, when, repeat, forever, until, stop = H.iff, H.when, H.repeat, H.forever, H.until, H.stop
nest_and_ifs, broadcast, flag, receive = H.nest_and_ifs, H.broadcast, H.flag, H.receive
costume, go, stamp, erase = H.costume, H.go, H.stamp, H.erase
gamepad, storage, clipping = H.gamepad, H.storage, H.clipping
del H


# scratch's abs, sin & cos reporters (sin & cos take degrees)
def abs_(n):
    return math('abs', n)


def sin(n):
    return math('sin', n)


def cos(n):
    return math('cos', n)


# hold a variable within lo..hi, testing the lower bound first
def clamp(id, lo, hi):
    return [when(V[id] < lo, [V[id].set(lo)]), when(V[id] > hi, [V[id].set(hi)])]


def declare(id, initial_value=0):
    return {'id': id, 'kind': 'variable', 'name': id.replace('_', ' '), 'initialValue': initial_value}


# a stage scalar whose display name is its id, keeping the underscores declare spaces
def named(id, initial_value=0):
    return {**declare(id, initial_value), 'name': id}


# the zone code's older spelling of named, kept so its imports stand
scalar = named


def list_(id, initial_items):
    return {'id': id, 'kind': 'list', 'name': id, 'initialItems': initial_items}


# the gameplay actions' default keys (key layout 1); engine/game.py s3k_keys_apply rebinds each through its s3k_key_
# variable
DEFAULT_KEYS = {'left': 'left arrow', 'right': 'right arrow', 'up': 'up arrow', 'down': 'down arrow', 'jump': 'z', 'boost': 'x'}


# a gameplay read of an action: engine/session/input.py's s3k_input_poll writes each action's held state (its layout key, or on
# turbowarp its gamepad input) at the head of every tick; menus read engine/session/input.py's menu_key instead
def held(action):
    return variable('s3k_held_' + action)


# a procedure's body w/ nest_and_ifs applied; only a vanilla build nests (engine/objects/runtime.py create_objects)
def nest_and_procedure(entry):
    file = entry['file']
    return {**entry, 'file': {**file, 'body': {**file['body'], 'blocks': nest_and_ifs(file['body']['blocks'])}}}


# split long stacks into numbered procedures so each part stays manageable in the scratch editor
CHUNK = 200


def chunked(id, statements):
    flat = flatten_truthy(statements)
    if len(flat) <= CHUNK:
        return [procedure(id, flat)]
    pieces = [procedure(id + '_' + str(i // CHUNK + 1), flat[i:i + CHUNK]) for i in range(0, len(flat), CHUNK)]
    return [procedure(id, [call(piece['id']) for piece in pieces]), *pieces]


# choose a costume from a fixed index or a balanced tree of runtime frame tests
def costume_frame(names, index, lo=0):
    if isinstance(index, int):
        return [costume(names[index - lo])]
    if len(names) == 1:
        return [costume(names[0])]
    mid = len(names) // 2
    return [when(index < lo + mid, costume_frame(names[:mid], index, lo), else_=costume_frame(names[mid:], index, lo + mid))]
