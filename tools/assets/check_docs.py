# tools/assets/check_docs.py
# verify public markdown links, anchors, legal notices and repo references

import argparse
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST_PATH = 'tools/assets/source-allowlist.txt'
PUBLIC_EXTRAS = frozenset({'assets.lock.json', '.gitignore'})
REQUIRED_DOCS = {
    'LICENSE': ('MIT License', 'Permission is hereby granted'),
    'NOTICE.md': ('MIT', 'SEGA', 'third-party'),
    'CREDITS.md': ('SpinnRG', 'Sonic 3 A.I.R.', 'SEGA'),
}
OLD_REPO_RE = re.compile(
    r'(?i)(?:'
    r'(?:(?:raw\.githubusercontent|github)\.com[:/])?\bggfincke/'
    r'(?:msis3(?:[-_][a-z0-9_-]*)?|sonic-adventure-3|sonic-fighters-2)'
    r'|\bggfincke\.github\.io/'
    r'(?:msis3(?:[-_][a-z0-9_-]*)?|sonic-adventure-3|sonic-fighters-2)'
    r')(?![a-z0-9_-])'
)
FENCE_RE = re.compile(r'^[ \t]{0,3}(`{3,}|~{3,})')
HEADING_RE = re.compile(r'^[ \t]{0,3}#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$')
HTML_ID_RE = re.compile(r'<[a-zA-Z][^>]*?\b(?:id|name)\s*=\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s>"\'/]+))')
HTML_LINK_RE = re.compile(r'<(?:a|img)\b[^>]*?\b(?:href|src)\s*=\s*(?:"([^"]+)"|\'([^\']+)\')', re.I)
REF_DEF_RE = re.compile(r'^[ \t]{0,3}\[[^\]]+\]:[ \t]*(?:<([^>\n]+)>|(\S+))')
SCHEME_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*:')


@dataclass(frozen=True)
class DocIndex:
    files: set[str]
    dirs: set[str]
    anchors: dict[str, set[str]]


def git_tracked(root: Path) -> set[str]:
    output = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z'])
    return {entry for entry in output.decode('utf-8').split('\0') if entry}


def public_inventory(root: Path, tracked: set[str]) -> set[str]:
    allowlist_file = root / ALLOWLIST_PATH
    if not allowlist_file.is_file():
        return tracked
    allowlist = {line.strip() for line in allowlist_file.read_text(encoding='utf-8').splitlines() if line.strip()}
    return tracked & (allowlist | PUBLIC_EXTRAS)


def public_dirs(files: set[str]) -> set[str]:
    dirs: set[str] = set()
    for path in files:
        parent = PurePosixPath(path).parent
        while str(parent) not in ('', '.'):
            dirs.add(parent.as_posix())
            parent = parent.parent
    return dirs


def strip_code_blocks(text: str) -> list[str]:
    lines: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            char, count = marker[0], len(marker)
            if fence is None:
                fence = (char, count)
                lines.append('')
                continue
            stripped = line.strip()
            if fence[0] == char and count >= fence[1] and stripped == char * len(stripped):
                fence = None
                lines.append('')
                continue
        lines.append('' if fence is not None else line)
    return lines


def strip_inline_code(line: str) -> str:
    out: list[str] = []
    pos = 0
    length = len(line)
    while pos < length:
        if line[pos] != '`':
            out.append(line[pos])
            pos += 1
            continue
        end_ticks = pos
        while end_ticks < length and line[end_ticks] == '`':
            end_ticks += 1
        ticks = line[pos:end_ticks]
        close = _find_closing_ticks(line, end_ticks, ticks)
        if close is None:
            out.append(ticks)
            pos = end_ticks
        else:
            out.append(' ' * (close + len(ticks) - pos))
            pos = close + len(ticks)
    return ''.join(out)


def _find_closing_ticks(line: str, start: int, ticks: str) -> int | None:
    size = len(ticks)
    pos = start
    while True:
        found = line.find(ticks, pos)
        if found < 0:
            return None
        before_ok = found == 0 or line[found - 1] != '`'
        after_ok = found + size == len(line) or line[found + size] != '`'
        if before_ok and after_ok:
            return found
        pos = found + 1


