# scratch_edition/actor_data.py
# load typed per-actor media metadata and baked list literals from scratch_edition/media/actor-data

from functools import cache
import json
import math
from pathlib import Path
import re
from typing import Any

from scratch_edition.actor import Costume, Sound

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(__file__).resolve().parent / 'media' / 'actor-data'

_ACTOR_ID_RE = re.compile(r'[a-z0-9_]+(?:\.[a-z0-9_]+)*')
_MD5EXT_RE = re.compile(r'[0-9a-f]{32}\.[a-z0-9]+')
_TOP_KEYS = frozenset({'schema', 'actor', 'costumes', 'sounds', 'lists', 'texts'})
_COSTUME_KEYS = frozenset({'name', 'md5ext', 'center_x', 'center_y', 'resolution'})
_SOUND_KEYS = frozenset({'name', 'md5ext', 'rate', 'sample_count'})

type Scalar = int | float | str | bool
type _ActorPayload = tuple[
    tuple[Costume, ...] | None,
    tuple[Sound, ...] | None,
    dict[str, tuple[Scalar, ...]] | None,
    dict[str, str] | None,
]


def _validate_actor_id(actor_id: str) -> str:
    if not isinstance(actor_id, str) or not _ACTOR_ID_RE.fullmatch(actor_id):
        raise ValueError(f'Invalid actor data id: {actor_id!r}')
    return actor_id


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_valid_md5ext(value: Any) -> bool:
    return isinstance(value, str) and bool(_MD5EXT_RE.fullmatch(value))


def data_path(actor_id: str) -> Path:
    """Return the resolved JSON path for an actor id, rejecting escapes outside DATA_DIR."""
    _validate_actor_id(actor_id)
    base = DATA_DIR.resolve()
    path = (base / f'{actor_id}.json').resolve()
    if not path.is_relative_to(base):
        raise ValueError(f'Actor data path escapes scratch_edition/media/actor-data: {actor_id!r}')
    if not path.is_file():
        raise FileNotFoundError(f'Missing actor data file: scratch_edition/media/actor-data/{actor_id}.json')
    return path


def _parse_costume(actor_id: str, index: int, row: Any) -> Costume:
    if not isinstance(row, dict) or row.keys() != _COSTUME_KEYS:
        raise ValueError(f'{actor_id}: costume[{index}] must have keys {sorted(_COSTUME_KEYS)}')
    name = row['name']
    md5ext = row['md5ext']
    center_x = row['center_x']
    center_y = row['center_y']
    resolution = row['resolution']
    if not isinstance(name, str) or not _is_valid_md5ext(md5ext):
        raise ValueError(f'{actor_id}: costume[{index}] has invalid name or md5ext')
    if not _is_finite_number(center_x) or not _is_finite_number(center_y):
        raise ValueError(f'{actor_id}: costume[{index}] has invalid rotation center')
    if resolution is not None and not _is_strict_int(resolution):
        raise ValueError(f'{actor_id}: costume[{index}] has invalid resolution {resolution!r}')
    return Costume(name, md5ext, center_x, center_y, resolution)


def _parse_sound(actor_id: str, index: int, row: Any) -> Sound:
    if not isinstance(row, dict) or row.keys() != _SOUND_KEYS:
        raise ValueError(f'{actor_id}: sound[{index}] must have keys {sorted(_SOUND_KEYS)}')
    name = row['name']
    md5ext = row['md5ext']
    rate = row['rate']
    sample_count = row['sample_count']
    if not isinstance(name, str) or not _is_valid_md5ext(md5ext):
        raise ValueError(f'{actor_id}: sound[{index}] has invalid name or md5ext')
    if not _is_strict_int(rate) or not _is_strict_int(sample_count):
        raise ValueError(f'{actor_id}: sound[{index}] has invalid rate or sample_count')
    return Sound(name, md5ext, rate, sample_count)


