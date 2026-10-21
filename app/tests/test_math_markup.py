"""Tests for the PDF-side typesetting of plain-text science notation."""
import pytest

from app.services import paper_export
from app.services.math_markup import math_to_html, parse_math


def h(text):
    return math_to_html(text)


def test_powers_and_subscripts():
    assert h("x^2 + y_0") == "x<sup>2</sup> + y<sub>0</sub>"
    assert h("10^-3 m") == "10<sup>−3</sup> m"
    assert h("5 m/s^2") == "5 m/s<sup>2</sup>"
    assert h("x^(n+1)") == "x<sup>n+1</sup>"
    assert h("a_(i+1)") == "a<sub>i+1</sub>"


def test_ion_charges_and_formulas():
    assert h("Fe^3+ and SO_4^2- ions") == "Fe<sup>3+</sup> and SO<sub>4</sub><sup>2−</sup> ions"
    assert h("H_2SO_4") == "H<sub>2</sub>SO<sub>4</sub>"
    assert h("H2SO4 and Ca(OH)_2") == "H<sub>2</sub>SO<sub>4</sub> and Ca(OH)<sub>2</sub>"


def test_minus_after_exponent_is_not_a_charge():
    assert h("x^2-y") == "x<sup>2</sup>-y"
    assert h("x^2.") == "x<sup>2</sup>."


def test_multi_letter_subscripts():
    assert h("v_rms and lambda_max") == "v<sub>rms</sub> and λ<sub>max</sub>"


def test_roots_fractions_integrals_limits():
    assert h("sqrt(x)") == "√x"
    assert h("sqrt(x+1)") == "√(x+1)"
    assert h("root(3)(x)") == "<sup>3</sup>√x"
    assert h("sqrt((k*R^4)/(8*m_e*epsilon_0))") == "√((k·R<sup>4</sup>)/(8·m<sub>e</sub>·ε<sub>0</sub>))"
    assert h("integral(0 to x) f(t) dt") == "∫<sub>0</sub><sup>x</sup> f(t) dt"
    assert h("lim(x->0) sin(x)/x") == "lim<sub>x→0</sub> sin(x)/x"


def test_greek_words_multiplication_and_arrows():
    assert h("Delta V = q*DeltaV") == "Δ V = q·ΔV"
    assert h("3*10^8 m/s") == "3 × 10<sup>8</sup> m/s"
    assert h("a -> b, T_1/T_2 >= 2") == "a → b, T<sub>1</sub>/T<sub>2</sub> ≥ 2"
    assert h("CH_3-CH_2-OH --(PCC)--> CH_3-CHO").count("→") == 1


def test_nested_scripts_do_not_leak_notation():
    out = h("e^(-x^2)")
    assert "^" not in out and "x²" in out


def test_literal_underscores_and_html_are_safe():
    assert h("Fill in ____ here") == "Fill in ____ here"
    assert h("a < b & c") == "a &lt; b &amp; c"
    assert h("one\ntwo") == "one<br/>two"


def test_segments_are_merged():
    assert parse_math("x^2") == [("", "x"), ("sup", "2")]


def test_plain_text_keeps_comparison_and_arrow_together():
    # "<c ... ->" used to be mistaken for an HTML tag and swallowed
    assert paper_export.plain_text("If v<c and x->a then E > 0") == "If v<c and x->a then E > 0"
    # real markup is still stripped
    assert paper_export.plain_text("<p>H<sub>2</sub>O</p>").strip() == "H₂O"


def test_pdf_has_symbols_not_raw_notation():
    pymupdf = pytest.importorskip("pymupdf")
    q = paper_export.PaperQuestion(
        number=1,
        text="Find v_0 if E = m*c^2 and lambda = h/(m*v) with epsilon_0 = 8.85*10^-12 F/m.",
        options=["sqrt((k*R^4)/(8*m_e*epsilon_0))", "ħ ω ≈ 3 × 10^8 m/s", "Δ V ≥ 5 Ω", "Fe^3+ -> Fe^2+"],
        marks=4,
        negative_marks=1,
    )
    doc = paper_export.PaperDocument(
        title="Physics symbols",
        sections=[paper_export.PaperSection(name="Physics", questions=[q])],
    )
    pdf = pymupdf.open(stream=paper_export.build_pdf(doc), filetype="pdf")
    text = "".join(page.get_text() for page in pdf)
    for raw in ("sqrt(", "epsilon_0", "^", "->"):
        assert raw not in text, f"raw notation {raw!r} leaked into the PDF"
    for symbol in ("√", "ε", "ħ", "Ω", "≥", "→"):
        assert symbol in text, f"{symbol!r} missing from the PDF text"
