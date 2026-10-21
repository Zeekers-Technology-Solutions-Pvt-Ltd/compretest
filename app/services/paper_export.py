"""Word (.docx) and PDF builders for a printable exam question paper.

Used by GET /admin/ai/batches/{id}/export (app/routers/paper_templates.py):
the router turns a batch's Question rows into the plain dataclasses below
(PaperDocument / PaperSection / PaperQuestion) and this module renders
them -- nothing here touches the database, which keeps it easy to test.

Both formats share one layout:

    header    -- title, exam name, time allowed / maximum marks
    general instructions
    Section A / B / C ... -- section heading (+ marks / negative marking
                              note) followed by its numbered questions
    answer key (optional, on a new page) -- correct answers + explanations

PDF is built with PyMuPDF's Story (HTML -> paginated PDF). Its built-in
fallback fonts cover Latin, Greek, math symbols and the major Indian
scripts (Tamil, Devanagari, Bengali...), which matters for TNPSC / Hindi
medium papers. Word output uses python-docx; Word itself picks fonts for
non-Latin scripts.

Known limitation: question/option IMAGES are not embedded (text only).
"""
from __future__ import annotations

import html as html_lib
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from app.services.math_markup import math_to_html

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_SUP = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUB = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")


# ── Data model ─────────────────────────────────────────────────────────

@dataclass
class PaperQuestion:
    number: int
    text: str
    qtype: str = "multiple_choice"
    options: List[str] = field(default_factory=list)
    marks: float = 1
    negative_marks: float = 0
    # Institution format: printed label (A1, B3...), course outcome (CO2)
    # and Bloom's/Knowledge level (K2)
    label: str = ""
    co: str = ""
    k_level: str = ""
    # Pre-rendered for the answer key
    answer_text: str = ""
    explanation: Optional[str] = None
    # matching: {"left": [...], "right": [...]}
    matching: Optional[Dict[str, List[str]]] = None


@dataclass
class PaperSection:
    name: str
    instructions: Optional[str] = None
    questions: List[PaperQuestion] = field(default_factory=list)
    choice: str = "all"          # "all" | "either_or" (consecutive pairs)


@dataclass
class FormatSpec:
    """An organization's own paper layout (see PaperFormat in
    app/schemas/paper_template.py) plus the values typed in for THIS paper.
    Rendered by app/services/paper_format_export.py."""
    institution: Optional[str] = None
    department: Optional[str] = None
    test_title: Optional[str] = None
    header_rows: List[List[str]] = field(default_factory=list)
    header_values: Dict[str, str] = field(default_factory=dict)
    answer_instruction: Optional[str] = None
    show_marks_column: bool = True
    show_co_column: bool = False
    show_k_column: bool = False
    include_co_sheet: bool = False
    bloom_levels: List[str] = field(default_factory=list)
    footer_instructions: List[str] = field(default_factory=list)
    co_codes: List[str] = field(default_factory=list)
    co_descriptions: Dict[str, str] = field(default_factory=dict)
    k_levels: List[str] = field(default_factory=list)
    # Course Management course (app/models/course.py) this paper is for --
    # only set when the paper was generated with a course_id, used to
    # auto-fill "Course Name"/"Course Code" info-table cells the admin
    # didn't type a value for (see _header_value in paper_format_export.py).
    course_name: Optional[str] = None
    course_code: Optional[str] = None


@dataclass
class PaperDocument:
    title: str
    subtitle: Optional[str] = None            # e.g. exam full name
    organization: Optional[str] = None
    duration_minutes: Optional[int] = None
    total_marks: Optional[float] = None
    instructions: List[str] = field(default_factory=list)
    sections: List[PaperSection] = field(default_factory=list)
    include_answer_key: bool = False
    fmt: Optional[FormatSpec] = None          # set => institution layout

    @property
    def question_count(self) -> int:
        return sum(len(s.questions) for s in self.sections)

    def computed_total_marks(self) -> float:
        # In an either/or section only one question of each pair is answered.
        total = 0.0
        for s in self.sections:
            for i, q in enumerate(s.questions):
                if s.choice == "either_or" and i % 2 == 1:
                    continue
                total += q.marks
        return total


# ── Text helpers ───────────────────────────────────────────────────────

