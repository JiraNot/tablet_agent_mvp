import json, os, pathlib, subprocess, sys, tempfile, time, unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from core import HermesMemoryLedger, LocalCore

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.core = LocalCore(self.root / 'work')
        self.core.create_project('project')
        self.bin = self.root / 'bin'; self.bin.mkdir()
        codex = self.bin / 'codex'
        codex.write_text('''#!/usr/bin/env python3
import json,os,pathlib,sys
marker=os.environ['TABLET_AGENT_TEST_LOG']
with open(marker,'a') as f:f.write(json.dumps(sys.argv[1:])+"\\n")
if os.environ.get('TABLET_AGENT_TEST_REPAIR_EDITS') == '1' and 'resume' in sys.argv:
    pathlib.Path('repair.txt').write_text(pathlib.Path(marker).read_text())
print(json.dumps({'type':'thread.started','thread_id':'a-valid-thread-identifier-123456'}))
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'Finished work'}}))
print(json.dumps({'type':'turn.completed'}))
''')
        codex.chmod(0o755)
        npm = self.bin / 'npm'
        npm.write_text('''#!/usr/bin/env python3
import os, pathlib, sys
p=pathlib.Path(os.environ['TABLET_AGENT_NPM_MARKER'])
count=int(p.read_text()) + 1 if p.exists() else 1
p.write_text(str(count))
if count <= int(os.environ.get('TABLET_AGENT_TEST_FAIL_COUNT', '1')) or os.environ.get('TABLET_AGENT_TEST_FAIL_RETRY') == '1':
    print('Build failure: synthetic test')
    sys.exit(1)
print('Build succeeded')
''')
        npm.chmod(0o755)
        if sys.platform == 'win32':
            (self.bin / 'codex.cmd').write_text(f'@echo off\n"{sys.executable}" "{codex}" %*\n')
            (self.bin / 'npm.cmd').write_text(f'@echo off\n"{sys.executable}" "{npm}" %*\n')
        (self.core.workspaces / 'project' / 'package.json').write_text(json.dumps({'scripts':{'build':'echo done'}}))
        self.env = {'PATH': str(self.bin) + os.pathsep + os.environ.get('PATH',''),
                 'TABLET_AGENT_TEST_LOG': str(self.root / 'agent_calls'),
                 'TABLET_AGENT_NPM_MARKER': str(self.root / 'npm_marker')}
    def until_terminal(self,task_id):
        end=time.monotonic()+8
        while time.monotonic()<end:
            status=self.core.task(task_id)['status']
            if status in {'COMPLETED','FAILED','NEEDS_VERIFICATION','PLANNED'}:
                return status
            time.sleep(.04)
        return self.core.task(task_id)['status']
    def test_build_auto_repairs_and_persists_thread(self):
        with patch.dict(os.environ,self.env):
            task=self.core.start_task('project','Implement dashboard','build')
            result=self.until_terminal(task['id'])
        self.assertEqual(result,'COMPLETED',self.core.task(task['id']))
        self.assertEqual(self.core._thread_for_project('project'),'a-valid-thread-identifier-123456')
        events=self.core.events(task['id'])
        self.assertTrue(any(e['message']=='REPAIRING' for e in events))
        calls=[json.loads(t) for t in (self.root/'agent_calls').read_text().splitlines()]
        self.assertEqual(len(calls),2)
        self.assertIn('resume',calls[1])
        memory = HermesMemoryLedger.load_memory(self.core.workspaces / 'project')
        self.assertIn('Verified: npm run build', memory['proven_patterns'])
        self.assertEqual(len(memory['past_fixes']), 1)
        self.assertIn('Repair verified by npm run build', memory['past_fixes'][0])
        self.assertNotIn('Build failure: synthetic test', memory['past_fixes'][0])

    def test_failed_repair_is_not_recorded_as_verified_and_does_not_stage_files(self):
        with patch.dict(os.environ, self.env | {'TABLET_AGENT_TEST_FAIL_RETRY': '1'}), \
                patch.object(self.core, 'create_git_checkpoint') as checkpoint:
            task = self.core.start_task('project', 'Implement dashboard', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'FAILED')
        checkpoint.assert_not_called()
        memory = HermesMemoryLedger.load_memory(self.core.workspaces / 'project')
        self.assertEqual(memory['past_fixes'], [])
        self.assertEqual(memory['proven_patterns'], [])
        self.assertEqual(memory['known_pitfalls'], ['npm run build failed after repair (exit 1)'])
        self.assertEqual(len((self.root / 'agent_calls').read_text().splitlines()), 2)

    def test_build_runs_the_nested_bridge_suite(self):
        project = self.core.workspaces / 'project'
        (project / 'package.json').unlink()
        test_dir = project / 'bridge' / 'tests'
        test_dir.mkdir(parents=True)
        (test_dir / 'test_download.py').write_text(
            'from pathlib import Path\n'
            'from unittest import TestCase\n\n'
            'class DownloadTests(TestCase):\n'
            '    def test_command_runs_from_project_root(self):\n'
            '        self.assertTrue(Path("bridge/tests/test_download.py").exists())\n',
            encoding='utf-8',
        )
        with patch.dict(os.environ, self.env):
            task = self.core.start_task('project', 'Check Files', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'COMPLETED', self.core.task(task['id']))
        verification = self.core.task(task['id'])['verification']
        self.assertIn('-m unittest discover -s bridge/tests -v', verification)
        self.assertIn('Ran 1 test', verification)

    def test_goal_retries_twice_and_passes_the_original_goal_to_repair(self):
        with patch.dict(os.environ, self.env | {'TABLET_AGENT_TEST_FAIL_COUNT': '2', 'TABLET_AGENT_TEST_REPAIR_EDITS': '1'}):
            task = self.core.start_task('project', '/goal Fix dashboard. npm build must pass.', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'COMPLETED', self.core.task(task['id']))
        calls = [json.loads(line) for line in (self.root / 'agent_calls').read_text().splitlines()]
        self.assertEqual(len(calls), 3)
        self.assertIn('Fix dashboard. npm build must pass.', ' '.join(calls[-1]))
        self.assertEqual((self.root / 'npm_marker').read_text(), '3')

    def test_goal_stops_when_the_same_verifier_failure_repeats_without_edits(self):
        with patch.dict(os.environ, self.env | {'TABLET_AGENT_TEST_FAIL_RETRY': '1'}):
            task = self.core.start_task('project', '/goal Fix dashboard', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'FAILED')
        self.assertIn('same failure and no repository changes', self.core.task(task['id'])['error'])
        self.assertEqual((self.root / 'npm_marker').read_text(), '2')

    def test_goal_stops_after_two_repairs_even_when_the_agent_keeps_editing(self):
        with patch.dict(os.environ, self.env | {'TABLET_AGENT_TEST_FAIL_RETRY': '1', 'TABLET_AGENT_TEST_REPAIR_EDITS': '1'}):
            task = self.core.start_task('project', '/goal Fix dashboard', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'FAILED')
        self.assertIn('after 2 repair attempts', self.core.task(task['id'])['error'])
        self.assertEqual((self.root / 'npm_marker').read_text(), '3')

    def test_goal_verifies_a_clean_checkout_even_when_the_agent_makes_no_edits(self):
        project = self.core.workspaces / 'project'
        subprocess.run(['git', 'add', '--', 'package.json'], cwd=project, check=True)
        subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '-qm', 'Fixture'], cwd=project, check=True)
        with patch.dict(os.environ, self.env | {'TABLET_AGENT_TEST_FAIL_COUNT': '0'}):
            task = self.core.start_task('project', '/goal Verify the existing build', 'build')
            self.assertEqual(self.until_terminal(task['id']), 'COMPLETED')
        self.assertEqual((self.root / 'npm_marker').read_text(), '1')
        self.assertIn('Verified: npm run build', self.core.task(task['id'])['verification'])
    def test_followup_reuses_session_id(self):
        with patch.dict(os.environ,self.env):
            first=self.core.start_task('project','First plan','plan')
            self.assertEqual(self.until_terminal(first['id']),'PLANNED')
            second=self.core.start_task('project','Second plan','plan')
            self.assertEqual(self.until_terminal(second['id']),'PLANNED')
        calls=[json.loads(t) for t in (self.root/'agent_calls').read_text().splitlines()]
        self.assertNotIn('resume',calls[0])
        self.assertIn('resume',calls[1])

    def test_followup_in_same_task_appends_user_turn_and_keeps_task_id(self):
        with patch.dict(os.environ,self.env):
            first=self.core.start_task('project','First plan','plan')
            self.assertEqual(self.until_terminal(first['id']),'PLANNED')
            continued=self.core.start_task('project','Follow-up question','plan',task_id=first['id'])
            self.assertEqual(continued['id'],first['id'])
            self.assertEqual(self.until_terminal(first['id']),'PLANNED')
            tasks=self.core.tasks('project')
            self.assertEqual(len(tasks),1)
            self.assertEqual(tasks[0]['prompt'],'First plan')
            events=self.core.events_page(first['id'],0)['events']
            user_events=[e for e in events if e['kind']=='user']
            self.assertEqual(len(user_events),1)
            self.assertEqual(user_events[0]['message'],'Follow-up question')

if __name__=='__main__':unittest.main()
