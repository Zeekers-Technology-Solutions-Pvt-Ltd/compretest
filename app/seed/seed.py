# app/seed.py

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import asyncio
import selectors
from sqlalchemy import select

from app.database import AsyncSessionLocal

# Change this import if your models are in another file
from app.models import (
    User,
    Quiz,
    Question,
    QuizQuestion,
    Group,
    GroupMember,
    TestAssignment,
    DifficultyLevel,
)


IST = ZoneInfo("Asia/Kolkata")


def now_ist_naive():
    return datetime.now(IST).replace(tzinfo=None)


# ============================================================
# PASSWORD HASH
# ============================================================

def get_password_hash(password: str) -> str:
    """
    If your project already has a password hashing function,
    import and use that instead.
    """

    from passlib.context import CryptContext

    pwd_context = CryptContext(
        schemes=["bcrypt"],
        deprecated="auto",
    )

    return pwd_context.hash(password)


# ============================================================
# USERS
# ============================================================

async def seed_users(session):

    users_data = [
        {
            "name": "Admin User",
            "username": "admin",
            "email": "admin@example.com",
            "password": "Admin@123",
            "is_admin": True,
        },
        {
            "name": "John Teacher",
            "username": "teacher",
            "email": "teacher@example.com",
            "password": "Teacher@123",
            "is_admin": False,
        },
        {
            "name": "Arun Kumar",
            "username": "student1",
            "email": "student1@example.com",
            "password": "Student@123",
            "is_admin": False,
        },
        {
            "name": "Priya Devi",
            "username": "student2",
            "email": "student2@example.com",
            "password": "Student@123",
            "is_admin": False,
        },
        {
            "name": "Rahul Kumar",
            "username": "student3",
            "email": "student3@example.com",
            "password": "Student@123",
            "is_admin": False,
        },
    ]

    users = {}

    for data in users_data:

        result = await session.execute(
            select(User).where(User.username == data["username"])
        )

        user = result.scalar_one_or_none()

        if not user:

            user = User(
                name=data["name"],
                username=data["username"],
                email=data["email"],
                hashed_password=get_password_hash(data["password"]),
                is_admin=data["is_admin"],
            )

            session.add(user)
            await session.flush()

        users[data["username"]] = user

    return users


# ============================================================
# QUIZZES
# ============================================================

async def seed_quizzes(session):

    quizzes_data = [
        {
            "title": "Python Basics",
            "description": "Basic Python programming test",
            "difficulty": DifficultyLevel.easy,
            "subject": "Programming",
            "topic": "Python",
        },
        {
            "title": "Database Fundamentals",
            "description": "Basic SQL and database concepts",
            "difficulty": DifficultyLevel.medium,
            "subject": "Database",
            "topic": "SQL",
        },
        {
            "title": "Mock Test 1",
            "description": "Mixed practice test covering quantitative aptitude, logical reasoning, verbal ability, and general awareness -- open to everyone.",
            "difficulty": DifficultyLevel.medium,
            "subject": "General Aptitude",
            "topic": "Mixed",
            # Minimal friction: no camera/fullscreen required, tab switches
            # are logged but never auto-submit -- see PRESETS["easy"] in
            # app/services/proctoring_config.py.
            "security_settings": {"proctoring_mode": "easy"},
        },
        {
            "title": "Mock Test 2",
            "description": "Mixed practice test covering quantitative aptitude, logical reasoning, verbal ability, and general awareness -- open to everyone.",
            "difficulty": DifficultyLevel.medium,
            "subject": "General Aptitude",
            "topic": "Mixed",
            # Full integrity checks: camera + fullscreen required, face
            # identity match, multi-monitor/multi-face/object detection all
            # on -- see PRESETS["strict"] in app/services/proctoring_config.py.
            "security_settings": {"proctoring_mode": "strict"},
        },
        {
            "title": "Mock Test 3",
            "description": "Mixed practice test covering quantitative aptitude, logical reasoning, verbal ability, and general awareness -- open to everyone.",
            "difficulty": DifficultyLevel.medium,
            "subject": "General Aptitude",
            "topic": "Mixed",
            "security_settings": {},
        },
    ]

    quizzes = {}

    for data in quizzes_data:

        result = await session.execute(
            select(Quiz).where(Quiz.title == data["title"])
        )

        quiz = result.scalar_one_or_none()

        if not quiz:

            quiz = Quiz(
                title=data["title"],
                description=data["description"],
                difficulty=data["difficulty"],
                subject=data["subject"],
                topic=data["topic"],
                quiz_type="scheduled",
                audience="all",
                is_active=True,
                instructions="Answer all questions carefully.",
                duration_minutes=30,
                status="ready",
                passing_percentage=50,
                max_attempts=2,
                allow_retakes=True,
                randomize_questions=False,
                randomize_answers=False,
                show_results=True,
                show_answers=False,
                instant_feedback=False,
                allow_navigation=True,
                allow_bookmarking=True,
                allow_question_review=True,
                security_settings=data.get("security_settings", {}),
                timezone="Asia/Kolkata",
                scoring_mode="fixed",
                time_bonus=0,
                time_penalty=0,
                show_explanations=True,
                show_leaderboard=False,
                join_policy="open",
                is_public=False,
            )

            session.add(quiz)
            await session.flush()

        else:

            # Quiz already exists from a previous seed run -- still apply
            # an explicit proctoring override if this entry specifies one,
            # so re-running the seed after adding "security_settings" here
            # actually updates Mock Test 1/2 instead of leaving them as
            # whatever they were created with.
            if "security_settings" in data and data["security_settings"] and quiz.security_settings != data["security_settings"]:
                quiz.security_settings = data["security_settings"]
                session.add(quiz)
                await session.flush()

        quizzes[data["title"]] = quiz

    return quizzes


