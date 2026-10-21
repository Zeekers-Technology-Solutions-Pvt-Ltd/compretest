"""ExamPaperTemplate -- a stored "model question paper" for an exam type.

An admin uploads a sample/model paper (PDF or Word) for an exam -- e.g. a
CAT paper, a NEET paper, a TNPSC Group 2 Mains paper. The file is kept, its
text is extracted, and Gemini reads it to work out the paper's STRUCTURE:
duration, total marks, general instructions and the list of sections with
their question counts, marks per question, negative marking, question types
and topics. That structure (`structure` below) is what the "Exam Paper
Builder" later uses to generate a brand-new paper that follows the same
pattern -- see app/routers/paper_templates.py.

The structure is plain JSON so an admin can correct whatever the model got
wrong (or fill it in by hand if no Gemini key is configured). Shape:

    {
      "title": "CAT 2025 Pattern",
      "duration_minutes": 120,
      "total_marks": 198,
      "instructions": ["Each question carries 3 marks.", ...],
      "sections": [
        {
          "name": "Verbal Ability & Reading Comprehension",
          "subject": "VARC",
          "question_count": 24,
          "marks_per_question": 3,
          "negative_marks": 1,
          "question_types": ["multiple_choice", "short_answer"],
          "difficulty": "medium",
          "topics": ["Reading comprehension", "Para jumbles"],
          "instructions": "..."
        }
      ]
    }

status (plain string, same convention as the rest of the app):
    uploaded  -- file saved + text extracted, structure not analysed yet
                 (or analysis failed -- see error_message)
    analyzed  -- Gemini produced a usable structure
    failed    -- the file could not be read at all
"""
from sqlalchemy import Column, Integer, String, Text, JSON, ForeignKey, DateTime
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.quiz import now_ist


class ExamPaperTemplate(Base):
    __tablename__ = "exam_paper_templates"

    id = Column(Integer, primary_key=True, index=True)

    # Same owner/organization pair as Quiz/Question/ExamPaperSource so the
    # existing scope_owned() RBAC helper (app/services/rbac.py) works
    # unchanged.
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)

    # Admin-chosen label, e.g. "CAT 2025 official pattern".
    name = Column(String, nullable=False)

    # The uploaded file, kept so it can be re-analysed or downloaded again.
    original_filename = Column(String, nullable=True)
    file_path = Column(String, nullable=True)
    file_type = Column(String, nullable=True)   # "pdf" | "docx" | "txt"
    file_size = Column(Integer, nullable=True)  # bytes

    # Text pulled out of the file (PDF text layer / Word paragraphs+tables).
    extracted_text = Column(Text, nullable=True)

    # The analysed (and admin-editable) paper structure -- see module docstring.
    structure = Column(JSON, nullable=False, default=dict, server_default="{}")

    status = Column(String, nullable=False, default="uploaded", server_default="uploaded")
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, default=now_ist, nullable=False)
    updated_at = Column(DateTime, default=now_ist, onupdate=now_ist, nullable=False)

    owner = relationship("User")
    exam = relationship("Exam")
