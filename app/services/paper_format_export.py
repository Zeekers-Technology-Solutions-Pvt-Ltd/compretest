"""Institution-format renderers: the college's OWN question-paper layout.

Used by paper_export.build_pdf / build_docx whenever PaperDocument.fmt is
set (the template the admin uploaded had a printable layout -- college
header, info table, Part A/B/C tables with Marks + CO columns, "(OR)"
alternatives, a course-outcome assessment sheet).

    page 1     header lines + info table + "Answer all Questions" +
               one table per part (label | question | marks | CO)
    page 2..   (only if fmt.include_co_sheet) "Template for assessing course
               outcomes": Bloom's pattern, COs, assessment summary matrix and
               the question-setter instructions
    last page  answer key (only if requested)

Nothing here touches the database.
"""
from __future__ import annotations

import io
import re
from typing import Dict, List, Optional, Tuple

from app.services.paper_export import (
    LETTERS,
    PaperDocument,
    PaperQuestion,
    PaperSection,
    _add_field,
    _bottom_border,
    _esc,
    _fmt_marks,
    _mx,
)

GRID = 12  # info table is laid out on a 12-unit grid so rows can differ


# ── shared helpers ─────────────────────────────────────────────────────

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _values(doc: PaperDocument) -> Dict[str, str]:
    return {_norm(k): v for k, v in (doc.fmt.header_values or {}).items() if v}


def _duration_text(minutes: Optional[int]) -> str:
    if not minutes:
        return ""
    if minutes >= 60 and minutes % 60 == 0:
        h = minutes // 60
        return f"{h} hour{'s' if h != 1 else ''}"
    return f"{minutes} minutes"


def _paper_total(doc: PaperDocument) -> float:
    """Max marks the student can score: an either/or pair counts once."""
    total = 0.0
    for s in doc.sections:
        qs = s.questions
        if s.choice == "either_or":
            for i in range(0, len(qs), 2):
                total += max(q.marks for q in qs[i:i + 2])
        else:
            total += sum(q.marks for q in qs)
    return total


def _header_value(doc: PaperDocument, label: str) -> str:
    vals = _values(doc)
    n = _norm(label)
    if vals.get(n):
        return vals[n]
    if n in ("coursecode",) or ("course" in n and "code" in n):
        return doc.fmt.course_code or ""
    if n in ("coursename", "course") or ("course" in n and "name" in n):
        return doc.fmt.course_name or ""
    if "maxmark" in n or n in ("marks", "totalmarks"):
        total = _paper_total(doc)  # either/or pairs count once
        return _fmt_marks(total) if total else ""
    if "duration" in n or n == "time":
        return _duration_text(doc.duration_minutes)
    return ""


def _fill_placeholder(text: Optional[str], vals: Dict[str, str], keys: List[str]) -> str:
    """'Department of <<Department Name>>' + {'department': 'CSE'} -> 'Department of CSE'."""
    if not text:
        return ""
    for k in keys:
        if vals.get(k):
            return re.sub(r"<<[^>]*>>", vals[k], text, count=1)
    return text


def _department_line(doc: PaperDocument) -> str:
    return _fill_placeholder(doc.fmt.department, _values(doc), ["department", "dept", "departmentname"])


def _title_line(doc: PaperDocument) -> str:
    return _fill_placeholder(doc.fmt.test_title, _values(doc), ["testno", "test", "catno", "testnumber", "cat"])


def _spans(n: int) -> List[Tuple[int, int]]:
    """(label_span, value_span) for each of n label/value pairs on a 12 grid."""
    n = max(1, min(n, 6))
    pair = GRID // n
    label = max(1, round(pair * 0.4))
    out = [(label, pair - label)] * n
    extra = GRID - pair * n  # leftover columns go to the last value cell
    if extra:
        out[-1] = (out[-1][0], out[-1][1] + extra)
    return out


def _cell_text(q: PaperQuestion) -> str:
    """Question text plus options, as plain multi-line text for a table cell."""
    lines = [q.text]
    if q.options:
        lines += [f"({LETTERS[i]}) {o}" for i, o in enumerate(q.options)]
    elif q.qtype == "true_false":
        lines.append("(A) True    (B) False")
    elif q.qtype == "matching" and q.matching:
        left, right = q.matching["left"], q.matching["right"]
        for i in range(max(len(left), len(right))):
            l = f"{i + 1}. {left[i]}" if i < len(left) else ""
            r = f"({LETTERS[i]}) {right[i]}" if i < len(right) else ""
            lines.append(f"{l}    {r}".strip())
    return "\n".join(lines)


