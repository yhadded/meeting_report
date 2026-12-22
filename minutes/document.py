"""The minutes as a document: the template, the edits a user makes, the live preview, and the Word file."""
import io
import json
import re
import time
from datetime import date
from pathlib import Path

from config import LOGO, UNITS

# ----------------------------------------------------------------------------------------------------------------------
# The fixed layout of the meeting-minutes template: its text, its sizes and the small helpers that fill it.
# ----------------------------------------------------------------------------------------------------------------------

# What is used when no department, lab or committee was chosen. The real ones are UNITS in config.py.
TITLE = "Meeting"
CHAIR_ROLE = "Chair"
OPENING_TITLE = "Opening and Welcome"
ACTIONS_LEAD = "All / Respective Leads"
ORGANISATION = "Khalifa University"
ACTIONS_TITLE = "Actions and Follow-up"
CLOSING_TITLE = "Closing"

COLUMNS = 3          # names per row in the Attendees and Apologies grids
ATTENDEE_ROWS = 9    # rows the template has; more are added when the list is longer
APOLOGY_ROWS = 2

MONTHS = ("January February March April May June July August September October November December").split()


def parse_day(iso):
    try:
        return date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None


def long_date(iso):
    day = parse_day(iso)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}" if day else ""


def short_date(iso):
    day = parse_day(iso)
    return f"{day.day:02d}-{day.month:02d}-{day.year}" if day else ""


def year_of(iso):
    day = parse_day(iso)
    return day.year if day else None


def second_title(iso):
    year = year_of(iso)
    return f"Meeting Minutes {year}" if year else "Meeting Minutes"


def footer_title(iso, title=None):
    year = year_of(iso)
    title = clean_text(title) or TITLE
    return f"{title} Minutes {year}" if year else f"{title} Minutes"


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def blank_header(**given):
    header = {"title": TITLE, "chair": "", "chair_role": CHAIR_ROLE, "recorded_by": "", "date_iso": "",
              "time": "", "location": ""}
    for key, value in given.items():
        value = clean_text(value)
        if key in header and (value or key not in ("title", "chair_role")):   # a blank title or role keeps the default
            header[key] = value
    return header


def numbered(rows):
    """Number every row of the discussion table in order, as the template's '9. Actions and Follow-up' does."""
    return [dict(row, number=i) for i, row in enumerate(rows, 1)]


# ----------------------------------------------------------------------------------------------------------------------
# Edits the user makes on the preview page: the state behind it, how it goes to and comes back from the page, and the
# minutes that the Word file is built from. No Streamlit here, so the rules can be tested alone.
# ----------------------------------------------------------------------------------------------------------------------

HEADER_TEXT = ("title", "chair", "chair_role", "recorded_by", "time", "location")
BULLET_MARK = re.compile(r"^\s*(?:[-•*]\s+)")
WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
DAY_MONTH_YEAR = re.compile(rf"^{WEEKDAY}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]+)\.?,?\s+(\d{{4}})$", re.I)
MONTH_DAY_YEAR = re.compile(rf"^{WEEKDAY}([A-Za-z]+)\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})$", re.I)
NUMERIC_DAY_FIRST = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")


def _month(word):
    """Month number from a name or its start (Dec, Sept, december), None when it is not one."""
    word = word.lower()
    if len(word) >= 3:
        for number, name in enumerate(MONTHS, 1):
            if name.lower().startswith(word):
                return number
    return None


