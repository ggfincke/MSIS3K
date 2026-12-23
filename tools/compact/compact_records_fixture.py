# tools/compact/compact_records_fixture.py
# encode tools/compact/compact-records.test.ts fixture record sources through scratch_edition.stored, reporting no verdicts

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# run as a script, python puts tools/compact/ first on the path; scratch_edition imports from the repo root
if __name__ == '__main__':
    sys.path[0] = str(ROOT)

from scratch_edition import stored


def _clear_caches() -> None:
    for value in vars(stored).values():
        if hasattr(value, 'cache_clear'):
            value.cache_clear()


def encode(files: dict[str, str]) -> dict:
    """Build both level data sheets from in-memory record sources, the step content.assets() takes before packing.

    Returns each non-empty record's payload as hex, or the ValueError that refused the sheets.
    """
    orig_read_json, orig_command_lines = stored._read_json, stored._command_lines
    _clear_caches()
    stored._read_json = lambda relative: json.loads(files[relative])
    stored._command_lines = lambda relative: files[relative].splitlines()
    try:
        try:
            stored.sheets()
        except ValueError as error:
            return {'rejected': str(error)}
        return {'records': {record.id: record.payload.hex() for record in stored.records() if record.payload}}
    finally:
        stored._read_json, stored._command_lines = orig_read_json, orig_command_lines
        _clear_caches()


# usage: uv run python -B tools/compact/compact_records_fixture.py < CASES.json, where CASES maps a case name to its record
# files ({records-relative path: text}); prints {name: {records: {id: hex}} | {rejected: message}}
if __name__ == '__main__':
    print(json.dumps({name: encode(files) for name, files in json.load(sys.stdin).items()}))
