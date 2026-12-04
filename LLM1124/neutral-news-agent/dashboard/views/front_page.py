from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Empty, Queue
from zoneinfo import ZoneInfo

import streamlit as st

from dashboard import data_loader as data, lab
from dashboard.editorial import live_report
from dashboard.labels import coverage, label
from dashboard.components import e, html, note, rail, section, table





def go(page):
    st.session_state['requested_page']=page


def story_go(event_id):
    st.session_state.event=event_id
    go('02 / THE BRIEFING')


def show(research, public, event_id):
    grid = ''.join(f'<i class="v" style="left:{i}%"></i><i class="h" style="top:{i}%"></i>'
                   for i in range(5,100,5))
    html(f'''<div class="hero"><div class="hero-copy"><div class="eyebrow">MIDDLE EAST / RESEARCH EDITION</div>
    <h1><span>NO</span><span>OTHER</span><span>LAND</span></h1><strong>BEYOND THE HEADLINES.</strong>
    <p>One event. Multiple perspectives. Evidence first.</p></div>
    <div class="hero-art" aria-hidden="true"><div class="editorial-grid">{grid}</div>
    <i class="graphic-plane"></i><i class="graphic-line"></i><i class="graphic-slash"></i>
    <i class="graphic-cross"></i><i class="crop t"></i><i class="crop b"></i>
    <div class="hero-index">EDITORIAL GRAPHIC / ABSTRACT</div></div></div>''')
    first,second,update=st.columns([1,1,1.4])
    lead_brief = next((story for story in public if story['generation_level'] > 0 and story.get('localization_ready',True)), None)
    if lead_brief:
        first.button('READ THE BRIEFING →',on_click=story_go,args=(lead_brief['event_id'],),width='stretch')
    else:
        first.button('READ THE BRIEFING →',on_click=go,args=('02 / THE BRIEFING',),width='stretch')
    second.button('EXPLORE THE EVIDENCE →',on_click=go,args=('04 / THE EVIDENCE',),width='stretch')
    open_license = update.checkbox('공개 라이선스 연구 실증',key='open_license_strategy') if research else False
    if update.button('UPDATE NEWS',type='primary',width='stretch'):
        labels = {'collection':'COLLECTING NEWS','discovery':'DISCOVERING EVENTS',
                  'retrieval':'SEARCHING NEWS COVERAGE','official_retrieval':'RETRIEVING EVIDENCE','analysis':'ANALYZING COVERAGE',
                  'verification':'CROSS-VERIFYING','synthesis':'GENERATING BRIEFINGS',
                  'output_validation':'VALIDATING OUTPUT','publication':'UPDATING NEWS FEED'}
        try:
            with st.status('UPDATE NEWS',expanded=True) as status:
                updates = Queue()
                with ThreadPoolExecutor(max_workers=1) as executor:
                    options = {'open_license':True} if open_license else {}
                    future = executor.submit(lab.update_news, lambda node,state: updates.put((node,state)), **options)
                    while not future.done() or not updates.empty():
                        try:
                            node,state = updates.get(timeout=.2)
                        except Empty:
                            continue
                        if state=='running' and node in labels:
                            status.update(label=labels[node])
                            st.write(labels[node])
                    result = future.result()
                status.update(state='error' if result['summary']['execution_status']=='failed' else 'complete')
            st.session_state['automation_result']=result
            st.rerun()
        except (lab.RunInProgress, BlockingIOError):
            st.warning('다른 뉴스 갱신이 진행 중입니다.')
        except Exception:
            st.error('뉴스를 갱신하지 못했습니다. 기존 뉴스는 계속 읽을 수 있습니다.')
    latest = st.session_state.get('automation_result') or data.automation_run()
    summary = latest.get('summary',{})
    if summary:
        counts=summary.get('publications',{})
        st.caption(f"Live · {summary.get('completed_at','')} · {summary.get('elapsed_seconds',0)}초")
        st.write(f"발견 {summary.get('discovered_events',0)}건 · 분석 대상 {summary.get('selected_events',0)}건 · 신규 등록 {counts.get('added',0)}건 · 갱신 {counts.get('updated',0)}건")
        with st.expander('최근 실행 상세'):
            table(['근거 수준','사건 수'],[(f'Level {n}', summary.get('levels',{}).get(str(n),0)) for n in range(4)])
            for issue in latest.get('errors', []):
                st.caption(label(issue.get('reason'),'일부 자료 처리를 완료하지 못했습니다.'))
    section('01','Latest stories')
    if not public:
        note('등록된 사건 없음', '확인한 출처와 읽을 수 있는 사건 개요가 확보되면 표시합니다.')
    for story in public:
        date = story.get('event_date') or story.get('generated_at')
        level = story['generation_level']
        sources = story.get('sources', [])
        badge = 'LIVE · AUTOMATED' if story.get('automated') else '공식·공개 출처 검토' if story.get('editorial') else 'ARCHIVED'
        status = '단일 원천 브리핑' if level == 1 else '근거 부족 · 브리핑 미생성' if level == 0 else '복수 원천 브리핑'
        html(f'<div class="eyebrow">{e(date)} / {e(badge)} / LEVEL {level}</div>'
             f'<h3>{e(story["neutral_title"])}</h3><p>{e(story["neutral_brief"] if story.get("automated") and story.get("localization_ready") else story.get("overview") or story["neutral_brief"])}</p>')
        if sources:
            st.caption(f'{story.get("region")} · {", ".join(ref["name"] for ref in sources)}')
        if level == 0 and (story.get('media_count') or 0) > 1:
            st.caption('복수 매체 보도 · 원천 독립성 미확인')
        if not story.get('localization_ready',True):
            status='한국어 브리핑 준비 중'
        st.caption(' · '.join([*coverage(story),status]))
        st.button('상세 보기 →', key=f'detail-{story["event_id"]}', on_click=story_go, args=(story['event_id'],))
    live = live_report(st.session_state.get('lab_result_live'))
    if live.get('run_id'):
        section('02','Live discovery')
        candidates = live.get('events') or []
        completed = live.get('completed_at')
        timestamp = datetime.fromisoformat(completed).astimezone(ZoneInfo('Asia/Seoul')) if completed else None
        display_time = timestamp.strftime('%Y-%m-%d %H:%M KST') if timestamp else '미기록'
        st.caption(f'실행 시각 {display_time} · 탐지 후보 {len(candidates)}건')
        st.write('자동 탐지 후보의 기사 제목·링크·사건 설명은 공급자 이용 범위와 사건 동일성을 확인한 뒤 뉴스 목록에 반영합니다.')
        table(['보도 날짜','기사','매체','소재국','상태'],
              [(r.get('event_date'),r.get('article_count'),r.get('source_count'),r.get('country_count'),
                '근거 검토 대기') for r in candidates])
    if research:
        section('03','Archived / Replay')
        stats = data.discovery_stats()
        events = data.research_index()
        rail([('저장 군집',stats['events']),('순위가 매겨진 후보',stats['ranked_count']),
              ('다언론 분석에 사용된 사건',len(events)),('기록일',stats['as_of'])])
        for item in events:
            st.write(item['neutral_title'])
            st.caption(f'{item["event_date"]} · 저장 기사 {item["article_count"]}건')
            st.button('저장된 연구 보기 →', key=f'archive-{item["event_id"]}', on_click=story_go, args=(item['event_id'],))
