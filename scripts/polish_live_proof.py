"""Run an actual local dictionary + HakkaGPT manuscript edit; no credentials printed."""
import asyncio
import json
from pathlib import Path
import httpx

async def main():
    draft = '星期六，我和阿婆在家裡整理房間。弟弟不小心打破了花瓶，阿爸很生氣。我本來想幫忙，卻多說了幾句，反而火上加油。阿婆提醒我，先把地上的碎片掃乾淨，再慢慢解釋。我拿起掃把，也學著先聽別人說完。'
    async with httpx.AsyncClient(timeout=180) as client:
        response = await client.post('http://127.0.0.1:8051/writing/polish', json={'draft': draft, 'role': 'writer'})
    result = response.json()
    report = {'status': response.status_code, 'original': draft, **result}
    path = Path('C:/Codex/HakkaGPT/outputs/priority-knowledge/polish-live-report.json')
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if response.status_code != 200: raise SystemExit(1)
    if '火缽添油' not in result['text']: raise SystemExit('Grounded idiom was not used')
    assert result['trace'][0]['stage'] == 'priority_knowledge'
    assert result['trace'][1]['evidence']['remote_tools'] == []

if __name__ == '__main__': asyncio.run(main())
