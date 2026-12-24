# engine/core/tables.py
# read typed literal data without evaluating expressions or importing private modules

from functools import lru_cache
import json
import math
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def decode(value: Any) -> Any:
    if type(value) in (type(None), int, bool, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], list):
        raise ValueError('Invalid table value')
    tag, records = value
    if tag == 'dict':
        result = {}
        for pair in records:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('Invalid table entry')
            key = decode(pair[0])
            if key in result:
                raise ValueError('Duplicate table key')
            result[key] = decode(pair[1])
        return result
    if tag not in ('tuple', 'list', 'set'):
        raise ValueError('Unknown table format')
    items = [decode(item) for item in records]
    if tag == 'tuple':
        return tuple(items)
    if tag == 'set':
        if len(set(items)) != len(items):
            raise ValueError('Duplicate set entry')
        return set(items)
    return items


@lru_cache(maxsize=64)
def _table(path: Path) -> dict:
    if path.resolve() != path:
        raise ValueError('Invalid table link')
    table = decode(json.loads(path.read_text(encoding='utf-8')))
    if not isinstance(table, dict) or not all(isinstance(key, str) for key in table):
        raise ValueError('Invalid table keys')
    return table


def read_table(name: str, field: str, kind: type, count: int) -> Any:
    if not re.fullmatch(r'(?:zones/[a-z-]+/)?assets/tables/[a-z0-9_-]+\.json', name):
        raise ValueError('Unexpected table name')
    value = _table(ROOT / name)[field]
    if type(value) is not kind or len(value) != count:
        raise ValueError(f'Unexpected table shape for {name} {field}')
    return value


def read_frames(name: str, field: str, count: int) -> list[int]:
    # raw animation interpreters reserve the upper half of each byte for control codes
    values = read_table(name, field, list, count)
    if not values or any(type(value) is not int or not 0 <= value < 128 for value in values):
        raise ValueError(f'Unexpected animation operand for {name} {field}')
    return values.copy()


def read_original(module: str, field: str, kind: type) -> Any:
    # preparation inputs are kept apart from runtime tables, so an ordinary restore never needs them
    if not re.fullmatch(r'(?:tools/media|zones/[a-z-]+/intake)/[a-z0-9_-]+\.py', module):
        raise ValueError('Invalid preparation module')
    path = ROOT / 'reference/regeneration' / (module + '.json')
    if not path.is_file():
        raise FileNotFoundError(f'Private preparation data is missing: {path.relative_to(ROOT)}')
    value = _table(path)[field]
    if type(value) is not kind:
        raise ValueError(f'Unexpected preparation input type for {field}')
    return value
