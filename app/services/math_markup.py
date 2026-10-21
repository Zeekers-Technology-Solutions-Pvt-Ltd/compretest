"""Plain-text science notation -> typeset text for the PDF export.

The AI question writers are told (NOTATION_RULES in
app/services/ai_question_generator.py) to write maths / physics / chemistry
as plain text:

    x^2   x^(n+1)   10^-3   Fe^3+   SO_4^2-   H_2O   v_0   ε_0
    sqrt(x)   root(3)(x)   integral(0 to x) f(t) dt   lim(x->a)
    (numerator)/(denominator)      3*10^8      epsilon_0   DeltaV   ->

The web app turns that into real superscripts / roots / fractions with KaTeX
(frontendv1/src/components/QuestionText.jsx). The PDF builder used to print
it literally ("x^2", "v_0", "sqrt(...)"). This module is the PDF-side
equivalent: same conventions, same Greek / multiplication clean-up, output as
HTML that PyMuPDF's Story can lay out (<sup>, <sub>, real Unicode symbols).

Pure functions, no imports from the app -- easy to unit test.

Known limits (PyMuPDF's HTML engine has no math layout):
  * fractions stay inline, "(a + b)/(c)", not stacked
  * a radical is "√x" or "√(x + y)" -- no bar drawn over the radicand
  * integral limits sit as sub/superscript beside the sign, not stacked
"""
from __future__ import annotations

import html as html_lib
import re
from typing import List, Tuple

Segment = Tuple[str, str]  # (style, text) -- style: "" | "sup" | "sub"

# ── Greek words / multiplication clean-up (mirrors normalizeMathString) ─────

GREEK_LOWER = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "kappa": "κ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "chi": "χ", "omega": "ω",
}
GREEK_UPPER = {
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
_GREEK_LOWER_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(GREEK_LOWER) + r")(?![A-Za-z])")
_GREEK_UPPER_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(GREEK_UPPER) + r")(?=[A-Z]|(?![A-Za-z]))")
_LAMBDA_RE = re.compile(r"(?<![A-Za-z])lambda(?=[_=^*/])")

_GREEK = "Α-Ωα-ω"

# Arrows / relations typed with ASCII. Order matters (longest first).
_ARROW_COND_RE = re.compile(r"\s*--\(([^()]*)\)-->\s*")
_ASCII_SYMBOLS = (
    ("<=>", "⇌"),
    ("<->", "↔"),
    ("-->", "→"),
    ("->", "→"),
    (">=", "≥"),
    ("<=", "≤"),
    ("!=", "≠"),
)


def normalize(text: str) -> str:
    s = _GREEK_LOWER_RE.sub(lambda m: GREEK_LOWER[m.group(1)], text)
    s = _GREEK_UPPER_RE.sub(lambda m: GREEK_UPPER[m.group(1)], s)
    s = _LAMBDA_RE.sub("λ", s)
    # 3*10^8 -> 3 × 10^8 ;  k*R -> k·R
    s = re.sub(r"(?<=\d)\s?\*\s?(?=\d)", " × ", s)
    s = re.sub(r"(?<=[\w)\]])\*(?=[\w(\[√])", "·", s)
    s = _ARROW_COND_RE.sub(lambda m: f" —({m.group(1)})→ ", s)
    for ascii_form, symbol in _ASCII_SYMBOLS:
        s = s.replace(ascii_form, symbol)
    return s


# ── token grammar (mirrors MATH_TOKEN_RE in QuestionText.jsx) ───────────────

# parentheses balanced to two levels: sqrt((a)/(b)) works
_BAL = r"(?:[^()]|\((?:[^()]|\([^()]*\))*\))+"
_SIGN = "+\\-−"

_TOKEN_RE = re.compile(
    rf"root\((\d+)\)\(({_BAL})\)"                                   # 1 index, 2 radicand
    rf"|sqrt\(({_BAL})\)"                                            # 3
    r"|integral\(([^()]+?)\s+to\s+([^()]+?)\)"                      # 4 lower, 5 upper
    r"|lim\(([^()]+?)\s*→\s*([^()]+?)\)"                            # 6 var, 7 target
    rf"|\^\(({_BAL})\)"                                              # 8 exponent (grouped)
    rf"|\^([{_SIGN}]?(?:\d+(?:\.\d+)?|[A-Za-z{_GREEK}])"
    rf"(?:[{_SIGN}](?![A-Za-z0-9({_GREEK}]))?)"                      # 9 exponent (bare): 2, -3, 3+, n
    rf"|_\(({_BAL})\)"                                               # 10 subscript (grouped)
    rf"|_(\d+|[A-Za-z{_GREEK}]+)"                                    # 11 subscript (bare): 0, n, max
    r"|(?<![A-Za-z0-9_)])\(([^()]+)\)/\(([^()]+)\)"                 # 12/13 (num)/(den)
)

_SUP_MAP = str.maketrans("0123456789+−-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱ")
_SUB_MAP = str.maketrans("0123456789+−-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎")
_SUP_OK = set("0123456789+−-=()ni")
_SUB_OK = set("0123456789+−-=()")


