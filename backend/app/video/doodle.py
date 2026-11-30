"""Doodle scenes: which scenes get one, what is drawn, and where it goes.

The model describes a doodle by meaning (nodes, links, spoken cue words); this
module checks it against the narration, picks the icons and computes every
position, so the model never places or illustrates anything. No topic is known
here. A scene whose doodle is missing or not grounded keeps its normal slide.
Set VIDEO_DOODLE=0 to turn it off.

Icons: Tabler Icons (MIT licence), in the icons folder.
"""

import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

ICON_DIR = Path(__file__).with_name("icons")
LAYOUTS = ("hub", "flow", "compare", "list")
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
    return 1 if len(scenes) <= 3 else 2


def _text(value, limit):
    return " ".join(str(value or "").replace("$", "").replace("‑", "-").split())[:limit].strip()


def _chem(text):
    """CO2 -> CO₂, so formulas read correctly on the board."""
    if not re.search(r"\d", text):
        return text
    return re.sub(r"(?<=[A-Za-z)\]])(\d+)(?![\w.]*\s*[=/])",
                  lambda m: "".join("₀₁₂₃₄₅₆₇₈₉"[int(d)] for d in m[1]), text) \
        if re.fullmatch(r"[A-Z][A-Za-z0-9()\[\]+\-→ ₀-₉]*", text) and re.search(r"[A-Z][a-z]?\d", text) else text


def _verb(value):
    """A short arrow label, or nothing rather than a cut-off one."""
    text = _text(value, 40)
    return _chem(text) if len(text) <= 16 else ""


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
        nodes.append({"label": _chem(label), "cue": _text(n.get("cue"), 30),
                      "side": n.get("side") if n.get("side") in ("in", "out", "center", "left", "right") else ""})
    links = []
    for e in raw.get("links") if isinstance(raw.get("links"), list) else []:
        if not isinstance(e, dict):
            continue
        a, b = (names.get(_text(e.get(k), 26).lower()) for k in ("from", "to"))
        if a is not None and b is not None and a != b and (a, b) not in [(x["from"], x["to"]) for x in links]:
            links.append({"from": a, "to": b, "label": _verb(e.get("label"))})
    layout = raw["layout"]
    # An arrow needs a verb. Without one the things are only listed together, and
    # an arrow would claim a relation nobody stated.
    links = [e for e in links if e["label"]]
    if layout == "hub":
        # Only arrows that run in -> centre -> out, as they are drawn.
        rank = {"in": 0, "center": 1, "out": 2}
        links = [e for e in links
                 if rank.get(nodes[e["from"]]["side"], 9) + 1 == rank.get(nodes[e["to"]]["side"], -9)]
        if len(links) != len(nodes) - 1:
            layout = "list"
    elif layout == "flow":
        pairs = [(e["from"], e["to"]) for e in links]
        if not all((i, i + 1) in pairs for i in range(len(nodes) - 1)):
            layout = "list"
    if layout == "hub":
        centers = [n for n in nodes if n["side"] == "center"]
        ins = [n for n in nodes if n["side"] == "in"]
        outs = [n for n in nodes if n["side"] == "out"]
        if len(centers) != 1 or not (ins or outs) or len(ins) > 3 or len(outs) > 3 or \
                len(centers) + len(ins) + len(outs) != len(nodes):
            return None
    elif layout == "flow":
        if not 2 <= len(nodes) <= 5:
            return None
        labels = {(e["from"], e["to"]): e["label"] for e in links}
        links = [{"from": i, "to": i + 1, "label": labels.get((i, i + 1), "")} for i in range(len(nodes) - 1)]
    elif layout == "list":
        if not 2 <= len(nodes) <= 6:
            return None
        links = []
    else:
        left = [n for n in nodes if n["side"] == "left"]
        right = [n for n in nodes if n["side"] == "right"]
        if not (1 <= len(left) <= 3 and 1 <= len(right) <= 3) or len(left) + len(right) != len(nodes):
            return None
        links = []
    return {"layout": layout, "nodes": nodes, "links": links[:6], "footer": _chem(_text(raw.get("footer"), 60))}


FORMAT = """{"layout": "hub" | "flow" | "compare" | "list",
 "nodes": [{"label": "1-3 words", "cue": "word from the narration", "side": "in|center|out|left|right"}],
 "links": [{"from": "label", "to": "label", "label": "verb, max 16 letters"}],
 "footer": "optional key line or equation, max 60 characters"}
  hub: exactly one "center" node, 1-3 "in" nodes (what goes in / acts on it), 0-3 "out" nodes (what comes out).
  flow: 2-5 nodes in order; no side needed. For steps, stages or cause and effect.
  compare: 1-3 "left" and 1-3 "right" nodes; the first node on each side is its heading.
  list: 2-6 things side by side with no arrows. For kinds, examples or parts.
  2-6 nodes in all."""