def heading_slug(heading: str) -> str:
    text = re.sub(r'!\[([^\]]*)\]\([^)]*\)', r'\1', heading)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = text.replace('`', '')
    text = re.sub(r'<[^>]+>', '', text)
    text = text.strip().lower()
    kept = [ch for ch in text if ch.isalnum() or ch in (' ', '-', '_')]
    return ''.join(kept).replace(' ', '-')


def collect_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    heading_seen: set[str] = set()
    for line in strip_code_blocks(text):
        heading = HEADING_RE.match(line)
        if heading:
            base = heading_slug(heading.group(1))
            if base:
                candidate = base
                suffix = 1
                while candidate in heading_seen:
                    candidate = f'{base}-{suffix}'
                    suffix += 1
                heading_seen.add(candidate)
                anchors.add(candidate)
        cleaned = strip_inline_code(line)
        for html_match in HTML_ID_RE.finditer(cleaned):
            value = html_match.group(1) or html_match.group(2) or html_match.group(3)
            if value:
                anchors.add(value.strip())
    return anchors


def _parse_destination(line: str, start: int) -> tuple[str, int] | None:
    pos = start
    length = len(line)
    while pos < length and line[pos] in ' \t':
        pos += 1
    if pos >= length:
        return None
    if line[pos] == '<':
        close = line.find('>', pos + 1)
        if close < 0:
            return None
        end = line.find(')', close + 1)
        return (line[pos + 1:close].strip(), end + 1) if end >= 0 else None
    depth = 0
    dest_start = pos
    while pos < length:
        ch = line[pos]
        if ch == '\\' and pos + 1 < length:
            pos += 2
            continue
        if ch == '(':
            depth += 1
        elif ch == ')':
            if depth == 0:
                return line[dest_start:pos].strip(), pos + 1
            depth -= 1
        elif ch in ' \t' and depth == 0:
            end = line.find(')', pos)
            return (line[dest_start:pos].strip(), end + 1) if end >= 0 else None
        pos += 1
    return None


def extract_inline_links(line: str) -> list[str]:
    targets: list[str] = []
    pos = 0
    length = len(line)
    while pos < length:
        if line[pos] == '\\' and pos + 1 < length:
            pos += 2
            continue
        if line[pos] != '[':
            pos += 1
            continue
        close = _find_closing_bracket(line, pos + 1)
        if close is None:
            pos += 1
            continue
        if close + 1 < length and line[close + 1] == '(':
            parsed = _parse_destination(line, close + 2)
            if parsed is not None:
                targets.append(parsed[0])
                pos = parsed[1]
                continue
        pos = close + 1
    return targets


def _find_closing_bracket(line: str, start: int) -> int | None:
    depth = 1
    pos = start
    length = len(line)
    while pos < length:
        ch = line[pos]
        if ch == '\\' and pos + 1 < length:
            pos += 2
            continue
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
            if depth == 0:
                return pos
        pos += 1
    return None


def extract_links(text: str) -> list[tuple[int, str]]:
    links: list[tuple[int, str]] = []
    for lineno, line in enumerate(strip_code_blocks(text), 1):
        ref = REF_DEF_RE.match(line)
        if ref:
            links.append((lineno, (ref.group(1) or ref.group(2)).strip()))
            continue
        cleaned = strip_inline_code(line)
        for target in extract_inline_links(cleaned):
            links.append((lineno, target))
        for html_match in HTML_LINK_RE.finditer(cleaned):
            links.append((lineno, (html_match.group(1) or html_match.group(2)).strip()))
    return links


def resolve_relative(source: str, path_part: str) -> str | None:
    raw = unquote(path_part)
    if raw.startswith('/') or '\\' in raw:
        return None
    parent = PurePosixPath(source).parent
    parts = [] if str(parent) in ('', '.') else list(parent.parts)
    for segment in raw.split('/'):
        if segment in ('', '.'):
            continue
        if segment == '..':
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(segment)
    return '/'.join(parts)


