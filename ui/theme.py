import base64
import html
import re
from functools import lru_cache
from pathlib import Path
from string import Template
from urllib.parse import quote

import streamlit as st

from config import LOGO


@lru_cache(maxsize=1)
def logo_uri():
    try:
        return "data:image/png;base64," + base64.b64encode(Path(LOGO).read_bytes()).decode()
    except OSError:
        return ""



PATHS = {
    "doc": "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h6'/>",
    "upload": "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><path d='m17 8-5-5-5 5M12 3v12'/>",
    "calendar": "<path d='M8 2v4M16 2v4'/><rect width='18' height='18' x='3' y='4' rx='2'/><path d='M3 10h18M12 13v5M9.5 15.5h5'/>",
    "sparkles": "<path d='M9.9 15.5A2 2 0 0 0 8.5 14.1l-6.1-1.6a.5.5 0 0 1 0-1l6.1-1.6A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0z'/>",
}


def _svg(name, color, width):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='{color}' stroke-width='{width}' "
            f"stroke-linecap='round' stroke-linejoin='round'>{PATHS[name]}</svg>")


def svg(name, size=20, width=1.8):
    return _svg(name, "currentColor", width).replace("<svg ", f"<svg width='{size}' height='{size}' ", 1)


def mask_url(name):
    return "url(\"data:image/svg+xml," + quote(_svg(name, "black", 1.8), safe="/:=' ,.-_()") + "\")"



TOKENS = {
    "primary": "#4F46E5",
    "primary_dark": "#4338CA",
    "primary_soft": "#EEF2FF",
    "primary_text": "#3730A3",
    "bg": "#FFFFFF",
    "side": "#F1F3F9",
    "surface": "#FFFFFF",
    "text": "#1E293B",
    "muted": "#64748B",
    "border": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "bar_top": "#3B4556",
    "bar_bottom": "#1B2332",
    "radius": "12px",
    "radius_small": "10px",
    "font": '"Inter", "Segoe UI", Roboto, -apple-system, "Helvetica Neue", Arial, sans-serif',
    "icon_upload": mask_url("upload"),
    "icon_calendar": mask_url("calendar"),
}

SIDEBAR = 'section[data-testid="stSidebar"]'
OPEN = f'body:has({SIDEBAR} [data-testid="stSelectbox"] input[aria-expanded="true"])'
BAR = 52

SHEET = Path(__file__).parent / "page_assets" / "theme.css"


def stylesheet():
    css = Template(SHEET.read_text(encoding="utf-8")).substitute(SIDEBAR=SIDEBAR, OPEN=OPEN, bar=BAR, bar_gap=BAR + 12, **TOKENS)
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S)).strip()


def apply_theme(topbar=""):
    st.markdown(f'<style id="mn-theme">{stylesheet()}</style>{topbar}', unsafe_allow_html=True)




LOADING_STYLE = (
    "<style>"
    "@keyframes mnh-spin {to {transform: rotate(360deg);}}"
    ".mnh-loading {display: flex; align-items: center; gap: 14px; padding: 14px 18px; "
    "border: 1px solid #E2E8F0; border-radius: 12px; background: #FFFFFF;}"
    ".mnh-ring {width: 26px; height: 26px; flex: none; box-sizing: border-box; border-radius: 50%; "
    "border: 3px solid #E2E8F0; border-top-color: #4F46E5; "
    "animation: mnh-spin 0.9s linear infinite;}"
    "@media (prefers-reduced-motion: reduce) {.mnh-ring {animation-duration: 3s;}}"
    "</style>"
)


def loading(text):
    return LOADING_STYLE + f"<div class='mnh-loading'><div class='mnh-ring'></div><div>{html.escape(text)}</div></div>"



APP_NAME = "Meeting Notes Helper"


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


def empty(icon, title, text, box_title, box_text):
    show(f"<div class='mn-hero'><div class='mn-hero-icon'>{svg(icon, 28)}</div><h2>{esc(title)}</h2><p>{esc(text)}</p></div>"
         f"<div class='mn-box'><div class='mn-box-head'>{svg('sparkles', 18)}<b>{esc(box_title)}</b></div>"
         f"<p>{esc(box_text)}</p></div>")


def minutes_empty():
    empty("doc", "Your meeting workspace", "Upload your transcript to generate structured meeting minutes.",
          "AI-generated meeting minutes", "Your generated content will appear here.")


