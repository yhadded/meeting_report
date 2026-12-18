"""How the app looks: the stylesheet, the icons, the top bar and step headers, and the small cards."""
import base64
import html
import re
from functools import lru_cache
from pathlib import Path
from string import Template
from urllib.parse import quote

import streamlit as st

from minutes.document import LOGO

# ----------------------------------------------------------------------------------------------------------------------
# The logo of the college, as a data address that HTML and CSS can use.
# ----------------------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def logo_uri():
    try:
        return "data:image/png;base64," + base64.b64encode(Path(LOGO).read_bytes()).decode()
    except OSError:
        return ""


# ----------------------------------------------------------------------------------------------------------------------
# The few icons of the page, drawn as line icons (24 x 24, 1.8 stroke). `svg` puts one in the HTML; `mask_url` is the same
# icon as a CSS mask, so a rule can paint it in any colour.
# ----------------------------------------------------------------------------------------------------------------------

PATHS = {
    "doc": "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h6'/>",
    "search": "<circle cx='11' cy='11' r='7'/><path d='m21 21-4.3-4.3'/>",
    "upload": "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><path d='m17 8-5-5-5 5M12 3v12'/>",
    "calendar": "<path d='M8 2v4M16 2v4'/><rect width='18' height='18' x='3' y='4' rx='2'/><path d='M3 10h18M12 13v5M9.5 15.5h5'/>",
    "sparkles": "<path d='M9.9 15.5A2 2 0 0 0 8.5 14.1l-6.1-1.6a.5.5 0 0 1 0-1l6.1-1.6A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0z'/>",
}


def _svg(name, color, width):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='{color}' stroke-width='{width}' "
            f"stroke-linecap='round' stroke-linejoin='round'>{PATHS[name]}</svg>")


def svg(name, size=20, width=1.8):
    """The icon as inline HTML; it takes the text colour of the place it is put in."""
    return _svg(name, "currentColor", width).replace("<svg ", f"<svg width='{size}' height='{size}' ", 1)


def mask_url(name):
    """The icon as the value of a CSS mask-image."""
    return "url(\"data:image/svg+xml," + quote(_svg(name, "black", 1.8), safe="/:=' ,.-_()") + "\")"


# ----------------------------------------------------------------------------------------------------------------------
# The look of the app: one stylesheet, put on the page once per draw, together with the dark bar at the top.
#
# The colours, the font and the corner radius are named at the top, and every rule below uses those names. The sidebar has its
# own colours whatever the Streamlit theme says (the theme file is not part of the project), so a theme with a dark sidebar
# cannot put light text on a light box.
# ----------------------------------------------------------------------------------------------------------------------

TOKENS = {
    "primary": "#4F46E5",         # buttons, the chosen row, the icons of the page
    "primary_dark": "#4338CA",    # the same, under the mouse
    "primary_soft": "#EEF2FF",    # the chosen row, a hovered list row, the round icon
    "primary_text": "#3730A3",    # text on primary_soft
    "bg": "#FFFFFF",              # the page
    "side": "#F1F3F9",            # the sidebar
    "surface": "#FFFFFF",         # the cards and the boxes
    "text": "#1E293B",
    "muted": "#64748B",           # captions, labels, secondary facts
    "border": "#E2E8F0",          # cards and dividers
    "border_strong": "#CBD5E1",   # the edge of an input
    "bar_top": "#3B4556",         # the bar over the page, top and bottom of its gradient
    "bar_bottom": "#1B2332",
    "radius": "12px",
    "radius_small": "10px",
    "font": '"Inter", "Segoe UI", Roboto, -apple-system, "Helvetica Neue", Arial, sans-serif',
    "icon_doc": mask_url("doc"),
    "icon_search": mask_url("search"),
    "icon_upload": mask_url("upload"),
    "icon_calendar": mask_url("calendar"),
}

