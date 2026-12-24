import io
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from config import LOGO
from meeting.dates import long_date, short_date
from minutes.template import clean_text, footer_title, second_title, TITLE


COLUMNS = 3

ATTENDEE_ROWS = 9

APOLOGY_ROWS = 2

GRAY, LIGHT_GRAY = "D9D9D9", "EDEDED"

SUBTOPIC_INDENT = 0.2

BODY_FONT, HEAD_FONT = "Times New Roman", "Cambria"

BODY_SIZE, SMALL_SIZE, TITLE_SIZE = 11.5, 10.5, 13

BULLET_NUM = 90

PAGE_LEFT, PAGE_RIGHT, TABLE_WIDTH = 1.25, 0.35, 6.9

TITLE_RIGHT_INDENT = 0.9



def _el(tag, **values):
    element = OxmlElement(f"w:{tag}")
    for key, value in values.items():
        element.set(qn(f"w:{key}"), str(value))
    return element



def _font(run, size, name, bold=False, italic=False, color=None):
    run.font.size, run.font.name = Pt(size), name
    run.bold, run.italic = bold, italic
    fonts = run._r.rPr.rFonts
    fonts.set(qn("w:cs"), name)
    fonts.set(qn("w:eastAsia"), name)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)



def _write(paragraph, text, size=BODY_SIZE, name=BODY_FONT, **style):
    run = paragraph.add_run(text)
    _font(run, size, name, **style)
    return run



def _spacing(paragraph, before=0, after=0):
    fmt = paragraph.paragraph_format
    fmt.space_before, fmt.space_after, fmt.line_spacing = Pt(before), Pt(after), 1.0



def _shade(cell, fill=GRAY):
    cell._tc.get_or_add_tcPr().append(_el("shd", val="clear", color="auto", fill=fill))



