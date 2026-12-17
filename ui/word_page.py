"""The minutes drawn as the Word template.

`word_page` is the editable page: a Streamlit component (ui/page_assets) that the user types into, and that hands every
change back. `live_html` is the same page, read only, for the live view while the model is still writing. Both use
page.css, so what is written live turns into the editable page without the layout jumping."""
import base64
import html
import math
import re
from functools import lru_cache
from pathlib import Path

import streamlit.components.v1 as components

from minutes.edit import page_value
from minutes.template import (
    APOLOGY_ROWS, ATTENDEE_ROWS, COLUMNS, LOGO, TITLE, footer_title, long_date, second_title, short_date,
)

ASSETS = Path(__file__).parent / "page_assets"
_component = components.declare_component("word_page", path=str(ASSETS))


@lru_cache(maxsize=1)
def logo_uri():
    try:
        return "data:image/png;base64," + base64.b64encode(Path(LOGO).read_bytes()).decode()
    except OSError:
        return ""


def page_args(state, focus=False):
    """What the page is drawn from: the user's edits so far, plus the fixed parts of the template. `focus` is True for the one
    draw that follows a click on Edit: the page then puts the cursor in its first field."""
    return {"page": dict(page_value(state), logo=logo_uri(),
                         title_default=TITLE, columns=COLUMNS, min_attendees=ATTENDEE_ROWS, min_apologies=APOLOGY_ROWS),
            "focus": focus}


def word_page(state, key, focus=False):
    """Draws the editable page. Returns what the page last sent back (None until the user has changed something)."""
    return _component(key=key, default=None, **page_args(state, focus))


@lru_cache(maxsize=1)
def _css():
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S)).strip()


def page_style():
    """The page's stylesheet as one line (a blank line would end the HTML block in markdown), with the logo."""
    logo = f".wp-logo{{background-image:url({logo_uri()});}}" if logo_uri() else ""
    return f"<style>{_css()}{logo}</style>"


def _esc(text):
    return html.escape(re.sub(r"\s+", " ", str(text or "")).strip())


def _cols(widths):
    return "<colgroup>" + "".join(f"<col style='width:{w}%'>" for w in widths) + "</colgroup>"


def _label(text, span=0):
    return f"<td class='lab'{f' colspan={span}' if span else ''}><div class='wp-cell'>{text}</div></td>"


def _field(text, span=0):
    return f"<td{f' colspan={span}' if span else ''}><div class='wp-cell'>{_esc(text)}</div></td>"


def _grid(title, names, minimum):
    names = list(names)
    rows = max(minimum, math.ceil(len(names) / COLUMNS))
    body = "".join("<tr>" + "".join(_field(names[r * COLUMNS + c] if r * COLUMNS + c < len(names) else "")
                                     for c in range(COLUMNS)) + "</tr>" for r in range(rows))
    return f"<tr>{_label(title, COLUMNS)}</tr>{body}"


def live_html(minutes):
    """The minutes as the page looks, read only, with a cursor after the newest word. The box keeps its bottom edge in
    view, so the newest text never scrolls away."""
    h = minutes["header"]
    iso = h.get("date_iso")
    out = ["<div class='wp-livebox'><div class='wp-wrap wp-live'><div class='wp-sheet'><div class='wp-logo'></div>",
           f"<div class='wp-title'><div>{_esc(h.get('title') or TITLE)}</div><div>{_esc(second_title(iso))}</div></div>"]
    out.append("<table class='wp-tbl'>" + _cols([25, 25, 25, 25])
               + f"<tr>{_label('Chair')}{_field(h.get('chair'))}{_field(h.get('chair_role'), 2)}</tr>"
               + f"<tr>{_label('Minutes recorded by')}{_field(h.get('recorded_by'))}{_label('Time')}{_field(h.get('time'))}</tr>"
               + f"<tr>{_label('Date of Meeting')}{_field(long_date(iso))}{_label('Location')}{_field(h.get('location'))}</tr></table>")
    out.append("<div class='wp-gap'></div><table class='wp-tbl wp-names'>" + _cols([100 / COLUMNS] * COLUMNS)
               + _grid("Attendees", minutes.get("attendees") or [], ATTENDEE_ROWS)
               + _grid("Apologies", minutes.get("apologies") or [], APOLOGY_ROWS) + "</table><div class='wp-gap'></div>")
    rows = minutes.get("rows") or []
    shown = [[_esc(b) for b in (row.get("bullets") or []) if _esc(b)] for row in rows]
    # the cursor stands in the row that holds the newest text, not in the empty rows of the template below it
    filled = [i for i, bullets in enumerate(shown) if bullets]
    cursor_row = filled[-1] if filled else (0 if rows else -1)
    body = []
    for i, (row, bullets) in enumerate(zip(rows, shown)):
        if i == cursor_row:
            bullets = bullets[:-1] + [bullets[-1] + "<span class='wp-cursor'>▌</span>"] if bullets else ["<span class='wp-cursor'>▌</span>"]
        lines = "".join(f"<div class='wp-b'><span class='wp-dot'>●</span><span class='wp-bt'>{b}</span></div>" for b in bullets)
        body.append(f"<tr class='wp-row'><td><div class='wp-h'><span class='wp-n'>{i + 1}.</span> {_esc(row.get('title'))}</div>"
                    f"<div>{lines}</div><div class='wp-after'></div></td>{_field(row.get('lead'))}</tr>")
    out.append("<table class='wp-tbl wp-disc'>" + _cols([74.64, 25.36])
               + f"<tr>{_label('Meeting discussion')}{_label('Lead')}</tr>" + "".join(body) + "</table>")
    out.append(f"<div class='wp-foot'><div>{_esc(footer_title(iso))}</div><div>{_esc(short_date(iso))}</div></div>")
    out.append("</div></div></div>")
    return "".join(out)
