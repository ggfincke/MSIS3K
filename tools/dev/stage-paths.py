# tools/dev/stage-paths.py
# commit a checkout's staged index as a series of commits by group, on top of its HEAD, leaving the working tree alone

# usage: uv run tools/dev/stage-paths.py SPEC.json --repo DIR [--dry]; each group takes its paths' staged blobs (or
# deletions), their blobs from a named "tree" (an earlier snapshot) or a "patch" against HEAD w/ "include" globs, so
# the last commit's tree equals the staged index; HEAD moves to the last commit, renames are a delete & an add

import fnmatch
import json
import os
import subprocess
import sys
import tempfile


def main():
    spec = json.loads(open(sys.argv[1]).read())
    repo = sys.argv[sys.argv.index('--repo') + 1]
    dry = '--dry' in sys.argv

    def git(*args, env=None, inp=None):
        done = subprocess.run(['git', *args], cwd=repo, env=env, input=inp, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    staged = {}
    for line in git('ls-files', '--stage').splitlines():
        meta, path = line.split('\t', 1)
        mode, blob, _ = meta.split()
        staged[path] = (mode, blob)
    changed = set(git('diff', '--cached', '--name-only', '--no-renames').splitlines())
    covered = set()
    for group in spec:
        covered |= set(group.get('paths', []))
        for glob in group.get('include', []):
            covered |= {path for path in changed if fnmatch.fnmatch(path, glob)}
    missing = changed - covered
    extra = covered - changed
    if missing or extra:
        print('uncovered staged paths:', sorted(missing))
        print('spec paths not staged:', sorted(extra))
        sys.exit(1)
    head = git('rev-parse', 'HEAD')
    parent = head
    with tempfile.TemporaryDirectory() as tmp:
        index = os.path.join(tmp, 'index')
        env = {**os.environ, 'GIT_INDEX_FILE': index}
        git('read-tree', parent, env=env)
        for group in spec:
            if 'patch' in group:
                args = ['git', 'apply', '--cached', '--3way']
                args += ['--include=' + g for g in group.get('include', [])]
                subprocess.run([*args, group['patch']], cwd=repo, env=env, check=True, capture_output=True)
            for path in group.get('paths', []):
                if 'tree' in group:
                    entry = git('ls-tree', group['tree'], '--', path)
                    found = (entry.split('\t')[0].split()[0], entry.split('\t')[0].split()[2]) if entry else None
                else:
                    found = staged.get(path)
                if found:
                    mode, blob = found
                    git('update-index', '--add', '--cacheinfo', f'{mode},{blob},{path}', env=env)
                else:
                    git('update-index', '--force-remove', '--', path, env=env)
            tree = git('write-tree', env=env)
            if dry:
                diff = git('diff-tree', '--no-commit-id', '--name-only', '-r', parent, tree) if parent != tree else ''
                touched = diff.splitlines()
                print(f'would commit {len(touched)} paths: {group["message"].splitlines()[0]}')
                parent = tree
                continue
            commit = git('commit-tree', tree, '-p', parent, inp=group['message'])
            parent = commit
            print(commit[:7], group['message'].splitlines()[0])
        final = git('write-tree', env=env)
        if final != git('write-tree'):
            sys.exit('the last commit tree differs from the staged index')
        if not dry:
            git('update-ref', 'HEAD', parent, head)
            print('HEAD ->', parent[:7])


if __name__ == '__main__':
    main()
