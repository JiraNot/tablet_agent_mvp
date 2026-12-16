#!/usr/bin/env python3
"""HTTP API bound exclusively to Android loopback. No third-party Python packages."""
from __future__ import annotations
import hashlib
import hmac
from html import escape
import json
import os
import secrets
import sys
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError as UrlHTTPError
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import Request as UrlRequest, build_opener

sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import LocalCore, BridgeError, HermesMemoryLedger, WorktreePreviewScope
from preview_handoff import valid_preview_path
from oidc import NoRedirect, OIDCConfig, SECRET_RE, WorkspaceAuth, digest, https_url
from pairing import PAIR_TTL, PairingAuth, PairingConfig
from github_app import GitHubInstallation

WEBUI_DIR = Path(__file__).resolve().parent / 'webui'
PREVIEW_CONTROLS = (WEBUI_DIR / 'preview-controls.js').read_text(encoding='utf-8')
WEBUI_MIME = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.json': 'application/json; charset=utf-8',
}

class Handler(BaseHTTPRequestHandler):
    core: LocalCore
    account_auth = None
    android_fingerprints = ()
    github_app = None
    preview_origin = ''
    server_version = 'TabletAgentBridge/0.1'

    def log_message(self, format, *args):
        # Avoid logging URL parameters or secrets from client requests.
        pass

    def reply(self, code: int, obj, *, cookie=''):
        payload=json.dumps(obj,ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _session_cookie_value(self) -> str:
        return hmac.new(self.core.token.encode('utf-8'), b'omnidev-preview', hashlib.sha256).hexdigest()

    def _cookie_value(self, name: str) -> str:
        raw_cookie = self.headers.get('Cookie', '')
        if not raw_cookie:
            return ''
        c = SimpleCookie()
        try:
            c.load(raw_cookie)
            morsel = c.get(name)
            return morsel.value if morsel else ''
        except Exception:
            return ''

    def _has_valid_auth(self) -> bool:
        if self.account_auth:
            return self._account_session() is not None
        bearer = self.headers.get('Authorization', '')
        if secrets.compare_digest(bearer, 'Bearer ' + self.core.token):
            return True
        sess = self._cookie_value('omnidev_session')
        return bool(sess and secrets.compare_digest(sess, self._cookie_value_expected()))

    def _account_session(self):
        bearer = self.headers.get('Authorization', '')
        if bearer.startswith('Bearer '):
            session = self.account_auth.session(bearer[7:], 'android')
            if session:
                return session
        session = self.account_auth.session(self._cookie_value('__Host-omnidev'), 'web')
        if session and self.command not in {'GET', 'HEAD'} and self.headers.get('Origin') != self.account_auth.config.origin:
            raise BridgeError('Request origin is not allowed', 403)
        return session

    @staticmethod
    def _auth_cookie(name, value, max_age):
        return f'{name}={value}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={max_age}'

    def _auth_redirect(self, url, *cookies):
        self.send_response(303)
        self.send_header('Location', url)
        for cookie in cookies:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def _account_route(self, path, seg):
        auth = self.account_auth
        method = self.command
        q = parse_qs(path.query)
        if seg == ['v1', 'auth', 'status'] and method == 'GET':
            session = self._account_session() if auth else None
            return self.reply(200, {'mode': auth.config.mode if auth else 'device',
                                    'authenticated': bool(session) if auth else self._has_valid_auth(),
                                    'github_app': bool(self.github_app) and not self.core.github_pat_repositories,
                                    'github_pat': bool(self.core.github_pat_repositories),
                                    'account_id': digest(session['issuer'] + '\0' + session['subject']) if session else None})
        if not auth:
            raise BridgeError('Account login is not configured', 404)
        if seg == ['v1', 'auth', 'pairing', 'redeem'] and method == 'POST' and isinstance(auth, PairingAuth):
            obj = self._body(max_bytes=2048)
            client = obj.get('client')
            origin = self.headers.get('Origin')
            if (client == 'web' or origin is not None) and origin != auth.config.origin:
                raise BridgeError('Request origin is not allowed', 403)
            session_token = auth.redeem(obj.get('code'), client)
            if client == 'web':
                cookie = self._auth_cookie('__Host-omnidev', session_token, auth.session_ttl)
                return self.reply(200, {'ok': True}, cookie=cookie)
            return self.reply(200, {'session': session_token})
        if isinstance(auth, PairingAuth) and (seg[:1] == ['auth'] or seg[:3] == ['v1', 'auth', 'android']):
            raise BridgeError('This workspace uses a pairing code', 404)
        if seg == ['.well-known', 'assetlinks.json'] and method == 'GET' and self.android_fingerprints:
            return self.reply(200, [{'relation': ['delegate_permission/common.handle_all_urls'], 'target': {
                'namespace': 'android_app', 'package_name': 'com.tabletagent.local',
                'sha256_cert_fingerprints': list(self.android_fingerprints),
            }}])
        if seg == ['v1', 'auth', 'android', 'start'] and method == 'POST':
            return self.reply(200, {'authorization_url': auth.prepare_android(self._body().get('challenge'))})
        if seg == ['v1', 'auth', 'android', 'exchange'] and method == 'POST':
            obj = self._body()
            return self.reply(200, {'session': auth.exchange(obj.get('grant'), obj.get('verifier'))})
        if seg in (['auth', 'login'], ['auth', 'android', 'start']) and method == 'GET':
            url, cookie = auth.start() if seg == ['auth', 'login'] else auth.start_android(q.get('ticket', [''])[0])
            return self._auth_redirect(url, self._auth_cookie('__Host-omnidev-flow', cookie, 600))
        if seg == ['auth', 'callback'] and method == 'GET':
            client, value = auth.callback(q.get('state', [''])[0], self._cookie_value('__Host-omnidev-flow'), q.get('code', [''])[0])
            clear = self._auth_cookie('__Host-omnidev-flow', '', 0)
            if client == 'android':
                return self._auth_redirect(auth.config.origin + '/auth/android/callback?grant=' + quote(value), clear)
            return self._auth_redirect('/', clear, self._auth_cookie('__Host-omnidev', value, 86400))
        if seg == ['auth', 'android', 'callback'] and method == 'GET':
            grant = q.get('grant', [''])[0]
            if not SECRET_RE.fullmatch(grant):
                raise BridgeError('Sign-in expired. Start again in OmniDev.', 401)
            host = urlsplit(auth.config.origin).netloc
            link = escape(f'intent://{host}/auth/android/callback?grant={grant}'
                          '#Intent;scheme=https;package=com.tabletagent.local;end', quote=True)
            payload = (f'<!doctype html><html lang="en"><meta charset="utf-8">'
                       f'<title>Return to OmniDev</title><h1>Return to OmniDev</h1>'
                       f'<p><a href="{link}">Open OmniDev to finish signing in</a></p></html>').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        session = self._account_session()
        if not session:
            raise BridgeError('Sign in to OmniDev', 401)
        if seg == ['v1', 'auth', 'pairing', 'code'] and method == 'POST' and isinstance(auth, PairingAuth):
            return self.reply(200, {'code': auth.issue(), 'expires_in': PAIR_TTL})
        if seg == ['v1', 'auth', 'sessions'] and method == 'GET':
            return self.reply(200, {'sessions': auth.sessions(session)})
        if seg == ['v1', 'auth', 'logout'] and method == 'POST':
            auth.revoke(session, session['id'])
            self.send_response(204)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Set-Cookie', self._auth_cookie('__Host-omnidev', '', 0))
            self.end_headers()
            return
        if len(seg) == 4 and seg[:3] == ['v1', 'auth', 'sessions'] and method == 'DELETE':
            auth.revoke(session, seg[3])
            return self.reply(200, {'ok': True})
        if seg == ['v1', 'auth', 'github'] and method == 'GET':
            return self.reply(200, {'connect_url': self.github_app.connect_url
                                    if self.github_app and not self.core.github_pat_repositories else None,
                                    'provider': 'bridge_pat' if self.core.github_pat_repositories else 'github_app'})
        raise BridgeError('Endpoint not found', 404)

    def _cookie_value_expected(self) -> str:
        return self._session_cookie_value()

    def _proxy_preview(self, project: str, rest_path: str, query_str: str, *, isolated=False, entry=False):
        if self.account_auth and not isolated:
            return self.reply(403, {'error': 'Account mode requires a separate preview origin'})
        if not isolated and not self._has_valid_auth():
            return self.reply(401, {'error': 'Invalid device token'})
        scope = self.core.preview_scope(project)
        info = self.core.preview(scope)
        url_str = str(info.get('url') or '')
        if info.get('status') != 'running' or not url_str:
            return self.reply(503, {'error': 'Preview server is not running for this project'})
        parsed_up = urlsplit(url_str)
        target_port = parsed_up.port or 80
        upstream = f'http://127.0.0.1:{target_port}/{rest_path.lstrip("/")}'
        if query_str:
            upstream += f'?{query_str}'
        body = None
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return self.reply(400, {'error': 'Invalid Preview request length'})
        if not 0 <= length <= 4 * 1024 * 1024:
            return self.reply(413, {'error': 'Preview request body is too large'})
        if length:
            body = self.rfile.read(length)
        fwd_headers = {}
        for h in ('Content-Type', 'Accept'):
            if self.headers.get(h):
                fwd_headers[h] = self.headers.get(h)
        req = UrlRequest(upstream, data=body, headers=fwd_headers, method=self.command)
        try:
            with build_opener(NoRedirect()).open(req, timeout=10) as resp:
                data = resp.read()
                if (self.headers.get('Sec-Fetch-Dest') == 'iframe'
                        and resp.headers.get_content_type() == 'text/html'):
                    parent_origin = escape(self.account_auth.config.origin, quote=True) if isolated else ''
                    preview_prefix = '/preview/' + quote(project, safe='')
                    script = (f'<script data-parent-origin="{parent_origin}" '
                              f'data-preview-prefix="{escape(preview_prefix, quote=True)}">'
                              f'{PREVIEW_CONTROLS}</script>').encode()
                    body_end = data.lower().rfind(b'</body>')
                    if body_end < 0:
                        body_end = len(data)
                    data = data[:body_end] + script + data[body_end:]
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() == 'content-type' or (not isolated and k.lower() == 'cache-control'):
                        self.send_header(k, v)
                if isolated:
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Referrer-Policy', 'no-referrer')
                if entry and not isolated:
                    self.send_header('Set-Cookie', f'omnidev_preview_proj={project}; HttpOnly; SameSite=Lax; Path=/')
                    self.send_header('Set-Cookie', f'omnidev_session={self._session_cookie_value()}; HttpOnly; SameSite=Lax; Path=/')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except UrlHTTPError as e:
            with e:
                data = e.read()
            location = e.headers.get('Location')
            if e.code in (301, 302, 303, 307, 308) and location:
                try:
                    if any(ord(char) < 32 or char in '\\' for char in location):
                        raise ValueError('Invalid redirect')
                    destination = urlsplit(urljoin(upstream, location))
                    upstream_origin = f'127.0.0.1:{target_port}'
                    if (destination.scheme != 'http' or destination.netloc != upstream_origin
                            or not destination.path.startswith('/')):
                        raise ValueError('Redirect outside preview')
                except ValueError:
                    return self.reply(502, {'error': 'The project redirected outside its Preview server'})
                prefix = '/preview/' + quote(project, safe='')
                self.send_response(e.code)
                self.send_header('Location', urlunsplit(('', '', prefix + destination.path,
                                                        destination.query, destination.fragment)))
                self.send_header('Cache-Control', 'no-store')
                if entry and not isolated:
                    self.send_header('Set-Cookie', f'omnidev_preview_proj={project}; HttpOnly; SameSite=Lax; Path=/')
                    self.send_header('Set-Cookie', f'omnidev_session={self._session_cookie_value()}; HttpOnly; SameSite=Lax; Path=/')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            self.send_response(e.code)
            self.send_header('Content-Type', e.headers.get('Content-Type', 'text/plain; charset=utf-8'))
            if isolated:
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            return self.reply(502, {'error': f'Preview proxy failed: {e}'})

    def _preview_access(self, scope, destination='/', *, from_card=False):
        if not valid_preview_path(destination):
            raise BridgeError('Expected a plain preview path')
        if self.account_auth and not self.preview_origin:
            raise BridgeError('Configure a separate HTTPS preview origin on the Bridge', 503)
        info = self.core.preview(scope)
        worktree = isinstance(scope, WorktreePreviewScope)
        if from_card and worktree and info.get('status') == 'stopped':
            info = self.core.start_preview(scope)
        if info.get('status') == 'starting':
            raise BridgeError('The Preview server is still starting. Try again when it is ready.', 409)
        if info.get('status') != 'running':
            raise BridgeError('Start the repository dev server before opening a preview', 409)
        if from_card:
            self.core.check_preview_path(info, destination)
        metadata = {'worktree': True} if worktree else {}
        project = quote(str(scope), safe='')
        if not self.account_auth:
            return {'url': '/preview/' + project + destination} | metadata
        ticket = self.account_auth.preview_ticket(self._account_session(), str(scope))
        url = self.preview_origin + '/_omnidev/open/' + project + '?ticket=' + quote(ticket)
        if destination != '/':
            url += '&path=' + quote(destination, safe='')
        return {'url': url} | metadata

    def _isolated_preview(self, path, seg):
        if len(seg) == 3 and seg[:2] == ['_omnidev', 'open'] and self.command == 'GET':
            params = parse_qs(path.query)
            ticket = params.get('ticket', [''])[0]
            destination = params.get('path', ['/'])[0]
            if not valid_preview_path(destination):
                raise BridgeError('Expected a plain preview path')
            try:
                cookie, project = self.account_auth.preview_exchange(ticket, seg[2])
            except BridgeError:
                project = self.account_auth.preview_project(self._cookie_value('__Host-omnidev-preview'))
                if project == seg[2]:
                    return self._auth_redirect('/preview/' + quote(project, safe='') + destination)
                raise
            return self._auth_redirect('/preview/' + quote(project, safe='') + destination,
                                       self._auth_cookie('__Host-omnidev-preview', cookie, 1800))
        project = self.account_auth.preview_project(self._cookie_value('__Host-omnidev-preview'))
        if not project:
            raise BridgeError('Open this preview from the workspace', 401)
        if seg[:1] == ['preview'] and len(seg) >= 2:
            if seg[1] != project:
                raise BridgeError('This preview session is for a different project', 403)
            rest = '/'.join(seg[2:])
            if rest and path.path.endswith('/'):
                rest += '/'
        else:
            rest = path.path.lstrip('/')
        return self._proxy_preview(project, rest, path.query, isolated=True)

    def _stream_task_events(self, tid: str, after: int):
        if not self._has_valid_auth():
            return self.reply(401, {'error': 'Invalid device token'})
        self.core.task(tid)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.send_header('X-Accel-Buffering', 'no')
        self.end_headers()
        cursor = after
        terminal = {'PLANNED', 'COMPLETED', 'NEEDS_VERIFICATION', 'FAILED', 'CANCELLED', 'BLOCKED_SETUP', 'INTERRUPTED'}
        last_ping = time.time()
        try:
            while True:
                if self.account_auth and not self._has_valid_auth():
                    break
                page = self.core.events_page(tid, cursor)
                for ev in page.get('events', []):
                    cursor = max(cursor, int(ev.get('seq', 0)))
                    chunk = f"id: {cursor}\nevent: task_event\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    self.wfile.write(chunk.encode('utf-8'))
                t = self.core.task(tid)
                if t.get('status') in terminal:
                    done_chunk = f"event: task_status\ndata: {json.dumps({'status': t.get('status'), 'verify_summary': t.get('verify_summary', '')}, ensure_ascii=False)}\n\n"
                    self.wfile.write(done_chunk.encode('utf-8'))
                    self.wfile.flush()
                    break
                if time.time() - last_ping >= 10:
                    self.wfile.write(b': keepalive\n\n')
                    last_ping = time.time()
                self.wfile.flush()
                time.sleep(0.35)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _serve_webui(self, rel_path: str):
        clean = (rel_path or 'index.html').lstrip('/')
        if not clean:
            clean = 'index.html'
        try:
            root = WEBUI_DIR.resolve()
            target = (root / clean).resolve()
            if target != root and root not in target.parents:
                return self.reply(403, {'error': 'Forbidden'})
            if not target.is_file():
                return self.reply(404, {'error': 'Not found'})
            data = target.read_bytes()
        except OSError:
            return self.reply(404, {'error': 'Not found'})
        ctype = WEBUI_MIME.get(target.suffix.lower(), 'application/octet-stream')
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self, max_bytes: int = 1024 * 1024):
        try: n=int(self.headers.get('Content-Length','0'))
        except ValueError:raise BridgeError('Invalid Content-Length')
        if not 0<=n<=max_bytes:raise BridgeError(f'Payload must be <= {max_bytes // (1024*1024)} MiB',413)
        if n==0:return {}
        try:
            b=json.loads(self.rfile.read(n).decode('utf-8'))
            if not isinstance(b,dict):raise ValueError()
            return b
        except (ValueError,UnicodeError):raise BridgeError('Expected JSON object')

    def _download_file(self, project: str, path: str):
        if not self._has_valid_auth():
            return self.reply(401, {'error': 'Invalid device token'})
        with self.core.open_file_download(project, path) as (stream, size, name):
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(name, safe=''))
            self.send_header('Content-Length', str(size))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            try:
                self.end_headers()
                remaining = size
                while remaining:
                    chunk = stream.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except OSError:
                self.close_connection = True

    def _dispatch(self):
        path=urlsplit(self.path)
        seg=[unquote(x) for x in path.path.split('/') if x]
        if self.account_auth and self.preview_origin and self.headers.get('Host', '').lower() == urlsplit(self.preview_origin).netloc.lower():
            return self._isolated_preview(path, seg)
        if seg[:1] == ['auth'] or seg == ['.well-known', 'assetlinks.json'] or (
                seg[:2] == ['v1', 'auth'] and seg != ['v1', 'auth', 'session']):
            return self._account_route(path, seg)
        if self.account_auth and seg[:1] == ['v1'] and not self._has_valid_auth():
            raise BridgeError('Sign in to OmniDev', 401)
        if len(seg) >= 3 and seg[:2] == ['v1', 'projects'] and not (
            self.command == 'POST' and len(seg) == 3 and seg[2] in ('group', 'import')
        ):
            with self.core.project_request(seg[2]):
                return self._dispatch_route(path, seg)
        return self._dispatch_route(path, seg)

    def _dispatch_route(self, path, seg):
        q=parse_qs(path.query)
        if self.command=='GET' and path.path=='/health':
            runtime='embedded' if os.getenv('TABLET_AGENT_EMBEDDED')=='1' else 'termux'
            return self.reply(200,{'ok':True,'service':'tablet-agent-local','version':'0.1.0','runtime':runtime})
        if self.command=='GET' and path.path in ('/','/ui','/ui/'):
            return self._serve_webui('index.html')
        if self.command=='GET' and path.path.startswith('/ui/'):
            return self._serve_webui(path.path[4:])
        if len(seg)>=2 and seg[0]=='preview':
            proj=seg[1]
            rest='/'.join(seg[2:])
            if path.path.endswith('/') and rest:
                rest += '/'
            return self._proxy_preview(proj, rest, path.query, entry=True)
        if not self.account_auth and not (seg and seg[0] in ('v1','ui')) and path.path not in ('/','/health'):
            sess = self._cookie_value('omnidev_session')
            prev_proj = self._cookie_value('omnidev_preview_proj')
            if sess and secrets.compare_digest(sess, self._session_cookie_value()):
                referrer = urlsplit(self.headers.get('Referer', '')).path.split('/')
                if len(referrer) >= 3 and referrer[1] == 'preview':
                    prev_proj = unquote(referrer[2])
                if prev_proj:
                    return self._proxy_preview(prev_proj, path.path.lstrip('/'), path.query)
        method=self.command
        if len(seg)==5 and seg[:2]==['v1','projects'] and seg[3:]==['file','download'] and method=='GET':
            return self._download_file(seg[2], q.get('path', [''])[0])
        if len(seg)>=3 and seg[:2]==['v1','tasks'] and len(seg)==4 and seg[3]=='stream' and method=='GET':
            try: after=int(q.get('after',[0])[0])
            except (ValueError,TypeError): raise BridgeError('Invalid sequence')
            return self._stream_task_events(seg[2], after)
        if len(seg)>=4 and seg[:2]==['v1','projects'] and seg[3]=='export' and len(seg)==5 and seg[4]=='download' and method=='GET':
            if not self._has_valid_auth():
                return self.reply(401,{'error':'Invalid device token'})
            res=self.core.export_project(seg[2])
            data=Path(res['path']).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','application/zip')
            self.send_header('Content-Disposition',f'attachment; filename="{res["filename"]}"')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if len(seg)>=4 and seg[:2]==['v1','projects'] and seg[3]=='raw' and method=='GET':
            if not self._has_valid_auth():
                return self.reply(401,{'error':'Invalid device token'})
            rel=q.get('path',[''])[0]
            target=self.core._file(seg[2], rel)
            if not target.is_file():
                return self.reply(404,{'error':'File not found'})
            ext=target.suffix.lower()
            img_mime={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif','.svg':'image/svg+xml'}.get(ext)
            if not img_mime:
                return self.reply(415,{'error':'Unsupported raw media type'})
            data=target.read_bytes()
            if len(data)>15*1024*1024:
                return self.reply(413,{'error':'Media file too large'})
            self.send_response(200)
            self.send_header('Content-Type',img_mime)
            if ext == '.svg':
                self.send_header('Content-Security-Policy', "sandbox; default-src 'none'; style-src 'unsafe-inline'")
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cache-Control','private, max-age=60')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        bearer=self.headers.get('Authorization','')
        if not self.account_auth and not secrets.compare_digest(bearer,'Bearer '+self.core.token):
            return self.reply(401,{'error':'Invalid device token'})
        if seg==['v1','auth','session'] and method=='POST':
            if self.account_auth:
                return self.reply(200, {'ok': True})
            payload=json.dumps({'ok':True}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Set-Cookie',f'omnidev_session={self._session_cookie_value()}; HttpOnly; SameSite=Lax; Path=/')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if seg==['v1','diagnostics','device']:
            if method=='GET':
                return self.reply(200,{'report':self.core.latest_device_diagnostics()})
            if method=='POST':
                return self.reply(201,{'report':self.core.save_device_diagnostics(self._body(max_bytes=2048))})
        if seg==['v1','projects']:
            if method=='GET':return self.reply(200,{'projects':self.core.projects()})
            if method=='POST':
                obj=self._body()
                name = str(obj.get('name', ''))
                with self.core.project_request(name):
                    return self.reply(201, self.core.create_project(
                        name, str(obj.get('git_url', '')), str(obj.get('token', '')), obj.get('repositories')
                    ))
        if seg==['v1','projects','group'] and method=='POST':
            obj=self._body()
            return self.reply(201, self.core.group_projects(str(obj.get('name', '')), obj.get('projects')))
        if seg==['v1','projects','import'] and method=='POST':
            obj=self._body()
            return self.reply(201,self.core.import_project(str(obj.get('zip_path','')), str(obj.get('name','')) or None))
        if seg==['v1','templates','init'] and method=='POST':
            obj=self._body()
            project = str(obj.get('project', ''))
            with self.core.project_request(project):
                return self.reply(201, self.core.templates_init(project, str(obj.get('template_id','react_vite'))))
        if seg==['v1','agents'] and method=='GET':
            return self.reply(200,{'agents':self.core.available_agents()})
        if seg==['v1','slm','status'] and method=='GET':
            return self.reply(200,self.core.slm_status())
        if seg==['v1','slm','setup'] and method=='POST':
            return self.reply(200,self.core.slm_setup(self._body()))
        if seg==['v1','slm','download'] and method=='POST':
            return self.reply(200,self.core.slm_download(self._body()))
        if seg==['v1','settings']:
            if method=='GET':return self.reply(200,self.core.get_settings())
            if method=='PUT':return self.reply(200,self.core.update_settings(self._body()))
        if seg==['v1','settings','secrets']:
            if method=='GET':return self.reply(200,self.core.get_server_secrets_summary())
            if method=='PUT':return self.reply(200,self.core.update_server_secrets(self._body()))
        if seg==['v1','settings','test-webhook'] and method=='POST':
            return self.reply(200,self.core.test_webhook())
        if seg==['v1','github','repos'] and method=='GET':
            return self.reply(200,self.core.github_user_repos())
        if seg==['v1','server','auth-status'] and method=='GET':
            return self.reply(200,self.core.server_auth_status())
        if seg==['v1','server','ops'] and method=='GET':
            return self.reply(200,self.core.server_ops_status())
        if seg==['v1','server','ops','adb'] and method=='GET':
            return self.reply(200,self.core.server_ops_adb_devices(discover=True))
        if seg==['v1','server','ops','adb','pair'] and method=='POST':
            obj=self._body(max_bytes=512)
            if not isinstance(obj, dict):
                raise BridgeError('Expected an ADB pairing object')
            return self.reply(200,self.core.server_ops_adb_pair(obj.get('target'),obj.get('code')))
        if seg==['v1','server','ops','adb','connect'] and method=='POST':
            obj=self._body()
            return self.reply(200,self.core.server_ops_adb_connect(str(obj.get('target',''))))
        if seg==['v1','server','ops','adb','install'] and method=='POST':
            obj=self._body()
            return self.reply(200,self.core.server_ops_adb_install(str(obj.get('project','')),str(obj.get('apk_path','')),str(obj.get('serial',''))))
        if len(seg)==4 and seg[:3]==['v1','server','ops'] and method=='POST':
            if seg[3]=='clean-temp':
                self._body(max_bytes=1024)
                return self.reply(200,self.core.runtime_temp.clean())
            if seg[3]=='pull':
                return self.reply(200,self.core.server_ops_pull())
            if seg[3]=='restart':
                return self.reply(200,self.core.server_ops_restart())
            if seg[3]=='install-android-toolchain':
                return self.reply(200,self.core.server_ops_install_android_toolchain())
            if seg[3]=='install-cli':
                obj=self._body()
                return self.reply(200,self.core.server_ops_install_cli(str(obj.get('target',obj.get('cli','')))))
        if seg==['v1','approvals','pending'] and method=='GET':
            return self.reply(200,{'approvals':self.core.pending_approvals()})
        if seg==['v1','tasks']:
            if method=='GET':return self.reply(200,{'tasks':self.core.tasks(q.get('project',[None])[0], archived=q.get('archived',['false'])[0]=='true')})
            if method=='POST':
                obj=self._body()
                enqueue=obj.get('queue_if_busy',False)
                if type(enqueue) is not bool:raise BridgeError('queue_if_busy must be a boolean')
                return self.reply(202,self.core.start_task(str(obj.get('project','')),str(obj.get('prompt','')),str(obj.get('mode','build')),str(obj.get('agent','codex')),str(obj.get('model','')),str(obj.get('task_id','')) or None,bool(obj.get('use_worktree',False)),queue_if_busy=enqueue, **({'preview_repository': str(obj['preview_repository'])} if obj.get('preview_repository') else {})))
        if len(seg)>=3 and seg[:2]==['v1','tasks']:
            tid=seg[2]
            if len(seg)==3 and method=='GET':return self.reply(200,self.core.task(tid))
            if len(seg)==3 and method=='DELETE':return self.reply(200,self.core.manage_conversation(tid,None))
            if len(seg)==4 and seg[3]=='archive' and method=='POST':
                archived=self._body().get('archived',True)
                if not isinstance(archived,bool):raise BridgeError('archived must be a boolean')
                return self.reply(200,self.core.manage_conversation(tid,archived))
            if len(seg)==4 and seg[3]=='events' and method=='GET':
                try: after=int(q.get('after',[0])[0])
                except (ValueError,TypeError):raise BridgeError('Invalid sequence')
                return self.reply(200,self.core.events_page(tid,after))
            if len(seg)==4 and seg[3]=='preview-link' and method=='GET':
                try:
                    sequence = int(q.get('seq', ['0'])[0])
                    if not 0 < sequence < 1 << 63:
                        raise ValueError
                except (ValueError, TypeError):
                    raise BridgeError('Invalid preview card sequence') from None
                scope, destination = self.core.preview_link_target(tid, sequence)
                if 'path' in q:
                    destination = q['path'][0]
                    if not valid_preview_path(destination) or any(part.startswith('.') for part in destination.split('/')):
                        raise BridgeError('Expected a plain project path for Preview')
                return self.reply(200, self._preview_access(scope, destination, from_card=True))
            if len(seg)==4 and seg[3]=='approvals' and method=='GET':
                return self.reply(200,{'approvals':self.core.approvals(tid)})
            if len(seg)==4 and seg[3]=='question' and method=='POST':
                return self.reply(200,self.core.answer_question(tid,self._body()))
            if len(seg)==4 and seg[3]=='queue':
                if method=='GET':
                    return self.reply(200,self.core.chat_queue(tid))
                if method=='POST':
                    self._body(max_bytes=2048)
                    return self.reply(202,self.core.run_chat_queue(tid))
                if method=='DELETE':
                    return self.reply(200,self.core.clear_chat_queue(tid))
            if len(seg)==5 and seg[3]=='queue' and method in {'PUT','POST','DELETE'}:
                try:
                    item_id = int(seg[4])
                    if not 0 < item_id < 1 << 63:
                        raise ValueError
                except ValueError:
                    raise BridgeError('Invalid queued message ID') from None
                if method=='DELETE':
                    return self.reply(200,self.core.delete_chat_queue_item(tid,item_id))
                if method=='POST':
                    payload = self._body()
                    if 'prompt' in payload and not isinstance(payload['prompt'], str):
                        raise BridgeError('Expected a text prompt')
                    return self.reply(202,self.core.steer_chat_queue(tid,item_id,payload.get('prompt')))
                payload = self._body()
                if not isinstance(payload, dict):
                    raise BridgeError('Expected a queued message object')
                return self.reply(200,self.core.edit_chat_queue(tid,item_id,payload.get('prompt')))
            if len(seg)==5 and seg[3]=='approvals' and method=='POST':
                aid=seg[4]
                obj=self._body()
                decision=str(obj.get('decision','deny'))
                return self.reply(200,self.core.resolve_approval(tid,aid,decision))
            if len(seg)==5 and seg[3]=='preview-handoff' and method=='POST':
                payload = self._body(max_bytes=4096)
                if not isinstance(payload, dict):
                    raise BridgeError('Expected a Preview handoff object')
                seq = payload.get('request_seq')
                if self.account_auth:
                    session = self._account_session()
                    owner = (session['issuer'], session['subject'])
                else:
                    owner = 'device'
                handoff = self.core.preview_handoffs
                if seg[4]=='take':
                    return self.reply(200, handoff.open(tid, seq, owner))
                if seg[4]=='input':
                    return self.reply(200, handoff.interact(tid, seq, owner, payload.get('event')))
                if seg[4] in ('return', 'dismiss'):
                    return self.reply(202, handoff.finish(tid, seq, owner, seg[4]=='return'))
            if len(seg)==5 and seg[3:]==['browser','continue'] and method=='POST':
                obj=self._body()
                return self.reply(202,self.core.continue_browser_request(tid,obj.get('request_seq')))
            if len(seg)==4 and seg[3]=='cancel' and method=='POST':
                return self.reply(200,self.core.cancel(tid))
        if len(seg)>=3 and seg[:2]==['v1','projects']:
            name=seg[2]
            if len(seg)>=6 and seg[3]=='repos' and seg[5] in ('git', 'terminal', 'preview'):
                name = self.core.repository_scope(name, seg[4])
                seg = seg[:3] + seg[5:]
            elif len(seg)>=4 and seg[3] in ('git', 'terminal', 'preview', 'worktrees'):
                name = self.core.repository_scope(name)
            if len(seg)==3 and method=='DELETE':
                return self.reply(200,self.core.delete_project(name))
            if len(seg)==4 and seg[3]=='rename' and method=='POST':
                obj=self._body()
                return self.reply(200,self.core.rename_project(name,str(obj.get('new_name',''))))
            if len(seg)==4 and seg[3]=='search' and method=='GET':
                query_str=q.get('q',[''])[0]
                cs=q.get('case_sensitive',['false'])[0].lower()=='true'
                return self.reply(200,self.core.search_files(name,query_str,case_sensitive=cs))
            if len(seg)==4 and seg[3]=='files':
                if method=='GET':
                    return self.reply(200,{'files':self.core.list_files(name,q.get('path',['.'])[0])})
                if method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.manage_file(name,obj.get('action'),obj.get('path'),obj.get('name')))
            if len(seg)==4 and seg[3]=='file':
                rel=q.get('path',[''])[0]
                if method=='GET':return self.reply(200,self.core.read_file(name,rel))
                if method=='PUT':
                    obj=self._body()
                    return self.reply(200,self.core.write_file(name,rel,str(obj.get('content','')),create_dirs=bool(obj.get('create_dirs',False))))
            if len(seg)==4 and seg[3]=='instructions':
                if method=='GET':
                    return self.reply(200,self.core.project_instructions(name))
                if method=='PUT':
                    return self.reply(200,self.core.save_project_instructions(name,str(self._body().get('content',''))))
            if len(seg)==4 and seg[3]=='export' and method=='POST':
                obj=self._body()
                return self.reply(200,self.core.export_project(name,include_env=bool(obj.get('include_env',False))))
            if len(seg)==4 and seg[3]=='attachments' and method=='POST':
                obj=self._body(max_bytes=36*1024*1024)
                return self.reply(201,self.core.save_attachment(name,str(obj.get('filename','')),str(obj.get('data_b64',''))))
            if len(seg)==4 and seg[3]=='apks' and method=='GET':
                return self.reply(200,{'apks':self.core.list_project_apks(name)})
            if len(seg)==4 and seg[3]=='memory' and method=='GET':
                path = '.agents/memory.md'
                try:
                    ledger = self.core.read_file(name, path)
                except BridgeError as exc:
                    if exc.status != 404:
                        raise
                    ledger = {'path': path, 'content': ''}
                return self.reply(200, {**ledger, **HermesMemoryLedger.parse_memory(ledger['content'])})
            if len(seg)==5 and seg[3]=='git':
                if seg[4]=='status' and method=='GET':
                    return self.reply(200,self.core.git_status(name))
                if seg[4]=='diff' and method=='GET':
                    return self.reply(200,self.core.git_diff(name))
                if seg[4]=='commit' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_commit(name,str(obj.get('message','')),user_name=str(obj.get('user_name','')),user_email=str(obj.get('user_email',''))))
                if seg[4]=='rollback' and method=='POST':
                    obj=self._body()
                    target_sha=obj.get('sha')
                    return self.reply(200,self.core.git_rollback(name,str(target_sha) if target_sha else None))
                if seg[4]=='branches' and method=='GET':
                    return self.reply(200,self.core.git_branches(name))
                if seg[4]=='checkout' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_checkout(name,str(obj.get('branch','')),create=bool(obj.get('create',False))))
                if seg[4]=='push' and method=='POST':
                    obj=self._body()
                    if self.core.github_pat_repositories:
                        return self.reply(200,self.core.git_push(name,str(obj.get('remote','origin')),str(obj.get('branch',''))))
                    if self.account_auth:
                        if not self.github_app:
                            raise BridgeError('Configure a GitHub App installation on the Bridge before pushing',403)
                        return self.reply(200,self.core.git_push(name,str(obj.get('remote','origin')),str(obj.get('branch','')),installation=self.github_app))
                    return self.reply(200,self.core.git_push(name,str(obj.get('remote','origin')),str(obj.get('branch','')),token=str(obj.get('token',''))))
                if seg[4]=='create-and-push' and method=='POST':
                    if self.core.github_pat_repositories:
                        raise BridgeError('Create the repository on GitHub and add it to the Bridge PAT allowlist first.',403)
                    if self.account_auth:
                        raise BridgeError('Add an existing repository to the GitHub App installation first',403)
                    obj=self._body()
                    return self.reply(200,self.core.git_create_and_push(name,repo_name=str(obj.get('repo_name','')),is_private=bool(obj.get('private',True)),description=str(obj.get('description','')),token=str(obj.get('token','')),user_name=str(obj.get('user_name','')),user_email=str(obj.get('user_email',''))))
                if seg[4]=='checkpoint' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_checkpoint(name,str(obj.get('label','manual'))))
                if seg[4]=='log' and method=='GET':
                    lim=int(q.get('limit',['50'])[0])
                    return self.reply(200,self.core.git_log(name,limit=lim))
                if seg[4]=='pull' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_pull(name,str(obj.get('remote','origin')),str(obj.get('branch','')),token=str(obj.get('token',''))))
                if seg[4]=='fetch' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_fetch(name,str(obj.get('remote','origin')),str(obj.get('branch',''))))
                if seg[4]=='discard' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_discard(name,str(obj.get('path','')),discard_all=bool(obj.get('all',False))))
                if seg[4]=='file-diff' and method=='GET':
                    rel=q.get('path',[''])[0]
                    return self.reply(200,self.core.git_diff_file(name,rel))
                if seg[4]=='ai-commit' and method=='POST':
                    return self.reply(200,self.core.git_ai_commit(name))
                if seg[4]=='draft-pr' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_draft_pr(name,base_branch=str(obj.get('base','main'))))
                if seg[4]=='create-pr' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.git_create_pr(name,title=str(obj.get('title','')),body=str(obj.get('body','')),head=str(obj.get('head','')),base=str(obj.get('base','main')),token=str(obj.get('token',''))))
                if seg[4]=='resolve-conflicts' and method=='POST':
                    return self.reply(200,self.core.git_resolve_conflicts(name))
                if seg[4]=='audit' and method=='POST':
                    return self.reply(200,self.core.git_audit(name))
            if len(seg)>=4 and seg[3]=='worktrees':
                if len(seg)==4 and method=='GET':
                    return self.reply(200,{'worktrees':self.core.list_worktrees(name)})
                if len(seg)==4 and method=='POST':
                    obj=self._body()
                    tid=str(obj.get('task_id','manual'))
                    return self.reply(201,{'path':str(self.core.create_worktree(name,tid))})
                if len(seg)==4 and method=='DELETE':
                    obj=self._body()
                    tid=str(obj.get('task_id','manual'))
                    self.core.cleanup_worktree(name,tid)
                    return self.reply(200,{'ok':True})
                if len(seg)==5 and seg[4]=='prune' and method=='POST':
                    return self.reply(200,self.core.prune_worktrees(name))
            if len(seg)==5 and seg[3]=='terminal':
                if seg[4]=='start' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.terminal_start(name,int(obj.get('cols',80)),int(obj.get('rows',24))))
                if seg[4]=='input' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.terminal_input(name,str(obj.get('data',''))))
                if seg[4]=='poll' and method=='GET':
                    try: after=int(q.get('after',[0])[0])
                    except (ValueError,TypeError): raise BridgeError('Invalid cursor')
                    return self.reply(200,self.core.terminal_poll(name,after))
                if seg[4]=='resize' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.terminal_resize(name,int(obj.get('cols',80)),int(obj.get('rows',24))))
                if seg[4]=='stop' and method=='POST':
                    return self.reply(200,self.core.terminal_stop(name))
            if len(seg)==4 and seg[3]=='run-preview':
                if method=='GET':
                    return self.reply(200, self.core.run_preview.status(name))
                if method=='PUT':
                    return self.reply(200, self.core.run_preview.save(name, self._body().get('profiles')))
                if method=='POST':
                    return self.reply(202, self.core.run_preview.start(name, self._body().get('profile')))
            if len(seg)>=4 and seg[3]=='preview':
                if len(seg)==4 and method=='GET':return self.reply(200,self.core.preview(name))
                if len(seg)==5 and seg[4]=='access' and method=='GET':
                    if not self.account_auth or not self.preview_origin:
                        raise BridgeError('Configure a separate HTTPS preview origin on the Bridge',503)
                    if self.core.preview(name).get('status') != 'running':
                        raise BridgeError('Start the dev server before opening a preview',409)
                    ticket = self.account_auth.preview_ticket(self._account_session(), str(name))
                    return self.reply(200, {'url': self.preview_origin + '/_omnidev/open/' + quote(str(name), safe='') + '?ticket=' + quote(ticket)})
                if len(seg)==5 and seg[4]=='start' and method=='POST':
                    obj=self._body();port=obj.get('port')
                    return self.reply(200,self.core.start_preview(name,None if port is None else int(port)))
                if len(seg)==5 and seg[4]=='stop' and method=='POST':
                    return self.reply(200,self.core.stop_preview(name))
            if len(seg)>=4 and seg[3]=='pwa':
                if len(seg)==5 and seg[4]=='configure' and method=='POST':
                    return self.reply(200,self.core.pwa_configure(name))
            if len(seg)>=4 and seg[3]=='docker':
                if len(seg)==4 and method=='GET':
                    return self.reply(200,self.core.docker_status(name))
                if len(seg)==5 and seg[4]=='action' and method=='POST':
                    obj=self._body()
                    return self.reply(200,self.core.docker_action(name,str(obj.get('action','')),str(obj.get('service',''))))
                if len(seg)==5 and seg[4]=='logs' and method=='GET':
                    svc=str(q.get('service',[''])[0])
                    tail=int(q.get('tail',['120'])[0])
                    return self.reply(200,self.core.docker_logs(name,svc,tail))
            if len(seg)==5 and seg[3]=='images' and seg[4]=='generate' and method=='POST':
                obj=self._body()
                return self.reply(200,self.core.generate_image(
                    name,
                    str(obj.get('prompt','')),
                    provider=str(obj.get('provider','auto')),
                    out_path=str(obj.get('out_path','')),
                    style_mode=str(obj.get('style_mode','')),
                ))
        if len(seg)==3 and seg[0]=='v1' and seg[1]=='coolify' and method=='POST':
            obj=self._body()
            u = str(obj.get('url','')).strip() or self.core._coolify_runtime_url or os.environ.get('COOLIFY_URL','')
            t = str(obj.get('token','')).strip() or self.core._coolify_runtime_token or os.environ.get('COOLIFY_TOKEN','')
            if seg[2]=='test':
                return self.reply(200,self.core.coolify_test(u, t))
            if seg[2]=='overview':
                return self.reply(200,self.core.coolify_overview(u, t, str(obj.get('project',''))))
            if seg[2]=='deployments':
                return self.reply(200,self.core.coolify_deployments(u, t, str(obj.get('app_uuid',''))))
            if seg[2]=='deployment-logs':
                return self.reply(200,self.core.coolify_deployment_logs(u, t, str(obj.get('deployment_uuid',''))))
            if seg[2]=='deploy':
                return self.reply(200,self.core.coolify_deploy(u, t, str(obj.get('app_uuid',''))))
            if seg[2]=='link':
                return self.reply(200,self.core.coolify_link(
                    str(obj.get('project','')),
                    str(obj.get('app_uuid','')),
                    app_name=str(obj.get('app_name','')),
                    fqdn=str(obj.get('fqdn','')),
                    git_branch=str(obj.get('git_branch','')),
                    build_pack=str(obj.get('build_pack','')),
                    status=str(obj.get('status','')),
                ))
            if seg[2]=='unlink':
                return self.reply(200,self.core.coolify_unlink(str(obj.get('project',''))))
            if seg[2]=='sync':
                return self.reply(200,self.core.coolify_sync_runtime(u, t))
            if seg[2]=='create-staging':
                return self.reply(200,self.core.coolify_create_staging(
                    str(obj.get('project','')),
                    url=u,
                    token=t,
                    branch=str(obj.get('branch','staging')),
                    build_pack=str(obj.get('build_pack','')),
                    name=str(obj.get('name','')),
                ))
        if seg==['v1','skills'] and method=='GET':
            proj=str(q.get('project',[''])[0])
            return self.reply(200,{'skills':self.core.list_skills(proj)})
        if len(seg)==3 and seg[0]=='v1' and seg[1]=='skills' and method=='POST':
            obj=self._body()
            if seg[2]=='toggle':
                return self.reply(200,self.core.toggle_skill(str(obj.get('project','')),str(obj.get('skill_id','')),bool(obj.get('enabled',True))))
            if seg[2]=='custom':
                return self.reply(200,self.core.create_custom_skill(str(obj.get('project','')),str(obj.get('name','')),str(obj.get('description','')),str(obj.get('instruction',''))))
        if seg==['v1','mcp'] and method=='GET':
            return self.reply(200,self.core.list_mcp_servers())
        if len(seg)==3 and seg[0]=='v1' and seg[1]=='mcp' and method=='POST':
            obj=self._body()
            if seg[2]=='upsert':
                raw_args=obj.get('args',[])
                args_list=[str(x) for x in raw_args] if isinstance(raw_args,list) else [x for x in str(raw_args).split() if x]
                raw_env=obj.get('env',{})
                env_dict={str(k):str(v) for k,v in raw_env.items()} if isinstance(raw_env,dict) else {}
                return self.reply(200,self.core.upsert_mcp_server(
                    str(obj.get('id','')),
                    str(obj.get('name','')),
                    transport=str(obj.get('transport','stdio')),
                    command=str(obj.get('command','')),
                    args=args_list,
                    url=str(obj.get('url','')),
                    env=env_dict,
                    enabled=bool(obj.get('enabled',True)),
                ))
            if seg[2]=='toggle':
                return self.reply(200,self.core.toggle_mcp_server(str(obj.get('id','')),bool(obj.get('enabled',True))))
            if seg[2]=='delete':
                return self.reply(200,self.core.delete_mcp_server(str(obj.get('id',''))))
        raise BridgeError('Endpoint not found',404)

    def handle_one_request(self):
        super().handle_one_request()

    def _process(self):
        try:self._dispatch()
        except BridgeError as e:self.reply(e.status,{'error':str(e)})
        except (OSError,ValueError) as e:self.reply(400,{'error':str(e)[:200]})
        except Exception:
            traceback.print_exc()
            self.reply(500,{'error':'Internal bridge error'})
    do_GET = _process
    do_POST = _process
    do_PUT = _process
    do_DELETE = _process

