"""Bridge-owned preview tabs with explicit transfer and return of user input."""
import json
import os
from pathlib import Path
import re
import select
import secrets
import socketserver
import shutil
import subprocess
import threading
import time

from core import BridgeError, TERMINAL


PATH_PATTERN = r'/(?!/)[a-zA-Z0-9_./~-]{0,180}'
DIRECTIVE = re.compile(r'PREVIEW_(?:HANDOFF|LINK): ([a-zA-Z0-9][a-zA-Z0-9._-]{0,69}) (' + PATH_PATTERN + r')')


def valid_preview_path(path):
    return (isinstance(path, str) and re.fullmatch(PATH_PATTERN, path) is not None
            and '//' not in path and not any(part in ('.', '..') for part in path.split('/')))


class BrowserWorker:
    def __init__(self, url):
        node = shutil.which('node')
        if not node:
            raise BridgeError('Install Node.js and Playwright on the Bridge for shared Preview', 503)
        module = Path(__file__).with_name('preview_browser.cjs')
        env = {key: os.environ[key] for key in (
            'PATH', 'LANG', 'HOME', 'NODE_PATH', 'PLAYWRIGHT_BROWSERS_PATH',
            'PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH', 'TABLET_PREVIEW_PLAYWRIGHT', 'LD_LIBRARY_PATH',
        ) if key in os.environ}
        if 'NODE_PATH' not in env:
            npm = shutil.which('npm')
            if npm:
                env['NODE_PATH'] = subprocess.run(
                    [npm, 'root', '-g'], capture_output=True, text=True, env=env, timeout=5,
                ).stdout.strip()
        self.process = subprocess.Popen(
            [node, str(module), url], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=env, start_new_session=True,
        )
        try:
            if self._receive(18) != {'ready': True}:
                raise BridgeError('Could not start the shared Preview', 503)
        except Exception:
            self.close()
            raise

    def _receive(self, timeout):
        fd = self.process.stdout.fileno()
        until = time.monotonic() + timeout
        chunks = bytearray()
        while select.select([fd], [], [], max(0, until - time.monotonic()))[0]:
            part = os.read(fd, 65536)
            if not part:
                break
            chunks.extend(part)
            if len(chunks) > 2 * 1024 * 1024:
                break
            if part.endswith(b'\n'):
                return json.loads(chunks)
        raise BridgeError('Shared Preview unavailable. Check Chromium and Playwright 1.48+ on the Bridge.', 503)

    def request(self, input_event):
        try:
            self.process.stdin.write(json.dumps(input_event).encode() + b'\n')
            self.process.stdin.flush()
            result = self._receive(10)
        except (OSError, ValueError, BridgeError):
            self.close()
            raise BridgeError('Shared Preview connection closed', 410) from None
        if result.get('error'):
            raise BridgeError('The browser could not apply that input', 409)
        return result

    def close(self):
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, 15)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.process.pid, 9)
                except ProcessLookupError:
                    pass
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


