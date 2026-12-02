"""Render the slide's visual panel as a Manim animation.

Manim runs in its own Python environment (MANIM_PYTHON, or a manimenv folder
beside backend/), so its heavy dependencies never touch the backend's. When
there is none, or a render fails, callers get None and the static
slide visual is used instead — a video is never lost because of Manim.

Output is a transparent PNG sequence sized to the panel, cached by a hash of
the spec so the same scene is drawn only once.
"""

import glob
import hashlib
import json
import logging
import math
import os
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

TEMPLATE_FILE = str(Path(__file__).with_name("manim_templates.py"))
DOODLE_FILE = str(Path(__file__).with_name("doodle_templates.py"))
PANEL_FPS = 12
SCENE_CLASS = {
    "doodle": "Doodle",
    "process": "ProcessFlow", "comparison": "Comparison", "checklist": "Checklist", "board": "Board",
    "graph": "Graph", "plot": "Plot", "orbit": "Orbit",
}


def manim_python():
    """MANIM_PYTHON, or the manimenv folder beside backend/; None when off or absent."""
    if os.environ.get("VIDEO_MANIM", "1") == "0":
        return None
    root = Path(__file__).resolve().parents[3] / "manimenv"
    for path in (os.environ.get("MANIM_PYTHON", "").strip(),
                 root / "Scripts" / "python.exe", root / "bin" / "python"):
        if path and Path(path).is_file():
            return str(path)
    return None


def _terms(value, limit, chars=60):
    if not isinstance(value, list):
        return []
    return [str(v).strip()[:chars] for v in value if isinstance(v, (str, int, float)) and str(v).strip()][:limit]


def _title(d):
    return str(d.get("title") or "").strip()[:48]


def _graph(d):
    nodes = list(dict.fromkeys(_terms(d.get("nodes"), 6, 28)))
    edges, seen = [], set()
    for e in d.get("edges") if isinstance(d.get("edges"), list) else []:
        if not isinstance(e, dict):
            continue
        a, b = str(e.get("from", "")).strip()[:28], str(e.get("to", "")).strip()[:28]
        if a in nodes and b in nodes and a != b and (a, b) not in seen:
            seen.add((a, b))
            edges.append({"from": nodes.index(a), "to": nodes.index(b),
                          "label": str(e.get("label") or "").strip()[:18]})
    return {"nodes": nodes, "edges": edges[:8]} if len(nodes) >= 2 and edges else None


def _plot(d):
    pts = []
    for p in (d.get("points") if isinstance(d.get("points"), list) else [])[:40]:
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError, KeyError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        pts.append([x, y])
    pts.sort()
    x_label, y_label = str(d.get("x_label") or "").strip(), str(d.get("y_label") or "").strip()
    if len(pts) < 3 or pts[0][0] == pts[-1][0] or not (x_label and y_label):
        return None
    return {"points": pts, "x_label": x_label[:30], "y_label": y_label[:30], "title": _title(d)}


def _orbit(d):
    rings = []
    for r in (d.get("rings") if isinstance(d.get("rings"), list) else [])[:4]:
        try:
            count = int(r["count"])
        except (TypeError, ValueError, KeyError):
            return None
        if not 1 <= count <= 32:
            return None
        rings.append({"label": str(r.get("label") or "").strip()[:24], "count": count})
    center = str(d.get("center") or "").strip()[:24]
    return {"center": center, "rings": rings, "title": _title(d)} if center and rings else None


def pick_template(scene: dict):
    """(template, cleaned data) from the scene's own content, or None.

    Chosen by the shape of the data, never by topic name. The data comes from a
    language model, so it is treated as plain content and never executed.
    """
    anim = scene.get("animation_data")
    if isinstance(anim, dict):
        kind = str(anim.get("type", "")).lower()
        data = {"graph": _graph, "plot": _plot, "orbit": _orbit}.get(kind, lambda _d: None)(anim)
        if data:
            return kind, data

    kind = str(scene.get("visual_type", "")).lower()
    d = scene.get("visual_data")
    d = d if isinstance(d, dict) else {}
    if kind == "formula" and scene.get("formula_latex"):
        return "board", {"steps": [str(scene["formula_latex"]).strip().strip("$")]}
    if kind == "process":
        steps = _terms(d.get("steps"), 4)
        return (kind, {"steps": steps}) if len(steps) >= 2 else None
    if kind in ("checklist", "diagram"):
        items = _terms(d.get("items") or d.get("labels"), 5)
        return ("checklist", {"items": items}) if items else None
    if kind == "comparison":
        out = {}
        for side in ("left", "right"):
            part = d.get(side) if isinstance(d.get(side), dict) else {}
            out[side] = {"title": str(part.get("title") or "").strip()[:30], "points": _terms(part.get("points"), 5)}
        return (kind, out) if all(x["title"] and x["points"] for x in out.values()) else None
    return None


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