def create_server(home:Path,port:int=8765, *, oidc_config=None, oidc_provider=None, pairing_config=None,
                  android_fingerprints=(), installation=None, preview_origin='', github_pat_repositories=(), github_pat=''):
    if oidc_config and pairing_config:
        raise ValueError('Choose one workspace login mode')
    auth_config = oidc_config or pairing_config
    if github_pat_repositories and auth_config and len(auth_config.subjects) != 1:
        raise ValueError('Bridge PAT mode requires exactly one authorized workspace account')
    if preview_origin:
        https_url(preview_origin, origin=True)
        if not auth_config or urlsplit(preview_origin).hostname == urlsplit(auth_config.origin).hostname:
            raise ValueError('Account previews require a separate HTTPS hostname')
    bridge=LocalCore(home, github_pat_repositories=github_pat_repositories, github_pat=github_pat)
    auth=WorkspaceAuth(bridge, oidc_config, oidc_provider) if oidc_config else None
    if pairing_config:
        auth = PairingAuth(bridge, pairing_config)
    class BoundHandler(Handler):
        core=bridge
        account_auth=auth
        github_app=installation
    BoundHandler.android_fingerprints = android_fingerprints
    BoundHandler.preview_origin = preview_origin
    server=ThreadingHTTPServer(('127.0.0.1',port),BoundHandler)
    os.environ['TABLET_BRIDGE_PORT'] = str(server.server_address[1])
    server.daemon_threads=True
    return server,bridge