class _Stripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self._list_stack: List[Dict[str, Any]] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("br",):
            self.out.append("\n")
        elif tag in ("p", "div", "tr"):
            self.out.append("\n")
        elif tag in ("ul", "ol"):
            self._list_stack.append({"ordered": tag == "ol", "n": 0})
            self.out.append("\n")
        elif tag == "li":
            if self._list_stack:
                top = self._list_stack[-1]
                top["n"] += 1
                bullet = f"{top['n']}. " if top["ordered"] else "• "
            else:
                bullet = "• "
            self.out.append("\n" + bullet)
        elif tag == "sup":
            self.out.append("\x01")
        elif tag == "sub":
            self.out.append("\x02")
        elif tag in ("td", "th"):
            self.out.append("\t")

    def handle_endtag(self, tag):
        if tag in ("p", "div"):
            self.out.append("\n")
        elif tag in ("ul", "ol"):
            if self._list_stack:
                self._list_stack.pop()
            self.out.append("\n")
        elif tag == "sup":
            self.out.append("\x03")
        elif tag == "sub":
            self.out.append("\x04")

    def handle_data(self, data):
        self.out.append(data)


def _convert_scripts(text: str) -> str:
    """<sup>2</sup> -> ², <sub>2</sub> -> ₂ (markers set by _Stripper)."""
    def sup(m):
        inner = m.group(1)
        conv = inner.translate(_SUP)
        return conv if all(c in "0123456789+-=()n" for c in inner) else "^(" + inner + ")"

    def sub(m):
        inner = m.group(1)
        conv = inner.translate(_SUB)
        return conv if all(c in "0123456789+-=()" for c in inner) else "_(" + inner + ")"

    text = re.sub("\x01(.*?)\x03", sup, text, flags=re.S)
    text = re.sub("\x02(.*?)\x04", sub, text, flags=re.S)
    return re.sub("[\x01-\x04]", "", text)


# Only real markup counts as HTML. A physics question can hold "v<c" and "x->a"
# in the same string; treating that as a tag would swallow the text between.
_HTML_TAG_RE = re.compile(
    r"</?(?:p|br|div|span|sup|sub|b|i|u|em|strong|ul|ol|li|table|thead|tbody|tr|td|th|img|h[1-6]|pre|code|a)\b[^<>]*>",
    re.I,
)


