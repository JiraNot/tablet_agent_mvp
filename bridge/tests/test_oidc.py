import importlib.util
import json
import pathlib
import re
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import BridgeError
from oidc import OIDCConfig, OIDCProvider, challenge, random_value
from server import create_server

CONFIG = OIDCConfig('https://issuer.example', 'https://workspace.example', 'fixture-client',
                    'fixture-secret', frozenset({'invited'}))


class FakeProvider:
    def authorization_url(self, state, nonce, verifier):
        assert nonce and verifier
        return 'https://issuer.example/authorize?' + urlencode({'state': state})

    def identity(self, code, nonce, verifier):
        assert nonce and verifier
        return code


class LoopbackHTTP:
    def request(self, method, path, *, cookie='', bearer='', origin=None, body=None, host=None):
        client = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        headers = {}
        if host:
            headers['Host'] = host
        if cookie:
            headers['Cookie'] = cookie
        if bearer:
            headers['Authorization'] = 'Bearer ' + bearer
        if origin:
            headers['Origin'] = origin
        if body is not None:
            body = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        try:
            client.request(method, path, body=body, headers=headers)
            res = client.getresponse()
            payload = res.read()
            return res.status, res.headers, json.loads(payload) if payload else {}
        finally:
            client.close()


class AccountHTTPTests(LoopbackHTTP, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server, self.core = create_server(pathlib.Path(temp.name), 0, oidc_config=CONFIG,
                                               oidc_provider=FakeProvider(), preview_origin='https://preview.example')
        self.core.create_project('fixture')
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def start(self, path='/auth/login'):
        status, headers, _ = self.request('GET', path)
        self.assertEqual(status, 303)
        state = parse_qs(urlsplit(headers['Location']).query)['state'][0]
        flow = SimpleCookie(headers['Set-Cookie'])['__Host-omnidev-flow'].value
        return '/auth/callback?' + urlencode({'state': state, 'code': 'invited'}), '__Host-omnidev-flow=' + flow

    def web_session(self):
        callback, flow = self.start()
        self.assertEqual(self.request('GET', callback)[0], 401)
        status, headers, _ = self.request('GET', callback, cookie=flow)
        self.assertEqual(status, 303)
        self.assertEqual(self.request('GET', callback, cookie=flow)[0], 401)
        header = next(value for name, value in headers.items() if name == 'Set-Cookie' and value.startswith('__Host-omnidev='))
        self.assertIn('Secure; HttpOnly; SameSite=Lax', header)
        return header.split(';', 1)[0]

    def mobile_session(self):
        verifier = random_value()
        _, _, begin = self.request('POST', '/v1/auth/android/start', body={'challenge': challenge(verifier)})
        url = urlsplit(begin['authorization_url'])
        callback, flow = self.start(url.path + '?' + url.query)
        status, headers, _ = self.request('GET', callback, cookie=flow)
        self.assertEqual(status, 303)
        redirect = urlsplit(headers['Location'])
        self.assertEqual((redirect.hostname, redirect.path), ('workspace.example', '/auth/android/callback'))
        grant = parse_qs(redirect.query)['grant'][0]
        self.assertEqual(self.request('POST', '/v1/auth/android/exchange',
                                      body={'grant': grant, 'verifier': random_value()})[0], 401)
        payload = {'grant': grant, 'verifier': verifier}
        status, _, result = self.request('POST', '/v1/auth/android/exchange', body=payload)
        self.assertEqual(status, 200)
        self.assertEqual(self.request('POST', '/v1/auth/android/exchange', body=payload)[0], 401)
        return result['session']

    def test_shared_account_and_individual_revocation(self):
        self.assertEqual(self.request('GET', '/v1/projects', bearer=self.core.token)[0], 401)
        web = self.web_session()
        mobile = self.mobile_session()
        for args in ({'cookie': web}, {'bearer': mobile}):
            status, _, data = self.request('GET', '/v1/projects', **args)
            self.assertEqual(status, 200)
            self.assertEqual(data['projects'][0]['name'], 'fixture')
        web_account = self.request('GET', '/v1/auth/status', cookie=web)[2]['account_id']
        self.assertEqual(self.request('GET', '/v1/auth/status', bearer=mobile)[2]['account_id'], web_account)
        self.assertIsNone(self.request('GET', '/v1/auth/status')[2]['account_id'])
        _, _, data = self.request('GET', '/v1/auth/sessions', cookie=web)
        android = next(row['id'] for row in data['sessions'] if row['client'] == 'android')
        target = '/v1/auth/sessions/' + android
        self.assertEqual(self.request('DELETE', target, cookie=web, origin='https://other.example')[0], 403)
        self.assertEqual(self.request('DELETE', target, cookie=web, origin=CONFIG.origin)[0], 200)
        self.assertEqual(self.request('GET', '/v1/projects', bearer=mobile)[0], 401)
        self.assertEqual(self.request('GET', '/v1/projects', cookie=web)[0], 200)
        self.assertEqual(self.request('POST', '/v1/auth/logout', cookie=web, origin=CONFIG.origin)[0], 204)
        self.assertEqual(self.request('GET', '/v1/projects', cookie=web)[0], 401)

    def test_uninvited_and_expired_flows(self):
        callback, flow = self.start()
        self.assertEqual(self.request('GET', callback.replace('code=invited', 'code=stranger'), cookie=flow)[0], 403)
        callback, flow = self.start()
        with self.core._db() as db:
            db.execute('UPDATE oidc_flows SET expires=0')
        self.assertEqual(self.request('GET', callback, cookie=flow)[0], 401)

    def test_preview_card_ticket_opens_the_selected_path(self):
        web = self.web_session()
        with self.core._db() as db:
            db.execute("INSERT INTO tasks(id,project,prompt,agent,mode,status,created_at,updated_at) "
                       "VALUES('preview-task','fixture','Preview','codex','build','COMPLETED',0,0)")
        self.core.append('preview-task', 'message', 'Ready\nPREVIEW_LINK: root /templates/buildnow')
        seq = self.core.events('preview-task')[-1]['seq']
        with patch.object(self.core, 'preview', return_value={'status': 'running', 'url': 'http://127.0.0.1:29999'}), \
                patch.object(self.core, 'check_preview_path') as check:
            status, _, body = self.request('GET', f'/v1/tasks/preview-task/preview-link?seq={seq}', cookie=web)
            self.assertEqual(status, 200)
            check.assert_called_once_with({'status': 'running', 'url': 'http://127.0.0.1:29999'}, '/templates/buildnow')
            url = urlsplit(body['url'])
            target = url.path + '?' + url.query
            self.assertEqual(self.request('GET', target.split('&path=', 1)[0] + '&path=//outside.test', host=url.netloc)[0], 400)
            status, headers, _ = self.request('GET', target, host=url.netloc)
            self.assertEqual(status, 303)
            self.assertEqual(headers['Location'], '/preview/fixture/templates/buildnow')

    def test_preview_ticket_is_host_and_project_scoped_and_revocable(self):
        web = self.web_session()
        self.assertEqual(self.request('GET', '/preview/fixture/', cookie=web)[0], 403)
        with patch.object(self.core, 'preview', return_value={'status': 'running', 'url': 'http://127.0.0.1:29999'}):
            status, _, data = self.request('GET', '/v1/projects/fixture/preview/access', cookie=web)
            self.assertEqual(status, 200)
            url = urlsplit(data['url'])
            target = url.path + '?' + url.query
            self.assertEqual(url.hostname, 'preview.example')
            self.assertEqual(self.request('GET', target)[0], 404)
            status, headers, _ = self.request('GET', target, host=url.netloc)
            self.assertEqual(status, 303)
            cookie = headers['Set-Cookie'].split(';', 1)[0]
            self.assertEqual(self.request('GET', target, host=url.netloc)[0], 401)
            self.assertEqual(self.request('GET', target, host=url.netloc, cookie=cookie)[0], 303)
            self.assertEqual(self.request('GET', '/preview/other/', host=url.netloc, cookie=cookie)[0], 403)
            self.assertEqual(self.request('POST', '/v1/auth/logout', cookie=web, origin=CONFIG.origin)[0], 204)
            self.assertEqual(self.request('GET', '/preview/fixture/', host=url.netloc, cookie=cookie)[0], 401)


@unittest.skipUnless(importlib.util.find_spec('jwt') and importlib.util.find_spec('cryptography'), 'Install OIDC extras for cryptographic tests')
class ProviderTests(unittest.TestCase):
    def test_checks_signed_oidc_claims(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signing.public_key()))
        jwk['kid'] = 'test'
        provider = OIDCProvider(CONFIG)
        provider._metadata = {'token_endpoint': 'https://issuer.example/token', 'jwks_uri': 'https://issuer.example/jwks'}
        claims = {'sub': 'invited', 'iss': CONFIG.issuer, 'aud': CONFIG.client_id,
                  'nonce': 'nonce', 'iat': int(time.time()), 'exp': int(time.time()) + 60}

        def verify(overrides):
            token = jwt.encode(claims | overrides, signing, algorithm='RS256', headers={'kid': 'test'})
            with patch('oidc.json_request', side_effect=[{'id_token': token}, {'keys': [jwk]}]):
                return provider.identity('code', 'nonce', random_value())

        self.assertEqual(verify({}), 'invited')
        for bad in ({'nonce': 'wrong'}, {'aud': 'wrong'}, {'iss': 'https://wrong.example'},
                    {'exp': 1}, {'aud': [CONFIG.client_id, 'second-client']}):
            with self.subTest(bad=bad), self.assertRaises(BridgeError):
                verify(bad)

    def test_installation_requests_only_allowed_repo_id_and_contents(self):
        from github_app import GitHubInstallation
        installation = GitHubInstallation('workspace-app', '1', '2', 'fixture', {'owner/repo': 10})
        with patch.object(installation.jwt, 'encode', return_value='fake'), \
                patch('github_app.json_request', return_value={'token': 'fixture-installation-abcdef'}) as request:
            with self.assertRaises(BridgeError):
                installation.grant('https://github.com/owner/uninvited.git')
            request.assert_not_called()
            self.assertEqual(installation.grant('git@github.com:owner/repo.git')[0], 'https://github.com/owner/repo.git')
            self.assertEqual(json.loads(request.call_args.kwargs['data']), {
                'repository_ids': [10], 'permissions': {'contents': 'write'},
            })
