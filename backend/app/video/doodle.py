"""Doodle scenes: which scenes get one, what is drawn, and where it goes.

The model describes a doodle by meaning (nodes, icons, links, spoken cue words);
this module checks it, fetches the icons and computes every position, so the
model never places anything. No topic is known here. A scene whose doodle is
missing or invalid keeps its normal slide. Set VIDEO_DOODLE=0 to turn it off.

Icons: Tabler Icons (MIT licence) through the keyless Iconify API, cached.
"""

import json
import logging
import os
import re
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

ICON_API = "https://api.iconify.design"
LAYOUTS = ("hub", "flow", "compare")
# The area of the slide that becomes the whiteboard: captions, the teacher and
# (in portrait) the badge and flow strip stay visible.
AREA = {"landscape": (0, 0, 1280, 592), "portrait": (0, 190, 720, 1050)}


def enabled():
    from app.video.manim_renderer import manim_python

    return os.environ.get("VIDEO_DOODLE", "1") != "0" and manim_python() is not None


def candidates(scenes):
    """Indexes of scenes that may be doodled, best first: never the lesson's
    diagram, a formula, a real figure or a definition card."""
    from app.llm.scene_quality import has_diagram

    order = {"EXAMPLE": 0, "HOOK": 1, "CONCEPT": 2, "MEMORY": 3}
    ok = [i for i, s in enumerate(scenes)
          if s.get("part") in order and not has_diagram(s) and not s.get("definition")
          and not (s.get("visual_type") == "formula" and s.get("formula_latex"))]
    return sorted(ok, key=lambda i: (order[scenes[i]["part"]], i))


def how_many(scenes):
    return 1 if len(scenes) <= 3 else 2 if len(scenes) <= 5 else 3


def _text(value, limit):
    return " ".join(str(value or "").replace("$", "").split())[:limit].strip()


def _chem(text):
    """CO2 -> CO₂, so formulas read correctly on the board."""
    if not re.search(r"\d", text):
        return text
    return re.sub(r"(?<=[A-Za-z)\]])(\d+)(?![\w.]*\s*[=/])",
                  lambda m: "".join("₀₁₂₃₄₅₆₇₈₉"[int(d)] for d in m[1]), text) \
        if re.fullmatch(r"[A-Z][A-Za-z0-9()\[\]+\-→ ₀-₉]*", text) and re.search(r"[A-Z][a-z]?\d", text) else text


def clean_plan(raw):
    """A validated plan, or None."""
    if not isinstance(raw, dict) or raw.get("layout") not in LAYOUTS:
        return None
    nodes, names = [], {}
    for n in raw.get("nodes") if isinstance(raw.get("nodes"), list) else []:
        if not isinstance(n, dict) or not _text(n.get("label"), 26):
            continue
        label = _text(n.get("label"), 26)
        if label.lower() in names or len(nodes) >= 6:
            continue
        names[label.lower()] = len(nodes)
        nodes.append({"label": _chem(label), "icon": re.sub(r"[^a-z0-9-]", "", _text(n.get("icon"), 24).lower()),
                      "cue": _text(n.get("cue"), 30),
                      "side": n.get("side") if n.get("side") in ("in", "out", "center", "left", "right") else ""})
    links = []
    for e in raw.get("links") if isinstance(raw.get("links"), list) else []:
        if not isinstance(e, dict):
            continue
        a, b = (names.get(_text(e.get(k), 26).lower()) for k in ("from", "to"))
        if a is not None and b is not None and a != b and (a, b) not in [(x["from"], x["to"]) for x in links]:
            links.append({"from": a, "to": b, "label": _chem(_text(e.get("label"), 16))})
    layout = raw["layout"]
    if layout == "hub":
        centers = [n for n in nodes if n["side"] == "center"]
        ins = [n for n in nodes if n["side"] == "in"]
        outs = [n for n in nodes if n["side"] == "out"]
        if len(centers) != 1 or not (ins or outs) or len(ins) > 3 or len(outs) > 3 or \
                len(centers) + len(ins) + len(outs) != len(nodes):
            return None
        c = nodes.index(centers[0])
        links = [e for e in links if c in (e["from"], e["to"])]
        if not links:
            links = [{"from": i, "to": c, "label": ""} if n["side"] == "in" else {"from": c, "to": i, "label": ""}
                     for i, n in enumerate(nodes) if i != c]
    elif layout == "flow":
        if not 2 <= len(nodes) <= 5:
            return None
        labels = {(e["from"], e["to"]): e["label"] for e in links}
        links = [{"from": i, "to": i + 1, "label": labels.get((i, i + 1), "")} for i in range(len(nodes) - 1)]
    else:
        left = [n for n in nodes if n["side"] == "left"]
        right = [n for n in nodes if n["side"] == "right"]
        if not (1 <= len(left) <= 3 and 1 <= len(right) <= 3) or len(left) + len(right) != len(nodes):
            return None
        links = []
    return {"layout": layout, "nodes": nodes, "links": links[:6], "footer": _chem(_text(raw.get("footer"), 60))}


