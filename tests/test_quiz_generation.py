"""Quiz generation: rule-based questions, Gemini validation, fallback and adaptivity.

Offline by design: the retriever and Gemini are replaced with fakes, so these run
without Qdrant, Mongo or a network.

Run from the repo root:  python -m pytest tests/test_quiz_generation.py
"""

import asyncio
import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest  # noqa: E402

from app.llm.gemini_service import GeminiUnavailable  # noqa: E402
from app.quiz import rule_based, service  # noqa: E402
from app.quiz.validation import normalise_difficulty, quote_is_grounded, validate_item  # noqa: E402
from app.services.adaptive_engine import UserLearningProfile, adaptive_engine  # noqa: E402

PASSAGE = (
    "The cell cycle is the sequence of events by which a cell duplicates its genome, "
    "synthesises the other constituents of the cell and divides into two daughter cells. "
    "The stages through which a cell passes from one division to the next is called cell cycle. "
    "The first atomic theory was proposed by John Dalton in 1808 and regarded the atom as indivisible. "
    "During interphase the chromosomes replicate while the nuclear envelope remains intact around them. "
    "Chromosomes condense during prophase and become visible under the microscope as thread like structures. "
    "Spindle fibres attach to the chromosomes at the kinetochore and pull the chromosomes towards opposite poles. "
    "Cytokinesis divides the cytoplasm of the cell after the chromosomes have separated into two groups. "
    "Mitosis is followed by cytokinesis and the chromosomes decondense inside each new daughter nucleus. "
    "The interphase lasts more than 95% of the duration of the cell cycle in a typical human cell."
)


def chunk(text=PASSAGE, chunk_type="text"):
    return SimpleNamespace(
        content=text, chunk_type=chunk_type, class_level="11", subject="biology",
        chapter_name="Cell Cycle and Cell Division", section="Summary", score=0.8,
    )


GOOD_QUOTE = (
    "Spindle fibres attach to the chromosomes at the kinetochore and pull the "
    "chromosomes towards opposite poles"
)


def good_item(**overrides):
    item = {
        "question": "Which structure do spindle fibres attach to on a chromosome?",
        "options": {"A": "Kinetochore", "B": "Nucleolus", "C": "Ribosome", "D": "Centriole"},
        "correct_option": "A",
        "difficulty": "easy",
        "explanation": "Spindle fibres attach at the kinetochore.",
        "source_quote": GOOD_QUOTE,
    }
    item.update(overrides)
    return item


# -- rule-based ---------------------------------------------------------------

def test_rule_based_questions_are_well_formed_and_grounded():
    questions = rule_based.generate([chunk()], "cell cycle", {"EASY": 2, "MEDIUM": 2, "HARD": 1}, seed=3)
    assert questions, "the passage supports at least one question"
    for q in questions:
        assert len(q.options) == 4
        assert len({o.lower() for o in q.options}) == 4
        assert q.correct_option in rule_based.LETTERS
        assert q.difficulty in ("EASY", "MEDIUM", "HARD")
        # Grounded by construction: the stem and explanation are the textbook's sentence.
        assert q.source_quote in PASSAGE.replace("  ", " ") or q.source_quote.rstrip(".") in PASSAGE
        # The answer is never left readable in the stem.
        answer = q.options[q.correct_index]
        assert answer.lower() not in q.question.lower().replace("_____", "")


def test_rule_based_never_repeats_a_source_sentence():
    questions = rule_based.generate([chunk()], "cell cycle", {"EASY": 3, "MEDIUM": 3, "HARD": 3}, seed=1)
    sources = [q.source_quote for q in questions]
    assert len(sources) == len(set(sources))


def test_rule_based_skips_table_rows_and_returns_nothing_for_empty_input():
    assert rule_based.generate([chunk("a | b | c", chunk_type="table_row")], "x", {"MEDIUM": 3}) == []
    assert rule_based.generate([], "x", {"MEDIUM": 3}) == []


def test_percentage_options_stay_at_or_below_100():
    questions = rule_based.generate([chunk()], "cell cycle", {"EASY": 0, "MEDIUM": 0, "HARD": 3}, seed=5)
    for q in questions:
        for option in q.options:
            if option.endswith("%"):
                assert 0 < float(option[:-1]) <= 100