def from_slide(scene):
    """A doodle of what the slide already shows, so it adds no new claim."""
    data = scene.get("visual_data") if isinstance(scene.get("visual_data"), dict) else {}
    kind = scene.get("visual_type")
    if kind == "comparison":
        nodes = []
        for side in ("left", "right"):
            part = data.get(side) if isinstance(data.get(side), dict) else {}
            points = part.get("points") if isinstance(part.get("points"), list) else []
            nodes += [{"label": x, "cue": x, "side": side} for x in [part.get("title"), *points[:2]]]
        if any(len(str(n["label"] or "")) > 26 for n in nodes):
            return None
        return clean_plan({"layout": "compare", "nodes": nodes})
    if kind == "process":
        steps = data.get("steps") if isinstance(data.get("steps"), list) else []
        if any(len(str(x)) > 26 for x in steps):
            return None
        return clean_plan({"layout": "list", "nodes": [{"label": x, "cue": x} for x in steps[:5]]})
    return None


def ensure_one(scenes):
    if not enabled() or any(s.get("doodle") for s in scenes):
        return
    for i in candidates(scenes):
        plan = from_slide(scenes[i])
        if plan:
            scenes[i]["doodle"] = plan
            return


def _words(text):
    return re.findall(r"[a-z0-9₀-₉]+", str(text).lower())


def _said(term, narration_words):
    """Is a content word of ``term`` in the narration (singular/plural alike)?"""
    stems = {w[:5] if len(w) > 4 else w.rstrip("s") for w in narration_words}
    return any((w[:5] if len(w) > 4 else w.rstrip("s")) in stems for w in _words(term) if len(w) > 2 or w.isupper()) \
        or any(w in narration_words for w in _words(term))


def grounded_plan(raw, narration):
    """The plan, only if its narration really says what it draws: every node is
    named in it, and steps come in the spoken order."""
    plan = clean_plan(raw)
    if not plan:
        return None
    spoken = _words(narration)
    for n in plan["nodes"]:
        if not (_said(n["label"], spoken) or _said(n["cue"], spoken)):
            return None
    if plan["layout"] == "flow":
        at = [next((k for k, w in enumerate(spoken) if _words(n["cue"])[:1] == [w]), None) for n in plan["nodes"]]
        if None in at or at != sorted(at):
            return None
    if plan["footer"] and sum(_said(w, spoken) for w in _words(plan["footer"])) < len(_words(plan["footer"])) * 0.6:
        plan["footer"] = ""
    return plan


# -- icons ------------------------------------------------------------------

# Words that name something a line icon shows unmistakably. Anything else is
# drawn as a labelled box: a wrong picture teaches a wrong thing.
ICONS = {
    "sun": "sun", "sunlight": "sun", "light": "bulb", "bulb": "bulb", "lamp": "bulb", "moon": "moon", "night": "moon",
    "water": "droplet", "blood": "droplet", "drop": "droplet", "bile": "droplet", "juice": "droplet", "rain": "cloud-rain",
    "cloud": "cloud", "air": "wind", "wind": "wind", "fire": "flame", "heat": "flame", "flame": "flame", "burning": "flame",
    "temperature": "temperature", "ice": "snowflake", "leaf": "leaf", "leaves": "leaf", "plant": "plant-2", "plants": "plant-2",
    "tree": "trees", "flower": "flower", "seed": "seeding", "seedling": "seeding", "apple": "apple", "fruit": "apple",
    "food": "apple", "fish": "fish", "egg": "egg", "dog": "dog", "cat": "cat", "horse": "horse", "bird": "feather",
    "feather": "feather", "heart": "heart", "lung": "lungs", "lungs": "lungs", "brain": "brain", "bone": "bone",
    "eye": "eye", "ear": "ear", "tooth": "dental", "teeth": "dental", "virus": "virus",
    "dna": "dna", "gene": "dna", "genes": "dna", "atom": "atom", "flask": "flask", "acid": "flask", "solution": "flask",
    "battery": "battery", "magnet": "magnet", "electricity": "bolt", "electric": "bolt",
    "current": "bolt", "lightning": "bolt", "energy": "bolt", "wire": "plug", "plug": "plug", "nuclear": "radioactive",
    "uranium": "radioactive", "radioactive": "radioactive", "radioactivity": "radioactive", "earth": "world", "globe": "world",
    "planet": "planet", "planets": "planet", "star": "star", "stars": "star", "rocket": "rocket", "satellite": "satellite",
    "car": "car", "bicycle": "bike", "train": "train", "ship": "ship", "boat": "sailboat", "ball": "ball-football",
    "hammer": "hammer", "iron": "hammer", "tool": "tools", "tools": "tools", "scale": "scale", "weight": "weight",
    "clock": "clock", "time": "clock", "mountain": "mountain", "salt": "salt", "sugar": "candy", "glucose": "candy",
    "diamond": "diamond", "ring": "circle", "camera": "camera", "microscope": "microscope", "telescope": "telescope",
    "running": "run", "person": "user", "man": "user", "student": "user", "factory": "building-factory", "house": "home",
}


