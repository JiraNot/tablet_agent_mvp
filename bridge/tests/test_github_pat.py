import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import BridgeError, LocalCore
from pairing import PairingConfig
from server import create_server
from test_oidc import LoopbackHTTP


class BridgePatTests(LoopbackHTTP, unittest.TestCase):
    token = 'test-only-managed-pat'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.git_run = subprocess.run
        self.core = LocalCore(Path(directory.name), github_pat_repositories=['owner/demo'], github_pat=self.token)
        self.core.create_project('demo')
        self.repo = self.core._project('demo')
        self.git('init', '-q', '-b', 'main')
        self.git('symbolic-ref', 'HEAD', 'refs/heads/main')
        self.git('-c', 'user.email=fixture@example.test', '-c', 'user.name=Fixture', 'commit', '--allow-empty', '-qm', 'Initial')
        self.git('remote', 'add', 'origin', 'git@github.com:owner/demo.git')

    def git(self, *args):
        return self.git_run(['git', *args], cwd=self.repo, check=True, text=True, capture_output=True).stdout.strip()

    def test_regular_and_workflow_push_use_the_same_server_pat(self):
        for is_workflow in (False, True):
            if is_workflow:
                workflow = self.repo / '.github/workflows/test.yml'
                workflow.parent.mkdir(parents=True)
                workflow.write_text('name: Fixture\n')
                self.git('add', '.')
                self.git('-c', 'user.email=fixture@example.test', '-c', 'user.name=Fixture', 'commit', '-qm', 'Workflow')
            commit = self.git('rev-parse', 'HEAD')

            def transport(args, **kwargs):
                if args[1] != 'push':
                    return self.git_run(args, **kwargs)
                self.assertNotEqual(kwargs['cwd'], self.repo)
                self.assertEqual(args[-2:], ['https://github.com/owner/demo.git', f'{commit}:refs/heads/main'])
                self.assertNotIn(self.token, ' '.join(args))
                encoded = base64.b64encode(f'x-access-token:{self.token}'.encode()).decode()
                self.assertIn(f'AUTHORIZATION: basic {encoded}', ' '.join(kwargs['env'].values()))
                self.assertNotIn('GITHUB_TOKEN', kwargs['env'])
                return subprocess.CompletedProcess(args, 0, '', '')

            with patch('core.subprocess.run', side_effect=transport):
                result = self.core.git_push('demo', branch='main', token='ignored-client-token')
            self.assertEqual(result['commit'], commit)
            self.assertNotIn(self.token, result['output'])
            self.assertEqual(self.git('rev-parse', 'refs/remotes/origin/main'), commit)

    def test_workflow_rejection_names_required_permission(self):
        def transport(args, **kwargs):
            if args[1] == 'push':
                return subprocess.CompletedProcess(args, 1, '', 'refusing to allow a token to update workflow without permission')
            return self.git_run(args, **kwargs)

        with patch('core.subprocess.run', side_effect=transport):
            with self.assertRaisesRegex(BridgeError, 'Workflows: Read and write') as error:
                self.core.git_push('demo', branch='main')
        self.assertEqual(error.exception.status, 403)

    def test_outside_repo_is_rejected_before_network_calls(self):
        self.git('remote', 'set-url', 'origin', 'https://github.com/other/demo.git')
        for operation in (
            lambda: self.core.git_push('demo', branch='main'),
            lambda: self.core.git_fetch('demo', branch='main'),
            lambda: self.core.git_create_pr('demo', 'Title', '', 'topic'),
            lambda: self.core.create_project('outside', 'https://github.com/other/demo.git'),
        ):
            with self.assertRaisesRegex(BridgeError, 'outside the Bridge PAT allowlist') as error:
                operation()
            self.assertEqual(error.exception.status, 403)

    def test_repository_list_and_pr_share_only_the_server_connection(self):
        listing = json.dumps([{'full_name': 'owner/demo'}, {'full_name': 'other/repo'}]).encode()
        pr = json.dumps({'number': 1, 'title': 'Test PR'}).encode()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = [io.BytesIO(listing), io.BytesIO(pr)]
            with patch.dict(os.environ, {'GITHUB_TOKEN': 'unrelated-terminal-fixture'}):
                result = self.core.github_user_repos()
                pr_result = self.core.git_create_pr('demo', 'Test PR', '', 'topic', token='ignored-client-token')
        self.assertEqual([item['full_name'] for item in result['repos']], ['owner/demo'])
        self.assertEqual(pr_result['pr_number'], 1)
        for call in opener.return_value.open.call_args_list:
            self.assertEqual(call.args[0].headers['Authorization'], f'Bearer {self.token}')

    def test_clone_fetch_and_pull_share_connection_without_network(self):
        source = self.repo.parent.parent / 'source'
        self.git_run(['git', 'clone', '-q', str(self.repo), str(source)], check=True, capture_output=True)
        (source / 'fixture.txt').write_text('content')
        self.git_run(['git', 'add', 'fixture.txt'], cwd=source, check=True)
        self.git_run(['git', '-c', 'user.email=fixture@example.test', '-c', 'user.name=Fixture',
                      'commit', '-qm', 'Add fixture'], cwd=source, check=True)
        network = []

        def transport(args, **kwargs):
            url = 'https://github.com/owner/demo.git'
            if args[1] in {'clone', 'fetch'} and url in args:
                self.assertNotIn(self.token, ' '.join(args))
                self.assertEqual(kwargs['env']['GIT_ALLOW_PROTOCOL'], 'https')
                network.append(args[1])
                args = [str(source) if part == url else part for part in args]
                kwargs['env'] = {**kwargs['env'], 'GIT_ALLOW_PROTOCOL': 'file'}
            return self.git_run(args, **kwargs)

        with patch('core.subprocess.run', side_effect=transport):
            self.core.create_project('clone', 'owner/demo', token='ignored-client-token')
            self.core.git_fetch('demo', branch='main')
            self.assertFalse((self.repo / 'fixture.txt').exists())
            self.core.git_pull('demo', branch='main', token='ignored-client-token')
        self.assertEqual(network, ['clone', 'fetch', 'fetch'])
        self.assertEqual((self.repo / 'fixture.txt').read_text(), 'content')
        self.assertEqual((self.core._project('clone') / 'fixture.txt').read_text(), 'content')

    def test_chat_push_requires_approval_and_pins_commit(self):
        task = {'id': 'task', 'project': 'demo', 'mode': 'build'}
        request = self.core._chat_github_push('/git push')
        with patch.object(self.core, 'request_approval', return_value=False), \
                patch.object(self.core, 'set_status'), patch.object(self.core, 'git_push') as push:
            self.core._run_chat_github_push(task, request, '')
            push.assert_not_called()
        with patch.object(self.core, 'request_approval', return_value=True) as approval, \
                patch.object(self.core, 'set_status'), patch.object(self.core, 'append'), \
                patch.object(self.core, 'git_push', return_value={'output': 'Pushed'}) as push:
            self.core._run_chat_github_push(task, request, '')
            expected = ('owner/demo', self.git('rev-parse', 'HEAD'))
            push.assert_called_once_with('demo', 'origin', 'main', approved=expected)
            self.assertIn(expected[1], approval.call_args.args[2])
        with self.assertRaisesRegex(BridgeError, 'changed after approval'):
            self.core.git_push('demo', branch='main', approved=('owner/demo', '0' * 40))

    def test_multiple_account_subjects_cannot_enable_shared_pat(self):
        config = SimpleNamespace(subjects=frozenset({'one', 'two'}))
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            create_server(self.repo, oidc_config=config, github_pat_repositories=['owner/demo'])

    def test_web_and_android_push_routes_share_the_pat_only_after_login(self):
        origin = 'https://fixture.example'
        self.server, core = create_server(self.repo.parent.parent / 'http', 0,
                                         pairing_config=PairingConfig(origin),
                                         github_pat_repositories=['owner/demo'], github_pat=self.token,
                                         installation=object())
        core.create_project('demo')
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        auth = self.server.RequestHandlerClass.account_auth
        cookie = '__Host-omnidev=' + auth._session('owner', 'web')
        device = auth._session('owner', 'android')
        push_path = '/v1/projects/demo/git/push'
        body = {'branch': 'main', 'token': 'fixture-ignored'}
        with patch.object(core, 'git_push', return_value={'success': True}) as push:
            self.assertEqual(self.request('POST', push_path, body=body)[0], 401)
            self.assertEqual(self.request('POST', push_path, body=body, cookie=cookie, origin='https://wrong.example')[0], 403)
            push.assert_not_called()
            self.assertEqual(self.request('POST', push_path, body=body, cookie=cookie, origin=origin)[0], 200)
            self.assertEqual(self.request('POST', push_path, body=body, bearer=device)[0], 200)
            self.assertEqual([call.args for call in push.call_args_list], [('demo', 'origin', 'main')] * 2)
            self.assertTrue(all(not call.kwargs for call in push.call_args_list))
        status = self.request('GET', '/v1/auth/status', bearer=device)[2]
        self.assertTrue(status['github_pat'])
        self.assertFalse(status['github_app'])

    def test_removing_a_managed_pat_does_not_restore_the_service_default(self):
        with patch.dict(os.environ, {'GITHUB_TOKEN': 'unrelated-terminal-fixture'}):
            summary = self.core.update_server_secrets({'GITHUB_TOKEN': ''})
            self.assertEqual(os.environ['GITHUB_TOKEN'], 'unrelated-terminal-fixture')
        self.assertEqual(summary['keys']['GITHUB_TOKEN'], {'configured': False, 'hint': ''})
        with self.assertRaisesRegex(BridgeError, 'Save a GitHub PAT'):
            self.core.git_push('demo', branch='main')
