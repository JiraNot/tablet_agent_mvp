import json, pathlib, sys, tempfile, threading, time, unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import LocalCore, BridgeError
from server import create_server

class ApprovalsTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.core = LocalCore(self.root / 'data')
        self.core.create_project('proj')

    def test_approval_lifecycle_allow(self):
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                       ('t1', 'proj', 'Do dangerous work', 'codex', 'build', 'EXECUTING', time.time(), time.time()))

        outcome = []
        def background_request():
            allowed = self.core.request_approval('t1', 'command_execution', 'git push origin main', timeout=3.0)
            outcome.append(allowed)

        th = threading.Thread(target=background_request)
        th.start()
        time.sleep(0.05)

        task = self.core.task('t1')
        self.assertEqual(task['status'], 'WAITING_APPROVAL')

        apps = self.core.approvals('t1')
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]['status'], 'PENDING')
        self.assertEqual(apps[0]['target'], 'git push origin main')

        # Resolve with allow
        resolved = self.core.resolve_approval('t1', apps[0]['id'], 'allow')
        self.assertEqual(resolved['status'], 'ALLOWED')

        th.join(timeout=3)
        self.assertEqual(outcome, [True])
        self.assertEqual(self.core.task('t1')['status'], 'EXECUTING')

    def test_approval_lifecycle_deny(self):
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                       ('t2', 'proj', 'Delete files', 'codex', 'build', 'EXECUTING', time.time(), time.time()))

        outcome = []
        def background_request():
            allowed = self.core.request_approval('t2', 'command_execution', 'rm -rf /', timeout=3.0)
            outcome.append(allowed)

        th = threading.Thread(target=background_request)
        th.start()
        time.sleep(0.05)

        apps = self.core.approvals('t2')
        self.core.resolve_approval('t2', apps[0]['id'], 'deny')
        th.join(timeout=3)

        self.assertEqual(outcome, [False])
        apps_after = self.core.approvals('t2')
        self.assertEqual(apps_after[0]['status'], 'DENIED')

    def test_approval_http_api(self):
        server, core = create_server(self.root / 'http_data', 0)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        core.create_project('demo')
        with core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                       ('t3', 'demo', 'Test API', 'codex', 'build', 'EXECUTING', time.time(), time.time()))

        outcome = []
        def bg():
            allowed = core.request_approval('t3', 'command_execution', 'npm install bad-package', timeout=3.0)
            outcome.append(allowed)

        th = threading.Thread(target=bg)
        th.start()
        time.sleep(0.05)

        base = f"http://127.0.0.1:{server.server_address[1]}"
        # GET approvals
        req = Request(f"{base}/v1/tasks/t3/approvals", headers={'Authorization': 'Bearer ' + core.token})
        with urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode())
            self.assertEqual(len(data['approvals']), 1)
            aid = data['approvals'][0]['id']

        # POST decision allow
        req_post = Request(
            f"{base}/v1/tasks/t3/approvals/{aid}",
            data=json.dumps({'decision': 'allow'}).encode(),
            headers={'Authorization': 'Bearer ' + core.token, 'Content-Type': 'application/json'},
            method='POST'
        )
        with urlopen(req_post, timeout=3) as resp:
            data_post = json.loads(resp.read().decode())
            self.assertEqual(data_post['status'], 'ALLOWED')

        th.join(timeout=3)
        self.assertEqual(outcome, [True])

    def test_browser_request_and_manual_followup(self):
        from unittest.mock import patch

        server, self.core = create_server(self.core.home, 0)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        with patch.object(self.core, '_worker'):
            task = self.core.start_task('proj', 'Check the app', mode='plan')
            task_id = task['id']
            self.core.append(task_id, 'message', 'Please sign in.\nBROWSER_REQUEST: https://login.example.com/sign-in')
            request = next(event for event in self.core.events(task_id) if event['kind'] == 'browser.request')
            self.assertEqual(json.loads(request['message']), {
                'url': 'https://login.example.com/sign-in', 'host': 'login.example.com'
            })
            body = json.dumps({'request_seq': request['seq']}).encode()
            url = base + f'/v1/tasks/{task_id}/browser/continue'
            headers = {'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'}
            with self.assertRaises(HTTPError) as missing_auth:
                urlopen(Request(url, body), timeout=5)
            self.assertEqual(missing_auth.exception.code, 401)
            missing_auth.exception.close()
            with self.assertRaises(HTTPError) as running:
                urlopen(Request(url, body, headers), timeout=5)
            self.assertEqual(running.exception.code, 409)
            running.exception.close()
            self.core.set_status(task_id, 'PLANNED')
            with urlopen(Request(url, body, headers), timeout=5) as response:
                self.assertEqual(response.status, 202)
                resumed = json.load(response)
            self.assertEqual((resumed['id'], resumed['agent'], resumed['mode']), (task_id, 'codex', 'plan'))
            self.assertIn('user reports', self.core.events(task_id)[-2]['message'])
            self.core.set_status(task_id, 'PLANNED')
            with self.assertRaises(HTTPError) as stale:
                urlopen(Request(url, body, headers), timeout=5)
            self.assertEqual(stale.exception.code, 409)
            stale.exception.close()

    def test_browser_request_waits_before_starting_verification(self):
        from unittest.mock import patch

        def run(task_id, *args, **kwargs):
            text = 'Please sign in.\nBROWSER_REQUEST: https://login.example.com/sign-in'
            self.core.append(task_id, 'message', text)
            return 0, text

        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run), \
                patch.object(self.core, '_detect_verify_command') as verifier:
            task_id = self.core.start_task('proj', 'Check the app', mode='build')['id']
            for _ in range(100):
                task = self.core.task(task_id)
                if task['status'] == 'NEEDS_VERIFICATION':
                    break
                time.sleep(0.01)
            self.assertEqual(task['status'], 'NEEDS_VERIFICATION')
            self.assertIn('browser step', task['verification'])
            self.assertNotIn('BROWSER_REQUEST', task['result'])
            verifier.assert_not_called()

    def test_browser_continuation_uses_its_own_codex_thread(self):
        from unittest.mock import patch

        with patch.object(self.core, '_worker'):
            task_id = self.core.start_task('proj', 'Check the app', mode='plan')['id']
        self.core.append(task_id, 'thread', '11111111-1111-4111-8111-111111111111')
        self.core.append(task_id, 'message', 'Please sign in.\nBROWSER_REQUEST: https://example.com/login')
        self.core.set_status(task_id, 'NEEDS_VERIFICATION')
        self.core.thread_candidates['other-task'] = '22222222-2222-4222-8222-222222222222'
        self.core._remember_thread('proj', 'other-task')
        request = next(event for event in self.core.events(task_id) if event['kind'] == 'browser.request')
        ran = threading.Event()
        commands = []

        def run(task, command, *args, **kwargs):
            commands.append(command)
            ran.set()
            return 0, ''

        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run):
            self.core.continue_browser_request(task_id, request['seq'])
            self.assertTrue(ran.wait(3))
            for _ in range(100):
                if self.core.task(task_id)['status'] == 'PLANNED':
                    break
                time.sleep(0.01)
        self.assertIn('11111111-1111-4111-8111-111111111111', commands[0])
        self.assertNotIn('22222222-2222-4222-8222-222222222222', commands[0])

    def test_browser_request_rejects_unsafe_links_and_code_samples(self):
        from unittest.mock import patch

        with patch.object(self.core, '_worker'):
            task_id = self.core.start_task('proj', 'Check the app', mode='plan')['id']
        for link in (
            'http://example.com/login', 'https://example.com@other.example/login',
            'https://example.com/login?code=private-example', 'https://example.com/#fragment',
            'https://127.0.0.1/login', 'https://example.com/%2F%2Fother.example',
        ):
            self.core.append(task_id, 'message', f'Please sign in.\nBROWSER_REQUEST: {link}')
        self.core.append(task_id, 'message', '```\nBROWSER_REQUEST: https://example.com/login\n```')
        self.assertFalse(any(event['kind'] == 'browser.request' for event in self.core.events(task_id)))
        self.assertFalse(any('private-example' in event['message'] for event in self.core.events(task_id)))


if __name__ == '__main__':
    unittest.main()