# -- validation ---------------------------------------------------------------

def test_valid_gemini_item_passes_and_keeps_the_right_answer_after_shuffling():
    for seed in range(20):
        q = validate_item(good_item(), PASSAGE, random.Random(seed))
        assert q is not None
        assert q.options[q.correct_index] == "Kinetochore"
        assert q.difficulty == "EASY"
        assert q.source == "gemini"


@pytest.mark.parametrize("override", [
    {"source_quote": "Paris is the capital of France and a very large city"},   # not in the text
    {"source_quote": "too short"},
    {"options": {"A": "Same", "B": "same", "C": "x", "D": "y"}},                  # duplicates
    {"options": {"A": "x", "B": "y", "C": "z"}},                                  # three options
    {"correct_option": "E"},
    {"correct_option": ""},
    {"explanation": ""},
    {"question": "Short?"},
    {"question": "According to the passage, which structure do spindle fibres attach to?"},
])
def test_invalid_gemini_items_are_dropped(override):
    assert validate_item(good_item(**override), PASSAGE, random.Random(0)) is None


def test_difficulty_normalisation():
    assert normalise_difficulty("easy") == "EASY"
    assert normalise_difficulty(" Hard ") == "HARD"
    assert normalise_difficulty("expert") is None
    assert adaptive_engine.normalise_difficulty("expert") == "MEDIUM"
    assert adaptive_engine.normalise_difficulty(None) == "MEDIUM"


def test_quote_grounding_tolerates_stray_spacing_but_not_invention():
    assert quote_is_grounded(GOOD_QUOTE.replace(" ", "  "), PASSAGE)
    assert not quote_is_grounded("Mitochondria are the powerhouse of every living cell today", PASSAGE)


# -- adaptivity ---------------------------------------------------------------

def _pool():
    return [{"question_id": level, "difficulty": level} for level in ("EASY", "MEDIUM", "HARD")]


@pytest.mark.parametrize("ability,expected", [(0.0, "MEDIUM"), (-2.0, "EASY"), (2.5, "HARD"), (1.2, "HARD")])
def test_next_question_tracks_ability(ability, expected):
    profile = UserLearningProfile(user_id="u", ability=ability)
    assert adaptive_engine.pick_next_question(profile, _pool())["question_id"] == expected


def test_next_question_with_nothing_left_is_none():
    assert adaptive_engine.pick_next_question(UserLearningProfile(user_id="u"), []) is None


def test_answering_updates_ability_in_the_right_direction():
    profile = UserLearningProfile(user_id="u")
    adaptive_engine.update_after_answer(profile, "Cell Cycle", "hard", True, "q1")
    assert profile.ability > 0
    profile2 = UserLearningProfile(user_id="u")
    adaptive_engine.update_after_answer(profile2, "Cell Cycle", "EASY", False, "q1")
    assert profile2.ability < 0


@pytest.mark.parametrize("count", range(service.MIN_QUESTIONS, service.MAX_QUESTIONS + 1))
def test_mix_adds_up_and_always_has_a_hard_question(count):
    mix = service.mix_for(count)
    assert sum(mix.values()) == count
    assert mix["HARD"] >= 1 and mix["EASY"] >= 1 and mix["MEDIUM"] >= 0


# -- service: Gemini first, textbook text when it fails -----------------------

class FakeRetriever:
    def __init__(self, matched=True, chunks=None):
        self.matched = matched
        self.chunks = [chunk()] if chunks is None else chunks

    def retrieve(self, topic, **kwargs):
        return SimpleNamespace(
            chunks=self.chunks,
            context_text=PASSAGE,
            filters_applied={
                "topic_matched": self.matched,
                "match_score": 0.7 if self.matched else 0.1,
                "resolved_subject": "biology",
                "resolved_class_level": "11",
            },
        )


@pytest.fixture
def fake_env(monkeypatch):
    monkeypatch.setattr(service, "retriever", FakeRetriever())
    # Pretend an AI provider is configured; each test fakes the call itself.
    monkeypatch.setattr(service, "is_task_configured", lambda task: True)
    # No stored PYQs unless a test adds some, so nothing reaches MongoDB.
    monkeypatch.setattr(service.pyq, "find", _no_pyqs)
    return monkeypatch