def _rows_for_part(section: PaperSection) -> List[Tuple[str, Optional[PaperQuestion]]]:
    """Ordered rows of a part: ('q', question) | ('or', None) | ('gap', None)."""
    qs = section.questions
    rows: List[Tuple[str, Optional[PaperQuestion]]] = []
    if section.choice == "either_or":
        for i in range(0, len(qs), 2):
            rows.append(("q", qs[i]))
            if i + 1 < len(qs):
                rows.append(("or", None))
                rows.append(("q", qs[i + 1]))
            if i + 2 < len(qs):
                rows.append(("gap", None))
    else:
        rows = [("q", q) for q in qs]
    return rows


def _columns(doc: PaperDocument) -> List[Tuple[PaperSection, str, List[PaperQuestion]]]:
    """Columns of the assessment-summary matrix: one per question, or one per
    either/or pair ("B1/B2")."""
    cols = []
    for s in doc.sections:
        qs = s.questions
        if s.choice == "either_or":
            for i in range(0, len(qs), 2):
                grp = qs[i:i + 2]
                cols.append((s, "/".join(q.label or str(q.number) for q in grp), grp))
        else:
            for q in qs:
                cols.append((s, q.label or str(q.number), [q]))
    return cols


def _co_list(doc: PaperDocument) -> List[str]:
    if doc.fmt.co_codes:
        return list(doc.fmt.co_codes)
    seen = sorted({q.co for s in doc.sections for q in s.questions if q.co})
    return seen


def _col_k_level(questions: List[PaperQuestion]) -> str:
    """K-level to print in the Assessment Summary's 'Blooms level' row for
    one column (one question, or one either/or pair sharing a column) --
    the levels tagged on the underlying question(s), or blank if none were
    ever set (an older paper, or generated with no k_levels chosen)."""
    levels = sorted({q.k_level for q in questions if q.k_level})
    return "/".join(levels)


def _matrix(doc: PaperDocument):
    """Returns (cols, cos, cells[co][col] -> marks or None, row totals, col totals)."""
    cols = _columns(doc)
    cos = _co_list(doc)
    cells: Dict[str, List[Optional[float]]] = {}
    for co in cos:
        row: List[Optional[float]] = []
        for _s, _label, grp in cols:
            marks = [q.marks for q in grp if q.co.upper() == co.upper()]
            row.append(max(marks) if marks else None)
        cells[co] = row
    row_totals = {co: sum(v for v in cells[co] if v) for co in cos}
    # A column is one question (or one either/or pair) -> its marks count once,
    # whichever CO each alternative is mapped to.
    col_totals = [max((q.marks for q in grp), default=0) for _s, _l, grp in cols]
    return cols, cos, cells, row_totals, col_totals


def _fmt_or_blank(v: Optional[float]) -> str:
    return _fmt_marks(v) if v else ""


def _sheet_groups(cols) -> List[Tuple[str, int]]:
    """[(section name, column count)] preserving order, for the matrix header."""
    groups: List[Tuple[str, int]] = []
    for s, _l, _g in cols:
        if groups and groups[-1][0] == s.name:
            groups[-1] = (s.name, groups[-1][1] + 1)
        else:
            groups.append((s.name, 1))
    return groups


# ── PDF (HTML for PyMuPDF Story) ───────────────────────────────────────

PAGE_W = 499.0  # usable width in pt: A4 (595) minus the 48pt margins in build_pdf
CELL_PAD = 9.0  # left+right padding (2 x 4pt) + border; Story widths exclude it


def _widths(n: int) -> List[Tuple[float, float]]:
    """(label pt, value pt) per pair for a row of n pairs, summing to the
    full page width so every info row lines up with the part tables."""
    if n == 1:
        pairs = [(0.20, 0.80)]
    elif n == 2:
        pairs = [(0.15, 0.35), (0.15, 0.35)]
    else:
        share = 1.0 / n
        pairs = [(share * 0.35, share * 0.65)] * n
    room = PAGE_W - CELL_PAD * 2 * len(pairs)  # what's left for text once padding is paid
    return [(room * a, room * b) for a, b in pairs]


