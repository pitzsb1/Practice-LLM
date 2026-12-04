"""Single entry point for local graph execution and export."""
import csv
import json
from pathlib import Path
from time import perf_counter
from tempfile import NamedTemporaryFile

from workflows.news_agent import Budget, LIMITS, NewsAgent


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+'\n'
    pending = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix=f'.{path.name}.', suffix='.tmp', delete=False) as handle:
            pending = Path(handle.name)
            handle.write(payload)
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def csv_save(path, rows):
    if not rows:
        return
    with path.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run_agent(root, mode, *, budget=None, client=None, day='2026-11-30', output_root=None):
    root = Path(root)
    agent = NewsAgent(root,mode,day,budget,client)
    begin = perf_counter()
    state = agent.run()
    news = agent.work.get('news')
    # Persistent projection includes only operational metadata. Private derivatives
    # are exported individually when their source policy permits the experiment.
    summary = {k:state.get(k) for k in ('run_id','execution_mode','execution_status',
               'selected_event_id','generation_level','search_round','generation_retry_count','completed_at')}
    summary.update(elapsed_seconds=round(perf_counter()-begin,3), api_usage=state['api_usage'],
                   selected_event_title=agent.work.get('selected_event_title') if mode!='live' else None,
                   rss_sources_attempted=agent.work.get('rss_sources_attempted',0),
                   rss_results=agent.work.get('rss_http_results',[]),
                   provider_quota_before=agent.work.get('quota_before'),
                   provider_errors=agent.work.get('provider_errors',[]),
                   confirmed_independent_origins=0, public_news_count=0)
    if mode == 'live':
        fields = ('event_id', 'event_date', 'article_count', 'source_count', 'country_count')
        summary['discovery_events'] = [
            {key: event.get(key) for key in fields}
            for event in agent.work.get('discovered_events', [])
        ]
    if state['api_usage']['newsapi_ai'] and agent.work.get('search_stopped') != 'provider_http_or_response_error' and  agent.budget.counts['newsapi_ai']<LIMITS['newsapi_ai']:
        after=agent.provider('usage',{})
        summary['provider_quota_after']={'available':after.get('availableTokens'),'used':after.get('usedTokens')}
        old=(summary['provider_quota_before'] or {}).get('used')
        new=after.get('usedTokens')
        summary['provider_token_delta']=new-old if isinstance(old,int) and isinstance(new,int) else None
        state['api_usage']['newsapi_ai']=agent.budget.counts['newsapi_ai']-agent.start_counts['newsapi_ai']
        summary['api_usage']=state['api_usage']
    summary['cost_usd_estimate']=sum(
        (x['input_tokens']*.75+x['output_tokens']*4.5)/1_000_000 for x in agent.budget.usage
    ) if mode=='synthetic' else None if state['api_usage']['newsapi_ai'] else 0
    target = (Path(output_root) if output_root is not None else root/'data/processed/agent_runs')/day/mode
    # A live private draft is returned to the caller in memory only. Replay uses
    # scoped Phase 09 output and synthetic has no publisher material.
    exported_news=news if mode in ('replay','synthetic') else None
    public = [exported_news] if (mode != 'synthetic' and exported_news
                                  and exported_news['display_permission']=='allowed') else []
    summary['public_news_count']=len(public)
    docs={'run_summary':summary, 'node_execution_history':state['node_execution_history'],
          'decision_history':state['decision_history'],'final_state':state,
          'final_news':{'private_preview':exported_news,'public_news':public,
                        'withheld_from_disk':bool(news and mode=='live'),'execution_mode':mode},
          'api_usage':{'requests':state['api_usage'],'budget':LIMITS,
                       'openai_usage':agent.budget.usage if mode=='synthetic' else [],
                       'estimated_cost_usd':summary['cost_usd_estimate']},
          'validation_results':agent.work.get('validation',{}) if mode!='live' else {
                k:v for k,v in agent.work.get('validation',{}).items() if k!='generated_sentence'}}
    for name,obj in docs.items():
        save(target/(name+'.json'),obj)
    return summary, state, news, agent.work.get('function_result', {})


def checkpoint_test(root):
    agent=NewsAgent(root,'replay')
    paused=agent.graph.invoke(agent.initial(),agent.config,interrupt_before=['retrieval'])
    pending=agent.graph.get_state(agent.config).next
    resumed=agent.graph.invoke(None,agent.config)
    agent.clear_transient()
    checkpoints=list(agent.graph.get_state_history(agent.config))
    checked=all(not {'bodies','article_metadata','article_analyses','synthesis_input'} & set(x.values)
                for x in checkpoints)
    return {'pending':list(pending),'resumed_status':resumed['execution_status'],
            'same_thread':paused['thread_id']==resumed['thread_id'],'checkpoints_checked':len(checkpoints),
            'checkpoint_content_filter_passed':checked,'scope':'same_process_langgraph_in_memory',
            'persistent_projection':'operational final_state.json, not a cross-process resume file'}


def durable_checkpoint_test(root, database):
    """Reopen a SQLite thread and rebuild Replay metadata from permitted disk artifacts."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    with SqliteSaver.from_conn_string(str(database)) as saver:
        agent = NewsAgent(root,'replay',checkpointer=saver)
        config = agent.config
        agent.graph.invoke(agent.initial(),config,interrupt_before=['retrieval'])
        pending = agent.graph.get_state(config).next

    with SqliteSaver.from_conn_string(str(database)) as saver:
        restored = NewsAgent(root,'replay',checkpointer=saver)
        snapshot = restored.graph.get_state(config)
        restored.work['event'] = next(
            x for x in restored.phase_file('framing_comparison','selected_events.json')
            if x['event_id'] == snapshot.values['selected_event_id']
        )
        final = restored.graph.invoke(None,config)
        snapshots = list(restored.graph.get_state_history(config))
    return {'pending':list(pending), 'resumed_status':final['execution_status'],
            'same_thread':snapshot.values['thread_id']==final['thread_id'],
            'checkpoints_checked':len(snapshots), 'checkpoint_content_filter_passed':all(
                not {'bodies','article_metadata','article_analyses','synthesis_input'} & set(s.values)
                for s in snapshots), 'scope':'SQLite reopened with a fresh Replay runner'}
