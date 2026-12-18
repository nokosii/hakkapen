"""Import the user's preferred original files without modifying them. Requires openpyxl."""
from contextlib import closing
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'service'))
from hakka_service.priority_knowledge import tokens

SOURCES = [
 ('徐兆泉客語熟語典.xlsx', '徐兆泉客語熟語典', '客語漢字', '華語解釋'),
]


def rows(path):
 if path.suffix == '.xlsx':
  book = openpyxl.load_workbook(path, read_only=True, data_only=True)
  try:
   for sheet in book:
    values = iter(sheet.values)
    headers = [str(value).strip() if value is not None else f'原始欄{n+1}' for n,value in enumerate(next(values))]
    for number, row in enumerate(values, 2):
     yield sheet.title, number, {key: value for key,value in zip(headers,row) if value is not None and str(value).strip()}
  finally: book.close()
 else:
  with path.open(encoding='utf-8-sig',newline='') as stream:
   for number,row in enumerate(csv.DictReader(stream),2):
    yield '',number,{key:value for key,value in row.items() if value and str(value).strip()}


def parts(text, size=1800):
 # Never change words. Long articles are split, with a short overlapping context.
 for start in range(0,len(text),size-160):
  yield text[start:start+size]
  if start+size >= len(text):break


def build(root, output):
 output.mkdir(parents=True,exist_ok=True)
 dbfile=output/'priority-knowledge.sqlite3'
 temporary=output/'priority-knowledge.building.sqlite3'
 temporary.unlink(missing_ok=True)
 manifest=[]
 with closing(sqlite3.connect(temporary)) as db:
  db.executescript('''CREATE TABLE records(record_id TEXT UNIQUE,source_name TEXT,source_file TEXT,sheet TEXT,source_row INTEGER,part INTEGER,source_priority INTEGER,headword TEXT,meaning TEXT,content TEXT,raw_json TEXT);
   CREATE TABLE sources(priority INTEGER,source_name TEXT,file_name TEXT,sha256 TEXT,source_rows INTEGER,chunks INTEGER);
   CREATE VIRTUAL TABLE search USING fts5(headword,meaning,body,tokenize='unicode61');''')
  for priority,(filename,label,headkey,meaningkey) in enumerate(SOURCES,1):
   path=root/filename;digest=hashlib.sha256(path.read_bytes()).hexdigest();count=0;chunks=0
   jsonpath=output/(label+'.jsonl')
   with jsonpath.open('w',encoding='utf-8') as exported:
    for sheet,number,raw in rows(path):
     if not raw:continue
     count+=1
     head=str(raw.get(headkey,''));meaning=str(raw.get(meaningkey,''))
     # Preserve original fields, including original pinyin, in raw_json for auditing.
     # Explicit pinyin columns are not exposed in default answer excerpts.
     body='\n'.join(f'{key}：{value}' for key,value in raw.items() if '拼音' not in key and key not in ('字元數','原始欄7','原始欄8','原始欄9'))
     if not body.strip():continue
     for part,text in enumerate(parts(body),1):
      identity=f'{digest}:{sheet}:{number}:{part}';record_id=hashlib.sha256(identity.encode()).hexdigest()[:32]
      content=f'資料來源：{label}\n原始檔：{filename}\n定位：{sheet or "CSV"} 第{number}列 第{part}段\n'+text
      record={'record_id':record_id,'source_name':label,'source_file':filename,'sheet':sheet,'source_row':number,'part':part,'source_priority':priority,'headword':head,'meaning':meaning,'content':content,'raw':raw}
      cursor=db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?)',(record_id,label,filename,sheet,number,part,priority,head,meaning,content,json.dumps(raw,ensure_ascii=False,default=str)))
      db.execute('INSERT INTO search(rowid,headword,meaning,body) VALUES(?,?,?,?)',(cursor.lastrowid,' '.join(tokens(head)),' '.join(tokens(meaning)),' '.join(tokens(text))))
      exported.write(json.dumps(record,ensure_ascii=False,default=str)+'\n');chunks+=1
   entry={'priority':priority,'source_name':label,'file_name':filename,'sha256':digest,'source_rows':count,'chunks':chunks}
   manifest.append(entry)
   db.execute('INSERT INTO sources VALUES(?,?,?,?,?,?)',tuple(entry.values()))
  db.execute("INSERT INTO search(search) VALUES('optimize')")
  assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  db.commit()
 temporary.replace(dbfile)
 (output/'manifest.json').write_text(json.dumps({'sources':manifest,'total_chunks':sum(row['chunks'] for row in manifest),'originals_modified':False},ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'database':str(dbfile),'sources':manifest},ensure_ascii=False,indent=2))


if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--input-root',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args();build(args.input_root,args.output)
