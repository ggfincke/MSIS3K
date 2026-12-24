# tools/dev/worktree.py
# make a git worktree on a new branch with its own copy of this checkout's private inputs

# usage: uv run --no-project --offline --python 3.14 python -B tools/dev/worktree.py PATH BRANCH [--base REV]

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
AGENT_PREFIXES = ('codex/', 'claude/', 't3/')


def git(*args):
    done = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(done.stderr.strip() or f'git {args[0]} failed')
    return done.stdout.strip()


def copy_inputs(target, manifest):
    # the new worktree's own lists decide, since its base may name other files than this checkout does
    lists = [*sorted((target / 'tools/assets/paths').glob('*.txt')), target / 'tools/assets/dependencies.txt']
    # the receipts tell an edit, a deletion & a file of another release apart: README.md#local-asset-edits
    receipts = [path.relative_to(ROOT).as_posix() for path in (ROOT / 'cache/assets').glob('*.installed.json')]
    earlier = [name.replace('.installed.json', '.json') for name in receipts]
    present, absent = sorted({manifest, *receipts, *(name for name in earlier if (ROOT / name).is_file())}), []
    records = len(present)
    for index in lists:
        names = index.read_text(encoding='utf-8').splitlines()
        found = [name for name in names if (ROOT / name).is_file()]
        present += found
        if len(found) < len(names):
            absent.append(f'{len(names) - len(found)} of {len(names)} in {index.name}')
    (target / 'cache/assets').mkdir(parents=True, mode=0o700)
    # made first, because cp processes running at once would race to make the same folder
    for folder in {os.path.dirname(name) for name in present}:
        (target / folder).mkdir(parents=True, exist_ok=True)
    # * copies, never links: an edit here must not reach the other checkout. more than 4 at once gained nothing
    subprocess.run(['xargs', '-0', '-P', '4', '-n', '1000', 'cp', '--reflink=auto', '--parents', '-t', str(target), '--'],
                   input='\0'.join(present).encode(), cwd=ROOT, check=True)
    return len(present) - records, absent


def verify(target, zone):
    # it exits 2 while any file is missing or changed, so the report decides and not the exit code
    tool = str(target / 'tools/assets/library.py')
    done = subprocess.run([sys.executable, '-B', tool, 'verify', '--json', '--zone', zone], capture_output=True, text=True)
    report = json.loads(done.stdout or '{}')
    if 'issues' not in report:
        raise SystemExit('Copied, but not verified: ' + (report.get('error') or done.stderr.strip()))
    return report['issues']


def write_receipt(target):
    issues = verify(target, 'compact')
    # one missing or changed file keeps its whole selection off the receipt, so try again with the intact zones alone.
    # a changed shared, character or audio file is in every selection, so builds there check their files each time
    if any(issues.values()):
        intact = [key.removeprefix('zones/') for key in issues if key.startswith('zones/') and not issues[key]]
        if intact:
            verify(target, ','.join(intact))
    return issues | verify(target, 'regeneration')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('path', help='the new worktree, which must not exist yet')
    parser.add_argument('branch', help='the new branch, named for its content')
    parser.add_argument('--base', default='HEAD', help='the revision it starts from')
    args = parser.parse_args()
    target = Path(os.path.abspath(args.path))
    if args.branch.lower().startswith(AGENT_PREFIXES):
        raise SystemExit('Name the branch for its content, not for the tool: ' + args.branch)
    if os.path.lexists(target):
        raise SystemExit(f'Already exists: {target}')
    commit = git('rev-parse', '--verify', '--end-of-options', args.base + '^{commit}')
    lock = json.loads(git('show', commit + ':assets.lock.json'))
    manifest = f"cache/assets/{lock['manifest']}.json"
    if lock['manifest'] != json.loads((ROOT / 'assets.lock.json').read_text(encoding='utf-8'))['manifest']:
        raise SystemExit(f"{args.base} pins asset release {lock['version']}, not the one here, so its files can't be copied")
    if not (ROOT / manifest).is_file():
        raise SystemExit(f"Asset release {lock['version']}, which {args.base} pins, isn't restored in this checkout")

    # git itself refuses a branch that exists, before it makes anything
    git('worktree', 'add', '-b', args.branch, str(target), commit)
    try:
        copied, absent = copy_inputs(target, manifest)
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f'The copy into {target} stopped partway, so remove that worktree: {error}') from error
    issues = write_receipt(target)
    changed = [name for errors in issues.values() for name, why in errors.items() if why != 'missing']

    print(f'{target} on {args.branch} at {commit[:9]}')
    print(f"Copied {copied} private files. {len(changed)} differ from release {lock['version']}")
    for name in changed[:10]:
        print(' ', name)
    if absent:
        print('Not in this checkout, so not copied:', *absent, sep='\n  ')


if __name__ == '__main__':
    main()
