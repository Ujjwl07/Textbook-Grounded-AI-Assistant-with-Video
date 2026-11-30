"""Checks run on a finished scene plan before it is narrated and drawn.

``review_scenes`` asks the model to correct factual slips and cut-off sentences
against the textbook passages. ``ensure_diagram`` makes sure the lesson has one
diagram of its own topic. Neither may lose a video: on any failure the plan is
kept as it was.
"""

import json
import logging
import os
import re

from app.llm.llm_router import acall_llm, is_task_configured
from app.video.manim_renderer import pick_template

logger = logging.getLogger(__name__)

DIAGRAM_FORMATS = """
  {"type": "orbit", "title": "What is drawn", "center": "Term", "rings": [{"label": "Term", "count": 2}]}
    ONLY for things that physically circle a centre (electrons in the shells of one named
    atom, planets, moons, satellites); never for categories or lists. 1-4 rings, inner first;
    count is the real number of bodies on that ring. "title" names the exact example
    drawn and the key facts of it, e.g. which element.
  {"type": "graph", "nodes": ["Term", "Term"], "edges": [{"from": "Term", "to": "Term", "label": "verb"}]}
    parts, causes, inputs and outputs, or a cycle. 2-6 nodes, at most 8 edges;
    "from" and "to" repeat a node exactly.
  {"type": "plot", "title": "What is drawn", "x_label": "Quantity (unit)", "y_label": "Quantity (unit)", "points": [[0, 0], [1, 2], [2, 4]]}
    how one quantity varies with another; 8-30 points computed from a relation in the context.
"""


def _json(raw):
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    return json.loads(match.group(0)) if match else {}


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def drop_unsourced_definitions(scenes, context):
    """A definition is shown as a textbook quotation, so it must be one."""
    source = _norm(context)
    for scene in scenes:
        if scene.get("definition") and _norm(scene["definition"]) not in source:
            logger.info("Dropping a definition that is not in the textbook passages")
            scene["definition"] = scene["definition_source"] = ""


def _valid_fix(scene, field, value):
    if field == "narration_text":
        old = len(str(scene.get(field, "")).split())
        return isinstance(value, str) and 0.6 * old <= len(value.split()) <= 1.6 * old + 5
    if field == "slide_title":
        return isinstance(value, str) and 0 < len(value) <= 60
    if field == "slide_bullets":
        return isinstance(value, list) and 0 < len(value) <= 3 and all(isinstance(x, str) for x in value)
    if field == "visual_data":
        return isinstance(value, dict) and (
            pick_template({**scene, "visual_data": value, "animation_data": None}) is not None)
    return False


async def review_scenes(scenes, topic, context):
    if not is_task_configured("video_script"):
        return
    shown = [{"scene": i, **{k: s.get(k) for k in ("part", "slide_title", "slide_bullets", "narration_text",
                                                  "visual_type", "visual_data", "animation_data")}} for i, s in enumerate(scenes)]
    prompt = f"""Check this lesson script on "{topic}" against the textbook passages.
Find ONLY: factual errors, claims that contradict the passages or each other, a
mnemonic that does not match its terms, sentences that stop part-way, and a
narration that promises something it never gives. Read every sentence literally,
as a student would: check which thing is located where, each number, each sign or
charge, and that the wording cannot be read as a false statement.

Return {{"fixes": [{{"scene": 0, "field": "narration_text", "value": "full corrected value"}}]}}.
"field" is one of narration_text, slide_title, slide_bullets, visual_data. Keep the
same shape, style and length. Fix every field a mistake appears in. Return
{{"fixes": []}} when nothing is wrong.

PASSAGES:
{context[:9000]}

SCRIPT:
{json.dumps(shown, ensure_ascii=False)}
"""
    try:
        raw, _ = await acall_llm("video_script", prompt, json_mode=True,
                                 system="You are a careful NEET subject editor. Output only JSON.")
        fixes = _json(raw).get("fixes") or []
        for fix in fixes:
            i, field, value = fix.get("scene"), fix.get("field"), fix.get("value")
            if isinstance(i, int) and 0 <= i < len(scenes) and _valid_fix(scenes[i], field, value):
                logger.info("Script check corrected %s of scene %s", field, i + 1)
                scenes[i][field] = value
    except Exception as exc:
        logger.warning("Script check skipped: %s", exc)


def has_diagram(scene):
    if scene.get("image_path") and os.path.exists(scene["image_path"]):
        return True
    if scene.get("diagram_topic"):
        return True
    picked = pick_template(scene)
    return bool(picked) and picked[0] in ("graph", "plot", "orbit")


def _from_script(scenes, topic):
    """A graph made of terms the script already uses."""
    def short(items):
        out = [str(x).strip() for x in items or [] if 0 < len(str(x).strip()) <= 28]
        return list(dict.fromkeys(out))[:5]

    for scene in scenes:
        data = scene.get("visual_data") if isinstance(scene.get("visual_data"), dict) else {}
        steps = short(data.get("steps"))
        if len(steps) >= 2:
            return {"type": "graph", "nodes": steps,
                    "edges": [{"from": a, "to": b} for a, b in zip(steps, steps[1:])]}
    hub = str(topic).strip()[:28]
    for scene in scenes:
        data = scene.get("visual_data") if isinstance(scene.get("visual_data"), dict) else {}
        sides = [data.get(k) if isinstance(data.get(k), dict) else {} for k in ("left", "right")]
        terms = [t for t in (short(data.get("labels") or data.get("items"))
                             or short([s.get("title") for s in sides if s.get("title")])) if t != hub]
        if len(terms) >= 2:
            return {"type": "graph", "nodes": [hub] + terms, "edges": [{"from": hub, "to": t} for t in terms]}
    titles = [t for t in short([s.get("slide_title") for s in scenes]) if t != hub]
    return {"type": "graph", "nodes": [hub] + titles,
            "edges": [{"from": hub, "to": t} for t in titles]} if titles else None


