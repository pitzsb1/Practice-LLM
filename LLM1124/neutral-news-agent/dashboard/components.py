from html import escape

import streamlit as st


def html(value):
    st.html(value)


def e(value):
    return escape(str(value if value is not None else '—'), quote=True)


def header(number, title, description):
    html(f'<header class="page-head"><div class="eyebrow"><b>{e(number)} /</b> NO OTHER LAND</div>'
         f'<h1>{e(title)}</h1><p>{e(description)}</p></header>')


def section(number, label):
    html(f'<div class="section-title"><span class="mono">{e(number)} /</span><h2>{e(label)}</h2></div>')


def note(title, description):
    html(f'<div class="empty"><strong>{e(title)}</strong><p>{e(description)}</p></div>')


def rail(items):
    html('<div class="rail">' + ''.join(
        f'<div class="metric"><small>{e(label)}</small><strong>{e(value)}</strong></div>'
        for label, value in items) + '</div>')


def table(columns, rows):
    if not rows:
        st.caption('표시할 기록이 없습니다.')
        return
    headings = ''.join(f'<th scope="col">{e(k)}</th>' for k in columns)
    body = ''.join('<tr>'+''.join(f'<td>{e(v)}</td>' for v in row)+'</tr>' for row in rows)
    html(f'<div class="table-wrap"><table class="editorial-table"><thead><tr>{headings}</tr>'
         f'</thead><tbody>{body}</tbody></table></div>')


def bars(rows):
    if not rows:
        st.caption('표시할 측정값이 없습니다.')
        return
    maximum = max(float(v) for _, v in rows) or 1
    html('<div class="bars">'+''.join(
        f'<div class="bar"><span>{e(label)}</span><div class="track"><div class="fill" '
        f'style="width:{min(100,max(0,float(v)/maximum*100)):.2f}%"></div></div><b>{e(v)}</b></div>'
        for label, v in rows)+'</div>')


def graph(labels):
    html('<div class="graphstrip">' + ' <span aria-hidden="true">→</span> '.join(
        f'<b>{e(label)}</b>' for label in labels) + '</div>')
