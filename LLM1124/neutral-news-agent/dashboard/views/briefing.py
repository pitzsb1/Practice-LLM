import streamlit as st

from dashboard import data_loader as data
from dashboard.editorial import selected
from dashboard.labels import citation_label, source_scope
from dashboard.components import e, header, html, note, rail, section, table

LEVELS = ('Insufficient Evidence','Attributed Brief','Multi-source Brief','Detailed Neutral News')


def show(research, public, event_id):
    header('02','THE BRIEFING','검증 수준과 출처를 함께 읽는 사건 브리핑입니다.')
    editorial = selected(public, event_id)
    if editorial:
        level = editorial['generation_level']
        rail([('발표일',editorial['event_date']),('지역',editorial['region']),('근거 수준',f'Level {level}'),
              ('원천 상태','복수 독립 원천 지지' if level>=2 else '단일 원천 귀속' if level else '사건 발견 완료 · 근거 부족')])
        html(f'<h2>{e(editorial["neutral_title"])}</h2>')
        if not (editorial.get('automated') and editorial.get('localization_ready')):
            html(f'<p>{e(editorial["overview"])}</p>')
        if level and editorial.get('localization_ready',True):
            section('01','Attributed brief')
            for paragraph in editorial['neutral_brief'].splitlines():
                st.write(paragraph)
            if editorial.get('brief_method'):
                st.caption(editorial['brief_method'])
        elif editorial.get('automated') and not editorial.get('localization_ready'):
            st.info('한국어 번역 또는 검수를 완료하지 못했습니다. 아래에서 공식 원문을 확인할 수 있습니다.')
        else:
            st.info('현재 사건 개요와 출처를 읽을 수 있습니다. 검증 가능한 상세 브리핑은 아직 생성되지 않았습니다.')
        section('02','What remains unknown')
        for limitation in editorial.get('verification_limitations') or []:
            st.write(limitation)
        section('03','Sources & citations')
        for position,citation in enumerate(editorial.get('citations', [])):
            with st.expander(citation_label(citation['generated_sentence_id'],position)):
                for url in citation['source_urls']:
                    ref=next((ref for ref in editorial['sources'] if ref['url']==url),{})
                    st.caption(f"{ref.get('name','출처')} · {source_scope(ref.get('scope'))} · {ref.get('date') or '발행일 미확인'}")
                    st.link_button('원문 보기 ↗',url,key=f'citation-{position}-{url}')
        if editorial.get('automated') and editorial.get('citations'):
            with st.expander('원문 확인'):
                for citation in editorial['citations']:
                    st.text(citation['generated_sentence'])
            if research:
                with st.expander('인용 기술 상세'):
                    for citation in editorial['citations']:
                        st.text(f"{citation['generated_sentence_id']} · {', '.join(citation['supporting_evidence_ids'])}")
        for ref in editorial['sources']:
            if ref.get('credit'):
                st.caption(ref['credit'])
            if ref.get('supports_brief'):
                st.caption('브리핑 근거')
            st.link_button(f'{ref["name"]} 원문 ↗',ref['url'])
        with st.expander('근거 수준 안내'):
            table(['Level','출력 범위'],[(f'{i:02d}',name) for i,name in enumerate(LEVELS)])
        return
    detail=data.research_event(event_id) if research and event_id else {}
    story=next((r for r in public if r['event_id']==event_id),None) or detail.get('preview')
    index=next((r for r in data.research_index() if r['event_id']==event_id),{}) if research else {}
    if story or detail:
        level=(story or detail).get('generation_level',(story or detail).get('level',0))
        rail([('Issue',data.DAY),('Event date',(story or {}).get('event_date') or index.get('event_date')),
              ('Region','Middle East'),('Generation level',f'Level {level}'),('Source status',LEVELS[level])])
    if not story:
        if index:
            st.subheader(index['neutral_title'])
        note('브리핑 제공 제한','이 저장 실행에는 표시 권한이 확인된 브리핑이 없습니다. 아래에서 검증 기록을 확인할 수 있습니다.')
    elif story['generation_level']:
        html(f'<h2>{e(story["neutral_title"])}</h2><p>{e(story.get("neutral_news_body") or story["neutral_brief"])}</p>')
    else:
        note('INSUFFICIENT EVIDENCE','지지 근거가 충분해지면 브리핑을 표시합니다.')
    if story or detail:
        section('01','What we know')
        if story:
            for key,label in [('corroborated_information','복수 독립 원천 지지'),('single_source_information','단일 원천 지지'),
                              ('attributed_claims','귀속 확인 주장'),('conflicting_information','상충 보고')]:
                for value in story.get(key) or []:
                    html(f'<p><b>{e(label)}</b> · {e(value)}</p>')
        else:
            table(['확인 항목','기록 수'],[('단일 원천 지지',detail['status'].get('SINGLE_SOURCE_SUPPORTED',0)),
               ('중복 제거 후 핵심 진술',detail['unique_support']),('확인된 독립 원천',detail['independent'])])
        section('02','What remains unknown')
        if detail:
            st.text(f"근거 부족 기록 {detail['status'].get('INSUFFICIENT_EVIDENCE',0)}건")
            st.text('인용 연결 검사와 개별 진술의 독립적인 의미 검토는 별도입니다.')
        for line in (story or {}).get('verification_limitations') or []:
            st.text(line)
    section('03','Sources & citations')
    if story:
        for i,c in enumerate(story.get('citations',[]),1):
            with st.expander(citation_label(c.get('generated_sentence_id'),i-1)):
                st.text(c.get('generated_sentence') or '')
                for url in c['source_urls']:
                    st.link_button('원문 출처 ↗',url)
    else:
        st.caption(f"검증된 인용 연결 {detail.get('citations_checked',0)}개. 연결된 문장과 링크는 표시 권한을 따릅니다.")
    section('04','Generation levels')
    table(['Level','출력 범위'],[(f'{i:02d}',name) for i,name in enumerate(LEVELS)])
