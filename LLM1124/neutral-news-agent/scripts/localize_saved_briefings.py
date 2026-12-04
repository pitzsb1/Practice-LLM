"""Generate a separate Korean presentation version from approved saved evidence."""
from datetime import datetime, timezone
import json
from pathlib import Path

from dotenv import dotenv_values
from openai import OpenAI

from tools.official_source_retriever import registry
from workflows.agent_runner import save
from workflows.korean_briefing import localize

ROOT=Path(__file__).resolve().parents[1]
log=ROOT/'outputs/logs/korean_briefing_localization.json'
prior=json.loads(log.read_text()) if log.exists() else {'requests':0,'usage':[]}
key=dotenv_values(ROOT/'.env').get('OPENAI_API_KEY')
if not key:
    raise SystemExit('OpenAI 키를 확인할 수 없습니다')
def reserve():
    if prior['requests']>=5:
        raise RuntimeError('localization_budget_exhausted')
    prior['requests']+=1
    save(log,prior)
def usage(value):
    if value:
        prior['usage'].append(value.model_dump())
        save(log,prior)
base=ROOT/'data/processed/automated_pipeline'
records=list(json.loads((base/'feed.json').read_text()).values())
def audit(drafts,reviews):
    prior.setdefault('attempts',[]).append({'drafts':drafts,'reviews':reviews})
    save(log,prior)
result=localize(records,registry(ROOT),OpenAI(api_key=key,max_retries=0,timeout=45),reserve,usage,audit)
path=base/'korean_presentations.json'
previous=json.loads(path.read_text()) if path.exists() else {}
save(path,previous | result)
prior.update(accepted=list(result), completed_at=datetime.now(timezone.utc).isoformat())
save(log,prior)
print('accepted',len(result),'of',len(records),'requests',prior['requests'])
