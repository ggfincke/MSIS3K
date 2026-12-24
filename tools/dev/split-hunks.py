# tools/dev/split-hunks.py
# split one unified diff into one patch per concern, so a mixed change lands as grouped commits

# usage: uv run tools/dev/split-hunks.py DIFF RULES.json OUTDIR; every hunk goes to the first rule whose path regex matches
# the file & whose body regex (if any) matches the hunk; a file block w/o hunks (binary, mode-only, pure rename) is one
# unit. exits 1 when a hunk matches no rule, so nothing lands unassigned

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def blocks(diff):
    for raw in re.split(rb'(?m)^(?=diff --git )', diff):
        if not raw.startswith(b'diff --git '):
            continue
        # reverse numstat returns the original path for renames and copies
        # run at the filesystem root so git never filters by the caller's subdirectory
        stat = subprocess.check_output(
            ['git', 'apply', '--numstat', '-z', '-R', '-p1'],
            input=raw, cwd=Path.cwd().anchor,
        )
        _, _, path = stat.removesuffix(b'\0').split(b'\t', 2)
        header, *hunks = re.split(rb'(?m)^(?=@@ )', raw)
        yield os.fsdecode(path), header, hunks


def main():
    diff, rules, outdir = sys.argv[1:4]
    spec = json.loads(open(rules).read())
    os.makedirs(outdir, exist_ok=True)
    patches = {group['name']: [] for group in spec}
    counts = {group['name']: 0 for group in spec}
    unassigned = []
    for path, header, hunks in blocks(Path(diff).read_bytes()):
        units = hunks if hunks else [None]
        chosen = {}
        for hunk in units:
            # match rules against text with the same universal newlines as a text-mode read
            body = (hunk or header).decode('utf-8', errors='surrogateescape').replace('\r\n', '\n').replace('\r', '\n')
            name = next((g['name'] for g in spec for r in g['rules']
                         if re.search(r['path'], path) and ('body' not in r or re.search(r['body'], body, re.M))), None)
            if name is None:
                unassigned.append((path, body.splitlines()[0] if hunk else '<file block>'))
                continue
            chosen.setdefault(name, []).append(hunk)
            counts[name] += 1
        for name, picked in chosen.items():
            patches[name].append(header + b''.join(h for h in picked if h))
    if unassigned:
        print('unassigned hunks:')
        for path, head in unassigned:
            print('  ', path, head)
        sys.exit(1)
    for name, parts in patches.items():
        (Path(outdir) / (name + '.patch')).write_bytes(b''.join(parts))
        print(f'{name}: {counts[name]} hunks, {len(parts)} files')


if __name__ == '__main__':
    main()
