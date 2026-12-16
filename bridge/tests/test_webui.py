import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, build_opener, urlopen

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from server import NoRedirect, create_server
from runtime_temp import RETENTION_SECONDS, fcntl


class WebUiTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.server, self.core = create_server(pathlib.Path(self.temp.name), 0)
        self.t = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.t.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = 'http://127.0.0.1:' + str(self.server.server_address[1])

    def test_root_serves_html_webui(self):
        with urlopen(self.base + '/', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('text/html', resp.headers.get('Content-Type', ''))
            body = resp.read().decode('utf-8')
            self.assertIn('OmniDev Studio', body)

    def test_static_css_and_js_served(self):
        with urlopen(self.base + '/ui/styles.css', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('text/css', resp.headers.get('Content-Type', ''))
        with urlopen(self.base + '/ui/app.js', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('javascript', resp.headers.get('Content-Type', ''))

    def test_project_memory_returns_markdown_and_parsed_entries(self):
        self.core.create_project('memory')
        url = self.base + '/v1/projects/memory/memory'
        with self.assertRaises(HTTPError) as unauthorized:
            urlopen(url, timeout=4)
        with unauthorized.exception as response:
            self.assertEqual(response.code, 401)

        request = Request(url, headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(request, timeout=4) as response:
            self.assertEqual(json.load(response), {
                'path': '.agents/memory.md', 'content': '',
                'proven_patterns': [], 'known_pitfalls': [], 'past_fixes': [],
            })

        markdown = (
            '# Hermes Memory Ledger\n\n'
            '## Proven Patterns\n- Verified: test fixture\n'
            '## Known Pitfalls\n- Missing dependency\n'
            '## Past Fixes\n- Fixed dependency\n'
            '## Other notes\n- Outside the ledger sections\n'
        )
        self.core.write_file('memory', '.agents/memory.md', markdown, create_dirs=True)
        with urlopen(request, timeout=4) as response:
            self.assertEqual(json.load(response), {
                'path': '.agents/memory.md', 'content': markdown,
                'proven_patterns': ['Verified: test fixture'],
                'known_pitfalls': ['Missing dependency'],
                'past_fixes': ['Fixed dependency'],
            })

    @unittest.skipUnless(fcntl is not None and shutil.rmtree.avoids_symlink_attacks, 'requires safe Unix cleanup')
    def test_clean_temp_requires_auth_and_only_removes_expired_scratch(self):
        root = self.core.runtime_temp.root
        old = root / ('job-' + uuid.uuid4().hex)
        old.mkdir()
        lease = old / '.lease'
        lease.touch()
        expiry = time.time() - RETENTION_SECONDS - 60
        os.utime(old, (expiry, expiry))
        os.utime(lease, (expiry, expiry))
        url = self.base + '/v1/server/ops/clean-temp'
        with self.assertRaises(HTTPError) as unauthorized:
            urlopen(Request(url, data=b'{}', method='POST'), timeout=4)
        with unauthorized.exception as response:
            self.assertEqual(response.code, 401)
        self.assertTrue(old.exists())
        request = Request(url, data=b'{}', method='POST', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(request, timeout=4) as response:
            self.assertEqual(json.load(response), {'supported': True, 'removed': 1, 'failed': 0})
        self.assertFalse(old.exists())

    def test_webui_blocks_path_traversal_and_v1_requires_auth(self):
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base + '/ui/..%2Fserver.py', timeout=4)
        self.assertIn(e.exception.code, (403, 404))

        with self.assertRaises(HTTPError) as e2:
            urlopen(self.base + '/v1/projects', timeout=4)
        self.assertEqual(e2.exception.code, 401)

    def test_session_cookie_and_preview_proxy_auth(self):
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base + '/preview/demo/', timeout=4)
        self.assertEqual(e.exception.code, 401)

        req = Request(
            self.base + '/v1/auth/session',
            data=b'{}',
            headers={'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(req, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            cookie = resp.headers.get('Set-Cookie', '')
            self.assertIn('omnidev_session=', cookie)
            cookie_pair = cookie.split(';', 1)[0]

        self.core.create_project('demo')
        # With valid session cookie, stopped preview returns 503 instead of 401
        req2 = Request(self.base + '/preview/demo/', headers={'Cookie': cookie_pair})
        with self.assertRaises(HTTPError) as e2:
            urlopen(req2, timeout=4)
        self.assertEqual(e2.exception.code, 503)

    def test_preview_preserves_navigation_and_interactive_api_requests(self):
        class ProjectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                redirect = {'/': '/demo/?mode=live#top', '/leave': 'https://outside.invalid/'}
                if self.path in redirect:
                    self.send_response(302)
                    self.send_header('Location', redirect[self.path])
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(self.path.encode())

            def do_DELETE(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

        project = ThreadingHTTPServer(('127.0.0.1', 0), ProjectHandler)
        self.addCleanup(project.server_close)
        self.addCleanup(project.shutdown)
        threading.Thread(target=project.serve_forever, daemon=True).start()
        self.core.create_project('demo')
        auth = {'Authorization': 'Bearer ' + self.core.token}
        base = self.base + '/preview/demo'
        running = {'status': 'running', 'url': f'http://127.0.0.1:{project.server_port}'}
        with mock.patch.object(self.core, 'preview', return_value=running):
            opener = build_opener(NoRedirect())
            with self.assertRaises(HTTPError) as match:
                opener.open(Request(base + '/', headers=auth), timeout=4)
            with match.exception as redirect:
                self.assertEqual(redirect.code, 302)
                self.assertEqual(redirect.headers['Location'], '/preview/demo/demo/?mode=live#top')
                cookies = '; '.join(value.split(';')[0] for value in redirect.headers.get_all('Set-Cookie'))
            with urlopen(Request(base + '/demo/app.js', headers={'Cookie': cookies}), timeout=4) as asset:
                self.assertEqual(asset.read(), b'/demo/app.js')
            with urlopen(Request(self.base + '/api/items', headers={'Cookie': cookies},
                                 data=b'{"id":1}', method='DELETE'), timeout=4) as result:
                self.assertEqual(result.read(), b'{"id":1}')
            with self.assertRaises(HTTPError) as match:
                opener.open(Request(base + '/leave', headers=auth), timeout=4)
            with match.exception as rejected:
                self.assertEqual(rejected.code, 502)
                self.assertIsNone(rejected.headers.get('Location'))

    def test_chat_preview_keeps_and_serves_the_task_worktree(self):
        self.core.create_project('demo')
        root = self.core.workspaces / 'demo'
        (root / 'index.html').write_text('Main checkout')
        for args in (['init', '-q'], ['add', 'index.html'],
                     ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@localhost', 'commit', '-qm', 'Fixture']):
            subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
        task = 'preview-worktree'
        worktree = self.core.create_worktree('demo', task)
        (worktree / 'index.html').write_text('Task worktree')
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) "
                       "VALUES(?, 'demo', '/preview', 'codex', 'build', 'QUEUED', 0, 0)", (task,))
        self.addCleanup(self.core.cleanup_worktree, 'demo', task)
        self.core._worker(task)
        self.assertEqual(self.core.task(task)['status'], 'COMPLETED')
        self.assertTrue(worktree.is_dir())
        event = next(event for event in self.core.events(task) if event['kind'] == 'preview.link')
        auth = {'Authorization': 'Bearer ' + self.core.token}
        endpoint = self.base + f'/v1/tasks/{task}/preview-link?seq={event["seq"]}'
        scope, _ = self.core.preview_link_target(task, event['seq'])
        self.core.stop_preview(scope)
        self.core.active_worktrees.clear()  # Simulate reopening a saved card after Bridge restart.
        with urlopen(Request(endpoint, headers=auth), timeout=5) as response:
            link = json.load(response)
        self.assertTrue(link['worktree'])
        with urlopen(Request(self.base + link['url'], headers=auth), timeout=5) as response:
            self.assertEqual(response.read(), b'Task worktree')
        with self.assertRaises(HTTPError) as missing:
            urlopen(Request(endpoint + '&path=/missing', headers=auth), timeout=5)
        with missing.exception as response:
            self.assertEqual(response.code, 404)
        self.core.cleanup_worktree('demo', task)
        with self.assertRaises(HTTPError) as removed:
            urlopen(Request(endpoint, headers=auth), timeout=5)
        with removed.exception as response:
            self.assertEqual(response.code, 410)

    def test_preview_reports_starting_until_the_dev_server_listens(self):
        self.core.create_project('demo')
        root = self.core.workspaces / 'demo'
        with socket.socket() as available:
            available.bind(('127.0.0.1', 0))
            port = available.getsockname()[1]
        command = [sys.executable, '-c', 'import time; time.sleep(30)']
        self.addCleanup(self.core.stop_preview, 'demo')
        # Keep the fake child alive without a listener and advance the startup deadline.
        with mock.patch.object(self.core, '_detect_preview_command', return_value=(command, root, port, 'fixture')), \
                mock.patch('core.time', wraps=time) as clock:
            clock.monotonic.side_effect = [0.0, 13.0]
            self.assertEqual(self.core.start_preview('demo', port)['status'], 'starting')
        self.assertEqual(self.core.preview('demo')['status'], 'starting')
        with ThreadingHTTPServer(('127.0.0.1', port), BaseHTTPRequestHandler):
            self.assertEqual(self.core.preview('demo')['status'], 'running')

    def test_webhook_settings_masked_and_docker_and_export_download(self):
        import json
        self.core.create_project('demo2')
        # Save webhook URL and confirm GET /v1/settings masks it
        req = Request(
            self.base + '/v1/settings',
            data=json.dumps({'notify_webhook_url': 'https://ntfy.sh/secret_topic_123'}).encode('utf-8'),
            headers={'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'},
            method='PUT',
        )
        with urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read())
            self.assertTrue(data['notify_webhook_configured'])
            self.assertNotIn('secret_topic_123', json.dumps(data))

        # Docker status & invalid action validation
        req_dk = Request(self.base + '/v1/projects/demo2/docker', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req_dk, timeout=4) as resp:
            dk = json.loads(resp.read())
            self.assertIn('containers', dk)
        req_bad = Request(
            self.base + '/v1/projects/demo2/docker/action',
            data=json.dumps({'action': 'rm -rf'}).encode('utf-8'),
            headers={'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'},
            method='POST',
        )
        with self.assertRaises(HTTPError) as e:
            urlopen(req_bad, timeout=4)
        self.assertEqual(e.exception.code, 400)

        # Export zip download
        req_zip = Request(self.base + '/v1/projects/demo2/export/download', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req_zip, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get('Content-Type'), 'application/zip')
            self.assertTrue(resp.read().startswith(b'PK'))

    def test_server_ops_requires_auth_and_reports_status(self):
        import json
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base + '/v1/server/ops', timeout=4)
        self.assertEqual(e.exception.code, 401)

        req = Request(self.base + '/v1/server/ops', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            ops = json.loads(resp.read())
            self.assertIn('repo_dir', ops)
            self.assertIn('java_version', ops)
            self.assertIn('android_sdk', ops)
            self.assertIn('toolchain_job', ops)
            self.assertIn('clis', ops)
            self.assertIn('cli_job', ops)
            self.assertIn('adb_available', ops)
            self.assertIn('adb_devices', ops)

        req_adb = Request(self.base + '/v1/server/ops/adb', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req_adb, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            adb = json.loads(resp.read())
            self.assertIn('adb_available', adb)
            self.assertIsInstance(adb.get('devices'), list)

    def test_raw_image_endpoint_serves_png_and_blocks_non_image(self):
        self.core.create_project('imgproj')
        proj_dir = self.core.workspaces / 'imgproj'
        (proj_dir / 'shot.png').write_bytes(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
        (proj_dir / 'secret.txt').write_text('not-an-image', encoding='utf-8')

        req_png = Request(self.base + '/v1/projects/imgproj/raw?path=shot.png', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req_png, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get('Content-Type'), 'image/png')
            self.assertTrue(resp.read().startswith(b'\x89PNG'))

        req_txt = Request(self.base + '/v1/projects/imgproj/raw?path=secret.txt', headers={'Authorization': 'Bearer ' + self.core.token})
        with self.assertRaises(HTTPError) as e:
            urlopen(req_txt, timeout=4)
        self.assertEqual(e.exception.code, 415)

    def test_settings_secrets_masking_and_identity(self):
        import json
        import os
        tracked = ('OPENAI_API_KEY', 'GITHUB_USER', 'GITHUB_EMAIL', 'COOLIFY_URL')
        prev_env = {k: os.environ.get(k) for k in tracked}
        def _restore_env():
            for k, v in prev_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(_restore_env)

        raw_openai = 'sk-test-secret-9876543210abcd'
        payload = {
            'OPENAI_API_KEY': raw_openai,
            'GITHUB_USER': 'alice',
            'GITHUB_EMAIL': 'alice@example.com',
            'COOLIFY_URL': 'https://coolify.example.com',
        }
        req_put = Request(
            self.base + '/v1/settings/secrets',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'},
            method='PUT',
        )
        with urlopen(req_put, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode('utf-8')
            self.assertNotIn(raw_openai, body)
            data = json.loads(body)
            self.assertTrue(data['keys']['OPENAI_API_KEY']['configured'])
            self.assertEqual(data['keys']['OPENAI_API_KEY']['hint'], '...abcd')
            self.assertEqual(data['github_user'], 'alice')
            self.assertEqual(data['coolify_url'], 'https://coolify.example.com')

        req_get = Request(self.base + '/v1/settings/secrets', headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(req_get, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode('utf-8')
            self.assertNotIn(raw_openai, body)
            data = json.loads(body)
            self.assertTrue(data['keys']['OPENAI_API_KEY']['configured'])
            self.assertEqual(data['keys']['OPENAI_API_KEY']['hint'], '...abcd')

    def test_github_repos_unconfigured_and_auth_status(self):
        import json
        headers = {'Authorization': 'Bearer ' + self.core.token}
        with mock.patch('core.os.environ', {}):
            req_gh = Request(self.base + '/v1/github/repos', headers=headers)
            with self.assertRaises(HTTPError) as caught:
                urlopen(req_gh, timeout=4)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()

            req_auth = Request(self.base + '/v1/server/auth-status', headers=headers)
            with urlopen(req_auth, timeout=4) as response:
                self.assertEqual(response.status, 200)
                data = json.load(response)
        for provider in ('codex', 'claude', 'agy', 'github'):
            self.assertIn(provider, data)
        self.assertFalse(data['github']['signed_in'])



if __name__ == '__main__':
    unittest.main()
