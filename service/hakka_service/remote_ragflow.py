"""Authenticated RAGFlow inventory, file checks and scoped retrieval."""
import asyncio
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

import httpx


class RagflowError(Exception):pass


def check_document(data,name,expected_size=None):
    report={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'integrity':'failed','warnings':[]}
    if not data:report['reason']='empty_file';return report
    if expected_size and len(data)!=expected_size:report['reason']='size_mismatch';return report
    suffix=Path(name).suffix.lower()
    try:
        if suffix=='.xlsx':
            from openpyxl import load_workbook
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if sum(info.file_size for info in archive.infolist())>250_000_000:raise ValueError('xlsx_uncompressed_too_large')
                if archive.testzip():raise ValueError('zip_crc_failed')
            book=load_workbook(io.BytesIO(data),read_only=True,data_only=False)
            try:
                rows=sum(any(value is not None for value in row) for sheet in book for row in sheet.iter_rows(values_only=True))
                if not rows:raise ValueError('empty_workbook')
                report.update(rows=rows,sheets=len(book.sheetnames))
            finally:book.close()
        elif suffix in {'.md','.txt','.csv','.json','.jsonl'}:
            text=data.decode('utf-8-sig')
            if not text.strip() or '\0' in text:raise ValueError('empty_or_binary_text')
            report['characters']=len(text)
            if '\ufffd' in text:report['warnings'].append('source_contains_unicode_replacement_character')
            if suffix=='.json':json.loads(text)
            if suffix=='.jsonl':
                lines=[line for line in text.splitlines() if line.strip()]
                for line in lines:json.loads(line)
                report['rows']=len(lines)
            if suffix=='.csv':
                reader=csv.reader(io.StringIO(text,newline=''),strict=True)
                header=next(reader);count=0;uneven=0
                for row in reader:
                    if not row:continue
                    count+=1;uneven+=len(row)!=len(header)
                if not header or not count:raise ValueError('empty_csv')
                if uneven:raise ValueError('inconsistent_csv_columns')
                report.update(rows=count,columns=len(header))
        else:report.update(integrity='unverified',reason='unsupported_format');return report
        report['integrity']='passed'
    except Exception as error:
        report['reason']=type(error).__name__
    return report


class RemoteRagflow:
    def __init__(self,base_url,key,*,transport=None):
        self.base=base_url.rstrip('/');self.key=key;self.transport=transport

    async def request(self,method,path,**kwargs):
        if not self.key:raise RagflowError('ragflow_not_configured')
        async with httpx.AsyncClient(headers={'Authorization':'Bearer '+self.key},timeout=90,transport=self.transport) as client:
            response=await client.request(method,self.base+'/api/v1'+path,**kwargs)
            response.raise_for_status();body=response.json()
        if body.get('code')!=0:raise RagflowError('ragflow_business_error_'+str(body.get('code')))
        return body.get('data')

    async def datasets(self):
        result=[]
        for page in range(1,101):
            rows=await self.request('GET','/datasets',params={'page':page,'page_size':100,'include_parsing_status':'true'})
            if not isinstance(rows,list):raise RagflowError('invalid_dataset_list')
            result+=rows
            if len(rows)<100:return result
        raise RagflowError('dataset_list_exceeds_audit_limit')

    async def documents(self,dataset_id):
        result=[]
        for page in range(1,101):
            data=await self.request('GET',f'/datasets/{dataset_id}/documents',params={'page':page,'page_size':100})
            rows=data.get('docs',[]) if isinstance(data,dict) else data
            if not isinstance(rows,list):raise RagflowError('invalid_document_list')
            result+=rows
            if len(rows)<100:return result
        raise RagflowError('document_list_exceeds_audit_limit')

    async def download(self,dataset_id,document_id):
        async with httpx.AsyncClient(headers={'Authorization':'Bearer '+self.key},timeout=90,transport=self.transport) as client:
            async with client.stream('GET',self.base+f'/api/v1/datasets/{dataset_id}/documents/{document_id}') as response:
                response.raise_for_status();parts=[];size=0
                if 'json' in response.headers.get('content-type',''):
                    # JSON is also a valid original document; validate it below.
                    pass
                async for part in response.aiter_bytes():
                    size+=len(part)
                    if size>60_000_000:raise RagflowError('document_exceeds_60mb_audit_limit')
                    parts.append(part)
        return b''.join(parts)

    async def audit(self,directory):
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        semaphore=asyncio.Semaphore(5);groups=[]
        async def inspect(dataset,doc):
            async with semaphore:
                result={key:doc.get(key) for key in ('id','name','run','progress','chunk_count','size','status','update_time','update_date')}
                try:
                    data=await self.download(dataset['id'],doc['id'])
                    result.update(await asyncio.to_thread(check_document,data,doc['name'],doc.get('size')))
                    path=directory/(hashlib.sha256((dataset['id']+doc['id']).encode()).hexdigest()[:24]+Path(doc['name']).suffix.lower())
                    path.write_bytes(data)
                except Exception as error:result.update(integrity='unverified',reason=type(error).__name__)
                result['embedding_ready']=str(doc.get('run'))=='DONE' and float(doc.get('progress',0) or 0)>=1 and int(doc.get('chunk_count',0) or 0)>0 and str(doc.get('status','1'))=='1'
                result['excluded']=bool(re.search(r'徐兆泉.*四縣|^四縣腔辭典',doc.get('name','')))
                result['ready']=result.get('integrity')=='passed' and result['embedding_ready'] and not result['excluded']
                return result
        datasets=await self.datasets()
        for dataset in datasets:
            docs=await self.documents(dataset['id'])
            inspected=await asyncio.gather(*[inspect(dataset,doc) for doc in docs])
            groups.append({'id':dataset['id'],'name':dataset['name'],'embedding_model':dataset.get('embedding_model'),'documents':inspected})
        return {'collections':groups,'limitations':'檔案結構、可解碼性與列數檢查，不等同逐字人工校勘或原始紙本文字正確性。'}

    async def retrieve(self,question,dataset_id,document_ids):
        data=await self.request('POST','/retrieval',json={'question':question,'dataset_ids':[dataset_id],'document_ids':document_ids,'page_size':12,'similarity_threshold':0.2,'top_k':64})
        if not isinstance(data,dict) or not isinstance(data.get('chunks'),list):raise RagflowError('invalid_retrieval')
        allowed=set(document_ids)
        return [row for row in data['chunks'] if row.get('document_id',row.get('doc_id')) in allowed and row.get('dataset_id',row.get('kb_id',dataset_id))==dataset_id]
