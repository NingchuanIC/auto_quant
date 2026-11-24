"""Account-local SQLite state and an append-only session event stream."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .contracts import ResearchError
from .report_evidence import risk_evidence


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

    def rolling_ids(self, *statuses):
        placeholders = ','.join('?' for _ in statuses)
        return [row[0] for row in self.conn.execute(
            "SELECT id FROM records WHERE session_id=? AND kind='artifact' AND "
            f"json_extract(body,'$.content.metadata.walk_forward.status') IN ({placeholders})",
            (self.session_id, *statuses))]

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

    def create_session(self, title, market, brief=None, *, approval_mode='manual', maximum_iterations=None):
        timestamp = now()
        self.put('session', {
            'id': self.session_id, 'title': title, 'market': market, 'status': 'active',
            'brief': brief, 'plan': None, 'holdout_start': None, 'holdout_used': False,
            'active_turn': None, 'summary': None, 'created_at': timestamp, 'updated_at': timestamp,
            'approval_mode': approval_mode, 'maximum_iterations': maximum_iterations,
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


def public_artifact(artifact, records=None):
    if artifact['type'] == 'StageReport' and not artifact['content'].get('risk_evidence'):
        # Upgrade the read view of historical reports without changing their stored records.
        report = artifact['content']
        check = report.get('basic_check')
        source = report.get('evaluation_id')
        if (not check and source and records and report.get('window_role') == 'validation'
                and source in artifact.get('input_artifact_ids', [])):
            try:
                evaluation = records.get('artifact', source)
            except ResearchError as error:
                if error.code != 'NOT_FOUND':
                    raise
            else:
                if evaluation['type'] == 'StageEvaluation':
                    check = evaluation['content'].get('metadata', {}).get('basic_check')
        artifact = {**artifact, 'content': {**report, 'risk_evidence': risk_evidence(source, check, report.get('diagnosis'))}}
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
                    'artifacts': [public_artifact(item, records) for item in records.items('artifact')],
                    'activity': [json.loads(row[0]) for row in reversed(records.conn.execute(
                        "SELECT payload FROM events WHERE session_id=? AND type='agent.activity' ORDER BY seq DESC LIMIT 25",
                        (session_id,),
                    ).fetchall())]}
