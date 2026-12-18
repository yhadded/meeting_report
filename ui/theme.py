"""The look of the app: one stylesheet, put on the page once per draw, together with the dark bar at the top.

The colours, the font and the corner radius are named at the top, and every rule below uses those names. The sidebar has its
own colours whatever the Streamlit theme says (the theme file is not part of the project), so a theme with a dark sidebar
cannot put light text on a light box."""
import re
from string import Template

import streamlit as st

from ui.icons import mask_url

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