def icon_for(label):
    """Icon name for a label, only when one of its words plainly names the thing."""
    words = _words(label)
    # A label about something else ("water potential", "light reactions") is not that thing.
    if len(words) > 2:
        return ""
    return next((ICONS[w] for w in reversed(words) if w in ICONS), "")


def icon_svg(name):
    path = ICON_DIR / f"{name}.svg"
    return str(path) if name and path.exists() else None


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
    elif plan["layout"] == "list":
        cols = 1 if portrait and len(nodes) <= 3 else 2 if portrait else min(3, len(nodes))
        rows = -(-len(nodes) // cols)
        cw, ch = (W - 60) / cols, h_all / rows
        for i in range(len(nodes)):
            in_row = len(nodes) - cols * (rows - 1) if i // cols == rows - 1 else cols
            x0 = 30 + (W - 60 - cw * in_row) / 2
            boxes[i] = ((x0 + cw * (i % cols + 0.5), top + ch * (i // cols + 0.5)),
                        (min(300, cw - 30), min(210, ch - 16)))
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


def _hits_segment(box, a, b):
    """Does the line a-b pass through the (x, y, w, h) box?"""
    x, y, w, h = box
    for k in range(41):
        px, py = a[0] + (b[0] - a[0]) * k / 40, a[1] + (b[1] - a[1]) * k / 40
        if abs(px - x) < w / 2 and abs(py - y) < h / 2:
            return True
    return False


def _label_spot(size, a, b, arrows, taken, W, H):
    """A free place beside the arrow a-b, clear of every arrow, node and label."""
    w, h = size
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    nx, ny = -dy / length, dx / length
    if ny > 0:                      # above the arrow first
        nx, ny = -nx, -ny
    # How far a box reaches towards the line, plus half an arrowhead.
    reach = abs(nx) * w / 2 + abs(ny) * h / 2 + 20
    for extra in (0, 10):
        for part in (0.5, 0.4, 0.6, 0.3, 0.7):
            for side in (1, -1):
                x = a[0] + dx * part + nx * side * (reach + extra)
                y = a[1] + dy * part + ny * side * (reach + extra)
                box = (x, y, w + 8, h + 6)
                if not (w / 2 < x < W - w / 2 and h / 2 < y < H - h / 2):
                    continue
                if any(_hits_segment(box, p, q) for p, q in arrows):
                    continue
                if any(abs(x - t[0]) < (w + t[2]) / 2 + 4 and abs(y - t[1]) < (h + t[3]) / 2 + 4 for t in taken):
                    continue
                return x, y
    return None


def build_spec(scene, words, duration, orientation, fps):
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
        svg = icon_svg(icon_for(n["label"]))
        heading = plan["layout"] == "compare" and [m["side"] for m in plan["nodes"][:i]].count(n["side"]) == 0
        nodes.append({"label": n["label"], "svg": svg, "at": box[0], "wh": box[1], "time": round(times[i], 2),
                      "px": 30 if heading else 24, "color": i if plan["layout"] != "compare" else int(n["side"] == "right")})
    ends = []
    for e in plan["links"]:
        A, B = nodes[e["from"]], nodes[e["to"]]
        ends.append((_edge((A["at"], A["wh"]), A["svg"], B["at"]), _edge((B["at"], B["wh"]), B["svg"], A["at"])))
    taken = [(*n["at"], min(n["wh"][0], len(n["label"]) * 13 + 70), n["wh"][1] if n["svg"] else 84) for n in nodes]
    links = []
    for e, (a, b) in zip(plan["links"], ends):
        size = (len(e["label"]) * 10 + 8, 26)
        spot = _label_spot(size, a, b, ends, taken, W, H) if e["label"] else None
        if spot:
            taken.append((*spot, *size))
        links.append({"from": e["from"], "to": e["to"], "a": a, "b": b,
                      "label": e["label"] if spot else "", "lw": size[0], "lat": spot or a})
    footer = {"text": plan["footer"], "at": (W / 2, H - 42), "px": 27, "w": W - 80,
              "time": round(duration * 0.8, 2)} if plan["footer"] else None
    return {
        "template": "doodle", "duration": round(float(duration), 2), "fps": int(fps), "size": [W // 2 * 2, H // 2 * 2],
        "title": {"text": _text(scene.get("slide_title"), 48), "at": (W / 2, 48), "px": 34, "w": W - 100},
        "nodes": nodes, "links": links, "footer": footer,
    }
