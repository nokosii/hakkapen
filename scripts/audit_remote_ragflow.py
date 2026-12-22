"""Read-only audit: no uploads, deletes, reparsing or embedding changes."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'service'))
from dotenv import load_dotenv
from hakka_service.remote_ragflow import RemoteRagflow

async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--env-file',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();load_dotenv(args.env_file)
    client=RemoteRagflow(os.environ.get('RAGFLOW_API_URL','https://ragflow.ouob.net'),os.environ.get('RAGFLOW_API_KEY',''))
    report=await client.audit(args.output.parent/'ragflow-originals')
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for group in report['collections']:
        print(json.dumps({'collection':group['name'],'id':group['id'],'documents':len(group['documents']),'ready':sum(doc['ready'] for doc in group['documents']),'issues':[{k:doc.get(k) for k in ('id','name','run','integrity','reason','excluded')} for doc in group['documents'] if not doc['ready']]},ensure_ascii=False),flush=True)

if __name__=='__main__':asyncio.run(main())
