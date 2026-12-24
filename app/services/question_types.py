"""Question-type validation and grading, centralized behind a small
registry so the Question Management module stays extensible.

To add a new question type later:
  1. Add it to QuestionType in app/models/quiz.py
  2. Write validate_<type>(data) and grade_<type>(question, given)
  3. Register both functions in VALIDATORS / GRADERS below

Nothing in routers/admin.py, routers/user.py, or routers/public.py needs to
change to support a new type — they all go through validate_question_data()
and score_attempt() in this file.
"""
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException

from app.models.quiz import Question


# ── Validation (used on create/update) ──────────────────────────────────────

# Types answered in free text and marked by a teacher / the AI, never automatically.
WRITTEN_TYPES = ("essay", "coding")


def _require_options(data, min_count: int = 2):
    if len(data.options) < min_count:
        raise HTTPException(400, f"At least {min_count} options are required")
    if any(not o.strip() for o in data.options):
        raise HTTPException(400, "Options cannot be empty")


def validate_multiple_choice(data):
    _require_options(data, 2)
    if data.correct_option is None or not (0 <= data.correct_option < len(data.options)):
        raise HTTPException(400, "correct_option must reference a valid option index")


def validate_true_false(data):
    # True/False questions always have exactly these two options,
    # regardless of what the client sent.
    data.options = ["True", "False"]
    if data.correct_option not in (0, 1):
        raise HTTPException(400, "correct_option must be 0 (True) or 1 (False)")


def validate_multiple_select(data):
    _require_options(data, 2)
    if not data.correct_options:
        raise HTTPException(400, "At least one correct option is required")
    if any(not (0 <= i < len(data.options)) for i in data.correct_options):
        raise HTTPException(400, "correct_options must reference valid option indices")
    data.correct_options = sorted(set(data.correct_options))


def validate_short_answer(data):
    if not data.expected_answers or any(not a.strip() for a in data.expected_answers):
        raise HTTPException(400, "At least one non-empty expected answer is required")


def validate_essay(data):
    # Free-text response, always manually graded — nothing to validate.
    return


def validate_coding(data):
    # Free-text / code response, marked by a teacher or the AI. Nothing to validate.
    return


def validate_matching(data):
    left = (data.matching_data or {}).get("left") or []
    right = (data.matching_data or {}).get("right") or []
    mapping = (data.matching_data or {}).get("correct_mapping") or {}
    if len(left) < 2 or len(right) < 2:
        raise HTTPException(400, "Matching needs at least 2 left items and 2 right options")
    if any(not str(item).strip() for item in left) or any(not str(item).strip() for item in right):
        raise HTTPException(400, "Matching items cannot be empty")
    if len(mapping) != len(left):
        raise HTTPException(400, "Every left item needs a correct mapping to a right option")
    for left_idx, right_idx in mapping.items():
        if not (str(left_idx).isdigit() and 0 <= int(left_idx) < len(left)):
            raise HTTPException(400, "correct_mapping keys must be valid left-item indices")
        if not (isinstance(right_idx, int) and 0 <= right_idx < len(right)):
            raise HTTPException(400, "correct_mapping values must be valid right-option indices")


VALIDATORS = {
    "multiple_choice": validate_multiple_choice,
    "true_false": validate_true_false,
    "multiple_select": validate_multiple_select,
    "short_answer": validate_short_answer,
    "essay": validate_essay,
    "coding": validate_coding,
    "matching": validate_matching,
}


def validate_negative_marks(data) -> None:
    if data.negative_marks is not None and data.negative_marks < 0:
        raise HTTPException(400, "Negative marks cannot be below zero")


def validate_timing_and_order(data) -> None:
    if data.points < 0:
        raise HTTPException(400, "Marks cannot be below zero")
    if data.order_index < 0:
        raise HTTPException(400, "Question order cannot be below zero")
    if data.time_limit_seconds is not None and data.time_limit_seconds <= 0:
        raise HTTPException(400, "Question time limit must be greater than zero")


def validate_question_data(data) -> None:
    """data is a QuestionCreate — validated (and, for true_false,
    normalized) in place. Raises HTTPException(400) on any problem."""
    validate_negative_marks(data)
    validate_timing_and_order(data)
    validator = VALIDATORS.get(data.question_type)
    if not validator:
        raise HTTPException(400, f"Unknown question type: {data.question_type}")
    validator(data)


# ── Grading (used at submit time) ───────────────────────────────────────────
# Each grader returns (is_correct, earned_points, autograded).
# autograded=False marks types (currently only essay) that need a human —
# score_attempt() below excludes those from the automatic percentage.

def grade_multiple_choice(question: Question, given: Any) -> Tuple[bool, float, bool]:
    answered = given is not None
    correct = answered and given == question.correct_option
    if correct:
        return True, question.points, True
    if answered:
        # Wrong, but actually attempted — apply negative marking (0 by
        # default, so this is a no-op unless the admin set one).
        return False, -float(getattr(question, "negative_marks", 0) or 0), True
    return False, 0.0, True


def grade_true_false(question: Question, given: Any) -> Tuple[bool, float, bool]:
    return grade_multiple_choice(question, given)


def grade_multiple_select(question: Question, given: Any) -> Tuple[bool, float, bool]:
    if not isinstance(given, list) or not given:
        return False, 0.0, True
    given_set = set(given)
    correct_set = set(question.correct_options or [])
    if given_set == correct_set:
        return True, question.points, True
    if question.partial_scoring and correct_set:
        right = len(given_set & correct_set)
        wrong = len(given_set - correct_set)
        fraction = max(0, right - wrong) / len(correct_set)
        return False, round(question.points * fraction, 2), True
    return False, -float(getattr(question, "negative_marks", 0) or 0), True