# ============================================================
# QUESTIONS
# ============================================================

async def seed_questions(session, quizzes):

    questions_data = [

        # -------------------------------
        # PYTHON
        # -------------------------------

        {
            "quiz": quizzes["Python Basics"],
            "text": "Which keyword is used to define a function in Python?",
            "options": [
                "function",
                "def",
                "func",
                "define",
            ],
            "correct_option": 1,
            "explanation": "The def keyword is used to define a function in Python.",
            "category": "Python Basics",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Python Basics"],
            "text": "Which of the following is a Python list?",
            "options": [
                "[1, 2, 3]",
                "(1, 2, 3)",
                "{1, 2, 3}",
                "<1, 2, 3>",
            ],
            "correct_option": 0,
            "explanation": "Square brackets are used to create a Python list.",
            "category": "Python Data Types",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Python Basics"],
            "text": "Which function is used to get the length of a list?",
            "options": [
                "size()",
                "length()",
                "len()",
                "count()",
            ],
            "correct_option": 2,
            "explanation": "The len() function returns the number of items.",
            "category": "Python Functions",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Python Basics"],
            "text": "What is the output of 2 + 3 * 4?",
            "options": [
                "20",
                "14",
                "24",
                "9",
            ],
            "correct_option": 1,
            "explanation": "Multiplication is performed before addition.",
            "category": "Python Operators",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Python Basics"],
            "text": "Which symbol is used for a single-line comment in Python?",
            "options": [
                "//",
                "/*",
                "#",
                "--",
            ],
            "correct_option": 2,
            "explanation": "Python uses # for single-line comments.",
            "category": "Python Basics",
            "difficulty": "easy",
        },

        # -------------------------------
        # DATABASE
        # -------------------------------

        {
            "quiz": quizzes["Database Fundamentals"],
            "text": "Which SQL command is used to retrieve data?",
            "options": [
                "GET",
                "SELECT",
                "FETCH",
                "READ",
            ],
            "correct_option": 1,
            "explanation": "SELECT is used to retrieve records from a database.",
            "category": "SQL Basics",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Database Fundamentals"],
            "text": "Which SQL command is used to add a new row?",
            "options": [
                "ADD",
                "INSERT",
                "CREATE",
                "UPDATE",
            ],
            "correct_option": 1,
            "explanation": "INSERT INTO is used to add new records.",
            "category": "SQL Basics",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Database Fundamentals"],
            "text": "Which key uniquely identifies a row?",
            "options": [
                "Foreign Key",
                "Primary Key",
                "Candidate Key",
                "Index Key",
            ],
            "correct_option": 1,
            "explanation": "A primary key uniquely identifies each row.",
            "category": "Database Concepts",
            "difficulty": "easy",
        },

        {
            "quiz": quizzes["Database Fundamentals"],
            "text": "Which SQL command modifies existing records?",
            "options": [
                "CHANGE",
                "MODIFY",
                "UPDATE",
                "ALTER",
            ],
            "correct_option": 2,
            "explanation": "UPDATE changes existing records.",
            "category": "SQL Commands",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Database Fundamentals"],
            "text": "Which SQL command removes records from a table?",
            "options": [
                "REMOVE",
                "DELETE",
                "DROP",
                "CLEAR",
            ],
            "correct_option": 1,
            "explanation": "DELETE removes rows from a table.",
            "category": "SQL Commands",
            "difficulty": "medium",
        },

        # -------------------------------
        # MOCK TEST 1 (mixed categories -- not subject-wise)
        # -------------------------------

        {
            "quiz": quizzes["Mock Test 1"],
            "text": "A train travels 180 km in 3 hours. What is its average speed?",
            "options": [
                "45 km/h",
                "60 km/h",
                "50 km/h",
                "55 km/h",
            ],
            "correct_option": 1,
            "explanation": "Speed = Distance / Time = 180 / 3 = 60 km/h.",
            "category": "Quantitative Aptitude",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 1"],
            "text": "All roses are flowers. Some flowers fade quickly. Which conclusion is valid?",
            "options": [
                "All roses fade quickly",
                "Some roses may fade quickly",
                "No roses fade quickly",
                "All flowers are roses",
            ],
            "correct_option": 1,
            "explanation": "Since some flowers fade quickly and all roses are flowers, it's only possible (not certain) that some roses fade quickly.",
            "category": "Logical Reasoning",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 1"],
            "text": "Choose the word most nearly opposite in meaning to 'ABUNDANT'.",
            "options": [
                "Plentiful",
                "Scarce",
                "Generous",
                "Ample",
            ],
            "correct_option": 1,
            "explanation": "'Scarce' means insufficient in quantity, the opposite of 'abundant'.",
            "category": "Verbal Ability",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 1"],
            "text": "Which is the largest planet in our solar system?",
            "options": [
                "Earth",
                "Saturn",
                "Jupiter",
                "Neptune",
            ],
            "correct_option": 2,
            "explanation": "Jupiter is the largest planet in the solar system.",
            "category": "General Awareness",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 1"],
            "text": "A shopkeeper marks an item 25% above cost price and gives a 10% discount. What is his profit percentage?",
            "options": [
                "10%",
                "12.5%",
                "15%",
                "20%",
            ],
            "correct_option": 1,
            "explanation": "Selling price = 1.25 x 0.9 x CP = 1.125 x CP, i.e. 12.5% profit.",
            "category": "Quantitative Aptitude",
            "difficulty": "medium",
        },

        # -------------------------------
        # MOCK TEST 2 (mixed categories -- not subject-wise)
        # -------------------------------

        {
            "quiz": quizzes["Mock Test 2"],
            "text": "What is 15% of 240?",
            "options": [
                "24",
                "30",
                "36",
                "40",
            ],
            "correct_option": 2,
            "explanation": "15% of 240 = 0.15 x 240 = 36.",
            "category": "Quantitative Aptitude",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 2"],
            "text": "Find the odd one out: Apple, Banana, Carrot, Mango",
            "options": [
                "Apple",
                "Banana",
                "Carrot",
                "Mango",
            ],
            "correct_option": 2,
            "explanation": "Carrot is a vegetable; the rest are fruits.",
            "category": "Logical Reasoning",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 2"],
            "text": "Choose the correctly spelled word.",
            "options": [
                "Occassion",
                "Occasion",
                "Ocasion",
                "Occassionn",
            ],
            "correct_option": 1,
            "explanation": "'Occasion' is the correct spelling.",
            "category": "Verbal Ability",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 2"],
            "text": "Who is known as the Father of the Indian Constitution?",
            "options": [
                "Mahatma Gandhi",
                "Jawaharlal Nehru",
                "B. R. Ambedkar",
                "Sardar Patel",
            ],
            "correct_option": 2,
            "explanation": "Dr. B. R. Ambedkar chaired the Drafting Committee of the Indian Constitution.",
            "category": "General Awareness",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 2"],
            "text": "What is the next number in the series: 2, 6, 12, 20, 30, ?",
            "options": [
                "40",
                "42",
                "44",
                "36",
            ],
            "correct_option": 1,
            "explanation": "Differences increase by 2 each time (4, 6, 8, 10, 12): 30 + 12 = 42.",
            "category": "Quantitative Aptitude",
            "difficulty": "medium",
        },

        # -------------------------------
        # MOCK TEST 3 (mixed categories -- not subject-wise)
        # -------------------------------

        {
            "quiz": quizzes["Mock Test 3"],
            "text": "If the ratio of two numbers is 3:5 and their sum is 64, what is the smaller number?",
            "options": [
                "20",
                "24",
                "28",
                "32",
            ],
            "correct_option": 1,
            "explanation": "3 parts + 5 parts = 8 parts = 64, so 1 part = 8; smaller number = 3 x 8 = 24.",
            "category": "Quantitative Aptitude",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 3"],
            "text": "If MONDAY is coded as NPOEBZ, how is FRIDAY coded?",
            "options": [
                "GSJEBZ",
                "GSJDBZ",
                "GSJEAZ",
                "FSJEBZ",
            ],
            "correct_option": 0,
            "explanation": "Each letter is shifted forward by 1: F->G, R->S, I->J, D->E, A->B, Y->Z = GSJEBZ.",
            "category": "Logical Reasoning",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 3"],
            "text": "A is taller than B. C is shorter than A but taller than B. Who is the shortest?",
            "options": [
                "A",
                "B",
                "C",
                "Cannot be determined",
            ],
            "correct_option": 1,
            "explanation": "Order from tallest to shortest: A, C, B -- so B is the shortest.",
            "category": "Logical Reasoning",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 3"],
            "text": "Select the synonym of 'METICULOUS'.",
            "options": [
                "Careless",
                "Careful",
                "Casual",
                "Reckless",
            ],
            "correct_option": 1,
            "explanation": "'Meticulous' means showing great attention to detail, i.e. careful.",
            "category": "Verbal Ability",
            "difficulty": "medium",
        },

        {
            "quiz": quizzes["Mock Test 3"],
            "text": "Which gas do plants primarily absorb from the atmosphere for photosynthesis?",
            "options": [
                "Oxygen",
                "Nitrogen",
                "Carbon dioxide",
                "Hydrogen",
            ],
            "correct_option": 2,
            "explanation": "Plants absorb carbon dioxide during photosynthesis to produce glucose and oxygen.",
            "category": "General Awareness",
            "difficulty": "medium",
        },
    ]

    questions = []

    for index, data in enumerate(questions_data, start=1):

        question = Question(
            quiz_id=data["quiz"].id,
            text=data["text"],
            options=data["options"],
            correct_option=data["correct_option"],
            explanation=data["explanation"],
            question_type="multiple_choice",
            points=1,
            tags=[],
            expected_answers=[],
            case_sensitive=False,
            correct_feedback="Correct answer!",
            incorrect_feedback="Please review this topic.",
            category=data["category"],
            difficulty=data["difficulty"],
            is_active=True,
            correct_options=[],
            partial_scoring=False,
            matching_data={},
            year="2026",
            negative_marks=0,
            image_url=None,
            option_images=[],
            order_index=index,
            time_limit_seconds=None,
        )

        session.add(question)
        await session.flush()

        questions.append(question)

    return questions