SIDEBAR = 'section[data-testid="stSidebar"]'
# true only while a select in the sidebar is open: its list is drawn outside the sidebar, and the other selects of the app
# keep their own look
OPEN = f'body:has({SIDEBAR} [data-testid="stSelectbox"] input[aria-expanded="true"])'
BAR = 52   # height of the dark bar, in px

SHEET = Template("""
@import url("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap");

/* the element that carries this stylesheet takes no room */
[data-testid="stElementContainer"]:has(style#mn-theme) { position: absolute; width: 0; height: 0; margin: 0; overflow: visible; }

/* ---------- the page and the bar over it ---------- */
.stApp, [data-testid="stApp"] { background: $bg !important; }
.stApp :not([data-testid="stIconMaterial"]):not(code):not(pre):not(kbd):not(svg):not(path) { font-family: $font !important; }
[data-testid="stHeader"], [data-testid="stToolbar"] { height: ${bar}px !important; min-height: ${bar}px !important; }
[data-testid="stHeader"] { background: transparent !important; z-index: 1000001 !important; }
[data-testid="stHeader"] *, [data-testid="stStatusWidget"] * { color: #FFFFFF !important; }
[data-testid="stAppDeployButton"], .stDeployButton { display: none !important; }
.mn-topbar { position: fixed; top: 0; left: 0; right: 0; height: ${bar}px; z-index: 1000000; display: flex; align-items: center; gap: 12px;
    padding: 0 190px 0 16px; background: linear-gradient(180deg, $bar_top, $bar_bottom); color: #FFFFFF; pointer-events: none; box-sizing: border-box; }
body:has($SIDEBAR[data-collapsed="true"]) .mn-topbar { padding-left: 56px; }
.mn-logo { height: 32px; width: auto; flex: none; border-radius: 6px; background: #FFFFFF; padding: 2px 4px; }
.mn-brand { font-size: 17px; font-weight: 700; letter-spacing: -0.01em; color: #FFFFFF; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
[data-testid="stMainBlockContainer"] { padding-top: 5rem; padding-bottom: 4rem; }
[data-testid="stMain"] h1, [data-testid="stMain"] h2, [data-testid="stMain"] h3 { color: $text; font-weight: 700; letter-spacing: -0.01em; }

/* ---------- buttons ---------- */
[data-testid="stBaseButton-primary"] {
    background: $primary !important; border: 1px solid $primary !important; color: #FFFFFF !important;
    border-radius: $radius_small !important; min-height: 44px; font-weight: 700; box-shadow: none !important; }
[data-testid="stBaseButton-primary"]:hover:not(:disabled) { background: $primary_dark !important; border-color: $primary_dark !important; }
[data-testid="stBaseButton-primary"]:disabled { background: $border !important; border-color: $border !important; color: #94A3B8 !important; }
[data-testid="stBaseButton-primary"] * { color: inherit !important; }
[data-testid="stMain"] [data-testid="stBaseButton-secondary"] {
    background: $surface !important; border: 1px solid $border !important; color: $text !important;
    border-radius: $radius_small !important; min-height: 44px; font-weight: 700; }
[data-testid="stMain"] [data-testid="stBaseButton-secondary"]:hover { border-color: $primary !important; color: $primary !important; }
[data-testid="stMain"] [data-testid="stBaseButton-tertiary"] { color: $muted !important; font-size: 13px; }
[data-testid="stMain"] [data-testid="stBaseButton-tertiary"]:hover { color: $primary !important; }

/* the one button under the minutes: small, at the right */
[class*="st-key-mn_download"] { align-items: flex-end; }
[class*="st-key-mn_download"] button { min-height: 36px !important; padding: 0 16px !important; font-size: 14px; }

/* ---------- the sidebar ---------- */
section[data-testid="stSidebar"] input::placeholder, section[data-testid="stSidebar"] textarea::placeholder { color: #94a3b8 !important; opacity: 1 !important; }
$SIDEBAR { background: $side !important; border-right: 1px solid $border; }
$SIDEBAR, $SIDEBAR [data-testid="stSidebarContent"] { color: $text !important; }
$SIDEBAR :is(p, span, label, small, li, h1, h2, h3):not(button *) { color: $text !important; }
$SIDEBAR [data-testid="stSidebarUserContent"] { padding: ${bar_gap}px 16px 24px !important; }
$SIDEBAR [data-testid="stSidebarHeader"] { position: absolute; top: ${bar}px; right: 8px; padding: 0; height: auto; z-index: 2; }
$SIDEBAR [data-testid="stLogoSpacer"] { display: none; }
$SIDEBAR [data-testid="stSidebarCollapseButton"] * { color: $muted !important; }
$SIDEBAR [data-testid="stCaptionContainer"] * { color: $muted !important; }
$SIDEBAR h2.mn-setup { font-size: 18px; font-weight: 700; letter-spacing: -0.01em; margin: 0 0 4px; padding: 0; }

/* one card for each step */
$SIDEBAR [class*="st-key-mn_step"] { background: $surface; border: 1px solid $border; border-radius: 14px; padding: 16px 12px; gap: 12px; align-items: stretch !important; }
$SIDEBAR [data-testid="stMarkdownContainer"]:has(.mn-step, .mn-setup, .mn-status) { margin-bottom: 0 !important; }
$SIDEBAR [class*="st-key-mn_step"] > * { width: 100% !important; }
$SIDEBAR .mn-step { display: flex; flex-direction: column; gap: 2px; }
$SIDEBAR .mn-step-title { font-size: 18px; font-weight: 700; line-height: 1.3; }

/* what an upload says about itself */
$SIDEBAR .mn-status { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border-radius: $radius_small; font-size: 13px; line-height: 1.45; }
$SIDEBAR .mn-ok { background: #F0FDF4; border: 1px solid #BBF7D0; }
$SIDEBAR .mn-ok, $SIDEBAR .mn-ok span { color: #166534 !important; }
$SIDEBAR .mn-ok b { color: #15803D !important; font-weight: 600; }
$SIDEBAR .mn-ok b::before { content: "\\2713\\00a0\\00a0"; }
$SIDEBAR [data-testid="stAlert"], $SIDEBAR [data-testid="stAlertContainer"] { border-radius: $radius_small; background: #FEF2F2 !important; border: 1px solid #FECACA !important; }
$SIDEBAR [data-testid="stAlert"] * { color: #991B1B !important; font-size: 13px; line-height: 1.45; }

/* file uploads: a dashed tile with an icon, a title and a note */
$SIDEBAR [data-testid="stFileUploader"] { position: relative; }
$SIDEBAR [data-testid="stFileUploader"] [data-testid="stWidgetLabel"] { position: absolute; top: 6px; right: 6px; z-index: 3; min-height: 0; width: auto; }
$SIDEBAR [data-testid="stFileUploader"] [data-testid="stWidgetLabel"] > span { display: none; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] { background: $surface !important; border: 1.5px dashed $border_strong !important;
    border-radius: $radius !important; padding: 12px !important; flex-direction: column !important; align-items: center !important;
    justify-content: center !important; text-align: center; gap: 2px !important; }
$SIDEBAR [data-testid="stFileUploaderDropzone"]:not(:has([data-testid="stFileChips"])) { min-height: 92px; }
$SIDEBAR [data-testid="stFileUploaderDropzone"]:hover { border-color: $primary !important; background: $primary_soft !important; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] * { color: $text !important; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"] { background: transparent !important; border: 0 !important;
    padding: 0 !important; min-height: 0 !important; height: auto !important; box-shadow: none !important;
    display: flex !important; flex-direction: column; align-items: center; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"] * { font-size: 0 !important; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"] [data-testid="stIconMaterial"] { display: none; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]::before { content: ""; display: block; width: 22px; height: 22px;
    flex: none; margin: 0 auto 6px; background: $muted; -webkit-mask: $icon_upload center / contain no-repeat; mask: $icon_upload center / contain no-repeat; }
$SIDEBAR [data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"]::after { content: "Upload transcript"; display: block;
    font-size: 13px; font-weight: 700; line-height: 1.3; color: $text; }
$SIDEBAR .st-key-calendar_file [data-testid="stBaseButton-secondary"]::before { -webkit-mask-image: $icon_calendar; mask-image: $icon_calendar; }
$SIDEBAR .st-key-calendar_file [data-testid="stBaseButton-secondary"]::after { content: "Meeting invitation"; }
$SIDEBAR [data-testid="stFileUploaderDropzoneInstructions"] { width: 100%; display: flex; justify-content: center; }
$SIDEBAR [data-testid="stFileUploaderDropzoneInstructions"] * { font-size: 0 !important; }
$SIDEBAR [data-testid="stFileUploaderDropzoneInstructions"]::after { content: "TXT or Word file"; font-size: 11px; color: $muted; }
$SIDEBAR .st-key-calendar_file [data-testid="stFileUploaderDropzoneInstructions"]::after { content: "ICS file"; }
$SIDEBAR [data-testid="stFileChip"] { background: #F1F5F9 !important; border-radius: 8px; }
$SIDEBAR [data-testid="stFileChip"] * { color: $text !important; }
$SIDEBAR [data-testid="stTooltipIcon"] * { color: $muted !important; opacity: 1 !important; }
$SIDEBAR [data-testid="stTooltipIcon"] svg, $SIDEBAR [data-testid="stTooltipIcon"] svg * { stroke: $muted !important; }

/* the meeting box and its list */
$SIDEBAR [data-testid="stSelectbox"] div:has(> input), $SIDEBAR [data-baseweb="select"] > div {
    background: $surface !important; border: 1px solid $border_strong !important; border-radius: 8px !important; min-height: 44px; }
$SIDEBAR [data-testid="stSelectbox"] div:has(> input):hover, $SIDEBAR [data-baseweb="select"] > div:hover { border-color: $primary !important; }
$SIDEBAR [data-testid="stSelectbox"] div:has(> input):focus-within { border-color: $primary !important; box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.15); }
$SIDEBAR [data-testid="stSelectbox"] input, $SIDEBAR [data-testid="stSelectbox"] div:has(> input) *,
$SIDEBAR [data-baseweb="select"] * { color: $text !important; -webkit-text-fill-color: $text !important; }
$SIDEBAR [data-testid="stSelectbox"] svg, $SIDEBAR [data-baseweb="select"] svg { fill: $muted !important; }
$OPEN [data-testid="stSelectboxVirtualDropdown"] { background: $surface !important; border: 1px solid $border !important;
    border-radius: $radius !important; box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12); }
$OPEN [data-testid="stSelectboxVirtualDropdown"] [role="option"], $OPEN [data-testid="stSelectboxVirtualDropdown"] [role="option"] * { color: $text !important; }
$OPEN [data-testid="stSelectboxVirtualDropdown"] [role="option"] > div { background: transparent !important; }
$OPEN [data-testid="stSelectboxVirtualDropdown"] [role="option"] > div:hover,
$OPEN [data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] > div { background: $primary_soft !important; }

/* output: one row for each choice, with an icon */
$SIDEBAR [data-testid="stRadio"], $SIDEBAR [data-testid="stRadioGroup"] { width: 100% !important; }
$SIDEBAR [data-testid="stRadioGroup"] { display: flex; flex-direction: column; align-items: stretch !important; gap: 4px; }
$SIDEBAR [data-testid="stRadioGroup"] > div { padding: 0; margin: 0; background: transparent; border: 0; }
$SIDEBAR [data-testid="stRadioOption"] { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px 12px; margin: 0; border-radius: $radius_small; cursor: pointer; }
$SIDEBAR [data-testid="stRadioOption"]:hover { background: #F8FAFC; }
$SIDEBAR [data-testid="stRadioOption"] > div > div:first-child { display: none; }
$SIDEBAR [data-testid="stRadioOption"] p { font-size: 14px; font-weight: 500; }
$SIDEBAR [data-testid="stRadioOption"]::before { content: ""; flex: none; width: 18px; height: 18px; background: $muted;
    -webkit-mask: $icon_doc center / contain no-repeat; mask: $icon_doc center / contain no-repeat; }
$SIDEBAR [data-testid="stRadioGroup"] > div:nth-child(2) [data-testid="stRadioOption"]::before { -webkit-mask-image: $icon_search; mask-image: $icon_search; }
$SIDEBAR [data-testid="stRadioGroup"] > div:has(input:checked) [data-testid="stRadioOption"] { background: $primary_soft; }
$SIDEBAR [data-testid="stRadioGroup"] > div:has(input:checked) [data-testid="stRadioOption"] p { color: $primary_text !important; font-weight: 600; }
$SIDEBAR [data-testid="stRadioGroup"] > div:has(input:checked) [data-testid="stRadioOption"]::before { background: $primary; }

/* the search question */
$SIDEBAR [data-testid="stTextArea"] label { display: none; }
$SIDEBAR [data-baseweb="textarea"], $SIDEBAR [data-baseweb="base-input"], $SIDEBAR textarea {
    background: $surface !important; color: $text !important; -webkit-text-fill-color: $text !important; }
$SIDEBAR [data-baseweb="textarea"], $SIDEBAR [data-testid="stTextAreaRootElement"] { background: $surface !important; border: 1px solid $border_strong !important; border-radius: 8px !important; }
$SIDEBAR [data-baseweb="textarea"]:focus-within, $SIDEBAR [data-testid="stTextAreaRootElement"]:focus-within { border-color: $primary !important; box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.15); }
$SIDEBAR textarea::placeholder { color: $muted !important; -webkit-text-fill-color: $muted !important; opacity: 1; }
[data-testid="stMain"] [data-testid="stRadioOption"]:has(input:checked) > div > div:first-child { background: $primary !important; border-color: $primary !important; }

/* ---------- the workspace before there is a result ---------- */
.mn-hero { max-width: 640px; margin: 8vh auto 24px; text-align: center; }
.mn-hero-icon { width: 64px; height: 64px; margin: 0 auto 16px; border-radius: 50%; background: $primary_soft; color: $primary;
    display: flex; align-items: center; justify-content: center; }
.mn-hero h2 { font-size: 22px; line-height: 1.3; margin: 0; padding: 0; color: $text; }
.mn-hero p { font-size: 14px; color: $muted; margin: 8px 0 0; }
.mn-box { max-width: 640px; margin: 0 auto; background: $surface; border: 1px solid $border; border-radius: $radius; padding: 16px 20px; }
.mn-box-head { display: flex; align-items: center; gap: 10px; padding-bottom: 12px; border-bottom: 1px solid $border; color: $primary; }
.mn-box-head b { font-size: 16px; color: $text; }
.mn-box p { font-size: 14px; color: $muted; margin: 12px 0 0; }

/* the answer tabs of Search, and the progress bar */
[data-testid="stTab"][aria-selected="true"], [data-testid="stTab"][aria-selected="true"] *, [data-baseweb="tab"][aria-selected="true"], [data-baseweb="tab"][aria-selected="true"] * { color: $primary !important; }
[data-testid="stTab"][aria-selected="true"] > div:not([data-testid]), [data-baseweb="tab-highlight"] { background: $primary !important; }
[data-testid="stProgressBarTrack"] { background: $border !important; border-radius: 999px; overflow: hidden; }
[data-testid="stProgressBarTrack"] > div { background: $primary !important; border-radius: 999px; }

@media (max-width: 640px) {
    [data-testid="stMainBlockContainer"] { padding-top: 4.5rem; }
    .mn-topbar { padding-right: 56px; }
    .mn-brand { font-size: 15px; }
    .mn-hero { margin-top: 4vh; }
}
""")


