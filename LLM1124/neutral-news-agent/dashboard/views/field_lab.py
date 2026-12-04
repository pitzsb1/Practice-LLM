import streamlit as st

from dashboard import lab
from dashboard.components import e, graph, header, html, note, rail, section, table
from dashboard.data_loader import DAY, EVAL, automation_run


def show(research, public, event_id):
    st.caption('LangGraph 실행 경로와 근거 평가 기록')
    if not research:
        note('LOCAL RESEARCH ONLY','실행 콘솔은 로컬 연구 보기에서 사용할 수 있습니다.')
        return
    mode=st.radio('실행 모드',['REPLAY','LIVE','SYNTHETIC'],horizontal=True,key='lab_mode')
    key=mode.lower()
    st.caption({'replay':'저장된 연구 결과를 통해 그래프를 다시 실행합니다. 뉴스 API 호출 0회.',
                'live':'최신 RSS와 NewsAPI.ai를 사용합니다. NewsAPI.ai 최대 10회, 계정 할당 확인 및 실패 시 종료.',
                'synthetic':'가상 근거로 OpenAI 구조화 도구 호출을 검증합니다. 실제 기사와 분리되며 OpenAI 최대 5회.'}[key])
    if st.button('실행 →',key='lab_run',type='primary',disabled=st.session_state.get('lab_busy',False)):
        st.session_state.lab_busy=True
        try:
            with st.spinner(f'{mode} 실행 중 · 결과 기록을 기다리는 중입니다.'):
                result=lab.update_news() if key=='live' else lab.run(key)
            st.session_state[f'lab_result_{key}']=result
        except lab.RunInProgress:
            st.info('다른 실행이 진행 중입니다.')
        except Exception:
            st.error('실행을 시작하거나 완료하지 못했습니다. 환경 설정과 로컬 실행 기록을 확인하세요.')
        finally:
            st.session_state.lab_busy=False
    automatic=automation_run() if key=='live' else {}
    result=automatic or st.session_state.get(f'lab_result_{key}') or lab.archived(key)
    if automatic:
        st.caption(f"{automatic.get('scope','Live')} · 마지막 실제 실행")
        st.write(automatic.get('retrieval_attempts', {}))
        for item in automatic.get('errors', []):
            st.caption(f"{item.get('stage')} · {item.get('reason')}")
    summary=result.get('summary',{})
    history=result.get('history',[])
    usage=result.get('usage',{})
    if not summary:
        note('NO EXECUTION RECORD','이 모드에 저장된 실행 기록이 없습니다.')
        return
    rail([('Archive / session',result.get('scope')),('Mode',mode),('상태',summary.get('execution_status')),
          ('생성 수준',f"Level {summary.get('generation_level',0)}"),('검색 라운드',summary.get('search_round',0)),
          ('처리 시간',f"{summary.get('elapsed_seconds','—')} s")])
    st.text(f"Run {summary.get('run_id','—')} / Event {summary.get('selected_event_id') or '—'}")
    section('01','Execution path')
    if history:
        graph([r['node_name'] for r in history])
        last=history[-1]
        st.text(f"최종 노드 {last.get('node_name')} · 종료 {last.get('decision_reason')}")
    table(['노드','상태','초','입력','출력','다음','결정'],
          [(r.get('node_name'),r.get('execution_status'),r.get('elapsed_seconds'),r.get('input_record_count'),
            r.get('output_record_count'),r.get('selected_next_node'),r.get('decision_reason')) for r in history])
    section('02','API ledger')
    table(['공급자','요청 수','예산'],[(k,v,usage.get('budget',{}).get(k)) for k,v in usage.get('requests',{}).items()])
    token_usage=usage.get('openai_usage',[])
    st.text(f"OpenAI 입력 {sum(x.get('input_tokens',0) for x in token_usage)} / 출력 {sum(x.get('output_tokens',0) for x in token_usage)} 토큰")
    estimate=usage.get('estimated_cost_usd')
    st.text('예상 비용 미확인' if estimate is None else f'예상 비용 USD {estimate:.6f}')
    if summary.get('provider_token_delta') is not None:
        st.text(f"NewsAPI.ai 할당 차감 {summary['provider_token_delta']} 토큰")
    section('03','Execution logs')
    lines=[f"{r.get('started_at')}  {r.get('node_name')}  {r.get('execution_status')}  {r.get('decision_reason')}" for r in history]
    html('<pre class="console">'+e('\n'.join(lines))+'</pre>')
    for r in history:
        if r.get('errors') or r.get('warnings'):
            st.text(f"{r['node_name']} · 오류 {len(r.get('errors',[]))} · 경고 {len(r.get('warnings',[]))}")
    section('04','Graph blueprint')
    graph(['collection','discovery','selection','retrieval','content_validation','analysis','framing',
           'verification','evidence_decision','synthesis','output_validation','final'])
    graph(['evidence_decision','additional','content_validation'])
    graph(['output_validation','synthesis'])
    st.caption('추가 근거가 있으면 콘텐츠 검증으로 이동합니다. 생성 검증 실패 시 재생성 분기가 있습니다.')
    p=EVAL/'agent_integration'/DAY/'compiled_graph.mmd'
    if p.is_file():
        with st.expander('컴파일된 LangGraph Mermaid'):
            st.code(p.read_text(encoding='utf-8'),language='text')
