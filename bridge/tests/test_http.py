import json, pathlib, sys, tempfile, threading, unittest
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request,urlopen
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from server import create_server

class ApiTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.temp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.temp.cleanup)
        self.server,self.core=create_server(pathlib.Path(self.temp.name),0)
        self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.base='http://127.0.0.1:'+str(self.server.server_address[1])
    def call(self,method,path,obj=None):
        body=None if obj is None else json.dumps(obj).encode()
        r=Request(self.base+path,data=body,headers={'Authorization':'Bearer '+self.core.token,'Content-Type':'application/json'},method=method)
        with urlopen(r,timeout=4) as resp:return resp.status,json.loads(resp.read())
    def test_device_diagnostics_accepts_only_fixed_fields_and_saves_latest(self):
        route = '/v1/diagnostics/device'
        self.assertEqual(self.call('GET', route), (200, {'report': None}))
        report = {
            'version_name': '0.1.4', 'version_code': 5, 'android_api': 32,
            'checks': {
                'bridge': 'pass', 'authenticated_api': 'pass', 'task_events': 'not_tested',
                'browser_return': 'pass', 'split_typing': 'pass', 'apk_install': 'fail',
            },
        }
        for method in ('GET', 'POST'):
            body = json.dumps(report).encode() if method == 'POST' else None
            with self.assertRaises(HTTPError) as unauthenticated:
                urlopen(Request(self.base + route, body, method=method), timeout=4)
            self.assertEqual(unauthenticated.exception.code, 401)
            unauthenticated.exception.close()

        status, response = self.call('POST', route, report)
        self.assertEqual(status, 201)
        first = response['report']
        self.assertEqual(first['checks'], report['checks'])
        self.assertEqual(self.call('GET', route), (200, response))
        for malformed in (
            {**report, 'device_id': 'unexpected'},
            {**report, 'version_name': 'https://example.invalid'},
            {**report, 'version_code': True},
            {**report, 'checks': {**report['checks'], 'browser_return': 'custom free text'}},
        ):
            with self.assertRaises(HTTPError) as rejected:
                self.call('POST', route, malformed)
            self.assertEqual(rejected.exception.code, 400)
            rejected.exception.close()
        self.assertEqual(self.call('GET', route), (200, response))
        report['checks']['apk_install'] = 'pass'
        _, second = self.call('POST', route, report)
        self.assertNotEqual(first['report_id'], second['report']['report_id'])
        self.assertEqual(self.call('GET', route), (200, second))

    def test_create_file_task_workflow(self):
        status,proj=self.call('POST','/v1/projects',{'name':'tablet-demo'})
        self.assertEqual(status,201)
        status,files=self.call('GET','/v1/projects/tablet-demo/files')
        self.assertTrue(any(x['name']=='README.md' for x in files['files']))
        status,task=self.call('POST','/v1/tasks',{'project':'tablet-demo','prompt':'Make a website','mode':'build'})
        self.assertEqual(status,202)
        _,items=self.call('GET','/v1/tasks?project=tablet-demo')
        self.assertTrue(any(x['id']==task['id'] for x in items['tasks']))
        self.call('POST',f'/v1/tasks/{task["id"]}/cancel')
    def test_file_put_get_and_reject_outside(self):
        self.call('POST','/v1/projects',{'name':'p'})
        _,data=self.call('PUT','/v1/projects/p/file?path=.env',{'content':'A=1'})
        self.assertEqual(data['bytes'],3)
        _,data=self.call('GET','/v1/projects/p/file?path=.env')
        self.assertEqual(data['content'],'A=1')
        with self.assertRaises(HTTPError) as e:self.call('GET','/v1/projects/p/file?path=..%2F..%2Fetc%2Fpasswd')
        self.assertEqual(e.exception.code,403)
    def test_reject_untrusted_git_host(self):
        with self.assertRaises(HTTPError) as e:self.call('POST','/v1/projects',{'name':'x','git_url':'https://evil.invalid/x/y'})
        self.assertEqual(e.exception.code,400)

    def test_download_binary_larger_than_editor_limit_with_bearer_and_session(self):
        self.core.create_project('p')
        name = 'ทดสอบ build.apk'
        content = bytes(range(256)) * 2048
        folder = self.core.workspaces / 'p' / 'build'
        folder.mkdir()
        (folder / name).write_bytes(content)
        _, listing = self.call('GET', '/v1/projects/p/files?path=build')
        self.assertTrue(listing['files'][0]['downloadable'])

        bearer = {'Authorization': 'Bearer ' + self.core.token}
        req = Request(self.base + '/v1/auth/session', b'{}', bearer, method='POST')
        with urlopen(req, timeout=4) as response:
            cookie = response.headers['Set-Cookie'].split(';', 1)[0]
        url = self.base + '/v1/projects/p/file/download?path=' + quote(f'build/{name}', safe='')
        for headers in (bearer, {'Cookie': cookie}):
            with urlopen(Request(url, headers=headers), timeout=4) as response:
                self.assertEqual(response.headers['Content-Length'], str(len(content)))
                self.assertEqual(response.headers['Content-Disposition'], "attachment; filename*=UTF-8''" + quote(name, safe=''))
                self.assertEqual(response.read(), content)

    def test_download_rejects_unauthenticated_requests_and_disallowed_paths(self):
        self.core.create_project('p')
        self.core.create_project('sibling')
        root = self.core.workspaces / 'p'
        (root / 'folder').mkdir()
        base = self.base + '/v1/projects/p/file/download?path='
        bearer = {'Authorization': 'Bearer ' + self.core.token}
        cases = [
            ('README.md', {}, 401),
            ('../sibling/README.md', bearer, 403),
            ('.env.local', bearer, 403),
            ('.git/config', bearer, 403),
            ('upload.jks', bearer, 403),
            ('folder', bearer, 404),
        ]
        try:
            (root / 'alias').symlink_to(self.core.workspaces / 'sibling' / 'README.md')
            cases.append(('alias', bearer, 403))
        except (OSError, NotImplementedError):
            pass
        for path, headers, status in cases:
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as caught:
                    urlopen(Request(base + quote(path, safe=''), headers=headers), timeout=4)
                with caught.exception as response:
                    self.assertEqual(response.code, status)
    def test_project_instructions_get_and_put(self):
        self.call('POST', '/v1/projects', {'name': 'ins_proj'})
        st, res = self.call('GET', '/v1/projects/ins_proj/instructions')
        self.assertEqual(res['file'], 'AGENTS.md')
        self.assertEqual(res['content'], '')
        st, res2 = self.call('PUT', '/v1/projects/ins_proj/instructions', {'content': '# Guidelines\n- Rule 1'})
        self.assertEqual(res2['path'], 'AGENTS.md')
        st, res3 = self.call('GET', '/v1/projects/ins_proj/instructions')
        self.assertEqual(res3['file'], 'AGENTS.md')
        self.assertIn('Rule 1', res3['content'])

    def test_health_reports_runtime(self):
        with urlopen(self.base + '/health', timeout=4) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read())
            self.assertTrue(data['ok'])
            self.assertIn(data.get('runtime'), {'termux', 'embedded'})

    def test_settings_codex_proot_opt_in_and_validation(self):
        st, data = self.call('GET', '/v1/settings')
        self.assertEqual(st, 200)
        self.assertFalse(data['codex_proot_sandbox_bypass'])

        with self.assertRaises(HTTPError) as e:
            self.call('PUT', '/v1/settings', {'codex_proot_sandbox_bypass': 'yes'})
        self.assertEqual(e.exception.code, 400)

        st2, updated = self.call('PUT', '/v1/settings', {'codex_proot_sandbox_bypass': True})
        self.assertEqual(st2, 200)
        self.assertTrue(updated['codex_proot_sandbox_bypass'])

        st3, fetched = self.call('GET', '/v1/settings')
        self.assertEqual(st3, 200)
        self.assertTrue(fetched['codex_proot_sandbox_bypass'])

    def test_attachments_http_endpoint(self):
        import base64
        self.call('POST', '/v1/projects', {'name': 'demo'})
        b64 = base64.b64encode(b'image-binary-bytes').decode('ascii')
        st, res = self.call('POST', '/v1/projects/demo/attachments', {'filename': 'mock.png', 'data_b64': b64})
        self.assertEqual(st, 201)
        self.assertEqual(res['filename'], 'mock.png')
        self.assertEqual(res['path'], '.agents/attachments/mock.png')
        self.assertEqual(res['size_bytes'], len(b'image-binary-bytes'))

if __name__=='__main__':unittest.main()