FORMAT = """{"layout": "hub" | "flow" | "compare",
 "nodes": [{"label": "1-3 words", "icon": "leaf", "cue": "word from the narration", "side": "in|center|out|left|right"}],
 "links": [{"from": "label", "to": "label", "label": "optional short verb"}],
 "footer": "optional key line or equation, max 60 characters"}
  hub: exactly one "center" node, 1-3 "in" nodes (what goes in / acts on it), 0-3 "out" nodes (what comes out).
  flow: 2-5 nodes in order; no side needed. For steps, stages or cause and effect.
  compare: 1-3 "left" and 1-3 "right" nodes; the first node on each side is its heading.
  2-6 nodes in all."""


async def add_doodles(scenes, topic, context):
    """Attach a checked doodle plan to the few scenes that suit one."""
    from app.llm.llm_router import acall_llm, is_task_configured, parse_json

    if not scenes or not enabled() or not is_task_configured("video_script"):
        return scenes
    picks = candidates(scenes)[:how_many(scenes)]
    if not picks:
        return scenes
    shown = [{"scene": i, "part": scenes[i].get("part"), "title": scenes[i].get("slide_title"),
              "bullets": scenes[i].get("slide_bullets"), "narration": scenes[i].get("narration_text")} for i in picks]
    try:
        raw, provider = await acall_llm("video_script", f"""Plan one whiteboard doodle for EACH scene below of a lesson on "{topic}".
It is drawn while the narration is spoken and must picture exactly what that narration says.

Each doodle:
{FORMAT}

Rules:
- Use only facts in the narration or the passages. Put nodes in the order they are spoken.
- "cue" is one word copied from that scene's narration, said when the node should appear.
- "icon" is a plain common object name in English from a line-icon set (sun, leaf, droplet, flame,
  bulb, battery, magnet, atom, flask, heart, lungs, cell, dna, planet, rocket, apple, hammer, bolt,
  cloud, car, ...) that clearly means the label. Leave it "" when no object fits; never force one.
- Choose the layout that is literally true: an arrow means "goes into", "becomes" or "causes".
- Two different scenes should not draw the same thing.

Return {{"doodles": [{{"scene": 0, "plan": {{...}}}}]}}.

PASSAGES:
{context[:3500]}

SCENES:
{json.dumps(shown, ensure_ascii=False)}
""", json_mode=True, system="You plan accurate, simple science whiteboard drawings. Output only JSON.")
        plans = {}
        for d in parse_json(raw).get("doodles") or []:
            plan = clean_plan(d.get("plan")) if isinstance(d, dict) else None
            if plan and d.get("scene") in picks:
                plans[d["scene"]] = plan
        if not plans:
            return scenes

        raw, _ = await acall_llm("video_script", f"""Check these whiteboard drawings for a lesson on "{topic}". An arrow
from A to B tells the student "A goes into / becomes / causes B". Reject a drawing with a false or
backwards arrow, a wrong label, an icon that would mislead, or anything its narration contradicts.
Return {{"keep": [scene numbers that are fully correct]}}.

{json.dumps([{"scene": i, "narration": scenes[i].get("narration_text"), "drawing": p} for i, p in plans.items()], ensure_ascii=False)}
""", json_mode=True, system="You are a careful NEET subject editor. Output only JSON.")
        keep = parse_json(raw).get("keep")
        keep = keep if isinstance(keep, list) else []
        for i, plan in plans.items():
            if i in keep:
                scenes[i]["doodle"] = plan
        logger.info("Doodles for %r by %s: planned %s, kept %s", topic, provider, sorted(plans), keep)
    except Exception as exc:
        logger.warning("Doodles skipped: %s", exc)
    return scenes