def _info_table_html(doc: PaperDocument) -> str:
    # One fixed-width table per printed row (Story mishandles rows with a
    # different number of cells inside one table); they touch, so they read
    # as a single grid.
    out = []
    for row in doc.fmt.header_rows:
        cells = []
        for label, (lw, vw) in zip(row, _widths(len(row))):
            cells.append(
                f'<td class="lab" style="width:{lw:.0f}pt;background-color:#d9d9d9">{_esc(label)}</td>'
                f'<td style="width:{vw:.0f}pt">{_esc(_header_value(doc, label))}</td>'
            )
        out.append(f'<table class="g" style="width:{PAGE_W:.0f}pt;margin:0"><tr>{"".join(cells)}</tr></table>')
    return "".join(out) + '<p style="margin:0 0 4pt 0"></p>' if out else ""


def _part_table_html(doc: PaperDocument, s: PaperSection) -> str:
    f = doc.fmt
    w_lab, w_side = 30.0, 34.0
    n_side = int(f.show_marks_column) + int(f.show_co_column) + int(f.show_k_column)
    w_q = PAGE_W - CELL_PAD * (2 + n_side) - w_lab - w_side * n_side
    head = f'<tr><td class="b" colspan="2" style="width:{w_lab + w_q + CELL_PAD:.0f}pt">{_esc(s.name)}</td>'
    if f.show_marks_column:
        head += f'<td class="b" style="width:{w_side:.0f}pt">Marks</td>'
    if f.show_co_column:
        head += f'<td class="b" style="width:{w_side:.0f}pt">COs</td>'
    if f.show_k_column:
        head += f'<td class="b" style="width:{w_side:.0f}pt">K Level</td>'
    head += "</tr>"
    ncols = 2 + n_side
    body = []
    for kind, q in _rows_for_part(s):
        if kind == "or":
            body.append(f'<tr><td class="c" colspan="{ncols}">(OR)</td></tr>')
        elif kind == "gap":
            body.append(f'<tr><td colspan="{ncols}">&nbsp;</td></tr>')
        else:
            row = (f'<td style="width:{w_lab:.0f}pt">{_esc(q.label or str(q.number))}</td>'
                   f'<td style="width:{w_q:.0f}pt">{_mx(_cell_text(q))}</td>')
            if f.show_marks_column:
                row += f'<td class="c" style="width:{w_side:.0f}pt">{_fmt_marks(q.marks)}</td>'
            if f.show_co_column:
                row += f'<td class="c" style="width:{w_side:.0f}pt">{_esc(q.co)}</td>'
            if f.show_k_column:
                row += f'<td class="c" style="width:{w_side:.0f}pt">{_esc(q.k_level)}</td>'
            body.append(f"<tr>{row}</tr>")
    return f'<table class="g" style="width:{PAGE_W:.0f}pt">{head}{"".join(body)}</table>'


def _paper_html(doc: PaperDocument) -> str:
    f = doc.fmt
    h: List[str] = []
    if f.institution:
        h.append(f'<p class="inst">{_esc(f.institution)}</p>')
    dept = _department_line(doc)
    if dept:
        h.append(f'<p class="ttl">{_esc(dept)}</p>')
    title = _title_line(doc)
    if title:
        h.append(f'<p class="ttl">{_esc(title)}</p>')
    h.append(_info_table_html(doc))
    if f.answer_instruction:
        h.append(f'<p class="ans">{_esc(f.answer_instruction)}</p>')
    for s in doc.sections:
        h.append(_part_table_html(doc, s))
    return "<html><body>" + "".join(h) + "</body></html>"


