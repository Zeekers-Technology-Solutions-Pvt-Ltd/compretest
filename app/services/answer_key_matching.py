"""Answer-key matching for previous-year paper ingestion.

Matches an official answer key (a "(subject, question_number) -> option
letter" mapping, e.g. transcribed by hand from an answer-key PDF/page)
against a paper's already-ingested draft Questions
(app/services/paper_persistence.py), so a verified correct answer can be
set with answer_source="official_key" -- the existing convention already
defined on Question.answer_source (app/models/quiz.py) but never set by
anything until now.

Deliberately separate from the OCR/extraction pipeline
(app/services/paper_extraction.py) and from paper_persistence.py itself
-- this module only ever reads Question rows already created by that
pipeline and updates two fields (correct_option, answer_source) plus a
tag; it does not create/delete Questions, does not touch
subject/chapter/text/options, and is never invoked automatically by
persist_parsed_paper (wiring it into that flow, or into a
POST /admin/papers/{id}/answer-key route, is a separate follow-up, not
built here).

Keyed by (subject, question_number), NOT bare question_number -- the
same scoping rule, and for exactly the same reason, as the duplicate
detection in app/services/paper_persistence.py::ExistingQuestionKeys. A
real mixed-subject paper (confirmed against the actual JEE Advanced 2025
Paper 1 combined booklet already fetched under EXAM_PAPER_STORAGE_PATH:
48 questions numbered Math 1-16, Physics 1-16, Chemistry 1-16) restarts
numbering in every subject, so a bare-number key would have written one
subject's answer onto all three subjects' same-numbered questions at
once -- silently asserting two wrong "official" answers for every one
correct one. Answer identity must be scoped to the subject exactly as
the paper's own numbering is.

Never asks an LLM (or anything else) to work out, solve, or guess an
answer -- see match_answer_key()'s docstring for the exact, deterministic
rules. A question is only ever marked answer_source="official_key" when
a real key entry for its exact (subject, question_number) was found, was
unambiguous, and named a real option for that specific question.
Everything else is left with correct_option=None (never invented) and is
flagged needs_review -- an unverified answer is exactly as much a reason
to review a paper-ingested question as a low-confidence OCR transcription
is (see the existing needs_review tag convention in
app/services/paper_persistence.py::build_question_kwargs).
"""
import logging
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import Question
from app.schemas.paper_extraction import ALLOWED_OPTION_KEYS

logger = logging.getLogger(__name__)

# (subject, question_number). subject is None when the question's own
# subject is unknown (Question.category is nullable, and
# validate_against_allowed() in app/schemas/paper_extraction.py
# deliberately nulls it rather than guessing when the model returned
# something outside the allowed list), or when a key entry simply didn't
# record one -- see _resolve_entry() for how a subject-less entry is
# matched without ever guessing which subject it meant.
QuestionKey = Tuple[Optional[str], int]


def _normalize_subject(subject: Optional[str]) -> Optional[str]:
    """Strips surrounding whitespace; an empty/blank subject becomes None
    ("not recorded"), never the empty string, so "" and None can't end up
    as two distinct keys for the same thing.

    Deliberately NOT case-folding or fuzzy-matching: the subject strings
    on Questions come from the closed ExamSubject list via
    validate_against_allowed(), which is itself exact-string for the
    documented reason that a near-miss ("physics" vs "Physics") is
    exactly the kind of silent substitution these rules exist to prevent.
    Matching here follows that same rule rather than quietly relaxing it.
    """
    subject = (subject or "").strip()
    return subject or None


@dataclass
class AnswerKeyEntry:
    """One line of a raw official answer key, e.g. "Physics Q.3 -> A".

    question_number is the paper's own 1-based numbering -- matches
    Question.order_index, which is where paper_persistence.py already
    stores a paper-ingested question's number (see build_question_kwargs).

    subject is which subject's numbering that question_number belongs to,
    matching Question.category (the existing subject-tagging convention
    -- see paper_persistence.py). Optional, because a single-subject
    paper's answer key usually doesn't repeat the subject on every line;
    left None it is matched by number alone, but ONLY when that number is
    unambiguous across the paper -- see _resolve_entry(). A key for a
    mixed-subject booklet must set it, or nothing will match.

    option is the letter label exactly as it appears on the key, using
    the same A-F convention as ExtractedOption.key
    (app/schemas/paper_extraction.py) -- never a numeric index, and never
    normalized/guessed here beyond a simple case/whitespace strip (see
    _option_letter_to_index).
    """
    question_number: int
    option: str
    subject: Optional[str] = None


@dataclass
class AnswerKeyMatch:
    """The resolved outcome for one (subject, question_number) after
    matching against the (possibly messy) raw answer key entries.

    matched=False always means correct_option is None -- this dataclass
    has no other way to represent "uncertain": either a real, unambiguous,
    in-range answer was found (matched=True), or nothing was set at all.
    `reason` is purely for logging/admin-facing diagnostics, never
    consulted for any decision.
    """
    question_number: int
    subject: Optional[str] = None
    correct_option: Optional[int] = None
    matched: bool = False
    reason: Optional[str] = None

    @property
    def key(self) -> QuestionKey:
        return (self.subject, self.question_number)


