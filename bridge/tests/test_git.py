import json, os, pathlib, shutil, subprocess, sys, tempfile, threading, unittest
from unittest import mock
from urllib.request import Request, urlopen
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import LocalCore, BridgeError
from server import create_server

class GitTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.core = LocalCore(self.root / 'data')
        self.core.create_project('testgit')
        self.proj_path = self.core._project('testgit')

        # Initialize real git repo inside testgit
        git = shutil.which('git')
        if not git:
            self.skipTest("git executable not found")
        subprocess.run([git, 'init'], cwd=self.proj_path, capture_output=True, check=True)
        subprocess.run([git, 'config', 'user.email', 'test@tablet.local'], cwd=self.proj_path, capture_output=True, check=True)
        subprocess.run([git, 'config', 'user.name', 'Tablet Test'], cwd=self.proj_path, capture_output=True, check=True)
        # Initial commit
        (self.proj_path / 'README.md').write_text('# Initial\n')
        subprocess.run([git, 'add', '.'], cwd=self.proj_path, capture_output=True, check=True)
        subprocess.run([git, 'commit', '-m', 'Initial commit'], cwd=self.proj_path, capture_output=True, check=True)

    def test_git_status_and_diff(self):
        # Clean initially
        st = self.core.git_status('testgit')
        self.assertTrue(st['is_git'])
        self.assertTrue(st['clean'])
        self.assertEqual(len(st['files']), 0)

        # Modify a file
        (self.proj_path / 'README.md').write_text('# Modified content\n')
        # Add untracked file
        (self.proj_path / 'newfile.txt').write_text('new text\n')

        st2 = self.core.git_status('testgit')
        self.assertFalse(st2['clean'])
        self.assertGreaterEqual(st2['uncommitted_count'], 2)

        # Check diff
        diff_res = self.core.git_diff('testgit')
        self.assertTrue(diff_res['has_changes'])
        self.assertIn('Modified content', diff_res['diff'])

    def test_git_status_tracks_dirty_ahead_and_pushed_states(self):
        def git(*args):
            return subprocess.run(['git', *args], cwd=self.proj_path, capture_output=True, check=True, text=True).stdout.strip()

        self.assertIsNone(self.core.git_status('testgit')['upstream'])
        self.assertIsNone(self.core.git_status('testgit')['ahead'])
        remote = self.root / 'remote.git'
        git('init', '--bare', str(remote))
        git('remote', 'add', 'origin', str(remote))
        git('push', '-u', 'origin', 'HEAD')
        (self.proj_path / 'work.txt').write_text('updated')
        dirty = self.core.git_status('testgit')
        self.assertFalse(dirty['clean'])
        self.assertEqual((dirty['ahead'], dirty['behind']), (0, 0))

        git('add', 'work.txt')
        git('commit', '-m', 'Work')
        ahead = self.core.git_status('testgit')
        self.assertTrue(ahead['clean'])
        self.assertEqual((ahead['ahead'], ahead['behind']), (1, 0))
        self.assertTrue(ahead['can_push_to_upstream'])

        git('push', 'origin', 'HEAD')
        current = self.core.git_status('testgit')
        self.assertTrue(current['clean'])
        self.assertEqual((current['ahead'], current['behind']), (0, 0))
        git('checkout', '--detach', 'HEAD')
        self.assertIsNone(self.core.git_status('testgit')['upstream'])

    def test_git_commit_flow(self):
        # Empty commit message should fail
        with self.assertRaises(BridgeError):
            self.core.git_commit('testgit', '   ')

        # Create changes
        (self.proj_path / 'app.js').write_text('console.log("hello world");\n')
        res = self.core.git_commit('testgit', 'feat: add app.js')
        self.assertTrue(res['success'])
        self.assertTrue(res['committed'])
        self.assertTrue(bool(res['sha']))

        # After commit, working tree should be clean
        st = self.core.git_status('testgit')
        self.assertTrue(st['clean'])

        # Committing with nothing to commit
        res2 = self.core.git_commit('testgit', 'another commit')
        self.assertFalse(res2['committed'])

        # Explicit logged-in GitHub identity overrides local git config
        (self.proj_path / 'identity.txt').write_text('id test\n')
        res3 = self.core.git_commit('testgit', 'chore: identity test', user_name='JiraNot', user_email='jiranot@example.com')
        self.assertTrue(res3['committed'])
        git = shutil.which('git')
        author_res = subprocess.run([git, 'log', '-1', '--format=%an <%ae>'], cwd=self.proj_path, capture_output=True, text=True, check=True)
        self.assertEqual(author_res.stdout.strip(), 'JiraNot <jiranot@example.com>')

    def test_git_http_endpoints(self):
        server, core = create_server(self.root / 'data_srv', port=0)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        th.daemon = True
        th.start()
        def stop_server():
            server.shutdown()
            server.server_close()
        self.addCleanup(stop_server)

        core.create_project('api_proj')
        git = shutil.which('git')
        if not git:
            return
        p = core._project('api_proj')
        subprocess.run([git, 'init'], cwd=p, capture_output=True, check=True)
        subprocess.run([git, 'config', 'user.email', 'test@tablet.local'], cwd=p, capture_output=True, check=True)
        subprocess.run([git, 'config', 'user.name', 'Tablet Test'], cwd=p, capture_output=True, check=True)
        (p / 'file1.txt').write_text('content1\n')

        # Test status via HTTP
        req_status = Request(f'http://127.0.0.1:{port}/v1/projects/api_proj/git/status',
                             headers={'Authorization': f'Bearer {core.token}'})
        with urlopen(req_status) as resp:
            st = json.loads(resp.read().decode())
        self.assertTrue(st['is_git'])
        self.assertFalse(st['clean'])

        # Test diff via HTTP
        (p / 'file1.txt').write_text('changed1\n')
        req_diff = Request(f'http://127.0.0.1:{port}/v1/projects/api_proj/git/diff',
                           headers={'Authorization': f'Bearer {core.token}'})
        with urlopen(req_diff) as resp:
            df = json.loads(resp.read().decode())
        self.assertIn('diff', df)

        # Test commit via HTTP
        body = json.dumps({'message': 'Initial test commit via API'}).encode('utf-8')
        req_commit = Request(f'http://127.0.0.1:{port}/v1/projects/api_proj/git/commit',
                             data=body,
                             headers={'Authorization': f'Bearer {core.token}', 'Content-Type': 'application/json'},
                             method='POST')
        with urlopen(req_commit) as resp:
            c_res = json.loads(resp.read().decode())
        self.assertTrue(c_res['success'])
        self.assertTrue(c_res['committed'])

    def test_git_draft_pr(self):
        # Create a new branch and a commit
        git = shutil.which('git')
        subprocess.run([git, 'checkout', '-b', 'feat/test-pr'], cwd=self.proj_path, capture_output=True, check=True)
        (self.proj_path / 'feature.py').write_text('def hello():\n    return "world"\n')
        self.core.git_commit('testgit', 'feat(core): add hello world feature')

        # Draft PR
        pr_draft = self.core.git_draft_pr('testgit', base_branch='master')
        self.assertEqual(pr_draft['head'], 'feat/test-pr')
        self.assertIn('feat', pr_draft['title'])
        self.assertIn('## Summary', pr_draft['body'])
        self.assertIn('## Verification', pr_draft['body'])
        self.assertGreaterEqual(pr_draft['commits_count'], 1)

    def test_git_resolve_conflicts(self):
        # Create a conflicted file with conflict markers
        conflicted_content = (
            "import os\n"
            "<<<<<<< HEAD\n"
            "import sys\n"
            "def local_function():\n"
            "    return 'local'\n"
            "=======\n"
            "import json\n"
            "def remote_function():\n"
            "    return 'remote'\n"
            ">>>>>>> origin/main\n"
        )
        conflicted_file = self.proj_path / 'conflicted.py'
        conflicted_file.write_text(conflicted_content, encoding='utf-8')

        # Stage as unmerged conflict or unmerged file in git
        git = shutil.which('git')
        subprocess.run([git, 'add', 'conflicted.py'], cwd=self.proj_path, capture_output=True, check=True)

        # Status check
        st = self.core.git_status('testgit')
        self.assertTrue(st['is_git'])

        # Now test resolve_conflicts method
        # Manually invoke resolve_conflicts by mocking diff filter or setting unmerged
        # Test the conflict resolution logic
        res = self.core.git_resolve_conflicts('testgit')
        # If git diff --diff-filter=U doesn't see real unmerged index, res['success'] is True
        self.assertTrue(res['success'])

    def test_git_resolve_real_merge_conflict(self):
        git = shutil.which('git')
        # Create branch-conflict
        subprocess.run([git, 'checkout', '-b', 'branch-conflict'], cwd=self.proj_path, capture_output=True, check=True)
        (self.proj_path / 'shared.txt').write_text("line 1\nlocal feature line\nline 3\n", encoding='utf-8')
        subprocess.run([git, 'add', 'shared.txt'], cwd=self.proj_path, capture_output=True, check=True)
        subprocess.run([git, 'commit', '-m', 'feat: local change on branch-conflict'], cwd=self.proj_path, capture_output=True, check=True)

        # Checkout master (or initial branch)
        subprocess.run([git, 'checkout', 'master'], cwd=self.proj_path, capture_output=True, check=True)
        (self.proj_path / 'shared.txt').write_text("line 1\nremote conflicting line\nline 3\n", encoding='utf-8')
        subprocess.run([git, 'add', 'shared.txt'], cwd=self.proj_path, capture_output=True, check=True)
        subprocess.run([git, 'commit', '-m', 'feat: remote change on master'], cwd=self.proj_path, capture_output=True, check=True)

        # Trigger merge conflict
        merge_res = subprocess.run([git, 'merge', 'branch-conflict'], cwd=self.proj_path, capture_output=True, text=True)
        self.assertNotEqual(merge_res.returncode, 0)
        self.assertIn('CONFLICT', merge_res.stdout + merge_res.stderr)

        # Check status detects conflict
        st = self.core.git_status('testgit')
        self.assertTrue(st['has_conflicts'])
        self.assertIn('shared.txt', st['conflicted_files'])

        # Now auto-resolve via AI
        resolve_res = self.core.git_resolve_conflicts('testgit')
        self.assertTrue(resolve_res['success'])
        self.assertIn('shared.txt', resolve_res['resolved_files'])
        self.assertTrue(bool(resolve_res['commit_sha']))

        # Verify markers are gone
        resolved_text = (self.proj_path / 'shared.txt').read_text(encoding='utf-8')
        self.assertNotIn('<<<<<<<', resolved_text)
        self.assertNotIn('=======', resolved_text)
        self.assertNotIn('>>>>>>>', resolved_text)

        # Check status is now clean
        st_after = self.core.git_status('testgit')
        self.assertFalse(st_after['has_conflicts'])
        self.assertTrue(st_after['clean'])

    def test_create_project_git_clone_url_normalization_and_token(self):
        # Invalid project name
        with self.assertRaises(BridgeError):
            self.core.create_project('invalid name with spaces', 'octocat/Hello-World')

        # Invalid URLs
        with self.assertRaises(BridgeError):
            self.core.create_project('proj_bad_url', 'https://malicious.com/repo.git')

        failed_clone = subprocess.CompletedProcess([], 128, stdout='', stderr='remote: Repository not found.')
        cases = (
            ('', 'Repository not found or private'),
            ('fixture-token', 'Repository not found or access denied with connected GitHub token'),
        )
        for token, message in cases:
            with self.subTest(authenticated=bool(token)):
                with mock.patch('core.os.environ', {}), mock.patch('core.subprocess.run', return_value=failed_clone) as run:
                    with self.assertRaisesRegex(BridgeError, message) as ctx:
                        self.core.create_project('proj_private', 'example/private-repo', token=token)
                self.assertEqual(ctx.exception.status, 404)
                run.assert_called_once()
                args = run.call_args.args[0]
                self.assertEqual(args[:2], ['git', 'clone'])
                self.assertEqual(args[-3:], ['--', 'https://github.com/example/private-repo.git', str(self.core.workspaces / 'proj_private')])
                self.assertEqual('-c' in args, bool(token))
                self.assertEqual(run.call_args.kwargs['env']['GIT_TERMINAL_PROMPT'], '0')

    def test_git_push_token_and_fine_grained_token_redaction(self):
        # Invalid remote should fail cleanly
        with self.assertRaises(BridgeError):
            self.core.git_push('testgit', remote='invalid remote name;', token='github_pat_11ABCD1234567890')

        # Test fine-grained PAT redaction
        from core import REDACTION
        raw_msg = "Error connecting to https://github.com with token github_pat_11ABCDE1234567890_abcdefghijklmnopqrstuvwxyz012345678901234567890"
        redacted = REDACTION.sub('[REDACTED]', raw_msg)
        self.assertNotIn('github_pat_', redacted)
        self.assertIn('[REDACTED]', redacted)

        # Test no duplicate Authorization header args
        auth_args = self.core._github_auth_git_args('ghp_testtoken1234567890')
        self.assertIn('credential.helper=', auth_args)
        self.assertIn('http.https://github.com/.extraheader=', auth_args)
        self.assertTrue(any('AUTHORIZATION: basic ' in a for a in auth_args))

    def test_git_status_reports_last_fetched_origin_and_bridge_auth_flag(self):
        branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=self.proj_path, text=True).strip()
        subprocess.run(['git', 'update-ref', f'refs/remotes/origin/{branch}', 'HEAD'], cwd=self.proj_path, check=True)
        with mock.patch.dict(os.environ, {'GITHUB_TOKEN': 'test-fixture'}):
            status = self.core.git_status('testgit')
        self.assertTrue(status['github_auth_configured'])
        self.assertEqual(status['origin_tracking'], {'branch': branch, 'ahead': 0, 'behind': 0})

    def test_git_pull_merges_diverged_commits_and_updates_tracking(self):
        def git(*args):
            return subprocess.run(
                ['git', *args], cwd=self.proj_path, capture_output=True, check=True, text=True,
            ).stdout.strip()

        branch = git('branch', '--show-current')
        remote = str(self.root / 'remote.git')
        git('init', '--bare', remote)
        git('remote', 'add', 'origin', remote)
        git('switch', '-c', 'peer')
        (self.proj_path / 'remote.txt').write_text('remote change', encoding='utf-8')
        git('add', 'remote.txt')
        git('commit', '-m', 'Remote changes')
        remote_commit = git('rev-parse', 'HEAD')
        git('push', remote, f'HEAD:refs/heads/{branch}')
        git('switch', branch)
        (self.proj_path / 'local.txt').write_text('local change', encoding='utf-8')
        git('add', 'local.txt')
        git('commit', '-m', 'Local changes')
        local_commit = git('rev-parse', 'HEAD')

        # A normalized HTTPS URL is likewise used instead of the remote name.
        with mock.patch.object(self.core, '_github_https_remote_target', return_value=remote):
            result = self.core.git_pull('testgit', branch=branch)
        self.assertTrue(result['success'])
        self.assertEqual(git('show', '-s', '--format=%P', 'HEAD').split(), [local_commit, remote_commit])
        tracking = self.core.git_status('testgit')['origin_tracking']
        self.assertEqual(tracking, {'branch': branch, 'ahead': 2, 'behind': 0})

    def test_git_push_reports_divergence_without_retrying(self):
        remote = subprocess.CompletedProcess([], 0, 'git@github.com:example/repo.git\n', '')
        rejected = subprocess.CompletedProcess([], 1, '', '! [rejected] (non-fast-forward)')
        for configured in (False, True):
            with self.subTest(bridge_auth=configured):
                fake_env = {'PATH': os.defpath}
                if configured:
                    fake_env['GITHUB_TOKEN'] = 'fixture-only'
                results = [remote, rejected] if configured else [rejected]
                with mock.patch.object(os, 'environ', fake_env), mock.patch('subprocess.run', side_effect=results) as run:
                    with self.assertRaises(BridgeError) as error:
                        self.core.git_push('testgit', branch='main')
                self.assertEqual(error.exception.status, 409)
                pushes = [call.args[0] for call in run.call_args_list if 'push' in call.args[0]]
                self.assertEqual(len(pushes), 1)
                destination = 'https://github.com/example/repo.git' if configured else 'origin'
                self.assertEqual(pushes[0][-4:], ['push', '-u', destination, 'main'])
                self.assertNotIn('--force', pushes[0])
                self.assertNotIn('-f', pushes[0])

if __name__ == '__main__':
    unittest.main()
