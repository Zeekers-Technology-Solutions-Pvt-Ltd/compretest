import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.services.risk_score import add_event_score, decay_score, risk_level


class RiskScoreTests(unittest.TestCase):
    def setUp(self):
        self.previous = os.environ.get("PROCTORING_SCORE_DECAY_PER_MINUTE")
        os.environ["PROCTORING_SCORE_DECAY_PER_MINUTE"] = "2"

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("PROCTORING_SCORE_DECAY_PER_MINUTE", None)
        else:
            os.environ["PROCTORING_SCORE_DECAY_PER_MINUTE"] = self.previous

    def test_score_decays_over_time(self):
        now = datetime.now()
        self.assertEqual(decay_score(20, now - timedelta(minutes=5), now), 10)

    def test_event_updates_score_and_level(self):
        now = datetime.now()
        session = SimpleNamespace(current_risk_score=10, last_score_at=now, risk_level="normal")
        add_event_score(session, "tab_switched", now)
        self.assertEqual(session.current_risk_score, 25)
        self.assertEqual(session.risk_level, "low")

    def test_risk_boundaries(self):
        self.assertEqual(risk_level(20), "normal")
        self.assertEqual(risk_level(21), "low")
        self.assertEqual(risk_level(41), "medium")
        self.assertEqual(risk_level(71), "high")