def _parse_lists(actor_id: str, raw: Any) -> dict[str, tuple[Scalar, ...]]:
    if not isinstance(raw, dict):
        raise ValueError(f'{actor_id}: lists section must be a JSON object')
    parsed: dict[str, tuple[Scalar, ...]] = {}
    for name, items in raw.items():
        if not isinstance(name, str) or not isinstance(items, list):
            raise ValueError(f'{actor_id}: invalid list entry for {name!r}')
        for index, item in enumerate(items):
            if not (isinstance(item, (bool, str)) or _is_finite_number(item)):
                raise ValueError(f'{actor_id}: list {name!r}[{index}] has an unsupported {type(item).__name__} value')
        parsed[name] = tuple(items)
    return parsed


def _parse_texts(actor_id: str, raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError(f'{actor_id}: texts section must be a JSON object')
    parsed: dict[str, str] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise ValueError(f'{actor_id}: invalid text entry for {name!r}')
        parsed[name] = value
    return parsed


@cache
def _load(actor_id: str) -> _ActorPayload:
    doc = json.loads(data_path(actor_id).read_text(encoding='utf-8'))
    if not isinstance(doc, dict) or doc.get('schema') != 1 or doc.get('actor') != actor_id:
        raise ValueError(f'{actor_id}: invalid actor data header')
    extra = set(doc) - _TOP_KEYS
    if extra:
        raise ValueError(f'{actor_id}: unexpected actor data keys {sorted(extra)}')

    costume_rows: tuple[Costume, ...] | None = None
    if 'costumes' in doc:
        raw_costumes = doc['costumes']
        if not isinstance(raw_costumes, list):
            raise ValueError(f'{actor_id}: costumes section must be a JSON array')
        costume_rows = tuple(_parse_costume(actor_id, idx, row) for idx, row in enumerate(raw_costumes))

    sound_rows: tuple[Sound, ...] | None = None
    if 'sounds' in doc:
        raw_sounds = doc['sounds']
        if not isinstance(raw_sounds, list):
            raise ValueError(f'{actor_id}: sounds section must be a JSON array')
        sound_rows = tuple(_parse_sound(actor_id, idx, row) for idx, row in enumerate(raw_sounds))

    list_rows = _parse_lists(actor_id, doc['lists']) if 'lists' in doc else None
    text_rows = _parse_texts(actor_id, doc['texts']) if 'texts' in doc else None
    return costume_rows, sound_rows, list_rows, text_rows


def costumes(actor_id: str) -> tuple[Costume, ...]:
    """Return an actor's extracted costumes in exact source order."""
    rows, _, _, _ = _load(actor_id)
    if rows is None:
        raise KeyError(f'{actor_id}: actor data file has no costumes section')
    return rows


def sounds(actor_id: str) -> tuple[Sound, ...]:
    """Return an actor's extracted sounds in exact source order."""
    _, rows, _, _ = _load(actor_id)
    if rows is None:
        raise KeyError(f'{actor_id}: actor data file has no sounds section')
    return rows


def lists(actor_id: str) -> dict[str, list[Scalar]]:
    """Return fresh copies of an actor's extracted lists in exact key order."""
    _, _, rows, _ = _load(actor_id)
    if rows is None:
        raise KeyError(f'{actor_id}: actor data file has no lists section')
    return {name: list(items) for name, items in rows.items()}


def baked_list(actor_id: str, name: str) -> list[Scalar]:
    """Return a fresh copy of one named baked list from an actor's data file."""
    _, _, rows, _ = _load(actor_id)
    if rows is None or name not in rows:
        raise KeyError(f'{actor_id}: no baked list named {name!r}')
    return list(rows[name])


def baked_text(actor_id: str, name: str) -> str:
    """Return one named baked string literal from an actor's data file."""
    _, _, _, rows = _load(actor_id)
    if rows is None or name not in rows:
        raise KeyError(f'{actor_id}: no baked text named {name!r}')
    return rows[name]


def source_paths() -> list[str]:
    """Return sorted repo-relative paths of present per-actor data JSON files."""
    if not DATA_DIR.is_dir():
        return []
    root_resolved = ROOT.resolve()
    return sorted(
        path.resolve().relative_to(root_resolved).as_posix()
        for path in DATA_DIR.glob('*.json')
        if path.is_file()
    )


def clear_cache() -> None:
    _load.cache_clear()
