import unittest

from fastapi import HTTPException

from app.routers.admin import _matches_image_signature
from app.schemas.quiz import QuestionCreate
from app.services.question_types import validate_question_data


class QuestionCustomizationTests(unittest.TestCase):
    def test_valid_per_question_configuration(self):
        data = QuestionCreate(
            text="What is 2 + 2?",
            options=["3", "4"],
            correct_option=1,
            points=2,
            negative_marks=0.5,
            order_index=3,
            time_limit_seconds=20,
        )
        validate_question_data(data)

    def test_rejects_invalid_question_timing_and_negative_marks(self):
        for field, value in (("negative_marks", -1), ("time_limit_seconds", 0), ("order_index", -1)):
            with self.subTest(field=field):
                data = QuestionCreate(
                    text="Question",
                    options=["A", "B"],
                    correct_option=0,
                    **{field: value},
                )
                with self.assertRaises(HTTPException):
                    validate_question_data(data)

    def test_image_signatures_must_match_declared_type(self):
        self.assertTrue(_matches_image_signature(b"\x89PNG\r\n\x1a\nrest", "image/png"))
        self.assertTrue(_matches_image_signature(b"RIFFxxxxWEBPpayload", "image/webp"))
        self.assertFalse(_matches_image_signature(b"#!/bin/sh", "image/png"))
        self.assertFalse(_matches_image_signature(b"GIF89a", "image/jpeg"))


if __name__ == "__main__":
    unittest.main()
