import html
import re

import streamlit as st


CHIP = re.compile(r"\[?\b(L\d{4}(?:-L?\d{3,4})?)\b\]?")

MARKS = {"pass": "✓", "fail": "✗", "skipped": "–", "covered": "✓", "missed": "✗", "untested": "–"}

def with_chips(body):
    return CHIP.sub(lambda m: f"`{m.group(1)}`", body)


def card(title, body, count=None, empty_note=None):
    with st.container(border=True):
        head = st.columns([4, 1])
        head[0].markdown(f"**{title}**")
        if count is not None:
            head[1].markdown(f"<div style='text-align:right;font-weight:600'>{count}</div>", unsafe_allow_html=True)
        if empty_note:
            st.caption(empty_note)
        if body:
            st.markdown(with_chips(body))


LOADING_STYLE = (
    "<style>"
    "@keyframes mnh-spin {to {transform: rotate(360deg);}}"
    ".mnh-loading {display: flex; align-items: center; gap: 14px; padding: 14px 18px; "
    "border: 1px solid rgba(128, 128, 128, 0.3); border-radius: 10px;}"
    ".mnh-ring {width: 26px; height: 26px; flex: none; box-sizing: border-box; border-radius: 50%; "
    "border: 3px solid rgba(128, 128, 128, 0.25); border-top-color: #c53948; "
    "animation: mnh-spin 0.9s linear infinite;}"
    "@media (prefers-reduced-motion: reduce) {.mnh-ring {animation-duration: 3s;}}"
    "</style>"
)


def loading(text):
    return LOADING_STYLE + f"<div class='mnh-loading'><div class='mnh-ring'></div><div>{html.escape(text)}</div></div>"
