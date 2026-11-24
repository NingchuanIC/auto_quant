"""Account-local SQLite state and an append-only session event stream."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .contracts import ResearchError


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


class Records:
    def __init__(self, conn, session_id):
        self.conn = conn
        self.session_id = session_id

    def get(self, kind, identifier):
        row = self.conn.execute(
            'SELECT body FROM records WHERE session_id=? AND kind=? AND id=?',
            (self.session_id, kind, identifier),
        ).fetchone()
        if row is None:
            raise ResearchError('NOT_FOUND', '当前研究中没有此记录', 404)
        return json.loads(row[0])

    def items(self, kind, limit=None, offset=0):
        query = 'SELECT body FROM records WHERE session_id=? AND kind=? ORDER BY rowid'
        args = (self.session_id, kind)
        if limit is not None:
            query += ' LIMIT ? OFFSET ?'
            args += (limit, offset)
        return [json.loads(row[0]) for row in self.conn.execute(query, args)]

    def recent(self, kind, limit):
        rows = self.conn.execute(
            'SELECT body FROM records WHERE session_id=? AND kind=? ORDER BY rowid DESC LIMIT ?',
            (self.session_id, kind, limit),
        )
        return list(reversed([json.loads(row[0]) for row in rows]))

    def put(self, kind, value, *, update=False):
        args = (encode(value), self.session_id, kind, value['id'])
        if update:
            self.conn.execute('UPDATE records SET body=? WHERE session_id=? AND kind=? AND id=?', args)
        else:
            self.conn.execute('INSERT INTO records (body,session_id,kind,id) VALUES (?,?,?,?)', args)

    def session(self):
        return self.get('session', self.session_id)

    def was_deleted(self):
        return self.conn.execute('SELECT 1 FROM deleted_sessions WHERE id=?', (self.session_id,)).fetchone() is not None

    def create_session(self, title, market, brief=None, *, approval_mode='manual', maximum_iterations=None,
                       research_preferences=''):
        if self.was_deleted():
            raise ResearchError('SESSION_DELETED', '这项研究已删除，请使用新的请求开始研究。', 410)
        timestamp = now()
        self.put('session', {
            'id': self.session_id, 'title': title, 'market': market, 'status': 'active',
            'brief': brief, 'plan': None, 'holdout_start': None, 'holdout_used': False,
            'active_turn': None, 'summary': None, 'created_at': timestamp, 'updated_at': timestamp,
            'approval_mode': approval_mode, 'maximum_iterations': maximum_iterations,
            'research_preferences': research_preferences,
        })
        self.event('session.created')
        return self.session()

    def update_session(self, **changes):
        session = {**self.session(), **changes, 'updated_at': now()}
        self.put('session', session, update=True)
        return session

    def event(self, event_type, payload=None, **related):
        timestamp = now()
        self.conn.execute(
            'INSERT INTO events (session_id,type,timestamp,payload,related) VALUES (?,?,?,?,?)',
            (self.session_id, event_type, timestamp, encode(payload or {}), encode(related)),
        )
        self.conn.execute(
            'UPDATE records SET body=json_set(body,\'$.updated_at\', ?) WHERE session_id=? AND kind=\'session\'',
            (timestamp, self.session_id),
        )

    def events(self, after, limit=200):
        return [
            {'sequence': seq, 'session_id': self.session_id, 'type': kind,
             'timestamp': timestamp, 'payload': json.loads(payload), **json.loads(related)}
            for seq, kind, timestamp, payload, related in self.conn.execute(
                'SELECT seq,type,timestamp,payload,related FROM events WHERE session_id=? AND seq>? ORDER BY seq LIMIT ?',
                (self.session_id, after, limit),
            )
        ]

    def cursor(self):
        return self.conn.execute(
            'SELECT COALESCE(MAX(seq), 0) FROM events WHERE session_id=?', (self.session_id,)
        ).fetchone()[0]


def public_artifact(artifact):
    return {**{key: value for key, value in artifact.items() if key != 'files'},
            'integrity': [{'name': Path(item['path']).name, 'size': item['size'], 'sha256': item['sha256']}
                          for item in artifact['files']]}


class SessionStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as records:
            records.conn.execute('''CREATE TABLE IF NOT EXISTS records (
                body TEXT NOT NULL, session_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL,
                PRIMARY KEY (session_id,kind,id))''')
            records.conn.execute('''CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
                type TEXT NOT NULL, timestamp TEXT NOT NULL, payload TEXT NOT NULL, related TEXT NOT NULL)''')
            records.conn.execute('CREATE INDEX IF NOT EXISTS session_events ON events (session_id,seq)')
            # Retain only the original idempotency key so late creation retries cannot restore a deleted study.
            records.conn.execute('CREATE TABLE IF NOT EXISTS deleted_sessions (id TEXT PRIMARY KEY NOT NULL)')

    @contextmanager
    def transaction(self, session_id='', *, write=True):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield Records(conn, session_id)
        finally:
            conn.close()

    def create(self, title, market, **policy):
        with self.transaction(str(uuid4())) as records:
            return records.create_session(title, market, **policy)

    def sessions(self):
        with self.transaction(write=False) as records:
            return [json.loads(row[0]) for row in records.conn.execute(
                "SELECT body FROM records WHERE kind='session' ORDER BY json_extract(body,'$.updated_at') DESC"
            )]

    def experiment_register(self):
        # Read small status fields in a single snapshot, without loading experiment artifacts.
        with self.transaction(write=False) as records:
            rows = records.conn.execute("""
                SELECT s.body,
                    (SELECT json_object('status', json_extract(n.body, '$.status'), 'title', json_extract(n.body, '$.title'))
                     FROM records n WHERE n.session_id=s.id AND n.kind='node'
                     ORDER BY json_extract(n.body, '$.status') IN ('running','queued') DESC, n.rowid DESC LIMIT 1),
                    (SELECT json_extract(p.body, '$.title') FROM records p WHERE p.session_id=s.id AND p.kind='proposal'
                     AND json_extract(p.body, '$.status')='pending' ORDER BY p.rowid DESC LIMIT 1),
                    (SELECT json_extract(t.body, '$.status') FROM records t WHERE t.session_id=s.id AND t.kind='turn'
                     ORDER BY t.rowid DESC LIMIT 1)
                FROM records s WHERE s.kind='session' ORDER BY json_extract(s.body, '$.updated_at') DESC
            """)
            sessions = []
            for body, node, pending, last_turn in rows:
                session = json.loads(body)
                if session.get('workflow_demo') and not session['workflow_demo'].get('example_id'):
                    continue
                node = json.loads(node) if node else {}
                status = node.get('status')
                title = node.get('title')
                if session['status'] == 'archived':
                    status = 'archived'
                elif status in ('running', 'queued'):
                    pass
                elif pending:
                    status, title = 'pending_review', pending
                elif session.get('active_turn'):
                    status = 'planning'
                elif status in ('failed', 'canceled') or last_turn == 'failed':
                    status = 'blocked'
                else:
                    status = 'idle'
                sessions.append({**session, 'activity_status': status, 'latest_stage_title': title})
            return sessions

    def snapshot(self, session_id):
        with self.transaction(session_id, write=False) as records:
            session = records.session()
            fields = ('node', 'execution', 'proposal', 'message', 'approval')
            latest_turns = records.recent('turn', 1)
            revised = [json.loads(row[0])['previous'] for row in records.conn.execute(
                "SELECT payload FROM events WHERE session_id=? AND type='proposal.updated' ORDER BY seq", (session_id,),
            )]
            return {'session': session, 'cursor': records.cursor(),
                    **{kind + 's': records.items(kind) for kind in fields},
                    'proposal_history': [{**item, 'status': 'revised'} for item in revised],
                    'evidence': records.items('evidence'),
                    'agent_error': latest_turns[0].get('error') if latest_turns else None,
                    'artifacts': [public_artifact(item) for item in records.items('artifact')],
                    'activity': [json.loads(row[0]) for row in reversed(records.conn.execute(
                        "SELECT payload FROM events WHERE session_id=? AND type='agent.activity' ORDER BY seq DESC LIMIT 25",
                        (session_id,),
                    ).fetchall())]}