# -- icons ------------------------------------------------------------------

def icon_svg(name, cache_dir):
    """Local path of a Tabler outline icon called ``name``, or None."""
    if not name:
        return None
    cache = Path(cache_dir)
    path, miss = cache / f"{name}.svg", cache / f"{name}.none"
    if path.exists():
        return str(path)
    if miss.exists():
        return None
    try:
        cache.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=12, headers={"User-Agent": "edu-video/1.0"}) as client:
            found = name
            r = client.get(f"{ICON_API}/tabler/{name}.svg")
            if r.status_code == 404:
                # Only a variant of the same object counts (plant -> plant-2).
                hits = client.get(f"{ICON_API}/search", params={"query": name, "prefix": "tabler", "limit": 32}).json()
                options = [h.split(":", 1)[1] for h in hits.get("icons", [])]
                found = next((o for o in options if re.fullmatch(re.escape(name) + r"-\d", o)), None)
                r = client.get(f"{ICON_API}/tabler/{found}.svg") if found else None
            if r is None or r.status_code == 404:
                miss.write_text("")
                return None
            r.raise_for_status()
            svg = r.text
            if len(svg) > 20_000 or not svg.lstrip().startswith("<svg") or re.search(r"<!|<script|href", svg, re.I):
                return None
            path.write_text(svg.replace("currentColor", "#22262e"), encoding="utf-8")
            return str(path)
    except Exception as exc:
        logger.info("Icon %s unavailable: %s", name, exc)
        return None


# -- layout (pixels, origin top-left of the board) ----------------------------

def _grid(plan, W, H, top, bottom):
    """Centre and size of every node."""
    nodes, portrait = plan["nodes"], H > W
    boxes = [None] * len(nodes)
    h_all = bottom - top

    def spread(idx, along, fixed, start, end, size):
        step = (end - start) / max(1, len(idx))
        for k, i in enumerate(idx):
            c = start + step * (k + 0.5)
            boxes[i] = ((c, fixed) if along == "x" else (fixed, c), size)

    if plan["layout"] == "hub":
        side = {s: [i for i, n in enumerate(nodes) if n["side"] == s] for s in ("in", "center", "out")}
        if portrait:
            n_row = max(len(side["in"]), len(side["out"]), 1)
            size = (min(200, W / n_row - 36), h_all * 0.25)
            spread(side["in"], "x", top + h_all * 0.13, 20, W - 20, size)
            spread(side["out"], "x", bottom - h_all * 0.13, 20, W - 20, size)
            boxes[side["center"][0]] = ((W / 2, top + h_all / 2), (250, h_all * 0.28))
        else:
            n_col = max(len(side["in"]), len(side["out"]), 1)
            size = (230, min(190, h_all / n_col - 12))
            spread(side["in"], "y", W * 0.15, top, bottom, size)
            spread(side["out"], "y", W * 0.85, top, bottom, size)
            boxes[side["center"][0]] = ((W / 2, top + h_all / 2), (270, min(260, h_all * 0.7)))
    elif plan["layout"] == "flow":
        idx = list(range(len(nodes)))
        if portrait:
            spread(idx, "y", W / 2, top, bottom, (330, h_all / len(idx) - 52))
        else:
            spread(idx, "x", top + h_all * 0.48, 20, W - 20, ((W - 40) / len(idx) - 74, min(230, h_all * 0.62)))
    else:
        for s, x in (("left", W * 0.27), ("right", W * 0.73)):
            idx = [i for i, n in enumerate(nodes) if n["side"] == s]
            spread(idx, "y", x, top, bottom, (min(300, W * 0.42), min(190, h_all / len(idx) - 12)))
    return boxes