def _sheet_html(doc: PaperDocument) -> str:
    f = doc.fmt
    cols, cos, cells, row_totals, col_totals = _matrix(doc)
    h: List[str] = ['<p class="ttl">TEMPLATE FOR ASSESSING COURSE OUTCOMES</p>',
                    '<p class="ttl" style="font-weight:normal">(To be filled by Question Setter)</p>']
    dept = _department_line(doc)
    if dept:
        h.append(f'<p class="ttl">{_esc(dept)}</p>')
    title = _title_line(doc)
    if title:
        h.append(f'<p class="ttl">{_esc(title)}</p>')
    h.append(_info_table_html(doc))

    blooms = f.bloom_levels or ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
    h.append('<p class="ans">Assessment Pattern</p>')
    h.append(
        '<table class="g"><tr>'
        + "".join(f'<td class="b">{_esc(b)}</td>' for b in blooms)
        + '<td class="b">Total</td></tr><tr>'
        + "".join("<td>&nbsp;</td>" for _ in range(len(blooms) + 1))
        + "</tr></table>"
    )

    h.append('<p class="ans">Course Outcomes (COs) for Assessment in this test</p>')
    rows = "".join(
        f'<tr><td class="c">{_esc(co)}</td><td>{_esc(f.co_descriptions.get(co, ""))}</td></tr>' for co in cos
    ) or '<tr><td class="c">&nbsp;</td><td>&nbsp;</td></tr>'
    h.append(f'<table class="g"><tr><td class="b">COs</td><td class="b">Course Outcome</td></tr>{rows}</table>')

    h.append('<p class="ans">Assessment Summary</p>')
    if cols:
        groups = _sheet_groups(cols)
        top = '<tr><td>&nbsp;</td>' + "".join(
            f'<td class="b" colspan="{n}">{_esc(name.upper())}</td>' for name, n in groups
        ) + '<td class="b">Total</td></tr>'
        bloom = ('<tr><td class="b">Blooms level</td>'
                 + "".join(f'<td class="c">{_esc(_col_k_level(g))}</td>' for _s, _l, g in cols)
                 + "<td>&nbsp;</td></tr>")
        labels = '<tr><td class="b">COs</td>' + "".join(f'<td class="b">{_esc(l)}</td>' for _s, l, _g in cols) + "<td>&nbsp;</td></tr>"
        body = "".join(
            f'<tr><td class="c">{_esc(co)}</td>'
            + "".join(f'<td class="c">{_fmt_or_blank(v)}</td>' for v in cells[co])
            + f'<td class="c">{_fmt_or_blank(row_totals[co])}</td></tr>'
            for co in cos
        )
        total = (
            '<tr><td class="b">Total</td>'
            + "".join(f'<td class="c">{_fmt_or_blank(v)}</td>' for v in col_totals)
            + f'<td class="c">{_fmt_or_blank(sum(col_totals))}</td></tr>'
        )
        h.append(f'<table class="g">{top}{bloom}{labels}{body}{total}</table>')

    if f.footer_instructions:
        h.append('<p class="ans">Instructions:</p>')
        for i, line in enumerate(f.footer_instructions, 1):
            h.append(f'<p style="margin:1pt 0 1pt 10pt">{i}. {_esc(line)}</p>')
    return "<html><body>" + "".join(h) + "</body></html>"


def _key_html(doc: PaperDocument) -> str:
    k = ['<p class="ttl">ANSWER KEY</p>']
    for s in doc.sections:
        k.append(f'<p class="ans">{_esc(s.name)}</p>')
        for q in s.questions:
            ans = _mx(q.answer_text) if q.answer_text else "<i>see model answer</i>"
            k.append(f'<p style="margin:0 0 3pt 0"><b>{_esc(q.label or str(q.number))}.</b> {ans}</p>')
            if q.explanation:
                k.append(f'<p style="margin:0 0 5pt 20pt;font-size:9pt;color:#444">{_mx(q.explanation)}</p>')
    return "<html><body>" + "".join(k) + "</body></html>"


def pdf_pages(doc: PaperDocument) -> List[str]:
    """HTML documents, each laid out on fresh pages (see paper_export.build_pdf)."""
    pages = [_paper_html(doc)]
    if doc.fmt.include_co_sheet:
        pages.append(_sheet_html(doc))
    if doc.include_answer_key:
        pages.append(_key_html(doc))
    return pages


# ── Word ───────────────────────────────────────────────────────────────