def plain_text(value: Optional[str]) -> str:
    """Rich-text/HTML question content -> clean plain text."""
    if not value:
        return ""
    if _HTML_TAG_RE.search(value):
        parser = _Stripper()
        try:
            parser.feed(value)
            parser.close()
            value = "".join(parser.out)
        except Exception:
            value = re.sub(r"<[^>]+>", " ", value)
        value = _convert_scripts(value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _fmt_marks(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:g}"


def _esc(text: str) -> str:
    """Escape for HTML and keep line breaks."""
    return html_lib.escape(text).replace("\n", "<br/>")


def _mx(text: str) -> str:
    """Like _esc, but for question / option / explanation text: also typesets the
    plain-text science notation (x^2, v_0, sqrt(..), H_2O, Greek words, ->) into
    <sup>/<sub> and real symbols. See app/services/math_markup.py."""
    return math_to_html(text)


# ── ORM -> dataclass conversion (duck-typed; no DB access) ─────────────

def build_paper_question(q: Any, number: int) -> PaperQuestion:
    qtype = getattr(q, "question_type", "multiple_choice") or "multiple_choice"
    options = [plain_text(o) for o in (getattr(q, "options", None) or [])]
    answer = ""

    if qtype == "multiple_choice":
        idx = getattr(q, "correct_option", None)
        if idx is not None and 0 <= idx < len(options):
            answer = f"({LETTERS[idx]}) {options[idx]}"
    elif qtype == "multiple_select":
        idxs = sorted(i for i in (getattr(q, "correct_options", None) or []) if 0 <= i < len(options))
        answer = ", ".join(f"({LETTERS[i]}) {options[i]}" for i in idxs)
    elif qtype == "true_false":
        idx = getattr(q, "correct_option", None)
        answer = "True" if idx == 0 else "False" if idx == 1 else ""
    elif qtype == "short_answer":
        answer = " / ".join(plain_text(a) for a in (getattr(q, "expected_answers", None) or []))
    elif qtype == "matching":
        md = getattr(q, "matching_data", None) or {}
        left, right = md.get("left", []), md.get("right", [])
        mapping = md.get("correct_mapping", {}) or {}
        parts = []
        for k, v in sorted(mapping.items(), key=lambda kv: int(kv[0])):
            i, j = int(k), int(v)
            if i < len(left) and j < len(right):
                parts.append(f"{i + 1} → {LETTERS[j]}")
        answer = ", ".join(parts)

    matching = None
    if qtype == "matching":
        md = getattr(q, "matching_data", None) or {}
        matching = {
            "left": [plain_text(x) for x in md.get("left", [])],
            "right": [plain_text(x) for x in md.get("right", [])],
        }

    return PaperQuestion(
        number=number,
        text=plain_text(getattr(q, "text", "")),
        qtype=qtype,
        options=options if qtype in ("multiple_choice", "multiple_select") else [],
        marks=float(getattr(q, "points", 1) or 1),
        negative_marks=float(getattr(q, "negative_marks", 0) or 0),
        co=(getattr(q, "co_code", None) or "").strip(),
        k_level=(getattr(q, "k_level", None) or "").strip(),
        answer_text=answer,
        explanation=plain_text(getattr(q, "explanation", None)) or None,
        matching=matching,
    )


def _section_note(section: PaperSection) -> str:
    qs = section.questions
    if not qs:
        return ""
    marks = {q.marks for q in qs}
    neg = {q.negative_marks for q in qs}
    bits = [f"{len(qs)} question{'s' if len(qs) != 1 else ''}"]
    if section.choice == "either_or" and len(qs) > 1:
        pairs = (len(qs) + 1) // 2
        bits = [f"{len(qs)} questions in {pairs} either/or pair{'s' if pairs != 1 else ''} — answer one from each pair"]
    if len(marks) == 1:
        m = next(iter(marks))
        bits.append(f"{_fmt_marks(m)} mark{'s' if m != 1 else ''} each")
    if len(neg) == 1 and next(iter(neg)) > 0:
        bits.append(f"negative marking: −{_fmt_marks(next(iter(neg)))} for each wrong answer")
    return " · ".join(bits)


def _type_hint(q: PaperQuestion) -> str:
    return {
        "multiple_select": "(One or more options may be correct)",
        "true_false": "(State whether True or False)",
        "short_answer": "(Type in the answer)",
        "essay": "",
    }.get(q.qtype, "")


def _meta_line(doc: PaperDocument) -> List[str]:
    total = doc.total_marks if doc.total_marks is not None else doc.computed_total_marks()
    left = f"Time allowed: {doc.duration_minutes} minutes" if doc.duration_minutes else ""
    right = f"Maximum marks: {_fmt_marks(total)}" if total else ""
    return [left, right]


# ── PDF ────────────────────────────────────────────────────────────────

_PDF_CSS = """
body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.35; color: #111; }
h1 { font-size: 17pt; text-align: center; margin: 0 0 2pt 0; }
h2 { font-size: 13pt; margin: 14pt 0 3pt 0; padding-bottom: 2pt; border-bottom: 1pt solid #444; }
h3 { font-size: 12pt; text-align: center; margin: 0 0 8pt 0; }
.org { text-align: center; font-size: 10pt; color: #444; margin-bottom: 2pt; }
.sub { text-align: center; font-size: 11pt; color: #333; margin-bottom: 6pt; }
.meta { width: 100%; margin: 6pt 0 8pt 0; font-weight: bold; }
.meta td { padding: 3pt 0; }
.rule { border-top: 1.5pt solid #111; margin: 4pt 0 8pt 0; }
.instr-title { font-weight: bold; margin: 8pt 0 2pt 0; }
.instr { margin: 1pt 0 1pt 12pt; }
.snote { font-size: 9.5pt; color: #444; margin: 0 0 6pt 0; font-style: italic; }
.q { margin: 0 0 9pt 0; }
.qt { margin: 0; }
.hint { font-size: 9pt; color: #555; font-style: italic; margin: 1pt 0 0 22pt; }
.opt { margin: 1.5pt 0 0 22pt; }
.marks { font-size: 9pt; color: #555; }
.line { margin: 2pt 0 0 22pt; color: #555; }
.mt { margin: 3pt 0 0 22pt; border-collapse: collapse; }
.mt td { padding: 1.5pt 14pt 1.5pt 0; vertical-align: top; }
.ak { margin: 0 0 4pt 0; }
.or { text-align: center; font-weight: bold; margin: 0 0 6pt 0; }
.ex { margin: 0 0 6pt 22pt; font-size: 9.5pt; color: #444; }
sup, sub { font-size: 70%; }
"""

# Extra styles for the institution layout (app/services/paper_format_export.py)
FORMAT_CSS = """
body { margin: 0; }
.inst { text-align: center; font-weight: bold; font-size: 12.5pt; margin: 0 0 3pt 0; }
.ttl { text-align: center; font-weight: bold; font-size: 11pt; margin: 0 0 3pt 0; }
table.g { width: 100%; border-collapse: collapse; margin: 0 0 8pt 0; }
table.g td { border: 0.75pt solid #222; padding: 3pt 4pt; font-size: 10pt; vertical-align: top; }
td.lab { background-color: #d9d9d9; }
td.c { text-align: center; }
td.b { font-weight: bold; text-align: center; }
.ans { font-weight: bold; margin: 8pt 0 3pt 0; }
"""


def _question_html(q: PaperQuestion) -> str:
    num = f"{q.label}." if q.label else f"{q.number}."
    parts = [
        f'<div class="q"><p class="qt"><b>{html_lib.escape(num)}</b> {_mx(q.text)} '
        f'<span class="marks">[{_fmt_marks(q.marks)}]</span></p>'
    ]
    hint = _type_hint(q)
    if hint:
        parts.append(f'<p class="hint">{html_lib.escape(hint)}</p>')
    if q.options:
        for i, opt in enumerate(q.options):
            parts.append(f'<p class="opt">({LETTERS[i]}) {_mx(opt)}</p>')
    elif q.qtype == "true_false":
        parts.append('<p class="opt">(A) True &nbsp;&nbsp;&nbsp; (B) False</p>')
    elif q.qtype == "short_answer":
        parts.append('<p class="line">Answer: ______________________</p>')
    elif q.qtype == "essay":
        for _ in range(4):
            parts.append('<p class="line">______________________________________________</p>')
    elif q.qtype == "matching" and q.matching:
        left, right = q.matching["left"], q.matching["right"]
        rows = []
        for i in range(max(len(left), len(right))):
            l = f"{i + 1}. {_mx(left[i])}" if i < len(left) else ""
            r = f"({LETTERS[i]}) {_mx(right[i])}" if i < len(right) else ""
            rows.append(f"<tr><td>{l}</td><td>{r}</td></tr>")
        parts.append(f'<table class="mt">{"".join(rows)}</table>')
    parts.append("</div>")
    return "".join(parts)


def _pdf_html(doc: PaperDocument) -> List[str]:
    """Returns the HTML documents to render, each starting on a fresh page:
    [question paper] and, if requested, [answer key]. (A CSS
    page-break-before on the key heading makes PyMuPDF's Story loop
    forever, so the key is laid out as its own Story instead.)"""
    h: List[str] = []
    if doc.fmt:
        from app.services.paper_format_export import pdf_pages
        return pdf_pages(doc)
    if doc.organization:
        h.append(f'<p class="org">{_esc(doc.organization)}</p>')
    h.append(f"<h1>{_esc(doc.title)}</h1>")
    if doc.subtitle:
        h.append(f'<p class="sub">{_esc(doc.subtitle)}</p>')
    left, right = _meta_line(doc)
    if left or right:
        h.append(
            '<div class="rule"></div>'
            f'<table class="meta"><tr><td>{html_lib.escape(left)}</td>'
            f'<td style="text-align:right">{html_lib.escape(right)}</td></tr></table>'
            '<div class="rule"></div>'
        )
    if doc.instructions:
        h.append('<p class="instr-title">General Instructions</p>')
        for i, line in enumerate(doc.instructions, 1):
            h.append(f'<p class="instr">{i}. {_esc(line)}</p>')

    for section in doc.sections:
        h.append(f"<h2>{_esc(section.name)}</h2>")
        note = _section_note(section)
        if note:
            h.append(f'<p class="snote">{html_lib.escape(note)}</p>')
        if section.instructions:
            h.append(f'<p class="snote">{_esc(section.instructions)}</p>')
        for qi, q in enumerate(section.questions):
            if section.choice == "either_or" and qi % 2 == 1:
                h.append('<p class="or">(OR)</p>')
            h.append(_question_html(q))

    pages = ["<html><body>" + "".join(h) + "</body></html>"]

    if doc.include_answer_key:
        k: List[str] = ["<h3>ANSWER KEY</h3>"]
        for section in doc.sections:
            k.append(f"<h2>{_esc(section.name)}</h2>")
            for q in section.questions:
                ans = _mx(q.answer_text) if q.answer_text else "<i>see model answer</i>"
                k.append(f'<p class="ak"><b>{html_lib.escape(q.label or str(q.number))}.</b> {ans}</p>')
                if q.explanation:
                    k.append(f'<p class="ex">{_mx(q.explanation)}</p>')
        pages.append("<html><body>" + "".join(k) + "</body></html>")
    return pages


def build_pdf(doc: PaperDocument) -> bytes:
    try:
        import pymupdf  # current import name
    except ImportError:  # older PyMuPDF releases
        import fitz as pymupdf  # type: ignore

    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (48, 48, -48, -54)  # left, top, right, bottom margins

    for html in _pdf_html(doc):
        story = pymupdf.Story(html=html, user_css=_PDF_CSS + (FORMAT_CSS if doc.fmt else ""))
        more = True
        guard = 0
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            guard += 1
            if guard > 500:  # never spin forever on a layout problem
                raise RuntimeError("PDF layout did not finish (500+ pages)")
    writer.close()

    # Footer with page numbers (Story has no page-number support of its own).
    pdf = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    total = pdf.page_count
    label = doc.title[:70]
    for i, page in enumerate(pdf, start=1):
        r = page.rect
        page.insert_text((48, r.height - 30), label, fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))
        text = f"Page {i} of {total}"
        width = pymupdf.get_text_length(text, fontname="helv", fontsize=8)
        page.insert_text((r.width - 48 - width, r.height - 30), text, fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))

    pdf.set_metadata({"title": doc.title, "subject": doc.subtitle or ""})
    out = pdf.tobytes(garbage=3, deflate=True)
    pdf.close()
    return out


