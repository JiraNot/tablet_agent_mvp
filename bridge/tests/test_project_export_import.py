import json
import os
import struct
import sys
from pathlib import Path
import tempfile
import unittest
import zipfile

from bridge.core import LocalCore


class ProjectExportImportTests(unittest.TestCase):
    def setUp(self):
        kwargs = {'ignore_cleanup_errors': True} if sys.version_info >= (3, 10) else {}
        self.tmp = tempfile.TemporaryDirectory(**kwargs)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.core = LocalCore(self.root / 'home')
        self.core.create_project('exp_proj')

    def test_apk_list_returns_the_latest_build_first(self):
        project = self.core.workspaces / 'exp_proj'
        old = project / 'old.apk'
        old.write_bytes(b'old build')
        os.utime(old, (100, 100))
        new = project / 'build' / 'app-debug.apk'
        new.parent.mkdir()
        new.write_bytes(b'new build')
        os.utime(new, (200, 200))

        self.assertEqual(
            [apk['path'] for apk in self.core.list_project_apks('exp_proj')],
            ['build/app-debug.apk', 'old.apk'],
        )

    def test_apk_versions_come_from_each_artifact_manifest(self):
        project = self.core.workspaces / 'exp_proj'
        strings = [
            'manifest', 'http://schemas.android.com/apk/res/android',
            'versionName', 'versionCode', '1.2.3-beta',
        ]

        def manifest(utf8, code):
            offsets = []
            pool = bytearray()
            for value in strings:
                offsets.append(len(pool))
                if utf8:
                    encoded = value.encode('utf-8')
                    pool.extend(bytes([len(value), len(encoded)]) + encoded + b'\0')
                else:
                    encoded = value.encode('utf-16-le')
                    pool.extend(struct.pack('<H', len(value)) + encoded + b'\0\0')
            start = 28 + 4 * len(offsets)
            string_chunk = struct.pack('<HHIIIIII', 1, 28, start + len(pool),
                                       len(offsets), 0, 0x100 if utf8 else 0, start, 0)
            string_chunk += struct.pack(f'<{len(offsets)}I', *offsets) + pool
            element = struct.pack('<HHIIIIIHHHHHH', 0x0102, 16, 76, 1, 0xffffffff,
                                  0xffffffff, 0, 20, 20, 2, 0, 0, 0)
            element += struct.pack('<IIIHBBI', 1, 2, 4, 8, 0, 3, 4)
            element += struct.pack('<IIIHBBI', 1, 3, 0xffffffff, 8, 0, 0x10, code)
            return struct.pack('<HHI', 3, 8, 8 + len(string_chunk) + len(element)) + string_chunk + element

        for filename, utf8, code in [('utf8.apk', True, 12), ('utf16.apk', False, 13)]:
            with zipfile.ZipFile(project / filename, 'w') as archive:
                archive.writestr('AndroidManifest.xml', manifest(utf8, code))
        (project / 'invalid.apk').write_bytes(b'not an apk')
        apks = {apk['name']: apk for apk in self.core.list_project_apks('exp_proj')}
        self.assertEqual(apks['utf8.apk']['version_code'], 12)
        self.assertEqual(apks['utf16.apk']['version_code'], 13)
        self.assertEqual(apks['utf8.apk']['version_name'], '1.2.3-beta')
        self.assertEqual(apks['utf16.apk']['version_name'], '1.2.3-beta')
        self.assertNotIn('version_name', apks['invalid.apk'])

    def test_export_and_import_project_zip(self):
        proj_dir = self.core._project('exp_proj')
        (proj_dir / 'index.html').write_text('<h1>Hello Tablet</h1>', encoding='utf-8')
        (proj_dir / '.env').write_text('SECRET=12345', encoding='utf-8')
        (proj_dir / 'app-debug.apk').write_bytes(b'PK_FAKE_APK_CONTENT')

        # Run task to generate SQLite history
        t = self.core.start_task('exp_proj', 'Plan app', 'plan')
        self.core.set_status(t['id'], 'PLANNED', result='Plan ready')

        # Check list_project_apks
        apks = self.core.list_project_apks('exp_proj')
        self.assertEqual(len(apks), 1)
        self.assertEqual(apks[0]['name'], 'app-debug.apk')

        # Export without .env (default secure)
        res = self.core.export_project('exp_proj', include_env=False)
        self.assertTrue(Path(res['path']).is_file())
        with zipfile.ZipFile(res['path'], 'r') as zf:
            names = zf.namelist()
            self.assertIn('project_state.json', names)
            self.assertIn('index.html', names)
            self.assertNotIn('.env', names)

        # Import into fresh project name
        imported = self.core.import_project(res['path'], target_name='restored_proj')
        self.assertEqual(imported['name'], 'restored_proj')
        restored_dir = self.core._project('restored_proj')
        self.assertTrue((restored_dir / 'index.html').is_file())

        # Check restored tasks in SQLite
        tasks = self.core.tasks('restored_proj')
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['prompt'], 'Plan app')


if __name__ == '__main__':
    unittest.main()