def build_docx_formatted(doc: PaperDocument) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    f = doc.fmt
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(1.8)
    width_cm = 17.0

    normal = d.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(0)

    center, right = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT

    def line(text: str, *, bold=True, size=11, align=center, before=0, after=3):
        p = d.add_paragraph()
        r = p.add_run(text)
        r.bold, r.font.size = bold, Pt(size)
        p.alignment = align
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(before), Pt(after)
        return p

    def shade(cell, fill: str):
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        tcPr.append(shd)

    def put(cell, text: str, *, bold=False, align=None, size=9.5, italic=False):
        p = cell.paragraphs[0]
        for r in list(p.runs):
            r._r.getparent().remove(r._r)
        parts = (text or "").split("\n")
        for i, part in enumerate(parts):
            run = p.add_run(part)
            run.bold, run.italic, run.font.size = bold, italic, Pt(size)
            if i < len(parts) - 1:
                run.add_break()
        if align is not None:
            p.alignment = align
        p.paragraph_format.space_after = Pt(0)

    def new_table(rows: int, cols: int, widths: List[float]):
        t = d.add_table(rows=rows, cols=cols)
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        # Fixed layout + explicit grid: Word/LibreOffice otherwise ignore the
        # per-cell widths and split the columns equally.
        tblPr = t._tbl.tblPr
        layout = OxmlElement("w:tblLayout")
        layout.set(qn("w:type"), "fixed")
        tblPr.append(layout)
        for i, col in enumerate(t.columns):
            col.width = Cm(widths[i])
        for row in t.rows:
            for i, c in enumerate(row.cells):
                c.width = Cm(widths[i])
        return t

    def gap(pts=6):
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(pts)
        return p

    def info_table():
        rows = f.header_rows
        if not rows:
            return
        unit = width_cm / GRID
        t = new_table(len(rows), GRID, [unit] * GRID)
        for ri, row in enumerate(rows):
            c0 = 0
            for label, (ls, vs) in zip(row, _spans(len(row))):
                a = t.rows[ri].cells[c0]
                if ls > 1:
                    a = a.merge(t.rows[ri].cells[c0 + ls - 1])
                put(a, label)
                shade(a, "D9D9D9")
                b = t.rows[ri].cells[c0 + ls]
                if vs > 1:
                    b = b.merge(t.rows[ri].cells[c0 + ls + vs - 1])
                put(b, _header_value(doc, label))
                c0 += ls + vs
        gap(4)

    def title_block(sheet: bool = False):
        if sheet:
            line("TEMPLATE FOR ASSESSING COURSE OUTCOMES", size=12)
            line("(To be filled by Question Setter)", bold=False, size=10)
        elif f.institution:
            line(f.institution, size=12.5)
        dept = _department_line(doc)
        if dept:
            line(dept)
        title = _title_line(doc)
        if title:
            line(title, after=8)

    # ── page 1: the question paper ─────────────────────────────────────
    title_block()
    info_table()
    if f.answer_instruction:
        line(f.answer_instruction, size=10, align=WD_ALIGN_PARAGRAPH.LEFT, before=2, after=3)

    for s in doc.sections:
        n_side = int(f.show_marks_column) + int(f.show_co_column) + int(f.show_k_column)
        widths = [1.3]
        widths.append(width_cm - 1.3 - 1.8 * n_side)
        if f.show_marks_column:
            widths.append(1.8)
        if f.show_co_column:
            widths.append(1.8)
        if f.show_k_column:
            widths.append(1.8)
        ncols = len(widths)
        rows = _rows_for_part(s)
        t = new_table(1 + len(rows), ncols, widths)

        head = t.rows[0].cells
        h0 = head[0].merge(head[1])
        put(h0, s.name, bold=True, align=center)
        ci = 2
        if f.show_marks_column:
            put(head[ci], "Marks", bold=True, align=center)
            ci += 1
        if f.show_co_column:
            put(head[ci], "COs", bold=True, align=center)
            ci += 1
        if f.show_k_column:
            put(head[ci], "K Level", bold=True, align=center)

        for ri, (kind, q) in enumerate(rows, start=1):
            cells = t.rows[ri].cells
            if kind in ("or", "gap"):
                m = cells[0].merge(cells[ncols - 1])
                put(m, "(OR)" if kind == "or" else "", align=center)
                continue
            put(cells[0], q.label or str(q.number))
            put(cells[1], _cell_text(q))
            ci = 2
            if f.show_marks_column:
                put(cells[ci], _fmt_marks(q.marks), align=center)
                ci += 1
            if f.show_co_column:
                put(cells[ci], q.co, align=center)
                ci += 1
            if f.show_k_column:
                put(cells[ci], q.k_level, align=center)
        gap(8)

    # ── course-outcome sheet ───────────────────────────────────────────
    if f.include_co_sheet:
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        cols, cos, cells_m, row_totals, col_totals = _matrix(doc)
        title_block(sheet=True)
        info_table()

        blooms = f.bloom_levels or ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
        line("Assessment Pattern", size=10, align=WD_ALIGN_PARAGRAPH.LEFT, before=4, after=2)
        n = len(blooms) + 1
        t = new_table(2, n, [width_cm / n] * n)
        for i, b in enumerate(blooms):
            put(t.rows[0].cells[i], b, bold=True, align=center)
        put(t.rows[0].cells[n - 1], "Total", bold=True, align=center)
        # Row 1 is left for the question setter to fill by hand -- nothing
        # to auto-fill here, this is a category-count worksheet rather than
        # a per-question record (compare to the 'Blooms level' row of the
        # Assessment Summary matrix below, which IS per-question).
        gap(4)

        line("Course Outcomes (COs) for Assessment in this test", size=10, align=WD_ALIGN_PARAGRAPH.LEFT, after=2)
        t = new_table(1 + max(len(cos), 1), 2, [2.5, width_cm - 2.5])
        put(t.rows[0].cells[0], "COs", bold=True, align=center)
        put(t.rows[0].cells[1], "Course Outcome", bold=True, align=center)
        for i, co in enumerate(cos, start=1):
            put(t.rows[i].cells[0], co, align=center)
            put(t.rows[i].cells[1], f.co_descriptions.get(co, ""))
        gap(4)

        if cols:
            line("Assessment Summary", size=10, align=WD_ALIGN_PARAGRAPH.LEFT, after=2)
            ncols = 1 + len(cols) + 1
            first = 2.2
            rest = (width_cm - first) / (ncols - 1)
            t = new_table(3 + len(cos) + 1, ncols, [first] + [rest] * (ncols - 1))
            # row 0: part names spanning their columns
            ci = 1
            for name, cnt in _sheet_groups(cols):
                a = t.rows[0].cells[ci]
                if cnt > 1:
                    a = a.merge(t.rows[0].cells[ci + cnt - 1])
                put(a, name.upper(), bold=True, align=center, size=8.5)
                ci += cnt
            put(t.rows[0].cells[ncols - 1], "Total", bold=True, align=center, size=8.5)
            put(t.rows[1].cells[0], "Blooms level", bold=True, size=8.5)
            for i, (_s, _label, grp) in enumerate(cols, start=1):
                put(t.rows[1].cells[i], _col_k_level(grp), align=center, size=8.5)
            put(t.rows[2].cells[0], "COs", bold=True, size=8.5)
            for i, (_s, label, _g) in enumerate(cols, start=1):
                put(t.rows[2].cells[i], label, bold=True, align=center, size=8.5)
            for ri, co in enumerate(cos, start=3):
                put(t.rows[ri].cells[0], co, align=center, size=8.5)
                for i, v in enumerate(cells_m[co], start=1):
                    put(t.rows[ri].cells[i], _fmt_or_blank(v), align=center, size=8.5)
                put(t.rows[ri].cells[ncols - 1], _fmt_or_blank(row_totals[co]), align=center, size=8.5)
            last = 3 + len(cos)
            put(t.rows[last].cells[0], "Total", bold=True, size=8.5)
            for i, v in enumerate(col_totals, start=1):
                put(t.rows[last].cells[i], _fmt_or_blank(v), align=center, size=8.5)
            put(t.rows[last].cells[ncols - 1], _fmt_or_blank(sum(col_totals)), align=center, size=8.5)
            gap(6)

        if f.footer_instructions:
            line("Instructions:", size=10, align=WD_ALIGN_PARAGRAPH.LEFT, before=4, after=2)
            for i, text in enumerate(f.footer_instructions, 1):
                p = d.add_paragraph(f"{i}. {text}")
                p.paragraph_format.left_indent = Cm(0.6)
                p.paragraph_format.first_line_indent = Cm(-0.5)
                p.paragraph_format.space_after = Pt(1)

    # ── answer key ─────────────────────────────────────────────────────
    if doc.include_answer_key:
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        line("ANSWER KEY", size=13, after=6)
        for s in doc.sections:
            h = line(s.name, size=11, align=WD_ALIGN_PARAGRAPH.LEFT, before=6, after=2)
            _bottom_border(h, 6)
            for q in s.questions:
                p = d.add_paragraph()
                p.paragraph_format.left_indent = Cm(1.1)
                p.paragraph_format.first_line_indent = Cm(-1.1)
                p.paragraph_format.space_before = Pt(2)
                p.add_run(f"{q.label or q.number}.\t").bold = True
                p.add_run(q.answer_text or "see model answer")
                p.paragraph_format.tab_stops.add_tab_stop(Cm(1.1))
                if q.explanation:
                    e = d.add_paragraph()
                    r = e.add_run(q.explanation)
                    r.italic, r.font.size = True, Pt(9)
                    e.paragraph_format.left_indent = Cm(1.1)

    # Footer: "Page X of Y"
    footer = d.sections[0].footer.paragraphs[0]
    footer.alignment = right
    r = footer.add_run("Page ")
    r.font.size = Pt(8)
    _add_field(footer, "PAGE")
    r2 = footer.add_run(" of ")
    r2.font.size = Pt(8)
    _add_field(footer, "NUMPAGES")

    d.core_properties.title = doc.title
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