def _option_letter_to_index(option: str) -> Optional[int]:
    """"B" -> 1, "d" -> 3, etc. -- same A-F label convention already used
    for ExtractedOption.key. Returns None for anything that isn't
    exactly one of those letters once stripped/uppercased -- an empty
    string, a numeral, a multi-character value, or a letter outside A-F
    all come back None rather than a best-guess index.

    Note this is single-letter only by design: a real JEE Advanced paper
    also carries multiple-correct ("A, C"), integer ("105") and numeric-
    range ("[1.15 to 1.25]") answers, none of which this function (or
    Question.correct_option, a single int) can represent. Those come back
    None here and are left unmatched + needs_review rather than silently
    truncated to their first letter -- widening the answer architecture to
    hold them is a separate piece of work, not something to fake here.
    """
    letter = (option or "").strip().upper()
    if len(letter) != 1 or letter not in ALLOWED_OPTION_KEYS:
        return None
    return ord(letter) - ord("A")


def build_clean_answer_map(entries: Iterable[AnswerKeyEntry]) -> Dict[QuestionKey, str]:
    """Groups raw entries by (subject, question_number) and returns only
    the ones that appear exactly once.

    A key appearing more than once in the raw answer key -- even if every
    occurrence names the same option letter -- is dropped entirely rather
    than trusted: a repeated entry is most likely a transcription error,
    and this pipeline never guesses which occurrence (if any) is the real
    one. Those keys come back unmatched from match_answer_key() below,
    same as if the entry were simply absent from the key.

    Because the grouping key includes the subject, the same
    question_number appearing once under each of three subjects is three
    distinct, individually-valid entries -- not a triplicate.
    """
    seen: Dict[QuestionKey, List[str]] = {}
    for entry in entries:
        key = (_normalize_subject(entry.subject), entry.question_number)
        seen.setdefault(key, []).append(entry.option)

    return {key: options[0] for key, options in seen.items() if len(options) == 1}


def _resolve_entry(
    key: QuestionKey,
    clean_map: Dict[QuestionKey, str],
    raw_counts: Dict[QuestionKey, int],
    numbers_with_multiple_subjects: set,
) -> Tuple[Optional[str], Optional[str]]:
    """Finds the one answer-key option for `key`, or explains why there
    isn't one. Returns (option, reason) with exactly one of the two set.

    Two lookups, in order:
      1. An exact (subject, number) entry. This is the only path for a
         key whose subject is known on both sides.
      2. Failing that, a subject-less entry for the same number -- the
         single-subject-paper convenience described on AnswerKeyEntry.
         Allowed ONLY when that number belongs to exactly one subject
         across the whole paper; on a mixed booklet where Math 1,
         Physics 1 and Chemistry 1 all exist, a bare "1 -> B" names no
         one question and is refused rather than applied to a guess.
    """
    subject, number = key

    if raw_counts.get(key, 0) > 1:
        return None, "answer key has more than one entry for this question"

    option = clean_map.get(key)
    if option is not None:
        return option, None

    # No exact entry -- try a subject-less one for the same number.
    bare_key: QuestionKey = (None, number)
    if subject is not None:
        if raw_counts.get(bare_key, 0) > 1:
            return None, "answer key has more than one entry for this question number"
        bare_option = clean_map.get(bare_key)
        if bare_option is not None:
            if number in numbers_with_multiple_subjects:
                return None, (
                    "answer key entry for this question number records no subject, "
                    "and this paper numbers more than one subject from it"
                )
            return bare_option, None

    return None, "no answer key entry for this question"


