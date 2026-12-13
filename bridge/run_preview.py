"""Saved project dev stacks using the existing repository preview processes."""
import http.client
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from urllib.parse import urlsplit

from core import BridgeError


class RunPreview:
    def __init__(self, core):
        self.core = core
        self.runs = {}

    def repositories(self, project):
        return self.core._repository_names(self.core._project(project)) or ['']

    def scope(self, project, repository):
        return self.core.repository_scope(project, repository or None)

    def _profiles(self, project):
        with self.core._db() as db:
            row = db.execute('SELECT profiles FROM run_preview_profiles WHERE project=?', (project,)).fetchone()
        return json.loads(row['profiles']) if row else []

    def _validate(self, project, profiles):
        allowed = set(self.repositories(project))
        if not isinstance(profiles, list) or len(profiles) > 12:
            raise BridgeError('Provide a list of at most 12 profiles')
        names = set()
        for profile in profiles:
            if not isinstance(profile, dict) or profile.keys() != {'name', 'services'}:
                raise BridgeError('Each profile needs a name and services')
            name, services = profile['name'], profile['services']
            if not isinstance(name, str) or not name.strip() or len(name) > 60 or name in names:
                raise BridgeError('Use unique profile names of 1 to 60 characters')
            names.add(name)
            if not isinstance(services, list) or not 1 <= len(services) <= len(allowed):
                raise BridgeError('Select at least one repository per profile')
            graph = {}
            for service in services:
                if not isinstance(service, dict) or service.keys() != {'repository', 'health_path', 'after'}:
                    raise BridgeError('Each service needs a repository, health path and dependencies')
                repo, path, after = (service[k] for k in ('repository', 'health_path', 'after'))
                if not isinstance(repo, str) or repo not in allowed or repo in graph:
                    raise BridgeError('Select each repository at most once')
                if not isinstance(path, str) or not re.fullmatch(r'/(?!/)[a-zA-Z0-9_./~-]{0,180}', path):
                    raise BridgeError('Health checks need a local path such as /health')
                if not isinstance(after, list) or any(not isinstance(ref, str) for ref in after):
                    raise BridgeError('Dependencies must be repository names')
                graph[repo] = set(after)
            if any(ref not in graph for refs in graph.values() for ref in refs):
                raise BridgeError('Dependencies must belong to the same profile')
            remaining = graph.copy()
            while remaining:
                ready = {repo for repo, refs in remaining.items() if not refs}
                if not ready:
                    raise BridgeError('Service dependencies contain a cycle')
                remaining = {repo: refs - ready for repo, refs in remaining.items() if repo not in ready}
        return profiles

    def save(self, project, profiles):
        profiles = self._validate(project, profiles)
        with self.core._db() as db:
            db.execute('INSERT OR REPLACE INTO run_preview_profiles(project,profiles) VALUES(?,?)',
                       (project, json.dumps(profiles)))
        return self.status(project)

    def status(self, project):
        repos = {repo: self.core.preview(self.scope(project, repo)) for repo in self.repositories(project)}
        with self.core.lock:
            run = self.runs.get(project)
            snapshot = {**run, 'services': dict(run['services'])} if run else None
        return {'profiles': self._profiles(project), 'repositories': repos, 'run': snapshot}

    def start(self, project, name):
        profiles = self._validate(project, self._profiles(project))
        profile = next((p for p in profiles if p['name'] == name), None)
        if not profile:
            raise BridgeError('Run profile not found', 404)
        with self.core.lock:
            if self.runs.get(project, {}).get('status') == 'running':
                raise BridgeError('A run profile is already starting', 409)
            run = {'profile': name, 'status': 'running',
                   'services': {s['repository']: 'waiting' for s in profile['services']}}
            self.runs[project] = run
        threading.Thread(target=self._run, args=(project, profile['services'], run), daemon=True).start()
        return {'profile': name, 'status': 'running'}

    def _run(self, project, services, run):
        pending = {service['repository']: service for service in services}
        statuses = run['services']
        try:
            with self.core.project_request(project), ThreadPoolExecutor(max_workers=4) as pool:
                active = {}
                while pending or active:
                    with self.core.lock:
                        # Repeat propagation because a failed dependency can have several levels.
                        while True:
                            blocked = [repo for repo, service in pending.items() if
                                       any(statuses[ref] in {'blocked', 'failed'} for ref in service['after'])]
                            if not blocked:
                                break
                            for repo in blocked:
                                statuses[repo] = 'blocked'
                                del pending[repo]
                        for repo, service in list(pending.items()):
                            if all(statuses[ref] == 'ready' for ref in service['after']):
                                statuses[repo] = 'starting'
                                active[pool.submit(self._start_service, project, repo, service['health_path'])] = repo
                                del pending[repo]
                    if active:
                        done, _ = wait(active, return_when=FIRST_COMPLETED)
                        for work in done:
                            try:
                                work.result()
                                state = 'ready'
                            except Exception:
                                state = 'failed'
                            with self.core.lock:
                                statuses[active.pop(work)] = state
        finally:
            with self.core.lock:
                for repo, state in statuses.items():
                    if state in {'waiting', 'starting'}:
                        statuses[repo] = 'failed'
                run['status'] = 'ready' if all(s == 'ready' for s in statuses.values()) else 'failed'

    def _start_service(self, project, repo, health_path):
        scope = self.scope(project, repo)
        preview = self.core.start_preview(scope)
        port = urlsplit(preview['url']).port
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if self.core.preview(scope)['status'] == 'stopped':
                break
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
            try:
                connection.request('GET', health_path)
                if 200 <= connection.getresponse().status < 300:
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(0.35)
        raise BridgeError('Service did not pass its health check', 503)