# ============================================================
# QUIZ QUESTIONS
# ============================================================

async def seed_quiz_questions(session, questions):

    for question in questions:

        result = await session.execute(
            select(QuizQuestion).where(
                QuizQuestion.quiz_id == question.quiz_id,
                QuizQuestion.question_id == question.id,
            )
        )

        existing = result.scalar_one_or_none()

        if not existing:

            quiz_question = QuizQuestion(
                quiz_id=question.quiz_id,
                question_id=question.id,
                order_index=question.order_index,
            )

            session.add(quiz_question)


# ============================================================
# GROUP
# ============================================================

async def seed_group(session, users):

    teacher = users["teacher"]

    result = await session.execute(
        select(Group).where(
            Group.name == "Python Batch 2026"
        )
    )

    group = result.scalar_one_or_none()

    if not group:

        group = Group(
            owner_id=teacher.id,
            name="Python Batch 2026",
            description="Students learning Python programming",
            invitation_enabled=True,
            invitation_max_uses=50,
            invitation_use_count=0,
        )

        session.add(group)
        await session.flush()

    return group


# ============================================================
# GROUP MEMBERS
# ============================================================

async def seed_group_members(session, group, users):

    students = [
        users["student1"],
        users["student2"],
        users["student3"],
    ]

    for student in students:

        result = await session.execute(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.student_id == student.id,
            )
        )

        existing = result.scalar_one_or_none()

        if not existing:

            member = GroupMember(
                group_id=group.id,
                student_id=student.id,
            )

            session.add(member)


