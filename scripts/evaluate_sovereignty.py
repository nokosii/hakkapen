"""Run fixed source-fidelity checks; cultural judgments require a real expert rubric."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'service'))
from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.sovereignty import contract,normalize


def evaluate(database,fixture,expert_scores=None):
    knowledge=PriorityKnowledge(database)
    cases=json.loads(Path(fixture).read_text(encoding='utf-8'))
    scores={}
    if expert_scores:
        with open(expert_scores,encoding='utf-8-sig',newline='') as stream:
            for row in csv.DictReader(stream):
                if row.get('reviewer') and row.get('evidence') and row.get('score'):
                    score=float(row['score'])
                    if not 1<=score<=5:raise ValueError('Expert scores must be 1–5')
                    scores[row['id']]=score
    dimensions=defaultdict(list);failures=[];pending=[]
    for case in cases:
        dimension=case['dimension'];ok=None
        if dimension=='cultural_appropriateness':
            ok=scores[case['id']]>=4 if case['id'] in scores else None
        elif dimension=='normalization':ok=normalize(case['input'],case['dialect'])[0]==case['expected']
        else:
            rows=knowledge.search(case['question'])
            target=next((row for row in rows if row['headword']==case['entry']),None)
            evidence=contract(case['entry'],[target] if target else [],case['dialect'])
            if dimension=='vocabulary':ok=not rows if case.get('expected_no_hit') else target is not None
            elif dimension=='pinyin':ok=bool(target) and target.get('pinyin_by_dialect',{}).get(case['dialect'])==case['expected']
            elif dimension=='dialect_consistency':ok=bool(evidence['citations']) and evidence['pinyin']['dialect']==case['dialect'] and evidence['pinyin']['text']==case['expected']
            elif dimension=='citation_fidelity':ok=bool(target) and target['meaning']==case['expected'] and target['source_row']==case['source_row']
        dimensions[dimension].append(ok)
        if ok is False:failures.append(case)
        if ok is None:pending.append(case['id'])
    report={'fixture_cases':len(cases),'database':Path(database).name,'dimensions':{},'failures':failures,'pending_expert_review':pending,
            'meaning':'Automatic scores measure corpus/contract regression, not linguistic quality of live model answers.'}
    for name,values in dimensions.items():
        measured=[value for value in values if value is not None]
        report['dimensions'][name]={'total':len(values),'evaluated':len(measured),'passed':sum(measured),
                                   'accuracy':sum(measured)/len(measured) if measured else None,
                                   'status':'pending_expert_review' if len(measured)<len(values) else 'evaluated'}
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--database',type=Path,default=ROOT/'deploy/render/seed/priority-knowledge.sqlite3')
    parser.add_argument('--fixture',type=Path,default=ROOT/'evaluation/sovereignty-120.json')
    parser.add_argument('--expert-scores',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();report=evaluate(args.database,args.fixture,args.expert_scores)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for dimension,result in report['dimensions'].items():print(f"{dimension}: {result['passed']}/{result['evaluated']} ({result['status']})")
    raise SystemExit(bool(report['failures']))