def read_day(text):
    """The date as YYYY-MM-DD, from what a person types: 2026-12-17, 17 December 2026, December 17th 2026, 17/12/2026
    (day first). None when it cannot be read."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return None
    if parse_day(text):
        return text
    found = DAY_MONTH_YEAR.match(text)
    if found:
        day, month, year = int(found.group(1)), _month(found.group(2)), int(found.group(3))
    else:
        found = MONTH_DAY_YEAR.match(text)
        if found:
            month, day, year = _month(found.group(1)), int(found.group(2)), int(found.group(3))
        else:
            found = NUMERIC_DAY_FIRST.match(text)
            if not found:
                return None
            day, month, year = int(found.group(1)), int(found.group(2)), int(found.group(3))
    try:
        return date(year, month, day).isoformat() if month else None
    except ValueError:
        return None


def bullets_to_text(bullets):
    return "\n".join(clean_text(b) for b in bullets or [] if clean_text(b))


def bullets_from_text(text):
    """One bullet per line; a typed '-' or '•' at the start of a line is dropped, empty lines are skipped."""
    lines = (clean_text(BULLET_MARK.sub("", line)) for line in str(text or "").splitlines())
    return [line for line in lines if line]


def new_state(minutes, stamp, ident=0, epoch=0):
    """What the page starts from: the minutes as the program wrote them."""
    header = minutes["header"]
    state_header = {key: header.get(key) or "" for key in HEADER_TEXT}
    state_header["date_iso"] = header.get("date_iso") or ""
    state_header["date_text"] = long_date(state_header["date_iso"])
    rows = [{"uid": i, "title": row.get("title") or "", "lead": row.get("lead") or "",
             "text": bullets_to_text(row.get("bullets"))} for i, row in enumerate(minutes.get("rows") or [], 1)]
    return {"stamp": stamp, "id": ident, "epoch": epoch, "header": state_header,
            "attendees": list(minutes.get("attendees") or []), "apologies": list(minutes.get("apologies") or []),
            "rows": rows, "original_rows": len(rows)}


def sync_date(state):
    """Reads the date box. An empty box empties the date; a date that cannot be read keeps the last good one.
    Returns True when the box can be read (or is empty)."""
    header = state["header"]
    text = clean_text(header.get("date_text"))
    if not text:
        header["date_iso"] = ""
        return True
    iso = read_day(text)
    if iso:
        header["date_iso"] = iso
        return True
    return False


def edited_minutes(minutes, state):
    """The minutes with the user's edits: what the Word file is built from. Empty names and empty topics are left out."""
    sync_date(state)
    header = dict(minutes["header"])
    for key in HEADER_TEXT:
        header[key] = clean_text(state["header"].get(key))
    header["date_iso"] = state["header"].get("date_iso") or ""
    rows = []
    for row in state["rows"]:
        title, lead, bullets = clean_text(row.get("title")), clean_text(row.get("lead")), bullets_from_text(row.get("text"))
        if title or lead or bullets:
            rows.append({"title": title, "lead": lead, "bullets": bullets})
    names = lambda values: [clean_text(n) for n in values if clean_text(n)]
    return dict(minutes, header=header, attendees=names(state["attendees"]), apologies=names(state["apologies"]),
                rows=rows)


def is_edited(minutes, state):
    """True when the user changed anything: the edited minutes differ from the program's own, read the same way."""
    base = new_state(minutes, state["stamp"], state["id"], state["epoch"])
    return edited_minutes(minutes, state) != edited_minutes(minutes, base)


MAX_NAMES, MAX_ROWS, MAX_BULLETS, MAX_TEXT = 300, 200, 100, 2000


def page_value(state):
    """The edits as the page takes them in: header text, names and topics with their bullets as a list."""
    header = state["header"]
    return {"header": {key: header.get(key) or "" for key in (*HEADER_TEXT, "date_text")}, "date_iso": header.get("date_iso") or "",
            "attendees": list(state["attendees"]), "apologies": list(state["apologies"]),
            "rows": [{"uid": row["uid"], "title": row["title"], "lead": row["lead"], "bullets": bullets_from_text(row["text"])}
                     for row in state["rows"]],
            "anchor": state["original_rows"] - 1}


def _text(value):
    return clean_text(value)[:MAX_TEXT]


def _texts(values, limit):
    return [_text(v) for v in values[:limit]] if isinstance(values, list) else []


