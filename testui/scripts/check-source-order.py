"""Live source-order diagnostics; run with the service Python environment from testui/."""
import concurrent.futures
import json
import os
from pathlib import Path
import time
import uuid
import httpx

EXAMPLES = [
 '請教我三句日常生活常用的客語問候，並說明使用情境。',
 '請幫我把「我家門前的樹上有一隻麻雀，池塘裡的蝌蚪變成青蛙了」翻成客語。',
 '不同腔調的客語中湯圓怎麼說',
 '請介紹客庄「擐雞酒」的習俗',
]
def run(question, base, key):
 user='source-order-'+str(uuid.uuid4())
 headers={'Authorization':'Bearer '+key,'X-User-ID':user}
 with httpx.Client(timeout=90) as client:
  response=client.post(base+'/sessions',headers=headers,json={});response.raise_for_status()
  session=response.json()['session_id'];kind='';status='unknown'
  with client.stream('POST',base+'/text/stream',headers=headers,json={'session_id':session,'request_id':str(uuid.uuid4()),'text':question}) as response:
   response.raise_for_status()
   for line in response.iter_lines():
    if line.startswith('event:'):kind=line[6:].strip()
    elif line.startswith('data:') and kind=='final':
     status=json.loads(line[5:]).get('status');break
  response=client.get(base+'/sessions/'+session+'/messages',headers=headers);response.raise_for_status()
  tools=[block.get('name') for message in response.json().get('items',[]) if isinstance(message.get('content'),list) for block in message['content'] if block.get('type')=='tool_call']
  phase=0;violations=[]
  for tool in tools:
   if tool=='mcp__ragflow__ragflow_retrieval':phase=max(phase,1)
   elif tool in ['hakka_translate','hakka_to_chinese']:
    if phase<1:violations.append('translation_before_rag')
    phase=max(phase,2)
   elif tool in ['search_web','read_url']:
    if phase<1:violations.append('web_before_rag')
    if phase<2:violations.append('web_before_translation')
  if 'mcp__ragflow__ragflow_retrieval' not in tools:violations.append('no_rag_call')
  return {'question':question,'session_id':session,'status':status,'tools':tools,'violations':list(dict.fromkeys(violations))}

def main():
 settings=dict(line.split('=',1) for line in Path('.env').read_text(encoding='utf-8').splitlines() if '=' in line and not line.startswith('#')) if Path('.env').exists() else {}
 base=os.environ.get('HAKKA_TESTUI_GATEWAY_URL',settings.get('HAKKA_TESTUI_GATEWAY_URL','https://hakkagpt.ouob.net')).rstrip('/')+'/api/v2/assistant'
 key=os.environ.get('HAKKA_TESTUI_API_KEY',settings.get('HAKKA_TESTUI_API_KEY',''))
 if not key:raise SystemExit('Set HAKKA_TESTUI_API_KEY on the server; never embed it in browser code.')
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
  results=list(pool.map(lambda q:run(q,base,key),EXAMPLES))
 output=Path('test-results/source-order-live.json');output.parent.mkdir(parents=True,exist_ok=True)
 output.write_text(json.dumps({'gateway':base,'checked_at':time.time(),'results':results},ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps(results,ensure_ascii=False,indent=2))
 if any(r['violations'] for r in results):raise SystemExit(1)
if __name__=='__main__':main()
