import pathlib
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from server import create_server


class WebUiTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.server, self.core = create_server(pathlib.Path(self.temp.name), 0)
        self.t = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.t.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = 'http://127.0.0.1:' + str(self.server.server_address[1])

    def test_root_serves_html_webui(self):
        with urlopen(self.base + '/', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('text/html', resp.headers.get('Content-Type', ''))
            body = resp.read().decode('utf-8')
            self.assertIn('OmniDev Studio', body)

    def test_static_css_and_js_served(self):
        with urlopen(self.base + '/ui/styles.css', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('text/css', resp.headers.get('Content-Type', ''))
        with urlopen(self.base + '/ui/app.js', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('javascript', resp.headers.get('Content-Type', ''))

    def test_webui_blocks_path_traversal_and_v1_requires_auth(self):
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base + '/ui/..%2Fserver.py', timeout=4)
        self.assertIn(e.exception.code, (403, 404))

        with self.assertRaises(HTTPError) as e2:
            urlopen(self.base + '/v1/projects', timeout=4)
        self.assertEqual(e2.exception.code, 401)

    def test_session_cookie_and_preview_proxy_auth(self):
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base + '/preview/demo/', timeout=4)
        self.assertEqual(e.exception.code, 401)

        req = Request(
            self.base + '/v1/auth/session',
            data=b'{}',
            headers={'Authorization': 'Bearer ' + self.core.token, 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(req, timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            cookie = resp.headers.get('Set-Cookie', '')
            self.assertIn('omnidev_session=', cookie)
            cookie_pair = cookie.split(';', 1)[0]

        self.core.create_project('demo')
        # With valid session cookie, stopped preview returns 503 instead of 401
        req2 = Request(self.base + '/preview/demo/', headers={'Cookie': cookie_pair})
        with self.assertRaises(HTTPError) as e2:
            urlopen(req2, timeout=4)
        self.assertEqual(e2.exception.code, 503)


if __name__ == '__main__':
    unittest.main()
