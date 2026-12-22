"""Publish only audited collection metadata and one dedicated product profile."""
import argparse
import asyncio
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'service'))
from dotenv import load_dotenv
from hakka_service.remote_profile import HakkaProfileClient

async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--env-file',type=Path,required=True);parser.add_argument('--audit',type=Path,required=True);parser.add_argument('--manifest',type=Path,required=True)
    args=parser.parse_args();load_dotenv(args.env_file)
    manifest=json.loads(args.audit.read_text(encoding='utf-8'))
    found=[(group,doc) for group in manifest['collections'] for doc in group['documents'] if '熟語典' in doc['name'] and doc['ready']]
    if len(found)!=1:raise SystemExit('Exactly one audited, embedding-ready priority dictionary must be selected.')
    group,doc=found[0]
    manifest.update(priority_dictionary={'collection_id':group['id'],'collection_name':group['name'],'document_id':doc['id'],'document_name':doc['name']},audit_version=1,audited_at=datetime.now(timezone.utc).isoformat())
    profile=await HakkaProfileClient(os.environ.get('HAKKA_TESTUI_GATEWAY_URL','https://hakkagpt.ouob.net'),os.environ['HAKKA_TESTUI_API_KEY']).ensure(manifest)
    manifest['profile_id']=profile['profile_id']
    args.manifest.parent.mkdir(parents=True,exist_ok=True)
    args.manifest.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    (args.manifest.parent/'system-prompt.txt').write_text(profile['system_prompt'],encoding='utf-8')
    print(json.dumps({'profile_id':profile['profile_id'],'name':profile['name'],'priority_dictionary':manifest['priority_dictionary'],'collections':len(manifest['collections']),'ready_documents':sum(doc['ready'] for group in manifest['collections'] for doc in group['documents'])},ensure_ascii=False))

if __name__=='__main__':asyncio.run(main())