async def verify_diagrams(scenes, topic, context):
    """Second opinion on every AI-designed diagram; a wrong one is replaced or dropped."""
    for scene in scenes:
        picked = pick_template({"animation_data": scene.get("animation_data")})
        if not picked:
            continue
        data = scene["animation_data"]
        prompt = f"""A lesson on "{topic}" will draw this diagram:
{json.dumps(data, ensure_ascii=False)}

Meaning: "orbit" draws "center" as one body and, on EACH ring, exactly "count"
bodies travelling round it; so each ring says "these many of this really circle
the centre". "graph" draws an arrow from -> to with its label. "plot" draws the points.

Read it literally. Is anything false (something shown circling that does not
circle, a wrong count, an arrow the wrong way, a wrong relation), or does the
title not say which specific example is drawn (for an atom: which element, with
its real electron shells)? Return {{"ok": true}} if it is right and specific.
Otherwise return {{"ok": false, "diagram": <corrected diagram>}} in one of:
{DIAGRAM_FORMATS}

PASSAGES:
{context[:5000]}
"""
        try:
            raw, _ = await acall_llm("video_script", prompt, json_mode=True,
                                     system="You check NCERT diagrams for scientific errors. Output only JSON.")
            result = _json(raw)
        except Exception as exc:
            logger.warning("Diagram check skipped: %s", exc)
            continue
        if result.get("ok") is False:
            fixed = result.get("diagram")
            good = isinstance(fixed, dict) and pick_template({"animation_data": fixed})
            scene["animation_data"] = fixed if good else None
            logger.info("Diagram check %s a wrong diagram", "corrected" if good else "dropped")


async def ensure_diagram(scenes, topic, context):
    if not scenes or any(has_diagram(s) for s in scenes):
        return
    target = next((s for s in scenes if s.get("part") == "CONCEPT"), scenes[min(1, len(scenes) - 1)])
    if is_task_configured("video_script"):
        prompt = f"""Design ONE diagram for a lesson on "{topic}". It must show the topic's own
structure or mechanism, using only facts in the passages, and suit this narration:
{target.get('narration_text', '')}

Return one JSON object in exactly one of these formats:
{DIAGRAM_FORMATS}
Labels are 1-3 words.

PASSAGES:
{context[:7000]}
"""
        try:
            raw, provider = await acall_llm("video_script", prompt, json_mode=True,
                                            system="You design accurate NCERT diagrams. Output only JSON.")
            target["animation_data"] = _json(raw)
            if has_diagram(target):
                logger.info("Diagram for %r designed by %s", topic, provider)
                return
        except Exception as exc:
            logger.warning("Diagram design failed: %s", exc)
    target["animation_data"] = _from_script(scenes, topic)
    logger.info("Diagram for %r built from the script's own terms", topic)


_SPOKEN = {"≫": " is much greater than ", "≪": " is much less than ", "≥": " is at least ",
           "≤": " is at most ", "≈": " is approximately ", "≠": " is not equal to "}


def speakable(scenes):
    """Symbols the voice cannot read and the caption font may not have."""
    for scene in scenes:
        text = str(scene.get("narration_text", ""))
        for symbol, words in _SPOKEN.items():
            text = text.replace(symbol, words)
        text = text.replace("‑", "-")
        scene["narration_text"] = re.sub(r"\s+([.,;:!?])", r"", re.sub(r"\s{2,}", " ", text)).strip()


_SUP = str.maketrans("0123456789-+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺")


def _readable(text):
    text = str(text).replace("∝", "is proportional to")
    text = re.sub(r"\^\{?([+-]?\d+)\}?", lambda m: m[1].translate(_SUP), text)
    return " ".join(text.split())


def readable(scenes):
    """Slide text without symbols the slide font cannot draw, and real powers."""
    for scene in scenes:
        scene["slide_title"] = _readable(scene.get("slide_title", ""))
        scene["slide_bullets"] = [_readable(b) for b in scene.get("slide_bullets") or []]
        scene["narration_text"] = re.sub(r"\^\{?([+-]?\d+)\}?", lambda m: m[1].translate(_SUP),
                                         str(scene.get("narration_text", "")))


async def improve_scenes(scenes, topic, context, written_by_ai=True):
    context = context or ""
    if written_by_ai:
        drop_unsourced_definitions(scenes, context)
        await review_scenes(scenes, topic, context)
    if written_by_ai and is_task_configured("video_script"):
        await verify_diagrams(scenes, topic, context)
    await ensure_diagram(scenes, topic, context)
    speakable(scenes)
    readable(scenes)
    from app.video.doodle import add_doodles

    await add_doodles(scenes, topic, context)
    return scenes