def _borders(table):
    borders = _el("tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_el(side, val="single", sz=6, space=0, color="000000"))
    table._tbl.tblPr.append(borders)



def _fixed(table, widths):
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    props = table._tbl.tblPr
    for old in props.findall(qn("w:tblW")):
        props.remove(old)
    props.append(_el("tblW", w=int(sum(widths) * 1440), type="dxa"))
    for width, column in zip(widths, table.columns):
        column.width = Inches(width)
    for row in table.rows:
        for width, cell in zip(widths, row.cells):
            cell.width = Inches(width)



def _row_setting(row, tag, **values):
    row._tr.get_or_add_trPr().append(_el(tag, **values))



def _min_height(row, inches):
    _row_setting(row, "trHeight", val=int(inches * 1440), hRule="atLeast")



def _add_bullet_style(doc):
    numbering = doc.part.numbering_part.element
    abstract = parse_xml(
        f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{BULLET_NUM}"><w:multiLevelType w:val="hybridMultilevel"/>'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="●"/>'
        '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>'
        f'<w:rPr><w:rFonts w:ascii="{BODY_FONT}" w:hAnsi="{BODY_FONT}" w:cs="{BODY_FONT}" w:hint="default"/>'
        '<w:sz w:val="23"/></w:rPr></w:lvl></w:abstractNum>')
    first_num = numbering.find(qn("w:num"))
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    numbering.append(parse_xml(
        f'<w:num {nsdecls("w")} w:numId="{BULLET_NUM}"><w:abstractNumId w:val="{BULLET_NUM}"/></w:num>'))



def _bulleted(paragraph):
    numbering = _el("numPr")
    numbering.append(_el("ilvl", val=0))
    numbering.append(_el("numId", val=BULLET_NUM))
    paragraph._p.get_or_add_pPr().append(numbering)



def _cell_text(cell, text, bold=False, size=BODY_SIZE):
    paragraph = cell.paragraphs[0]
    _spacing(paragraph)
    _write(paragraph, text, size=size, bold=bold)
    return paragraph



def _header_table(doc, header):
    widths = [TABLE_WIDTH / 4] * 4
    table = doc.add_table(rows=3, cols=4)
    _borders(table)
    rows = table.rows
    _cell_text(rows[0].cells[0], "Chair", bold=True)
    _cell_text(rows[0].cells[1], header.get("chair", ""))
    merged = rows[0].cells[2].merge(rows[0].cells[3])
    _cell_text(merged, header.get("chair_role", ""))
    _cell_text(rows[1].cells[0], "Minutes recorded by", bold=True)
    _cell_text(rows[1].cells[1], header.get("recorded_by", ""))
    _cell_text(rows[1].cells[2], "Time", bold=True)
    _cell_text(rows[1].cells[3], header.get("time", ""))
    _cell_text(rows[2].cells[0], "Date of Meeting", bold=True)
    _cell_text(rows[2].cells[1], long_date(header.get("date_iso")))
    _cell_text(rows[2].cells[2], "Location", bold=True)
    _cell_text(rows[2].cells[3], header.get("location", ""))
    for row, labels in zip(rows, ((0,), (0, 2), (0, 2))):
        for index in labels:
            _shade(row.cells[index])
        _min_height(row, 0.27)
    _fixed(table, widths)
    return table



def _name_grid(table, title, names, minimum_rows):
    start = len(table.rows)
    row = table.add_row()
    cell = row.cells[0].merge(row.cells[-1])
    _shade(cell)
    _cell_text(cell, title, bold=True)
    _min_height(row, 0.25)
    count = max(minimum_rows, -(-len(names) // COLUMNS))
    for r in range(count):
        row = table.add_row()
        _min_height(row, 0.25)
        for c in range(COLUMNS):
            at = r * COLUMNS + c
            _cell_text(row.cells[c], names[at] if at < len(names) else "")
    return start



def _attendee_table(doc, attendees, apologies):
    table = doc.add_table(rows=0, cols=COLUMNS)
    _borders(table)
    _name_grid(table, "Attendees", attendees, ATTENDEE_ROWS)
    _name_grid(table, "Apologies", apologies, APOLOGY_ROWS)
    _fixed(table, [TABLE_WIDTH / COLUMNS] * COLUMNS)
    return table



def _discussion_table(doc, rows):
    widths = [TABLE_WIDTH - 1.75, 1.75]
    table = doc.add_table(rows=1, cols=2)
    _borders(table)
    for cell, label in zip(table.rows[0].cells, ("Meeting discussion", "Lead")):
        _shade(cell)
        _cell_text(cell, label, bold=True)
    _min_height(table.rows[0], 0.3)
    _row_setting(table.rows[0], "tblHeader")
    headers, previous = [], ""
    for row in rows:
        group = clean_text(row.get("group"))
        if group and group != previous:
            headers.append((table.add_row(), group))
        previous = group
        new_row = table.add_row()
        _row_setting(new_row, "cantSplit")
        cells = new_row.cells
        heading = cells[0].paragraphs[0]
        _spacing(heading, before=2, after=1)
        _write(heading, row["title"], bold=True)
        if group:
            heading.paragraph_format.left_indent = Inches(SUBTOPIC_INDENT)
        bullets = [b for b in row.get("bullets", []) if b]
        for bullet in bullets:
            paragraph = cells[0].add_paragraph()
            _spacing(paragraph, after=1)
            _bulleted(paragraph)
            _write(paragraph, bullet)
        if not bullets:
            _spacing(cells[0].add_paragraph(), after=2)
        _cell_text(cells[1], row.get("lead", ""))
        _spacing(cells[1].paragraphs[0], before=2)
    _fixed(table, widths)
    for header, title in headers:
        _row_setting(header, "cantSplit")
        cell = header.cells[0].merge(header.cells[1])
        _shade(cell, LIGHT_GRAY)
        paragraph = _cell_text(cell, title, bold=True)
        _spacing(paragraph, before=2, after=2)
        paragraph.paragraph_format.keep_with_next = True
    return table



SIGNATURE_SPACE = 2.2


def _recorded_by(doc, header):
    _gap(doc, 28)
    paragraph = doc.add_paragraph()
    _spacing(paragraph)
    _write(paragraph, "Minutes recorded by: ", bold=True)
    _write(paragraph, clean_text(header.get("recorded_by")))
    section = doc.sections[0]
    width = section.page_width - section.left_margin - section.right_margin
    paragraph.paragraph_format.tab_stops.add_tab_stop(width - Inches(SIGNATURE_SPACE))
    _write(paragraph, "\tSignature:", bold=True)



def _page_setup(doc, minutes, logo):
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.left_margin, section.right_margin = Inches(PAGE_LEFT), Inches(PAGE_RIGHT)
    section.top_margin, section.bottom_margin = Inches(1.2), Inches(1.1)
    section.header_distance, section.footer_distance = Inches(0.5), Inches(0.4)
    head = section.header.paragraphs[0]
    if logo and Path(logo).is_file():
        head.add_run().add_picture(str(logo), width=Inches(1.5))
    iso = minutes["header"].get("date_iso")
    foot = section.footer.paragraphs[0]
    _spacing(foot)
    _write(foot, footer_title(iso, minutes["header"].get("title")), size=SMALL_SIZE, name=HEAD_FONT)
    if short_date(iso):
        line = section.footer.add_paragraph()
        _spacing(line)
        _write(line, short_date(iso), size=SMALL_SIZE, name=HEAD_FONT)



def _title(doc, minutes):
    iso = minutes["header"].get("date_iso")
    for text in (minutes["header"].get("title") or TITLE, second_title(iso)):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.right_indent = Inches(TITLE_RIGHT_INDENT)
        _spacing(paragraph, after=2)
        _write(paragraph, text, size=TITLE_SIZE, name=HEAD_FONT, bold=True)
    _spacing(paragraph, after=10)



def _gap(doc, points=10):
    paragraph = doc.add_paragraph()
    _spacing(paragraph)
    paragraph.paragraph_format.line_spacing = Pt(points)
    return paragraph



def build_minutes_docx(minutes, target, logo=LOGO):
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = BODY_FONT, Pt(BODY_SIZE)
    _add_bullet_style(doc)
    _page_setup(doc, minutes, logo)
    _title(doc, minutes)
    _header_table(doc, minutes["header"])
    _gap(doc, 14)
    _attendee_table(doc, minutes.get("attendees") or [], minutes.get("apologies") or [])
    _gap(doc, 14)
    _discussion_table(doc, minutes.get("rows") or [])
    _recorded_by(doc, minutes["header"])
    _gap(doc, 6)
    doc.core_properties.title = f"{minutes['header'].get('title') or TITLE} - {second_title(minutes['header'].get('date_iso'))}"
    doc.core_properties.author = "Meeting Notes Helper"
    doc.save(target if hasattr(target, "write") else str(target))



def minutes_docx_bytes(minutes, logo=LOGO):
    buffer = io.BytesIO()
    build_minutes_docx(minutes, buffer, logo)
    return buffer.getvalue()
