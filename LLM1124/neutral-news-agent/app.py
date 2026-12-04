"""Local Streamlit entry point for NO OTHER LAND."""
from pathlib import Path

import streamlit as st

from dashboard import data_loader as data, styles
from dashboard.editorial import dispatches
from dashboard.components import html
from dashboard.views import briefing, evidence, front_page, media_lens, methodology

ROOT = Path(__file__).resolve().parent
PAGES = {
    '01 / FRONT PAGE':front_page, '02 / THE BRIEFING':briefing, '03 / MEDIA LENS':media_lens,
    '04 / THE EVIDENCE':evidence, '05 / METHODOLOGY':methodology,
}


def main():
    st.set_page_config(page_title='NO OTHER LAND', layout='wide', initial_sidebar_state='collapsed')
    styles.apply(ROOT)
    requested=st.query_params.get('page')
    pending_page = st.session_state.pop('requested_page', None)
    if pending_page in PAGES:
        st.session_state.page = pending_page
    if st.session_state.get('page') in ('05 / FIELD LAB','06 / METHODOLOGY'):
        st.session_state.page='05 / METHODOLOGY'
    if requested=='06':
        requested='05'
    if 'page' not in st.session_state:
        st.session_state.page=next((p for p in PAGES if p.startswith(f'{requested} /')),next(iter(PAGES)))
    html('<div class="mast"><div class="wordmark"><i class="mark" aria-hidden="true"></i>NO OTHER LAND</div>'
         '<small>ONE EVENT. MULTIPLE PERSPECTIVES. EVIDENCE FIRST.</small></div>')
    page=st.radio('페이지', list(PAGES), key='page', horizontal=True, label_visibility='collapsed')
    if st.query_params.get('page') != page[:2]:
        st.query_params['page']=page[:2]
    research=st.toggle('로컬 연구 보기', value=True, key='research_scope')
    public=[*data.automated_news(), *dispatches(), *data.public_news()]
    events=data.research_index() if research else []
    options={r['event_id']:r for r in public}
    options.update({r['event_id']:r for r in events if r['event_id'] not in options})
    if options:
        if st.session_state.get('event') not in options:
            st.session_state.event=next(iter(options))
        event_id=st.selectbox('사건 선택',list(options),key='event',
            format_func=lambda key: options[key].get('neutral_title') or f"ARCHIVED · {options[key].get('event_date') or data.DAY} 연구 사건")
    else:
        event_id=None
    PAGES[page].show(research, public, event_id)
    html('<footer class="foot">NO OTHER LAND / UNIVERSITY RESEARCH PROJECT / KST</footer>')


if __name__=='__main__':
    main()
