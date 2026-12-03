"""Checks run on a finished scene plan before it is narrated and drawn.

One model call corrects slips against the textbook passages, checks the diagram
and plans the doodles; everything else here is plain code. It may never lose a
video: on any failure the plan is kept as it was.
"""

import asyncio
import json
import logging
import os
import re

from app.llm.llm_router import acall_llm, is_task_configured
from app.video.manim_renderer import pick_template

logger = logging.getLogger(__name__)

CHECK_SECONDS = 50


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


async def check_and_plan(scenes, topic, context):
    """One model call: correct the script, check its diagram, plan the doodles."""
    from app.video import doodle

    picks = doodle.candidates(scenes)[:doodle.how_many(scenes)] if doodle.enabled() else []
    shown = [{"scene": i, **{k: s.get(k) for k in ("part", "slide_title", "slide_bullets", "narration_text",
                                                  "visual_type", "visual_data", "animation_data") if s.get(k)}}
             for i, s in enumerate(scenes)]
    prompt = f"""Check this lesson script on "{topic}" against the textbook passages.

1. "fixes": ONLY factual errors, wrong arithmetic (recompute every number from its own formula),
   contradictions with the passages, broken mnemonics, sentences that stop part-way. Read each
   sentence literally: which thing is where, each number, sign and charge. "field" is one of
   narration_text, slide_title, slide_bullets, visual_data; give the full corrected value, same
   shape, style and length. Fix every field a mistake is in. [] when nothing is wrong.
2. "diagrams": for every scene with "animation_data": true if it is literally true and shows the
   topic's own idea with nothing essential missing (an arrow A to B says A goes into, becomes or
   causes B); otherwise a corrected {{"type": "graph", "nodes": [2-6 short terms], "edges": [{{"from": "",
   "to": "", "label": "verb"}}]}} from the passages, or false.
3. "doodles": one whiteboard drawing for each of scenes {picks}, picturing exactly what that
   narration says, in the order it says it. Every arrow needs a verb label that reads as a true
   sentence: "<from> <verb> <to>". Things merely listed together are a "list". Format of each plan:
{doodle.FORMAT}
   "cue" is copied from that scene's narration. Use only things the narration names. Every arrow
   must be stated by the narration itself. Formulas must follow the passages' own sign convention.

Return {{"fixes": [{{"scene": 0, "field": "narration_text", "value": "..."}}],
 "diagrams": {{"1": true}}, "doodles": [{{"scene": 0, "plan": {{}}}}]}}

PASSAGES:
{context[:2000]}

SCRIPT:
{json.dumps(shown, ensure_ascii=False)}
"""
    system = "You are a careful NEET subject editor. Output only JSON."
    try:
        raw, provider = await acall_llm("video_check", prompt, json_mode=True, max_tokens=3000, system=system)
    except Exception as exc:
        logger.info("Large-model check unavailable (%s); using the fast one", str(exc)[:80])
        raw, provider = await acall_llm("video_check_fast", prompt, json_mode=True, max_tokens=3000, system=system)
    result = _json(raw)
    for fix in result.get("fixes") or []:
        if not isinstance(fix, dict):
            continue
        i, field, value = fix.get("scene"), fix.get("field"), fix.get("value")
        if isinstance(i, int) and 0 <= i < len(scenes) and _valid_fix(scenes[i], field, value):
            logger.info("Script check corrected %s of scene %s", field, i + 1)
            scenes[i][field] = value
    verdicts = result.get("diagrams") if isinstance(result.get("diagrams"), dict) else {}
    for i, scene in enumerate(scenes):
        verdict = verdicts.get(str(i))
        if not scene.get("animation_data") or verdict is True or verdict is None:
            continue
        good = isinstance(verdict, dict) and pick_template({"animation_data": verdict})
        scene["animation_data"] = verdict if good else None
        scene["diagram_rejected"] = not good
        logger.info("Script check %s the diagram of scene %s", "corrected" if good else "dropped", i + 1)
    for d in result.get("doodles") or []:
        if isinstance(d, dict) and d.get("scene") in picks:
            plan = doodle.grounded_plan(d.get("plan"), scenes[d["scene"]].get("narration_text", ""))
            if plan:
                scenes[d["scene"]]["doodle"] = plan
    logger.info("Script checked by %s; doodles on scenes %s", provider,
                [i + 1 for i, s in enumerate(scenes) if s.get("doodle")])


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


