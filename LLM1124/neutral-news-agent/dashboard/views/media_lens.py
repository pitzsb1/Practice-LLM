from collections import Counter

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import data_loader as data
from dashboard.editorial import selected
from dashboard.labels import label, source_scope
from dashboard.components import bars, header, note, rail, section, table


def show(research, public, event_id):
    header('03','SAME EVENT. DIFFERENT PERSPECTIVES.','같은 사건을 다룬 매체의 표현 신호와 기사 원천을 살펴봅니다.')
    open_result=data.open_license_results()
    if research and open_result:
        with st.expander('공개 라이선스 연구 실증',expanded=True):
            summary=open_result['run']['summary']
            rail([('검토 출처',summary['reviewed_sources']),('기사',summary['collected_articles']),
                  ('기사별 이용 조건 확인',summary['displayable_articles']),('비교 대상 사건',summary['selected_events'])])
            if not open_result['comparison']:
                st.caption('같은 사건에서 두 매체의 이용 가능한 분석 범위를 함께 확보하지 못해 비교를 보류했습니다.')
            for item in open_result['comparison']:
                st.subheader(item['outlet'])
                st.caption(f"{item['country']} · {item['published_at'][:10]} · 기사 일부")
                if item.get('overview'):
                    st.write(item['overview'])
                for emphasis in item.get('emphasis',[]):
                    st.write(emphasis)
                st.caption(' · '.join(label(k,'기타') for k in item['framing_types']))
                st.caption('OpenAI 구조화 분석' if item['engine']=='A_openai_structured' else '로컬 규칙 분석')
                st.caption(f"{item.get('author','')} · {item.get('license_name','')} · 한국어 분석")
                st.link_button('라이선스 보기',item['license_url'],key=f"open-license-{item['article_id']}")
                st.link_button('기사 보기',item['url'],key=f"open-source-{item['article_id']}")
    latest=data.automation_run()
    if '12.3.1' in latest.get('scope',''):
        summary=latest['summary']
        st.caption(f"최근 자동 갱신 · 본문 확보 {summary['body_acquired']}건 · 화면 표시 가능한 프레이밍 {summary['displayable_framing']}건")
        if summary['private_local_articles'] and not summary['displayable_framing']:
            st.caption('본문은 비공개 공급자 평가에 사용했습니다. 앱에 표시할 수 있는 기사별 분석은 확보하지 못했습니다.')
    run=data.multi_source_results()
    if run and research:
        with st.expander('최근 자동 다언론 검토',expanded=True):
            summary=run['summary']
            rail([('제목 후보',summary['metadata_candidates']),('언론사',summary['outlets']),
                  ('언론사 소재국',summary['countries']),('본문 분석',summary['framing_count'])])
            if run['articles']:
                table(['언론사','소재국','보도일','확보 범위'],
                      [(a['outlet'],a['country'],a['published_at'][:10],a['scope']) for a in run['articles']])
            if run['comparisons']:
                for row in run['comparisons']:
                    st.write(f"{row['outlet']} · {row['scope']}")
                    if row.get('overview'):
                        st.write(row['overview'])
                    for emphasis in row.get('emphasis', []):
                        st.write(emphasis)
                    if row.get('main_actors'):
                        st.caption('주요 행위자 · '+', '.join(row['main_actors']))
                    if row.get('attributions'):
                        st.caption('기사에 귀속된 발언 · '+', '.join(row['attributions']))
                    st.caption(' · '.join(label(k,'기타') for k in row['framing_types']))
                    if row.get('url'):
                        st.link_button('원문 보기 ↗',row['url'])
            else:
                st.caption('이용 범위를 확인한 기사 본문 또는 RSS 설명이 없어 프레이밍 비교를 보류했습니다.')
    story = selected(public, event_id)
    if story:
        st.subheader(story['neutral_title'])
        section('01','Coverage & original sources')
        for ref in story['sources']:
            st.markdown(f"**{ref['name']}**")
            kind = '언론 보도' if ref['kind'] == 'press' else '공식 발표'
            st.caption(f'{kind} · {ref.get("country") or "국제·공공기관"} · {ref.get("date") or "발행일 미확인"}')
            if ref.get('emphasis'):
                st.write(ref['emphasis'])
            st.caption(f'원천 {ref.get("origin") or "미확인"} · {source_scope(ref.get("scope"))}')
            st.link_button(f'{ref["name"]} 원문 ↗', ref['url'])
        if not any(ref['kind']=='press' for ref in story['sources']):
            note('COMPARISON PENDING','현재 확보된 자료는 공식 발표입니다. 언론사별 보도 차이를 비교하기 위한 추가 자료가 필요합니다.')
        if story.get('automated'):
            for candidate in story.get('media_comparison', []):
                st.caption(f"{candidate['name']} · {candidate['scope']} · {candidate['origin']}")
                st.link_button(f"{candidate['name']} 관련 후보 ↗",candidate['url'])
            framing=story.get('official_framing',{})
            if framing.get('frame_counts'):
                signals=', '.join(f'{label(name,"기타")} {count}건' for name,count in framing['frame_counts'].items())
                st.caption(f'공식 발표의 규칙 기반 표현 신호 · {signals}')
        section('02','Comparison limits')
        for limitation in story.get('verification_limitations') or []:
            st.write(limitation)
        st.caption('확인한 출처의 강조점을 정리했습니다. 기사 전체에 대한 프레이밍 분류와 원천 독립성은 미확인입니다.')
        return
    d=data.research_event(event_id) if research and event_id else {}
    m=d.get('media',[])
    if not m:
        note('NO SOURCE INDEX','이 화면에서 볼 수 있는 매체 비교 자료가 없습니다.')
        return
    country=Counter(x['country'] or '미확인' for x in m)
    origin=Counter(label(x['independence']) for x in m)
    rail([('매체',len(m)),('소재국',len(country)-int('미확인' in country)),('관측 공통 패턴',d['common_patterns'])])
    section('01','Source index')
    table(['매체','소재국','발행일','통신사','분석 범위','원천 상태'],
          [(x['name'],x['country'],x['date'],x['wire'],source_scope(x['scope']),label(x['independence'])) for x in m])
    section('02','Headline comparison')
    titles=[(x['name'],x['title']) for x in m if x.get('title')]
    if titles:
        table(['매체','제목'],titles)
    else:
        st.caption('제목의 화면 표시 권한이 확인되면 이 섹션에 표시합니다.')
    section('03','Framing signals')
    table(['매체','프레임별 표현 신호','귀속 신호','불확실성 신호'],
          [(x['name'],', '.join(f'{label(k, "기타")} {v}' for k,v in sorted(x['frame_counts'].items(),key=lambda p:-p[1])) or '프레이밍 분석 결과 없음',
            x['attribution_count'],x['uncertainty_count']) for x in m])
    st.caption('어휘 규칙 기반 집계입니다. 행위자 이름과 개별 파생 진술은 화면 표시 권한 확인 후 노출됩니다. 매체 소재국은 발행 위치를 뜻합니다.')
    section('04','Distribution & similarity')
    a,b=st.columns(2)
    with a:
        st.subheader('매체 소재국')
        bars(country.most_common())
    with b:
        st.subheader('원천 검토 분포')
        bars(origin.most_common())
    pairs=d['similarity']
    if pairs:
        chart=alt.Chart(pd.DataFrame(pairs)).mark_rect().encode(
            x=alt.X('source:N',title=None,axis=alt.Axis(labelAngle=-28)),
            y=alt.Y('target:N',title=None),
            color=alt.Color('similarity:Q',scale=alt.Scale(range=['#F0EDE5','#A39F96','#141414'])),
            tooltip=['source','target','similarity']).properties(height=300)
        st.altair_chart(chart,width='stretch')
        st.caption('TF-IDF 유사도 · 같은 문장을 사용했을 가능성을 살펴보는 보조 신호입니다.')