def apply_page(state, value):
    """Takes what the page sends back into the state. The page is the user's browser, so nothing is trusted: anything that
    is not the expected shape is left out. Returns True when the value could be read."""
    if not isinstance(value, dict) or not isinstance(value.get("header"), dict):
        return False
    for key in (*HEADER_TEXT, "date_text"):
        if key in value["header"]:
            state["header"][key] = _text(value["header"][key])
    state["attendees"] = _texts(value.get("attendees"), MAX_NAMES)
    state["apologies"] = _texts(value.get("apologies"), MAX_NAMES)
    rows = []
    for i, row in enumerate((value.get("rows") if isinstance(value.get("rows"), list) else [])[:MAX_ROWS], 1):
        if not isinstance(row, dict):
            continue
        uid = row.get("uid")
        bullets = [b for b in _texts(row.get("bullets"), MAX_BULLETS) if b]
        rows.append({"uid": uid if isinstance(uid, (int, str)) and not isinstance(uid, bool) else f"r{i}",
                     "title": _text(row.get("title")), "lead": _text(row.get("lead")), "text": "\n".join(bullets)})
    state["rows"] = rows
    return True


# ----------------------------------------------------------------------------------------------------------------------
# A live view of the minutes while the model writes them.
#
# The model's answer is JSON that grows piece by piece. partial_json reads the part that exists so far, live_rows turns it
# into the rows of the template, and Live hands the preview to the page, not more often than every quarter of a second.
# What the page shows is the model's raw text: the program checks every bullet only after the model has finished.
# ----------------------------------------------------------------------------------------------------------------------

MAX_CUTS = 14       # places where a text that cannot be closed as it is gets cut back to


def partial_json(text):
    """The JSON value in a text that may stop anywhere. An open string, list or object is closed, and a key that has
    no value yet is left out. None when nothing can be read yet."""
    text = text or ""
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return None
    text = text[start:]
    stack, in_string, escaped, hex_left = [], False, False, 0
    cuts = []   # (text kept, what closes it) at every place the text could end and still make sense
    for i, ch in enumerate(text):
        if in_string:
            if hex_left:
                hex_left -= 1
            elif escaped:
                escaped = False
                if ch == "u":
                    hex_left = 4
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch in "}]":
            if stack:
                stack.pop()
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch == ",":
            cuts.append((text[:i], "".join(reversed(stack))))
    tail = text
    if in_string:
        if hex_left:
            tail = tail[:len(tail) - (4 - hex_left) - 2]    # a \uXXXX that is not finished
        elif escaped:
            tail = tail[:-1]
        tail += '"'
    for kept, closers in [(tail, "".join(reversed(stack)))] + cuts[::-1][:MAX_CUTS]:
        try:
            return json.loads(kept + closers)
        except ValueError:
            continue
    return None


def _bullets(items):
    out = []
    for item in items if isinstance(items, list) else []:
        text = clean_text(item.get("text")) if isinstance(item, dict) else ""
        if text:
            out.append(text)
    return out


def _once(bullets):
    """Each bullet once: the live view shows what the model writes before it is checked, and a small model can repeat itself."""
    found = {}
    for bullet in bullets:
        found.setdefault(bullet.casefold(), bullet)
    return list(found.values())


def live_rows(parts, total=1):
    """The rows of the template from the answers read so far (one dict per part of the meeting, the last may be half written).
    Opening comes from the first part only and closing from the last part only, as in the finished minutes."""
    parts = [p if isinstance(p, dict) else {} for p in parts] or [{}]
    rows = [{"title": OPENING_TITLE, "lead": "", "bullets": _bullets(parts[0].get("opening"))}]
    for part in parts:
        topics = part.get("topics")
        for topic in topics if isinstance(topics, list) else []:
            if not isinstance(topic, dict):
                continue
            title, bullets = clean_text(topic.get("title")), _bullets(topic.get("bullets"))
            if title or bullets:
                rows.append({"title": title or "…", "lead": clean_text(topic.get("lead")), "bullets": bullets})
    rows.append({"title": ACTIONS_TITLE, "lead": "", "bullets": [b for part in parts for b in _bullets(part.get("actions"))]})
    rows.append({"title": CLOSING_TITLE, "lead": "",
                 "bullets": _bullets(parts[-1].get("closing")) if len(parts) >= total else []})
    for row in rows:
        row["bullets"] = _once(row["bullets"])
    return rows


