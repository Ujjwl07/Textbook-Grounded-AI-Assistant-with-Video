"""Real NEET previous-year questions (PYQs) for a quiz.

The PYQs live in MongoDB's ``pyqs`` collection, loaded by
``scripts/ingest_pyqs.py``. Each one belongs to a chapter, so a quiz takes the
PYQs of the chapter its topic was found in, preferring those whose subtopic or
wording shares words with what the student asked for.

A PYQ is used as written: it is not rewritten or checked against the textbook,
because it is a real exam question with a known answer. Questions that need a
diagram, or whose answer or options are missing, are left out since the quiz
cannot show them properly.
"""

from __future__ import annotations

import logging
import random
import re
from typing import Dict, Iterable, List, Optional

from app.quiz.rule_based import LETTERS, Question

logger = logging.getLogger(__name__)

# A PYQ is labelled MEDIUM: NEET questions are harder than textbook recall but
# are meant to be answerable by a prepared student.
PYQ_DIFFICULTY = "MEDIUM"

_STOP = {
    "the", "of", "and", "in", "a", "an", "to", "for", "on", "is", "are", "with",
    "by", "from", "its", "it", "as", "at", "or", "be", "that", "this", "which",
    "class", "chapter", "physics", "chemistry", "biology", "some", "basic",
}


def share_for(count: int, share: float) -> int:
    """How many of a ``count``-question quiz should be PYQs (at least one if any)."""
    if share <= 0 or count <= 0:
        return 0
    return max(1, min(count, round(count * share)))


def take_from_mix(mix: Dict[str, int], n: int) -> Dict[str, int]:
    """``mix`` with ``n`` questions removed, MEDIUM first (where PYQs sit), then HARD, then EASY."""
    left = dict(mix)
    for level in ("MEDIUM", "HARD", "EASY"):
        used = min(n, left.get(level, 0))
        left[level] = left.get(level, 0) - used
        n -= used
    return left


