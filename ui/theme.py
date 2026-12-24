import base64
import html
from functools import lru_cache
from pathlib import Path

import streamlit as st

from config import LOGO


APP_NAME = "Meeting Notes Helper"

SHEET = Path(__file__).parent / "page_assets" / "theme.css"

ICONS = {
    "doc": "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h6'/>",
    "sparkles": "<path d='M9.9 15.5A2 2 0 0 0 8.5 14.1l-6.1-1.6a.5.5 0 0 1 0-1l6.1-1.6A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0z'/>",
}


@lru_cache(maxsize=1)
def logo_uri():
    try:
        return "data:image/png;base64," + base64.b64encode(Path(LOGO).read_bytes()).decode()
    except OSError:
        return ""


def svg(name, size):
    return (f"<svg width='{size}' height='{size}' xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
            f"stroke='currentColor' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'>{ICONS[name]}</svg>")


def apply_theme(topbar=""):
    show(f'<style id="mn-theme">{SHEET.read_text(encoding="utf-8")}</style>{topbar}')


def loading(text):
    return f"<div class='mnh-loading'><div class='mnh-ring'></div><div>{esc(text)}</div></div>"


def esc(text):
    return html.escape(str(text or ""))


def show(markup):
    st.markdown(markup, unsafe_allow_html=True)


def topbar():
    logo = logo_uri()
    mark = f"<img class='mn-logo' src='{logo}' alt='Khalifa University'>" if logo else ""
    return f"<div class='mn-topbar'>{mark}<span class='mn-brand'>{esc(APP_NAME)}</span></div>"


def sidebar_title():
    show("<h2 class='mn-setup'>Meeting setup</h2>")


def step(title):
    show(f"<div class='mn-step'><span class='mn-step-title'>{esc(title)}</span></div>")


def status(kind, headline, detail=""):
    more = f"<span>{esc(detail)}</span>" if detail else ""
    show(f"<div class='mn-status mn-{kind}'><b>{esc(headline)}</b>{more}</div>")


def minutes_empty():
    show(f"<div class='mn-hero'><div class='mn-hero-icon'>{svg('doc', 28)}</div><h2>Your meeting workspace</h2>"
         "<p>Upload your transcript to generate structured meeting minutes.</p></div>"
         f"<div class='mn-box'><div class='mn-box-head'>{svg('sparkles', 18)}<b>AI-generated meeting minutes</b></div>"
         "<p>Your generated content will appear here.</p></div>")