class Live:
    """Gives the page a preview of the minutes while the model writes. frame holds what is already known: header, attendees,
    apologies. callback(preview) draws it; calls come at most every `interval` seconds."""

    def __init__(self, callback, frame, interval=0.25, clock=time.monotonic):
        self.callback, self.frame, self.interval, self.clock = callback, frame, interval, clock
        self.done, self.current, self.total, self.sent = [], None, 1, None

    def part(self, number, total):
        self.total, self.current = total, ""
        self.send()

    def text(self, text):
        self.current = text
        now = self.clock()
        if self.sent is None or now - self.sent >= self.interval:
            self.send()

    def finish(self, data):
        self.done.append(data)
        self.current = None
        self.send()

    def send(self):
        parts = list(self.done)
        if self.current is not None:
            parts.append(partial_json(self.current) or {})
        self.sent = self.clock()
        self.callback(dict(self.frame, rows=live_rows(parts, self.total)))


# ----------------------------------------------------------------------------------------------------------------------
# Build the minutes as a Word file that follows the layout of the template.
# ----------------------------------------------------------------------------------------------------------------------

BODY_FONT, HEAD_FONT = "Times New Roman", "Cambria"
BODY_SIZE, SMALL_SIZE, TITLE_SIZE = 11.5, 10.5, 13
GRAY = "D9D9D9"
PAGE_LEFT, PAGE_RIGHT, TABLE_WIDTH = 1.25, 0.35, 6.9     # inches: the template's tables run a little past the text
BULLET_NUM = 90
TITLE_RIGHT_INDENT = 0.9   # keeps the title centred on the page although the tables run past the right margin


def _imports():
    import docx
    import docx.enum.table
    import docx.enum.text
    import docx.oxml
    import docx.oxml.ns
    import docx.shared
    return {
        "Document": docx.Document, "WD_TABLE_ALIGNMENT": docx.enum.table.WD_TABLE_ALIGNMENT,
        "WD_ALIGN_PARAGRAPH": docx.enum.text.WD_ALIGN_PARAGRAPH, "OxmlElement": docx.oxml.OxmlElement,
        "parse_xml": docx.oxml.parse_xml, "nsdecls": docx.oxml.ns.nsdecls, "qn": docx.oxml.ns.qn,
        "Inches": docx.shared.Inches, "Pt": docx.shared.Pt, "RGBColor": docx.shared.RGBColor,
    }


