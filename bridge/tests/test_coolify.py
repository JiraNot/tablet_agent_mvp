import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridge.core import BridgeError, LocalCore


class CoolifyIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.core = LocalCore(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_coolify_base_url_validation(self):
        self.assertEqual(
            LocalCore._coolify_base_url('coolify.example.com/'),
            'https://coolify.example.com',
        )
        self.assertEqual(
            LocalCore._coolify_base_url('http://10.0.0.5:8000/'),
            'http://10.0.0.5:8000',
        )
        with self.assertRaises(BridgeError) as ctx:
            LocalCore._coolify_base_url('')
        self.assertEqual(ctx.exception.status, 400)

        with self.assertRaises(BridgeError) as ctx2:
            LocalCore._coolify_base_url('https://')
        self.assertEqual(ctx2.exception.status, 400)

    def test_coolify_test_requires_token(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            with self.assertRaises(BridgeError) as ctx:
                self.core.coolify_test('https://coolify.example.com', '')
            self.assertEqual(ctx.exception.status, 401)

    def test_coolify_overview_matches_git_origin_and_caches_secret_free_context(self):
        proj = self.core.workspaces / 'controlaistudio'
        proj.mkdir(parents=True)
        subprocess.run(['git', 'init'], cwd=proj, check=True, capture_output=True)
        subprocess.run(
            ['git', 'remote', 'add', 'origin', 'https://github.com/acme/controlaistudio.git'],
            cwd=proj,
            check=True,
            capture_output=True,
        )

        fake_apps = [
            {
                'uuid': 'app-other',
                'name': 'unrelated-blog',
                'fqdn': 'https://blog.example.com',
                'git_repository': 'https://github.com/acme/blog',
                'git_branch': 'main',
                'build_pack': 'nixpacks',
                'status': 'running',
            },
            {
                'uuid': 'app-match',
                'name': 'studio-prod',
                'fqdn': 'https://studio.example.com',
                'git_repository': 'git@github.com:acme/controlaistudio.git',
                'git_branch': 'main',
                'build_pack': 'dockerfile',
                'status': 'exited',
            },
        ]
        fake_dbs = [
            {'uuid': 'db-1', 'name': 'studio-pg', 'type': 'postgresql', 'status': 'running'}
        ]

        def fake_req(base_url, token, path, method='GET'):
            if path == '/applications':
                return fake_apps
            if path == '/databases':
                return fake_dbs
            return {}

        secret_token = 'coolify-secret-token-12345'
        with mock.patch.object(self.core, '_coolify_request', side_effect=fake_req):
            res = self.core.coolify_overview('https://coolify.example.com', secret_token, 'controlaistudio')

        self.assertEqual(res['matched_count'], 1)
        self.assertEqual(res['apps'][0]['uuid'], 'app-match')
        self.assertTrue(res['apps'][0]['matched'])
        self.assertFalse(res['apps'][1]['matched'])
        self.assertEqual(len(res['databases']), 1)

        cached = self.core.coolify_context_cache.get('controlaistudio', '')
        self.assertIn("App 'studio-prod'", cached)
        self.assertIn('studio-pg', cached)
        self.assertNotIn(secret_token, cached)

    def test_coolify_deployment_logs_redacts_secrets(self):
        raw_logs = json.dumps([
            {'output': 'Building image...'},
            {'output': 'OPENAI_API_KEY=sk-1234567890abcdefghijklmnop'},
            {'output': 'Error: ghp_abcdefghijklmnopqrstuvwxyz123456 failed auth'},
        ])
        with mock.patch.object(
            self.core,
            '_coolify_request',
            return_value={'status': 'failed', 'logs': raw_logs},
        ):
            res = self.core.coolify_deployment_logs(
                'https://coolify.example.com',
                'tok-123',
                'dep-abc',
            )

        self.assertEqual(res['deployment_uuid'], 'dep-abc')
        self.assertEqual(res['status'], 'failed')
        self.assertIn('Building image...', res['logs'])
        self.assertNotIn('sk-1234567890abcdefghijklmnop', res['logs'])
        self.assertNotIn('ghp_abcdefghijklmnopqrstuvwxyz123456', res['logs'])
        self.assertIn('[REDACTED]', res['logs'])

    def test_coolify_requires_uuids(self):
        with self.assertRaises(BridgeError) as ctx1:
            self.core.coolify_deployments('https://coolify.example.com', 'tok', '!!!')
        self.assertEqual(ctx1.exception.status, 400)

        with self.assertRaises(BridgeError) as ctx2:
            self.core.coolify_deploy('https://coolify.example.com', 'tok', '')
        self.assertEqual(ctx2.exception.status, 400)

    def test_coolify_link_and_unlink_persists_in_sqlite_and_worker_context(self):
        proj = self.core.workspaces / 'controlaistudio'
        proj.mkdir(parents=True)

        res = self.core.coolify_link(
            'controlaistudio',
            'app-pinned-1',
            app_name='studio-staging',
            fqdn='https://staging.studio.example.com',
            git_branch='develop',
            build_pack='dockerfile',
            status='running',
        )
        self.assertTrue(res['linked'])
        self.assertEqual(res['app_uuid'], 'app-pinned-1')

        # Even with empty RAM cache (e.g. after bridge restart), SQLite link builds agent context
        self.core.coolify_context_cache.clear()
        ctx = self.core._build_coolify_context_for_project('controlaistudio')
        self.assertIn('[LINKED]', ctx)
        self.assertIn('studio-staging', ctx)
        self.assertIn('app-pinned-1', ctx)

        # A configured server still supplies global CLI hints after unlinking.
        ures = self.core.coolify_unlink('controlaistudio')
        self.assertFalse(ures['linked'])
        with mock.patch('bridge.core.os.environ', {}):
            self.assertEqual(self.core._build_coolify_context_for_project('controlaistudio'), '')
        with mock.patch('bridge.core.os.environ', {'COOLIFY_URL': 'https://coolify.example.com'}):
            context = self.core._build_coolify_context_for_project('controlaistudio')
        self.assertIn('No app is linked to this project yet.', context)
        self.assertNotIn('app-pinned-1', context)

    def test_coolify_sync_runtime_and_create_staging_and_cli(self):
        proj = self.core.workspaces / 'controlaistudio'
        proj.mkdir(parents=True)
        (proj / 'Dockerfile').write_text('FROM node:22-alpine\n', encoding='utf-8')
        subprocess.run(['git', 'init'], cwd=proj, check=True, capture_output=True)
        subprocess.run(
            ['git', 'remote', 'add', 'origin', 'https://github.com/acme/controlaistudio.git'],
            cwd=proj,
            check=True,
            capture_output=True,
        )

        # RAM-only sync
        sync_res = self.core.coolify_sync_runtime('https://manage.onetapweb.com', 'tok-ram-999')
        self.assertTrue(sync_res['configured'])
        self.assertEqual(self.core._coolify_runtime_url, 'https://manage.onetapweb.com')
        self.assertEqual(self.core._coolify_runtime_token, 'tok-ram-999')

        # tablet-coolify helper was created
        cli_bin = self.core.home / 'bin' / 'tablet-coolify'
        self.assertTrue(cli_bin.is_file())

        def fake_req(base_url, token, path, method='GET', json_body=None):
            if path == '/servers':
                return [{'uuid': 'srv-1', 'name': 'main-vps'}]
            if path == '/projects':
                return [{'uuid': 'prj-1', 'name': 'controlaistudio', 'environments': [{'name': 'staging'}]}]
            if path == '/applications/public' and method == 'POST':
                self.assertEqual(json_body['build_pack'], 'dockerfile')
                self.assertEqual(json_body['environment_name'], 'staging')
                self.assertEqual(json_body['git_branch'], 'staging')
                return {'uuid': 'app-stg-99'}
            return {}

        with mock.patch.object(self.core, '_coolify_request', side_effect=fake_req):
            res = self.core.coolify_create_staging('controlaistudio', branch='staging')

        self.assertTrue(res['success'])
        self.assertEqual(res['app_uuid'], 'app-stg-99')
        self.assertEqual(res['build_pack'], 'dockerfile')
        self.assertEqual(res['auth_mode'], 'public')
        linked = self.core._get_coolify_link('controlaistudio')
        self.assertEqual(linked['app_uuid'], 'app-stg-99')
        ctx = self.core._build_coolify_context_for_project('controlaistudio')
        self.assertIn('tablet-coolify', ctx)
        self.assertNotIn('tok-ram-999', ctx)

    def test_coolify_create_staging_uses_github_app_for_private_repo(self):
        proj = self.core.workspaces / 'privapp'
        proj.mkdir(parents=True)
        subprocess.run(['git', 'init'], cwd=proj, check=True, capture_output=True)
        subprocess.run(
            ['git', 'remote', 'add', 'origin', 'https://github.com/acme/privapp.git'],
            cwd=proj,
            check=True,
            capture_output=True,
        )

        self.core.coolify_sync_runtime('https://manage.onetapweb.com', 'tok-priv-1')

        def fake_req(base_url, token, path, method='GET', json_body=None):
            if path == '/servers':
                return [{'uuid': 'srv-1'}]
            if path == '/projects':
                return [{'uuid': 'prj-1', 'name': 'privapp', 'environments': [{'name': 'staging'}]}]
            if path == '/applications':
                return []
            if path == '/github-apps':
                return [{'uuid': 'ghapp-77', 'name': 'acme-gh-app'}]
            if path == '/applications/private-gh-app' and method == 'POST':
                self.assertEqual(json_body['github_app_uuid'], 'ghapp-77')
                self.assertEqual(json_body['git_repository'], 'acme/privapp')
                return {'uuid': 'app-priv-stg'}
            return {}

        with mock.patch.object(self.core, '_coolify_request', side_effect=fake_req):
            res = self.core.coolify_create_staging('privapp', branch='main')

        self.assertTrue(res['success'])
        self.assertEqual(res['auth_mode'], 'private-gh-app')
        self.assertEqual(res['app_uuid'], 'app-priv-stg')


if __name__ == '__main__':
    unittest.main()
