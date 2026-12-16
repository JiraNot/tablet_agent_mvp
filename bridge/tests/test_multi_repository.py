import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import BridgeError, LocalCore, TERMINAL
from server import create_server


@unittest.skipUnless(shutil.which('git'), 'requires git')
class MultiRepositoryTests(unittest.TestCase):
    folders = ('frontend', 'api', 'shared')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.core = LocalCore(self.root / 'data')
        self.sources = {}
        for folder in self.folders:
            source = self.root / folder
            source.mkdir()
            (source / 'index.html').write_text(folder, encoding='utf-8')
            if folder != 'shared':
                (source / 'test_smoke.py').write_text(
                    'import unittest\n\nclass Smoke(unittest.TestCase):\n'
                    '    def test_smoke(self):\n        self.assertTrue(True)\n',
                    encoding='utf-8',
                )
            self.git(source, 'init', '-q')
            self.git(source, 'add', '.')
            self.git(source, 'commit', '-qm', 'Initial')
            self.sources[f'https://github.com/example/{folder}.git'] = source
        self.entries = [{'folder': folder, 'git_url': f'example/{folder}'} for folder in self.folders]

    @staticmethod
    def git(cwd, *args):
        return subprocess.run(
            ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args],
            cwd=cwd, capture_output=True, check=True, text=True,
        ).stdout.strip()

    def local_clones(self, failing=None):
        run = subprocess.run

        def clone(args, *positional, **kwargs):
            if args[:2] == ['git', 'clone']:
                url, target = args[-2:]
                if url == failing:
                    Path(target).mkdir()
                    return subprocess.CompletedProcess(args, 1, '', 'simulated clone failure')
                args = ['git', 'clone', '--', str(self.sources[url]), target]
            return run(args, *positional, **kwargs)

        return patch('core.subprocess.run', side_effect=clone)

    def start_server(self):
        server, self.core = create_server(self.core.home, 0)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}'

    def request(self, path, method='GET', body=None):
        headers = {'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'}
        data = json.dumps(body).encode() if body is not None else None
        with urlopen(Request(self.url + path, data, headers, method=method), timeout=20) as response:
            return response.read()

    def existing_checkouts(self):
        for folder, source in zip(self.folders, self.sources.values()):
            source.rename(self.core.workspaces / folder)

    def test_preview_card_opens_nested_repository_path_with_session(self):
        self.start_server()
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        repo = self.core.repository_scope('shop', 'frontend')
        frontend = self.core.workspaces / 'shop' / 'frontend'
        page = frontend / 'templates' / 'buildnow'
        page.mkdir(parents=True)
        (page / 'index.html').write_text('Buildnow test page')
        (frontend / 'details.html').write_text('Details test page')
        asset = frontend / '_next'
        asset.mkdir()
        (asset / 'fixture.css').write_text('body { color: blue; }')
        self.core.start_preview(repo)
        self.addCleanup(self.core.stop_preview, repo)
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) "
                       "VALUES('preview-task','shop','Open preview','codex','build','COMPLETED',0,0)")
        self.core.append('preview-task', 'message', 'Ready\nPREVIEW_LINK: frontend /templates/buildnow/')
        self.core.append('preview-task', 'message', 'Rejected\nPREVIEW_LINK: frontend /../outside')
        self.core.append('preview-task', 'message', 'Rejected\nPREVIEW_LINK: outside /templates/buildnow/')
        cards = [event for event in self.core.events('preview-task') if event['kind'] == 'preview.link']
        self.assertEqual(len(cards), 1)
        url = json.loads(self.request('/v1/tasks/preview-task/preview-link?seq=' + str(cards[0]['seq'])))['url']
        self.assertEqual(url, '/preview/shop~frontend/templates/buildnow/')
        endpoint = '/v1/tasks/preview-task/preview-link?seq=' + str(cards[0]['seq'])
        resumed = json.loads(self.request(endpoint + '&path=%2Fdetails.html'))['url']
        self.assertEqual(resumed, '/preview/shop~frontend/details.html')
        with self.assertRaises(HTTPError) as blocked:
            self.request(endpoint + '&path=%2F..%2Foutside')
        blocked.exception.close()
        self.assertEqual(blocked.exception.code, 400)
        with self.assertRaises(HTTPError) as e:
            urlopen(self.url + url, timeout=4)
        with e.exception as response:
            self.assertEqual(response.code, 401)
        request = Request(self.url + url, headers={'Authorization': 'Bearer ' + self.core.token})
        with urlopen(request, timeout=4) as response:
            document = response.read()
            self.assertIn(b'Buildnow test page', document)
            self.assertNotIn(b'omnidev-preview-reload', document)
            cookies = '; '.join(value.split(';', 1)[0] for value in response.headers.get_all('Set-Cookie'))
        frame = Request(self.url + url, headers={'Cookie': cookies, 'Sec-Fetch-Dest': 'iframe'})
        with urlopen(frame, timeout=4) as response:
            document = response.read()
            self.assertIn(b'Buildnow test page', document)
            self.assertIn(b'omnidev-preview-reload', document)
        asset_request = Request(self.url + '/_next/fixture.css', headers={'Cookie': cookies})
        with urlopen(asset_request, timeout=4) as response:
            self.assertEqual(response.read(), b'body { color: blue; }')
        self.assertIsNone(self.core._pending_interaction('preview-task', 'preview.handoff'))

    def test_group_preserves_checkouts_and_scopes_files_and_git(self):
        self.start_server()
        self.existing_checkouts()
        source = self.core.workspaces / 'frontend'
        self.git(source, 'checkout', '-qb', 'local-work')
        head = self.git(source, 'rev-parse', 'HEAD')
        (source / 'index.html').write_text('staged change')
        self.git(source, 'add', 'index.html')
        (source / 'index.html').write_text('unstaged change')
        (source / 'draft.txt').write_text('untracked')
        status = self.git(source, 'status', '--porcelain')
        result = json.loads(self.request('/v1/projects/group', 'POST', {'name': 'shop', 'projects': self.folders}))
        self.assertEqual(result['repositories'], list(self.folders))
        projects = json.loads(self.request('/v1/projects'))['projects']
        self.assertEqual([project['name'] for project in projects], ['shop'])
        moved = self.core.workspaces / 'shop' / 'frontend'
        self.assertEqual(self.git(moved, 'status', '--porcelain'), status)
        self.assertEqual(self.git(moved, 'rev-parse', 'HEAD'), head)
        self.assertEqual(self.git(moved, 'branch', '--show-current'), 'local-work')
        base = '/v1/projects/shop'
        self.assertEqual(json.loads(self.request(base + '/file?path=frontend%2Fdraft.txt'))['content'], 'untracked')
        self.assertTrue(json.loads(self.request(base + '/repos/api/git/status'))['clean'])
        with patch.object(self.core, 'terminal_start', return_value={'running': True}) as terminal_start:
            self.request(base + '/repos/shared/terminal/start', 'POST', {})
            self.assertEqual(str(terminal_start.call_args.args[0]), 'shop~shared')
        self.addCleanup(self.core.stop_preview, self.core.repository_scope('shop', 'api'))
        self.request(base + '/repos/api/preview/start', 'POST', {})
        self.assertEqual(self.request('/preview/shop~api/'), b'api')

    def test_tracking_status_is_scoped_to_each_repository(self):
        self.start_server()
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        frontend = self.core.workspaces / 'shop' / 'frontend'
        remote = self.root / 'frontend-remote.git'
        self.git(frontend, 'init', '--bare', str(remote))
        self.git(frontend, 'remote', 'add', 'origin', str(remote))
        self.git(frontend, 'push', '-u', 'origin', 'HEAD')
        self.git(frontend, 'commit', '--allow-empty', '-qm', 'Ahead only in frontend')

        statuses = [
            json.loads(self.request(f'/v1/projects/shop/repos/{name}/git/status'))
            for name in ('frontend', 'api')
        ]
        self.assertEqual([status['ahead'] for status in statuses], [1, None])
        self.assertEqual([status['can_push_to_upstream'] for status in statuses], [True, False])

    def test_group_rejects_busy_invalid_and_unauthenticated_requests(self):
        self.start_server()
        self.existing_checkouts()
        endpoint = '/v1/projects/group'
        request = {'name': 'shop', 'projects': self.folders}
        with self.assertRaises(HTTPError) as caught:
            urlopen(Request(self.url + endpoint, json.dumps(request).encode(), method='POST'), timeout=5)
        self.assertEqual(caught.exception.code, 401)
        caught.exception.close()
        with self.core.project_request('frontend'):
            with self.assertRaises(HTTPError) as caught:
                self.request(endpoint, 'POST', request)
            self.assertEqual(caught.exception.code, 409)
            caught.exception.close()
        for names in (['../frontend', 'api'], ['frontend', 'frontend']):
            with self.assertRaises(BridgeError):
                self.core.group_projects('shop', names)
        alias = self.core.workspaces / 'alias'
        alias.symlink_to(self.core.workspaces / 'frontend', target_is_directory=True)
        with self.assertRaises(BridgeError):
            self.core.group_projects('shop', ['alias', 'api'])
        with patch.object(self.core, '_worker'):
            self.core.start_task('frontend', 'Inspect repository', 'plan')
        with self.assertRaises(BridgeError):
            self.core.group_projects('shop', list(self.folders))
        self.assertFalse((self.core.workspaces / 'shop').exists())

    def test_group_rolls_back_failed_move_and_recovers_on_restart(self):
        self.existing_checkouts()
        rename = Path.rename

        def fail_second_move(path, target):
            if path == self.core.workspaces / 'api':
                raise OSError('simulated rename failure')
            return rename(path, target)

        with patch.object(Path, 'rename', fail_second_move):
            with self.assertRaises(BridgeError):
                self.core.group_projects('shop', list(self.folders))
        self.assertEqual(sorted(p.name for p in self.core.workspaces.iterdir()), sorted(self.folders))

        stage = self.core.workspaces / '.group-test'
        pending = stage / 'workspace'
        pending.mkdir(parents=True)
        (pending / '.tablet-agent-repositories.json').write_text(json.dumps(self.folders))
        rename(self.core.workspaces / 'frontend', pending / 'frontend')
        LocalCore(self.core.home)
        self.assertEqual(sorted(p.name for p in self.core.workspaces.iterdir()), sorted(self.folders))

    def test_clone_list_files_and_scope_git_preview_and_terminal(self):
        self.start_server()
        with self.local_clones():
            result = json.loads(self.request('/v1/projects', 'POST', {'name': 'shop', 'repositories': self.entries}))
        self.assertEqual(result['repositories'], list(self.folders))
        self.assertEqual(json.loads(self.request('/v1/projects'))['projects'][0]['repositories'], list(self.folders))
        self.assertEqual({item['name'] for item in json.loads(self.request('/v1/projects/shop/files'))['files']}, set(self.folders))

        base = '/v1/projects/shop'
        for folder in ('frontend', 'api'):
            self.request(f'{base}/file?path={folder}%2Findex.html', 'PUT', {'content': f'changed {folder}'})
        for bad_path, status in (('/git/status', 400), ('/repos/missing/git/status', 404),
                                 ('/repos/%2E%2E%2Fapi/git/status', 404), ('/repos/api/file?path=index.html', 404)):
            with self.assertRaises(HTTPError) as caught:
                self.request(base + bad_path)
            self.assertEqual(caught.exception.code, status)
            caught.exception.close()
        self.request(f'{base}/repos/frontend/git/checkout', 'POST', {'branch': 'frontend-only', 'create': True})
        self.request(f'{base}/repos/frontend/git/commit', 'POST', {'message': 'Frontend only'})
        self.assertTrue(json.loads(self.request(f'{base}/repos/frontend/git/status'))['clean'])
        self.assertFalse(json.loads(self.request(f'{base}/repos/api/git/status'))['clean'])
        self.request(f'{base}/repos/api/git/rollback', 'POST', {'sha': 'HEAD'})
        self.assertEqual(json.loads(self.request(f'{base}/file?path=api%2Findex.html'))['content'], 'api')

        with patch.object(self.core, 'terminal_start', return_value={'running': True}) as terminal_start:
            self.request(f'{base}/repos/shared/terminal/start', 'POST', {})
            self.assertEqual(self.core._project(terminal_start.call_args.args[0]).name, 'shared')

        for folder in ('frontend', 'api'):
            self.addCleanup(self.core.stop_preview, self.core.repository_scope('shop', folder))
            self.request(f'{base}/repos/{folder}/preview/start', 'POST', {})
        self.assertEqual(self.request('/preview/shop~frontend/'), b'changed frontend')
        self.assertEqual(self.request('/preview/shop~api/'), b'api')
        self.request(f'{base}/repos/frontend/preview/stop', 'POST', {})
        self.assertEqual(self.request('/preview/shop~api/'), b'api')

    def test_failed_clone_and_invalid_names_do_not_publish_project(self):
        with self.assertRaisesRegex(BridgeError, 'Invalid repository folder'):
            self.core.create_project('shop', repositories=[self.entries[0], {'folder': '../elsewhere', 'git_url': 'example/api'}])
        with self.assertRaisesRegex(BridgeError, 'must be unique'):
            self.core.create_project('shop', repositories=[self.entries[0], {'folder': 'FRONTEND', 'git_url': 'example/api'}])
        with self.local_clones(failing='https://github.com/example/api.git'):
            with self.assertRaisesRegex(BridgeError, 'Clone failed'):
                self.core.create_project('shop', repositories=self.entries)
        self.assertEqual(list(self.core.workspaces.iterdir()), [])
        with self.local_clones():
            self.assertEqual(self.core.create_project('shop', repositories=self.entries)['repositories'], list(self.folders))
        self.core.create_project('legacy')
        self.assertTrue(self.core.git_status('legacy')['is_git'])
        reopened = LocalCore(self.core.home)
        listing = {item['name']: item for item in reopened.projects()}
        self.assertEqual(listing['shop']['repositories'], list(self.folders))
        frontend = reopened.workspaces / 'shop' / 'frontend'
        frontend.rename(frontend.with_name('moved'))
        try:
            frontend.symlink_to(reopened.workspaces / 'legacy', target_is_directory=True)
        except OSError:
            self.skipTest('Creating directory symlinks is unavailable')
        with self.assertRaisesRegex(BridgeError, 'unavailable'):
            reopened.repository_scope('shop', 'frontend')

    def wait_for_task(self, task_id):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = self.core.task(task_id)
            if result['status'] in TERMINAL:
                # The terminal status is persisted before the worker finishes
                # worktree cleanup and queue bookkeeping in SQLite.
                for worker in threading.enumerate():
                    if worker.name == f'task-{task_id[:8]}':
                        worker.join(timeout=max(0, deadline - time.monotonic()))
                        self.assertFalse(worker.is_alive(), 'Task worker did not finish cleanup')
                return result
            time.sleep(0.025)
        self.fail('Task did not reach a terminal state')

    def test_one_build_verifies_each_changed_repository_including_dirty_files(self):
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        root = self.core.workspaces / 'shop'
        (root / 'frontend' / 'index.html').write_text('already dirty', encoding='utf-8')
        verifier_folders = []
        adapter = self.core.adapters['codex']
        run = self.core._run

        def simulate(task, cmd, cwd, timeout, phase):
            if phase == 'verify':
                verifier_folders.append(cwd.name)
                return run(task, cmd, cwd, timeout, phase)
            self.assertEqual(cwd, root)
            files = ('frontend', 'api') if 'verify two' in cmd[-1] else ('api', 'shared')
            for folder in files:
                (cwd / folder / 'index.html').write_text('edited by task ' + task, encoding='utf-8')
            return 0, 'Simulated cross-repository change'

        with patch.object(adapter, 'is_available', return_value=True), patch.object(self.core, '_run', side_effect=simulate):
            first = self.core.start_task('shop', 'verify two')
            passed = self.wait_for_task(first['id'])
            self.assertEqual(passed['status'], 'COMPLETED', passed['error'])
            self.assertEqual(verifier_folders, ['frontend', 'api'])
            self.assertIn('frontend:', passed['verification'])
            self.assertIn('api:', passed['verification'])
            second = self.core.start_task('shop', 'include shared', task_id=first['id'])
            missing = self.wait_for_task(second['id'])
            self.assertEqual(missing['status'], 'NEEDS_VERIFICATION', missing['error'])
            self.assertIn('shared: Add a build or test script', missing['verification'])
            self.assertEqual(verifier_folders, ['frontend', 'api', 'api'])
            self.assertEqual(len(self.core.tasks('shop')), 1)

    def test_chat_opens_preview_without_agent_and_uses_requested_repo(self):
        self.start_server()
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        page = self.core.workspaces / 'shop' / 'frontend' / 'templates' / 'buildnow'
        page.mkdir(parents=True)
        (page / 'index.html').write_text('Buildnow test page')
        with patch.object(self.core.adapters['codex'], 'is_available', return_value=False):
            result = json.loads(self.request('/v1/tasks', 'POST', {
                'project': 'shop', 'mode': 'build', 'prompt': 'พรีวิวเว็บให้ดู',
                'preview_repository': 'frontend',
            }))
            self.addCleanup(self.core.stop_preview, self.core.repository_scope('shop', 'frontend'))
            finished = self.wait_for_task(result['id'])
            self.assertEqual(finished['status'], 'COMPLETED', finished['error'])
            links = [json.loads(e['message']) for e in self.core.events(result['id']) if e['kind'] == 'preview.link']
            self.assertEqual(links, [{'repository': 'frontend', 'path': '/'}])
            self.assertFalse(any(e['kind'] == 'preview.handoff' for e in self.core.events(result['id'])))
            followup = self.core.start_task('shop', '/preview frontend /templates/buildnow', 'plan',
                                            task_id=result['id'], preview_repository='api')
            self.assertEqual(self.wait_for_task(followup['id'])['status'], 'COMPLETED')
            links = [json.loads(e['message']) for e in self.core.events(followup['id']) if e['kind'] == 'preview.link']
            self.assertEqual(links[-1], {'repository': 'frontend', 'path': '/templates/buildnow'})
            self.assertEqual(self.core.preview(self.core.repository_scope('shop', 'api'))['status'], 'stopped')
            missing = self.core.start_task('shop', '/preview frontend /missing', 'plan',
                                          task_id=result['id'], preview_repository='api')
            failed = self.wait_for_task(missing['id'])
            self.assertEqual(failed['status'], 'FAILED')
            self.assertIn('HTTP 404', failed['error'])
            self.assertTrue(any(e['kind'] == 'error' and 'HTTP 404' in e['message']
                                for e in self.core.events(missing['id'])))
            self.assertEqual(len([e for e in self.core.events(missing['id']) if e['kind'] == 'preview.link']), len(links))

    def test_queued_chat_preview_keeps_repository_selected_at_submission(self):
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        began = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def run(*args, **kwargs):
            began.set()
            release.wait(timeout=5)
            return 0, 'Fixture turn'

        with patch.object(self.core.adapters['codex'], 'is_available', return_value=True), \
                patch.object(self.core, '_run', side_effect=run), \
                patch.object(self.core, 'check_preview_path'), \
                patch.object(self.core, 'start_preview', return_value={'status': 'running', 'url': 'http://127.0.0.1:39999'}) as start:
            first = self.core.start_task('shop', 'fixture build')
            try:
                self.assertTrue(began.wait(timeout=3))
                queued = self.core.start_task('shop', 'เปิดหน้าเวบพรีวิวให้ดู', task_id=first['id'],
                                              preview_repository='api', queue_if_busy=True)
                self.assertTrue(queued['queued'])
            finally:
                release.set()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                links = [json.loads(e['message']) for e in self.core.events(first['id']) if e['kind'] == 'preview.link']
                if links:
                    break
                time.sleep(0.025)
            self.assertEqual(links, [{'repository': 'api', 'path': '/'}])
            self.assertEqual(self.wait_for_task(first['id'])['status'], 'COMPLETED')
            start.assert_called_once_with('shop~api')

    def test_chat_preview_only_plan_leaves_stopped_server_untouched(self):
        self.existing_checkouts()
        self.core.group_projects('shop', list(self.folders))
        with patch.object(self.core, 'start_preview') as start:
            result = self.core.start_task('shop', 'open the preview', 'plan', preview_repository='api')
            finished = self.wait_for_task(result['id'])
            self.assertEqual(finished['status'], 'PLANNED')
            self.assertIn('Switch to Build', finished['result'])
            start.assert_not_called()
        self.assertIsNone(self.core._chat_preview_request('เปิดเว็บพรีวิวไม่ได้ ช่วยแก้ให้หน่อย'))
        self.assertIsNone(self.core._chat_preview_request('เปิดหน้าเว็บพรีวิว แล้วแก้หน้าเว็บ'))
        self.assertEqual(self.core._chat_preview_request('ช่วยพรีวิวเว็บที่ทำให้ดูหน่อย'), ('', '/'))

    def test_writing_tasks_share_one_project_queue(self):
        with self.local_clones():
            self.core.create_project('shop', repositories=self.entries)
        first_started = threading.Event()
        release_first = threading.Event()
        self.addCleanup(release_first.set)
        starts = []

        def simulate(task, cmd, cwd, timeout, phase):
            starts.append(task)
            if len(starts) == 1:
                first_started.set()
                release_first.wait(timeout=5)
            return 0, 'Simulated agent'

        adapter = self.core.adapters['codex']
        with patch.object(adapter, 'is_available', return_value=True), patch.object(self.core, '_run', side_effect=simulate):
            first = self.core.start_task('shop', 'first build')
            self.assertTrue(first_started.wait(timeout=5))
            second = self.core.start_task('shop', 'second build')
            self.assertEqual(second['status'], 'QUEUED')
            self.assertEqual(starts, [first['id']])
            release_first.set()
            self.wait_for_task(second['id'])
            self.assertEqual(starts, [first['id'], second['id']])