def stylesheet():
    """The rules as one line: a blank line would end the HTML block in markdown."""
    css = SHEET.substitute(SIDEBAR=SIDEBAR, OPEN=OPEN, bar=BAR, bar_gap=BAR + 12, **TOKENS)
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S)).strip()


def apply_theme(topbar=""):
    """Put the stylesheet and the bar on the page. Call it once at the start of each draw."""
    st.markdown(f'<style id="mn-theme">{stylesheet()}</style>{topbar}', unsafe_allow_html=True)


# ----------------------------------------------------------------------------------------------------------------------
# ui.widgets
# ----------------------------------------------------------------------------------------------------------------------

CHIP = re.compile(r"\[?\b(L\d{4}(?:-L?\d{3,4})?)\b\]?")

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
    "border: 1px solid #E2E8F0; border-radius: 12px; background: #FFFFFF;}"
    ".mnh-ring {width: 26px; height: 26px; flex: none; box-sizing: border-box; border-radius: 50%; "
    "border: 3px solid #E2E8F0; border-top-color: #4F46E5; "
    "animation: mnh-spin 0.9s linear infinite;}"
    "@media (prefers-reduced-motion: reduce) {.mnh-ring {animation-duration: 3s;}}"
    "</style>"
)


def loading(text):
    return LOADING_STYLE + f"<div class='mnh-loading'><div class='mnh-ring'></div><div>{html.escape(text)}</div></div>"