def _font(run, size, name, bold=False, italic=False, color=None, m=None):
    run.font.size = m["Pt"](size)
    run.font.name = name
    run.bold, run.italic = bold, italic
    rpr = run._r.get_or_add_rPr()
    fonts = rpr.find(m["qn"]("w:rFonts"))
    if fonts is None:
        fonts = m["OxmlElement"]("w:rFonts")
        rpr.insert(0, fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(m["qn"](attr), name)
    if color:
        run.font.color.rgb = m["RGBColor"].from_string(color)


def _write(paragraph, text, m, size=BODY_SIZE, name=BODY_FONT, **style):
    run = paragraph.add_run(text)
    _font(run, size, name, m=m, **style)
    return run


def _spacing(paragraph, m, before=0, after=0):
    fmt = paragraph.paragraph_format
    fmt.space_before, fmt.space_after, fmt.line_spacing = m["Pt"](before), m["Pt"](after), 1.0


def _shade(cell, m, fill=GRAY):
    props = cell._tc.get_or_add_tcPr()
    shade = m["OxmlElement"]("w:shd")
    shade.set(m["qn"]("w:val"), "clear")
    shade.set(m["qn"]("w:color"), "auto")
    shade.set(m["qn"]("w:fill"), fill)
    props.append(shade)


def _borders(table, m):
    props = table._tbl.tblPr
    borders = m["OxmlElement"]("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = m["OxmlElement"](f"w:{side}")
        for key, value in (("val", "single"), ("sz", "6"), ("space", "0"), ("color", "000000")):
            edge.set(m["qn"](f"w:{key}"), value)
        borders.append(edge)
    props.append(borders)


def _fixed(table, widths, m):
    table.autofit = False
    table.alignment = m["WD_TABLE_ALIGNMENT"].LEFT
    props = table._tbl.tblPr
    layout = m["OxmlElement"]("w:tblLayout")
    layout.set(m["qn"]("w:type"), "fixed")
    props.append(layout)
    for old in props.findall(m["qn"]("w:tblW")):
        props.remove(old)
    total = m["OxmlElement"]("w:tblW")
    total.set(m["qn"]("w:w"), str(int(sum(widths) * 1440)))
    total.set(m["qn"]("w:type"), "dxa")
    props.append(total)
    for cell_width, column in zip(widths, table.columns):
        column.width = m["Inches"](cell_width)
    for row in table.rows:
        for cell_width, cell in zip(widths, row.cells):
            cell.width = m["Inches"](cell_width)


def _min_height(row, inches, m):
    props = row._tr.get_or_add_trPr()
    height = m["OxmlElement"]("w:trHeight")
    height.set(m["qn"]("w:val"), str(int(inches * 1440)))
    height.set(m["qn"]("w:hRule"), "atLeast")
    props.append(height)


def _keep_together(row, m):
    row._tr.get_or_add_trPr().append(m["OxmlElement"]("w:cantSplit"))


def _repeat_header(row, m):
    props = row._tr.get_or_add_trPr()
    props.append(m["OxmlElement"]("w:tblHeader"))


def _add_bullet_style(doc, m):
    numbering = doc.part.numbering_part.element
    abstract = m["parse_xml"](
        f'<w:abstractNum {m["nsdecls"]("w")} w:abstractNumId="{BULLET_NUM}"><w:multiLevelType w:val="hybridMultilevel"/>'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="●"/>'
        '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>'
        f'<w:rPr><w:rFonts w:ascii="{BODY_FONT}" w:hAnsi="{BODY_FONT}" w:cs="{BODY_FONT}" w:hint="default"/>'
        '<w:sz w:val="23"/></w:rPr></w:lvl></w:abstractNum>')
    first_num = numbering.find(m["qn"]("w:num"))
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    numbering.append(m["parse_xml"](
        f'<w:num {m["nsdecls"]("w")} w:numId="{BULLET_NUM}"><w:abstractNumId w:val="{BULLET_NUM}"/></w:num>'))


def _bulleted(paragraph, m):
    props = paragraph._p.get_or_add_pPr()
    numbering = m["OxmlElement"]("w:numPr")
    level, number = m["OxmlElement"]("w:ilvl"), m["OxmlElement"]("w:numId")
    level.set(m["qn"]("w:val"), "0")
    number.set(m["qn"]("w:val"), str(BULLET_NUM))
    numbering.append(level)
    numbering.append(number)
    props.append(numbering)


def _cell_text(cell, text, m, bold=False, size=BODY_SIZE):
    paragraph = cell.paragraphs[0]
    _spacing(paragraph, m)
    _write(paragraph, text, m, size=size, bold=bold)
    return paragraph


def _header_table(doc, header, m):
    widths = [TABLE_WIDTH / 4] * 4
    table = doc.add_table(rows=3, cols=4)
    _borders(table, m)
    rows = table.rows
    _cell_text(rows[0].cells[0], "Chair", m, bold=True)
    _cell_text(rows[0].cells[1], header.get("chair", ""), m)
    merged = rows[0].cells[2].merge(rows[0].cells[3])
    _cell_text(merged, header.get("chair_role", ""), m)
    _cell_text(rows[1].cells[0], "Minutes recorded by", m, bold=True)
    _cell_text(rows[1].cells[1], header.get("recorded_by", ""), m)
    _cell_text(rows[1].cells[2], "Time", m, bold=True)
    _cell_text(rows[1].cells[3], header.get("time", ""), m)
    _cell_text(rows[2].cells[0], "Date of Meeting", m, bold=True)
    _cell_text(rows[2].cells[1], long_date(header.get("date_iso")), m)
    _cell_text(rows[2].cells[2], "Location", m, bold=True)
    _cell_text(rows[2].cells[3], header.get("location", ""), m)
    for row, labels in zip(rows, ((0,), (0, 2), (0, 2))):
        for index in labels:
            _shade(row.cells[index], m)
        _min_height(row, 0.27, m)
    _fixed(table, widths, m)
    return table


def _name_grid(table, title, names, minimum_rows, m):
    """A shaded title row, then the names laid out across COLUMNS columns, row by row."""
    start = len(table.rows)
    row = table.add_row()
    cell = row.cells[0].merge(row.cells[-1])
    _shade(cell, m)
    _cell_text(cell, title, m, bold=True)
    _min_height(row, 0.25, m)
    count = max(minimum_rows, -(-len(names) // COLUMNS))
    for r in range(count):
        row = table.add_row()
        _min_height(row, 0.25, m)
        for c in range(COLUMNS):
            at = r * COLUMNS + c
            _cell_text(row.cells[c], names[at] if at < len(names) else "", m)
    return start


def _attendee_table(doc, attendees, apologies, m):
    table = doc.add_table(rows=0, cols=COLUMNS)
    _borders(table, m)
    _name_grid(table, "Attendees", attendees, ATTENDEE_ROWS, m)
    _name_grid(table, "Apologies", apologies, APOLOGY_ROWS, m)
    _fixed(table, [TABLE_WIDTH / COLUMNS] * COLUMNS, m)
    return table


def _discussion_table(doc, rows, m):
    widths = [TABLE_WIDTH - 1.75, 1.75]
    table = doc.add_table(rows=1, cols=2)
    _borders(table, m)
    for cell, label in zip(table.rows[0].cells, ("Meeting discussion", "Lead")):
        _shade(cell, m)
        _cell_text(cell, label, m, bold=True)
    _min_height(table.rows[0], 0.3, m)
    _repeat_header(table.rows[0], m)
    for row in numbered(rows):
        new_row = table.add_row()
        _keep_together(new_row, m)
        cells = new_row.cells
        heading = cells[0].paragraphs[0]
        _spacing(heading, m, before=2, after=1)
        _write(heading, f"{row['number']}. {row['title']}", m, bold=True)
        bullets = [b for b in row.get("bullets", []) if b]
        for bullet in bullets:
            paragraph = cells[0].add_paragraph()
            _spacing(paragraph, m, after=1)
            _bulleted(paragraph, m)
            _write(paragraph, bullet, m)
        if not bullets:
            _spacing(cells[0].add_paragraph(), m, after=2)
        _cell_text(cells[1], row.get("lead", ""), m)
        _spacing(cells[1].paragraphs[0], m, before=2)
    _fixed(table, widths, m)
    return table


def _prepared_by(doc, header, m):
    """The sign-off under the table: who recorded the minutes and where they work. Left out when no name was given."""
    name = clean_text(header.get("recorded_by"))
    if not name:
        return
    unit = clean_text(header.get("title"))
    place = f"{ORGANISATION}, {unit.removesuffix(' Meeting')}" if unit.endswith("Department Meeting") else ORGANISATION
    _gap(doc, m, 28)
    for number, text in enumerate(("Minutes Prepared By:", name, place)):
        paragraph = doc.add_paragraph()
        _spacing(paragraph, m)
        _write(paragraph, text, m, bold=not number)


def _page_setup(doc, minutes, m, logo):
    section = doc.sections[0]
    section.page_width, section.page_height = m["Inches"](8.5), m["Inches"](11)
    section.left_margin, section.right_margin = m["Inches"](PAGE_LEFT), m["Inches"](PAGE_RIGHT)
    section.top_margin, section.bottom_margin = m["Inches"](1.2), m["Inches"](1.1)
    section.header_distance, section.footer_distance = m["Inches"](0.5), m["Inches"](0.4)
    head = section.header.paragraphs[0]
    if logo and Path(logo).is_file():
        head.add_run().add_picture(str(logo), width=m["Inches"](1.5))
    iso = minutes["header"].get("date_iso")
    foot = section.footer.paragraphs[0]
    _spacing(foot, m)
    _write(foot, footer_title(iso, minutes["header"].get("title")), m, size=SMALL_SIZE, name=HEAD_FONT)
    if short_date(iso):
        line = section.footer.add_paragraph()
        _spacing(line, m)
        _write(line, short_date(iso), m, size=SMALL_SIZE, name=HEAD_FONT)


def _title(doc, minutes, m):
    iso = minutes["header"].get("date_iso")
    for text in (minutes["header"].get("title") or TITLE, second_title(iso)):
        paragraph = doc.add_paragraph()
        paragraph.alignment = m["WD_ALIGN_PARAGRAPH"].CENTER
        paragraph.paragraph_format.right_indent = m["Inches"](TITLE_RIGHT_INDENT)
        _spacing(paragraph, m, after=2)
        _write(paragraph, text, m, size=TITLE_SIZE, name=HEAD_FONT, bold=True)
    _spacing(paragraph, m, after=10)


def _gap(doc, m, points=10):
    paragraph = doc.add_paragraph()
    _spacing(paragraph, m)
    paragraph.paragraph_format.line_spacing = m["Pt"](points)
    return paragraph


def build_minutes_docx(minutes, target, logo=LOGO):
    """minutes = {header, attendees, apologies, rows: [{title, lead, bullets}]}."""
    m = _imports()
    doc = m["Document"]()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = BODY_FONT, m["Pt"](BODY_SIZE)
    _add_bullet_style(doc, m)
    _page_setup(doc, minutes, m, logo)
    # the first paragraph of a new document is empty; the title takes its place
    for empty in list(doc.paragraphs):
        if not empty.text:
            doc.element.body.remove(empty._p)
    _title(doc, minutes, m)
    _header_table(doc, minutes["header"], m)
    _gap(doc, m, 14)
    _attendee_table(doc, minutes.get("attendees") or [], minutes.get("apologies") or [], m)
    _gap(doc, m, 14)
    _discussion_table(doc, minutes.get("rows") or [], m)
    _prepared_by(doc, minutes["header"], m)
    _gap(doc, m, 6)
    doc.core_properties.title = f"{minutes['header'].get('title') or TITLE} - {second_title(minutes['header'].get('date_iso'))}"
    doc.core_properties.author = "Meeting Notes Helper"
    doc.save(target if hasattr(target, "write") else str(target))


def minutes_docx_bytes(minutes, logo=LOGO):
    buffer = io.BytesIO()
    build_minutes_docx(minutes, buffer, logo)
    return buffer.getvalue()


# ----------------------------------------------------------------------------------------------------------------------
# The department, lab or committee the minutes are for (the list is UNITS in config.py).
# ----------------------------------------------------------------------------------------------------------------------

OTHER = "Other\u2026"


def unit_fields(choice, typed_title=""):
    """The title and the chair's role of the minutes for the unit that was chosen (or for a title that was typed)."""
    for unit in UNITS:
        if unit["name"] == choice:
            return {"title": unit["title"], "chair_role": unit["chair_role"]}
    return {"title": clean_text(typed_title) or TITLE, "chair_role": CHAIR_ROLE}