def _edge(box, has_icon, toward):
    """Where the line from a node towards ``toward`` leaves the node."""
    (x, y), (w, h) = box
    hw, hh = (w * 0.5, h * 0.5) if has_icon else (w * 0.5, 40)
    hw = min(hw, 115) if has_icon else hw
    dx, dy = toward[0] - x, toward[1] - y
    t = min((hw + 10) / (abs(dx) + 1e-6), (hh + 8) / (abs(dy) + 1e-6))
    return (x + dx * t, y + dy * t)


def build_spec(scene, words, duration, orientation, fps, icon_dir):
    """Renderer spec for a scene's doodle, or None."""
    plan = scene.get("doodle")
    if not plan or not enabled():
        return None
    x0, y0, x1, y1 = AREA[orientation]
    W, H = x1 - x0, y1 - y0
    top, bottom = 96, H - (84 if plan["footer"] else 24)
    boxes = _grid(plan, W, H, top, bottom)

    spoken = [(re.sub(r"[^\w]", "", str(w.get("word", "")).lower()), float(w.get("start", 0.0))) for w in words or []]

    def cue_time(cue):
        parts = re.sub(r"[^\w ]", " ", cue.lower()).split()
        return next((t for w, t in spoken if parts and w and (w == parts[0] or (len(parts[0]) > 3 and w.startswith(parts[0])))), None)

    order = list(range(len(plan["nodes"])))
    times = []
    for k, i in enumerate(order):
        t = cue_time(plan["nodes"][i]["cue"])
        times.append(max(0.0, t - 0.25) if t is not None else 0.8 + duration * 0.75 * k / len(order))

    nodes = []
    for i, n in enumerate(plan["nodes"]):
        box = boxes[i]
        svg = icon_svg(n["icon"], icon_dir)
        heading = plan["layout"] == "compare" and [m["side"] for m in plan["nodes"][:i]].count(n["side"]) == 0
        nodes.append({"label": n["label"], "svg": svg, "at": box[0], "wh": box[1], "time": round(times[i], 2),
                      "px": 30 if heading else 24, "color": i if plan["layout"] != "compare" else int(n["side"] == "right")})
    links = []
    for e in plan["links"]:
        A, B = nodes[e["from"]], nodes[e["to"]]
        a = _edge((A["at"], A["wh"]), A["svg"], B["at"])
        b = _edge((B["at"], B["wh"]), B["svg"], A["at"])
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        flat = abs(b[0] - a[0]) > abs(b[1] - a[1])
        length = abs(b[0] - a[0]) if flat else 170
        label = e["label"] if length >= 70 else ""
        links.append({"from": e["from"], "to": e["to"], "a": a, "b": b, "label": label, "lw": max(60, length),
                      "lat": (mid[0], mid[1] - 22) if flat else (mid[0] + 95, mid[1])})
    footer = {"text": plan["footer"], "at": (W / 2, H - 42), "px": 27, "w": W - 80,
              "time": round(duration * 0.8, 2)} if plan["footer"] else None
    return {
        "template": "doodle", "duration": round(float(duration), 2), "fps": int(fps), "size": [W // 2 * 2, H // 2 * 2],
        "title": {"text": _text(scene.get("slide_title"), 48), "at": (W / 2, 48), "px": 34, "w": W - 100},
        "nodes": nodes, "links": links, "footer": footer,
    }
