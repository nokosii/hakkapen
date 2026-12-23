"""Evidence contracts, source-preserving pinyin, configurable spelling and sentence diffs."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import re


def resource(name, default):
    root = Path(os.environ.get('HAKKA_SHARED_RULES_DIR', Path(__file__).resolve().parents[2] / 'deploy/render/hakka'))
    path = root / name
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else default


def sovereignty_prompt():
    policy = resource('sovereignty-prompt.json', {})
    return '\n'.join(policy.get('principles', []))


def normalize(text, dialect='sixian'):
    changes = []
    for rule in resource('normalization.json', []):
        if '*' not in rule['dialects'] and dialect not in rule['dialects']: continue
        count = text.count(rule['from'])
        if count:
            text = text.replace(rule['from'], rule['to'])
            changes.append({**rule, 'count': count})
    return text, changes


def dialect_for(question):
    explicit=re.search(r'(?:客語腔調[：:]\s*|翻(?:成|譯成|為)\s*)(四縣|海陸)',question)
    if explicit:return 'hailu' if explicit[1]=='海陸' else 'sixian'
    return 'hailu' if re.search(r'海陸', question) else 'sixian'


def pinyin_requested(question):
    return bool(re.search(r'拼音|標音|羅馬字', question) and not re.search(r'不要.{0,5}拼音|不附拼音|無須拼音', question))


def empty_pinyin(dialect='sixian', requested=False):
    return {'system': '未取得核定拼音', 'dialect': dialect, 'text': '', 'verified': False, 'requested': requested}


def entry_id(chunk):
    stable = '|'.join(str(chunk.get(key, '')) for key in ('document_name', 'sheet', 'source_row'))
    return hashlib.sha256(stable.encode()).hexdigest()[:24]


def source_fields(raw):
    return {
        'pinyin_by_dialect': {'sixian': str(raw.get('四縣腔拼音') or '').strip(), 'hailu': str(raw.get('海陸腔拼音') or '').strip()},
        'region': str(raw.get('地區') or raw.get('地域') or '未標示'),
        'example': str(raw.get('客語例句') or '').strip(),
    }


def used_entry(text, row, dialect='sixian'):
    head=row.get('headword','')
    if head in text and head:return head
    return next((normalize(part.strip(),dialect)[0] for part in re.split(r'[∕／/]',head)
                 if part.strip() and normalize(part.strip(),dialect)[0] in text),'')


def citation(chunk, dialect='sixian'):
    if chunk.get('remote_excerpt') and not chunk.get('headword'):
        return {'source_id':chunk['chunk_id'],'entry_id':chunk['entry_id'],'source_name':chunk['document_name'],
                'entry':chunk['document_name'],'gloss':chunk['content'],'source_type':'knowledge','binding':'excerpt','entry_is_word':False,
                'collection_id':chunk['collection_id'],'collection_name':chunk['collection_name'],'document_id':chunk['document_id'],
                'source_level':chunk['source_level'],'dialect':chunk.get('source_dialect','unknown'),'region':chunk['region'],'license_status':chunk['license_status'],
                'review_status':chunk['review_status'],'pinyin':empty_pinyin(dialect),'version':chunk.get('version',1)}
    if 'headword' not in chunk:
        return {'source_id': chunk.get('url', ''), 'source_name': chunk.get('title', '網路資料'),
                'entry': chunk.get('title', '網路資料'), 'gloss': chunk.get('snippet', ''), 'dialect': dialect,
                'region': '未標示', 'source_level': 'L4', 'license_status': '原站授權條款', 'review_status': '網路來源，未覆核',
                'url': chunk.get('url', ''), 'source_type': 'web', 'pinyin': empty_pinyin(dialect)}
    pinyin = chunk.get('pinyin_by_dialect', {}).get(dialect, '')
    return {'source_id': chunk.get('chunk_id', chunk.get('id', '')), 'entry_id': chunk.get('entry_id', entry_id(chunk)),
            'source_name': chunk.get('document_name', '未標示來源'), 'entry': chunk.get('headword', ''), 'gloss': chunk.get('meaning', ''),
            'dialect': dialect, 'region': chunk.get('region', '未標示'), 'source_level': chunk.get('source_level', 'L1' if chunk.get('document_name') == '徐兆泉客語熟語典' else 'L4'),
            'license_status': chunk.get('license_status', '使用者提供；授權範圍待登錄'),
            'source_type': 'knowledge',
            'source_row': chunk.get('source_row'), 'sheet': chunk.get('sheet', ''), 'version': chunk.get('version', 1),
            'relevance_score': chunk.get('relevance_score',0), 'attribution':chunk.get('attribution',''),
            'review_status': '多元說法／覆核中' if chunk.get('status') == 'disputed' else chunk.get('review_status','原典資料，尚無社群覆核'),
            'display_entry':chunk.get('display_entry',normalize(chunk.get('headword',''),dialect)[0]),
            'collection_id':chunk.get('collection_id'),'collection_name':chunk.get('collection_name'),'document_id':chunk.get('document_id'),
            'binding':'excerpt' if chunk.get('citation_bound') else 'word',
            'pinyin': {'system': chunk.get('pinyin_system', '徐兆泉辭典原載調符（未轉換）'), 'dialect': dialect,
                       'text': pinyin, 'verified': bool(pinyin) and chunk.get('pinyin_verified', False), 'requested': True}}


def contract(text, sources=(), dialect='sixian', requested=False, pinyin=None, retrieved=0):
    citations = [citation({**row,'display_entry':normalize(used_entry(text,row,dialect),dialect)[0]},dialect)
                 if row.get('headword') else citation(row,dialect)
                 for row in sources if row.get('citation_bound') or (not row.get('remote_excerpt') and not row.get('headword')) or used_entry(text,row,dialect)]
    bound = [row for row in citations if row['source_type'] == 'knowledge']
    base = pinyin or empty_pinyin(dialect, requested)
    if bound:
        readings = [f"{row['entry']}：{row['pinyin']['text']}" for row in bound if row['pinyin']['text']]
        base = {'system': '原典調符拼音（保留各來源體系）', 'dialect': dialect, 'text': '\n'.join(readings),
                'verified': len(readings) == len(bound) and all(row['pinyin']['verified'] for row in bound), 'requested': requested}
    candidates = [{**row, 'id': row.get('entry_id', row['source_id']), 'word': row.get('display_entry',row['entry']), 'meaning': row['gloss'], 'language':'hak',
                   'context': row['gloss'], 'difference': '本筆原典的說明重點：'+row['gloss'].split('。')[0]+'。請與其他候選的原典情境比較；原典未區分的語氣或腔調差異仍待查證。',
                   'rank_reason': f"{row['source_level']}；完整詞義吻合優先，同級依原典次序"} for row in bound if row.get('entry_is_word',True)][:4]
    return {'citations': citations, 'grounding_status': 'hit' if bound else 'partial' if retrieved else 'no_hit',
            'pinyin': base, 'candidates': candidates, 'prompt_version': 'sovereignty-1',
            'grounding_message': '' if bound else '知識庫未命中，以下為模型生成，請自行查證' if not retrieved else '知識庫資料僅部分相關，生成內容仍須查證'}


def sentence_diff(original, edited, terms=()):
    split = lambda text: [part for part in re.split(r'(?<=[。！？\n])', text) if part]
    before, after = split(original), split(edited)
    rows = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        old, new = before[a:b], after[c:d]
        for i in range(max(len(old), len(new))):
            left = old[i] if i < len(old) else ''
            right = new[i] if i < len(new) else ''
            operations = []
            for kind, x, y, u, v in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
                if kind in {'equal', 'delete', 'replace'} and left[x:y]: operations.append({'type': 'equal' if kind == 'equal' else 'delete', 'text': left[x:y]})
                if kind in {'insert', 'replace'} and right[u:v]: operations.append({'type': 'insert', 'text': right[u:v]})
            reasons = [rule['reason'] for rule in resource('normalization.json', []) if rule['from'] in left and rule['to'] in right]
            reasons += [f"詞彙替換：採用「{term['headword']}」，原典釋義：{term['meaning']}" for term in terms if term['headword'] in right and term['headword'] not in left]
            if left != right and not reasons:
                same_words = re.sub(r'\W','',left)==re.sub(r'\W','',right)
                reasons = ['標點與空白調整。' if same_words else '語句重寫：調整表達與語序；此為生成建議，請核對原意與腔調。']
            rows.append({'id': str(len(rows)), 'before': left, 'after': right, 'changed': left != right, 'operations': operations, 'reasons': reasons})
    similarity = difflib.SequenceMatcher(None, original, edited, autojunk=False).ratio()
    return {'sentences': rows, 'similarity': similarity, 'substantive_change': similarity <= 0.95,
            'message': '本次未實質修改；原稿已相近，僅保留必要用字或標點調整。' if similarity > 0.95 else '請逐句檢視修改及理由，再決定套用。'}
