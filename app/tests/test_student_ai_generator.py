import random

import pytest

from app.services.student_ai_generator import (
    BEYOND_SYLLABUS_CAP,
    MIN_ANSWER_CONFIDENCE,
    _RawQuestion,
    calibrate_likelihood,
    clean_raw,
    likelihood_label,
    shuffle_options,
)

CHAPTERS = ["Kinematics", "Laws of Motion"]


def raw(**over):
    base = dict(
        chapter="Kinematics",
        question_text="A body starts from rest with constant acceleration. Which graph is a straight line?",
        options=["v-t", "x-t", "a-t", "none"],
        correct_option_index=0,
        explanation="Velocity grows linearly with time under constant acceleration.",
        exam_likelihood=80,
        answer_confidence=90,
        syllabus_status="in_syllabus",
    )
    base.update(over)
    return _RawQuestion(**base)


def test_clean_raw_accepts_good_question():
    item = clean_raw(raw(), CHAPTERS, "easy")
    assert item["chapter"] == "Kinematics"
    assert item["correct_option"] == 0
    assert item["syllabus_status"] == "in_syllabus"


def test_clean_raw_strips_option_letters():
    item = clean_raw(raw(options=["(A) v-t", "B. x-t", "c) a-t", "D: none"]), CHAPTERS, "easy")
    assert item["options"] == ["v-t", "x-t", "a-t", "none"]


@pytest.mark.parametrize("override", [
    dict(options=["a", "b", "c"]),                       # 3 options
    dict(options=["a", "a", "b", "c"]),                  # duplicate options
    dict(correct_option_index=4),                        # key out of range
    dict(correct_option_index=None),
    dict(explanation=""),
    dict(question_text="short"),
    dict(chapter="Optics"),                              # not requested, several allowed
    dict(answer_confidence=MIN_ANSWER_CONFIDENCE - 1),   # unsure answer key
    dict(syllabus_status="beyond_syllabus"),             # only allowed for hard
])
def test_clean_raw_rejects_bad_questions(override):
    with pytest.raises(ValueError):
        clean_raw(raw(**override), CHAPTERS, "easy")


def test_hard_can_be_beyond_syllabus():
    item = clean_raw(raw(syllabus_status="beyond_syllabus"), CHAPTERS, "hard")
    assert item["syllabus_status"] == "beyond_syllabus"


def test_single_chapter_request_fills_in_chapter():
    item = clean_raw(raw(chapter="whatever"), ["Kinematics"], "easy")
    assert item["chapter"] == "Kinematics"


def test_likelihood_is_clamped_per_difficulty():
    assert calibrate_likelihood(99, "hard", "in_syllabus", None) == (45, "model_only")
    assert calibrate_likelihood(1, "easy", "in_syllabus", None) == (50, "model_only")
    assert calibrate_likelihood(None, "medium", "in_syllabus", None) == (50, "model_only")


def test_beyond_syllabus_is_capped_low():
    value, _ = calibrate_likelihood(90, "hard", "beyond_syllabus", None)
    assert value == BEYOND_SYLLABUS_CAP


def test_pyq_history_is_blended_in():
    value, basis = calibrate_likelihood(60, "medium", "in_syllabus", 100)
    assert basis == "model+pyq_history"
    assert value == round(0.7 * 60 + 0.3 * 100)  # 72


def test_pyq_blend_never_breaks_the_beyond_syllabus_cap():
    value, _ = calibrate_likelihood(20, "hard", "beyond_syllabus", 100)
    assert value <= BEYOND_SYLLABUS_CAP


def test_labels():
    assert likelihood_label(80) == "High"
    assert likelihood_label(50) == "Medium"
    assert likelihood_label(10) == "Low"


def test_shuffle_keeps_the_correct_answer_text():
    for seed in range(20):
        item = {"options": ["w", "x", "y", "z"], "correct_option": 2}
        shuffle_options(item, random.Random(seed))
        assert item["options"][item["correct_option"]] == "y"
        assert sorted(item["options"]) == ["w", "x", "y", "z"]