async def _no_pyqs(*args, **kwargs):
    return []


def run(coro):
    return asyncio.run(coro)


def test_gemini_down_still_returns_a_quiz_from_the_textbook(fake_env):
    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    quiz = run(service.generate_quiz("cell cycle", num_questions=4))
    assert quiz.questions
    assert quiz.generator == "rule_based"
    assert all(q.source == "rule_based" for q in quiz.questions)
    assert any("AI models were unavailable" in note for note in quiz.notes)


def test_gemini_timeout_falls_back(fake_env):
    async def slow(*args, **kwargs):
        await asyncio.sleep(5)

    fake_env.setattr(service, "_llm", slow)
    fake_env.setattr(service.get_settings(), "quiz_llm_timeout_seconds", 0.05)
    quiz = run(service.generate_quiz("cell cycle", num_questions=3))
    assert quiz.generator == "rule_based"


def test_gemini_garbage_falls_back(fake_env):
    async def garbage(*args, **kwargs):
        return "I cannot help with that."

    fake_env.setattr(service, "_llm", garbage)
    quiz = run(service.generate_quiz("cell cycle", num_questions=3))
    assert quiz.generator == "rule_based"
    assert quiz.notes


def test_good_gemini_questions_are_used_and_topped_up_from_the_textbook(fake_env):
    async def one_good_one_bad(*args, **kwargs):
        return json.dumps([good_item(), good_item(source_quote="Paris is the capital of France and a big city")])

    fake_env.setattr(service, "_llm", one_good_one_bad)
    quiz = run(service.generate_quiz("cell cycle", num_questions=4))
    sources = [q.source for q in quiz.questions]
    assert sources.count("gemini") == 1
    assert "rule_based" in sources
    assert quiz.generator == "mixed"
    assert any("grounding check" in note for note in quiz.notes)
    gemini_q = next(q for q in quiz.questions if q.source == "gemini")
    assert gemini_q.citation.startswith("NCERT Class 11 Biology")


def test_all_gemini_questions_good_means_no_fallback_questions(fake_env):
    items = [
        good_item(question=f"Which structure do spindle fibres attach to on a chromosome? ({n})",
                  difficulty=level)
        for n, level in enumerate(["EASY", "EASY", "MEDIUM", "MEDIUM", "HARD"])
    ]

    async def good(*args, **kwargs):
        return json.dumps(items)

    fake_env.setattr(service, "_llm", good)
    quiz = run(service.generate_quiz("cell cycle", num_questions=5))
    assert quiz.generator == "gemini"
    assert [q.difficulty for q in quiz.questions] == ["EASY", "EASY", "MEDIUM", "MEDIUM", "HARD"]


def test_topic_not_in_the_textbooks_is_a_clear_404(fake_env):
    fake_env.setattr(service, "retriever", FakeRetriever(matched=False))
    with pytest.raises(service.QuizUnavailable) as caught:
        run(service.generate_quiz("blorp"))
    assert caught.value.status_code == 404


def test_text_too_thin_for_any_question_is_a_clear_error(fake_env):
    fake_env.setattr(service, "retriever", FakeRetriever(chunks=[chunk("Short.")]))

    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    with pytest.raises(service.QuizUnavailable) as caught:
        run(service.generate_quiz("cell cycle"))
    assert caught.value.status_code == 422


# -- HTTP API: generate -> next -> submit -> summary --------------------------

class FakeDB:
    """In-memory stand-in for the Mongo-backed ``database`` the routes use."""

    def __init__(self, user):
        self.user = user
        self.quizzes, self.questions, self.attempts, self.videos = {}, [], {}, {}

    async def save_quiz(self, quiz, questions):
        self.quizzes[quiz["quiz_id"]] = quiz
        self.questions.extend(questions)

    async def get_quiz(self, quiz_id):
        return self.quizzes.get(quiz_id)

    async def get_quiz_questions(self, quiz_id):
        return [q for q in self.questions if q["quiz_id"] == quiz_id]

    async def get_quiz_question(self, question_id):
        return next((q for q in self.questions if q["question_id"] == question_id), None)

    async def get_quiz_attempt(self, attempt_id):
        return self.attempts.get(attempt_id)

    async def get_attempts_for_quiz(self, user_id, quiz_id):
        return [a for a in self.attempts.values() if a["user_id"] == user_id and a["quiz_id"] == quiz_id]

    async def save_quiz_attempt(self, attempt):
        self.attempts[attempt["attempt_id"]] = attempt

    async def update_user(self, user_id, fields):
        self.user.update(fields)

    async def get_video_record(self, job_id):
        return self.videos.get(job_id)


