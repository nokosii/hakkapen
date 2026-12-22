"""Read-only, source-traceable local knowledge retrieval before external RAG."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from .retrieval_queries import retrieval_queries
from .sovereignty import source_fields, entry_id


def tokens(text: str) -> list[str]:
    parts = re.findall(r"[\u3400-\u9fff\U00020000-\U0003134f]+|[a-z0-9]+", unicodedata.normalize('NFKC', text).lower())
    result = []
    for part in parts:
        result.extend([part] if part.isascii() or len(part) < 2 else [part[i:i+2] for i in range(len(part)-1)])
    return list(dict.fromkeys(result))


class PriorityKnowledge:
    def __init__(self, path: str | Path, governance=None):
        self.path = Path(path) if path else None
        self.governance = governance

    def decorate(self, row):
        item = dict(row)
        raw = json.loads(item.get('raw_json', '{}'))
        item.update(source_fields(raw)); item['pinyin_verified'] = True
        item['document_name'] = item.get('source_name', item.get('document_name', '徐兆泉客語熟語典'))
        item['entry_id'] = entry_id(item)
        if self.governance:
            revision = self.governance.latest(item['entry_id'])
            if revision and revision['status'] in {'withdrawn','pending'}: return None
            if revision:
                item.update(revision)
                item['content'] = f"{item['headword']}：{item['meaning']}"
        return item

    @property
    def available(self) -> bool:
        return self.path is not None and self.path.is_file()

    def search(self, question: str, limit: int = 10) -> list[dict]:
        if not self.available or not question.strip():
            return []
        # Only the stripped meaning is used. No approved-headword alias is used
        # here, so the recall test proves the original definitions were indexed.
        core = retrieval_queries(question)[0]
        terms = tokens(core)
        if not terms:
            return []
        match = ' OR '.join('"' + term.replace('"', '""') + '"' for term in terms[:64])
        uri = self.path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('''SELECT r.*, bm25(search,4.0,3.0,1.0) AS rank
                FROM search JOIN records r ON search.rowid=r.rowid
                WHERE search MATCH ? ORDER BY rank LIMIT 100''', (match,)).fetchall()
        ranked = []
        for row in rows:
            head = unicodedata.normalize('NFKC', row['headword'])
            meaning = unicodedata.normalize('NFKC', row['meaning'])
            body = unicodedata.normalize('NFKC', row['content'])
            coverage = sum(term in head or term in meaning or term in body for term in terms) / len(terms)
            # Short named phrases must match all bigrams; a generic tail such as
            # 人過年 does not establish what the complete phrase 恩人過年 means.
            exact = core in head or core in meaning or core in body
            minimum_coverage = 1.0 if len(terms) <= 6 else 0.8
            if not exact and coverage < minimum_coverage:
                continue
            score = 100 * (core in head) + 80 * (core in meaning) + 20 * (core in body) + coverage
            ranked.append((score, row, exact))
        if any(exact for _, _, exact in ranked):
            ranked = [item for item in ranked if item[2]]
        if not ranked and re.fullmatch(r'[\u3400-\u9fff]{4,12}', core):
            # Mandarin/Hakka words can differ at boundaries (牆 vs 壁, 拆 vs 挖).
            # For short expressions only, require strong headword anchors plus
            # high character coverage in the actual headword/definition.
            chars = list(dict.fromkeys(core))
            anchor_sql = ' + '.join('CASE WHEN headword LIKE ? THEN 1 ELSE 0 END' for _ in chars)
            with closing(sqlite3.connect(uri, uri=True)) as db:
                db.row_factory = sqlite3.Row
                backoff = db.execute(f'''SELECT *,0.0 AS rank,({anchor_sql}) AS anchors FROM records
                    WHERE ({anchor_sql})>=3 ORDER BY anchors DESC,source_priority,source_row LIMIT 100''',
                    tuple('%'+char+'%' for char in chars)*2).fetchall()
            for row in backoff:
                covered = sum(char in row['headword'] or char in row['meaning'] for char in chars) / len(chars)
                if covered >= 0.8 and row['anchors']/len(chars) >= 0.5:
                    ranked.append((60 + row['anchors'],row,False))
        # Follow only explicit "又作" cross-references to existing records.
        # This expands real alternative expressions, not model-created translations.
        known = {row['record_id'] for _,row,_ in ranked}
        cross_references = set()
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            for score,row,_ in list(ranked):
                for group in re.findall(r'(?:又作|亦作|也作)[「『](.*?)[」』]', row['meaning']):
                    for variant in group.split('、'):
                        linked = db.execute('SELECT *,0.0 AS rank FROM records WHERE headword=? LIMIT 1',(variant.strip(),)).fetchone()
                        if linked is not None and linked['record_id'] not in known:
                            known.add(linked['record_id']); cross_references.add(linked['record_id']); ranked.append((score-2,linked,False))
        ranked.sort(key=lambda pair: (-pair[0], pair[1]['source_priority'], pair[1]['rank'], pair[1]['source_row']))
        results = [{
            'id': row['record_id'], 'chunk_id': row['record_id'],
            'content': row['content'], 'headword': row['headword'],
            'meaning': row['meaning'], 'document_name': row['source_name'],
            'source_file': row['source_file'], 'sheet': row['sheet'], 'source_row': row['source_row'],
            'source_priority': row['source_priority'], 'retrieval_backend': 'local_priority',
            'match_kind': 'exact' if exact else 'cross_reference' if row['record_id'] in cross_references else 'partial',
            'relevance_score': score,
            'raw_json': row['raw_json'],
        } for score, row, exact in ranked[:max(1, min(limit, 20))]]
        decorated = [self.decorate(row) for row in results]
        output = [{key: value for key, value in row.items() if key != 'raw_json'} for row in decorated if row
                  and (not row.get('version') or core in row['headword']+'\n'+row['meaning'] or all(term in row['headword']+'\n'+row['meaning'] for term in terms))]
        if self.governance:
            present = {row['entry_id'] for row in output}
            for row in self.governance.supplement_entries(include_revisions=True):
                if row['entry_id'] in present: continue
                body = row.get('headword','') + '\n' + row.get('meaning','')
                if core not in body and not all(term in body for term in terms): continue
                identifier = row['entry_id']
                output.append({**row, 'id':identifier, 'chunk_id':identifier + ':v' + str(row['version']),
                    'content':body, 'match_kind':'exact' if core in body else 'partial', 'pinyin_by_dialect':row.get('pinyin_by_dialect',{}),
                    'source_row':row.get('source_row',0), 'document_name':row.get('document_name','社群覆核資料')})
        return output[:20]

    def get_entry(self, identifier):
        remote=getattr(self,'remote_knowledge',None)
        if self.governance:
            latest = self.governance.latest(identifier)
            if latest: return {**latest, 'entry_id':identifier}
        if remote and identifier in remote.cache:return remote.cache[identifier]
        if not self.available: return None
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute('SELECT * FROM records'):
                item = dict(row, document_name=row['source_name'], id=row['record_id'], chunk_id=row['record_id'])
                if entry_id(item) == identifier: return self.decorate(item)
        return None

    def dialect_coverage(self):
        if not self.available: return {}
        counts = {'sixian':{'entries':0,'pinyin_entries':0},'hailu':{'entries':0,'pinyin_entries':0}}
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            for (encoded,) in db.execute('SELECT raw_json FROM records'):
                raw = json.loads(encoded)
                for code,column in [('sixian','四縣腔拼音'),('hailu','海陸腔拼音')]:
                    counts[code]['entries'] += 1
                    counts[code]['pinyin_entries'] += bool(str(raw.get(column) or '').strip())
        for data in counts.values(): data['pinyin_coverage'] = data['pinyin_entries'] / max(1,data['entries'])
        return counts

    def sources(self) -> list[dict]:
        if not self.available:
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM sources ORDER BY priority')]

    def writing_terms(self, draft: str, limit: int = 12) -> list[dict]:
        """Match complete idiomatic phrases anywhere in a manuscript, including its end.

        Four-character overlap is only a candidate: the editor receives the actual
        definition and must judge context. Never insert an arbitrary FTS hit.
        """
        if not self.available: return []
        normalized = unicodedata.normalize('NFKC', draft)
        phrases = {part[i:i+n] for part in re.findall(r'[\u3400-\u9fff]+', normalized)
                   for n in range(4, min(12, len(part)) + 1) for i in range(len(part)-n+1)}
        if not phrases: return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT * FROM records WHERE source_name=?', ('徐兆泉客語熟語典',)).fetchall()
        matches = []
        for row in rows:
            head = row['headword']; meaning = unicodedata.normalize('NFKC', row['meaning'])
            overlap = max((n for n in range(4, min(12, len(meaning)) + 1)
                           if any(meaning[i:i+n] in phrases for i in range(len(meaning)-n+1))), default=0)
            exact = len(head) >= 2 and head in normalized
            if exact or overlap:
                matches.append((100 if exact else overlap, row))
        matches.sort(key=lambda item: (-item[0], item[1]['source_row']))
        output = []
        for _, row in matches[:limit]:
            item = self.decorate(dict(row, id=row['record_id'], chunk_id=row['record_id']))
            if item: output.append({key: value for key, value in item.items() if key != 'raw_json'})
        return output