def grade_short_answer(question: Question, given: Any) -> Tuple[bool, float, bool]:
    if not isinstance(given, str) or not given.strip():
        return False, 0.0, True
    candidate = given if question.case_sensitive else given.strip().lower()
    for expected in (question.expected_answers or []):
        target = expected if question.case_sensitive else expected.strip().lower()
        if candidate == target:
            return True, question.points, True
    return False, -float(getattr(question, "negative_marks", 0) or 0), True


def grade_essay(question: Question, given: Any) -> Tuple[bool, float, bool]:
    # Always manual — never contributes to the automatic score.
    return False, 0.0, False


def grade_coding(question: Question, given: Any) -> Tuple[bool, float, bool]:
    # Written like an essay: never part of the automatic score.
    return False, 0.0, False


def grade_matching(question: Question, given: Any) -> Tuple[bool, float, bool]:

    print(question,given)
    mapping = (question.matching_data or {}).get("correct_mapping") or {}
    if not isinstance(given, dict) or not given or not mapping:
        return False, 0.0, True
    given_norm = {str(k): v for k, v in given.items()}
    mapping_norm = {str(k): v for k, v in mapping.items()}
    if given_norm == mapping_norm:
        return True, question.points, True
    return False, -float(getattr(question, "negative_marks", 0) or 0), True


GRADERS = {
    "multiple_choice": grade_multiple_choice,
    "true_false": grade_true_false,
    "multiple_select": grade_multiple_select,
    "short_answer": grade_short_answer,
    "essay": grade_essay,
    "coding": grade_coding,
    "matching": grade_matching,
}


def grade_question(question: Question, given: Any, ignore_negative: bool = False) -> Tuple[bool, float, bool]:
    """ignore_negative: when True, a wrong-but-attempted answer's negative
    penalty is zeroed out for this call only -- the question's own
    Question.negative_marks is left untouched, this only affects the
    points this one grading pass returns. Driven by the attempt's own
    QuizAttempt.scoring_mode (see app/models/quiz.py) -- a student's
    'practice mode, no negative marking' choice on a NEET-pattern quiz,
    for example, without altering the quiz/question configuration itself.
    """
    grader = GRADERS.get(question.question_type, grade_multiple_choice)
    is_correct, points, autograded = grader(question, given)
    if ignore_negative and points < 0:
        points = 0.0
    return is_correct, points, autograded


def compute_answer_status(questions, answers: Dict[int, Any], ignore_negative: bool = False, manual_grades: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Per-question review status -- "correct" / "partial" / "wrong" /
    "skipped" / "pending" -- keyed by question id (string, matching how
    answers/question_times are already serialized elsewhere).

    This exists so the student-facing review can show whether THEIR OWN
    answer was right without depending on Question.correct_option /
    correct_options / expected_answers / matching_data, which
    result_detail() (app/routers/user.py) strips to None/[]/{} whenever
    quiz.show_answers is False. Before this helper existed, the frontend
    computed correctness itself from those now-stripped fields (see
    gradeStatus() in QuestionAnswer.jsx) -- which meant every answer,
    including genuinely correct ones, rendered as "wrong" the moment an
    admin turned Show Correct Answers off. Grading here always uses the
    real (never-stripped) question data, so the status is correct
    regardless of what the response is allowed to reveal about answers.
    """
    status: Dict[str, str] = {}
    for q in questions:
        given = answers.get(q.id)
        if q.question_type in WRITTEN_TYPES:
            if given in (None, ""):
                status[str(q.id)] = "skipped"      # left blank: nothing to mark
            else:
                grade = (manual_grades or {}).get(str(q.id))
                if grade is None:
                    status[str(q.id)] = "pending"
                else:
                    earned, top = float(grade.get("points", 0)), float(q.points or 0)
                    status[str(q.id)] = "correct" if top and earned >= top else ("partial" if earned > 0 else "wrong")
            continue
        if given in (None, "", []):
            status[str(q.id)] = "skipped"
            continue
        is_correct, points, _ = grade_question(q, given, ignore_negative)
        if is_correct:
            status[str(q.id)] = "correct"
        elif points and float(points) > 0:
            status[str(q.id)] = "partial"
        else:
            status[str(q.id)] = "wrong"
    return status


def score_attempt(questions, answers: Dict[int, Any], ignore_negative: bool = False):
    """Grade every question in one pass.

    Returns a deterministic summary derived only from stored answers and
    question definitions. Essay questions are excluded from auto-final
    grading and are counted separately so they can remain in
    "grading_pending" until a teacher scores them.
    """
    summary = {
        "earned_points": 0.0,
        "max_points": 0.0,
        "correct_answers": 0,
        "incorrect_answers": 0,
        "partial_answers": 0,
        "unanswered_questions": 0,
        "essay_pending": 0,
        "gradable_questions": 0,
    }
    for q in questions:
        given = answers.get(q.id)
        is_correct, points, autograded = grade_question(q, given, ignore_negative)
        if not autograded:
            if given not in (None, ""):
                summary["essay_pending"] += 1
            continue
        summary["gradable_questions"] += 1
        summary["max_points"] += float(q.points or 0)
        summary["earned_points"] += float(points or 0)
        if given in (None, "", []):
            summary["unanswered_questions"] += 1
        elif is_correct:
            summary["correct_answers"] += 1
        elif points and float(points) > 0:
            summary["partial_answers"] += 1
        else:
            summary["incorrect_answers"] += 1
    # Individual wrong answers can carry negative points (see negative_marks
    # above), but the attempt's overall earned total is floored at zero —
    # a student's score never goes below 0% from negative marking alone.
    summary["earned_points"] = round(max(0.0, summary["earned_points"]), 2)
    return summary
