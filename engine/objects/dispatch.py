# engine/objects/dispatch.py
# number a build's object kinds, hold per-kind flag lists & gate the kind tests a row of another kind would only fail

import re
from collections import Counter

from engine.core.blocks import Block, L, V, and_, iff, list_, not_, or_, sequence, when
from engine.core.js_compat import flatten_truthy
from engine.objects.rows import any_, get

# what one gate costs in executed blocks: its if, its equals, the flag item & the kind id variable
GATE_COST = 4
# the scalars s3k_object_delta sets from row obj_i: the kind's name & its number, always written together
_KIND_NAME, _KIND_ID = 'obj_current_kind', 'obj_current_kind_id'
# the row index every column read goes through, & the columns the delta copies the kind's name & number from
_ROW = 'obj_i'
_KIND_COLUMN, _KIND_ID_COLUMN = 'obj_kind', 'obj_kind_id'
_LIST_WRITES = {'data_replaceitemoflist', 'data_insertatlist', 'data_deleteoflist', 'data_deletealloflist',
                'data_addtolist'}
# a value the specializer doesn't know
_UNKNOWN = object()


def _number_like(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def _variable_id(value):
    node = value.get('value') if value.get('valueKind') == 'block' else None
    if not isinstance(node, dict) or node.get('opcode') != 'data_variable':
        return None
    return node['fields'][0]['value']['value']['id']


def _literal(value):
    return value.get('value') if value.get('valueKind') == 'literal' else None


def _inputs(node):
    return {entry['name']: entry['value'] for entry in node.get('inputs', [])}


# an if's test as a reporter node, or None for a literal one
def _condition(node):
    value = _inputs(node)['CONDITION']
    return value['value'] if value.get('valueKind') == 'block' else None


def _substack(node, name):
    value = _inputs(node).get(name)
    return value['value']['blocks'] if value else []


# every block a reporter tree executes (literals are no blocks), as count-blocks counts them
def _blocks_in(node):
    return 1 + sum(_blocks_in(value['value']) for value in _inputs(node).values() if value.get('valueKind') == 'block')


def _list_id(node):
    return next((field['value']['value']['id'] for field in node.get('fields', []) if field['name'] == 'LIST'), None)


# every node a statement holds, its reporters & its substacks' statements included
def statement_nodes(statements):
    for statement in flatten_truthy(statements):
        if not isinstance(statement, dict):
            continue
        yield statement
        for value in _inputs(statement).values():
            if value.get('valueKind') == 'block':
                yield from statement_nodes([value['value']])
            elif value.get('valueKind') == 'statementSequence':
                yield from statement_nodes(value['value']['blocks'])


# the lists any of the procedure entries writes
def list_writes(procedures):
    return {_list_id(node) for entry in procedures for node in statement_nodes(entry['file']['body']['blocks'])
            if node.get('opcode') in _LIST_WRITES}


# scratch's equals on two values the specializer knows, or None where it can't be sure of the cast: numbers (& plain
# decimal strings) compare as numbers, two names as lowercase text
def _scratch_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r'-?\d+(\.\d+)?', value):
        return float(value)
    return None


def _scratch_equals(a, b):
    x, y = _scratch_number(a), _scratch_number(b)
    if x is not None and y is not None:
        return x == y
    if isinstance(a, str) and isinstance(b, str) and not _number_like(a) and not _number_like(b):
        return a.lower() == b.lower()
    return None


