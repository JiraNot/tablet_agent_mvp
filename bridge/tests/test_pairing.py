import pathlib
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from pairing import PairingConfig, issue_code
from server import create_server
from test_oidc import LoopbackHTTP

ORIGIN = 'https://existing-tunnel.example'


class PairingTests(LoopbackHTTP, unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = PairingConfig(ORIGIN)
        self.server, self.core = create_server(pathlib.Path(temporary.name), 0, pairing_config=self.config)
        self.core.create_project('shared')
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def pairing_code(self):
        with self.core._db() as db:
            db.execute('BEGIN IMMEDIATE')
            return issue_code(db, self.config.issuer)

    def redeem(self, code, client='web', origin=None):
        return self.request('POST', '/v1/auth/pairing/redeem', origin=origin, body={'code': code, 'client': client})

    def test_pairing_and_revocation_across_clients(self):
        self.assertEqual(self.request('GET', '/v1/auth/status')[2]['mode'], 'pairing')
        self.assertEqual(self.request('GET', '/v1/projects', bearer=self.core.token)[0], 401)
        self.assertEqual(self.request('POST', '/v1/auth/pairing/code')[0], 401)
        issue = self.pairing_code()
        self.assertEqual(self.redeem(issue, origin='https://other.example')[0], 403)
        status, headers, payload = self.redeem(issue.lower(), origin=ORIGIN)
        self.assertEqual((status, payload), (200, {'ok': True}))
        self.assertIn('Secure; HttpOnly; SameSite=Lax', headers['Set-Cookie'])
        web = headers['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.redeem(issue, origin=ORIGIN)[0], 401)
        _, _, grant = self.request('POST', '/v1/auth/pairing/code', cookie=web, origin=ORIGIN)
        status, _, mobile = self.redeem(grant['code'], client='android')
        self.assertEqual(status, 200)
        self.assertEqual(self.request('GET', '/v1/projects', bearer=mobile['session'])[2]['projects'][0]['name'], 'shared')
        _, _, sessions = self.request('GET', '/v1/auth/sessions', cookie=web)
        device = next(entry for entry in sessions['sessions'] if entry['client'] == 'android')
        self.assertEqual(self.request('DELETE', '/v1/auth/sessions/' + device['id'], cookie=web, origin=ORIGIN)[0], 200)
        self.assertEqual(self.request('GET', '/v1/projects', bearer=mobile['session'])[0], 401)
        self.assertEqual(self.request('GET', '/v1/projects', cookie=web)[0], 200)

    def test_expiry_and_concurrent_redemption(self):
        stale = self.pairing_code()
        with self.core._db() as db:
            db.execute('UPDATE device_pairing_codes SET expires=0')
        self.assertEqual(self.redeem(stale, client='android')[0], 401)
        code = self.pairing_code()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.redeem(code, client='android')[0], range(2)))
        self.assertEqual(sorted(results), [200, 401])
