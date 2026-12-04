from pathlib import Path

import streamlit as st


def apply(root: Path):
    st.html(f"<style>{(root / 'assets/styles.css').read_text(encoding='utf-8')}</style>")
