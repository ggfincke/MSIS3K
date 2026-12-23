# tools/assets/extensions.py
# verify and provision pinned third-party TurboWarp extensions from a local directory

import argparse
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TARGET_REL = 'reference/turbowarp-extensions'
MJS_REL = 'tools/core/turbowarp-extensions.mjs'
ENV_VAR = 'MSIS3_EXTENSIONS'
GALLERY_PAGE = 'https://extensions.turbowarp.org/'
DOWNLOADS_RETRIEVED = '2026-10-16'
DOWNLOADS_NOTE = (
    'Pinned offline copies. Clipping & Blending has a documented local scissor correction; '
    'bare SB3 gallery loading does not include that correction.'
)
CLIPPING_PATCH_REASON = (
    'reuse the rounded endpoint when flipping pen scissor coordinates; prevent overlapping rows'
)
CLIPPING_PATCH_OLD = b'        y = ((-clipbox.y_max / scratchUnitHeight + 0.5) * height) | 0;\n'
CLIPPING_PATCH_NEW = b'        y = height - y2;\n'
CLIPPING_PATCH_TEXT = (
    '--- clippingblending.js\n'
    '+++ clippingblending.js\n'
    '@@ -125,1 +125,1 @@\n'
    '-        y = ((-clipbox.y_max / scratchUnitHeight + 0.5) * height) | 0;\n'
    '+        y = height - y2;\n'
)
LICENSE_NOTES_TEXT = (
    '# TurboWarp extensions\n\n'
    'Pinned copies of [TurboWarp gallery](https://extensions.turbowarp.org/) extensions. '
    'Gamepad and Local Storage were retrieved 2026-10-16; Clipping & Blending was retrieved '
    '2026-11-03. `downloads.json` records each file\'s URL, size and SHA-256. Gamepad and '
    'Local Storage are unchanged. Clipping & Blending includes the local correction described '
    'below; its exact original bytes remain in `clippingblending.upstream.js`.\n\n'
    '| file | URL | bytes | SHA-256 |\n'
    '| --- | --- | --- | --- |\n'
    '| `gamepad.js` (extension id `Gamepad`, by GarboMuffin) | '
    '`https://extensions.turbowarp.org/gamepad.js` | 29,325 | '
    '`595b411c4237defb65662ea131be4e10d52129223fdcbf70b5f637b1a20c3c58` |\n'
    '| `local-storage.js` (extension id `localstorage`, by infernostars and GarboMuffin) | '
    '`https://extensions.turbowarp.org/local-storage.js` | 13,859 | '
    '`5f1e4d25728b8c2d10886a5d0c4553bfe2d8c7f6818df019a1c0a9493ea8d78c` |\n'
    '| `clippingblending.js` (extension id `xeltallivclipblend`, by Vadik1, locally corrected) | '
    '`https://extensions.turbowarp.org/Xeltalliv/clippingblending.js` | 27,910 | '
    '`7a651dbd215141bc47c115ee00507bcdc94402bec04bd47deb0e0643fa653a90` |\n\n'
    'Licence: Gamepad and Local Storage declare `License: MIT AND MPL-2.0` in their headers; '
    '`gamepad.js` also notes that parts follow the MIT-licensed `arpruss.github.io/gamepad.js`. '
    'Clipping & Blending declares `License: MIT`. All original notices are retained.\n\n'
    '`clippingblending.patch` changes the flipped pen-scissor origin to `height - y2`, reusing '
    'the rounded endpoint so complementary clips cannot overlap at fractional framebuffer scales. '
    'The original 27,956-byte script has SHA-256 '
    '`75ae6a27dbfc1476bcad6317ccb8d8ac1a0328361616acfd9f92494b692e5b06`. The offline player embeds '
    'the corrected pin. Opening a bare `.sb3` in ordinary TurboWarp still fetches the gallery '
    'script and does not carry this correction. No upstream submission is included in this work.\n\n'
    'A TurboWarp archive lists an extension\'s gallery URL in `extensionURLs` only when its '
    'blocks use one; turbowarp.org, the TurboWarp desktop app and the packager load it from that '
    'URL. Scratch archives never use them. The headless tools never fetch it: '
    '`tools/core/turbowarp-extensions.mjs` pins the same URLs and hashes, checks these files '
    'against them and `downloads.json`, and the observer and player pages load the files from '
    'the local server. The toolkit\'s allowlist (`TURBOWARP_EXTENSION_ALLOWLIST_V1` in '
    'agentic-scratch) pins the same hashes and the build checks the two agree, so re-vendoring '
    'means updating both pins.\n'
)
REQUIRED_NOTICE_MARKERS = (
    'License: MIT AND MPL-2.0',
    'arpruss.github.io/gamepad.js',
    'License: MIT',
    'GarboMuffin',
    'infernostars',
    'Vadik1',
    'clippingblending.upstream.js',
    'clippingblending.patch',
    '75ae6a27dbfc1476bcad6317ccb8d8ac1a0328361616acfd9f92494b692e5b06',
)
URL_SCHEME_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*://')
MJS_ENTRY_RE = re.compile(
    r"\{\s*id:\s*'(?P<id>[^']+)'\s*,\s*url:\s*'(?P<url>[^']+)'\s*,\s*"
    r"file:\s*'(?P<file>[^']+)'\s*,\s*sha256:\s*'(?P<sha256>[0-9a-f]{64})'\s*,\s*"
    r"route:\s*'(?P<route>[^']+)'\s*\}"
)