@pytest.fixture
def api(fake_env):
    from fastapi.testclient import TestClient

    from app.api.routes import quiz as quiz_routes
    from app.main import app
    from app.services.auth_service import get_current_user

    user = {"id": "u1", "ability": 0.0, "topic_mastery": {}, "response_history": []}
    db = FakeDB(user)
    fake_env.setattr(quiz_routes, "database", db)
    fake_env.setattr(quiz_routes.job_queue, "get_job", lambda job_id: None)

    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    app.dependency_overrides[get_current_user] = lambda: user
    yield SimpleNamespace(client=TestClient(app), db=db, user=user, monkeypatch=fake_env)
    app.dependency_overrides.clear()


def test_full_quiz_flow_over_http(api):
    c = api.client
    started = c.post("/api/quiz/generate", json={"topic": "cell cycle", "num_questions": 4})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["generator"] == "rule_based" and body["total"] >= 1 and body["notes"]
    quiz_id = body["quiz_id"]

    seen, correct = set(), 0
    while True:
        step = c.get(f"/api/quiz/{quiz_id}/next").json()
        if step["done"]:
            break
        question = step["question"]
        # The answer must never reach the student before they commit to one.
        assert "correct_option" not in question and "explanation" not in question
        assert question["question_id"] not in seen
        seen.add(question["question_id"])

        stored = next(q for q in api.db.questions if q["question_id"] == question["question_id"])
        pick = stored["correct_option"]
        res = c.post("/api/quiz/submit", json={"question_id": question["question_id"], "selected_option": pick})
        assert res.status_code == 200, res.text
        out = res.json()
        assert out["correct"] is True and out["correct_option"] == pick and out["explanation"]
        correct += 1

        # One answer per question: resubmitting must not move ability again.
        again = c.post("/api/quiz/submit", json={"question_id": question["question_id"], "selected_option": pick})
        assert again.status_code == 409

    assert len(seen) == body["total"]
    summary = step["summary"]
    assert summary["correct"] == correct == body["total"]
    assert summary["ability"] > 0
    assert summary["mastery"] is not None and summary["mastery"] > 0.5
    assert body["pyq_labels"] == []  # no stored PYQs for this chapter


def test_wrong_answers_lower_ability(api):
    c = api.client
    quiz_id = c.post("/api/quiz/generate", json={"topic": "cell cycle"}).json()["quiz_id"]
    question = c.get(f"/api/quiz/{quiz_id}/next").json()["question"]
    stored = next(q for q in api.db.questions if q["question_id"] == question["question_id"])
    wrong = next(letter for letter in "ABCD" if letter != stored["correct_option"])
    res = c.post("/api/quiz/submit", json={"question_id": question["question_id"], "selected_option": wrong}).json()
    assert res["correct"] is False
    assert res["correct_option"] == stored["correct_option"]
    assert api.user["ability"] < 0


def test_quiz_without_a_video_needs_only_a_topic_and_a_job_id_alone_is_enough(api):
    c = api.client
    assert c.post("/api/quiz/generate", json={}).status_code == 422
    assert c.post("/api/quiz/generate", json={"job_id": "nope"}).status_code == 404

    api.db.videos["job1"] = {"user_id": "u1", "topic": "cell cycle", "subject": "biology", "class_level": "11"}
    ok = c.post("/api/quiz/generate", json={"job_id": "job1"})
    assert ok.status_code == 200
    assert api.db.quizzes[ok.json()["quiz_id"]]["job_id"] == "job1"

    api.db.videos["theirs"] = {"user_id": "someone-else", "topic": "cell cycle"}
    assert c.post("/api/quiz/generate", json={"job_id": "theirs"}).status_code == 403


