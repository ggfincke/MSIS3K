# tools/assets/check_source.py
# verify public source trees, history, identities, and policy changes

import argparse
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ALLOWLIST_PATH = 'tools/assets/source-allowlist.txt'
LOCK_PATH = 'assets.lock.json'

NOREPLY_HOST = 'users.noreply.github.com'
OWNER_EMAIL = '@'.join(('111994014+ggfincke', NOREPLY_HOST))
GITHUB_WEB_NAME = 'GitHub'
GITHUB_WEB_EMAIL = '@'.join(('noreply', 'github.com'))

NOREPLY_EMAIL_RE = re.compile(
    r'^(?:[0-9]+\+)?[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\[bot\])?@'
    + re.escape(NOREPLY_HOST) + r'$'
)

# valid ai tool coauthor trailers: (display prefix, email local part, email host)
TOOL_COAUTHORS = (
    ('Codex', 'codex', 'openai.com'),
    ('Claude', 'noreply', 'anthropic.com'),
    ('Gemini', 'noreply', 'google.com'),
    ('Cursor', 'cursoragent', 'cursor.com'),
)

TOOL_COAUTHOR_RES = tuple(
    re.compile(
        r'^(?i:Co-authored-by):\s+(?P<name>'
        + re.escape(tool)
        + r'(?:\s+[A-Za-z0-9 ._()+-]{1,64})?)\s+<'
        + re.escape('@'.join((local, host)))
        + r'>$'
    )
    for tool, local, host in TOOL_COAUTHORS
)

GITHUB_COAUTHOR_RE = re.compile(
    r'^(?i:Co-authored-by):\s+(?P<name>[^<>\r\n@]{1,80})\s+<'
    r'(?:[0-9]+\+)?[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\[bot\])?@'
    + re.escape(NOREPLY_HOST) + r'>$'
)

REQUIRED_FILES = frozenset({
    'LICENSE',
    'NOTICE.md',
    'CREDITS.md',
    'README.md',
    '.gitignore',
    LOCK_PATH,
    ALLOWLIST_PATH,
})

REQUIRED_ATTRIBUTION = {
    'CREDITS.md': ('SpinnRG', 'Sonic 3 A.I.R.', 'SEGA'),
    'NOTICE.md': ('MIT', 'SEGA', 'third-party'),
    'LICENSE': ('MIT License', 'Permission is hereby granted'),
}

# immutable hard-deny rules apply even if tools/assets/source-allowlist.txt is edited
DENIED_PREFIXES = (
    'assets/',
    'reference/',
    'web/art/',
    'scratch_edition/media/',
    'scratch_edition/records/',
    'scratch_edition/sk/media/',
    'scratch_edition/sk/records/',
    'dev-docs/',
    'cache/',
    'output/',
    '.agents/',
)

DENIED_SEGMENTS = frozenset({'__pycache__', '.git', 'node_modules'})
DENIED_EXACT_PATHS = frozenset({
    'MSIS3.code-workspace',
})
DENIED_BASENAMES = frozenset({
    '.DS_Store',
    '.env',
    'id_rsa',
    'id_ed25519',
    'id_ecdsa',
    'id_dsa',
})
DENIED_ZONE_DIRS = frozenset({'assets', 'decoded', 'builds', 'generated', 'evidence'})

DENIED_EXTENSIONS = frozenset({
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.ico', '.tif', '.tiff',
    '.psd', '.xcf', '.piskel', '.svg',
    '.wav', '.flac', '.mp3', '.ogg', '.opus', '.m4a', '.aac', '.aif', '.aiff',
    '.mid', '.midi', '.vgm', '.vgz', '.spc', '.nsf',
    '.mp4', '.webm', '.mov', '.avi', '.mkv',
    '.ttf', '.otf', '.woff', '.woff2',
    '.sb3', '.sb2', '.bin', '.unc', '.rom', '.smd', '.gen', '.32x', '.iso',
    '.zip', '.gz', '.zst', '.tar', '.tgz', '.xz', '.bz2', '.7z', '.rar',
    '.pyc', '.pyo', '.so', '.dll', '.dylib', '.exe', '.wasm',
    '.pem', '.key', '.p12', '.pfx', '.jks', '.kdbx',
})

