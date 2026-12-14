"""Private, leased scratch directories for Bridge jobs."""

import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None


RETENTION_SECONDS = 24 * 60 * 60
JOB_NAME = re.compile(r'job-[0-9a-f]{32}')


class RuntimeTemp:
    def __init__(self, root: Path):
        self.root = root

    def _ensure_root(self) -> None:
        self.root.mkdir(mode=0o700, exist_ok=True)
        info = self.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError('Bridge scratch directory is not private')

    @contextmanager
    def directory(self):
        if fcntl is None:
            with tempfile.TemporaryDirectory(prefix='omnidev-job-') as path:
                yield Path(path)
            return
        self._ensure_root()
        path = self.root / ('job-' + uuid.uuid4().hex)
        path.mkdir(mode=0o700)
        try:
            with (path / '.lease').open('xb') as lease:
                fcntl.flock(lease, fcntl.LOCK_EX)
                try:
                    yield path
                finally:
                    shutil.rmtree(path, ignore_errors=True)
        finally:
            # A failure before acquiring a lease can only leave an empty directory.
            try:
                path.rmdir()
            except OSError:
                pass

    def clean(self) -> dict[str, int | bool]:
        supported = fcntl is not None and shutil.rmtree.avoids_symlink_attacks
        result = {'supported': supported, 'removed': 0, 'failed': 0}
        if not supported:
            return result
        try:
            self._ensure_root()
            candidates = list(self.root.iterdir())
        except OSError:
            result['failed'] += 1
            return result
        cutoff = time.time() - RETENTION_SECONDS
        for path in candidates:
            if not JOB_NAME.fullmatch(path.name):
                continue
            try:
                if self._remove_expired(path, cutoff):
                    result['removed'] += 1
            except (FileNotFoundError, BlockingIOError):
                continue
            except OSError:
                result['failed'] += 1
        return result

    @staticmethod
    def _remove_expired(path: Path, cutoff: float) -> bool:
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mtime > cutoff:
            return False
        lease = path / '.lease'
        marker = lease.lstat()
        if not stat.S_ISREG(marker.st_mode) or marker.st_uid != os.getuid() or marker.st_nlink != 1:
            return False
        fd = os.open(lease, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not os.path.samestat(marker, os.fstat(fd)) or marker.st_mtime > cutoff:
                return False
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(info, path.lstat()):
                return False
            shutil.rmtree(path)
            return True
        finally:
            os.close(fd)
