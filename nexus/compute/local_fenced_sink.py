"""Experimental single-host SQLite effect sink; not consensus authorization."""
from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from pathlib import Path


class FenceRejected(RuntimeError):
    pass


class LocalFencedSink:
    """Only effects written through this database are fenced.

    Initialize a new store explicitly; reopening a missing store fails closed.
    The database must reside on a local filesystem with SQLite locking support.
    """

    def __init__(self, path, *, create=False):
        self.path = Path(path).resolve()
        if create:
            # Exclusive file creation prevents accidental reset of an existing epoch.
            with self.path.open('xb'):
                pass
            try:
                with closing(self._connect()) as db:
                    db.executescript('''
                        CREATE TABLE fence (id INTEGER PRIMARY KEY CHECK(id=1), token INTEGER NOT NULL, active INTEGER NOT NULL);
                        INSERT INTO fence VALUES (1, 0, 0);
                        CREATE TABLE effects (effect_id TEXT PRIMARY KEY, token INTEGER NOT NULL, payload TEXT NOT NULL);
                    ''')
            except Exception:
                # Leave the failed store in place; never silently reset it.
                raise
        elif not self.path.is_file():
            raise FileNotFoundError(self.path)
        with closing(self._connect()) as db:
            row = db.execute('SELECT token, active FROM fence WHERE id=1').fetchone()
            if row is None or type(row[0]) is not int or row[0] < 0 or row[1] not in (0, 1):
                raise FenceRejected('invalid fence state')
            db.execute('SELECT effect_id, token, payload FROM effects LIMIT 0')

    def _connect(self):
        # mode=rw forbids recreation if the file disappears after construction.
        db = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=5, isolation_level=None)
        db.execute('PRAGMA synchronous=FULL')
        return db

    def issue(self):
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT token FROM fence WHERE id=1').fetchone()
            if row is None or row[0] >= 9223372036854775807:
                raise FenceRejected('invalid or exhausted fence')
            token = row[0] + 1
            db.execute('UPDATE fence SET token=?, active=1 WHERE id=1', (token,))
            db.commit()
            return token

    def revoke(self, token):
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            self._check(db, token)
            db.execute('UPDATE fence SET active=0 WHERE id=1')
            db.commit()

    @staticmethod
    def _check(db, token):
        row = db.execute('SELECT token, active FROM fence WHERE id=1').fetchone()
        if type(token) is not int or row is None or token <= 0 or token != row[0] or row[1] != 1:
            raise FenceRejected('unknown, stale or revoked token')

    def write_effect(self, token, effect_id, payload):
        if not isinstance(effect_id, str) or not effect_id.strip():
            raise ValueError('effect_id required')
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            self._check(db, token)
            db.execute('INSERT INTO effects VALUES (?, ?, ?)', (effect_id, token, encoded))
            db.commit()

    def read_effect(self, effect_id):
        with closing(self._connect()) as db:
            row = db.execute('SELECT token, payload FROM effects WHERE effect_id=?', (effect_id,)).fetchone()
            return None if row is None else (row[0], json.loads(row[1]))