def _count(template, data):
    if template == "comparison":
        return len(data["left"]["points"]) + len(data["right"]["points"])
    return len(data.get("edges") or data.get("rings") or data.get("steps") or data.get("items") or [1])


def build_spec(scene: dict, theme: dict, duration: float, size, fps, words=()):
    if not manim_python():
        return None
    # A real textbook figure or a drawn concept diagram is kept as it is.
    if scene.get("image_path") and os.path.exists(scene["image_path"]):
        return None
    if scene.get("diagram_topic") and not scene.get("animation_data"):
        return None
    picked = pick_template(scene)
    if not picked:
        return None
    template, data = picked
    n = _count(template, data)
    beats = [round(0.6 + i * duration * 0.7 / n, 2) for i in range(n)]
    labels = data.get("steps") or data.get("items") or []
    spoken = [(re.sub(r"[^\w]", "", str(w.get("word", "")).casefold()), float(w.get("start", 0))) for w in words]
    for i, label in enumerate(labels[:n]):
        terms = {t for t in re.findall(r"\w+", str(label).casefold()) if len(t) > 3}
        lower = beats[i - 1] + .4 if i else 0
        upper = beats[i + 1] - .4 if i + 1 < n else duration - .4
        match = next((t for word, t in spoken if word in terms and lower <= t <= upper), None)
        if match is not None:
            beats[i] = round(match, 2)
    return {
        "template": template, "data": data, "duration": round(float(duration), 2), "beats": beats,
        "theme": {"accent": _hex(theme["accent"]), "text": _hex(theme["text"]), "bg": _hex(theme["bg"])},
        "size": [int(size[0]) // 2 * 2, int(size[1]) // 2 * 2], "fps": 24 if template in ("plot", "orbit") else int(fps),
    }


def latex_to_svg(latex: str, path: str) -> str:
    """Typeset LaTeX math with matplotlib's mathtext and save the glyphs as SVG paths.

    Manim's own MathTex needs a TeX installation; this needs only matplotlib.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with matplotlib.rc_context({"svg.fonttype": "path", "mathtext.fontset": "dejavusans"}):
        fig = plt.figure(figsize=(0.01, 0.01))
        fig.text(0, 0, f"${latex}$", fontsize=28, color="white")
        fig.savefig(path, format="svg", transparent=True, bbox_inches="tight", pad_inches=0.02)
        plt.close(fig)
    return path


def render_panel(spec: dict, cache_dir: str):
    """Render the spec to PNG frames; return the sorted frame paths or None."""
    py = manim_python()
    if not spec or not py:
        return None
    doodle = spec["template"] == "doodle"
    template_file = DOODLE_FILE if doodle else TEMPLATE_FILE
    source = Path(template_file).read_text(encoding="utf-8")
    key = hashlib.sha1((json.dumps(spec, sort_keys=True) + source).encode("utf-8")).hexdigest()[:16]
    out_dir = Path(cache_dir) / key
    done = out_dir / "frames.json"
    if done.exists():
        frames = json.loads(done.read_text(encoding="utf-8"))
        if frames and all(os.path.exists(f) for f in (frames[0], frames[-1])):
            return frames

    out_dir.mkdir(parents=True, exist_ok=True)
    if spec["template"] == "board":
        spec = dict(spec, data=dict(spec["data"]))
        try:
            spec["data"]["svgs"] = [latex_to_svg(x, str(out_dir / f"step{i}.svg"))
                                    for i, x in enumerate(spec["data"]["steps"])]
        except Exception:
            logger.warning("Formula could not be typeset", exc_info=True)
            return None
    spec_path = out_dir / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    w, h = spec["size"]
    cmd = [py, "-m", "manim", "render", template_file, SCENE_CLASS[spec["template"]],
           "--format", "png", *([] if doodle else ["--transparent"]), "--disable_caching", "--progress_bar", "none",
           "-r", f"{w},{h}", "--fps", str(spec["fps"]), "--media_dir", str(out_dir / "media"),
           "-o", "f"]
    env = dict(os.environ, MANIM_SPEC=str(spec_path), PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
    except Exception:
        logger.warning("Manim render could not start", exc_info=True)
        return None
    frames = sorted(glob.glob(str(out_dir / "media" / "images" / "**" / "*.png"), recursive=True))
    if proc.returncode != 0 or not frames:
        logger.warning("Manim render failed (%s): %s", spec["template"], (proc.stderr or proc.stdout)[-800:])
        return None
    want = round(spec["duration"] * spec["fps"])
    if doodle and len(frames) > want > 1:
        # Pencil travel is rounded up to whole frames; play it slightly faster
        # instead of cutting off the last strokes.
        frames = [frames[round(i * (len(frames) - 1) / (want - 1))] for i in range(want)]
    done.write_text(json.dumps(frames), encoding="utf-8")
    return frames
