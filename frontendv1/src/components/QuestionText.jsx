'use client'

import React from 'react'
import katex from 'katex'
import { sanitizeHtml, looksLikeHtml } from '../utils/sanitizeHtml'

// ============================================================
// REGEX
// ============================================================

const ASSERTION_A_RE = /கூற்று\s*\(A\)|assertion\s*\(A\)/i
const REASON_R_RE = /காரணம்\s*\(R\)|reason\s*\(R\)/i
const ASSERTION_RE = /கூற்று\s*\(A\)|காரணம்\s*\(R\)|(?:^|\n)\s*(?:assertion\s*\(A\)|reason\s*\(R\))/i
// Covers both "match the following"-style phrasing and the
// List-I/List-II (or Column-I/Column-II) phrasing used by e.g. JEE/NEET
// matching questions ("Match each entry in List-I to the correct entry
// in List-II."), which doesn't contain the words "match the following"
// at all.
const MATCH_RE = /பொருத்துக|match\s+the\s+following|match\s+each\s+(?:entry|item)|list[\s-]*i\b.*list[\s-]*ii\b|column[\s-]*i\b.*column[\s-]*ii\b/i
const ROMAN_LINE_RE = /^(?=[IVXLCDM]+\.)[IVXLCDM]+\.\s/
// Lowercase-roman-numeral step label -- "i)", "ii)", ... "x)" -- the
// STEP_LABEL_RE convention below (rule 17), a different notation from
// ROMAN_LINE_RE's uppercase-plus-period one above but rendered through
// the same RomanList component (see isRomanLine/RomanList further
// down): visually both are just "a numbered step list", only the label
// style differs.
const LOWERCASE_ROMAN_STEP_RE = /^\(?(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)/i
// Any single-letter label at the start of a line -- (a)-(d) for classic
// "match the following" columns, but also (P)/(Q)/(R)/(S) etc. used by
// List-I entries. No trailing \s required -- Gemini sometimes glues the
// label straight onto its own item's text with zero space, e.g.
// "(R)Titrate: NaOH...".
const ALPHA_LIST_RE = /^\([A-Za-z]\)/
// Either "1. " (classic numbered column, space required so a line that
// merely starts with a decimal like "3.14" is never mistaken for a
// label) or "(1)" (List-II style parenthesized labels, no trailing
// space required for the same glued-label reason as ALPHA_LIST_RE).
const NUMBER_COL_RE = /^(?:\d+\.\s|\(\d+\))/
// List-II labels are just as often roman numerals -- (I), (II), (III),
// (IV) -- as decimal numbers, and Gemini already puts each List-I/
// List-II item on its own line per the extraction prompt (rule 16), so
// this only needs to recognize an ALREADY-separate line's label, never
// go hunting for one mid-sentence. Deliberately NOT wired into the
// flattened-text boundary regex below (MATCH_LABEL_BOUNDARY_RE) --
// multi-letter roman tokens like "(III)", "(IV)", "(VI)" collide
// constantly with ordinary chemistry/physics notation (oxidation
// states -- Fe(III), Mn(VII), Cr(VI) -- are exactly this shape), so
// splitting a flattened paragraph on every such token can explode one
// question's text into hundreds of spurious "rows" and, multiplied
// across every question rendered on the Papers review page at once,
// crash the tab. A single-letter roman like "(I)", "(V)", "(X)" is
// genuinely ambiguous with a List-I-style alpha label (ALPHA_LIST_RE
// matches it too) and there's no way to tell which list it belongs to
// from the label alone -- MatchTable's classification loop below breaks
// that tie using phase (a roman label seen AFTER List-I has already
// started is List-II), which correctly handles every real paper except
// the vanishingly rare one where List-I itself is roman-numbered
// starting from "I" -- an accepted tradeoff for keeping the label regex
// itself simple.
const ROMAN_LABEL_RE = /^\([IVXLCDM]+\)/

const CODE_PATTERNS = [
  /output\s+of\s+the\s+following\s+code/i,
  /following\s+code/i,
  /console\.log\s*\(/i,
  /print\s*\(/i,
  /\bdef\s+\w+\s*\(/i,
  /\bfunction\s+\w+\s*\(/i,
  /\bfor\s+\w+\s+in\b/i,
  /\bwhile\s+.+:/i,
  /\bif\s+.+:/i,
  /\belif\s+.+:/i,
  /\belse\s*:/i,
  /\breturn\s+/i,
  /\bimport\s+\w+/i,
  /\bfrom\s+\w+\s+import/i,
  /\bconst\s+\w+\s*=/i,
  /\blet\s+\w+\s*=/i,
  /\bvar\s+\w+\s*=/i,
  /\bSystem\.out\.println\s*\(/i,
]

// ============================================================
// BASIC HELPERS
// ============================================================

function isRomanLine(text) {
  const t = text.trim()
  return ROMAN_LINE_RE.test(t) || LOWERCASE_ROMAN_STEP_RE.test(t)
}

function isAlphaLine(text) {
  return ALPHA_LIST_RE.test(text.trim())
}

function isNumberLine(text) {
  return NUMBER_COL_RE.test(text.trim())
}

function isRomanLabelLine(text) {
  return ROMAN_LABEL_RE.test(text.trim())
}

function splitLines(text) {
  return text
    .split('\n')
    .map(line => line.trim())
    .filter(Boolean)
}

// ============================================================
// INLINE MATH (^ POWERS, _ SUBSCRIPTS, integral(a to b))
// ============================================================

// paper_extraction.py's prompt (rule 15) has Gemini transcribe math as
// plain-text conventions -- "x^2", "x^(n+1)", "Fe^3+", "H_2O",
// "integral(0 to x) f(t) dt" -- since the extraction schema is just a
// string field with no formula renderer on the backend side. Every
// plain-text branch below (default paragraphs, AssertionReason,
// MatchTable, RomanList, CodeQuestion's question line) used to print
// those conventions completely literally, so a caret or the word
// "integral" showed up as-is instead of an actual power/integral sign --
// this is the fix: turn each line into an array of text/<sup>/<sub>
// React nodes at render time, WITHOUT switching the question into the
// dangerouslySetInnerHTML path (that stays reserved for real rich-text
// HTML bodies -- see looksLikeHtml() below -- since that would bypass
// the List-I/List-II table, roman-list, and assertion/reason detection
// that all depend on the plain-text newline structure staying intact).
//
// Exponent/subscript bodies may be a single bare token (x^2, H_2) or a
// parenthesized group for multi-character exponents (x^(n+1), a_(i+1))
// per the same convention the extraction prompt uses. root(n)(x) and
// sqrt(x) are tried first since they're the more specific patterns --
// "sqrt" and "root" are plain words, not symbols like ^/_, so they only
// ever match their own literal call syntax and can't accidentally eat
// part of an exponent/subscript match.
const MATH_TOKEN_RE =
  /root\((\d+)\)\(((?:[^()]|\([^()]*\))+)\)|sqrt\(((?:[^()]|\([^()]*\))+)\)|integral\(([^()]+?)\s+to\s+([^()]+?)\)|\^\(([^()]+)\)|\^([A-Za-z0-9+\-]+)|_\(([^()]+)\)|_([A-Za-z0-9+\-]+)|(?<![A-Za-z0-9_])\(([^()]+)\)\/\(([^()]+)\)/gi

// Legacy / model-slip cleanup applied before the tokens above are parsed.
// Old questions (and the odd new one) spell Greek letters out ("epsilon_0",
// "rho", "DeltaV") and use * for multiplication ("q*DeltaV") -- turn those
// into the real symbols so they read like a textbook.
const GREEK_LOWER = {
  alpha: '\u03b1', beta: '\u03b2', gamma: '\u03b3', delta: '\u03b4', epsilon: '\u03b5', zeta: '\u03b6',
  eta: '\u03b7', theta: '\u03b8', kappa: '\u03ba', mu: '\u03bc', nu: '\u03bd', xi: '\u03be', pi: '\u03c0',
  rho: '\u03c1', sigma: '\u03c3', tau: '\u03c4', phi: '\u03c6', chi: '\u03c7', omega: '\u03c9',
}
const GREEK_UPPER = {
  Gamma: '\u0393', Delta: '\u0394', Theta: '\u0398', Xi: '\u039e', Pi: '\u03a0',
  Sigma: '\u03a3', Phi: '\u03a6', Psi: '\u03a8', Omega: '\u03a9',
}
const GREEK_LOWER_RE = new RegExp(`(?<![A-Za-z])(${Object.keys(GREEK_LOWER).join('|')})(?![A-Za-z])`, 'g')
// Capitals may be glued to a following capital variable: DeltaV, DeltaT, DeltaG.
const GREEK_UPPER_RE = new RegExp(`(?<![A-Za-z])(${Object.keys(GREEK_UPPER).join('|')})(?=[A-Z]|(?![A-Za-z]))`, 'g')
// "lambda" is also a programming keyword, so only when it is clearly a symbol.
const LAMBDA_RE = /(?<![A-Za-z])lambda(?=[_=^*\/])/g

function normalizeMathString(str) {
  return str
    .replace(GREEK_LOWER_RE, (_, w) => GREEK_LOWER[w])
    .replace(GREEK_UPPER_RE, (_, w) => GREEK_UPPER[w])
    .replace(LAMBDA_RE, '\u03bb')
    // 3*10^8 -> 3 \u00d7 10^8 ; q*V -> q\u00b7V (never touches COUNT(*) or "SELECT * FROM")
    .replace(/(?<=\d)\s?\*\s?(?=\d)/g, ' \u00d7 ')
    // \w alone misses Greek letters (\u03b1-\u03c9/\u0391-\u03a9, already substituted in by
    // the two replacements above) and the radical sign, so "32me*\u03b5_0" -- a real,
    // observed AI-generated pattern -- left its asterisk untouched instead of becoming
    // "32m_e\u00b7\u03b5_0".
    .replace(/(?<=[\w)\]\u0391-\u03a9\u03b1-\u03c9])\*(?=[\w(\[\u221a\u0391-\u03a9\u03b1-\u03c9])/g, '\u00b7')
}

// Explicit sub/sup styling rather than relying on Tailwind preflight's
// defaults -- preflight gives <sup> a -0.5em top shift but <sub> only a
// -0.25em bottom shift (half as much movement), so a plain digit like a
// lower integral bound ("0") barely appears to move at all while a
// letter upper bound ("x") rising is obviously a superscript -- the
// exact "integral uses sub, but the 0 doesn't look subscripted" report.
// Using the vertical-align keyword directly (not a small top/bottom
// nudge) makes both directions equally and unambiguously visible.
// fontSize is left at 1em (not textbook-shrunk) on request -- exponents/
// subscripts stay the same size as the surrounding text, just raised or
// lowered.
const SUP_STYLE = { verticalAlign: 'super', fontSize: '1em', lineHeight: 0 }
const SUB_STYLE = { verticalAlign: 'sub', fontSize: '1em', lineHeight: 0 }
// Roots, fractions and integrals are typeset by KaTeX (real math layout)
// instead of hand-drawn CSS/SVG. toTex() converts the plain-text
// conventions from the extraction prompt (sqrt(x), root(n)(x),
// (a)/(b), integral(a to b), ^(..), _(..)) into LaTeX first.
function toTex(s) {
  let t = s
  // loop so nested sqrt(...) inside sqrt(...) resolves layer by layer
  for (let n = 0; n < 4; n++) {
    t = t
      .replace(/root\((\d+)\)\(((?:[^()]|\([^()]*\))+)\)/g, '\\sqrt[$1]{$2}')
      .replace(/sqrt\(((?:[^()]|\([^()]*\))+)\)/g, '\\sqrt{$1}')
  }
  return t
    .replace(/integral\(([^()]+?)\s+to\s+([^()]+?)\)/g, '\\int_{$1}^{$2}')
    .replace(/\^\(([^()]+)\)/g, '^{$1}')
    .replace(/_\(([^()]+)\)/g, '_{$1}')
    .replace(/\(([^()]+)\)\/\(([^()]+)\)/g, '\\frac{$1}{$2}')
}

function Tex({ tex }) {
  let html
  try {
    html = katex.renderToString(tex, { throwOnError: false, strict: false })
  } catch {
    return <span>{tex}</span>
  }
  return <span dangerouslySetInnerHTML={{ __html: html }} />
}


// ── Chemical formula auto-subscripts ────────────────────────
// AI/imported text often has plain "H2SO4", "CO2", "Ca(OH)2" with no
// _ markers, which then reads like a typo instead of a textbook formula.
// A candidate token is only converted when EVERY symbol in it is a real
// element and it clearly looks like a formula (2+ element groups, a
// bracket group, or a diatomic like O2/N2/Cl2) -- so ordinary words,
// question labels ("B2") and oxidation states ("Fe(III)") are left alone.
const ELEMENTS = new Set(
  'H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th U Pu'.split(' ')
)
const DIATOMIC = new Set(['H', 'N', 'O', 'F', 'Cl', 'Br', 'I'])
const CHEM_CANDIDATE_RE = /(?<![A-Za-z_^])((?:[A-Z][a-z]?\d*|\((?:[A-Z][a-z]?\d*)+\)\d*)+)(?![A-Za-z0-9(])/g

function isChemFormula(token) {
  if (!/\d/.test(token)) return false
  const symbols = token.match(/[A-Z][a-z]?/g) || []
  if (symbols.length === 0 || !symbols.every(s => ELEMENTS.has(s))) return false
  if (token.includes('(')) return true
  if (symbols.length >= 2) return true
  return DIATOMIC.has(symbols[0])
}

function chemNodes(str, keyPrefix) {
  if (!str || !/\d/.test(str)) return [str]
  const out = []
  let last = 0
  let n = 0
  const re = new RegExp(CHEM_CANDIDATE_RE.source, CHEM_CANDIDATE_RE.flags)
  let m
  while ((m = re.exec(str)) !== null) {
    const token = m[1]
    if (!isChemFormula(token)) continue
    if (m.index > last) out.push(str.slice(last, m.index))
    // split(/(\d+)/) alternates text, digits, text, digits...
    token.split(/(\d+)/).forEach((part, k) => {
      if (!part) return
      out.push(k % 2 === 1
        ? <Tex key={`${keyPrefix}-chem-${n}-${k}`} tex={`{}_{${part}}`} />
        : part)
    })
    last = m.index + token.length
    n++
  }
  if (last === 0) return [str]
  if (last < str.length) out.push(str.slice(last))
  return out
}

export function renderMathText(text, keyPrefix = 'm') {
  if (!text) return text
  text = normalizeMathString(String(text))
  const nodes = []
  let lastIndex = 0
  let match
  let i = 0
  // A fresh RegExp instance per call, NOT the shared module-level
  // MATH_TOKEN_RE. This function recurses into itself for the
  // root(...)/sqrt(...) branches below (to turn a nested "^2" inside
  // the radicand into a real superscript too) -- reusing the single
  // shared MATH_TOKEN_RE (a `g`-flag regex, whose `.lastIndex` is
  // mutable, shared, external state) meant every recursive call reset
  // that ONE object's `.lastIndex` to 0 and then left it wherever its
  // own (shorter) radicand scan finished. When control returned to the
  // outer while loop here, `.exec(text)` resumed from that leftover,
  // too-small position instead of past the match just handled -- so it
  // re-found the exact same sqrt(...)/root(...) token, recursed again,
  // and never advanced: an infinite loop, unboundedly pushing nodes
  // into `nodes` on every pass, that crashed the tab (OOM) as soon as
  // ANY question anywhere on the page contained a single sqrt(...)/
  // root(...) token -- completely independent of that question's text
  // length, which is why the MAX_LINES/MAX_ROWS/MAX_RECOVERED_LINES
  // caps elsewhere in this file never caught it. Giving every call
  // (outer and each recursive one) its own regex instance makes each
  // call's position-tracking fully self-contained.
  const re = new RegExp(MATH_TOKEN_RE.source, MATH_TOKEN_RE.flags)
  while ((match = re.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(...chemNodes(text.slice(lastIndex, match.index), `${keyPrefix}-c${i}`))
    }
    const [
      full, rootIndex, rootRadicand, sqrtRadicand,
      intLower, intUpper, expParen, expSimple, subParen, subSimple, fracNum, fracDen,
    ] = match
    if (rootRadicand !== undefined || sqrtRadicand !== undefined) {
      // sqrt(x) / root(n)(x): typeset by KaTeX (the whole match, nested
      // powers/roots included, is converted to LaTeX by toTex).
      nodes.push(<Tex key={`${keyPrefix}-rad-${i}`} tex={toTex(full)} />)
    } else if (intLower !== undefined) {
      // integral(a to b) -> real \int with limits, typeset by KaTeX
      nodes.push(<Tex key={`${keyPrefix}-int-${i}`} tex={toTex(full)} />)
    } else if (fracNum !== undefined) {
      // "(numerator)/(denominator)" -> real stacked fraction via KaTeX. Only
      // fires when BOTH sides are parenthesised, so units such as m/s and
      // plain a/b stay inline.
      nodes.push(<Tex key={`${keyPrefix}-frac-${i}`} tex={toTex(full)} />)
    } else if (expParen !== undefined || expSimple !== undefined) {
      nodes.push(<Tex key={`${keyPrefix}-sup-${i}`} tex={`{}^{${expParen ?? expSimple}}`} />)
    } else {
      nodes.push(<Tex key={`${keyPrefix}-sub-${i}`} tex={`{}_{${subParen ?? subSimple}}`} />)
    }
    lastIndex = match.index + full.length
    i++
  }
  if (lastIndex < text.length) {
    nodes.push(...chemNodes(text.slice(lastIndex), `${keyPrefix}-cend`))
  }
  return nodes
}

// Inline version for OPTIONS, explanations, list items -- anywhere a
// short piece of question content is shown in the middle of other UI.
// Same rules as the full QuestionText renderer (x^2, H_2O, sqrt(x),
// integral(a to b), auto chemical subscripts, or sanitized rich-text
// HTML), but returns a <span> so it can sit inside buttons/labels.
export function MathText({ text, className = '' }) {
  if (text === null || text === undefined || text === '') return null
  const str = String(text)
  if (looksLikeHtml(str)) {
    return (
      <span
        className={`question-body-rendered ${className}`}
        dangerouslySetInnerHTML={{ __html: sanitizeHtml(str) }}
      />
    )
  }
  return <span className={`math-inline ${className}`}>{renderMathText(str, 'mx')}</span>
}

// ============================================================
// FLATTENED MATCH-QUESTION + SEQUENTIAL SUB-STEP RECOVERY
// (rules 16 and 17)
// ============================================================

// Gemini's paper_extraction.py prompt asks for each List-I/List-II item
// on its own line (rule 16) and each roman-numeral sub-step on its own
// line (rule 17), but that instruction isn't always followed -- either
// kind of question can still come back as one run-on paragraph with
// zero newlines, and a List-I item can itself contain an embedded
// roman-numeral step sequence (a chemistry reaction-sequence question,
// e.g. "(P) i) O3, Zn ii) aq. NaOH, Δ iii) ethylene glycol, PTSA"),
// needing both recoveries applied together rather than either one
// bailing out because the other already inserted a newline elsewhere in
// the string -- see recoverFlattenedLineBreaks() below, which applies
// both boundary replacements to the same original text rather than
// chaining one recovery's output into the other's own "already has a
// newline" guard.
//
// Only ever fires when the text has no newline in it yet at all -- an
// already-well-formatted question (extracted after the prompt fix, or
// hand-edited) is left completely untouched.
//
// The List-I/List-II label boundary requires whitespace immediately
// before "(<1-2 digits>)" or "(<single UPPERCASE letter>)" --
// deliberately excluding lowercase, since "(x)", "(y)", "(t)" are
// extremely common as function arguments in the very same math
// questions and splitting on those would corrupt the prose instead of
// fixing it. Leading whitespace before the label is optional (Gemini
// sometimes glues a label straight onto the end of the previous item's
// text with zero space, e.g. "...electrons(4) Trigonal..."), guarded
// instead by a negative lookbehind excluding common math function names
// so "sqrt(3)"/"sin(2)" etc. are never mistaken for a label. Trailing
// whitespace after the label is also optional, since Gemini sometimes
// glues the label onto its OWN item's text with zero space too (e.g.
// "(R)Titrate: NaOH...").
const MATCH_LABEL_BOUNDARY_RE = /(?<!sqrt)(?<!sin)(?<!cos)(?<!tan)(?<!cot)(?<!sec)(?<!csc)(?<!log)(?<!ln)(?<!lim)(?<!exp)(?<!root)(?<!mod)(?<!gcd)(?<!lcm)(?<!det)(?<!arg)(?<!deg)(?<!rad)(?<!max)(?<!min)[ \t]*(?=\((?:\d{1,2}|[A-Z])\))/gi

// Sequential sub-step boundary (rule 17): a multi-step synthesis/
// reaction sequence or multi-part numerical question -- "i) O3, Zn ii)
// aq. NaOH, Δ iii) ethylene glycol, PTSA ..." -- can come back flattened
// the same way a List-I/List-II item can, but isn't gated on MATCH_RE
// (it has nothing to do with a match table) and can appear standalone
// OR nested inside a single List-I entry's own text.
//
// Deliberately scoped to lowercase roman-numeral labels only (i, ii,
// iii, iv, v, vi, vii, viii, ix, x), never bare lettered labels like
// "a)"/"b)" -- a single stray "a)" or "b)" is far too common as an
// incidental parenthesized letter inside ordinary prose or even inside
// math ("f(a)", "point b)") to safely split on, whereas three or more
// roman-numeral labels appearing in the text, starting from "i)", is a
// much stronger and safer signal that this really is a flattened step
// list and not a coincidence.
const STEP_LABEL_RE = /\b(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)/gi
const STEP_LABEL_BOUNDARY_RE = /(?<!sqrt)(?<!sin)(?<!cos)(?<!tan)(?<!cot)(?<!sec)(?<!csc)(?<!log)(?<!ln)(?<!lim)(?<!exp)(?<!root)(?<!mod)(?<!gcd)(?<!lcm)(?<!det)(?<!arg)(?<!deg)(?<!rad)(?<!max)(?<!min)[ \t]*(?=\b(?:i|ii|iii|iv|v|vi|vii|viii|ix|x)\))/gi

// Multi-step reaction mechanism boundary (rule 18): each mechanism step
// the prompt asks Gemini to reattach a rate-constant descriptor to
// (paper_extraction.py's "(k2, slow reaction)" / "(k1 forward, k-1
// reverse, fast equilibrium)" convention) ends in a parenthetical
// containing "fast/slow equilibrium/reaction" -- so that closing paren
// is a reliable per-step boundary even when Gemini otherwise ran every
// step into one paragraph. Also fires on the trailing closing-question
// line ("... (k3, fast reaction) The order of the reaction is ___."),
// since it's the exact same "descriptor-close immediately followed by
// more content" shape as an inter-step boundary -- one regex recovers
// both splits.
const MECHANISM_DESCRIPTOR_BOUNDARY_RE = /(\([^()]*?\b(?:fast|slow)\s+(?:equilibrium|reaction)\b[^()]*?\))\s*(?=\S)/gi

// Intro-to-first-step boundary: "...mechanism given below: 2NO(g)..."
// -- the colon that introduces the step list, immediately glued to the
// first step with no separator.
const MECHANISM_INTRO_BOUNDARY_RE = /(\bmechanism\s+given\s+below\s*:)\s*(?=\S)/i

// Hard ceiling on how many lines any single flattened question can be
// split into. MATCH_LABEL_BOUNDARY_RE in particular is a heuristic over
// plain prose (parenthesized 1-2 digit numbers / single uppercase
// letters) -- it's usually right for a real List-I/List-II table, but a
// question that happens to cite a lot of equation numbers or ion states
// in prose can false-positive into dozens of "splits". MatchTable then
// renders one DOM row per split line, and since every question on the
// Papers review page renders at once with no virtualization, a single
// pathological question exploding past a few hundred lines is enough to
// exhaust the tab's memory and crash it outright (an actual observed
// Chrome OOM, not just a slow render). A genuine match table or step
// list realistically never has more than a few dozen rows, so past this
// ceiling it's certainly a false match -- bail out to the untouched
// original paragraph instead of guessing further.
const MAX_RECOVERED_LINES = 60

function recoverFlattenedLineBreaks(text) {
  if (text.includes('\n')) return text
  let result = text
  if (MATCH_RE.test(text)) {
    result = result.replace(MATCH_LABEL_BOUNDARY_RE, '\n')
  }
  const stepLabels = text.match(STEP_LABEL_RE)
  if (stepLabels && stepLabels.length >= 3 && stepLabels[0].toLowerCase() === 'i)') {
    result = result.replace(STEP_LABEL_BOUNDARY_RE, '\n')
  }
  // Only fires when the text actually looks like a rule-18 mechanism
  // (has the descriptor convention at all) -- an unrelated question that
  // happens to contain the word "reaction" in passing is left untouched.
  if (MECHANISM_DESCRIPTOR_BOUNDARY_RE.test(result)) {
    MECHANISM_DESCRIPTOR_BOUNDARY_RE.lastIndex = 0 // .test() above advanced it (global flag) -- reset before the real replace pass
    result = result.replace(MECHANISM_INTRO_BOUNDARY_RE, '$1\n')
    result = result.replace(MECHANISM_DESCRIPTOR_BOUNDARY_RE, '$1\n')
  }
  if (result.split('\n').length > MAX_RECOVERED_LINES) return text
  return result
}

// ============================================================
// MARKDOWN CLEANING
// ============================================================

function cleanQuestionText(text) {
  return text
    .replace(/^\s*\*\*Q\d+\*\*\s*/im, '')
    .replace(/^\s*Q\d+\s*/im, '')
    .replace(/\*\*(.*?)\*\*/g, '$1')
    .trim()
}

// ============================================================
// CODE DETECTION
// ============================================================

function isCodeQuestion(text) {
  if (!text) return false
  if (text.includes('```')) return true
  return CODE_PATTERNS.some(pattern => pattern.test(text))
}

// ============================================================
// EXTRACT MARKDOWN CODE BLOCK
// ============================================================

function extractCodeBlock(text) {
  const match = text.match(
    /```(?:python|py|javascript|js|typescript|ts|java|c|cpp)?\s*\n?([\s\S]*?)```/i
  )

  if (!match) return null

  return {
    question: text.slice(0, match.index).trim(),
    code: match[1],
  }
}

// ============================================================
// SPLIT QUESTION FROM CODE
// ============================================================

function splitQuestionAndCode(text) {
  const patterns = [
    /^(.*?following\s+code\s*\?)\s*\n?([\s\S]*)$/i,
    /^(.*?output\s+of\s+the\s+following\s+code)\s*:?\s*\n?([\s\S]*)$/i,
    /^(.*?output\s+of\s+this\s+code\s*\?)\s*\n?([\s\S]*)$/i,
    /^(.*?what\s+is\s+the\s+output\s*\?)\s*\n?([\s\S]*)$/i,
  ]

  for (const pattern of patterns) {
    const match = text.match(pattern)
    if (!match) continue

    const question = match[1].trim()
    const code = match[2]

    if (code && code.trim()) {
      return { question, code }
    }
  }

  return null
}

// ============================================================
// PYTHON STATEMENT SPLITTER (For single-line flattened snippets)
// ============================================================

function splitPythonStatements(code) {
  const statements = []
  let current = ''
  let quote = null
  let escaped = false
  let parenDepth = 0
  let bracketDepth = 0
  let braceDepth = 0

  for (let i = 0; i < code.length; i++) {
    const char = code[i]

    if (quote !== null) {
      current += char
      if (escaped) {
        escaped = false
        continue
      }
      if (char === '\\') {
        escaped = true
        continue
      }
      if (char === quote) quote = null
      continue
    }

    if (char === "'" || char === '"') {
      quote = char
      current += char
      continue
    }

    if (char === '(') parenDepth++
    if (char === ')') parenDepth--
    if (char === '[') bracketDepth++
    if (char === ']') bracketDepth--
    if (char === '{') braceDepth++
    if (char === '}') braceDepth--

    const outsideBrackets =
      parenDepth === 0 && bracketDepth === 0 && braceDepth === 0 && quote === null

    if ((char === '\n' || char === ';') && outsideBrackets) {
      if (current.trim()) statements.push(current.trim())
      current = ''
      continue
    }

    current += char

    if (char === ':' && outsideBrackets) {
      let j = i + 1
      while (j < code.length && /\s/.test(code[j])) j++
      const remaining = code.slice(j)

      const nextStatement =
        /^(if|elif|else|for|while|try|except|finally|with|def|class|return|break|continue|pass|raise|print)\b/i.test(
          remaining
        )

      if (nextStatement) {
        if (current.trim()) statements.push(current.trim())
        current = ''
        continue
      }
    }
  }

  if (current.trim()) statements.push(current.trim())
  return statements
}

function splitAttachedKeywords(statements) {
  const result = []
  for (const statement of statements) {
    const parts = statement.split(/\s+(?=(?:else|elif|except|finally)\s*:)/i)
    for (const part of parts) {
      if (part.trim()) result.push(part.trim())
    }
  }
  return result
}

function buildPythonCode(statements) {
  const result = []
  const blockStack = []
  let indent = 0

  for (let i = 0; i < statements.length; i++) {
    let line = statements[i].trim()
    if (!line) continue
    line = line.replace(/^\s+/, '')

    if (/^(else|elif)\b/i.test(line)) {
      while (blockStack.length > 0) {
        const top = blockStack[blockStack.length - 1]
        if (top.type === 'if' && !top.hasElse) {
          indent = top.indent
          if (line.startsWith('else')) top.hasElse = true
          break
        }
        blockStack.pop()
      }
      if (blockStack.length === 0) {
        indent = Math.max(0, indent - 1)
      }
      result.push('    '.repeat(indent) + line)
      if (line.endsWith(':')) indent++
      continue
    }

    result.push('    '.repeat(indent) + line)

    if (line.endsWith(':')) {
      blockStack.push({
        type: line.match(/^[a-z]+/i)?.[0]?.toLowerCase() || 'block',
        indent,
        hasElse: false,
      })
      indent++
    } else if (/^(break|continue|pass|return\b)/i.test(line)) {
      if (blockStack.length > 0 && blockStack[blockStack.length - 1].type === 'if') {
        const popped = blockStack.pop()
        indent = popped.indent
      }
    }
  }

  return result.join('\n')
}

// ============================================================
// FORMAT CODE
// ============================================================

function formatCode(code) {
  if (!code) return ''

  let value = code
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')

  value = value.replace(/^```(?:python|py|javascript|js)?\s*/i, '')
  value = value.replace(/\s*```$/i, '')

  const rawLines = value.split('\n')

  // Check if it is a multi-line snippet (more than 1 non-empty line)
  const nonEmptyLines = rawLines.filter(l => l.trim().length > 0)

  if (nonEmptyLines.length > 1) {
    // Preserve multi-line indentation as-is, just normalize tabs
    while (rawLines.length && !rawLines[0].trim()) rawLines.shift()
    while (rawLines.length && !rawLines[rawLines.length - 1].trim()) rawLines.pop()

    // Calculate common minimum indentation
    const indentLengths = rawLines
      .filter(l => l.trim().length > 0)
      .map(l => (l.match(/^[ \t]*/)?.[0] || '').replace(/\t/g, '    ').length)

    const minIndent = Math.min(...indentLengths)

    return rawLines
      .map(line => {
        if (!line.trim()) return ''
        const normalized = line.replace(/\t/g, '    ')
        return normalized.slice(minIndent)
      })
      .join('\n')
  }

  // Single-line or semicolon-separated code fallback
  let statements = splitPythonStatements(value.trim())
  statements = splitAttachedKeywords(statements)
  return buildPythonCode(statements)
}

// ============================================================
// CODE QUESTION RENDERER
// ============================================================

function CodeQuestion({ text }) {
  const cleanedText = cleanQuestionText(text)
  let questionText = ''
  let codeSnippet = ''

  const codeBlock = extractCodeBlock(cleanedText)

  if (codeBlock) {
    questionText = codeBlock.question
    codeSnippet = formatCode(codeBlock.code)
  } else {
    const split = splitQuestionAndCode(cleanedText)
    if (split) {
      questionText = split.question
      codeSnippet = formatCode(split.code)
    } else {
      questionText = cleanedText
    }
  }

  return (
    <div className="flex flex-col gap-2.5">
      {questionText && (
        <p className="font-medium text-white/90 leading-relaxed">
          {renderMathText(questionText, 'code-q')}
        </p>
      )}

      {codeSnippet && (
        <pre className="font-mono text-sm bg-slate-950/80 border border-white/10 rounded-xl p-4 text-emerald-300 overflow-x-auto leading-relaxed shadow-inner whitespace-pre">
          <code>{codeSnippet}</code>
        </pre>
      )}
    </div>
  )
}

// ============================================================
// ASSERTION / REASON
// ============================================================

function AssertionReason({ lines }) {
  return (
    <div className="flex flex-col gap-2">
      {lines.map((line, i) => {
        const isA = ASSERTION_A_RE.test(line)
        const isR = REASON_R_RE.test(line)

        if (isA || isR) {
          const [label, ...rest] = line.split(':')
          const body = rest.join(':').trim()

          return (
            <div
              key={i}
              className={`flex gap-2.5 rounded-lg px-3 py-2 border ${
                isA
                  ? 'bg-accent-400/[0.07] border-accent-400/20'
                  : 'bg-glow-violet/[0.07] border-glow-violet/20'
              }`}
            >
              <span
                className={`font-bold text-sm shrink-0 pt-px ${
                  isA ? 'text-accent-300' : 'text-glow-violet'
                }`}
              >
                {label.trim()}:
              </span>
              <span className="leading-relaxed text-white/90">{renderMathText(body, `ar-b-${i}`)}</span>
            </div>
          )
        }

        return (
          <p key={i} className="text-white/60 text-sm mt-1 leading-relaxed">
            {renderMathText(line, `ar-${i}`)}
          </p>
        )
      })}
    </div>
  )
}

// ============================================================
// MATCH TABLE
// ============================================================

function MatchTable({ lines }) {
  const header = []
  const leftCol = []
  const rightCol = []
  const footer = []

  let phase = 'header'
  // Tracks the expected next List-I label letter (A, B, C, D... or P,
  // Q, R, S..., whichever the first List-I label actually was) as items
  // are consumed. Needed because several single letters are ALSO valid
  // roman numerals (I=1, V=5, X=10, L=50, C=100, D=500, M=1000), and the
  // single most common List-I labelling in real papers is exactly
  // (A)(B)(C)(D) -- meaning the 3rd and 4th entries, (C) and (D),
  // collide with ROMAN_LABEL_RE below. Without this, a (C) line arriving
  // right after (A)/(B) was misread as the START of List-II
  // (isRomanLabelLine && phase==='left' fired), silently splitting a
  // clean 4-row List-I into 3 rows in Column A and 1 in Column B, with
  // the (D) line then falling BACK into Column A via the plain
  // isAlphaLine fallback below -- a real, observed, non-edge-case
  // scramble (any A-D-labelled match question hits it, not just rare
  // inputs). A label is only ever treated as the start of List-II when
  // it does NOT continue this expected sequence.
  let nextLeftLetter = null

  const leftLetterOf = (line) => {
    const m = line.trim().match(/^\(([A-Za-z])\)/)
    return m ? m[1].toUpperCase() : null
  }

  for (const line of lines) {
    if (MATCH_RE.test(line) && phase === 'header') {
      header.push(line)
      continue
    }

    const letter = leftLetterOf(line)
    const continuesListI =
      letter !== null &&
      phase !== 'right' &&
      (nextLeftLetter === null || letter === nextLeftLetter)

    if (continuesListI) {
      phase = 'left'
      leftCol.push(line)
      nextLeftLetter = String.fromCharCode(letter.charCodeAt(0) + 1)
      continue
    }

    // A roman-numeral label seen once List-I is already underway, that
    // does NOT continue the expected List-I letter sequence above, is
    // List-II's own label style, not another List-I entry -- checked
    // before isAlphaLine so a single-letter roman like (I) (which
    // ALPHA_LIST_RE would otherwise also match) resolves to the right
    // column instead of getting folded into the left one. See
    // ROMAN_LABEL_RE above for why this can only be phase-aware.
    if (isRomanLabelLine(line) && phase === 'left') {
      phase = 'right'
      rightCol.push(line)
      continue
    }

    if (isAlphaLine(line)) {
      phase = 'left'
      leftCol.push(line)
      if (letter !== null) nextLeftLetter = String.fromCharCode(letter.charCodeAt(0) + 1)
      continue
    }

    if (isNumberLine(line) || isRomanLabelLine(line)) {
      phase = 'right'
      rightCol.push(line)
      continue
    }

    // A line that doesn't start a NEW labelled item is a continuation of
    // the item currently being built -- e.g. a roman-numeral sub-step
    // line inside a List-I entry's own multi-step content (rule 17,
    // "(P)" followed by separate "i) ..."/"ii) ..." lines once
    // recoverFlattenedLineBreaks has split them out). Appended to that
    // item's own text (joined by \n -- rendered via the leftCol/rightCol
    // divs' whitespace-pre-line below) rather than dropped into the
    // footer, which would otherwise silently disconnect it from its own
    // List-I/List-II entry.
    if (phase === 'left' && leftCol.length > 0) {
      leftCol[leftCol.length - 1] += '\n' + line
      continue
    }
    if (phase === 'right' && rightCol.length > 0) {
      rightCol[rightCol.length - 1] += '\n' + line
      continue
    }

    if (phase === 'header') {
      header.push(line)
    } else {
      footer.push(line)
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {header.map((h, i) => (
        <p key={i} className="font-semibold text-white/90 leading-relaxed">
          {renderMathText(h, `mt-h-${i}`)}
        </p>
      ))}

      {(leftCol.length > 0 || rightCol.length > 0) && (() => {
        // Second, independent safety net (see MAX_RECOVERED_LINES above):
        // this table's row count doesn't only come from the flattening
        // heuristic -- a question can arrive with genuinely many raw
        // newlines already in it (bad OCR, a pasted answer key, etc.) and
        // still get classified as a match table. Rendering one DOM row per
        // line with no cap is what actually crashed the tab, so this needs
        // its own ceiling regardless of how the lines got here.
          const MAX_ROWS = 40
          const rowCount = Math.min(Math.max(leftCol.length, rightCol.length), MAX_ROWS)
          const truncated = Math.max(leftCol.length, rightCol.length) > MAX_ROWS
          return (
        <div className="grid grid-cols-2 gap-x-6 gap-y-1.5 p-3 bg-white/[0.04] border border-white/10 rounded-xl">
          <div className="text-xs font-bold text-white/40 uppercase tracking-wide pb-1 border-b border-white/10">
            Column A
          </div>
          <div className="text-xs font-bold text-white/40 uppercase tracking-wide pb-1 border-b border-white/10">
            Column B
          </div>

          {Array.from({
            length: rowCount,
          }).map((_, i) => (
            <React.Fragment key={i}>
              <div className="text-sm text-white/90 leading-normal py-0.5 whitespace-pre-line">
                {renderMathText(leftCol[i] || '', `mt-l-${i}`)}
              </div>
              <div className="text-sm text-white/90 leading-normal py-0.5 whitespace-pre-line">
                {renderMathText(rightCol[i] || '', `mt-r-${i}`)}
              </div>
            </React.Fragment>
          ))}
          {truncated && (
            <div className="col-span-2 text-xs text-amber-300/80 pt-1">
              ⚠ This question produced an unusually large number of rows ({Math.max(leftCol.length, rightCol.length)}) -- showing the first {MAX_ROWS}. This almost certainly means the extraction/formatting for this question is broken; edit or re-parse it.
            </div>
          )}
        </div>
          )
        })()}

      {footer.map((f, i) => (
        <p key={i} className="text-white/60 text-sm leading-relaxed">
          {renderMathText(f, `mt-f-${i}`)}
        </p>
      ))}
    </div>
  )
}

// ============================================================
// ROMAN LIST
// ============================================================

function RomanList({ lines }) {
  const header = []
  const items = []
  const footer = []

  let phase = 'header'

  for (const line of lines) {
    if (isRomanLine(line)) {
      phase = 'items'
      items.push(line)
      continue
    }

    if (phase === 'header') {
      header.push(line)
    } else {
      footer.push(line)
    }
  }

  return (
    <div className="flex flex-col gap-1.5">
      {header.map((h, i) => (
        <p key={i} className="font-medium text-white/90 leading-loose">
          {renderMathText(h, `rl-h-${i}`)}
        </p>
      ))}

      {items.length > 0 && (
        <div className="flex flex-col gap-1 px-3.5 py-2.5 bg-white/[0.04] border border-white/10 rounded-xl mt-1">
          {items.map((item, i) => {
            const upperMatch = item.match(/^[IVXLCDM]+\./)
            const lowerMatch = !upperMatch
              ? item.match(/^\(?(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)/i)
              : null
            const number = upperMatch?.[0] || lowerMatch?.[0] || ''
            const content = upperMatch
              ? item.replace(/^[IVXLCDM]+\.\s*/, '')
              : item.replace(/^\(?(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)\s*/i, '')

            return (
              <div key={i} className="flex gap-2 text-sm leading-relaxed text-white/90">
                <span className="font-bold text-accent-400 min-w-[28px] shrink-0">
                  {number}
                </span>
                <span>{renderMathText(content, `rl-c-${i}`)}</span>
              </div>
            )
          })}
        </div>
      )}

      {footer.map((f, i) => (
        <p key={i} className="text-white/60 text-sm leading-relaxed">
          {renderMathText(f, `rl-f-${i}`)}
        </p>
      ))}
    </div>
  )
}

// ============================================================
// MAIN COMPONENT
// ============================================================

export default function QuestionText({ text, className = '' }) {
  if (!text) return null

  // Rich-text-authored bodies (QuestionEditor's RichTextEditor) contain
  // real HTML tags — render them directly (sanitized) instead of running
  // them through the plain-text heuristics below, which assume `text` is
  // just newline-separated prose and would otherwise mangle markup or,
  // worse, print raw tags to the student. Legacy plain-text questions
  // never match looksLikeHtml() and fall through unchanged.
  if (looksLikeHtml(text)) {
    return (
      <div
        className={`question-body-rendered leading-relaxed font-medium text-white/90 ${className}`}
        dangerouslySetInnerHTML={{ __html: sanitizeHtml(text) }}
      />
    )
  }

  // Global safety net: caps how many lines ANY question can render,
  // regardless of which sub-renderer (AssertionReason/MatchTable/
  // RomanList/plain-paragraph) below ends up handling it and regardless
  // of WHY the line count is huge. recoverFlattenedLineBreaks() (and its
  // own MAX_RECOVERED_LINES cap) only ever runs when the raw text has
  // ZERO newlines to begin with -- a question whose text already
  // contains many real newlines (e.g. badly garbled page-image OCR that
  // broke almost every word onto its own line) skips that function
  // entirely and none of the per-classification renderers below had any
  // limit of their own. That's the actual path that rendered thousands
  // of one-line paragraphs/rows for a single question and took the whole
  // tab down with it (all of this multiplied across every question on
  // the Papers review page, rendered at once, with no virtualization).
  const MAX_LINES = 150
  const rawLines = splitLines(recoverFlattenedLineBreaks(text))
  const lines = rawLines.length > MAX_LINES ? rawLines.slice(0, MAX_LINES) : rawLines
  if (rawLines.length > MAX_LINES) {
    lines.push(
      `\u26a0 This question had an unusually large number of lines (${rawLines.length}) -- showing the first ${MAX_LINES}. This almost certainly means the extraction/formatting for this question is broken; edit or re-parse it.`
    )
  }

  const hasAssertion = lines.some(line => ASSERTION_RE.test(line))
  const hasMatch = lines.some(line => MATCH_RE.test(line))
  const hasRoman = lines.some(line => isRomanLine(line))
  const isCode = isCodeQuestion(text)

  if (hasAssertion) {
    return (
      <div className={className}>
        <AssertionReason lines={lines} />
      </div>
    )
  }

  if (hasMatch) {
    return (
      <div className={className}>
        <MatchTable lines={lines} />
      </div>
    )
  }

  if (hasRoman) {
    return (
      <div className={className}>
        <RomanList lines={lines} />
      </div>
    )
  }

  if (isCode) {
    return (
      <div className={className}>
        <CodeQuestion text={text} />
      </div>
    )
  }

  return (
    <div className={`leading-[1.85] font-medium text-white/90 ${className}`}>
      {lines.map((line, i) => (
        <p key={i} className={i > 0 ? 'mt-3' : ''}>
          {renderMathText(line, `main-${i}`)}
        </p>
      ))}
    </div>
  )
}