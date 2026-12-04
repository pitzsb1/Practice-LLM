from collections import Counter
import streamlit as st

from dashboard import data_loader as data
from dashboard.labels import label, source_scope
from dashboard.editorial import selected as selected_dispatch
from dashboard.components import bars, graph, header, note, rail, section, table


def show(research, public, event_id):
    header('04','WHAT CAN WE ACTUALLY VERIFY?','검토한 근거와 확인된 정보 원천을 진술 단위로 확인합니다.')
    open_result=data.open_license_results()
    if research and open_result:
        with st.expander('공개 라이선스 진술 검토'):
            info=open_result['run']['summary']
            rail([('검토 진술',info['statements']),('독립 원천',info['confirmed_independent_origins'])])
            if open_result['verification']:
                table(['진술','상태','독립 원천'],[(r.get('korean_text') or f'진술 {i:02d}',
                    label(r['verification_status']),r['confirmed_independent_origin_count'])
                    for i,r in enumerate(open_result['verification'],1)])
            else:
                st.caption('이번 실증에서 진술별 교차검증에 사용할 기사 조합을 확보하지 못했습니다.')
    run=data.multi_source_results()
    if run and research:
        with st.expander('최근 자동 원천·진술 검토',expanded=True):
            count=run['summary']
            rail([('제목 기반 사건 후보',count['identity_passed']),('독립 원천',count['confirmed_independent_origins']),
                  ('추출 진술',count['statements'])])
            origins={row['article_id']:row for row in run['origins']}
            table(['언론사','원천 확인 상태'],
                  [(a['outlet'],'원천 확인' if origins.get(a['article_id'],{}).get('origin_identity_confirmed')
                    else '독립 원천 미확인') for a in run['articles']])
            if run['verifications']:
                table(['진술','검증 상태','독립 원천'],[(v.get('korean_text') or f'진술 {n:02d}',label(v['verification_status']),v['confirmed_independent_origin_count'])
                      for n,v in enumerate(run['verifications'],1)])
            else:
                st.caption('본문 근거가 확보되지 않아 진술별 지지와 상충 관계를 판정하지 않았습니다.')
    story = selected_dispatch(public, event_id)
    if story:
        st.subheader(story['neutral_title'])
        rail([('사건 발견','완료'),('귀속 브리핑',f'Level {story["generation_level"]}'),
              ('독립 교차검증',f"{story['confirmed_independent_origin_count']}개 원천" if
               story.get('confirmed_independent_origin_count',0)>=2 else '미완료')])
        section('01','근거 출처')
        for ref in story['sources']:
            st.write(ref['name'])
            st.caption(f"{source_scope(ref.get('scope'))} · {ref.get('date') or '발행일 미확인'}")
            if ref.get('supports_brief'):
                st.caption('브리핑 진술의 귀속 원천')
            if ref.get('credit'):
                st.caption(ref['credit'])
            st.link_button(f'{ref["name"]} 원문 ↗', ref['url'])
        if story.get('automated'):
            if story.get('localization_ready'):
                st.write(story['overview'])
            st.caption(label(story['verification_status']))
            for card in story.get('evidence_cards',[]):
                st.caption(f"{source_scope(card['content_scope'])} · {label(card['semantic_support_status'])}")
                st.caption(f"{label(card['independence_status'])} · 독립적인 의미 검토 미완료")
            if research:
                with st.expander('근거 기술 상세'):
                    for card in story.get('evidence_cards',[]):
                        st.code(card['evidence_id'])
        section('02','Verification limits')
        for limitation in story.get('verification_limitations') or []:
            st.write(limitation)
        return
    d=data.research_event(event_id) if research and event_id else {}
    if not d:
        note('NO EVIDENCE REGISTER','이 화면에서 볼 수 있는 사건 검증 기록이 없습니다.')
        return
    status=d['status']
    rail([('원자 기록',d['verified_count']),('진술 군집',d['cluster_count']),('단일 원천 지지',status.get('SINGLE_SOURCE_SUPPORTED',0)),
          ('고유 지지 진술',d['unique_support']),('확인된 독립 원천',d['independent'])])
    section('01','Verification index')
    bars([(label(s),status.get(s,0)) for s in data.STATUSES])
    section('02','Source origin map')
    syndicated=Counter(x['wire'] for x in d['media'] if x['independence']=='syndicated_reporting')
    for wire,count in syndicated.items():
        graph([wire,f'{count}건 재배포',f'원천 1개'])
    others=Counter(x['independence'] for x in d['media'] if x['independence']!='syndicated_reporting')
    table(['별도 분류','기사 수'],[('중복 의심',others['probable_duplicate']),('독립성 미확인',others['independence_unknown'])])
    section('03','Statement ledger')
    selected=st.selectbox('검증 상태',['전체',*data.STATUSES],key='statement_filter',format_func=lambda value:label(value,value))
    records=[x for x in d['ledger'] if selected=='전체' or x['verification_status']==selected]
    st.caption(f'{len(records)}개 기록 · 진술별 근거 연결과 의미 검토 상태를 표시합니다.')
    if records:
        index={x['statement_id']:x for x in records}
        item=st.selectbox('진술 상세',list(index),key='statement_detail',format_func=lambda sid:f'진술 {list(index).index(sid)+1:02d}')
        r=index[item]
        table(['항목','값'],[('검증 상태',label(r['verification_status'])),
                           ('연결된 검토 근거',len(r['evidence_ids'])),
                           ('원천',' · '.join(origin.removeprefix('wire:') for origin in r['origins']) or '미확인')])
        with st.expander('진술 기술 상세'):
            table(['진술 ID','검증 상태','연결된 검토 근거'],[(r['statement_id'],r['verification_status'],len(r['evidence_ids'])) for r in records])
            st.text(' · '.join(r['evidence_ids']))
