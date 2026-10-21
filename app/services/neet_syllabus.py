"""Fixed NEET-UG chapter catalog + difficulty definitions for the Student AI
Practice feature (app/routers/student_ai.py).

Why a fixed catalog: students pick subject/chapter from this list instead of
typing free text, so nothing a student types is ever pasted into the Gemini
prompt (no prompt injection) and every generated question can be validated
against a known chapter name.

The chapter names follow the NCERT Class 11/12 units the NEET-UG syllabus is
built on. NEET's official syllabus is revised from time to time -- edit this
file when it changes; nothing else needs to.
"""
from typing import Dict, List, Optional

NEET_SYLLABUS: Dict[str, List[str]] = {
    "Physics": [
        "Physical World and Measurement",
        "Kinematics",
        "Laws of Motion",
        "Work, Energy and Power",
        "Rotational Motion",
        "Gravitation",
        "Properties of Solids and Liquids",
        "Thermodynamics",
        "Kinetic Theory of Gases",
        "Oscillations and Waves",
        "Electrostatics",
        "Current Electricity",
        "Magnetic Effects of Current and Magnetism",
        "Electromagnetic Induction and Alternating Currents",
        "Electromagnetic Waves",
        "Optics",
        "Dual Nature of Matter and Radiation",
        "Atoms and Nuclei",
        "Electronic Devices",
    ],
    "Chemistry": [
        "Some Basic Concepts of Chemistry",
        "Atomic Structure",
        "Chemical Bonding and Molecular Structure",
        "Chemical Thermodynamics",
        "Solutions",
        "Equilibrium",
        "Redox Reactions and Electrochemistry",
        "Chemical Kinetics",
        "Classification of Elements and Periodicity",
        "p-Block Elements",
        "d- and f-Block Elements",
        "Coordination Compounds",
        "Purification and Characterisation of Organic Compounds",
        "Some Basic Principles of Organic Chemistry",
        "Hydrocarbons",
        "Organic Compounds Containing Halogens",
        "Organic Compounds Containing Oxygen",
        "Organic Compounds Containing Nitrogen",
        "Principles Related to Practical Chemistry",
    ],
    "Botany": [
        "The Living World",
        "Biological Classification",
        "Plant Kingdom",
        "Morphology of Flowering Plants",
        "Anatomy of Flowering Plants",
        "Cell: The Unit of Life",
        "Cell Cycle and Cell Division",
        "Transport in Plants",
        "Mineral Nutrition",
        "Photosynthesis in Higher Plants",
        "Respiration in Plants",
        "Plant Growth and Development",
        "Sexual Reproduction in Flowering Plants",
        "Organisms and Populations",
        "Ecosystem",
        "Biodiversity and Conservation",
        "Microbes in Human Welfare",
        "Biotechnology: Principles and Processes",
        "Biotechnology and Its Applications",
    ],
    "Zoology": [
        "Animal Kingdom",
        "Structural Organisation in Animals",
        "Biomolecules",
        "Digestion and Absorption",
        "Breathing and Exchange of Gases",
        "Body Fluids and Circulation",
        "Excretory Products and Their Elimination",
        "Locomotion and Movement",
        "Neural Control and Coordination",
        "Chemical Coordination and Integration",
        "Human Reproduction",
        "Reproductive Health",
        "Principles of Inheritance and Variation",
        "Molecular Basis of Inheritance",
        "Evolution",
        "Human Health and Disease",
        "Strategies for Enhancement in Food Production",
        "Environmental Issues",
    ],
}

# What each level means -- shown to the student in GET /student/ai/options
# ("summary") and given to the model as its instructions ("prompt").
DIFFICULTY_GUIDE: Dict[str, Dict[str, str]] = {
    "easy": {
        "label": "Easy - basics from the syllabus",
        "summary": "Direct questions straight from the NCERT syllabus: facts, definitions and one-step formula use.",
        "prompt": (
            "Direct, basic question taken straight from the NCERT Class 11/12 syllabus: recall of a fact or "
            "definition, or a one-step direct application of a formula/concept. A student who has read "
            "NCERT once should be able to answer it. Set syllabus_status to 'in_syllabus'."
        ),
    },
    "medium": {
        "label": "Medium - basics, twisted",
        "summary": "Syllabus concepts asked in a switched/twisted way, like a real NEET paper: 'which is NOT correct', "
                   "statement-based, assertion-reason, or two-step problems.",
        "prompt": (
            "The same syllabus concepts, but twisted so the answer cannot be recalled by rote: rephrased or "
            "inverted (e.g. 'which is NOT correct'), Statement I / Statement II, Assertion-Reason, "
            "correct-combination style, or a two-step application. It must still be solvable using only "
            "NCERT concepts. Wrong options must be common misconceptions, not random. "
            "Set syllabus_status to 'in_syllabus'."
        ),
    },
    "hard": {
        "label": "Hard - toughest, may go beyond the syllabus",
        "summary": "The hardest tier: multi-concept, exceptions and edge cases, or extensions that go beyond the NCERT text. "
                   "Low chance of appearing in NEET, but great for top-rank practice.",
        "prompt": (
            "Among the hardest questions a NEET aspirant could meet: multi-concept, exception/edge-case, or an "
            "extension that goes beyond the NCERT text but can still be reasoned out logically from NCERT "
            "principles or closely adjacent topics. If answering needs ANY knowledge that is not in NCERT, set "
            "syllabus_status to 'beyond_syllabus' and name that extra knowledge in the explanation; otherwise "
            "set it to 'in_syllabus'. Never use obscure trivia -- it must be logically solvable."
        ),
    },
}


def canonical_subject(name: Optional[str]) -> Optional[str]:
    key = (name or "").strip().lower()
    for subject in NEET_SYLLABUS:
        if subject.lower() == key:
            return subject
    return None


def canonical_chapter(subject: str, name: Optional[str]) -> Optional[str]:
    key = (name or "").strip().lower()
    for chapter in NEET_SYLLABUS.get(subject, []):
        if chapter.lower() == key:
            return chapter
    return None