@dataclass(frozen=True)
class ExtensionPin:
    filename: str
    extension_id: str | None
    url: str
    route: str | None
    size: int
    sha256: str
    licence: str
    author: str
    retrieved: str
    role: str


# * third-party dependency hashes are public and kept separate from private game asset bundles
PINS: tuple[ExtensionPin, ...] = (
    ExtensionPin(
        filename='gamepad.js',
        extension_id='Gamepad',
        url='https://extensions.turbowarp.org/gamepad.js',
        route='/extensions/gamepad.js',
        size=29325,
        sha256='595b411c4237defb65662ea131be4e10d52129223fdcbf70b5f637b1a20c3c58',
        licence='License: MIT AND MPL-2.0',
        author='GarboMuffin',
        retrieved='2026-10-16',
        role='runtime',
    ),
    ExtensionPin(
        filename='local-storage.js',
        extension_id='localstorage',
        url='https://extensions.turbowarp.org/local-storage.js',
        route='/extensions/local-storage.js',
        size=13859,
        sha256='5f1e4d25728b8c2d10886a5d0c4553bfe2d8c7f6818df019a1c0a9493ea8d78c',
        licence='License: MIT AND MPL-2.0',
        author='infernostars and GarboMuffin',
        retrieved='2026-10-16',
        role='runtime',
    ),
    ExtensionPin(
        filename='clippingblending.js',
        extension_id='xeltallivclipblend',
        url='https://extensions.turbowarp.org/Xeltalliv/clippingblending.js',
        route='/extensions/clippingblending.js',
        size=27910,
        sha256='7a651dbd215141bc47c115ee00507bcdc94402bec04bd47deb0e0643fa653a90',
        licence='License: MIT',
        author='Vadik1',
        retrieved='2026-11-03',
        role='runtime',
    ),
    ExtensionPin(
        filename='clippingblending.upstream.js',
        extension_id=None,
        url='https://extensions.turbowarp.org/Xeltalliv/clippingblending.js',
        route=None,
        size=27956,
        sha256='75ae6a27dbfc1476bcad6317ccb8d8ac1a0328361616acfd9f92494b692e5b06',
        licence='License: MIT',
        author='Vadik1',
        retrieved='2026-11-03',
        role='upstream-reference',
    ),
)
PIN_BY_NAME = {pin.filename: pin for pin in PINS}
RUNTIME_PINS = tuple(pin for pin in PINS if pin.role == 'runtime')
METADATA_FILES = ('clippingblending.patch', 'downloads.json', 'README.md')
ALL_FILES = (*(pin.filename for pin in PINS), *METADATA_FILES)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def downloads_doc() -> dict:
    upstream = PIN_BY_NAME['clippingblending.upstream.js']
    files = []
    for pin in RUNTIME_PINS:
        entry = {
            'url': pin.url,
            'path': f'turbowarp-extensions/{pin.filename}',
        }
        if pin.retrieved != DOWNLOADS_RETRIEVED:
            entry['retrieved'] = pin.retrieved
        entry['bytes'] = pin.size
        entry['sha256'] = pin.sha256
        entry['licence'] = pin.licence
        if pin.filename == 'clippingblending.js':
            entry['upstreamSha256'] = upstream.sha256
            entry['upstreamPath'] = f'turbowarp-extensions/{upstream.filename}'
            entry['localPatch'] = 'clippingblending.patch'
            entry['patchReason'] = CLIPPING_PATCH_REASON
        files.append(entry)
    return {
        'page': GALLERY_PAGE,
        'retrieved': DOWNLOADS_RETRIEVED,
        'note': DOWNLOADS_NOTE,
        'files': files,
    }


