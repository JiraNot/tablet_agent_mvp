"""Device pairing for an existing HTTPS Bridge route.

Run as the Bridge's Linux user to issue the first code or recover access.
"""
from __future__ import annotations

import argparse
import base64
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from os import getenv
from pathlib import Path

from core import BridgeError
from oidc import WorkspaceAuth, digest, https_url

PAIR_TTL = 300
CODE = re.compile(r'[A-Z2-7]{16}')


@dataclass(frozen=True)
class PairingConfig:
    origin: str
    mode = 'pairing'
    subjects = frozenset({'owner'})

    def __post_init__(self):
        https_url(self.origin, origin=True)

    @property
    def issuer(self):
        return 'pairing:' + self.origin


def issue_code(db, issuer):
    raw = base64.b32encode(secrets.token_bytes(10)).decode('ascii')
    now = time.time()
    db.execute('DELETE FROM device_pairing_codes WHERE expires<=?', (now,))
    db.execute('INSERT INTO device_pairing_codes VALUES (?, ?, ?)', (digest(raw), issuer, now + PAIR_TTL))
    return '-'.join(raw[i:i + 4] for i in range(0, len(raw), 4))


class PairingAuth(WorkspaceAuth):
    session_ttl = 30 * 86400
    def __init__(self, core, config):
        super().__init__(core, config)
        with core._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS device_pairing_codes (
                    digest TEXT PRIMARY KEY, issuer TEXT NOT NULL, expires REAL NOT NULL
                );
            """)

    def issue(self):
        with self.core._db() as db:
            db.execute('BEGIN IMMEDIATE')
            return issue_code(db, self.config.issuer)

    def redeem(self, code, client):
        if client not in ('web', 'android') or not isinstance(code, str) or len(code) > 32:
            raise BridgeError('Invalid or expired pairing code', 401)
        raw = re.sub(r'[ -]', '', code.strip()).upper()
        if not CODE.fullmatch(raw):
            raise BridgeError('Invalid or expired pairing code', 401)
        with self.core._db() as db:
            used = db.execute('DELETE FROM device_pairing_codes WHERE digest=? AND issuer=? AND expires>?',
                              (digest(raw), self.config.issuer, time.time()))
            if used.rowcount != 1:
                raise BridgeError('Invalid or expired pairing code', 401)
        return self._session('owner', client)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', default=getenv('TABLET_AGENT_HOME', str(Path.home() / 'tablet-agent')))
    parser.add_argument('--origin', default=getenv('TABLET_PAIRING_ORIGIN', ''))
    args = parser.parse_args()
    try:
        cfg = PairingConfig(args.origin)
        db_path = Path(args.home).expanduser().resolve() / 'state.sqlite3'
        with sqlite3.connect(db_path.as_uri() + '?mode=rw', uri=True) as db:
            db.execute('BEGIN IMMEDIATE')
            code = issue_code(db, cfg.issuer)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(2, 'Start the Bridge in pairing mode and specify its public HTTPS origin and data directory.\n')
    print('Enter this code only in OmniDev. It expires in five minutes.')
    print(code)


if __name__ == '__main__':
    main()
