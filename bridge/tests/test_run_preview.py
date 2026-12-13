import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import BridgeError, LocalCore, REPOSITORY_MANIFEST


class RunPreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.core = LocalCore(Path(temp.name))
        root = self.core.workspaces / 'demo'
        root.mkdir()
        (root / REPOSITORY_MANIFEST).write_text(json.dumps(['api', 'frontend', 'docs']))
        for repo in ('api', 'frontend', 'docs'):
            (root / repo / '.git').mkdir(parents=True)
        self.profiles = [{'name': 'Local stack', 'services': [
            {'repository': 'frontend', 'health_path': '/', 'after': ['api']},
            {'repository': 'api', 'health_path': '/ready', 'after': []},
            {'repository': 'docs', 'health_path': '/', 'after': []},
        ]}]

    def test_rejected_dependencies_leave_saved_profile_unchanged(self):
        self.core.run_preview.save('demo', self.profiles)
        modified = json.loads(json.dumps(self.profiles))
        modified[0]['services'][1]['after'] = ['frontend']
        with self.assertRaisesRegex(BridgeError, 'cycle'):
            self.core.run_preview.save('demo', modified)
        modified[0]['services'][1].update(after=[], health_path='//outside.invalid')
        with self.assertRaisesRegex(BridgeError, 'local path'):
            self.core.run_preview.save('demo', modified)
        self.assertEqual(self.core.run_preview.status('demo')['profiles'], self.profiles)

    def test_waits_for_readiness_and_keeps_independent_service_on_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                api_started, docs_started, release = (threading.Event() for _ in range(3))
                frontend_calls = []

                def start(project, repo, health):
                    if repo == 'api':
                        self.assertEqual(health, '/ready')
                        api_started.set()
                        release.wait(2)
                        if fail:
                            raise BridgeError('Not ready')
                    elif repo == 'docs':
                        docs_started.set()
                    else:
                        frontend_calls.append(repo)

                manager = self.core.run_preview
                manager._start_service = start
                manager.save('demo', self.profiles)
                manager.start('demo', 'Local stack')
                try:
                    self.assertTrue(api_started.wait(1))
                    self.assertTrue(docs_started.wait(1))
                    self.assertEqual(frontend_calls, [])
                    with self.assertRaisesRegex(BridgeError, 'already'):
                        manager.start('demo', 'Local stack')
                finally:
                    release.set()
                deadline = time.monotonic() + 3
                while manager.status('demo')['run']['status'] == 'running' and time.monotonic() < deadline:
                    time.sleep(0.02)
                result = manager.status('demo')['run']
                self.assertEqual(result['services']['docs'], 'ready')
                self.assertEqual(result['services']['frontend'], 'blocked' if fail else 'ready')
                self.assertEqual(frontend_calls, [] if fail else ['frontend'])

    def test_agent_starts_project_repo_before_any_preview_is_running(self):
        manager = self.core.preview_handoffs
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) "
                       "VALUES('fixture','demo','Preview','codex','build','EXECUTING',0,0)")
        manager.grants['fixture'] = 'test-grant'
        data = {'action': 'start', 'task': 'fixture', 'grant': 'test-grant', 'repository': 'frontend'}
        self.core.start_preview = Mock(return_value={'status': 'running'})
        self.assertEqual(manager._agent_command(data), {'status': 'running'})
        self.core.start_preview.assert_called_once_with('demo~frontend')
        with self.assertRaises(BridgeError):
            manager._agent_command(data | {'repository': 'other'})
        with self.core._db() as db:
            db.execute("UPDATE tasks SET mode='plan' WHERE id='fixture'")
        with self.assertRaisesRegex(BridgeError, 'Build turn'):
            manager._agent_command(data)

    def test_same_tab_stays_in_user_control_until_return(self):
        self.core.preview = Mock(return_value={'status': 'running', 'url': 'http://127.0.0.1:3000'})
        manager = self.core.preview_handoffs
        worker = Mock()
        manager.worker_factory = Mock(return_value=worker)
        with self.core._db() as db:
            for task in ('first', 'second'):
                db.execute('INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                           (task, 'demo', '', 'codex', 'build', 'NEEDS_VERIFICATION', 0, 0))
        self.core.append('first', 'message', 'Ready\nPREVIEW_HANDOFF: frontend /checkout')
        seq = self.core._pending_interaction('first', 'preview.handoff')['seq']
        manager.worker_factory.assert_called_once_with('http://127.0.0.1:3000/checkout')
        manager.open('first', seq, 'account-a')
        manager.interact('first', seq, 'account-a', {'kind': 'text', 'text': 'example'})
        manager.open('first', seq, 'account-a')
        with self.assertRaises(BridgeError) as wrong_account:
            manager.interact('first', seq, 'account-b', {'kind': 'frame'})
        self.assertEqual(wrong_account.exception.status, 403)
        with self.assertRaises(BridgeError):
            manager.open('second', seq, 'account-a')
        with self.assertRaises(BridgeError):
            self.core.start_task('demo', 'Continue', task_id='first')
        self.core.start_task = Mock(return_value={'id': 'first'})
        manager.finish('first', seq, 'account-a', True)
        self.assertEqual(self.core.start_task.call_args.kwargs['task_id'], 'first')
        self.assertTrue(self.core.start_task.call_args.kwargs['interaction_resume'])
        self.assertIsNone(manager.tabs['first']['owner'])
        worker.close.assert_not_called()
        manager._expire('first', manager.tabs['first'])
        with self.assertRaises(BridgeError) as expired:
            manager.open('first', seq, 'account-a')
        self.assertEqual(expired.exception.status, 410)
        manager.finish('first', seq, 'account-a', False)
        self.assertIsNone(self.core._pending_interaction('first', 'preview.handoff'))