class PreviewHandoffs:
    def __init__(self, core):
        self.core = core
        self.tabs = {}
        self.lock = threading.RLock()
        self.worker_factory = BrowserWorker
        self.grants = {}
        self.agent_server = None

    def agent_env(self, task_id):
        """Return the task-scoped local capability for its project previews."""
        with self.lock:
            if self.agent_server is None:
                try:
                    self._start_agent_server()
                except (AttributeError, OSError):
                    return None
            grant = self.grants.setdefault(task_id, secrets.token_urlsafe(32))
        return os.environ.copy() | {'TABLET_PREVIEW_SOCKET': '@' + self.agent_server.server_address[1:].decode(),
                                    'TABLET_PREVIEW_TASK': task_id, 'TABLET_PREVIEW_GRANT': grant}

    def release_agent(self, task_id):
        with self.lock:
            self.grants.pop(task_id, None)

    def _start_agent_server(self):
        manager = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(5)
                try:
                    data = json.loads(self.rfile.readline(4096))
                    result = manager._agent_command(data)
                except (ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
                    result = {'error': 'Invalid or unavailable Preview request'}
                except BridgeError as exc:
                    result = {'error': exc.args[0]}
                self.wfile.write(json.dumps(result).encode() + b'\n')

        # Linux abstract sockets are private to this host and disappear with the Bridge.
        server = socketserver.ThreadingUnixStreamServer('\0tablet-preview-' + secrets.token_hex(12), Handler)
        server.daemon_threads = True
        self.agent_server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def _agent_command(self, data):
        task_id, grant = data.get('task'), data.get('grant')
        with self.lock:
            expected = self.grants.get(task_id) if isinstance(task_id, str) else None
            if not expected or not isinstance(grant, str) or not secrets.compare_digest(grant, expected):
                raise BridgeError('Preview access denied', 403)
            task = self.core.task(task_id)
            if task['status'] not in {'PLANNING', 'EXECUTING', 'REPAIRING'}:
                raise BridgeError('Preview requires an active agent turn', 409)
            if self.core._pending_interaction(task_id, 'preview.handoff') is not None:
                raise BridgeError('Wait for the user to return the Preview', 409)
            action = data.get('action')
            if action == 'start':
                if task['mode'] != 'build':
                    raise BridgeError('Starting a dev server requires a Build turn', 409)
                offer = self.offer(task_id, f"PREVIEW_LINK: {data.get('repository')} /")
                if offer is None:
                    raise BridgeError('Select a repository in this project')
                scope = self.core.task_preview_scope(task['project'], task_id, offer['repository'],
                                                     worktree=offer.get('worktree', False))
            else:
                if action == 'open':
                    repo, path = data.get('repository'), data.get('path')
                    offer = self.offer(task_id, f'PREVIEW_HANDOFF: {repo} {path}')
                    if not offer:
                        raise BridgeError('Select a repository and local Preview path')
                    self.prepare(task_id, 0, offer)
                tab = self._running_tab(task_id, self.tabs.get(task_id))
                if not tab or tab['owner'] is not None:
                    raise BridgeError('Open a Preview that the agent can control', 409)
                return tab['worker'].request(self._input(data.get('event', {'kind': 'frame'})))
        preview = self.core.start_preview(scope)
        return {'status': preview['status']}

    def offer(self, task_id, message):
        line = message.rstrip().rsplit('\n', 1)[-1]
        match = DIRECTIVE.fullmatch(line)
        prior = message.rstrip().rsplit('\n', 1)[0] if '\n' in message.rstrip() else ''
        if not match or sum(part.lstrip().startswith('```') for part in prior.splitlines()) % 2:
            return None
        task = self.core.task(task_id)
        repo, path = match.groups()
        repositories = self.core.run_preview.repositories(task['project'])
        repository = '' if repositories == [''] and repo == 'root' else repo
        if repository not in repositories or not valid_preview_path(path):
            return None
        offer = {'repository': repository, 'path': path}
        if not repository and task_id in self.core.active_worktrees:
            offer['worktree'] = True
        return offer

    def _expire(self, task_id, tab):
        with self.lock:
            if self.tabs.get(task_id) is tab:
                self.tabs.pop(task_id)
                tab['worker'].close()

    def close_scope(self, scope):
        with self.lock:
            for task_id, tab in list(self.tabs.items()):
                if tab['scope'] == scope:
                    self._expire(task_id, tab)

    def _running_tab(self, task_id, tab):
        if tab:
            current = self.core.preview(tab['scope'])
            if current.get('status') == 'running' and current['url'] == tab['origin']:
                return tab
            self._expire(task_id, tab)
        return None

    def open(self, task_id, seq, owner):
        with self.lock:
            self._pending(task_id, seq)
            tab = self._running_tab(task_id, self.tabs.get(task_id))
            if not tab or tab['seq'] != seq:
                raise BridgeError('The Preview tab expired or could not start. Dismiss it to send a new instruction.', 410)
            if tab['owner'] not in (None, owner):
                raise BridgeError('Another account controls this Preview tab', 403)
            tab['owner'] = owner
            return {'status': 'user', 'repository': tab['repo']}

    def prepare(self, task_id, seq, offer):
        task = self.core.task(task_id)
        repo, path = offer['repository'], offer['path']
        scope = self.core.task_preview_scope(task['project'], task_id, repo,
                                             worktree=offer.get('worktree', False))
        with self.lock:
            preview = self.core.preview(scope)
            if preview.get('status') != 'running':
                raise BridgeError('Start the repository dev server before sharing its Preview', 409)
            url = preview['url'].rstrip('/') + path
            previous = self.tabs.get(task_id)
            if previous and previous['owner'] is not None:
                raise BridgeError('The user still controls this Preview', 409)
            if previous and previous['scope'] == scope and previous['url'] == url:
                previous['seq'] = seq
                return
            if len(self.tabs) >= 6 and not previous:
                raise BridgeError('Too many shared Preview tabs', 503)
            if previous:
                self._expire(task_id, previous)
            worker = self.worker_factory(url)
            tab = {'seq': seq, 'repo': repo, 'scope': scope, 'owner': None,
                   'url': url, 'origin': preview['url'], 'worker': worker}
            self.tabs[task_id] = tab
            timer = threading.Timer(30 * 60, self._expire, args=(task_id, tab))
            timer.daemon = True
            timer.start()

    def _pending(self, task_id, seq):
        task = self.core.task(task_id)
        event = self.core._pending_interaction(task_id, 'preview.handoff')
        if type(seq) is not int or not event or event['seq'] != seq or task['archived_at'] is not None or task['status'] not in TERMINAL:
            raise BridgeError('This Preview handoff is no longer current', 409)
        return task

    @staticmethod
    def _input(event):
        if not isinstance(event, dict):
            raise BridgeError('Invalid browser input')
        kind = event.get('kind')
        if kind == 'frame' and event.keys() == {'kind'}:
            return event
        if kind in ('tap', 'scroll') and event.keys() == ({'kind', 'x', 'y', 'dy'} if kind == 'scroll' else {'kind', 'x', 'y'}):
            if all(type(event[k]) in (int, float) and 0 <= event[k] <= 1 for k in ('x', 'y')):
                if kind == 'tap' or type(event['dy']) is int and abs(event['dy']) <= 1600:
                    return event
        if kind == 'text' and event.keys() == {'kind', 'text'} and isinstance(event['text'], str) and len(event['text']) <= 512:
            return event
        if kind == 'key' and event.keys() == {'kind', 'key'} and event['key'] in ('Enter', 'Tab', 'Backspace', 'Escape'):
            return event
        raise BridgeError('Invalid browser input')

    def interact(self, task_id, seq, owner, event):
        event = self._input(event)
        with self.lock:
            self._pending(task_id, seq)
            tab = self._running_tab(task_id, self.tabs.get(task_id))
            if not tab or tab['seq'] != seq:
                raise BridgeError('Shared Preview expired', 410)
            if tab['owner'] != owner:
                raise BridgeError('Take control of the shared Preview first', 403)
            try:
                return tab['worker'].request(event)
            except BridgeError as exc:
                if exc.status == 410:
                    self._expire(task_id, tab)
                raise

    def finish(self, task_id, seq, owner, resume):
        with self.lock:
            task = self._pending(task_id, seq)
            tab = self.tabs.get(task_id)
            if tab and tab['owner'] not in (None, owner):
                raise BridgeError('Another account controls this Preview tab', 403)
            if not resume:
                if tab:
                    self._expire(task_id, tab)
                self.core.append(task_id, 'preview.dismissed', 'Preview handoff dismissed.')
                if task['status'] == 'NEEDS_VERIFICATION':
                    self.core.set_status(task_id, 'NEEDS_VERIFICATION', verification='Shared Preview dismissed. Send a new instruction.')
                return self.core.task(task_id)
            tab = self._running_tab(task_id, tab)
            if not tab or tab['seq'] != seq or tab['owner'] != owner:
                raise BridgeError('Take control of the shared Preview before returning it', 409)
            task = self.core.start_task(
                task['project'], 'I returned control of the shared Preview. Continue the conversation with that Preview.',
                task['mode'], task['agent'], task_id=task_id, interaction_resume=True,
            )
            tab['owner'] = None
            return task