# ── Word ───────────────────────────────────────────────────────────────

def _add_field(paragraph, instr: str, size_pt: float = 8):
    """Inserts a Word field (PAGE / NUMPAGES). Each piece of the field goes
    in its own run so the font size applies to the displayed number too."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    def run_with(el):
        run = paragraph.add_run()
        run.font.size = Pt(size_pt)
        run._r.append(el)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)

    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    run_with(it)

    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run_with(sep)

    txt = OxmlElement("w:t")
    txt.text = "1"
    run_with(txt)

    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)


def _bottom_border(paragraph, size: int = 8):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "444444")
    borders.append(bottom)
    pPr.append(borders)


def build_docx(doc: PaperDocument) -> bytes:
    if doc.fmt:
        from app.services.paper_format_export import build_docx_formatted
        return build_docx_formatted(doc)
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.shared import Cm, Pt, RGBColor

    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(2.0)

    normal = d.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(0)

    grey = RGBColor(0x55, 0x55, 0x55)

    def para(text="", *, bold=False, italic=False, size=None, align=None, color=None,
             left=None, hanging=None, before=0, after=0, keep_next=False):
        p = d.add_paragraph()
        if text:
            r = p.add_run(text)
            r.bold, r.italic = bold, italic
            if size:
                r.font.size = Pt(size)
            if color:
                r.font.color.rgb = color
        if align is not None:
            p.alignment = align
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(before), Pt(after)
        if left is not None:
            pf.left_indent = Cm(left)
        if hanging is not None:
            pf.first_line_indent = Cm(-hanging)
        pf.keep_with_next = keep_next
        return p

    center = WD_ALIGN_PARAGRAPH.CENTER

    if doc.organization:
        para(doc.organization, size=10, align=center, color=grey)
    para(doc.title, bold=True, size=18, align=center, after=2)
    if doc.subtitle:
        para(doc.subtitle, size=12, align=center, after=6)

    left, right = _meta_line(doc)
    if left or right:
        rule = para(after=2)
        _bottom_border(rule, 12)
        table = d.add_table(rows=1, cols=2)
        table.autofit = True
        c0, c1 = table.rows[0].cells
        c0.paragraphs[0].add_run(left).bold = True
        rp = c1.paragraphs[0]
        rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        rp.add_run(right).bold = True
        rule2 = para(after=6)
        _bottom_border(rule2, 12)

    if doc.instructions:
        para("General Instructions", bold=True, before=6, after=2)
        for i, line in enumerate(doc.instructions, 1):
            para(f"{i}. {line}", left=0.9, hanging=0.5, after=1)

    for section in doc.sections:
        h = para(section.name, bold=True, size=13, before=14, after=2, keep_next=True)
        _bottom_border(h, 6)
        note = _section_note(section)
        if note:
            para(note, italic=True, size=9.5, color=grey, after=2, keep_next=True)
        if section.instructions:
            para(section.instructions, italic=True, size=9.5, color=grey, after=4, keep_next=True)

        for qi, q in enumerate(section.questions):
            if section.choice == "either_or" and qi % 2 == 1:
                para("(OR)", bold=True, align=center, before=4, after=2)
            p = para(left=1.1, hanging=1.1, before=6, after=2, keep_next=bool(q.options))
            p.add_run(f"{q.label or q.number}.\t").bold = True
            p.add_run(q.text)
            m = p.add_run(f"  [{_fmt_marks(q.marks)}]")
            m.font.size, m.font.color.rgb = Pt(9), grey
            # tab stop at the hanging indent so the text aligns
            p.paragraph_format.tab_stops.add_tab_stop(Cm(1.1))

            hint = _type_hint(q)
            if hint:
                para(hint, italic=True, size=9, color=grey, left=0.9)
            if q.options:
                for i, opt in enumerate(q.options):
                    para(f"({LETTERS[i]})\t{opt}", left=1.9, hanging=0.8, before=1).paragraph_format.tab_stops.add_tab_stop(Cm(1.9))
            elif q.qtype == "true_false":
                para("(A) True        (B) False", left=1.9, before=1)
            elif q.qtype == "short_answer":
                para("Answer: ______________________", left=0.9, before=3, color=grey)
            elif q.qtype == "essay":
                for _ in range(4):
                    para("_" * 78, left=0.9, before=3, color=grey)
            elif q.qtype == "matching" and q.matching:
                left_items, right_items = q.matching["left"], q.matching["right"]
                rows = max(len(left_items), len(right_items))
                t = d.add_table(rows=rows, cols=2)
                t.autofit = True
                for i in range(rows):
                    a, b = t.rows[i].cells
                    a.text = f"{i + 1}. {left_items[i]}" if i < len(left_items) else ""
                    b.text = f"({LETTERS[i]}) {right_items[i]}" if i < len(right_items) else ""

    if doc.include_answer_key:
        brk = d.add_paragraph()
        brk.add_run().add_break(WD_BREAK.PAGE)
        para("ANSWER KEY", bold=True, size=14, align=center, after=6)
        for section in doc.sections:
            h = para(section.name, bold=True, size=12, before=8, after=3, keep_next=True)
            _bottom_border(h, 6)
            for q in section.questions:
                p = para(left=1.1, hanging=1.1, before=2)
                p.add_run(f"{q.label or q.number}.\t").bold = True
                p.add_run(q.answer_text or "see model answer")
                p.paragraph_format.tab_stops.add_tab_stop(Cm(1.1))
                if q.explanation:
                    para(q.explanation, italic=True, size=9.5, color=grey, left=0.9, after=2)

    # Footer: "<title>            Page X of Y"
    footer = d.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = footer.add_run(f"{doc.title}  ·  Page ")
    r.font.size = Pt(8)
    _add_field(footer, "PAGE")
    r2 = footer.add_run(" of ")
    r2.font.size = Pt(8)
    _add_field(footer, "NUMPAGES")

    d.core_properties.title = doc.title
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
