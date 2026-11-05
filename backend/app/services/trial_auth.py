"""Local trial accounts and ephemeral, server-side sessions."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

USERNAME = re.compile(r'^[a-zA-Z0-9_-]{1,32}$')
ITERATIONS = 600_000


class TrialAuth:
    def __init__(self, path):
        self.path = Path(path)
        self.sessions = {}
        self.attempts = []

    def users(self):
        if not self.path.is_file(): return {}
        return json.loads(self.path.read_text(encoding='utf-8'))

    def set_password(self, username, password):
        if not USERNAME.fullmatch(username): raise ValueError('账号只能包含字母、数字、下划线或短横线')
        if len(password) < 12 or len(password) > 256: raise ValueError('密码长度必须为 12 至 256 个字符')
        users = self.users()
        if username not in users and len(users) >= 5: raise ValueError('试用版最多创建 5 个账号')
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
        users[username] = {'salt': salt, 'digest': digest}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(users), encoding='utf-8')
        os.replace(temp, self.path)
        self.sessions = {key: val for key, val in self.sessions.items() if val[0] != username}

    def disable(self, username):
        users = self.users()
        if username not in users: raise ValueError('账号不存在')
        del users[username]
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(users), encoding='utf-8')
        os.replace(temp, self.path)

    def login(self, username, password):
        now = time.monotonic()
        self.attempts = [t for t in self.attempts if t > now - 60]
        if len(self.attempts) >= 20: return None
        self.attempts.append(now)
        entry = self.users().get(username) if isinstance(username, str) else None
        salt = bytes.fromhex(entry['salt']) if entry else bytes(16)
        supplied = password if isinstance(password, str) and len(password) <= 256 else ''
        digest = hashlib.pbkdf2_hmac('sha256', supplied.encode(), salt, ITERATIONS).hex()
        if not entry or not hmac.compare_digest(digest, entry['digest']): return None
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (username, now + 12 * 3600, entry['digest'])
        return token

    def identify(self, token):
        item = self.sessions.get(token)
        if not item: return None
        entry = self.users().get(item[0])
        if item[1] < time.monotonic() or not entry or not hmac.compare_digest(item[2], entry['digest']):
            self.sessions.pop(token, None)
            return None
        return item[0]