# ----------------------------------------------------------------------------------------------------------------------
# The parts of the page that are not Streamlit widgets: the top bar, the step headers of the sidebar, the result of an
# upload, and the empty workspace that fills the main area before there is anything to show.
#
# Every piece of text that comes from a file (names, titles) goes through html.escape. The HTML is built on one line, because
# a blank line would end the HTML block in markdown.
# ----------------------------------------------------------------------------------------------------------------------

APP_NAME = "Meeting Notes Helper"


def esc(text):
    return html.escape(str(text or ""))


def show(markup):
    st.markdown(markup, unsafe_allow_html=True)


def topbar():
    """The dark bar over the page: the university logo, and the name of the app."""
    logo = logo_uri()
    mark = f"<img class='mn-logo' src='{logo}' alt='Khalifa University'>" if logo else ""
    return f"<div class='mn-topbar'>{mark}<span class='mn-brand'>{esc(APP_NAME)}</span></div>"


def sidebar_title():
    show("<h2 class='mn-setup'>Meeting setup</h2>")


def step(title):
    """The title at the top of each card of the sidebar: Upload files, Select meeting, Choose output."""
    show(f"<div class='mn-step'><span class='mn-step-title'>{esc(title)}</span></div>")


def status(kind, headline, detail=""):
    """A one-line result of an upload. kind is 'ok'."""
    more = f"<span>{esc(detail)}</span>" if detail else ""
    show(f"<div class='mn-status mn-{kind}'><b>{esc(headline)}</b>{more}</div>")


def empty(icon, title, text, box_title, box_text):
    """What the main area shows before there is a result: what this page is, and the box where the result will appear."""
    show(f"<div class='mn-hero'><div class='mn-hero-icon'>{svg(icon, 28)}</div><h2>{esc(title)}</h2><p>{esc(text)}</p></div>"
         f"<div class='mn-box'><div class='mn-box-head'>{svg('sparkles', 18)}<b>{esc(box_title)}</b></div>"
         f"<p>{esc(box_text)}</p></div>")


def minutes_empty():
    empty("doc", "Your meeting workspace", "Upload your transcript and select a meeting to generate structured meeting minutes.",
          "AI-generated meeting minutes", "Your generated content will appear here.")


def search_empty(button):
    empty("search", "Search the meeting", f"Type what you want to find in the sidebar, then press \u201c{button}\u201d.",
          "Your answer will appear here",
          "The model searches the transcript itself and answers with the lines it found. "
          "A 7B model searches less than it should, so read the answer against the meeting.")
