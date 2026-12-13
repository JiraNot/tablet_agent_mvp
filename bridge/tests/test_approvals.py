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

    def test_question_waits_for_one_answer_then_resumes_same_task(self):
        from unittest.mock import patch
        with patch.object(self.core, '_worker'):
            task = self.core.start_task('proj', 'Choose a layout', mode='plan')
            tid = task['id']
            directive = 'USER_QUESTION: {"question":"Which layout?","options":["Wide","Compact"],"recommended":1,"reason":"Fits on phones"}'
            self.core.append(tid, 'message', directive)
            verification = self.core._interaction_wait_message(tid)
            self.assertEqual(verification, 'Waiting for your answer.')
            self.core.set_status(tid, 'NEEDS_VERIFICATION', result=directive, verification=verification)
            self.assertEqual(self.core.task(tid)['status'], 'NEEDS_VERIFICATION')
            self.assertEqual(self.core.task(tid)['result'], '')
            event = next(row for row in self.core.events(tid) if row['kind'] == 'user.question')
            self.assertEqual(json.loads(event['message'])['recommended'], 1)
            with self.assertRaises(BridgeError) as blocked:
                self.core.start_task('proj', 'Skip it', mode='plan', task_id=tid)
            self.assertEqual(blocked.exception.status, 409)
            with self.assertRaises(BridgeError):
                self.core.answer_question(tid, {'request_seq': event['seq'], 'choice': 2})
            resumed = self.core.answer_question(tid, {'request_seq': event['seq'], 'choice': 1})
            self.assertEqual(resumed['id'], tid)
            self.assertEqual(resumed['status'], 'QUEUED')
            self.assertEqual([row['message'] for row in self.core.events(tid) if row['kind'] == 'user'],
                             ['Question: Which layout?\nUser answer: Compact'])
            with self.assertRaises(BridgeError) as duplicate:
                self.core.answer_question(tid, {'request_seq': event['seq'], 'choice': 1})
            self.assertEqual(duplicate.exception.status, 409)

    def test_build_question_pauses_before_verification_and_after_worker_cleanup(self):
        from unittest.mock import patch

        def run(task_id, *args, **kwargs):
            text = 'USER_QUESTION: {"question":"Which target?"}'
            self.core.append(task_id, 'message', text)
            return 0, text

        def cleanup(project, task_id):
            self.assertEqual(self.core.task(task_id)['status'], 'EXECUTING')

        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run), \
                patch.object(self.core, 'cleanup_worktree', side_effect=cleanup) as cleaned, \
                patch.object(self.core, '_detect_verify_command') as verifier:
            tid = self.core.start_task('proj', '/grill-me Pick target', mode='build')['id']
            for _ in range(150):
                if self.core.task(tid)['status'] == 'NEEDS_VERIFICATION':
                    break
                time.sleep(0.01)
            task = self.core.task(tid)
            self.assertEqual(task['verification'], 'Waiting for your answer.')
            self.assertEqual(task['status'], 'NEEDS_VERIFICATION')
            self.assertNotIn('USER_QUESTION', task['result'])
            cleaned.assert_called_once_with('proj', tid)
            verifier.assert_not_called()

    def test_question_freeform_cancel_and_fenced_examples(self):
        from unittest.mock import patch
        directive = 'USER_QUESTION: {"question":"What size?"}'
        with patch.object(self.core, '_worker'):
            for decision in ({'answer': '72 pixels'}, {'cancel': True}):
                tid = self.core.start_task('proj', 'Fixture question', mode='plan')['id']
                self.core.append(tid, 'message', '```json\n' + directive + '\n```')
                self.assertFalse(any(e['kind'] == 'user.question' for e in self.core.events(tid)))
                self.core.append(tid, 'message', directive)
                verification = self.core._interaction_wait_message(tid)
                self.assertTrue(verification)
                self.core.set_status(tid, 'NEEDS_VERIFICATION', verification=verification)
                event = next(e for e in self.core.events(tid) if e['kind'] == 'user.question')
                result = self.core.answer_question(tid, {'request_seq': event['seq'], **decision})
                self.assertEqual(result['status'], 'CANCELLED' if 'cancel' in decision else 'QUEUED')

    def test_inbox_uses_live_requests_across_projects_and_rejects_wrong_task(self):
        server, core = create_server(self.root / 'inbox', 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_address[1]}'
        for project in ('one', 'two', 'expired'):
            core.create_project(project)
            with core._db() as db:
                db.execute(
                    'INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                    (project, project, 'Fixture', 'codex', 'build', 'EXECUTING', time.time(), time.time()),
                )
        outcomes = {}
        threads = []
        for project, timeout in [('expired', 0), ('one', 3), ('two', 3)]:
            def ask(project=project, timeout=timeout):
                outcomes[project] = core.request_approval(project, 'command_execution', 'echo API_KEY=fixture-secret', timeout)
            worker = threading.Thread(target=ask)
            worker.start()
            threads.append(worker)
        deadline = time.monotonic() + 2
        while len(core.pending_approvals()) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        path = base + '/v1/approvals/pending'
        with self.assertRaises(HTTPError) as unauthenticated:
            urlopen(path, timeout=3)
        self.assertEqual(unauthenticated.exception.code, 401)
        unauthenticated.exception.close()
        with urlopen(Request(path, headers={'Authorization': 'Bearer ' + core.token}), timeout=3) as response:
            rows = json.load(response)['approvals']
        self.assertEqual({row['project'] for row in rows}, {'one', 'two'})
        self.assertNotIn('fixture-secret', json.dumps(rows))
        one, two = sorted(rows, key=lambda row: row['project'])
        with self.assertRaises(BridgeError) as wrong_task:
            core.resolve_approval('two', one['id'], 'allow')
        self.assertEqual(wrong_task.exception.status, 404)
        self.assertEqual(core.resolve_approval('one', one['id'], 'deny')['status'], 'DENIED')
        self.assertEqual(core.resolve_approval('one', one['id'], 'allow')['status'], 'DENIED')
        self.assertEqual(core.resolve_approval('two', two['id'], 'allow')['status'], 'ALLOWED')
        for worker in threads:
            worker.join(timeout=3)
        self.assertEqual(outcomes, {'one': False, 'two': True, 'expired': False})
        self.assertEqual(core.pending_approvals(), [])

if __name__ == '__main__':
    unittest.main()