# a None side is "any kind", the top of the meet: a test that says nothing of the kind leaves the other's kinds
def _meet(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return a & b


class KindDispatch:
    """Numbers a build's object kinds and gates the statements that act only on some kinds.

    Row kinds take ids 1.. from the most rows down, so the commonest kinds keep the kind_id column short; a kind only a
    test names takes the next id, so its test still passes no row. A flag list holds a 1 at each of its kinds' ids.

    gate_runs wraps runs of kind-specific statements in one flag-list test where the rows say that saves blocks; a row
    outside a run's kinds fails every test in it, so skipping is exact. This needs obj_current_kind_id to name
    obj_current_kind's kind wherever a gate runs, so every write of one writes the other.
    """

    def __init__(self, rows):
        for row in rows:
            kind = row['kind']
            # scratch compares strings case-insensitively & numeric strings as numbers, so a kind is plain lowercase
            if not isinstance(kind, str) or kind != kind.lower() or not kind or _number_like(kind):
                raise ValueError('Object kind ' + repr(kind) + ' is not a plain lowercase name')
        # a Counter keeps first-seen order, & sorted is stable, so a tie keeps the first row's kind first
        self.counts = Counter(row['kind'] for row in rows)
        self.row_kinds = sorted(self.counts, key=lambda kind: -self.counts[kind])
        self.ids = {kind: i + 1 for i, kind in enumerate(self.row_kinds)}
        # list id -> kinds for every flag list a test may read (the zone's & the gates'), & kinds -> list id per gate
        self.lists = {}
        self.gates = {}
        # procedure id -> body & the kinds it acts on, for the calls a chain makes to the object procedures
        self.bodies, self.body_kinds = {}, {}

    def id(self, kind):
        if kind not in self.ids:
            self.ids[kind] = len(self.ids) + 1
        return self.ids[kind]

    # the current row is one of kinds
    def test(self, *kinds):
        return any_(*(V[_KIND_ID].eq(self.id(kind)) for kind in kinds))

    # row index's kind is one of kinds, read from its kind_id column (for code that runs w/o s3k_object_delta)
    def row_test(self, *kinds, index=None):
        return any_(*(get('kind_id', index).eq(self.id(kind)) for kind in kinds))

    def flags(self, kinds):
        member = set(kinds)
        return [1 if kind in member else 0 for kind in self.row_kinds]

    # a zone's own flag list: declare it where the zone places its declarations, test it w/ in_list
    def flag_list(self, list_id, kinds):
        self.lists[list_id] = frozenset(kind for kind in kinds if kind in self.row_kinds)
        return list_(list_id, self.flags(kinds))

    # the kind at index (the current row's by default) is in flag list list_id
    def in_list(self, list_id, index=None):
        return L[list_id][V[_KIND_ID] if index is None else index].eq(1)

    # ---- the proof: which kinds a statement can act on (None: any kind) ----

    def _test_kinds(self, node):
        opcode = node.get('opcode')
        if opcode in ('operator_and', 'operator_or'):
            inputs = _inputs(node)
            a, b = (self._test_kinds(inputs[name]['value']) if inputs[name].get('valueKind') == 'block' else None
                    for name in ('OPERAND1', 'OPERAND2'))
            if opcode == 'operator_and':
                return _meet(a, b)
            return None if a is None or b is None else a | b
        if opcode != 'operator_equals':
            return None
        inputs = _inputs(node)
        for this, other in ((inputs['OPERAND1'], inputs['OPERAND2']), (inputs['OPERAND2'], inputs['OPERAND1'])):
            variable, literal = _variable_id(this), _literal(other)
            if variable == _KIND_NAME and isinstance(literal, str) and literal and not _number_like(literal):
                return {literal.lower()}
            # an id no kind holds (0 above all, the value before the first row) proves nothing
            if variable == _KIND_ID and isinstance(literal, int) and not isinstance(literal, bool):
                name = next((kind for kind, id in self.ids.items() if id == literal), None)
                return None if name is None else {name}
            listed = this.get('value') if this.get('valueKind') == 'block' else None
            if (isinstance(listed, dict) and listed.get('opcode') == 'data_itemoflist' and literal in (1, '1')
                    and listed['fields'][0]['value']['value']['id'] in self.lists
                    and _variable_id(_inputs(listed)['INDEX']) == _KIND_ID):
                return set(self.lists[listed['fields'][0]['value']['value']['id']])
        return None

    def _body_kinds(self, statements):
        kinds = set()
        for statement in flatten_truthy(statements):
            found = self.kinds_of(statement)
            if found is None:
                return None
            kinds |= found
        return kinds

    def kinds_of(self, statement):
        if not isinstance(statement, dict):
            return None
        if statement.get('nodeKind') == 'procedureCall':
            body = self.bodies.get(statement['procedureId'])
            return None if body is None else self.body_kinds[statement['procedureId']]
        opcode = statement.get('opcode')
        if opcode not in ('control_if', 'control_if_else'):
            return None
        condition = _condition(statement)
        test = None if condition is None else self._test_kinds(condition)
        then = _meet(test, self._body_kinds(_substack(statement, 'SUBSTACK')))
        if opcode == 'control_if':
            return then
        other = self._body_kinds(_substack(statement, 'SUBSTACK2'))
        return None if then is None or other is None else then | other

    # the blocks a row outside the statement's kinds executes on it (its test, & an else branch's own tests)
    def _miss_cost(self, statement):
        if statement.get('nodeKind') == 'procedureCall':
            return 2 + sum(self._miss_cost(s) for s in flatten_truthy(self.bodies[statement['procedureId']]))
        condition = _condition(statement)
        cost = 1 + (0 if condition is None else _blocks_in(condition))
        if statement.get('opcode') == 'control_if_else':
            cost += sum(self._miss_cost(s) for s in _substack(statement, 'SUBSTACK2'))
        return cost

    # ---- the gates ----

    def _gate(self, kinds, run):
        member = frozenset(kind for kind in kinds if kind in self.row_kinds)
        if member not in self.gates:
            self.gates[member] = 'obj_gate_' + str(len(self.gates) + 1)
            self.lists[self.gates[member]] = member
        return when(self.in_list(self.gates[member]), run)

    # statements w/ the runs worth a gate wrapped in one; reaching is the kinds that can get here. a run is weighed
    # by the rows of each reaching kind (outside saves the run's tests less the gate, inside pays the gate), & the runs
    # are the best in-order split (an any-kind statement ends a run), so every statement keeps its place
    def gate_runs(self, statements, reaching=None):
        statements = flatten_truthy(statements)
        kinds = [self.kinds_of(statement) for statement in statements]
        costs = [0 if found is None else self._miss_cost(statement) for statement, found in zip(statements, kinds)]
        weights = [(kind, self.counts[kind]) for kind in self.row_kinds if reaching is None or kind in reaching]
        everyone = sum(weight for _, weight in weights)
        # best[i] is the most a split of the first i statements saves; cut[i] the start of its last gated run
        best, cut = [0] * (len(statements) + 1), [None] * (len(statements) + 1)
        for end in range(1, len(statements) + 1):
            best[end] = best[end - 1]
            run_kinds, run_cost = set(), 0
            for start in range(end - 1, -1, -1):
                if kinds[start] is None:
                    break
                run_kinds |= kinds[start]
                run_cost += costs[start]
                missed = sum(weight for kind, weight in weights if kind not in run_kinds)
                saving = missed * run_cost - GATE_COST * everyone
                if saving > 0 and best[start] + saving > best[end]:
                    best[end], cut[end] = best[start] + saving, start
        gated, end = [], len(statements)
        while end > 0:
            start = cut[end]
            if start is None:
                gated.insert(0, statements[end - 1])
                end -= 1
            else:
                run_kinds = set().union(*kinds[start:end])
                gated.insert(0, self._gate(run_kinds, statements[start:end]))
                end = start
        return gated

    # an object procedure's body w/ its runs gated among the kinds that can reach it (a gated call passes only those),
    # kept so a call to the procedure reads as the kinds its body acts on
    def chain(self, procedure_id, body):
        gated = self.gate_runs(body, self._body_kinds(body))
        self.bodies[procedure_id] = gated
        self.body_kinds[procedure_id] = self._body_kinds(gated)
        return gated

    # the gates' flag lists, declared once every chain is built
    def gate_declarations(self):
        return [list_(list_id, self.flags(kinds)) for kinds, list_id in self.gates.items()]

    # a row procedure's body as it runs on a row of kind (see _RowSpecializer); columns maps each column list that
    # holds one value for every row of kind & that nothing writes at runtime to that value (the caller's proof), &
    # procedures is the build's procedure entries
    def specialize(self, statements, kind, *, columns, procedures):
        return _RowSpecializer(self, kind, columns, procedures).run(statements)


class _RowSpecializer:
    """Partially evaluates a row procedure's body for a row whose kind is known at build time.

    The facts are that row obj_i is of the kind (so each column holds its value) and, once the body copies the kind into
    obj_current_kind & obj_current_kind_id, that those scalars name it. A test the facts decide folds, and a call to a
    chained procedure acting only on other kinds goes; everything else stays, so the row runs the same writes in the
    same order. A statement that may write obj_i or the kind scalars ends the fact it touches; an if's facts after it
    are those that hold on every path through it.
    """

    def __init__(self, dispatch, kind, columns, procedures):
        self.dispatch, self.kind, self.columns = dispatch, kind, columns
        self.bodies = {entry['id']: entry['file']['body']['blocks'] for entry in procedures}
        # a flag list folds only while nothing rewrites it
        written = list_writes(procedures)
        self.flag_lists = {list_id: kinds for list_id, kinds in dispatch.lists.items() if list_id not in written}
        self.writes_of = {}

    def run(self, statements):
        # the row's kind is the procedure's precondition; the kind scalars are not yet copied from its columns
        return self._run(statements, (True, False))[0]

    # ---- what a statement may write ----

    # the variables a procedure writes, through every call it makes; None when it reaches one outside the build's
    def _procedure_writes(self, procedure_id):
        if procedure_id not in self.writes_of:
            if procedure_id not in self.bodies:
                return None
            # a call cycle adds nothing new, so an entry in progress reads as what it has so far
            self.writes_of[procedure_id] = set()
            self.writes_of[procedure_id] = self._writes(self.bodies[procedure_id])
        return self.writes_of[procedure_id]

    def _writes(self, statements):
        found = set()
        for node in statement_nodes(statements):
            if node.get('nodeKind') == 'procedureCall':
                more = self._procedure_writes(node['procedureId'])
                if more is None:
                    return None
                found |= more
            elif node.get('opcode') in ('data_setvariableto', 'data_changevariableby'):
                found.add(node['fields'][0]['value']['value']['id'])
        return found

    # the facts (row, kind scalars) that survive a statement writing written
    @staticmethod
    def _after(facts, written):
        if written is None:
            return False, False
        return facts[0] and _ROW not in written, facts[1] and not ({_KIND_NAME, _KIND_ID} & written)

    # ---- the values the facts fix ----

    def _value(self, value, facts):
        if value.get('valueKind') == 'literal':
            return value['value']
        node = value.get('value') if value.get('valueKind') == 'block' else None
        if not isinstance(node, dict):
            return _UNKNOWN
        opcode = node.get('opcode')
        if opcode == 'data_variable' and facts[1]:
            name = _variable_id(value)
            if name == _KIND_ID:
                return self.dispatch.id(self.kind)
            if name == _KIND_NAME:
                return self.kind
        if opcode == 'data_itemoflist':
            list_id, index = _list_id(node), _inputs(node)['INDEX']
            if list_id in self.columns and facts[0] and _variable_id(index) == _ROW:
                return self.columns[list_id]
            if list_id in self.flag_lists:
                at = self._value(index, facts)
                row_kinds = self.dispatch.row_kinds
                if isinstance(at, int) and not isinstance(at, bool) and 1 <= at <= len(row_kinds):
                    return 1 if row_kinds[at - 1] in self.flag_lists[list_id] else 0
        return _UNKNOWN

    # a test as True, False or the reporter still to run (w/ its fixed sides folded away)
    def _fold(self, node, facts):
        opcode = node.get('opcode')
        inputs = _inputs(node)
        if opcode in ('operator_and', 'operator_or'):
            sides = [self._fold(inputs[name]['value'], facts) if inputs[name].get('valueKind') == 'block' else None
                     for name in ('OPERAND1', 'OPERAND2')]
            if None in sides:
                return node
            # an and w/ a false side is false, an or w/ a true side true
            stop = opcode == 'operator_or'
            if stop in sides:
                return stop
            open_sides = [side for side in sides if not isinstance(side, bool)]
            if not open_sides:
                return not stop
            if len(open_sides) == 1:
                return open_sides[0]
            if open_sides[0] is inputs['OPERAND1']['value'] and open_sides[1] is inputs['OPERAND2']['value']:
                return node
            return (and_ if opcode == 'operator_and' else or_)(*open_sides)
        if opcode == 'operator_not' and inputs['OPERAND'].get('valueKind') == 'block':
            inner = self._fold(inputs['OPERAND']['value'], facts)
            if isinstance(inner, bool):
                return not inner
            return node if inner is inputs['OPERAND']['value'] else not_(inner)
        if opcode == 'operator_equals':
            a, b = self._value(inputs['OPERAND1'], facts), self._value(inputs['OPERAND2'], facts)
            if a is not _UNKNOWN and b is not _UNKNOWN:
                same = _scratch_equals(a, b)
                if same is not None:
                    return same
        return node

    # ---- the statements ----

    # obj_current_kind (then obj_current_kind_id) set from row obj_i's own column
    @staticmethod
    def _copies(statement, variable, column):
        if not (isinstance(statement, dict) and statement.get('opcode') == 'data_setvariableto'
                and statement['fields'][0]['value']['value']['id'] == variable):
            return False
        value = _inputs(statement)['VALUE']
        node = value.get('value') if value.get('valueKind') == 'block' else None
        return (isinstance(node, dict) and node.get('opcode') == 'data_itemoflist' and _list_id(node) == column
                and _variable_id(_inputs(node)['INDEX']) == _ROW)

    def _run(self, statements, facts):
        emitted, previous = [], None
        for statement in flatten_truthy(statements):
            row_before = facts[0]
            out, facts = self._statement(statement, facts)
            emitted.extend(out)
            # the delta's pair names the kind again: both scalars copied from this row's columns, which hold its kind
            if (row_before and facts[0] and self._copies(previous, _KIND_NAME, _KIND_COLUMN)
                    and self._copies(statement, _KIND_ID, _KIND_ID_COLUMN)
                    and self.columns.get(_KIND_COLUMN) == self.kind
                    and self.columns.get(_KIND_ID_COLUMN) == self.dispatch.id(self.kind)):
                facts = (facts[0], True)
            previous = statement
        return emitted, facts

    def _statement(self, statement, facts):
        if not isinstance(statement, dict):
            return [statement], facts
        if statement.get('nodeKind') == 'procedureCall':
            return self._call(statement, facts)
        opcode = statement.get('opcode')
        if opcode in ('control_if', 'control_if_else'):
            return self._if(statement, facts)
        after = self._after(facts, self._writes([statement]))
        if not any(entry['value'].get('valueKind') == 'statementSequence' for entry in statement.get('inputs', [])):
            return [statement], after
        # a loop's body runs again after its own writes, so it holds only the facts nothing in the loop ends
        inputs = [{**entry, 'value': sequence(self._run(entry['value']['value']['blocks'], after)[0])}
                  if entry['value'].get('valueKind') == 'statementSequence' else entry for entry in statement['inputs']]
        return [Block({**statement, 'inputs': inputs})], after

    # * a call that does act on the kind stays a call rather than inlining its body: the copy would cost more
    # project.json than the two blocks a near row saves are worth (the two-act scratch build sits at the upload cap)
    def _call(self, statement, facts):
        procedure_id = statement['procedureId']
        if facts[1] and procedure_id in self.dispatch.bodies:
            kinds = self.dispatch.body_kinds[procedure_id]
            if kinds is not None and self.kind not in kinds:
                return [], facts
        return [statement], self._after(facts, self._procedure_writes(procedure_id))

    def _if(self, statement, facts):
        condition = _condition(statement)
        test = _inputs(statement)['CONDITION'] if condition is None else self._fold(condition, facts)
        yes, no = _substack(statement, 'SUBSTACK'), _substack(statement, 'SUBSTACK2')
        if isinstance(test, bool):
            return self._run(yes if test else no, facts)
        then, then_facts = self._run(yes, facts)
        other, other_facts = self._run(no, facts)
        joined = (then_facts[0] and other_facts[0], then_facts[1] and other_facts[1])
        if test is condition and then == yes and other == no:
            return [statement], joined
        return flatten_truthy([iff(test, then, other)]), joined


# * the proof's one invariant, checked over procedures: a write of obj_current_kind is followed at once by a write of
# obj_current_kind_id, so the number never names another kind than the name
def check_kind_writes(procedures):
    def sets(node, variable):
        return (isinstance(node, dict) and node.get('opcode') == 'data_setvariableto'
                and node['fields'][0]['value']['value']['id'] == variable)

    def walk(statements, where):
        for i, statement in enumerate(statements):
            if sets(statement, _KIND_NAME) and not (i + 1 < len(statements) and sets(statements[i + 1], _KIND_ID)):
                raise ValueError(where + ' writes ' + _KIND_NAME + ' w/o ' + _KIND_ID + ' right after it')
            for value in _inputs(statement).values() if isinstance(statement, dict) else []:
                if value.get('valueKind') == 'statementSequence':
                    walk(value['value']['blocks'], where)

    for entry in procedures:
        walk(entry['file']['body']['blocks'], entry['id'])
