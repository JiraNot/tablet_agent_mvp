import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.core import BridgeError, LocalCore


class QueueAndWorktreeTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.tmp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.core = LocalCore(self.root / 'home')
        self.core.create_project('queue_proj')

    @patch('bridge.core.LocalCore._worker')
    def test_task_queue_fifo_execution(self, mock_worker):
        # Only writing tasks contend for the project queue.
        t1 = self.core.start_task('queue_proj', 'Task 1 in progress', 'build', agent='codex')
        self.core.set_status(t1['id'], 'EXECUTING')

        t2 = self.core.start_task('queue_proj', 'Task 2 waiting in queue', 'build', agent='codex')
        self.assertEqual(t2['status'], 'QUEUED')
        self.assertIn('queue_proj', self.core.task_queues)
        self.assertEqual(len(self.core.task_queues['queue_proj']), 1)

        # Complete task 1
        self.core.set_status(t1['id'], 'COMPLETED')
        self.core._dispatch_next_queued_task('queue_proj')

        # Task 2 should now be dispatched and queue empty
        self.assertNotIn('queue_proj', self.core.task_queues)

    def test_git_worktree_lifecycle(self):
        if not shutil.which('git'):
            self.skipTest('git not available')
        proj = 'queue_proj'
        task_id = 'test-wt-001'
        wt_dir = self.core.create_worktree(proj, task_id)
        self.assertTrue(wt_dir.is_dir())
        self.assertIn(task_id, self.core.active_worktrees)

        # Cleanup
        self.core.cleanup_worktree(proj, task_id)
        self.assertNotIn(task_id, self.core.active_worktrees)
        self.assertFalse(wt_dir.exists())

    def test_chat_queue_runs_in_order_in_the_same_conversation(self):
        entered = threading.Event()
        release = threading.Event()
        seen = []

        def run(task_id, cmd, *args, **kwargs):
            seen.append((task_id, cmd[-1]))
            if len(seen) == 1:
                entered.set()
                self.assertTrue(release.wait(5))
            self.core.append(task_id, 'message', 'Fixture response')
            return 0, 'Fixture response'

        self.addCleanup(release.set)
        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run):
            tid = self.core.start_task('queue_proj', 'First turn', 'plan')['id']
            self.assertTrue(entered.wait(3))
            with self.assertRaises(BridgeError):
                self.core.start_task('queue_proj', 'No opt-in', 'plan', task_id=tid)
            for count, message in enumerate(('Second turn', 'Third turn'), 1):
                task = self.core.start_task('queue_proj', message, 'plan', task_id=tid, queue_if_busy=True)
                self.assertTrue(task['queued'])
                self.assertEqual(task['queued_count'], count)
            self.assertEqual(len(seen), 1)
            release.set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if len(seen) == 3 and self.core.task(tid)['status'] == 'PLANNED':
                    break
                time.sleep(0.01)
            self.assertEqual([ident for ident, _ in seen], [tid, tid, tid])
            self.assertEqual([e['message'] for e in self.core.events(tid) if e['kind'] == 'user'],
                             ['Second turn', 'Third turn'])
            self.assertEqual(self.core.task(tid)['queued_count'], 0)

    def test_failed_turn_continues_fifo_with_edited_text(self):
        entered = threading.Event()
        release = threading.Event()
        seen = []

        def run(task_id, cmd, *args, **kwargs):
            seen.append(cmd[-1])
            if len(seen) == 1:
                entered.set()
                self.assertTrue(release.wait(5))
                return 1, 'Fixture failure'
            return 0, 'Fixture response'

        self.addCleanup(release.set)
        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run):
            tid = self.core.start_task('queue_proj', 'First turn', 'plan')['id']
            self.assertTrue(entered.wait(3))
            for prompt in ('Queued draft', 'Last queued turn'):
                self.core.start_task('queue_proj', prompt, 'plan', task_id=tid, queue_if_busy=True)
            items = self.core.chat_queue(tid)['items']
            with self.assertRaises(BridgeError):
                self.core.steer_chat_queue(tid, items[0]['id'])
            self.core.edit_chat_queue(tid, items[0]['id'], 'Edited draft')
            self.assertEqual([row['id'] for row in self.core.chat_queue(tid)['items']], [row['id'] for row in items])
            release.set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if len(seen) == 3 and tid not in self.core.chat_workers:
                    break
                time.sleep(0.01)
            self.assertEqual([e['message'] for e in self.core.events(tid) if e['kind'] == 'user'],
                             ['Edited draft', 'Last queued turn'])
            self.assertEqual(self.core.task(tid)['status'], 'PLANNED')

    @patch('bridge.core.LocalCore._worker')
    def test_chat_queue_survives_restart_without_launching_and_can_be_cleared(self, worker):
        tid = self.core.start_task('queue_proj', 'Original', 'plan')['id']
        self.core.start_task('queue_proj', 'Waiting', 'plan', task_id=tid, queue_if_busy=True)
        self.core.create_project('other')
        with self.assertRaises(BridgeError):
            self.core.start_task('other', 'Wrong project', 'plan', task_id=tid, queue_if_busy=True)
        recovered = LocalCore(self.root / 'home')
        recovered._dispatch_chat_queue('queue_proj')
        self.assertEqual(recovered.task(tid)['status'], 'INTERRUPTED')
        self.assertEqual(recovered.task(tid)['queued_count'], 1)
        self.assertEqual(recovered.clear_chat_queue(tid)['queued_count'], 0)
        worker.assert_called_once()

    @patch('bridge.core.LocalCore._worker')
    def test_run_next_resumes_oldest_item_after_restart(self, worker):
        tid = self.core.start_task('queue_proj', 'Original', 'plan')['id']
        self.core.start_task('queue_proj', 'First queued', 'plan', task_id=tid, queue_if_busy=True)
        self.core.start_task('queue_proj', 'Second queued', 'plan', task_id=tid, queue_if_busy=True)
        recovered = LocalCore(self.root / 'home')
        self.assertTrue(recovered.chat_queue(tid)['can_run'])
        result = recovered.run_chat_queue(tid)
        self.assertEqual(result['status'], 'QUEUED')
        self.assertEqual([row['prompt'] for row in recovered.chat_queue(tid)['items']], ['Second queued'])
        self.assertEqual([e['message'] for e in recovered.events(tid) if e['kind'] == 'user'], ['First queued'])


if __name__ == '__main__':
    unittest.main()