def test_unknown_topic_is_404_and_another_users_quiz_is_403(api):
    c = api.client
    api.monkeypatch.setattr(service, "retriever", FakeRetriever(matched=False))
    assert c.post("/api/quiz/generate", json={"topic": "blorp"}).status_code == 404

    api.monkeypatch.setattr(service, "retriever", FakeRetriever())
    quiz_id = c.post("/api/quiz/generate", json={"topic": "cell cycle"}).json()["quiz_id"]
    api.db.quizzes[quiz_id]["user_id"] = "someone-else"
    assert c.get(f"/api/quiz/{quiz_id}/next").status_code == 403
    assert c.get("/api/quiz/does-not-exist/next").status_code == 404


# -- previous-year questions --------------------------------------------------

from app.quiz import pyq  # noqa: E402

CHAPTER = "Cell Cycle and Cell Division"


def pyq_doc(n, year=2020, subtopic="Mitosis", chapter=CHAPTER, **overrides):
    doc = {
        "pyq_id": f"11-biology-ch10-q{n:03d}", "chapter_name": chapter, "class_level": "11",
        "subject": "Biology", "exam": "NEET", "exam_tag": str(year), "year": year,
        "question": f"Question {n} about {subtopic}: what is $2n$ in anaphase?",
        "options": {"A": "one", "B": "two", "C": "three", "D": "four"}, "correct_option": "B",
        "has_diagram": False, "question_image": None, "subtopic": subtopic, "question_number": n,
    }
    doc.update(overrides)
    return doc


@pytest.mark.parametrize("count,expected", [(3, 1), (5, 2), (8, 3), (10, 4)])
def test_pyq_share(count, expected):
    assert pyq.share_for(count, 0.4) == expected
    assert pyq.share_for(count, 0) == 0


def test_pyqs_take_medium_slots_first():
    mix = service.mix_for(5)  # 2 EASY, 2 MEDIUM, 1 HARD
    assert pyq.take_from_mix(mix, 2) == {"EASY": 2, "MEDIUM": 0, "HARD": 1}
    assert pyq.take_from_mix(mix, 3) == {"EASY": 2, "MEDIUM": 0, "HARD": 0}
    assert sum(pyq.take_from_mix(service.mix_for(10), 4).values()) == 6


def test_unusable_pyqs_are_skipped():
    bad = [
        pyq_doc(1, correct_option=None),
        pyq_doc(2, has_diagram=True),
        pyq_doc(3, question_image="fig.png"),
        pyq_doc(4, options={"A": "x", "B": "y", "C": "z"}),
        pyq_doc(5, options={"A": "x", "B": "", "C": "z", "D": "w"}),
        pyq_doc(6, chapter="Photosynthesis in Higher Plants"),
    ]
    assert pyq.pick(bad, "cell cycle", CHAPTER, 5) == []
    assert len(pyq.pick(bad + [pyq_doc(7)], "cell cycle", CHAPTER, 5)) == 1


def test_chapter_names_match_loosely():
    assert pyq.same_chapter("Units and Measurement", "Units and Measurements")
    assert pyq.same_chapter("Cell: The Unit of Life", "Cell - The Unit of Life")
    assert not pyq.same_chapter("Plant Kingdom", "Animal Kingdom")


def test_pyqs_on_the_asked_subtopic_come_first_and_years_vary():
    docs = [pyq_doc(i, year=2015 + i % 3, subtopic="Meiosis") for i in range(6)]
    docs += [pyq_doc(10 + i, year=2020 + i, subtopic="Mitosis") for i in range(3)]
    chosen = pyq.pick(docs, "Mitosis", CHAPTER, 2, random.Random(1))
    assert all(d["subtopic"] == "Mitosis" for d in chosen)
    assert len({d["year"] for d in chosen}) == 2
    # Asking for the chapter itself: any of its PYQs, preferring different years.
    whole = pyq.pick(docs, CHAPTER, CHAPTER, 3, random.Random(2))
    assert len(whole) == 3 and len({d["year"] for d in whole}) == 3