SENSITIVE_EXACT = frozenset({
    'tools/verify/entry.ts',
    'tools/verify/check-preview.ts',
    'tools/verify/hosted.ts',
    'tools/verify/hosted-restore.sh',
    'tools/verify/hosted-setup.sh',
    'tools/verify/shards.ts',
    LOCK_PATH,
    '.gitignore',
    '.nvmrc',
    '.python-version',
    'ruff.toml',
    'tools/verify/public.ts',
    'tools/verify/typecheck.ts',
    'tools/core/turbowarp-extensions.mjs',
    'LICENSE',
    'NOTICE.md',
    'CREDITS.md',
    'tools/core/toolkit-pin.json',
    'package.json',
    'package-lock.json',
    'uv.lock',
})
SENSITIVE_PREFIXES = ('.github/', 'tools/assets/')

# patterns avoid matching their own literals so check_source.py scans itself cleanly
PRIVATE_KEY_PATTERN = f"{'-' * 5}BEGIN [A-Z0-9 ]*PRIVATE KEY{'-' * 5}"
TEXT_RULES = (
    ('personal path', re.compile(
        r'(?<![A-Za-z0-9_])/(?:home|Users|mnt/[a-zA-Z]/Users)/'
        r'[A-Za-z0-9._-]+(?:/|(?=$|[\s\'"<>|:,;)]))'
    )),
    ('personal path', re.compile(r'[A-Za-z]:[/\\]Users[/\\][^/\\\s\'"<>|]+')),
    ('private key', re.compile(PRIVATE_KEY_PATTERN)),
    ('secret token', re.compile(
        r'\b(?:gh[pousr]_|github_pat_|xox[baprs]-|npm_|pypi-)[A-Za-z0-9_-]{16,}'
    )),
    ('aws key', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('api key', re.compile(
        r'\b(?:AIza[0-9A-Za-z_-]{35}|sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{20,})\b'
    )),
    ('credential url', re.compile(r'https?://[^/\s:@]+:[^/\s@]+@[^\s/]+')),
    ('embedded media', re.compile(
        r'(?i)data:(?:image|audio|video|font|application/octet-stream)/[^,\s\'"<>]+,'
    )),
    ('embedded numerical payload', re.compile(r'(?:[+-]?(?:0x[0-9a-fA-F]+|[0-9]+)\s*,\s*){128}')),
    ('private storage link', re.compile(r'drive[.]google[.]com/(?:file/d/|drive/folders/|open[?]id=)')),
    ('opaque data', re.compile(r'[A-Za-z0-9+/]{400,}')),
    ('opaque hex', re.compile(r'(?<![0-9a-fA-F])[0-9a-fA-F]{256,}(?![0-9a-fA-F])')),
    ('opaque bytes', re.compile(r'(?:\\x[0-9a-fA-F]{2}){128,}')),
    ('email', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')),
)

URLSAFE_OPAQUE_RE = re.compile(r'[A-Za-z0-9_-]{400,}')
WRAPPED_B64_LINE_RE = re.compile(r'^\s*[\'"]?[A-Za-z0-9+/]{60,}=*[\'"]?,?\s*$')
SENSITIVE_EXIT_CODE = 3


@dataclass(frozen=True)
class CommitMeta:
    oid: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    committer_name: str
    committer_email: str
    message: str


@dataclass(frozen=True)
class ScanResult:
    mode: str
    revisions: int
    blobs: int
    sensitive_changes: tuple[str, ...] = ()


class BatchReader:
    """Stream git blob objects through one long-lived cat-file --batch process."""

    def __init__(self, repo: Path):
        self._proc = subprocess.Popen(
            ['git', '-C', str(repo), 'cat-file', '--batch'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def __enter__(self) -> 'BatchReader':
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self._proc.stdin:
            self._proc.stdin.close()
        if self._proc.stdout:
            self._proc.stdout.close()
        self._proc.wait()

    def read_blob(self, oid: str) -> bytes:
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(oid.encode('ascii') + b'\n')
        self._proc.stdin.flush()
        header = self._proc.stdout.readline().decode('utf-8', errors='replace').strip()
        parts = header.split()
        if len(parts) != 3 or parts[1] != 'blob':
            raise ValueError(f'Unexpected git object header for {oid}: {header!r}')
        size = int(parts[2])
        data = self._read_exact(size)
        if self._read_exact(1) != b'\n':
            raise ValueError(f'Malformed cat-file framing for {oid}')
        return data

    def _read_exact(self, size: int) -> bytes:
        assert self._proc.stdout is not None
        chunks: list[bytes] = []
        remaining = size
        while remaining > 0:
            chunk = self._proc.stdout.read(remaining)
            if not chunk:
                raise ValueError('Unexpected EOF from git cat-file --batch')
            chunks.append(chunk)
            remaining -= len(chunk)
        return b''.join(chunks)


def run_git(repo: Path, *args: str, stdin_data: bytes | None = None) -> bytes:
    proc = subprocess.run(
        ['git', '-C', str(repo), *args],
        input=stdin_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode('utf-8', errors='replace').strip()
        raise ValueError(f"git {' '.join(args)} failed: {detail}")
    return proc.stdout


def resolve_repo(repo: Path | None) -> Path:
    base = (repo or Path.cwd()).resolve()
    top = run_git(base, 'rev-parse', '--show-toplevel').decode('utf-8').strip()
    return Path(top)


def require_full_clone(repo: Path) -> None:
    if run_git(repo, 'rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('History audit requires a full clone')


def check_path_syntax(path: str) -> list[str]:
    if not path or path.startswith('/') or path.endswith('/') or '//' in path or '\\' in path:
        raise ValueError(f'Unsafe tracked path: {path!r}')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        raise ValueError(f'Control character in tracked path: {path!r}')
    parts = path.split('/')
    if any(part in {'', '.', '..'} or part in DENIED_SEGMENTS for part in parts):
        raise ValueError(f'Forbidden path segment: {path}')
    return parts


def check_path(path: str) -> None:
    parts = check_path_syntax(path)
    if path in DENIED_EXACT_PATHS or path.startswith(DENIED_PREFIXES):
        raise ValueError(f'Immutable hard-denied path: {path}')
    name = parts[-1]
    if name in DENIED_BASENAMES or name.startswith('.env.'):
        raise ValueError(f'Immutable hard-denied filename: {path}')
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in DENIED_EXTENSIONS:
        raise ValueError(f'Immutable hard-denied extension ({suffix}): {path}')
    check_zone_path(path, parts)


def check_zone_path(path: str, parts: list[str]) -> None:
    if parts[0] != 'zones' or len(parts) < 3:
        return
    if len(parts) >= 4 and parts[2] in DENIED_ZONE_DIRS:
        raise ValueError(f'Immutable hard-denied zone directory: {path}')
    if len(parts) == 3 and '.json' in parts[2].lower() and parts[2] != 'manifest.json':
        raise ValueError(f'Immutable hard-denied zone metadata: {path}')


def is_sensitive_path(path: str) -> bool:
    return path in SENSITIVE_EXACT or path.startswith(SENSITIVE_PREFIXES)


def has_wrapped_opaque(text: str) -> bool:
    run = 0
    for line in text.splitlines():
        if WRAPPED_B64_LINE_RE.match(line):
            payload = line.strip().strip(',\'"')
            run += len(payload)
            if run >= 400:
                return True
        else:
            run = 0
    return False


def check_text(name: str, text: str) -> None:
    for reason, pattern in TEXT_RULES:
        if pattern.search(text):
            raise ValueError(f'{name}: rejected {reason}')
    for match in URLSAFE_OPAQUE_RE.finditer(text):
        if not set(match.group(0)) <= {'_', '-'}:
            raise ValueError(f'{name}: rejected opaque data')
    if has_wrapped_opaque(text):
        raise ValueError(f'{name}: rejected wrapped opaque data')


def decode_text(path: str, raw: bytes) -> str:
    if b'\x00' in raw:
        raise ValueError(f'{path}: rejected binary content')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError(f'{path}: rejected non-UTF-8 content') from error


def has_trial_flag(value: object) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'trial' and (
                item is True or (isinstance(item, str) and item.lower() == 'true')
            ):
                return True
            if has_trial_flag(item):
                return True
    elif isinstance(value, list):
        return any(has_trial_flag(item) for item in value)
    return False


def check_lock_json(text: str) -> None:
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f'{LOCK_PATH}: invalid JSON') from error
    if not isinstance(doc, dict):
        raise ValueError(f'{LOCK_PATH}: expected JSON object')
    if has_trial_flag(doc):
        raise ValueError(f'{LOCK_PATH}: trial lock is rejected')


def parse_allowlist(text: str) -> frozenset[str]:
    if '\r' in text or text.startswith('\ufeff'):
        raise ValueError(f'{ALLOWLIST_PATH}: CRLF or BOM not allowed')
    lines = text.splitlines()
    if not lines:
        raise ValueError(f'{ALLOWLIST_PATH}: allowlist is empty')
    for line in lines:
        if line != line.strip() or not line:
            raise ValueError(f'{ALLOWLIST_PATH}: invalid blank or padded entry')
        check_path(line)
    if len(lines) != len(set(lines)):
        raise ValueError(f'{ALLOWLIST_PATH}: duplicate entries')
    if lines != sorted(lines):
        raise ValueError(f'{ALLOWLIST_PATH}: entries must be sorted')
    return frozenset(lines)


def check_identity(role: str, name: str, email: str, strict_initial: bool, oid: str) -> None:
    if not name.strip():
        raise ValueError(f'{oid[:12]}: empty {role} name')
    check_text(f'{oid[:12]} {role} name', name)
    if strict_initial:
        if email != OWNER_EMAIL:
            raise ValueError(f'{oid[:12]}: initial {role} email must be owner noreply')
        return
    if name == GITHUB_WEB_NAME and email == GITHUB_WEB_EMAIL:
        return
    if not NOREPLY_EMAIL_RE.fullmatch(email):
        raise ValueError(f'{oid[:12]}: invalid {role} email identity')


def strip_valid_coauthors(oid: str, message: str) -> str:
    kept: list[str] = []
    for raw_line in message.splitlines():
        line = raw_line.rstrip('\r')
        matched = next((m for pat in TOOL_COAUTHOR_RES if (m := pat.fullmatch(line))), None)
        if matched is None:
            matched = GITHUB_COAUTHOR_RE.fullmatch(line)
        if matched is not None:
            check_text(f'{oid[:12]} coauthor name', matched.group('name'))
            continue
        kept.append(line)
    return '\n'.join(kept)


def check_commit(meta: CommitMeta, strict_initial: bool) -> None:
    check_identity('author', meta.author_name, meta.author_email, strict_initial, meta.oid)
    check_identity('committer', meta.committer_name, meta.committer_email, strict_initial, meta.oid)
    cleaned = strip_valid_coauthors(meta.oid, meta.message)
    check_text(f'{meta.oid[:12]} commit message', cleaned)


def load_commits(repo: Path, revisions: list[str]) -> list[CommitMeta]:
    if not revisions:
        return []
    stdin_data = ('\n'.join(revisions) + '\n').encode('ascii')
    raw = run_git(
        repo,
        'log',
        '--no-walk=unsorted',
        '--stdin',
        '-z',
        '--format=%H%x00%P%x00%an%x00%ae%x00%cn%x00%ce%x00%B',
        stdin_data=stdin_data,
    )
    if not raw:
        return []
    if not raw.endswith(b'\x00'):
        raise ValueError('Malformed git log output')
    fields = raw[:-1].split(b'\x00')
    if len(fields) % 7 != 0:
        raise ValueError('Unexpected git log field count')
    commits: list[CommitMeta] = []
    for index in range(0, len(fields), 7):
        values = [part.decode('utf-8', errors='strict') for part in fields[index:index + 7]]
        parents = tuple(values[1].split()) if values[1] else ()
        commits.append(CommitMeta(values[0], parents, values[2], values[3], values[4], values[5], values[6]))
    return commits


def list_tree(repo: Path, oid: str) -> dict[str, str]:
    raw = run_git(repo, 'ls-tree', '-rz', oid)
    entries: dict[str, str] = {}
    for row in raw.split(b'\x00'):
        if not row:
            continue
        try:
            meta_bytes, path_bytes = row.split(b'\t', 1)
            meta = meta_bytes.decode('ascii')
            path = path_bytes.decode('utf-8')
        except (ValueError, UnicodeDecodeError) as error:
            raise ValueError(f'{oid[:12]}: invalid tree entry encoding') from error
        mode, kind, digest = meta.split()
        # validate tree entry mode and path on every revision before any blob dedup
        if kind != 'blob' or mode not in {'100644', '100755'}:
            raise ValueError(f'{oid[:12]}: unexpected tree entry ({mode} {kind}): {path}')
        check_path(path)
        if path in entries:
            raise ValueError(f'{oid[:12]}: duplicate tree path: {path}')
        entries[path] = digest
    return entries


def check_revision_tree(
    repo: Path,
    oid: str,
    batch: BatchReader,
    allowlist_cache: dict[str, frozenset[str]],
    scanned_blobs: set[tuple[str, str]],
) -> None:
    entries = list_tree(repo, oid)
    missing_req = sorted(REQUIRED_FILES - entries.keys())
    if missing_req:
        raise ValueError(f"{oid[:12]}: missing required files: {', '.join(missing_req)}")
    allow_digest = entries[ALLOWLIST_PATH]
    if allow_digest not in allowlist_cache:
        allow_text = decode_text(ALLOWLIST_PATH, batch.read_blob(allow_digest))
        check_text(f'{oid[:12]}:{ALLOWLIST_PATH}', allow_text)
        allowlist_cache[allow_digest] = parse_allowlist(allow_text)
        scanned_blobs.add((allow_digest, ALLOWLIST_PATH))
    expected = allowlist_cache[allow_digest]
    actual = frozenset(entries.keys())
    if actual != expected:
        extra = sorted(actual - expected)[:5]
        missing = sorted(expected - actual)[:5]
        raise ValueError(f'{oid[:12]}: tree differs from allowlist (extra={extra}, missing={missing})')
    for path, digest in entries.items():
        key = (digest, path)
        if key in scanned_blobs:
            continue
        text = decode_text(f'{oid[:12]}:{path}', batch.read_blob(digest))
        check_text(f'{oid[:12]}:{path}', text)
        if path == LOCK_PATH:
            check_lock_json(text)
        elif path in REQUIRED_ATTRIBUTION:
            if not all(word in text for word in REQUIRED_ATTRIBUTION[path]):
                raise ValueError(f'{oid[:12]}: missing attribution or license text in {path}')
        scanned_blobs.add(key)


def scan_commits(repo: Path, commits: list[CommitMeta], strict_initial: bool) -> int:
    allowlist_cache: dict[str, frozenset[str]] = {}
    scanned_blobs: set[tuple[str, str]] = set()
    with BatchReader(repo) as batch:
        for meta in commits:
            check_commit(meta, strict_initial)
            check_revision_tree(repo, meta.oid, batch, allowlist_cache, scanned_blobs)
    return len(scanned_blobs)


def scan_revisions(repo: Path, revisions: list[str], strict_initial: bool) -> int:
    commits = load_commits(repo, revisions)
    if len(commits) != len(revisions):
        raise ValueError('Failed to load all target revisions')
    return scan_commits(repo, commits, strict_initial)


def check_initial_repo_state(repo: Path) -> str:
    require_full_clone(repo)
    if run_git(repo, 'remote').strip() or not (repo / '.git').is_dir():
        raise ValueError('Initial check requires a standalone repository without remotes')
    status = run_git(repo, 'status', '--porcelain=v1', '--untracked-files=all')
    if status:
        raise ValueError('Initial check requires a clean working tree and index')
    head_ref = run_git(repo, 'symbolic-ref', '-q', 'HEAD').decode('utf-8').strip()
    if head_ref != 'refs/heads/main':
        raise ValueError(f'Initial check requires HEAD on refs/heads/main (got {head_ref})')
    refs = run_git(repo, 'for-each-ref', '--format=%(refname)').decode('utf-8').splitlines()
    if refs != ['refs/heads/main']:
        raise ValueError(f'Initial check allows only refs/heads/main (found {refs})')
    alt_path = Path(run_git(repo, 'rev-parse', '--git-path', 'objects/info/alternates').decode('utf-8').strip())
    if not alt_path.is_absolute():
        alt_path = repo / alt_path
    if alt_path.is_file() and alt_path.read_text(encoding='utf-8').strip():
        raise ValueError('Initial check rejects git object alternates')
    revs = run_git(repo, 'rev-list', '--all').decode('utf-8').splitlines()
    roots = run_git(repo, 'rev-list', '--max-parents=0', '--all').decode('utf-8').splitlines()
    if len(revs) != 1 or roots != revs:
        raise ValueError(f'Initial check requires exactly one root commit on main (found {len(revs)})')
    all_objects = {
        line.split()[0]
        for line in run_git(repo, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)')
        .decode('ascii').splitlines()
        if line
    }
    reachable = {
        line.split()[0]
        for line in run_git(repo, 'rev-list', '--objects', '--all').decode('utf-8').splitlines()
        if line
    }
    if all_objects - reachable:
        raise ValueError(f'Initial check rejects unreachable git objects ({len(all_objects - reachable)})')
    return revs[0]


def require_single_root(repo: Path, ref: str) -> None:
    roots = run_git(repo, 'rev-list', '--max-parents=0', ref).decode('ascii').splitlines()
    if len(roots) != 1:
        raise ValueError(f'Expected a single root commit for {ref} (found {len(roots)})')


def changed_paths_for_base(repo: Path, merge_base: str, commits: list[CommitMeta]) -> tuple[str, ...]:
    paths: set[str] = set()
    net = run_git(repo, 'diff', '--name-only', '--no-renames', '-z', merge_base, 'HEAD')
    paths.update(item.decode('utf-8') for item in net.split(b'\x00') if item)
    for meta in commits:
        if len(meta.parents) > 1:
            raw = run_git(repo, 'diff-tree', '--no-renames', '--no-commit-id', '--name-only', '-r', '-c', '-z', meta.oid)
        else:
            raw = run_git(repo, 'diff-tree', '--no-renames', '--no-commit-id', '--name-only', '-r', '--root', '-z', meta.oid)
        paths.update(item.decode('utf-8') for item in raw.split(b'\x00') if item)
    return tuple(sorted(path for path in paths if is_sensitive_path(path)))


def verify_initial(repo: Path | None = None) -> ScanResult:
    root = resolve_repo(repo)
    head = check_initial_repo_state(root)
    blobs = scan_revisions(root, [head], strict_initial=True)
    return ScanResult('initial', 1, blobs)


def verify_history(repo: Path | None = None) -> ScanResult:
    root = resolve_repo(repo)
    require_full_clone(root)
    require_single_root(root, 'HEAD')
    revisions = run_git(root, 'rev-list', 'HEAD').decode('ascii').splitlines()
    if not revisions:
        raise ValueError('No commits reachable from HEAD')
    blobs = scan_revisions(root, revisions, strict_initial=False)
    return ScanResult('history', len(revisions), blobs)


def verify_base(base: str, repo: Path | None = None) -> ScanResult:
    root = resolve_repo(repo)
    require_full_clone(root)
    base_oid = run_git(root, 'rev-parse', '--verify', f'{base}^{{commit}}').decode('ascii').strip()
    head_oid = run_git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode('ascii').strip()
    require_single_root(root, 'HEAD')
    merge_base = run_git(root, 'merge-base', base_oid, head_oid).decode('ascii').strip()
    revisions = run_git(root, 'rev-list', f'{base_oid}..{head_oid}').decode('ascii').splitlines()
    commits = load_commits(root, revisions)
    if len(commits) != len(revisions):
        raise ValueError('Failed to load all target revisions')
    blobs = scan_commits(root, commits, strict_initial=False)
    sensitive = changed_paths_for_base(root, merge_base, commits)
    return ScanResult('base', len(revisions), blobs, sensitive)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='Audit public source repository policy.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--initial', action='store_true', help='strict clean single-root initial export check')
    mode.add_argument('--history', action='store_true', help='scan all commits reachable from HEAD (default)')
    mode.add_argument('--base', metavar='SHA', help='scan changes from SHA through HEAD including merges')
    parser.add_argument(
        '--fail-on-sensitive',
        action='store_true',
        help='exit 3 if --base detects sensitive policy, workflow, or lock changes',
    )
    parser.add_argument('--json', action='store_true', help='emit machine-readable JSON summary')
    return parser


def format_result(result: ScanResult, as_json: bool) -> str:
    if as_json:
        return json.dumps({
            'mode': result.mode,
            'revisions': result.revisions,
            'blobs': result.blobs,
            'sensitive_changes': list(result.sensitive_changes),
        })
    lines = [f'Scanned {result.revisions} revisions, {result.blobs} unique path and blob pairs ({result.mode})']
    if result.sensitive_changes:
        lines.append('Owner review required for sensitive changes:')
        lines.extend(f'  {path}' for path in result.sensitive_changes)
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.initial:
            result = verify_initial()
        elif args.base:
            result = verify_base(args.base)
        else:
            result = verify_history()
    except ValueError as error:
        print(f'Source check failed: {error}', file=sys.stderr)
        return 1
    print(format_result(result, args.json))
    if args.fail_on_sensitive and result.sensitive_changes:
        return SENSITIVE_EXIT_CODE
    return 0


if __name__ == '__main__':
    sys.exit(main())
