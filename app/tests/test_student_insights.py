import unittest

from app.services.student_insights import QRecord, SubjectResolver, analyze


def _rec(subject, chapter, status, difficulty="medium", seconds=30, points=None, attempt_id=1):
    if points is None:
        points = {"correct": 4.0, "partial": 2.0, "wrong": -1.0, "skipped": 0.0}[status]
    return QRecord(
        attempt_id=attempt_id,
        subject=subject,
        chapter=chapter,
        subtopic=None,
        difficulty=difficulty,
        status=status,
        points=points,
        max_points=4.0,
        seconds=seconds,
    )


class SubjectResolverTests(unittest.TestCase):
    def setUp(self):
        self.resolver = SubjectResolver(["Physics", "Chemistry", "Biology"])

    def test_resolves_from_explicit_subject_tag(self):
        subject = self.resolver.resolve(
            category="Some Chapter", topic=None, tags=["subject:physics"], quiz_subject=None
        )
        self.assertEqual(subject, "Physics")

    def test_resolves_neet_chapter_to_subject_family(self):
        # "Thermodynamics" isn't itself a subject name, but is a known
        # NEET chemistry chapter -> should resolve via _chapter_family.
        subject = self.resolver.resolve(
            category="Chemical Thermodynamics", topic=None, tags=[], quiz_subject=None
        )
        self.assertEqual(subject, "Chemistry")

    def test_botany_and_zoology_both_map_to_biology(self):
        botany = self.resolver.resolve(category="Photosynthesis", topic=None, tags=[], quiz_subject=None)
        zoology = self.resolver.resolve(category="Human Reproduction", topic=None, tags=[], quiz_subject=None)
        self.assertEqual(botany, "Biology")
        self.assertEqual(zoology, "Biology")

    def test_unresolvable_falls_back_to_unclassified(self):
        subject = self.resolver.resolve(category="Totally Unknown Topic", topic=None, tags=[], quiz_subject=None)
        self.assertEqual(subject, "Unclassified")


class AnalyzeTests(unittest.TestCase):
    def test_weak_subject_is_flagged_and_ranked_first(self):
        records = (
            [_rec("Physics", "Kinematics", "wrong") for _ in range(8)]
            + [_rec("Physics", "Kinematics", "correct") for _ in range(2)]
            + [_rec("Chemistry", "Mole Concept", "correct") for _ in range(9)]
            + [_rec("Chemistry", "Mole Concept", "wrong") for _ in range(1)]
        )
        result = analyze(records, attempts=[], subject_names=["Physics", "Chemistry"])

        physics = next(s for s in result["subjects"] if s["name"] == "Physics")
        chemistry = next(s for s in result["subjects"] if s["name"] == "Chemistry")
        self.assertEqual(physics["status"], "weak")
        self.assertEqual(chemistry["status"], "strong")
        # weak subjects sort ahead of strong ones
        self.assertEqual(result["subjects"][0]["name"], "Physics")
        self.assertTrue(any("Weak subjects" in msg for msg in result["insights"]))

    def test_heavily_skipped_chapter_is_avoided_not_just_weak(self):
        records = [_rec("Physics", "Modern Physics", "skipped") for _ in range(9)] + [
            _rec("Physics", "Modern Physics", "wrong")
        ]
        result = analyze(records, attempts=[], subject_names=["Physics"])
        chapter = result["chapters"][0]
        self.assertEqual(chapter["status"], "avoided")
        self.assertIn(chapter, result["weak_chapters"])

    def test_uncovered_subject_is_reported(self):
        records = [_rec("Physics", "Kinematics", "correct") for _ in range(5)]
        result = analyze(records, attempts=[], subject_names=["Physics", "Biology"])
        self.assertIn("Biology", result["uncovered_subjects"])

    def test_trend_delta_reflects_improvement(self):
        attempts = [
            {"attempt_id": 1, "quiz_title": "Mock 1", "submitted_at": None, "percentage": 40.0},
            {"attempt_id": 2, "quiz_title": "Mock 2", "submitted_at": None, "percentage": 45.0},
            {"attempt_id": 3, "quiz_title": "Mock 3", "submitted_at": None, "percentage": 70.0},
        ]
        records = [
            _rec("Physics", "Kinematics", "correct", attempt_id=aid)
            for aid in (1, 2, 3)
        ]
        result = analyze(records, attempts=attempts, subject_names=["Physics"])
        self.assertIsNotNone(result["overall"]["trend_delta"])
        self.assertGreater(result["overall"]["trend_delta"], 0)


if __name__ == "__main__":
    unittest.main()