def test_pyq_becomes_a_labelled_question_with_its_answer_intact():
    q = pyq.to_question(pyq_doc(1, year=2020, exam_tag="2020-Covid", correct_option="C"))
    assert q.source == "pyq" and q.kind == "pyq" and q.difficulty == "MEDIUM"
    assert q.correct_option == "C" and q.options == ["one", "two", "three", "four"]
    assert q.meta["label"] == "NEET 2020-Covid" and q.meta["year"] == 2020
    assert "(C) three" in q.explanation and "NEET 2020-Covid" in q.citation


def _pyqs(*years):
    async def find(subject, class_level, chapter, topic, n):
        assert chapter == CHAPTER and subject == "biology" and class_level == "11"
        return [pyq.to_question(pyq_doc(i, year=y)) for i, y in enumerate(years[:n])]
    return find


def test_quiz_mixes_pyqs_with_textbook_questions(fake_env):
    asked = {}

    async def good(prompt, system):
        asked["prompt"] = prompt
        return json.dumps([good_item(question=f"Which structure do spindle fibres attach to? ({n})", difficulty=lvl)
                           for n, lvl in enumerate(["EASY", "EASY", "HARD"])])

    fake_env.setattr(service, "_llm", good)
    fake_env.setattr(service.pyq, "find", _pyqs(2021, 2019, 2018))
    quiz = run(service.generate_quiz("cell cycle", num_questions=5))
    sources = [q.source for q in quiz.questions]
    assert sources.count("pyq") == 2 and sources.count("gemini") == 3
    assert "Write 3 multiple-choice questions" in asked["prompt"]
    assert quiz.generator == "mixed"
    assert any("previous-year" in note and "NEET 2019" in note for note in quiz.notes)


def test_pyqs_still_used_when_the_ai_is_down(fake_env):
    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    fake_env.setattr(service.pyq, "find", _pyqs(2022))
    quiz = run(service.generate_quiz("cell cycle", num_questions=3))
    assert [q.source for q in quiz.questions].count("pyq") == 1
    assert "rule_based" in {q.source for q in quiz.questions}


def test_quiz_turns_pyqs_off_with_a_zero_share(fake_env):
    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    fake_env.setattr(service.pyq, "find", _pyqs(2022, 2021))
    fake_env.setattr(service.get_settings(), "quiz_pyq_share", 0.0)
    quiz = run(service.generate_quiz("cell cycle", num_questions=3))
    assert "pyq" not in {q.source for q in quiz.questions}


def test_pyq_load_failure_gives_an_all_textbook_quiz(monkeypatch):
    class BrokenDB:
        async def get_pyqs(self, **kwargs):
            raise RuntimeError("MongoDB is down")

    import app.services.database as database_module
    monkeypatch.setattr(database_module, "database", BrokenDB())
    assert run(pyq.find("biology", "11", CHAPTER, "cell cycle", 2)) == []


def test_pyq_is_labelled_for_the_student_over_http(api):
    api.monkeypatch.setattr(service.pyq, "find", _pyqs(2020))
    c = api.client
    started = c.post("/api/quiz/generate", json={"topic": "cell cycle", "num_questions": 3}).json()
    assert started["pyq_labels"] == ["NEET 2020"]
    quiz_id = started["quiz_id"]
    seen = []
    while True:
        step = c.get(f"/api/quiz/{quiz_id}/next").json()
        if step["done"]:
            break
        question = step["question"]
        seen.append(question)
        stored = next(q for q in api.db.questions if q["question_id"] == question["question_id"])
        res = c.post("/api/quiz/submit", json={"question_id": question["question_id"],
                                               "selected_option": stored["correct_option"]}).json()
        if question["source"] == "pyq":
            assert stored["pyq"]["pyq_id"] and stored["correct_option"] == "B"
            assert "NEET 2020" in res["explanation"]
    pyq_shown = [q for q in seen if q["source"] == "pyq"]
    assert len(pyq_shown) == 1 and pyq_shown[0]["pyq_label"] == "NEET 2020"
    assert all(q["pyq_label"] is None for q in seen if q["source"] != "pyq")


# -- PYQ-only quizzes ---------------------------------------------------------

