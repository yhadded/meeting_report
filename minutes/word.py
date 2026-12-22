"""Drawing the minutes as a Word file."""
import io
from pathlib import Path

from config import LOGO
from meeting.dates import long_date, short_date
from minutes.template import clean_text, footer_title, numbered, ORGANISATION, second_title, TITLE


COLUMNS = 3          # names per row in the Attendees and Apologies grids

ATTENDEE_ROWS = 9    # rows the template has; more are added when the list is longer

APOLOGY_ROWS = 2

GRAY = "D9D9D9"

BODY_FONT, HEAD_FONT = "Times New Roman", "Cambria"

BODY_SIZE, SMALL_SIZE, TITLE_SIZE = 11.5, 10.5, 13

BULLET_NUM = 90

PAGE_LEFT, PAGE_RIGHT, TABLE_WIDTH = 1.25, 0.35, 6.9     # inches: the template's tables run a little past the text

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