def _norm_chapter(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def same_chapter(a: str, b: str) -> bool:
    """Chapter names from the textbook index and the PYQ files, compared loosely."""
    return bool(a and b) and _norm_chapter(a) == _norm_chapter(b)


def _keywords(text: str) -> set:
    words = re.findall(r"[a-z]+", (text or "").lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if len(w) > 2 and w not in _STOP}


def usable(doc: dict) -> bool:
    """Whether a stored PYQ can be shown as a plain four-option question."""
    options = doc.get("options")
    if not isinstance(options, dict) or sorted(options) != list(LETTERS):
        return False
    if not all(str(options[k]).strip() for k in LETTERS):
        return False
    if str(doc.get("correct_option") or "").upper() not in LETTERS:
        return False
    if doc.get("has_diagram") or doc.get("question_image"):
        return False
    return bool(str(doc.get("question") or "").strip())


def pick(docs: Iterable[dict], topic: str, chapter: str, n: int, rng: Optional[random.Random] = None) -> List[dict]:
    """Up to ``n`` usable PYQs of ``chapter``, the ones closest to ``topic`` first.

    When the topic is the chapter itself every PYQ of the chapter fits equally,
    so the choice is random; ties are always broken at random so a repeated
    quiz on the same topic gets different questions. Different years are
    preferred over several questions from one paper. When fewer than ``n``
    questions are on the topic, the rest of the chapter fills the gap.
    """
    rng = rng or random.Random()
    pool = [d for d in docs if usable(d) and same_chapter(d.get("chapter_name", ""), chapter)]
    if n <= 0 or not pool:
        return []
    wanted = _keywords(topic) - _keywords(chapter) if not same_chapter(topic, chapter) else set()

    def score(doc: dict) -> int:
        if not wanted:
            return 0
        sub = _keywords(doc.get("subtopic", ""))
        body = _keywords(doc.get("question", ""))
        return 2 * len(wanted & sub) + len(wanted & body)

    rng.shuffle(pool)
    pool.sort(key=score, reverse=True)
    # Questions on the topic come first; the rest of the chapter only fills
    # what they cannot. Within each group, different years come first.
    related = [d for d in pool if score(d) > 0]
    others = [d for d in pool if score(d) == 0]

    chosen: List[dict] = []
    years = set()
    for group in (related, others):
        for spread in (True, False):
            for doc in group:
                if len(chosen) == n:
                    return chosen
                if doc in chosen or (spread and doc.get("year") in years):
                    continue
                chosen.append(doc)
                years.add(doc.get("year"))
    return chosen


def label(doc: dict) -> str:
    """"NEET 2020" (or "NEET 2020-Covid" when the paper has its own tag)."""
    exam = doc.get("exam") or "NEET"
    tag = str(doc.get("exam_tag") or "").strip() or str(doc.get("year") or "").strip()
    return f"{exam} {tag}".strip()


def to_question(doc: dict) -> Question:
    """A stored PYQ as a quiz ``Question`` (options keep their original order)."""
    correct = str(doc["correct_option"]).upper()
    options = [str(doc["options"][k]).strip() for k in LETTERS]
    name = label(doc)
    chapter = doc.get("chapter_name") or ""
    subtopic = doc.get("subtopic") or ""
    return Question(
        question=str(doc["question"]).strip(),
        options=options,
        correct_index=LETTERS.index(correct),
        difficulty=PYQ_DIFFICULTY,
        explanation=f"This is a {name} question. The correct answer is ({correct}) {options[LETTERS.index(correct)]}.",
        source_quote="",
        citation=f"{name} previous-year question · {chapter}" + (f" ({subtopic})" if subtopic else ""),
        kind="pyq",
        meta={
            "pyq_id": doc.get("pyq_id"),
            "exam": doc.get("exam") or "NEET",
            "year": doc.get("year"),
            "exam_tag": doc.get("exam_tag"),
            "label": name,
            "subtopic": subtopic,
            "chapter": chapter,
        },
        source="pyq",
    )


async def chapters(subject: Optional[str] = None) -> List[dict]:
    """Chapters with usable PYQs, as the quiz setup lists them, with counts and years."""
    from app.services.database import database

    docs = await database.get_pyqs(subject=subject, limit=5000)
    groups: Dict[tuple, dict] = {}
    for doc in docs:
        if not usable(doc):
            continue
        key = (str(doc.get("class_level")), str(doc.get("subject")), doc.get("chapter_number") or 0, doc.get("chapter_name"))
        entry = groups.setdefault(key, {
            "class_level": key[0], "subject": key[1], "chapter_number": key[2],
            "chapter_name": key[3], "count": 0, "years": set(),
        })
        entry["count"] += 1
        if doc.get("year"):
            entry["years"].add(int(doc["year"]))
    out = []
    for key in sorted(groups, key=lambda k: (k[0], k[1], k[2])):
        entry = groups[key]
        years = sorted(entry.pop("years"))
        entry["min_year"], entry["max_year"] = (years[0], years[-1]) if years else (None, None)
        out.append(entry)
    return out


async def find(subject: Optional[str], class_level: Optional[str], chapter: str, topic: str, n: int) -> List[Question]:
    """Up to ``n`` PYQs for a quiz; an empty list when there are none or MongoDB is down."""
    if n <= 0 or not chapter:
        return []
    from app.services.database import database

    try:
        docs = await database.get_pyqs(subject=subject, class_level=class_level, limit=2000)
    except Exception as exc:  # the quiz still works without PYQs
        logger.warning("Quiz %r: could not load PYQs (%s); using textbook questions only", topic, exc)
        return []
    # A topic that is itself the name of a PYQ chapter (the PYQ quiz's chapter
    # buttons send exactly that) means that chapter, even when the textbook
    # search settled on a neighbouring one.
    named = next((d.get("chapter_name") for d in docs if same_chapter(d.get("chapter_name", ""), topic)), None)
    if named and not same_chapter(named, chapter):
        logger.info("Quiz %r: using PYQ chapter %r named by the topic (search found %r)", topic, named, chapter)
        chapter = named
    chosen = pick(docs, topic, chapter, n)
    logger.info("Quiz %r: %s PYQ(s) chosen from chapter %r (%s stored for the subject)", topic, len(chosen), chapter, len(docs))
    return [to_question(doc) for doc in chosen]
