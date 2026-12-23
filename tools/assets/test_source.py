# tools/assets/test_source.py
# synthetic regression tests for standalone public source scanner

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    from tools.assets import check_source
except ImportError:
    import check_source

SCRIPT_PATH = Path(__file__).resolve().with_name('check_source.py')
TEST_PATH = Path(__file__).resolve()
OWNER_EMAIL = check_source.OWNER_EMAIL
WEB_EMAIL = check_source.GITHUB_WEB_EMAIL
NOREPLY_HOST = check_source.NOREPLY_HOST


def git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    proc = subprocess.run(
        ['git', '-C', str(repo), *args],
        env=merged,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return proc.stdout.decode('utf-8')


def base_files() -> dict[str, str]:
    return {
        '.gitignore': '# ignore private inputs\n/assets/\n',
        'CREDITS.md': 'Credits: SpinnRG, Sonic 3 A.I.R., SEGA.\n',
        'LICENSE': 'MIT License\nPermission is hereby granted.\n',
        'NOTICE.md': 'MIT license excludes SEGA and third-party art.\n',
        'README.md': '# MSIS3\n',
        'assets.lock.json': json.dumps({'version': 'v1', 'trial': False}) + '\n',
        'engine/core.py': '# engine/core.py\n# sample module\nVALUE = 1\n',
        'tools/assets/paths/mixed.txt': 'engine/game.py\nassets/engine/sample.png\n',
    }


def write_tree(repo: Path, files: dict[str, str], allowlist: list[str] | None = None) -> None:
    names = sorted(set(files) | {check_source.ALLOWLIST_PATH}) if allowlist is None else allowlist
    payload = dict(files)
    payload[check_source.ALLOWLIST_PATH] = '\n'.join(names) + '\n'
    for rel, content in payload.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')


def commit_all(
    repo: Path,
    message: str,
    author: tuple[str, str] = ('Garrett Fincke', OWNER_EMAIL),
    committer: tuple[str, str] | None = None,
) -> str:
    committer = committer or author
    env = {
        'GIT_AUTHOR_NAME': author[0],
        'GIT_AUTHOR_EMAIL': author[1],
        'GIT_COMMITTER_NAME': committer[0],
        'GIT_COMMITTER_EMAIL': committer[1],
    }
    git(repo, 'add', '-A')
    git(repo, 'commit', '-m', message, env=env)
    return git(repo, 'rev-parse', 'HEAD').strip()


def make_repo(root: Path, extra: dict[str, str] | None = None) -> Path:
    repo = root / 'repo'
    repo.mkdir(parents=True)
    git(repo, 'init', '-b', 'main')
    files = base_files()
    if extra:
        files.update(extra)
    write_tree(repo, files)
    commit_all(repo, 'Initial public export')
    return repo


class SourceScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_self_and_tests_pass_content_checks(self) -> None:
        for path in (SCRIPT_PATH, TEST_PATH):
            rel = 'tools/assets/' + path.name
            check_source.check_path(rel)
            check_source.check_text(rel, path.read_text(encoding='utf-8'))

    def test_initial_accepts_clean_single_root_main(self) -> None:
        repo = make_repo(self.base)
        result = check_source.verify_initial(repo)
        self.assertEqual(result.mode, 'initial')
        self.assertEqual(result.revisions, 1)
        self.assertEqual(result.blobs, len(base_files()) + 1)

    def test_initial_rejects_dirty_refs_identity_trial_and_unreachable(self) -> None:
        cases = (
            'dirty',
            'extra_ref',
            'non_main_branch',
            'second_commit',
            'unreachable_amend',
            'wrong_email',
            'web_committer',
            'trial_lock',
            'nested_trial_lock',
        )
        for case in cases:
            with self.subTest(case=case):
                case_dir = self.base / case
                case_dir.mkdir()
                repo = make_repo(case_dir)
                if case == 'dirty':
                    (repo / 'untracked.txt').write_text('x\n', encoding='utf-8')
                elif case == 'extra_ref':
                    git(repo, 'tag', 'v0')
                elif case == 'non_main_branch':
                    git(repo, 'checkout', '-b', 'other')
                    git(repo, 'branch', '-D', 'main')
                elif case == 'second_commit':
                    (repo / 'README.md').write_text('# updated\n', encoding='utf-8')
                    commit_all(repo, 'Second commit')
                elif case == 'unreachable_amend':
                    (repo / 'README.md').write_text('# amended\n', encoding='utf-8')
                    git(repo, 'add', 'README.md')
                    env = {
                        'GIT_AUTHOR_NAME': 'Garrett Fincke',
                        'GIT_AUTHOR_EMAIL': OWNER_EMAIL,
                        'GIT_COMMITTER_NAME': 'Garrett Fincke',
                        'GIT_COMMITTER_EMAIL': OWNER_EMAIL,
                    }
                    git(repo, 'commit', '--amend', '-m', 'Amended root', env=env)
                elif case == 'wrong_email':
                    alt = case_dir / 'alt'
                    alt.mkdir()
                    repo = alt / 'repo'
                    repo.mkdir()
                    git(repo, 'init', '-b', 'main')
                    write_tree(repo, base_files())
                    commit_all(repo, 'Init', author=('Local', '@'.join(('local', 'localhost'))))
                elif case == 'web_committer':
                    alt = case_dir / 'web'
                    alt.mkdir()
                    repo = alt / 'repo'
                    repo.mkdir()
                    git(repo, 'init', '-b', 'main')
                    write_tree(repo, base_files())
                    commit_all(repo, 'Init', committer=('GitHub', WEB_EMAIL))
                elif case == 'trial_lock':
                    alt = case_dir / 'trial'
                    alt.mkdir()
                    repo = make_repo(alt, {'assets.lock.json': json.dumps({'trial': True}) + '\n'})
                elif case == 'nested_trial_lock':
                    alt = case_dir / 'nested'
                    alt.mkdir()
                    repo = make_repo(alt, {'assets.lock.json': json.dumps({'meta': {'trial': True}}) + '\n'})
                with self.assertRaises(ValueError):
                    check_source.verify_initial(repo)

    def test_initial_rejects_shallow_clone(self) -> None:
        origin = make_repo(self.base / 'origin')
        (origin / 'README.md').write_text('# second\n', encoding='utf-8')
        commit_all(origin, 'Second commit')
        shallow = self.base / 'shallow'
        git(self.base, 'clone', '--depth', '1', origin.as_uri(), str(shallow))
        with self.assertRaisesRegex(ValueError, 'full clone'):
            check_source.verify_history(shallow)

    def test_history_supports_renames_and_deletes_with_versioned_allowlist(self) -> None:
        repo = make_repo(self.base)
        files = base_files()
        del files['engine/core.py']
        files['engine/renamed.py'] = '# engine/renamed.py\n# moved\nVALUE = 2\n'
        (repo / 'engine/core.py').unlink()
        write_tree(repo, files)
        commit_all(repo, 'Rename core module')
        del files['engine/renamed.py']
        (repo / 'engine/renamed.py').unlink()
        write_tree(repo, files)
        commit_all(repo, 'Delete renamed module')
        result = check_source.verify_history(repo)
        self.assertEqual(result.revisions, 3)

    def test_tree_mode_checked_before_blob_dedup(self) -> None:
        repo = make_repo(self.base)
        files = base_files()
        files['engine/link.txt'] = 'README.md'
        write_tree(repo, files)
        commit_all(repo, 'Add plain file matching symlink target bytes')
        # replace regular file with a symlink sharing the exact same blob digest
        link = repo / 'engine/link.txt'
        link.unlink()
        link.symlink_to('README.md')
        commit_all(repo, 'Swap regular file to symlink with same blob')
        with self.assertRaisesRegex(ValueError, 'unexpected tree entry'):
            check_source.verify_history(repo)

    def test_rejects_gitlink_and_unrelated_history_merge(self) -> None:
        repo = make_repo(self.base / 'gitlink')
        head = git(repo, 'rev-parse', 'HEAD').strip()
        git(repo, 'update-index', '--add', '--cacheinfo', f'160000,{head},submod')
        env = {
            'GIT_AUTHOR_NAME': 'Garrett Fincke',
            'GIT_AUTHOR_EMAIL': OWNER_EMAIL,
            'GIT_COMMITTER_NAME': 'Garrett Fincke',
            'GIT_COMMITTER_EMAIL': OWNER_EMAIL,
        }
        git(repo, 'commit', '-m', 'Add submodule gitlink', env=env)
        with self.assertRaisesRegex(ValueError, 'unexpected tree entry'):
            check_source.verify_history(repo)

        repo2 = make_repo(self.base / 'two_roots')
        base_sha = git(repo2, 'rev-parse', 'HEAD').strip()
        git(repo2, 'checkout', '--orphan', 'orphan-side')
        git(repo2, 'rm', '-rf', '.')
        write_tree(repo2, base_files())
        commit_all(repo2, 'Orphan root')
        git(repo2, 'checkout', 'main')
        git(repo2, 'merge', '--allow-unrelated-histories', '--no-ff', 'orphan-side', '-m', 'Merge orphan', env=env)
        with self.assertRaisesRegex(ValueError, 'single root'):
            check_source.verify_base(base_sha, repo2)

    def test_hard_deny_blocks_private_and_media_even_when_allowlisted(self) -> None:
        blocked = (
            'tools/assets/package.py',
            'assets/engine/tile.txt',
            'reference/s3k/readme.txt',
            'web/art/logo.txt',
            'scratch_edition/media/note.txt',
            'scratch_edition/records/rec.json',
            'zones/hydrocity/assets/map.txt',
            'zones/hydrocity/PROVENANCE.json',
            'dev-docs/plan.md',
            'engine/sprite.png',
            'engine/sound.wav',
            'engine/vector.svg',
            'engine/bundle.tar.zst',
            'engine/archive.sb3',
            'engine/secret.pem',
        )
        for path in blocked:
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    check_source.check_path(path)
        repo = make_repo(self.base)
        files = base_files()
        files['tools/assets/package.py'] = '# private packager\n'
        write_tree(repo, files)
        commit_all(repo, 'Attempt to allowlist package.py')
        with self.assertRaisesRegex(ValueError, 'hard-denied'):
            check_source.verify_history(repo)

    def test_content_checks_catch_secrets_paths_media_and_opaque_literals(self) -> None:
        bad_payloads = {
            'unix_path': '/' + 'home' + '/alice/project/file.py',
            'mac_path': '/' + 'Users' + '/alice/Desktop/notes.txt',
            'win_path': 'C:' + '\\' + 'Users' + '\\' + 'alice' + '\\' + 'secret.txt',
            'private_key': '-' * 5 + 'BEGIN RSA PRIVATE KEY' + '-' * 5,
            'gh_token': 'gh' + 'p_' + 'A1b2C3d4E5f6G7h8I9j0',
            'aws_key': 'AK' + 'IA' + 'IOSFODNN7EXAMPLE',
            'cred_url': 'https://' + 'alice:hunter2' + '@' + 'example.org/repo',
            'email': 'person' + '@' + 'example.com',
            'data_uri': 'data:' + 'image/png;base64,iVBORw0KGgo=',
            'opaque_b64': 'A' * 400,
            'opaque_hex': '0f' * 128,
            'opaque_bytes': ('\\' + 'x41') * 128,
            'wrapped_b64': '\n'.join('QUFB' * 16 for _ in range(7)),
        }
        for label, payload in bad_payloads.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    check_source.check_text(label, payload)
        with self.assertRaisesRegex(ValueError, 'binary'):
            check_source.decode_text('blob.txt', b'abc\x00def')

    def test_identities_web_commit_and_tool_coauthor_trailers(self) -> None:
        repo = make_repo(self.base)
        (repo / 'README.md').write_text('# web edit\n', encoding='utf-8')
        trailers = '\n'.join([
            'Update docs via web',
            '',
            'Co-authored-by: Codex <' + '@'.join(('codex', 'openai.com')) + '>',
            'Co-Authored-By: Claude Opus 4.6 <' + '@'.join(('noreply', 'anthropic.com')) + '>',
            'Co-authored-by: Gemini 2.5 Pro <' + '@'.join(('noreply', 'google.com')) + '>',
            'Co-authored-by: Cursor <' + '@'.join(('cursoragent', 'cursor.com')) + '>',
            'Co-authored-by: Helper <' + '@'.join(('42+helper', NOREPLY_HOST)) + '>',
        ])
        commit_all(repo, trailers, author=('Garrett Fincke', OWNER_EMAIL), committer=('GitHub', WEB_EMAIL))
        self.assertEqual(check_source.verify_history(repo).revisions, 2)

        bad_cases = (
            ('spoof_web', ('Garrett Fincke', OWNER_EMAIL), ('NotGitHub', WEB_EMAIL), 'Bad web name'),
            ('bad_author', ('Dev', '@'.join(('dev', 'example.com'))), ('GitHub', WEB_EMAIL), 'Bad author'),
            ('spoof_tool', ('Garrett Fincke', OWNER_EMAIL), ('Garrett Fincke', OWNER_EMAIL),
             'Msg\n\nCo-authored-by: Alice <' + '@'.join(('codex', 'openai.com')) + '>'),
            ('personal_trailer', ('Garrett Fincke', OWNER_EMAIL), ('Garrett Fincke', OWNER_EMAIL),
             'Msg\n\nCo-authored-by: Bob <' + '@'.join(('bob', 'example.com')) + '>'),
        )
        for label, author, committer, msg in bad_cases:
            with self.subTest(label=label):
                case_dir = self.base / ('id_' + label)
                case_dir.mkdir()
                case_repo = make_repo(case_dir)
                (case_repo / 'README.md').write_text('# ' + label + '\n', encoding='utf-8')
                commit_all(case_repo, msg, author=author, committer=committer)
                with self.assertRaises(ValueError):
                    check_source.verify_history(case_repo)

    def test_base_standalone_scans_merge_and_detects_sensitive_changes(self) -> None:
        repo = make_repo(self.base / 'base_ok')
        base_sha = git(repo, 'rev-parse', 'HEAD').strip()

        # copy script outside the repo to verify standalone CI execution with cwd=repo
        external = self.base / 'ci_bin'
        external.mkdir()
        standalone = external / 'check_source.py'
        shutil.copyfile(SCRIPT_PATH, standalone)

        # non-sensitive PR commit merged into main via GitHub web merge commit
        git(repo, 'checkout', '-b', 'pr-clean')
        (repo / 'engine/core.py').write_text('# engine/core.py\n# updated\nVALUE = 2\n', encoding='utf-8')
        commit_all(repo, 'Clean engine edit')
        git(repo, 'checkout', 'main')
        env = {
            'GIT_AUTHOR_NAME': 'Garrett Fincke',
            'GIT_AUTHOR_EMAIL': OWNER_EMAIL,
            'GIT_COMMITTER_NAME': 'GitHub',
            'GIT_COMMITTER_EMAIL': WEB_EMAIL,
        }
        git(repo, 'merge', '--no-ff', 'pr-clean', '-m', 'Merge PR #1', env=env)
        proc = subprocess.run(
            [sys.executable, '-B', str(standalone), '--base', base_sha, '--fail-on-sensitive', '--json'],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary['revisions'], 2)
        self.assertEqual(summary['sensitive_changes'], [])

        # sensitive workflow + lock + paths change triggers owner review and exit 3 w/ flag
        files = base_files()
        files['engine/core.py'] = '# engine/core.py\n# updated\nVALUE = 2\n'
        files['.github/workflows/public.yml'] = 'name: Public\n'
        files['assets.lock.json'] = json.dumps({'version': 'v2'}) + '\n'
        files['tools/assets/paths/mixed.txt'] = 'engine/game.py\n'
        write_tree(repo, files)
        commit_all(repo, 'Update workflow, lock, and path policy')
        proc_advisory = subprocess.run(
            [sys.executable, '-B', str(standalone), '--base', base_sha, '--json'],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(proc_advisory.returncode, 0, proc_advisory.stderr)
        expected_sensitive = [
            '.github/workflows/public.yml',
            'assets.lock.json',
            'tools/assets/paths/mixed.txt',
            'tools/assets/source-allowlist.txt',
        ]
        self.assertEqual(json.loads(proc_advisory.stdout)['sensitive_changes'], expected_sensitive)
        proc_strict = subprocess.run(
            [sys.executable, '-B', str(standalone), '--base', base_sha, '--fail-on-sensitive'],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(proc_strict.returncode, check_source.SENSITIVE_EXIT_CODE)
        self.assertIn('Owner review required', proc_strict.stdout)

    def test_base_catches_reverted_secret_in_merged_pr_commit(self) -> None:
        repo = make_repo(self.base / 'base_leak')
        base_sha = git(repo, 'rev-parse', 'HEAD').strip()
        git(repo, 'checkout', '-b', 'pr-leak')
        (repo / 'engine/core.py').write_text('TOKEN = "' + 'gh' + 'p_' + 'x' * 20 + '"\n', encoding='utf-8')
        commit_all(repo, 'Accidentally commit token')
        (repo / 'engine/core.py').write_text('# engine/core.py\n# cleaned\nVALUE = 3\n', encoding='utf-8')
        commit_all(repo, 'Remove token')
        git(repo, 'checkout', 'main')
        env = {
            'GIT_AUTHOR_NAME': 'Garrett Fincke',
            'GIT_AUTHOR_EMAIL': OWNER_EMAIL,
            'GIT_COMMITTER_NAME': 'GitHub',
            'GIT_COMMITTER_EMAIL': WEB_EMAIL,
        }
        git(repo, 'merge', '--no-ff', 'pr-leak', '-m', 'Merge PR #2', env=env)
        with self.assertRaisesRegex(ValueError, 'secret token'):
            check_source.verify_base(base_sha, repo)


if __name__ == '__main__':
    unittest.main()
