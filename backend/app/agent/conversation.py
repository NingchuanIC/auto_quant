"""Conversation persistence independent from the research execution checkpoint."""
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

SECRET_PATTERN = re.compile(r'(?i)\b(?:sk-[a-z0-9_-]{12,}|Bearer\s+[a-z0-9._-]{12,})\b')

def redact(value):
    return SECRET_PATTERN.sub('[REDACTED]', value)


class ConversationStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, run_id TEXT, created_at TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL, reasoning TEXT, tools TEXT, research_refs TEXT)')
            columns = {row[1] for row in db.execute('PRAGMA table_info(messages)')}
            if 'reasoning' not in columns: db.execute('ALTER TABLE messages ADD COLUMN reasoning TEXT')
            if 'tools' not in columns: db.execute('ALTER TABLE messages ADD COLUMN tools TEXT')
            if 'research_refs' not in columns: db.execute('ALTER TABLE messages ADD COLUMN research_refs TEXT')
            db.execute('CREATE TABLE IF NOT EXISTS turns (request_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, reply TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS turn_events (sequence INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS drafts (conversation_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, revision TEXT NOT NULL, settings TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS agent_context (conversation_id TEXT PRIMARY KEY, messages TEXT NOT NULL)')

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def create(self, run_id=None):
        cid = str(uuid4())
        with self.connect() as db:
            db.execute('INSERT INTO conversations VALUES (?,?,?)', (cid, run_id, datetime.now(timezone.utc).isoformat()))
        return {'id': cid, 'run_id': run_id}

    def get(self, cid):
        with self.connect() as db:
            row = db.execute('SELECT id, run_id FROM conversations WHERE id=?', (cid,)).fetchone()
            if not row: raise KeyError('Conversation not found')
            messages = db.execute('SELECT id, role, content, created_at, reasoning, tools, research_refs FROM messages WHERE conversation_id=? ORDER BY rowid', (cid,)).fetchall()
            pending = [item[0] for item in db.execute('SELECT request_id FROM turns WHERE conversation_id=? AND reply IS NULL ORDER BY rowid', (cid,)).fetchall()]
        return {'id': row[0], 'run_id': row[1], 'pending_turns': pending,
                'messages': [{**dict(zip(('id','role','content','created_at','reasoning'), m[:5])),
                              'tools': json.loads(m[5] or '[]'), 'references': json.loads(m[6] or '[]')}
                             for m in messages]}

    def bind(self, cid, run_id):
        with self.connect() as db:
            db.execute('UPDATE conversations SET run_id=? WHERE id=? AND run_id IS NULL', (run_id, cid))

    def append(self, cid, role, content, reasoning=None, tools=None, references=None):
        if role not in ('user', 'assistant'): raise ValueError('Invalid role')
        # Chat history is durable. Never retain credentials accidentally pasted
        # into a message; dedicated key input is process-only.
        content = redact(content)
        if reasoning:
            reasoning = redact(reasoning)
        mid = str(uuid4())
        with self.connect() as db:
            db.execute('INSERT INTO messages (id,conversation_id,role,content,created_at,reasoning,tools,research_refs) VALUES (?,?,?,?,?,?,?,?)',
                       (mid, cid, role, content, datetime.now(timezone.utc).isoformat(), reasoning,
                        json.dumps(tools or []), json.dumps(references or [])))
        return mid

    def list(self):
        with self.connect() as db:
            rows = db.execute('SELECT id, run_id, created_at FROM conversations ORDER BY created_at DESC LIMIT 100').fetchall()
        return [dict(zip(('id','run_id','created_at'), row)) for row in rows]

    def reserve_turn(self, cid, request_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT conversation_id,reply FROM turns WHERE request_id=?', (request_id,)).fetchone()
            if row:
                if row[0] != cid: raise ValueError('操作 ID 已被其他对话使用')
                if row[1] is None: raise RuntimeError('同一操作正在处理或结果待核实')
                return json.loads(row[1])
            if db.execute('SELECT 1 FROM turns WHERE conversation_id=? AND reply IS NULL LIMIT 1', (cid,)).fetchone():
                raise RuntimeError('当前对话已有处理中操作；请等待结果或恢复事件流')
            db.execute('INSERT INTO turns VALUES (?,?,NULL)', (request_id, cid))
        return None

    def complete_turn(self, request_id, result):
        with self.connect() as db:
            return db.execute('UPDATE turns SET reply=? WHERE request_id=? AND reply IS NULL',
                              (redact(json.dumps(result, ensure_ascii=False)), request_id)).rowcount == 1

    def lookup_turn(self, cid, request_id):
        with self.connect() as db:
            row = db.execute('SELECT conversation_id,reply FROM turns WHERE request_id=?', (request_id,)).fetchone()
        if not row: return None
        if row[0] != cid: raise ValueError('操作 ID 已被其他对话使用')
        if row[1] is None: raise RuntimeError('同一操作正在处理或结果待核实')
        return json.loads(row[1])

    def append_event(self, request_id, kind, payload):
        with self.connect() as db:
            cursor = db.execute('INSERT INTO turn_events (request_id,kind,payload) VALUES (?,?,?)',
                                (request_id, kind, redact(json.dumps(payload, ensure_ascii=False))))
            return cursor.lastrowid

    def events(self, cid, request_id, after=0):
        with self.connect() as db:
            row = db.execute('SELECT conversation_id,reply FROM turns WHERE request_id=?', (request_id,)).fetchone()
            if not row or row[0] != cid: raise KeyError('Turn not found')
            events = db.execute('SELECT sequence,kind,payload FROM turn_events WHERE request_id=? AND sequence>? ORDER BY sequence',
                                (request_id, after)).fetchall()
        return {'completed': row[1] is not None,
                'events': [{'sequence': seq, 'kind': kind, 'payload': json.loads(payload)} for seq, kind, payload in events]}

    def get_draft(self, cid, run_id, revision):
        with self.connect() as db:
            row = db.execute('SELECT settings FROM drafts WHERE conversation_id=? AND run_id=? AND revision=?',
                             (cid, run_id, revision)).fetchone()
        return json.loads(row[0]) if row else None

    def save_draft(self, cid, run_id, revision, settings):
        if self.get(cid)['run_id'] != run_id: raise ValueError('草稿不属于当前对话研究')
        with self.connect() as db:
            db.execute('INSERT INTO drafts VALUES (?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET run_id=excluded.run_id,revision=excluded.revision,settings=excluded.settings',
                       (cid, run_id, revision, json.dumps(settings, ensure_ascii=False)))

    def clear_draft(self, cid):
        with self.connect() as db:
            db.execute('DELETE FROM drafts WHERE conversation_id=?', (cid,))

    def load_agent_context(self, cid):
        from langchain_core.messages import messages_from_dict
        with self.connect() as db:
            row = db.execute('SELECT messages FROM agent_context WHERE conversation_id=?', (cid,)).fetchone()
        return messages_from_dict(json.loads(row[0])) if row else None

    def save_agent_context(self, cid, messages):
        from langchain_core.messages import messages_to_dict
        payload = redact(json.dumps(messages_to_dict(messages), ensure_ascii=False, default=str))
        with self.connect() as db:
            db.execute('INSERT INTO agent_context VALUES (?,?) ON CONFLICT(conversation_id) DO UPDATE SET messages=excluded.messages',
                       (cid, payload))
