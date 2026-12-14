import os
import pathlib
import shutil
import sys
import tempfile
import time
import unittest
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from runtime_temp import RETENTION_SECONDS, RuntimeTemp, fcntl


@unittest.skipUnless(fcntl is not None and shutil.rmtree.avoids_symlink_attacks, 'requires safe Unix cleanup')
class RuntimeTempTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = pathlib.Path(directory.name)
        self.temp = RuntimeTemp(self.home / 'scratch')
        self.temp.clean()
        self.old = time.time() - RETENTION_SECONDS - 60

    def age(self, directory):
        for path in (directory / '.lease', directory):
            os.utime(path, (self.old, self.old))

    def test_removes_only_old_unlocked_bridge_jobs(self):
        outside = self.home / 'workspaces'
        outside.mkdir()
        (outside / 'keep.txt').write_text('user data')
        expired = self.temp.root / ('job-' + uuid.uuid4().hex)
        expired.mkdir()
        (expired / '.lease').touch()
        (expired / 'workspace-link').symlink_to(outside, target_is_directory=True)
        self.age(expired)
        unknown = self.temp.root / ('job-' + uuid.uuid4().hex)
        unknown.mkdir()
        linked = self.temp.root / ('job-' + uuid.uuid4().hex)
        linked.symlink_to(outside, target_is_directory=True)
        recent = self.temp.root / ('job-' + uuid.uuid4().hex)
        recent.mkdir()
        (recent / '.lease').touch()
        with self.temp.directory() as active:
            self.age(active)
            result = self.temp.clean()
            self.assertEqual(result, {'supported': True, 'removed': 1, 'failed': 0})
            self.assertTrue(active.is_dir())
        self.assertFalse(active.exists())
        self.assertFalse(expired.exists())
        self.assertTrue(unknown.is_dir())
        self.assertTrue(recent.is_dir())
        self.assertTrue(linked.is_symlink())
        self.assertEqual((outside / 'keep.txt').read_text(), 'user data')

    def test_cleanup_refuses_symlink_root(self):
        link = self.home / 'linked-root'
        link.symlink_to(self.temp.root, target_is_directory=True)
        self.assertEqual(RuntimeTemp(link).clean(), {'supported': True, 'removed': 0, 'failed': 1})
