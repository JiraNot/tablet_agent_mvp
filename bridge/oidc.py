"""Optional OIDC and revocable workspace sessions for the loopback Bridge."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from core import BridgeError

SECRET_RE = re.compile(r'[A-Za-z0-9_-]{43}')
FLOW_TTL = 600
SESSION_TTL = 24 * 60 * 60


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')


def random_value():
    return secrets.token_urlsafe(32)


def https_url(value, *, origin=False):
    url = urlsplit(value)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.query or url.fragment or (origin and url.path)):
        raise ValueError('OIDC requires fixed HTTPS URLs')
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def json_request(url, *, data=None, headers=None, method=None):
    request = Request(https_url(url), data=data, headers=headers or {}, method=method)
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError) as exc:
        raise BridgeError('Identity or installation request failed', 502) from exc


@dataclass(frozen=True)
class OIDCConfig:
    issuer: str
    origin: str
    client_id: str
    client_secret: str
    subjects: frozenset[str]
    mode = 'oidc'

    def __post_init__(self):
        https_url(self.issuer)
        https_url(self.origin, origin=True)
        if not self.client_id or not self.client_secret or not self.subjects:
            raise ValueError('OIDC requires a client and an explicit subject allowlist')

    @classmethod
    def from_env(cls, env):
        prefix = 'TABLET_OIDC_'
        fields = [env.get(prefix + name, '') for name in ('ISSUER', 'ORIGIN', 'CLIENT_ID', 'CLIENT_SECRET', 'SUBJECTS')]
        if not any(fields):
            return None
        return cls(*fields[:4], frozenset(s.strip() for s in fields[4].split(',') if s.strip()))

    @property
    def callback(self):
        return self.origin + '/auth/callback'


class OIDCProvider:
    def __init__(self, config):
        import jwt
        self.jwt = jwt
        self.config = config
        self._metadata = None

    def metadata(self):
        if self._metadata is None:
            value = json_request(self.config.issuer.rstrip('/') + '/.well-known/openid-configuration')
            if value.get('issuer') != self.config.issuer:
                raise BridgeError('OIDC discovery issuer does not match', 502)
            try:
                for name in ('authorization_endpoint', 'token_endpoint', 'jwks_uri'):
                    https_url(value[name])
            except (KeyError, TypeError, ValueError) as exc:
                raise BridgeError('OIDC discovery is missing HTTPS endpoints', 502) from exc
            self._metadata = value
        return self._metadata

    def authorization_url(self, state, nonce, verifier):
        return self.metadata()['authorization_endpoint'] + '?' + urlencode({
            'client_id': self.config.client_id, 'redirect_uri': self.config.callback,
            'response_type': 'code', 'scope': 'openid', 'state': state, 'nonce': nonce,
            'code_challenge': challenge(verifier), 'code_challenge_method': 'S256',
        })

    def identity(self, code, nonce, verifier):
        meta = self.metadata()
        data = urlencode({'grant_type': 'authorization_code', 'code': code, 'redirect_uri': self.config.callback,
                          'code_verifier': verifier}).encode('ascii')
        # client_secret_basic, with both fields form-encoded before constructing the header.
        encoded = urlencode({'i': self.config.client_id, 's': self.config.client_secret}).split('&')
        credentials = ':'.join(part.split('=', 1)[1] for part in encoded)
        response = json_request(meta['token_endpoint'], data=data, headers={
            'Authorization': 'Basic ' + base64.b64encode(credentials.encode('ascii')).decode('ascii'),
            'Content-Type': 'application/x-www-form-urlencoded',
        })
        try:
            token = response['id_token']
            header = self.jwt.get_unverified_header(token)
            keys = json_request(meta['jwks_uri'])['keys']
            matches = [key for key in keys if key.get('kid') == header.get('kid') and key.get('use', 'sig') == 'sig']
            if header.get('alg') != 'RS256' or len(matches) != 1 or not header.get('kid'):
                raise ValueError
            key = self.jwt.PyJWK.from_dict(matches[0], algorithm='RS256').key
            claims = self.jwt.decode(token, key, algorithms=['RS256'], issuer=self.config.issuer,
                                     audience=self.config.client_id,
                                     options={'require': ['iss', 'sub', 'aud', 'exp', 'iat', 'nonce']})
            audience = claims['aud']
            if (claims['nonce'] != nonce
                    or (isinstance(audience, list) and len(audience) > 1 and 'azp' not in claims)
                    or claims.get('azp', self.config.client_id) != self.config.client_id):
                raise ValueError
            return claims['sub']
        except (self.jwt.PyJWTError, KeyError, AttributeError, ValueError, TypeError) as exc:
            raise BridgeError('OIDC identity could not be verified', 401) from exc


class WorkspaceAuth:
    session_ttl = SESSION_TTL
    def __init__(self, core, config, provider=None):
        self.core = core
        self.config = config
        self.provider = (provider or OIDCProvider(config)) if config.mode == 'oidc' else None
        with core._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS oidc_flows (
                    digest TEXT PRIMARY KEY, client TEXT NOT NULL, payload TEXT NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oidc_sessions (
                    id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                    client TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oidc_preview_sessions (
                    digest TEXT PRIMARY KEY, session_id TEXT NOT NULL, project TEXT NOT NULL, expires REAL NOT NULL
                );
            """)

    def prepare_android(self, value):
        if not isinstance(value, str) or not SECRET_RE.fullmatch(value):
            raise BridgeError('Invalid Android challenge')
        ticket = random_value()
        self._put_flow(ticket, 'android-start', {'challenge': value})
        return self.config.origin + '/auth/android/start?' + urlencode({'ticket': ticket})

    def start_android(self, ticket):
        return self.start(self._take_flow(ticket, 'android-start')['challenge'])

    def _put_flow(self, value, client, payload):
        with self.core.lock, self.core._db() as db:
            db.execute('DELETE FROM oidc_flows WHERE expires <= ?', (time.time(),))
            if db.execute('SELECT count(*) FROM oidc_flows').fetchone()[0] >= 256:
                raise BridgeError('Too many pending logins', 429)
            db.execute('INSERT INTO oidc_flows VALUES (?, ?, ?, ?)',
                       (digest(value), client, json.dumps(payload), time.time() + FLOW_TTL))

    def _take_flow(self, value, client, *, matcher=lambda _: True):
        if not isinstance(value, str) or not SECRET_RE.fullmatch(value):
            raise BridgeError('Invalid or expired sign-in', 401)
        with self.core.lock, self.core._db() as db:
            key = digest(value)
            row = db.execute('SELECT * FROM oidc_flows WHERE digest=? AND client=? AND expires>?',
                             (key, client, time.time())).fetchone()
            payload = json.loads(row['payload']) if row else None
            if not payload or not matcher(payload):
                raise BridgeError('Invalid or expired sign-in', 401)
            db.execute('DELETE FROM oidc_flows WHERE digest=?', (key,))
            return payload

    def start(self, mobile_challenge=None):
        if mobile_challenge is not None and (not isinstance(mobile_challenge, str) or not SECRET_RE.fullmatch(mobile_challenge)):
            raise BridgeError('Invalid Android challenge')
        state, browser, nonce, verifier = (random_value() for _ in range(4))
        url = self.provider.authorization_url(state, nonce, verifier)
        self._put_flow(state, 'oidc', {
            'binding': digest(browser), 'nonce': nonce, 'verifier': verifier, 'challenge': mobile_challenge,
        })
        return url, browser

    def callback(self, state, browser, code):
        pending = self._take_flow(state, 'oidc', matcher=lambda row: secrets.compare_digest(row['binding'], digest(browser)))
        if not code or len(code) > 4096:
            raise BridgeError('Sign-in cancelled or expired', 401)
        subject = self.provider.identity(code, pending['nonce'], pending['verifier'])
        if subject not in self.config.subjects:
            raise BridgeError('This account is not invited to the workspace', 403)
        if pending['challenge']:
            grant = random_value()
            self._put_flow(grant, 'android', {'subject': subject, 'challenge': pending['challenge']})
            return 'android', grant
        return 'web', self._session(subject, 'web')

    def exchange(self, grant, verifier):
        if not isinstance(verifier, str) or not SECRET_RE.fullmatch(verifier):
            raise BridgeError('Invalid Android verifier')
        pending = self._take_flow(grant, 'android', matcher=lambda row: secrets.compare_digest(row['challenge'], challenge(verifier)))
        return self._session(pending['subject'], 'android')

    def _session(self, subject, client):
        if subject not in self.config.subjects:
            raise BridgeError('This account is not invited to the workspace', 403)
        token = random_value()
        now = time.time()
        with self.core._db() as db:
            db.execute('DELETE FROM oidc_sessions WHERE expires <= ?', (now,))
            db.execute('INSERT INTO oidc_sessions VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (random_value(), digest(token), self.config.issuer, subject, client, now, now + self.session_ttl))
        return token

    def session(self, token, client):
        if not isinstance(token, str) or not SECRET_RE.fullmatch(token):
            return None
        with self.core._db() as db:
            row = db.execute('SELECT * FROM oidc_sessions WHERE digest=? AND client=? AND issuer=? AND expires>?',
                             (digest(token), client, self.config.issuer, time.time())).fetchone()
        return dict(row) if row and row['subject'] in self.config.subjects else None

    def sessions(self, session):
        with self.core._db() as db:
            rows = db.execute('SELECT id,client,created,expires FROM oidc_sessions WHERE issuer=? AND subject=? AND expires>? ORDER BY created DESC',
                              (session['issuer'], session['subject'], time.time()))
            return [dict(row) | {'current': row['id'] == session['id']} for row in rows]

    def revoke(self, session, target):
        with self.core._db() as db:
            db.execute('DELETE FROM oidc_sessions WHERE id=? AND issuer=? AND subject=?',
                       (target, session['issuer'], session['subject']))

    def preview_ticket(self, session, project):
        ticket = random_value()
        self._put_flow(ticket, 'preview', {'id': session['id'], 'project': project})
        return ticket

    def preview_exchange(self, ticket, project):
        pending = self._take_flow(ticket, 'preview', matcher=lambda payload: payload['project'] == project)
        cookie = random_value()
        with self.core._db() as db:
            db.execute('DELETE FROM oidc_preview_sessions WHERE expires<=?', (time.time(),))
            db.execute('INSERT INTO oidc_preview_sessions VALUES (?, ?, ?, ?)',
                       (digest(cookie), pending['id'], pending['project'], time.time() + 1800))
        return cookie, pending['project']

    def preview_project(self, cookie):
        if not SECRET_RE.fullmatch(cookie):
            return None
        now = time.time()
        with self.core._db() as db:
            row = db.execute('SELECT p.project, s.subject FROM oidc_preview_sessions p '
                             'JOIN oidc_sessions s ON p.session_id=s.id '
                             'WHERE p.digest=? AND p.expires>? AND s.expires>? AND s.issuer=?',
                             (digest(cookie), now, now, self.config.issuer)).fetchone()
        return row['project'] if row and row['subject'] in self.config.subjects else None
