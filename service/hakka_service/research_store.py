"""Minimal research events, source revisions, reports and consent-aware governance."""
from contextlib import closing
from datetime import datetime, timezone
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sqlite3
import uuid

EVENT_TYPES = {'query_submitted','candidate_shown','candidate_selected','candidate_rejected','draft_generated','draft_inserted',
 'draft_preserved','polish_previewed','polish_applied','polish_reverted','tts_played','normalization_applied','sentence_accepted','sentence_rejected','error_reported','contribution_submitted','scaffold_used'}


class ResearchStore:
    def __init__(self, path):
        self.path = Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
              CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT);
              CREATE TABLE IF NOT EXISTS research_events(event_id TEXT PRIMARY KEY,session_id TEXT,user_id TEXT,timestamp TEXT,event_type TEXT,payload TEXT);
              CREATE TABLE IF NOT EXISTS entry_versions(entry_id TEXT,version INTEGER,status TEXT,body TEXT,reason TEXT,created_at TEXT,PRIMARY KEY(entry_id,version));
              CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,user_id TEXT,category TEXT,source_id TEXT,description TEXT,status TEXT,resolution TEXT,created_at TEXT);
              CREATE TABLE IF NOT EXISTS contributions(id TEXT PRIMARY KEY,user_id TEXT,body TEXT,status TEXT,created_at TEXT);
              CREATE TABLE IF NOT EXISTS governance_decisions(id TEXT PRIMARY KEY,entry_id TEXT,actor TEXT,decision TEXT,reason TEXT,created_at TEXT);
            ''')
            db.execute('INSERT OR IGNORE INTO metadata VALUES(?,?)', ('anonymization_salt', secrets.token_hex(32)))
            db.commit()

    def db(self):
        return closing(sqlite3.connect(self.path, timeout=15))

    def anonymous(self, owner):
        with self.db() as db: salt = db.execute("SELECT value FROM metadata WHERE key='anonymization_salt'").fetchone()[0]
        return hashlib.sha256((salt + str(owner)).encode()).hexdigest()[:24]

    def event(self, owner, event_type, payload=None, session_id=''):
        if event_type not in EVENT_TYPES: raise ValueError('unsupported_event')
        payload = payload if isinstance(payload, dict) else {}
        allowed = {'candidate_id','source_id','word','mode','role','dialect','genre','change_count','chars','reason','scope','normalizations','sentence_id','version','decision','format','consent'}
        safe = {key: value for key, value in payload.items() if key in allowed and isinstance(value, (str,int,float,bool,list,dict,type(None)))}
        if os.environ.get('HAKKA_RESEARCH_MODE') == '1' and os.environ.get('HAKKA_RESEARCH_RECORD_TEXT') == '1' and payload.get('consent') is True:
            for key in ('text','draft','query'):
                if isinstance(payload.get(key), str): safe[key] = payload[key][:16000]
        encoded = json.dumps(safe, ensure_ascii=False)
        if len(encoded) > 20000: raise ValueError('event_payload_too_large')
        event = {'event_id': str(uuid.uuid4()), 'session_id': str(session_id or '')[:128], 'user_id': self.anonymous(owner),
                 'timestamp': datetime.now(timezone.utc).isoformat(), 'event_type': event_type, 'payload': safe}
        with self.db() as db:
            db.execute('INSERT INTO research_events VALUES(?,?,?,?,?,?)', (*[event[k] for k in ('event_id','session_id','user_id','timestamp','event_type')], encoded)); db.commit()
        return event['event_id']

    def export(self, format='json'):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            rows = [dict(row) for row in db.execute('SELECT * FROM research_events ORDER BY timestamp,event_id')]
        for row in rows: row['payload'] = json.loads(row['payload'])
        if format == 'json': return json.dumps(rows, ensure_ascii=False, indent=2)
        stream = io.StringIO(); fields = ['event_id','session_id','user_id','timestamp','event_type','payload']
        writer = csv.DictWriter(stream, fields); writer.writeheader()
        for row in rows:
            cells = {**row, 'payload': json.dumps(row['payload'], ensure_ascii=False)}
            writer.writerow({key: "'"+value if isinstance(value,str) and value.startswith(('=','+','-','@')) else value for key,value in cells.items()})
        return '\ufeff' + stream.getvalue()

    def latest(self, entry_id):
        with self.db() as db:
            row = db.execute('SELECT version,status,body FROM entry_versions WHERE entry_id=? ORDER BY version DESC LIMIT 1', (entry_id,)).fetchone()
        return {**json.loads(row[2]), 'version': row[0], 'status': row[1]} if row else None

    def revise(self, entry_id, body, status, reason, actor='curator'):
        if status not in {'active','withdrawn','pending','disputed'}: raise ValueError('invalid_status')
        if not reason.strip(): raise ValueError('revision_reason_required')
        if body.get('source_level', 'L4') not in {'L1','L2','L3','L4'}: raise ValueError('invalid_source_level')
        if status in {'active','disputed'} and body.get('source_level') == 'L3' and not (body.get('license_status') == 'authorized' and body.get('consent_proof') and 'text_citation' in body.get('allowed_uses', [])): raise ValueError('oral_permission_required')
        now = datetime.now(timezone.utc).isoformat()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('SELECT coalesce(max(version),0)+1 FROM entry_versions WHERE entry_id=?', (entry_id,)).fetchone()[0]
            db.execute('INSERT INTO entry_versions VALUES(?,?,?,?,?,?)', (entry_id,version,status,json.dumps(body,ensure_ascii=False),reason[:2000],now))
            db.execute('INSERT INTO governance_decisions VALUES(?,?,?,?,?,?)', (str(uuid.uuid4()),entry_id,actor[:100],status,reason[:2000],now)); db.commit()
        return {'entry_id': entry_id, 'version': version, 'status': status}

    def supplement_entries(self, include_revisions=False):
        with self.db() as db:
            rows = db.execute('SELECT v.entry_id,v.version,v.status,v.body FROM entry_versions v JOIN (SELECT entry_id,max(version) version FROM entry_versions GROUP BY entry_id) m ON v.entry_id=m.entry_id AND v.version=m.version').fetchall()
        return [{**json.loads(row[3]), 'entry_id': row[0], 'version': row[1], 'status': row[2]} for row in rows if row[2] in {'active','disputed'} and (include_revisions or json.loads(row[3]).get('supplement'))]

    def report(self, owner, category, source_id, description):
        if category not in {'vocabulary','pinyin','culture','other'} or not description.strip(): raise ValueError('invalid_report')
        identifier = str(uuid.uuid4())
        with self.db() as db:
            db.execute('INSERT INTO reports VALUES(?,?,?,?,?,?,?,?)', (identifier,self.anonymous(owner),category,source_id[:256],description[:4000],'pending','',datetime.now(timezone.utc).isoformat())); db.commit()
        self.event(owner, 'error_reported', {'source_id': source_id, 'scope': category})
        return identifier

    def reports(self, owner=None):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT * FROM reports' + (' WHERE user_id=?' if owner else '') + ' ORDER BY created_at DESC', (self.anonymous(owner),) if owner else ()).fetchall()
        return [dict(row) for row in rows]

    def resolve_report(self, identifier, status, resolution):
        if status not in {'pending','reviewing','corrected','declined'}: raise ValueError('invalid_status')
        with self.db() as db: db.execute('UPDATE reports SET status=?,resolution=? WHERE id=?', (status,resolution[:4000],identifier)); db.commit()

    def contribute(self, owner, body):
        if not body.get('headword') or not body.get('meaning') or not body.get('attribution'): raise ValueError('missing_contribution_fields')
        identifier = str(uuid.uuid4())
        body = {key: str(body.get(key, ''))[:4000] for key in ('headword','meaning','dialect','region','attribution','license_status','source_url')}
        with self.db() as db:
            db.execute('INSERT INTO contributions VALUES(?,?,?,?,?)', (identifier,self.anonymous(owner),json.dumps(body,ensure_ascii=False),'pending',datetime.now(timezone.utc).isoformat())); db.commit()
        self.event(owner, 'contribution_submitted', {'source_id': identifier})
        return identifier

    def queue(self):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            contributions = [{**dict(row), 'body': json.loads(row['body'])} for row in db.execute('SELECT * FROM contributions ORDER BY created_at DESC')]
            revisions = [dict(row) for row in db.execute('SELECT * FROM entry_versions ORDER BY created_at DESC LIMIT 200')]
            decisions = [dict(row) for row in db.execute('SELECT * FROM governance_decisions ORDER BY created_at DESC LIMIT 200')]
        return {'reports': self.reports(), 'contributions': contributions, 'revisions': revisions, 'decisions': decisions}

    def decide_contribution(self, identifier, decision, reason, actor):
        if decision not in {'approved','declined','disputed'} or not reason.strip(): raise ValueError('decision_and_reason_required')
        with self.db() as db:
            row=db.execute('SELECT body,status FROM contributions WHERE id=?',(identifier,)).fetchone()
        if not row: raise ValueError('contribution_not_found')
        if row[1] != 'pending': raise ValueError('contribution_already_reviewed')
        body=json.loads(row[0])
        if decision != 'declined':
            if body.get('license_status') != 'authorized': raise ValueError('source_permission_required')
            body.update(source_level='L4',document_name='社群貢獻',supplement=True,review_status='社群覆核版本',pinyin_verified=False)
            self.revise('community-'+identifier,body,'disputed' if decision=='disputed' else 'active',reason,actor)
        else:
            with self.db() as db:
                db.execute('INSERT INTO governance_decisions VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),'community-'+identifier,actor[:100],decision,reason[:2000],datetime.now(timezone.utc).isoformat()));db.commit()
        with self.db() as db:
            db.execute('UPDATE contributions SET status=? WHERE id=?',(decision,identifier));db.commit()

    def revoke_consent(self, person_id, reason, actor):
        if not person_id.strip() or not reason.strip(): raise ValueError('person_and_reason_required')
        with self.db() as db:
            rows=db.execute('SELECT v.entry_id,v.body FROM entry_versions v JOIN (SELECT entry_id,max(version) version FROM entry_versions GROUP BY entry_id) m ON v.entry_id=m.entry_id AND v.version=m.version WHERE v.status!=?',('withdrawn',)).fetchall()
        entries=[{**json.loads(encoded),'entry_id':identifier} for identifier,encoded in rows if json.loads(encoded).get('source_level')=='L3' and json.loads(encoded).get('person_id')==person_id]
        for row in entries:
            self.revise(row['entry_id'],{**row,'license_status':'revoked'},'withdrawn',reason,actor)
        return len(entries)
