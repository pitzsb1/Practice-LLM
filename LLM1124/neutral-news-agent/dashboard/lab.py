"""Run only from an explicit UI action. Keep research archives read-only."""
from pathlib import Path
import os
import sys
from threading import Lock
from uuid import uuid4

from dashboard.data_loader import ROOT, DAY, phase, obj, records

_LOCK = Lock()
_MODES = {'replay','live','synthetic'}


class RunInProgress(RuntimeError):
    pass


def archived(mode):
    if mode not in _MODES:
        return {}
    return {
        'summary':obj(phase('agent_runs',f'{mode}/run_summary.json',{})),
        'history':records(phase('agent_runs',f'{mode}/node_execution_history.json',[])),
        'usage':obj(phase('agent_runs',f'{mode}/api_usage.json',{})),
        'scope':'Phase 10 저장 실행',
    }


def run(mode, root=ROOT):
    if mode not in _MODES:
        raise ValueError('invalid_mode')
    if not _LOCK.acquire(blocking=False):
        raise RunInProgress('another_run_in_progress')
    try:
        root=Path(root)
        src=str(root/'src')
        if src not in sys.path:
            sys.path.insert(0,src)
        os.environ['LANGSMITH_TRACING']='false'
        os.environ['LANGCHAIN_TRACING_V2']='false'
        from workflows.agent_runner import run_agent
        from workflows.news_agent import Budget
        client=None
        if mode=='synthetic':
            from dotenv import dotenv_values
            from openai import OpenAI
            key=dotenv_values(root/'.env').get('OPENAI_API_KEY')
            if not key:
                raise ValueError('missing_openai_key')
            client=OpenAI(api_key=key,max_retries=0,timeout=35)
        elif mode=='live':
            from dotenv import dotenv_values
            if not dotenv_values(root/'.env').get('NEWSAPI_AI_KEY'):
                raise ValueError('missing_newsapi_key')
        path=root/'outputs/dashboard_runs'/uuid4().hex
        budget=Budget()
        summary,state,_,_=run_agent(root,mode,budget=budget,client=client,day=DAY,output_root=path)
        # Return only operational data to Streamlit session state.
        return {'summary':summary,'history':state['node_execution_history'],
                'usage':{'requests':state['api_usage'],'budget':state['api_budget'],
                         'openai_usage':budget.usage,'estimated_cost_usd':summary.get('cost_usd_estimate')},
                'scope':'현재 세션 실행'}
    finally:
        _LOCK.release()


def update_news(progress=None, root=ROOT, *, open_license=False):
    if not _LOCK.acquire(blocking=False):
        raise RunInProgress('another_run_in_progress')
    try:
        root = Path(root)
        src = str(root/'src')
        if src not in sys.path:
            sys.path.insert(0,src)
        os.environ['LANGSMITH_TRACING']='false'
        os.environ['LANGCHAIN_TRACING_V2']='false'
        if open_license:
            from workflows.open_license_validation import run_open_license
            return run_open_license(root,progress)
        from workflows.data_bottleneck import run_bottleneck
        return run_bottleneck(root,progress)
    finally:
        _LOCK.release()