def match_answer_key(
    question_option_counts: Dict[QuestionKey, int],
    entries: Iterable[AnswerKeyEntry],
) -> Dict[QuestionKey, AnswerKeyMatch]:
    """Matches a raw answer key against a paper's own (subject, question
    number) pairs.

    question_option_counts: {(subject, question_number): how many options
    that specific question actually has} -- always read from the paper's
    real extracted Questions (never assumed to be a fixed count like 4),
    used only to validate that a key's option letter is actually a real
    choice for that specific question.

    Returns exactly one AnswerKeyMatch per key in question_option_counts
    -- every paper question this function is asked about gets a result,
    matched or not, so a caller never has to guess why one was skipped.

    A question is matched (AnswerKeyMatch.matched=True) only when ALL of:
        1. exactly one key entry resolves to it (see _resolve_entry --
           an exact subject+number entry, or an unambiguous subject-less
           one)
        2. that entry's option is a real A-F letter label
        3. that letter's index is within range for the question's actual
           option count
    Any failure at any step leaves that question unmatched with a
    human-readable `reason` -- this function never invents, defaults, or
    guesses an answer; it only ever confirms one against real key data.
    Nothing here calls an LLM or any other inference -- it is a pure,
    deterministic lookup.
    """
    clean_map = build_clean_answer_map(entries)

    raw_counts: Dict[QuestionKey, int] = {}
    for entry in entries:
        key = (_normalize_subject(entry.subject), entry.question_number)
        raw_counts[key] = raw_counts.get(key, 0) + 1

    # Which question numbers are used by more than one subject in this
    # paper -- the exact situation that makes a subject-less key entry
    # unusable (see _resolve_entry).
    subjects_by_number: Dict[int, set] = {}
    for subject, number in question_option_counts:
        subjects_by_number.setdefault(number, set()).add(subject)
    numbers_with_multiple_subjects = {
        number for number, subjects in subjects_by_number.items() if len(subjects) > 1
    }

    results: Dict[QuestionKey, AnswerKeyMatch] = {}
    for key, option_count in question_option_counts.items():
        subject, number = key
        option, reason = _resolve_entry(
            key, clean_map, raw_counts, numbers_with_multiple_subjects
        )
        if option is None:
            results[key] = AnswerKeyMatch(
                question_number=number, subject=subject, reason=reason
            )
            continue

        index = _option_letter_to_index(option)
        if index is None:
            results[key] = AnswerKeyMatch(
                question_number=number,
                subject=subject,
                reason=f"answer key option {option!r} is not a valid A-F label",
            )
            continue

        if index >= option_count:
            results[key] = AnswerKeyMatch(
                question_number=number,
                subject=subject,
                reason=(
                    f"answer key option {option!r} is out of range for this "
                    f"question's {option_count} option(s)"
                ),
            )
            continue

        results[key] = AnswerKeyMatch(
            question_number=number,
            subject=subject,
            correct_option=index,
            matched=True,
        )

    return results


async def apply_answer_key_to_paper(
    db: AsyncSession,
    paper_id: int,
    entries: Iterable[AnswerKeyEntry],
) -> Dict[str, int]:
    """Loads every still-pending (status == "draft") Question already
    ingested for `paper_id` (see Question.paper_source_id) with a known
    question number (order_index > 0 -- see build_question_kwargs in
    app/services/paper_persistence.py, which uses 0 for "the parser
    couldn't tell") and applies match_answer_key() against them, keyed by
    (Question.category, Question.order_index), mutating each
    matched/unmatched Question in place:

    An already-approved question is excluded from the query entirely --
    not counted in `total`, not touched, not flagged -- same draft-only
    boundary as PUT/approve/reject in app/routers/paper_ingestion.py's
    review endpoints. Once a Super Admin has approved a question, that
    review is done; an answer key applied (or re-applied, e.g. after a
    transcription fix) afterwards must not silently overwrite an
    already-verified correct_option. Re-running the key after approving
    more questions is safe and expected -- it only ever reaches the
    draft ones still waiting.

        matched   -> correct_option = the matched index,
                     answer_source = "official_key"
        unmatched -> correct_option is left exactly as it already was
                     (never invented -- every paper-ingested question
                     starts with it None and nothing else in this
                     pipeline ever sets it), and a "needs_review" tag is
                     added if not already present, so an unverified
                     answer is never silently left off the review queue
                     just because its OCR/extraction confidence was high.

    A question with order_index == 0 (number unknown) is left completely
    untouched -- it can never be matched against a numbered key entry,
    and this function does not invent a fallback for it either.

    If two or more questions somehow share the same (subject, number) --
    which duplicate detection should already prevent within a paper, but
    which is not guaranteed for rows whose subject came back null -- none
    of them is matched; they are all flagged needs_review instead, since
    writing one key entry's answer onto several distinct questions is the
    precise failure this whole module is scoped to avoid.

    Commit-free, same contract as persist_parsed_paper() in
    app/services/paper_persistence.py -- the caller commits.

    Never calls an LLM or any other inference -- purely a lookup against
    caller-supplied key entries.
    """
    questions = (
        await db.execute(
            select(Question).where(
                Question.paper_source_id == paper_id,
                Question.order_index > 0,
                Question.status == "draft",
            )
        )
    ).scalars().all()

    questions_by_key: Dict[QuestionKey, List[Question]] = {}
    for question in questions:
        key = (_normalize_subject(question.category), question.order_index)
        questions_by_key.setdefault(key, []).append(question)

    option_counts = {
        key: len(rows[0].options or [])
        for key, rows in questions_by_key.items()
        if len(rows) == 1
    }
    matches = match_answer_key(option_counts, entries)

    matched_count = 0
    unmatched_count = 0
    for key, rows in questions_by_key.items():
        match = matches.get(key)

        if len(rows) > 1:
            reason = "more than one question in this paper shares this subject and number"
        elif match is None:
            continue
        elif match.matched:
            rows[0].correct_option = match.correct_option
            rows[0].answer_source = "official_key"
            matched_count += 1
            continue
        else:
            reason = match.reason

        for question in rows:
            if "needs_review" not in (question.tags or []):
                question.tags = list(question.tags or []) + ["needs_review"]
            unmatched_count += 1
            logger.debug(
                "Paper %s question %s #%s not matched to answer key: %s",
                paper_id, key[0], key[1], reason,
            )

    return {"matched": matched_count, "unmatched": unmatched_count, "total": len(questions)}
