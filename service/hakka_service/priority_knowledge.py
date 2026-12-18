"""Read-only, source-traceable local knowledge retrieval before external RAG."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from .retrieval_queries import retrieval_queries


def tokens(text: str) -> list[str]:
    parts = re.findall(r"[\u3400-\u9fff\U00020000-\U0003134f]+|[a-z0-9]+", unicodedata.normalize('NFKC', text).lower())
    result = []
    for part in parts:
        result.extend([part] if part.isascii() or len(part) < 2 else [part[i:i+2] for i in range(len(part)-1)])
    return list(dict.fromkeys(result))


class PriorityKnowledge:
    def __init__(self, path: str | Path):
        self.path = Path(path) if path else None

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
        return [{
            'id': row['record_id'], 'chunk_id': row['record_id'],
            'content': row['content'], 'headword': row['headword'],
            'meaning': row['meaning'], 'document_name': row['source_name'],
            'source_file': row['source_file'], 'sheet': row['sheet'], 'source_row': row['source_row'],
            'source_priority': row['source_priority'], 'retrieval_backend': 'local_priority',
            'match_kind': 'exact' if exact else 'cross_reference' if row['record_id'] in cross_references else 'partial',
        } for _, row, exact in ranked[:max(1, min(limit, 20))]]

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
        return [{'headword': row['headword'], 'meaning': row['meaning'], 'id': row['record_id']}
                for _, row in matches[:limit]]