def ensure_diagram(scenes, topic):
    """Every lesson has one diagram: if the model gave none, the script's own terms."""
    if not scenes or any(has_diagram(s) or s.get("diagram_rejected") for s in scenes):
        return
    target = next((s for s in scenes if s.get("part") == "CONCEPT"), scenes[min(1, len(scenes) - 1)])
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


def _mathtext(latex):
    """LaTeX commands matplotlib's typesetter does not know."""
    latex = re.sub(r"\\x(right|left)arrow(\[[^\]]*\])?\{[^}]*\}", lambda m: "\\" + m[1] + "arrow ", latex)
    return latex.replace("\\ce", "").replace("\\text{", "\\mathrm{").replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")


def readable(scenes):
    """Slide text without symbols the slide font cannot draw, and real powers."""
    for scene in scenes:
        if scene.get("formula_latex"):
            scene["formula_latex"] = _mathtext(str(scene["formula_latex"]))
        scene["slide_title"] = _readable(scene.get("slide_title", ""))
        scene["slide_bullets"] = [_readable(b) for b in scene.get("slide_bullets") or []]
        scene["narration_text"] = re.sub(r"\^\{?([+-]?\d+)\}?", lambda m: m[1].translate(_SUP),
                                         str(scene.get("narration_text", "")))


async def illustrate(scenes, topic, context):
    """Plan visuals after script corrections, in small batches to avoid truncated JSON."""
    from app.video import vector_scene

    eligible = [(i, s) for i, s in enumerate(scenes)
                if not s.get("image_path") and not s.get("formula_latex")
                and not (isinstance(s.get("animation_data"), dict)
                         and s["animation_data"].get("type") in ("plot", "orbit"))]
    for offset in range(0, len(eligible), 2):
        batch = eligible[offset:offset + 2]
        script = [{"scene": i, "title": s.get("slide_title"), "speech": s.get("narration_text")} for i, s in batch]
        prompt = (f"Illustrate these NCERT lesson scenes on {topic}. Show the mechanism named in the speech. "
                  "For abstract concepts draw a comparison or structural relationship. "
                  "The viewer should see the explanation with the sound muted. "
                  "Use only facts supported by the passages. Return JSON {plans:[{scene,vector_scene}]}. "
                  + vector_scene.FORMAT + "\nPassages: " + context[:4200] + "\nScript: " + json.dumps(script))
        try:
            raw, _ = await acall_llm("video_script", prompt, json_mode=True, max_tokens=3400,
                                     system="You draw scientific teaching diagrams. Return only JSON.")
            allowed = dict(batch)
            for entry in _json(raw).get("plans", []):
                if not isinstance(entry, dict) or type(entry.get("scene")) is not int:
                    continue
                target = allowed.get(entry["scene"])
                if target is None:
                    continue
                candidate = entry.get("vector_scene")
                if vector_scene.plan({"vector_scene": candidate}, [], 1):
                    target["vector_scene"] = candidate
        except Exception as exc:
            logger.warning("Illustration planning unavailable (%s)", type(exc).__name__)
            break


async def improve_scenes(scenes, topic, context, written_by_ai=True):
    context = context or ""
    if written_by_ai:
        drop_unsourced_definitions(scenes, context)
        ensure_diagram(scenes, topic)
        if is_task_configured("video_check"):
            try:
                await asyncio.wait_for(check_and_plan(scenes, topic, context), CHECK_SECONDS)
            except Exception as exc:
                logger.warning("Script check skipped: %s", exc or type(exc).__name__)
    from app.video.doodle import ensure_one

    for step in (lambda: ensure_diagram(scenes, topic), lambda: ensure_one(scenes),
                 lambda: speakable(scenes), lambda: readable(scenes)):
        try:
            step()
        except Exception:
            logger.exception("A scene finishing step failed; continuing")
    if context and is_task_configured("video_script"):
        try:
            await asyncio.wait_for(illustrate(scenes, topic, context), timeout=90)
        except asyncio.TimeoutError:
            logger.info("Illustration planning timed out; retaining completed illustrations")
    return scenes