def downloads_bytes() -> bytes:
    return (json.dumps(downloads_doc(), indent=2) + '\n').encode('utf-8')


def parse_json_strict(raw: bytes) -> object:
    def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('Repeated JSON key')
        return result

    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_pairs)


def _lstat_or_none(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _read_regular_bytes(path: Path) -> bytes:
    info = _lstat_or_none(path)
    if info is None:
        raise FileNotFoundError(path.name)
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f'Refusing symlink in path: {path}')
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'Expected a regular file: {path}')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(f'Refusing symlink in path: {path}') from error
        raise
    try:
        fd_info = os.fstat(fd)
        if not stat.S_ISREG(fd_info.st_mode):
            raise ValueError(f'Expected a regular file: {path}')
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            return stream.read()
    finally:
        if fd >= 0:
            os.close(fd)


def ensure_safe_path(base: Path, parts: tuple[str, ...]) -> Path:
    try:
        resolved_base = base.resolve()
    except RuntimeError as error:
        raise ValueError(f'Refusing symlink loop in base directory: {base}') from error
    current = base
    for index, part in enumerate(parts):
        if not part or part in ('.', '..') or '/' in part or '\\' in part:
            raise ValueError(f'Unsafe path component: {part!r}')
        current = current / part
        info = _lstat_or_none(current)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f'Refusing symlink in path: {current}')
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Expected directory in path: {current}')
        try:
            resolved = current.resolve()
            parent_resolved = current.parent.resolve()
        except RuntimeError as error:
            raise ValueError(f'Refusing symlink loop in path: {current}') from error
        if resolved.parent != parent_resolved or not resolved.is_relative_to(resolved_base):
            raise ValueError(f'Path escapes base directory: {current}')
    return current


def read_regular_file(directory: Path, name: str) -> bytes:
    path = ensure_safe_path(directory, (name,))
    return _read_regular_bytes(path)


def apply_clipping_patch(upstream_data: bytes) -> bytes:
    upstream_pin = PIN_BY_NAME['clippingblending.upstream.js']
    corrected_pin = PIN_BY_NAME['clippingblending.js']
    if len(upstream_data) != upstream_pin.size or sha256_bytes(upstream_data) != upstream_pin.sha256:
        raise ValueError('clippingblending.upstream.js does not match its verified upstream pin')
    if upstream_data.count(CLIPPING_PATCH_OLD) != 1:
        raise ValueError('Unexpected clippingblending.upstream.js content for scissor patch')
    patched = upstream_data.replace(CLIPPING_PATCH_OLD, CLIPPING_PATCH_NEW, 1)
    if len(patched) != corrected_pin.size or sha256_bytes(patched) != corrected_pin.sha256:
        raise ValueError('Patched clippingblending.js does not match its verified pin')
    return patched


