"""Deterministic-parser tests for app/services/syllabus_parser.py, using
the exact C syllabus text from the feature request (Requirement 16).

Only the deterministic path is tested here (no network / GEMINI_API_KEY
required) -- parse_syllabus_with_ai() is a thin Gemini-backed refinement
layer on top of this and isn't exercised by CI.

These assertions deliberately check *shape* (unit count/titles, presence
of key concepts, no giant unsplit blobs, no meaningless single-word
fragments) rather than exact topic strings -- the spec is explicit that
the illustrative topic lists in the request are examples of expected
semantic extraction, not a hardcoding instruction, and the parser must
stay generic across subjects (Requirement 17), not tuned to this one
syllabus.
"""
import unittest

from app.services.syllabus_parser import (
    normalize_title,
    parse_syllabus_deterministic,
    validate_and_clean_units,
)

C_SYLLABUS = """
INTRODUCTION TO PROBLEM SOLVING AND C BASICS

Introduction to C Language: structure of the C program, application of C
Language (case studies) - data types - variables - operators and expressions -
input and output operations - control flow using if and else statements.

LOOPS, FUNCTIONS AND POINTERS

Looping and Control Statements: for, do, while, break, continue, switch
statements - Pointer Fundamentals - Pointer Declaration - Pointer operations
and arithmetic - C functions - Function Declaration vs Definition - Calling a
function - Function prototypes - Parameter Passing Techniques in Function:
Pass by value, Pass by pointer - Recursion.

ARRAYS AND STRING

Defining an array - Processing an array - Pointers and one-dimensional arrays -
Dynamic memory allocation in an array - Multidimensional Arrays - Passing
arrays to functions - Definition and Initialization of Strings - Reading and
Writing Strings - Processing Strings - Searching and Sorting of Strings.

USER DEFINED DATATYPES

Structures and Unions: Defining a Structure - Processing a Structure - C Typedef
- Unions.

FILE HANDLING IN C

Files - Opening and Closing a Data File - Reading and writing a data file -
Processing a data file (Move, Create) - Concept of binary files - Accessing
file data.
"""


def _all_topics(units):
    return [t for u in units for t in u["topics"]]


class SyllabusParserTests(unittest.TestCase):
    def setUp(self):
        self.units, self.warnings = parse_syllabus_deterministic(C_SYLLABUS)
        self.units, self.clean_warnings = validate_and_clean_units(self.units)

    # ── Requirement 1: unit structure ───────────────────────────────
    def test_detects_five_units(self):
        self.assertEqual(len(self.units), 5)

    def test_unit_titles_match_headings(self):
        titles = [u["title"] for u in self.units]
        self.assertEqual(titles, [
            "INTRODUCTION TO PROBLEM SOLVING AND C BASICS",
            "LOOPS, FUNCTIONS AND POINTERS",
            "ARRAYS AND STRING",
            "USER DEFINED DATATYPES",
            "FILE HANDLING IN C",
        ])

    def test_unit_numbers_sequential(self):
        self.assertEqual([u["unit_no"] for u in self.units], [1, 2, 3, 4, 5])

    # ── Requirement 2: real topic extraction, not one blob per unit ──
    def test_every_unit_has_multiple_topics(self):
        for u in self.units:
            self.assertGreater(
                len(u["topics"]), 1,
                f"Unit {u['unit_no']} ('{u['title']}') produced too few topics: {u['topics']}"
            )

    def test_does_not_produce_a_single_giant_topic_per_unit(self):
        # The old `.split('-')` behavior this replaces would make the
        # entire paragraph one topic -- assert no topic is anywhere near
        # that long anymore.
        for topic in _all_topics(self.units):
            self.assertLess(
                len(topic.split()), 15,
                f"Topic looks like an unsplit paragraph: {topic!r}"
            )

    # ── Requirement 5: no meaningless fragments ──────────────────────
    def test_no_bare_connector_word_topics(self):
        bad = {"and", "using", "of", "the", "a", "an", "with", "statements", "techniques"}
        for topic in _all_topics(self.units):
            self.assertNotIn(topic.strip().lower(), bad, f"Meaningless fragment leaked through: {topic!r}")

    # ── Semantic coverage: key concepts from each unit should survive ─
    def test_unit1_key_concepts_present(self):
        joined = " | ".join(self.units[0]["topics"]).lower()
        for concept in ["data types", "variables", "operators", "input", "output"]:
            self.assertIn(concept, joined)

    def test_unit2_key_concepts_present(self):
        joined = " | ".join(self.units[1]["topics"]).lower()
        for concept in ["pointer", "function", "recursion"]:
            self.assertIn(concept, joined)

    def test_unit3_key_concepts_present(self):
        joined = " | ".join(self.units[2]["topics"]).lower()
        for concept in ["array", "string"]:
            self.assertIn(concept, joined)

    def test_unit4_key_concepts_present(self):
        joined = " | ".join(self.units[3]["topics"]).lower()
        for concept in ["structure", "union", "typedef"]:
            self.assertIn(concept, joined)

    def test_unit5_key_concepts_present(self):
        joined = " | ".join(self.units[4]["topics"]).lower()
        for concept in ["file", "binary"]:
            self.assertIn(concept, joined)

    # ── Requirement 10: duplicate normalization ──────────────────────
    def test_normalize_title_collapses_case_and_whitespace(self):
        self.assertEqual(normalize_title("Data Types"), normalize_title("data types"))
        self.assertEqual(normalize_title("Data Types"), normalize_title("  Data   Types  "))

    def test_no_duplicate_topics_within_a_unit(self):
        for u in self.units:
            norms = [normalize_title(t) for t in u["topics"]]
            self.assertEqual(len(norms), len(set(norms)), f"Duplicate topics in unit {u['unit_no']}: {u['topics']}")


