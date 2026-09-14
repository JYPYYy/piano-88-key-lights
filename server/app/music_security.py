"""Music-only accounts and sessions, independent of device/admin credentials."""
import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import closing


class MusicAccounts:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = str(path), clock
        self.dummy_salt = secrets.token_hex(16)
        with closing(self.connect()) as c, c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS music_users (
                    username TEXT PRIMARY KEY, salt TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS music_sessions (
                    token_hash TEXT PRIMARY KEY, username TEXT NOT NULL,
                    csrf TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS music_login_failures (
                    username TEXT NOT NULL, at REAL NOT NULL);
            ''')

    def connect(self):
        c = sqlite3.connect(self.path, timeout=5)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def digest(password, salt):
        return hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()

    def add_user(self, username, password):
        if not isinstance(username, str) or not 1 <= len(username) <= 80:
            raise ValueError('invalid_username')
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError('invalid_password')
        salt = secrets.token_hex(16)
        digest = self.digest(password, salt)
        with closing(self.connect()) as c, c:
            c.execute('INSERT INTO music_users VALUES (?,?,?)', (username, salt, digest))

    def login(self, username, password):
        if not isinstance(username, str) or not isinstance(password, str):
            return None
        if not 1 <= len(username) <= 80 or len(password) > 256:
            return None
        now = self.clock()
        with closing(self.connect()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DELETE FROM music_login_failures WHERE at < ?', (now - 300,))
            c.execute('DELETE FROM music_sessions WHERE expires <= ?', (now,))
            failures = c.execute('SELECT count(*) FROM music_login_failures').fetchone()[0]
            own = c.execute('SELECT count(*) FROM music_login_failures WHERE username=?', (username,)).fetchone()[0]
            if failures >= 30 or own >= 5:
                return None
            row = c.execute('SELECT * FROM music_users WHERE username=?', (username,)).fetchone()
            digest = self.digest(password, row['salt'] if row else self.dummy_salt)
            if row is None or not hmac.compare_digest(digest, row['digest']):
                c.execute('INSERT INTO music_login_failures VALUES (?,?)', (username, now))
                return None
            c.execute('DELETE FROM music_login_failures WHERE username=?', (username,))
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            c.execute('INSERT INTO music_sessions VALUES (?,?,?,?)',
                      (hashlib.sha256(token.encode()).hexdigest(), username, csrf, now + 43200))
        return token, csrf

    def session(self, token):
        if not isinstance(token, str) or len(token) > 128:
            return None
        with closing(self.connect()) as c:
            row = c.execute('SELECT username,csrf FROM music_sessions WHERE token_hash=? AND expires>?',
                            (hashlib.sha256(token.encode()).hexdigest(), self.clock())).fetchone()
        return dict(row) if row else None

    def logout(self, token):
        if not token:
            return
        with closing(self.connect()) as c, c:
            c.execute('DELETE FROM music_sessions WHERE token_hash=?',
                      (hashlib.sha256(token.encode()).hexdigest(),))