def _flat(segs: List[Segment]) -> str:
    return "".join(t for _, t in segs)


def _is_simple(segs: List[Segment]) -> bool:
    """One token with no scripts and no operators: safe to write without brackets."""
    return all(s == "" for s, _ in segs) and re.fullmatch(r"[\w.′″°]+", _flat(segs)) is not None


def _group(inner: str) -> List[Segment]:
    body = _parse(inner)
    return body if _is_simple(body) else [("", "(")] + body + [("", ")")]


def _script_text(raw: str) -> str:
    """Text for inside a <sup>/<sub>. Nested scripts (e^(-x^2)) can't nest in
    HTML here, so they fall back to Unicode super/subscripts, or ^(..)/_(..)."""
    parts = []
    for style, text in _parse(raw.strip()):
        if style == "sup":
            parts.append(text.translate(_SUP_MAP) if set(text) <= _SUP_OK else f"^({text})")
        elif style == "sub":
            parts.append(text.translate(_SUB_MAP) if set(text) <= _SUB_OK else f"_({text})")
        else:
            parts.append(text)
    return "".join(parts).replace("-", "−")


def _radical(inner: str, index: str = "") -> List[Segment]:
    body = _parse(inner)
    out: List[Segment] = [("sup", index)] if index else []
    out.append(("", "√"))
    out += body if _is_simple(body) else [("", "(")] + body + [("", ")")]
    return out


def _token(m: "re.Match[str]") -> List[Segment]:
    g = m.groups()
    if g[1] is not None:                       # root(n)(x)
        return _radical(g[1], g[0])
    if g[2] is not None:                       # sqrt(x)
        return _radical(g[2])
    if g[3] is not None:                       # integral(a to b)
        return [("", "∫"), ("sub", _script_text(g[3])), ("sup", _script_text(g[4]))]
    if g[5] is not None:                       # lim(x->a)
        return [("", "lim"), ("sub", f"{_script_text(g[5])}→{_script_text(g[6])}")]
    if g[7] is not None or g[8] is not None:   # ^(..) / ^x
        return [("sup", _script_text(g[7] if g[7] is not None else g[8]))]
    if g[9] is not None or g[10] is not None:  # _(..) / _x
        return [("sub", _script_text(g[9] if g[9] is not None else g[10]))]
    return _group(g[11]) + [("", "/")] + _group(g[12])   # (num)/(den)


# ── chemical formulas typed without underscores: H2SO4, Ca(OH)2, CO2 ───────

_ELEMENTS = set(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr "
    "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pt Au Hg Tl Pb Bi Po At Rn Fr Ra "
    "Ac Th U Pu".split()
)
_DIATOMIC = {"H", "N", "O", "F", "Cl", "Br", "I"}
_CHEM_RE = re.compile(
    r"(?<![A-Za-z_^])((?:[A-Z][a-z]?\d*|\((?:[A-Z][a-z]?\d*)+\)\d*)+)(?![A-Za-z0-9(])"
)


def _is_chem_formula(token: str) -> bool:
    if not re.search(r"\d", token):
        return False
    symbols = re.findall(r"[A-Z][a-z]?", token)
    if not symbols or not all(s in _ELEMENTS for s in symbols):
        return False
    if "(" in token:
        return True
    return len(symbols) >= 2 or symbols[0] in _DIATOMIC


def _plain(text: str) -> List[Segment]:
    if not re.search(r"\d", text):
        return [("", text)]
    out: List[Segment] = []
    last = 0
    for m in _CHEM_RE.finditer(text):
        token = m.group(1)
        if not _is_chem_formula(token):
            continue
        if m.start() > last:
            out.append(("", text[last:m.start()]))
        for k, part in enumerate(re.split(r"(\d+)", token)):
            if part:
                out.append(("sub" if k % 2 else "", part))
        last = m.end()
    if not out:
        return [("", text)]
    if last < len(text):
        out.append(("", text[last:]))
    return out


# ── public API ──────────────────────────────────────────────────────────────

def _parse(text: str) -> List[Segment]:
    out: List[Segment] = []
    last = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > last:
            out += _plain(text[last:m.start()])
        out += _token(m)
        last = m.end()
    if last < len(text):
        out += _plain(text[last:])
    return out


def parse_math(text: str) -> List[Segment]:
    """Notation string -> merged [(style, text)] segments (style '', 'sup', 'sub')."""
    if not text:
        return []
    merged: List[Segment] = []
    for style, chunk in _parse(normalize(str(text))):
        if not chunk:
            continue
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + chunk)
        else:
            merged.append((style, chunk))
    return merged


def segments_to_html(segs: List[Segment]) -> str:
    out = []
    for style, text in segs:
        esc = html_lib.escape(text, quote=False).replace("\n", "<br/>")
        out.append(f"<{style}>{esc}</{style}>" if style else esc)
    return "".join(out)


def math_to_html(text: str) -> str:
    """HTML-escaped, line-break-preserving HTML with <sup>/<sub> and real symbols."""
    return segments_to_html(parse_math(text))
