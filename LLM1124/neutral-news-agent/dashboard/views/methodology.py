from dashboard.views import field_lab
from collections import defaultdict
import streamlit as st

from dashboard.components import bars, graph, header, rail, section, table
from dashboard.data_loader import DAY, EVAL, csv_rows, obj, read

METRICS = {
    'citation_coverage':'Citation Coverage', 'evidence_support_rate':'Evidence Support Rate',
    'unsupported_statement_rate':'Unsupported Statement Rate', 'information_coverage':'Information Coverage',
    'attribution_preservation_rate':'Attribution Preservation','source_count_error':'Source Count Error',
}


def show(research, public, event_id):
    header('05','THE METHOD BEHIND THE NEWS.','뉴스 수집부터 출력 검증까지의 구조와 통제된 합성 사례 평가를 공개합니다.')
    base=EVAL/'performance'/DAY
    summary=obj(read(base/'final_evaluation_summary.json',{}))
    section('01','Research architecture')
    graph(['News Collection','Event Discovery','Content Retrieval','Article Analysis','Framing Comparison',
           'Cross-Verification','Conditional Retrieval','Neutral Synthesis','Output Validation'])
    section('02','Method comparison')
    st.caption(f"통제된 합성 사례 {summary.get('fixture_count') or '—'}개 · 한국어 로컬 템플릿 비교. 실제 뉴스 중립성 또는 사실성 점수와 별개입니다.")
    lookup={(r['metric'],r['method']):r for r in csv_rows(base/'baseline_comparison.csv') if r.get('mean')}
    def metric(key, method):
        raw=lookup.get((key,method),{}).get('mean')
        return None if raw is None else (f'{float(raw):.2f}' if key=='source_count_error' else f'{float(raw):.2%}')
    methods=['single','multi','proposed']
    table(['Metric','Single Article','Multi-Article','Proposed'],
          [(label,*[metric(key,m) for m in methods]) for key,label in METRICS.items()])
    section('03','Support vs. retention')
    a,b=st.columns(2)
    for col,key in [(a,'evidence_support_rate'),(b,'information_coverage')]:
        with col:
            st.subheader(METRICS[key])
            bars([(name,round(float(lookup[key,m]['mean'])*100,2)) for m,name in
                  zip(methods,['Single Article','Multi-Article','Proposed']) if (key,m) in lookup])
    st.caption('제안 방식은 생성된 항목에서 더 높은 근거 지지율을 보였고, 필수 정보 보존율은 낮았습니다.')
    section('04','Source independence')
    sources=[r for r in csv_rows(base/'source_independence_experiment.csv') if r['article_count']=='10']
    bars([(r['method'],int(r['source_count'])) for r in sources])
    st.caption('같은 정보 원천을 재배포한 기사 10건의 합성 실험입니다.')
    section('05','Ablation & conditional routing')
    agg=defaultdict(lambda:[0,0,0])
    for r in csv_rows(base/'ablation_results.csv'):
        for i,k in enumerate(('duplicate_overcount','incorrect_attribution','unsupported_added')):
            agg[r['method']][i]+=int(r[k])
    table(['구성','원천 과대계산','귀속 오류','미지원 추가'],[(k,*v) for k,v in agg.items()])
    routes=csv_rows(base/'routing_evaluation.csv')
    rail([('기대 분기 일치',f"{sum(r.get('matches')=='True' for r in routes)} / {len(routes)}")])
    section('06','Runtime & cost')
    times=csv_rows(base/'runtime_comparison.csv')
    costs={r['mode']:r for r in csv_rows(base/'api_cost_summary.csv')}
    table(['모드','초','처리 기사','OpenAI 요청','예상 OpenAI 비용 USD'],
          [(r['mode'],r['seconds'],r['processed_articles'],r['openai_requests'],
            costs.get(r['mode'],{}).get('openai_cost_usd_estimate')) for r in times])
    st.caption('Phase 10 저장 실행의 관측값입니다. 각 실행 모드의 처리 범위가 다릅니다.')
    section('07','Research limitations')
    st.write('Phase 12.1에서는 유럽이사회 자료로 만든 사실 카드에 OpenAI 도구 호출과 구조화 계획을 적용했습니다. 복수 독립 원천 검증과 실제 뉴스 기준선 비교는 미완료입니다.')
    st.write('LangGraph Live의 선별 사건은 Level 0이었습니다. 화면에는 검토된 편집 브리핑과 Live 탐지 후보를 구분해 표시합니다. 뉴스 공급자 본문과 기사 표현은 해당 이용 범위를 따릅니다.')
    section('08','About the project')
    st.markdown('**NO OTHER LAND**는 대학 수업 연구 프로젝트입니다. 이름은 동명의 다큐멘터리에서 영감을 받았습니다. 영화 또는 제작진의 공식 서비스와 관계가 없습니다. NeuS와 AllSides는 참고 연구와 참고 데이터로 다루었습니다.')

    from dashboard import data_loader as data
    from dashboard.labels import label
    update=data.automation_run()
    if '12.3.1' in update.get('scope',''):
        section('09','데이터 확보와 처리 범위')
        metrics=update['summary']
        table(['단계','기사 또는 진술 수'],[
            ('검색 후보',metrics['metadata_candidates']),('상세 조회 성공',metrics['detail_records']),
            ('본문 확보',metrics['body_acquired']),('비공개 로컬 평가',metrics['private_local_articles']),
            ('외부 LLM 처리 가능',metrics['external_eligible']),('앱 표시 가능 프레이밍',metrics['displayable_framing']),
            ('비공개 교차검증 검토 진술',metrics['statements'])])
        reasons=csv_rows(EVAL/'data_bottleneck_resolution'/update['data_day']/'exclusion_reasons.csv')
        if reasons:
            table(['처리 또는 제외 상태','기사 수'],[(label(r['reason'],'기타 처리 제한'),r['count']) for r in reasons])
    open_result=data.open_license_results()
    if research and open_result:
        section('10','공개 라이선스 연구 실증')
        run=open_result['run']
        report=run['summary']
        table(['지표','실측'], [('검토 매체',report['reviewed_sources']),('기사별 사용 가능',report['displayable_articles']),
              ('동일 사건 선택',report['selected_events']),('구조화 LLM 분석',report['llm_success']),
              ('독립 원천',report['confirmed_independent_origins']),('HTTP 요청',run['usage']['requests']['http'])])
    with st.expander('AGENT EXECUTION DETAILS'):
        field_lab.show(research, public, event_id)