if __name__=='__main__':
    home=Path(os.getenv('TABLET_AGENT_HOME',str(Path.home()/'tablet-agent')))
    port=int(os.getenv('TABLET_AGENT_PORT','8765'))
    oidc_config = OIDCConfig.from_env(os.environ)
    pairing_origin = os.getenv('TABLET_PAIRING_ORIGIN', '')
    pairing_config = PairingConfig(pairing_origin) if pairing_origin else None
    os.environ.pop('TABLET_OIDC_CLIENT_SECRET', None)
    pat_repositories = tuple(name.strip() for name in os.getenv('TABLET_GITHUB_PAT_REPOSITORIES', '').split(',') if name.strip())
    installation = GitHubInstallation.from_env(os.environ) if not pat_repositories else None
    os.environ.pop('TABLET_GITHUB_APP_PRIVATE_KEY', None)
    github_pat = os.environ.pop('GITHUB_TOKEN', '') if pat_repositories else ''
    fingerprints = tuple(x.strip().upper() for x in os.getenv('TABLET_ANDROID_CERT_FINGERPRINTS', '').split(',') if x.strip())
    server,core=create_server(home,port,oidc_config=oidc_config,pairing_config=pairing_config,
                              android_fingerprints=fingerprints,installation=installation,
                              preview_origin=os.getenv('TABLET_PREVIEW_ORIGIN', ''),
                              github_pat_repositories=pat_repositories,github_pat=github_pat)
    print('Local Tablet Agent API: http://127.0.0.1:%d'%port,flush=True)
    if not (oidc_config or pairing_config) and os.getenv('TABLET_AGENT_EMBEDDED')!='1':
        print('Device-token mode. Configure the device token through your local setup.',flush=True)
    print('Workspace:',core.workspaces,flush=True)
    try:server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:server.server_close()
