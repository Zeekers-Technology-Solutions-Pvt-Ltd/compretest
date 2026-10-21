"""Institution-format paper: layout helpers + PDF/DOCX rendering."""
import io

from app.services import paper_format_layout as pfl
from app.services.paper_export import PaperDocument, PaperQuestion, PaperSection, build_docx, build_pdf

SNAP = {
    "institution": "ABC COLLEGE", "department": "Department of <<Department Name>>",
    "test_title": "CAT - <<I/II>>",
    "header_rows": [["Course Code", "Course Name"], ["Date", "Duration", "Max. Marks"]],
    "show_marks_column": True, "show_co_column": True, "include_co_sheet": True,
    "footer_instructions": ["Map every question to a CO"],
}


def _doc():
    fmt = pfl.build_format_spec(
        pfl.snapshot_format(SNAP, {"Course Code": "CS41", "Department": "CSE"}, ["CO1", "CO2"], {"CO1": "x"})
    )
    a = PaperSection(pfl.part_title("Part A", "all", 3, 2), questions=[
        PaperQuestion(i, f"Q{i}", marks=2, label=f"A{i}", co="CO1") for i in (1, 2, 3)])
    b = PaperSection(pfl.part_title("Part B", "either_or", 4, 13), choice="either_or", questions=[
        PaperQuestion(3 + i, f"Q{i}", marks=13, label=f"B{i}", co="CO2") for i in (1, 2, 3, 4)])
    return PaperDocument(title="CAT", duration_minutes=90, sections=[a, b], fmt=fmt)


def test_part_title_counts_either_or_pairs_once():
    assert pfl.part_title("Part B", "either_or", 4, 13) == "Part B (2 x 13 = 26 Marks)"
    assert pfl.part_title("Part A (5 x 2 = 10 Marks)", "all", 5, 2) == "Part A (5 x 2 = 10 Marks)"


def test_spread_cos_keeps_alternatives_on_same_co():
    assert pfl.spread_cos(["CO1", "CO2"], 4, True) == ["CO1", "CO1", "CO2", "CO2"]
    assert pfl.spread_cos([], 3, False) == ["", "", ""]


def test_spread_k_levels_keeps_alternatives_on_same_level():
    # Same round-robin/either-or rule as CO spreading -- k_levels is just
    # Question.k_level instead of Question.co_code.
    assert pfl.spread_k_levels(["K1", "K2"], 4, True) == ["K1", "K1", "K2", "K2"]
    assert pfl.spread_k_levels([], 3, False) == ["", "", ""]


def test_course_header_defaults_and_k_level_render():
    """course_id/course_name/course_code from Course Management auto-fill
    Course Code/Course Name cells the admin left blank, and a question's
    k_level prints in its own column plus the CO sheet's Blooms level row."""
    fmt = pfl.build_format_spec(
        pfl.snapshot_format(
            SNAP, {}, ["CO1"], {"CO1": "Explain basics"}, ["K2"],
            course_id=7, course_name="Data Structures", course_code="CS201",
        )
    )
    fmt.show_k_column = True
    q = PaperQuestion(1, "Q1", marks=2, label="A1", co="CO1", k_level="K2")
    a = PaperSection("Part A", questions=[q])
    doc = PaperDocument(title="CAT", duration_minutes=60, sections=[a], fmt=fmt)

    pdf = build_pdf(doc)
    import pymupdf
    text = "".join(p.get_text() for p in pymupdf.open(stream=pdf, filetype="pdf"))
    assert "CS201" in text and "Data Structures" in text  # Course Code/Name auto-filled
    assert "K Level" in text and "K2" in text  # K column + Blooms level row

    from docx import Document
    assert Document(io.BytesIO(build_docx(doc))).tables


def test_pdf_and_docx_build():
    doc = _doc()
    pdf = build_pdf(doc)
    assert pdf[:4] == b"%PDF"
    import pymupdf
    text = "".join(p.get_text() for p in pymupdf.open(stream=pdf, filetype="pdf"))
    assert "ABC COLLEGE" in text and "CS41" in text and "Department of CSE" in text
    assert "32" in text  # Max. Marks: 3x2 + 2x13, the OR pair counted once
    from docx import Document
    assert Document(io.BytesIO(build_docx(doc))).tables