def test_pick_fills_from_the_rest_of_the_chapter_when_few_match_the_topic():
    docs = [pyq_doc(1, subtopic="Meiosis")] + [pyq_doc(10 + i, year=2014 + i, subtopic="Mitosis") for i in range(5)]
    chosen = pyq.pick(docs, "Meiosis", CHAPTER, 4, random.Random(3))
    assert len(chosen) == 4 and chosen[0]["subtopic"] == "Meiosis"


def _down_llm(fake_env):
    async def down(*args, **kwargs):
        raise AssertionError("a full PYQ quiz must not call the AI")

    fake_env.setattr(service, "_llm", down)


def test_pyq_only_quiz_is_all_pyqs_and_skips_the_ai(fake_env):
    _down_llm(fake_env)
    fake_env.setattr(service.pyq, "find", _pyqs(2016, 2017, 2018, 2019, 2020))
    quiz = run(service.generate_quiz("cell cycle", num_questions=5, pyq_only=True))
    assert [q.source for q in quiz.questions] == ["pyq"] * 5
    assert quiz.generator == "pyq" and len(quiz.pyq_labels) == 5 and not quiz.notes


def test_pyq_only_quiz_with_too_few_pyqs_is_topped_up_and_says_so(fake_env):
    async def down(*args, **kwargs):
        raise GeminiUnavailable("503")

    fake_env.setattr(service, "_llm", down)
    fake_env.setattr(service.pyq, "find", _pyqs(2016, 2017))
    quiz = run(service.generate_quiz("cell cycle", num_questions=5, pyq_only=True))
    assert [q.source for q in quiz.questions].count("pyq") == 2
    assert any("Only 2 previous-year" in note for note in quiz.notes)


def test_pyq_only_quiz_on_a_chapter_without_pyqs_is_a_clear_404(fake_env):
    with pytest.raises(service.QuizUnavailable) as err:
        run(service.generate_quiz("cell cycle", num_questions=5, pyq_only=True))
    assert err.value.status_code == 404 and "No previous-year questions" in err.value.message


def test_a_topic_naming_a_pyq_chapter_wins_over_the_search(monkeypatch):
    class DB:
        async def get_pyqs(self, **kwargs):
            return [pyq_doc(i, year=2015 + i, chapter="Biological Classification") for i in range(3)]

    import app.services.database as database_module
    monkeypatch.setattr(database_module, "database", DB())
    found = run(pyq.find("biology", "11", "The Living World", "Biological Classification", 3))
    assert len(found) == 3 and all(q.meta["chapter"] == "Biological Classification" for q in found)


def test_pyq_chapter_list_counts_only_usable_questions(monkeypatch):
    class DB:
        async def get_pyqs(self, **kwargs):
            return [pyq_doc(1, year=2016), pyq_doc(2, year=2022), pyq_doc(3, has_diagram=True),
                    pyq_doc(4, chapter="Plant Kingdom", year=2019)]

    import app.services.database as database_module
    monkeypatch.setattr(database_module, "database", DB())
    rows = run(pyq.chapters())
    by_name = {r["chapter_name"]: r for r in rows}
    assert by_name[CHAPTER]["count"] == 2
    assert (by_name[CHAPTER]["min_year"], by_name[CHAPTER]["max_year"]) == (2016, 2022)
    assert by_name["Plant Kingdom"]["count"] == 1


def test_pyq_mode_over_http(api):
    api.monkeypatch.setattr(service.pyq, "find", _pyqs(2016, 2017, 2018))
    c = api.client
    body = c.post("/api/quiz/generate", json={"topic": "cell cycle", "num_questions": 3, "mode": "pyq"}).json()
    assert body["mode"] == "pyq" and body["generator"] == "pyq" and len(body["pyq_labels"]) == 3
    assert c.post("/api/quiz/generate", json={"topic": "cell cycle", "mode": "nope"}).status_code == 422

    async def rows(subject=None):
        return [{"class_level": "11", "subject": "Biology", "chapter_number": 10, "chapter_name": CHAPTER,
                 "count": 3, "min_year": 2016, "max_year": 2018}]

    api.monkeypatch.setattr(service.pyq, "chapters", rows)
    listed = c.get("/api/quiz/pyq-chapters").json()
    assert listed[0]["chapter_name"] == CHAPTER and listed[0]["count"] == 3