# ============================================================
# TEST ASSIGNMENT
# ============================================================

async def seed_assignments(session, users, quizzes, group):

    teacher = users["teacher"]

    quiz = quizzes["Python Basics"]

    result = await session.execute(
        select(TestAssignment).where(
            TestAssignment.quiz_id == quiz.id,
            TestAssignment.group_id == group.id,
        )
    )

    existing = result.scalar_one_or_none()

    if not existing:

        assignment = TestAssignment(
            owner_id=teacher.id,
            quiz_id=quiz.id,
            group_id=group.id,
            student_id=None,
            due_at=now_ist_naive() + timedelta(days=30),
            status="assigned",
            available_from=now_ist_naive(),
            available_until=now_ist_naive() + timedelta(days=30),
            max_attempts=2,
            time_limit_minutes=30,
            is_active=True,
        )

        session.add(assignment)


# ============================================================
# MAIN
# ============================================================

async def main():

    print("Starting database seed...")

    async with AsyncSessionLocal() as session:

        try:

            # 1. Users
            print("Creating users...")
            users = await seed_users(session)

            # 2. Quizzes
            print("Creating quizzes...")
            quizzes = await seed_quizzes(session)

            # 3. Questions
            print("Creating questions...")
            questions = await seed_questions(
                session,
                quizzes,
            )

            # 4. Quiz-question relationships
            print("Linking questions to quizzes...")
            await seed_quiz_questions(
                session,
                questions,
            )

            # 5. Group
            print("Creating group...")
            group = await seed_group(
                session,
                users,
            )

            # 6. Group members
            print("Adding students to group...")
            await seed_group_members(
                session,
                group,
                users,
            )

            # 7. Assignment
            print("Creating quiz assignment...")
            await seed_assignments(
                session,
                users,
                quizzes,
                group,
            )

            await session.commit()

            print()
            print("=" * 50)
            print("DATABASE SEED COMPLETED")
            print("=" * 50)
            print()
            print("USERS")
            print("----------------------------")
            print("Admin   : admin / Admin@123")
            print("Teacher : teacher / Teacher@123")
            print("Student : student1 / Student@123")
            print("Student : student2 / Student@123")
            print("Student : student3 / Student@123")
            print()
            print("QUIZZES")
            print("----------------------------")
            print("1. Python Basics")
            print("2. Database Fundamentals")
            print("3. Mock Test 1 (audience=all, proctoring=easy)")
            print("4. Mock Test 2 (audience=all, proctoring=strict)")
            print("5. Mock Test 3 (audience=all, proctoring=easy [default])")
            print()
            print("Questions created: 25")
            print("Group: Python Batch 2026")
            print()

        except Exception as e:

            await session.rollback()

            print("SEED FAILED")
            print(e)

            raise


if __name__ == "__main__":
    asyncio.run(
        main(),
        loop_factory=lambda: asyncio.SelectorEventLoop(
            selectors.SelectSelector()
        ),
    )