def validate_downloads_doc(raw: bytes) -> list[str]:
    try:
        doc = parse_json_strict(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        return [f'invalid JSON: {error}']
    if not isinstance(doc, dict):
        return ['downloads.json must be a JSON object']
    issues = []
    if doc.get('page') != GALLERY_PAGE:
        issues.append('downloads.json page differs from gallery URL')
    if not isinstance(doc.get('note'), str) or not doc['note'].strip():
        issues.append('downloads.json missing note')
    files = doc.get('files')
    if not isinstance(files, list) or len(files) != len(RUNTIME_PINS):
        return issues + [f'downloads.json must list exactly {len(RUNTIME_PINS)} runtime files']
    if any(not isinstance(item, dict) or not isinstance(item.get('url'), str) for item in files):
        return issues + ['downloads.json contains an invalid URL']
    by_url = {item['url']: item for item in files}
    upstream = PIN_BY_NAME['clippingblending.upstream.js']
    for pin in RUNTIME_PINS:
        entry = by_url.get(pin.url)
        if not entry:
            issues.append(f'downloads.json missing entry for {pin.filename}')
            continue
        expected_path = f'turbowarp-extensions/{pin.filename}'
        if (entry.get('path') != expected_path or type(entry.get('bytes')) is not int
                or entry.get('bytes') != pin.size or entry.get('sha256') != pin.sha256
                or entry.get('licence') != pin.licence):
            issues.append(f'downloads.json metadata mismatch for {pin.filename}')
        if pin.filename == 'clippingblending.js':
            if (entry.get('upstreamSha256') != upstream.sha256
                    or entry.get('upstreamPath') != f'turbowarp-extensions/{upstream.filename}'
                    or entry.get('localPatch') != 'clippingblending.patch'
                    or not isinstance(entry.get('patchReason'), str)
                    or not entry['patchReason'].strip()):
                issues.append('downloads.json missing or mismatched clipping patch metadata')
    return issues


def validate_license_notes(raw: bytes) -> list[str]:
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        return [f'invalid UTF-8: {error}']
    missing = [marker for marker in REQUIRED_NOTICE_MARKERS if marker not in text]
    if missing:
        return [f'missing required notice text: {", ".join(missing)}']
    return []


def _inspect_mjs_mirror(root: Path) -> tuple[str, str | None]:
    try:
        mjs_path = ensure_safe_path(root, tuple(MJS_REL.split('/')))
    except ValueError as error:
        return 'invalid', str(error)
    info = _lstat_or_none(mjs_path)
    if info is None:
        return 'missing', f'{MJS_REL} is missing'
    if stat.S_ISLNK(info.st_mode):
        return 'symlink', f'{MJS_REL} is a symlink'
    if not stat.S_ISREG(info.st_mode):
        return 'invalid', f'{MJS_REL} is not a regular file'
    try:
        text = _read_regular_bytes(mjs_path).decode('utf-8')
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return 'invalid', f'{MJS_REL} unreadable: {error}'
    matches = list(MJS_ENTRY_RE.finditer(text))
    parsed = {match.group('id'): match.groupdict() for match in matches}
    issues = []
    if len(matches) != len(RUNTIME_PINS) or len(parsed) != len(RUNTIME_PINS):
        issues.append(f'{MJS_REL} defines {len(matches)} extensions, expected {len(RUNTIME_PINS)}')
    for pin in RUNTIME_PINS:
        record = parsed.get(pin.extension_id or '')
        expected_file = f'{TARGET_REL}/{pin.filename}'
        if not record:
            issues.append(f'{MJS_REL} missing {pin.extension_id}')
            continue
        if (record['url'] != pin.url or record['file'] != expected_file
                or record['sha256'] != pin.sha256 or record['route'] != pin.route):
            issues.append(f'{MJS_REL} pin mismatch for {pin.extension_id}')
    if issues:
        return 'mismatch', '; '.join(issues)
    return 'ok', None


def check_mjs_pins(root: Path | None = None) -> list[str]:
    base = ROOT if root is None else root
    _, error = _inspect_mjs_mirror(base)
    return [error] if error else []


def verify_pin_bytes(pin: ExtensionPin, data: bytes) -> str | None:
    actual_size = len(data)
    actual_sha = sha256_bytes(data)
    if actual_size == pin.size and actual_sha == pin.sha256:
        return None
    if pin.filename == 'clippingblending.js':
        upstream = PIN_BY_NAME['clippingblending.upstream.js']
        if actual_size == upstream.size and actual_sha == upstream.sha256:
            return (
                'matches unmodified upstream pin (75ae6a27...); '
                'supply the corrected pin or re-run install with --apply-clipping-patch'
            )
    return (
        f'expected {pin.size} bytes sha256 {pin.sha256[:12]}..., '
        f'got {actual_size} bytes sha256 {actual_sha[:12]}...'
    )


def resolve_source_dir(source_arg: str | None) -> Path:
    if not source_arg:
        raise ValueError(
            f'Supply --from DIRECTORY or {ENV_VAR} pointing at a local directory of pinned '
            'TurboWarp extension scripts (separate from MSIS3_ASSETS game asset bundles)'
        )
    if URL_SCHEME_RE.match(source_arg):
        raise ValueError('Offline only: supply a local directory path, never a URL')
    source = Path(source_arg).expanduser()
    if not source.exists():
        raise ValueError(f'Source directory does not exist: {source}')
    resolved = source.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError(f'Source path is not a directory: {resolved}')
    if ((resolved / 'manifest.json').is_file()
            and any(resolved.glob('*.tar.zst'))
            and not (resolved / 'gamepad.js').exists()):
        raise ValueError(
            'Source looks like a game asset bundle mirror; TurboWarp extensions are provisioned '
            f'separately from a local extension directory via --from or {ENV_VAR}'
        )
    return resolved


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def load_clipping_pair(source: Path, apply_patch: bool) -> tuple[bytes, bytes]:
    upstream_pin = PIN_BY_NAME['clippingblending.upstream.js']
    corrected_pin = PIN_BY_NAME['clippingblending.js']
    has_upstream = _present(source / upstream_pin.filename)
    has_corrected = _present(source / corrected_pin.filename)
    if not apply_patch:
        if not has_upstream:
            raise ValueError(f'Missing pinned source file: {upstream_pin.filename}')
        if not has_corrected:
            raise ValueError(f'Missing pinned source file: {corrected_pin.filename}')
        upstream_data = read_regular_file(source, upstream_pin.filename)
        corrected_data = read_regular_file(source, corrected_pin.filename)
    elif has_upstream and has_corrected:
        upstream_data = read_regular_file(source, upstream_pin.filename)
        corrected_data = read_regular_file(source, corrected_pin.filename)
    elif has_upstream:
        upstream_data = read_regular_file(source, upstream_pin.filename)
        corrected_data = apply_clipping_patch(upstream_data)
    elif has_corrected:
        candidate = read_regular_file(source, corrected_pin.filename)
        if len(candidate) == upstream_pin.size and sha256_bytes(candidate) == upstream_pin.sha256:
            upstream_data = candidate
            corrected_data = apply_clipping_patch(upstream_data)
        else:
            raise ValueError(
                'clippingblending.js does not match the verified upstream pin required by '
                '--apply-clipping-patch'
            )
    else:
        raise ValueError(
            'Missing clippingblending.upstream.js (or upstream-pinned clippingblending.js) in source'
        )
    for pin, data in ((upstream_pin, upstream_data), (corrected_pin, corrected_data)):
        error = verify_pin_bytes(pin, data)
        if error:
            raise ValueError(f'Invalid {pin.filename} in source: {error}')
    if apply_clipping_patch(upstream_data) != corrected_data:
        raise ValueError('clippingblending.js does not match the documented patch of upstream')
    return corrected_data, upstream_data


def load_source(source_arg: str | None, apply_patch: bool = False) -> dict[str, bytes]:
    source = resolve_source_dir(source_arg)
    payload: dict[str, bytes] = {}
    for name in ('gamepad.js', 'local-storage.js'):
        pin = PIN_BY_NAME[name]
        try:
            data = read_regular_file(source, name)
        except FileNotFoundError as exc:
            raise ValueError(f'Missing pinned source file: {name}') from exc
        error = verify_pin_bytes(pin, data)
        if error:
            raise ValueError(f'Invalid {name} in source: {error}')
        payload[name] = data
    corrected, upstream = load_clipping_pair(source, apply_patch)
    payload['clippingblending.js'] = corrected
    payload['clippingblending.upstream.js'] = upstream
    if _present(source / 'downloads.json'):
        raw_downloads = read_regular_file(source, 'downloads.json')
        issues = validate_downloads_doc(raw_downloads)
        if issues:
            raise ValueError('Invalid downloads.json in source: ' + '; '.join(issues))
    payload['clippingblending.patch'] = CLIPPING_PATCH_TEXT.encode('utf-8')
    payload['downloads.json'] = downloads_bytes()
    payload['README.md'] = LICENSE_NOTES_TEXT.encode('utf-8')
    return payload


def _inspect_pin_file(dest: Path, pin: ExtensionPin) -> tuple[dict[str, object], str | None, bytes | None]:
    path = dest / pin.filename
    meta: dict[str, object] = {'sha256': pin.sha256, 'bytes': pin.size}
    info = _lstat_or_none(path)
    if info is None:
        return {**meta, 'status': 'missing'}, 'missing', None
    if stat.S_ISLNK(info.st_mode):
        return {**meta, 'status': 'symlink'}, 'symlink', None
    if not stat.S_ISREG(info.st_mode):
        return {**meta, 'status': 'invalid'}, 'not a regular file', None
    try:
        data = _read_regular_bytes(path)
    except (OSError, ValueError) as error:
        return {**meta, 'status': 'invalid'}, str(error), None
    error = verify_pin_bytes(pin, data)
    if error:
        return {**meta, 'status': 'mismatch'}, error, None
    return {**meta, 'status': 'ok'}, None, data


def _inspect_metadata_file(dest: Path, name: str, validator) -> tuple[dict[str, object], str | None]:
    path = dest / name
    info = _lstat_or_none(path)
    if info is None:
        return {'status': 'missing'}, 'missing'
    if stat.S_ISLNK(info.st_mode):
        return {'status': 'symlink'}, 'symlink'
    if not stat.S_ISREG(info.st_mode):
        return {'status': 'invalid'}, 'not a regular file'
    try:
        raw = _read_regular_bytes(path)
    except (OSError, ValueError) as error:
        return {'status': 'invalid'}, str(error)
    problems = validator(raw)
    if problems:
        return {'status': 'invalid'}, '; '.join(problems)
    return {'status': 'ok'}, None


def validate_patch_file(raw: bytes) -> list[str]:
    return [] if raw == CLIPPING_PATCH_TEXT.encode('utf-8') else ['differs from documented scissor patch']


def _record_file_issue(
    rel: str,
    status: object,
    error: str,
    missing: list[str],
    invalid: dict[str, str],
) -> None:
    if status == 'missing':
        missing.append(rel)
    else:
        invalid[rel] = error


def _inspect_extension_files(
    dest: Path,
) -> tuple[dict[str, dict[str, object]], dict[str, str], list[str], dict[str, str]]:
    files: dict[str, dict[str, object]] = {}
    issues: dict[str, str] = {}
    missing: list[str] = []
    invalid: dict[str, str] = {}
    js_bytes: dict[str, bytes] = {}
    for pin in PINS:
        entry, error, data = _inspect_pin_file(dest, pin)
        files[pin.filename] = entry
        if error:
            issues[pin.filename] = error
            _record_file_issue(f'{TARGET_REL}/{pin.filename}', entry['status'], error, missing, invalid)
        elif data is not None:
            js_bytes[pin.filename] = data
    if ('clippingblending.js' in js_bytes and 'clippingblending.upstream.js' in js_bytes
            and apply_clipping_patch(js_bytes['clippingblending.upstream.js']) != js_bytes['clippingblending.js']):
        reason = 'differs from documented patch of clippingblending.upstream.js'
        issues['clippingblending.js'] = reason
        files['clippingblending.js']['status'] = 'mismatch'
        invalid[f'{TARGET_REL}/clippingblending.js'] = reason
    for name, validator in (
        ('clippingblending.patch', validate_patch_file),
        ('downloads.json', validate_downloads_doc),
        ('README.md', validate_license_notes),
    ):
        entry, error = _inspect_metadata_file(dest, name, validator)
        files[name] = entry
        if error:
            issues[name] = error
            _record_file_issue(f'{TARGET_REL}/{name}', entry['status'], error, missing, invalid)
    return files, issues, missing, invalid


def inspect_target(root: Path | None = None) -> dict[str, object]:
    base = ROOT if root is None else root
    dest_error: str | None = None
    dest: Path | None = None
    try:
        dest = ensure_safe_path(base, ('reference', 'turbowarp-extensions'))
        info = _lstat_or_none(dest)
        if info is not None and not stat.S_ISDIR(info.st_mode):
            dest_error = f'{TARGET_REL} is not a directory'
    except ValueError as error:
        dest_error = str(error)

    if dest_error is not None:
        files = {name: {'status': 'invalid'} for name in ALL_FILES}
        issues = {name: dest_error for name in ALL_FILES}
        missing: list[str] = []
        invalid = {f'{TARGET_REL}/{name}': dest_error for name in ALL_FILES}
    else:
        assert dest is not None
        files, issues, missing, invalid = _inspect_extension_files(dest)

    mjs_status, mjs_error = _inspect_mjs_mirror(base)
    if mjs_error:
        issues[MJS_REL] = mjs_error
        _record_file_issue(MJS_REL, mjs_status, mjs_error, missing, invalid)
    return {
        'target': TARGET_REL,
        'distinctFromGameAssets': True,
        'envVar': ENV_VAR,
        'files': files,
        'issues': issues,
        'missing': sorted(missing),
        'invalid': dict(sorted(invalid.items())),
        'ok': not issues,
    }


def _plan_install(
    dest_dir: Path,
    payload: dict[str, bytes],
) -> tuple[list[tuple[str, bytes, Path]], list[str]]:
    pending: list[tuple[str, bytes, Path]] = []
    unchanged: list[str] = []
    conflicts: list[str] = []
    for name, expected in payload.items():
        dest = dest_dir / name
        info = _lstat_or_none(dest)
        if info is None:
            pending.append((name, expected, dest))
        elif stat.S_ISLNK(info.st_mode):
            conflicts.append(f'{TARGET_REL}/{name} (symlink)')
        elif not stat.S_ISREG(info.st_mode) or _read_regular_bytes(dest) != expected:
            conflicts.append(f'{TARGET_REL}/{name}')
        else:
            unchanged.append(name)
    if conflicts:
        raise ValueError('Existing file differs, left untouched: ' + ', '.join(conflicts))
    return pending, unchanged


def _stage_and_link(dest_dir: Path, pending: list[tuple[str, bytes, Path]]) -> None:
    # stage in the target directory and hard-link so partial writes or overwrites cannot happen
    with tempfile.TemporaryDirectory(dir=dest_dir, prefix='.stage-') as stage_name:
        stage_dir = Path(stage_name)
        staged: list[tuple[str, bytes, Path, Path]] = []
        for name, expected, dest in pending:
            temp_file = stage_dir / name
            with temp_file.open('xb') as output:
                output.write(expected)
            if sha256_file(temp_file) != sha256_bytes(expected):
                raise ValueError(f'Staging verification failed: {name}')
            staged.append((name, expected, temp_file, dest))
        for name, expected, temp_file, dest in staged:
            try:
                os.link(temp_file, dest)
            except FileExistsError:
                if _lstat_or_none(dest) is None or _read_regular_bytes(dest) != expected:
                    raise ValueError(f'Existing file differs, left untouched: {TARGET_REL}/{name}') from None


def install_from_source(
    source_arg: str | None,
    apply_patch: bool = False,
    dry_run: bool = False,
    root: Path | None = None,
) -> tuple[list[str], list[str]]:
    base = ROOT if root is None else root
    payload = load_source(source_arg, apply_patch=apply_patch)
    dest_dir = ensure_safe_path(base, ('reference', 'turbowarp-extensions'))
    dest_info = _lstat_or_none(dest_dir)
    if dest_info is not None and not stat.S_ISDIR(dest_info.st_mode):
        raise ValueError(f'Existing path is not a directory: {TARGET_REL}')
    pending, unchanged = _plan_install(dest_dir, payload)
    if dry_run or not pending:
        return [name for name, _, _ in pending], unchanged
    dest_dir.mkdir(parents=True, exist_ok=True)
    ensure_safe_path(base, ('reference', 'turbowarp-extensions'))
    _stage_and_link(dest_dir, pending)
    return [name for name, _, _ in pending], unchanged


def render_report(
    args: argparse.Namespace,
    state: dict[str, object],
    installed: list[str] | None = None,
    unchanged: list[str] | None = None,
) -> None:
    if args.json:
        output = dict(state)
        if installed is not None:
            output['wouldInstall' if args.dry_run else 'installed'] = installed
            output['unchanged'] = unchanged or []
        print(json.dumps(output, indent=2))
        return
    print(f'TurboWarp extensions ({TARGET_REL}, separate from game asset bundles)')
    if installed is not None:
        verb = 'Would install' if args.dry_run else 'Installed'
        print(f'{verb}: {len(installed)} file(s); unchanged: {len(unchanged or [])} file(s)')
    issues = state['issues']
    if not issues:
        print('Status: OK (4 pinned scripts, clippingblending.patch, downloads.json, README.md)')
    else:
        print(f'Status: {len(issues)} issue(s)')
        for name, reason in issues.items():
            print(f'  {name}: {reason}')
    if args.verbose:
        for pin in PINS:
            status = state['files'][pin.filename]['status']
            print(f'  [{status}] {pin.filename} ({pin.size} bytes, {pin.sha256}, {pin.licence})')
    if issues:
        print(
            f'Provision offline from a local directory with: '
            f'python tools/assets/extensions.py install --from DIRECTORY (or set {ENV_VAR}).'
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            'Offline verification and explicit local-directory provisioning for pinned '
            'third-party TurboWarp extension scripts (separate from game asset bundles).'
        )
    )
    parser.add_argument('action', choices=('status', 'verify', 'install'))
    parser.add_argument(
        '--from',
        dest='source',
        default=os.environ.get(ENV_VAR),
        help=f'Local directory holding pinned extension scripts (default: ${ENV_VAR})',
    )
    parser.add_argument(
        '--apply-clipping-patch',
        action='store_true',
        help='Derive verified clippingblending.js from verified upstream bytes in --from',
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='For install: verify source and check destination conflicts without writing files',
    )
    parser.add_argument('--json', action='store_true', help='Emit machine-readable JSON')
    parser.add_argument('--verbose', action='store_true', help='Show exact pin sizes, hashes, and licenses')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dry_run and args.action != 'install':
        parser.error('--dry-run is only valid with install')
    if args.apply_clipping_patch and args.action != 'install' and not args.source:
        parser.error('--apply-clipping-patch requires --from or install')
    raw_argv = argv if argv is not None else sys.argv[1:]
    explicit_from = any(tok == '--from' or tok.startswith('--from=') for tok in raw_argv)
    installed = None
    unchanged = None
    if args.action == 'install':
        installed, unchanged = install_from_source(
            args.source,
            apply_patch=args.apply_clipping_patch,
            dry_run=args.dry_run,
        )
    elif args.source and (args.action == 'status' or explicit_from):
        load_source(args.source, apply_patch=args.apply_clipping_patch)
    state = inspect_target()
    render_report(args, state, installed=installed, unchanged=unchanged)
    if args.action == 'status':
        return 0
    if args.action == 'install' and args.dry_run:
        return 0
    return 0 if state['ok'] else 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f'Cannot use TurboWarp extensions: {error}')