class SyllabusParserGenericSubjectTests(unittest.TestCase):
    """Requirement 17 -- the parser must not be C-specific."""

    def test_works_on_a_dbms_style_unit(self):
        text = """
        DATABASE FUNDAMENTALS

        Introduction to DBMS: data models, schemas and instances - Entity
        Relationship Model - ER Diagrams - Relational Model - Keys and
        Constraints - Normalization: 1NF, 2NF, 3NF, BCNF - SQL basics.
        """
        units, warnings = parse_syllabus_deterministic(text)
        units, _ = validate_and_clean_units(units)
        self.assertEqual(len(units), 1)
        self.assertGreater(len(units[0]["topics"]), 3)
        joined = " | ".join(units[0]["topics"]).lower()
        self.assertIn("dbms", joined)
        self.assertIn("normalization", joined)

    def test_explicit_unit_labels_are_recognized(self):
        text = """
        Unit 1: Mechanics
        Kinematics - Newton's laws of motion - Work, energy and power.

        Unit 2: Thermodynamics
        Laws of thermodynamics - Heat engines - Entropy.
        """
        units, _ = parse_syllabus_deterministic(text)
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0]["unit_no"], 1)
        self.assertEqual(units[1]["unit_no"], 2)
        self.assertIn("Mechanics", units[0]["title"])
        self.assertIn("Thermodynamics", units[1]["title"])


class ValidateAndCleanUnitsTests(unittest.TestCase):
    """Requirement 7 -- backend must not trust parser/AI output blindly."""

    def test_drops_empty_titles(self):
        units, warnings = validate_and_clean_units([
            {"unit_no": 1, "title": "", "topics": ["A"]},
            {"unit_no": 2, "title": "Real Unit", "topics": ["A"]},
        ])
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0]["title"], "Real Unit")
        self.assertTrue(any("empty title" in w for w in warnings))

    def test_renumbers_invalid_unit_no(self):
        units, warnings = validate_and_clean_units([
            {"unit_no": 0, "title": "Bad Numbering", "topics": []},
        ])
        self.assertEqual(units[0]["unit_no"], 1)
        self.assertTrue(any("invalid unit_no" in w for w in warnings))

    def test_deduplicates_and_resolves_unit_no_collisions(self):
        units, _ = validate_and_clean_units([
            {"unit_no": 1, "title": "Unit A", "topics": ["Data Types", "data types", " Data Types "]},
            {"unit_no": 1, "title": "Unit B", "topics": ["Loops"]},
        ])
        self.assertEqual(units[0]["topics"], ["Data Types"])
        self.assertEqual({u["unit_no"] for u in units}, {1, 2})

    def test_drops_meaningless_fragments(self):
        units, warnings = validate_and_clean_units([
            {"unit_no": 1, "title": "Unit A", "topics": ["and", "using", "Real Topic"]},
        ])
        self.assertEqual(units[0]["topics"], ["Real Topic"])
        self.assertEqual(len([w for w in warnings if "meaningless fragment" in w]), 2)


if __name__ == "__main__":
    unittest.main()