def check_old_repo_links(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for match in OLD_REPO_RE.finditer(line):
            errors.append(f'{rel}:{lineno}: old repo link {match.group(0)!r} (use ggfincke/MSIS3K)')
    return errors


def _check_directory_target(rel: str, lineno: int, target: str, dest: str, has_frag: bool, index: DocIndex) -> str | None:
    if dest not in index.dirs and not (dest == '' and bool(index.files)):
        return f'{rel}:{lineno}: missing public directory {target!r}'
    if has_frag:
        return f'{rel}:{lineno}: anchor on directory link {target!r}'
    return None


def _check_relative_target(rel: str, lineno: int, target: str, index: DocIndex) -> tuple[str | None, str | None]:
    path_and_query, has_frag, frag = target.partition('#')
    path_part = path_and_query.split('?', 1)[0]
    anchor = unquote(frag)
    if not path_part:
        if not anchor or anchor not in index.anchors.get(rel, set()):
            return f'{rel}:{lineno}: missing anchor #{frag} in {rel}', None
        return None, None
    dest = resolve_relative(rel, path_part)
    if dest is None:
        return f'{rel}:{lineno}: invalid relative path {target!r}', None
    if path_part.endswith('/'):
        err = _check_directory_target(rel, lineno, target, dest, has_frag, index)
        return err, (None if err else dest)
    if dest in index.files:
        if has_frag and dest.endswith('.md') and (not anchor or anchor not in index.anchors.get(dest, set())):
            return f'{rel}:{lineno}: missing anchor #{frag} in {dest}', dest
        return None, dest
    if dest in index.dirs or (dest == '' and bool(index.files)):
        if has_frag:
            return f'{rel}:{lineno}: anchor on directory link {target!r}', None
        return None, dest
    return f'{rel}:{lineno}: missing public target {target!r} (resolved {dest!r})', None


def check_file_links(rel: str, links: list[tuple[int, str]], index: DocIndex) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    resolved_targets: set[str] = set()
    for lineno, target in links:
        if not target:
            errors.append(f'{rel}:{lineno}: empty link target')
            continue
        if SCHEME_RE.match(target):
            if target.lower().startswith('file:'):
                errors.append(f'{rel}:{lineno}: local file URI {target!r}')
            continue
        err, dest = _check_relative_target(rel, lineno, target, index)
        if err:
            errors.append(err)
        if dest is not None:
            resolved_targets.add(dest)
    return errors, resolved_targets


def check_required_docs(root: Path, files: set[str], readme_targets: set[str]) -> list[str]:
    errors: list[str] = []
    for name in ('README.md', *REQUIRED_DOCS):
        if name not in files or not (root / name).is_file():
            errors.append(f'Missing required public file: {name}')
    for name, terms in REQUIRED_DOCS.items():
        path = root / name
        if name in files and path.is_file():
            content = path.read_text(encoding='utf-8')
            for term in terms:
                if term not in content:
                    errors.append(f'{name}: missing required text {term!r}')
    if 'README.md' in files and (root / 'README.md').is_file():
        for name in REQUIRED_DOCS:
            if name not in readme_targets:
                errors.append(f'README.md: missing link to required file {name}')
    return errors


def check_docs(root: Path = ROOT) -> tuple[int, list[str]]:
    tracked = git_tracked(root)
    files = public_inventory(root, tracked)
    if not files:
        return 0, ['No Git-tracked public files found']
    md_files = sorted(path for path in files if path.endswith('.md'))
    texts: dict[str, str] = {}
    anchors: dict[str, set[str]] = {}
    errors: list[str] = []
    for rel in md_files:
        path = root / rel
        if not path.is_file():
            errors.append(f'Tracked public Markdown file missing on disk: {rel}')
            continue
        text = path.read_text(encoding='utf-8')
        texts[rel] = text
        anchors[rel] = collect_anchors(text)
    index = DocIndex(files=files, dirs=public_dirs(files), anchors=anchors)
    readme_targets: set[str] = set()
    for rel, text in texts.items():
        errors.extend(check_old_repo_links(rel, text))
        link_errors, targets = check_file_links(rel, extract_links(text), index)
        errors.extend(link_errors)
        if rel == 'README.md':
            readme_targets = targets
    errors.extend(check_required_docs(root, files, readme_targets))
    return len(md_files), errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Verify Git-tracked public Markdown links, anchors and notices.')
    parser.add_argument('--root', type=Path, default=ROOT, help='Repository root to inspect')
    args = parser.parse_args(argv)
    count, errors = check_docs(args.root.resolve())
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f'Checked {count} public Markdown files')
    return 0


if __name__ == '__main__':
    sys.exit(main())
