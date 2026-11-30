"""Whiteboard doodle scene: a pencil draws the plan in the MANIM_SPEC JSON file.

Run by the manim CLI in its own environment (see manim_renderer.py), never
imported by the backend. It knows no topic: the plan lists nodes and links, the
positions were computed by doodle.py, and each step is timed to a spoken word.
"""

import json
import os
import random

import numpy as np
from manim import (
    DOWN, UP, FadeIn, ManimColor, Polygon, Scene, SVGMobject, Text, UpdateFromAlphaFunc, VGroup,
    VMobject, config, rate_functions,
)

SPEC = json.load(open(os.environ["MANIM_SPEC"], encoding="utf-8"))
random.seed(7)
config.background_color = "#fdfcf7"
PX = 8.0 / config.pixel_height          # scene units per output pixel
config.frame_height = 8.0
config.frame_width = 8.0 * config.pixel_width / config.pixel_height
INK = "#22262e"
PALETTE = ["#2e7d32", "#1565c0", "#ef6c00", "#6a1b9a", "#00796b", "#c62828"]
SUBS, SUPS = "₀₁₂₃₄₅₆₇₈₉", {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7",
                          "⁸": "8", "⁹": "9", "⁻": "-", "⁺": "+"}


def _font():
    try:
        import manimpango

        have = set(manimpango.list_fonts())
    except Exception:
        return ""
    return next((f for f in ("Patrick Hand", "Segoe Print", "Chalkboard", "Comic Sans MS", "Comic Neue") if f in have), "")


FONT = _font()


def lettering(raw, px, color, max_w):
    """Handwritten text; sub/superscripts are normal glyphs shrunk and shifted,
    because handwriting fonts have none."""
    shown = [ch for ch in raw if not ch.isspace()]
    plain = "".join(str(SUBS.index(c)) if c in SUBS else SUPS.get(c, c) for c in raw)
    m = Text(plain, font=FONT, font_size=48, color=color)
    unit = px * PX / 0.48                 # 48pt capitals are about 0.48 units high
    m.scale(unit)
    if len(shown) == len(m):
        for ch, g in zip(shown, m):
            if ch in SUBS:
                g.scale(0.62).shift(DOWN * 0.14 * unit)
            elif ch in SUPS:
                g.scale(0.62).shift(UP * 0.2 * unit)
    if m.width > max_w * PX:
        m.scale_to_fit_width(max_w * PX)
    return m


def rough(pts, color, width=5, j=0.03):
    out = []
    for a, b in zip(pts, pts[1:]):
        a, b = np.array([a[0], a[1], 0.0]), np.array([b[0], b[1], 0.0])
        k = max(2, int(np.linalg.norm(b - a) / 0.4))
        out += [a + (b - a) * i / k + np.array([random.uniform(-j, j), random.uniform(-j, j), 0]) for i in range(k)]
    out.append(np.array([pts[-1][0], pts[-1][1], 0.0]))
    return VMobject(color=color, stroke_width=width).set_points_smoothly(out)


class Doodle(Scene):
    def construct(self):
        self.t, self.pos = 0.0, np.zeros(3)
        shapes = [([[.16, .34], [1.16, 1.34], [1.34, 1.16], [.34, .16]], "#ffc928"),
                  ([[1.16, 1.34], [1.34, 1.52], [1.52, 1.34], [1.34, 1.16]], "#ff7b9c"),
                  ([[0, 0], [.16, .34], [.34, .16]], "#f1c27d"), ([[0, 0], [.06, .12], [.12, .06]], INK)]
        k = 0.85
        self.pen = VGroup(*[Polygon(*[np.array([x * k, y * k, 0]) for x, y in q], color="#7a5a20", fill_color=c,
                                    fill_opacity=1, stroke_width=1.5) for q, c in shapes]).set_z_index(50)
        self.add(self.pen)
        self.place(self.xy(SPEC["title"]["at"]) - np.array([2, 0, 0]))

        steps = [("title", SPEC["title"], 0.0, 0.9)]
        for i, n in enumerate(SPEC["nodes"]):
            steps.append(("node", n, n["time"], 1.35 if n.get("svg") else 1.2))
            steps += [("link", e, n["time"], 0.55) for e in SPEC["links"] if max(e["from"], e["to"]) == i]
        if SPEC.get("footer"):
            steps.append(("footer", SPEC["footer"], SPEC["footer"]["time"], 1.0))

        # Draw faster rather than run past the narration, leaving time to look.
        # A step takes about 0.5s of pen travel on top of its drawing time.
        hold = min(1.2, SPEC["duration"] * 0.1)
        travel = 0.5
        need = [s[3] for s in steps]
        room = SPEC["duration"] - hold - travel * len(steps)
        self.k = max(0.2, min(1.0, room / sum(need)))
        left = sum(need) * self.k + travel * len(steps)
        for (kind, data, when, cost) in steps:
            latest = SPEC["duration"] - hold - left
            start = max(self.t, min(when, latest))
            if start - self.t > 0.04:
                self.wait(start - self.t, frozen_frame=False)
                self.t = start
            getattr(self, "do_" + kind)(data)
            left -= cost * self.k + travel
        if SPEC["duration"] - self.t > 0.05:
            self.wait(SPEC["duration"] - self.t, frozen_frame=False)

    # positions arrive in pixels, origin top-left
    def xy(self, p):
        return np.array([(p[0] - config.pixel_width / 2) * PX, (config.pixel_height / 2 - p[1]) * PX, 0.0])

    def do_title(self, d):
        self.write(lettering(d["text"], d["px"], INK, d["w"]).move_to(self.xy(d["at"])), 0.8)

    do_footer = do_title

    def do_node(self, n):
        color = PALETTE[n["color"] % len(PALETTE)]
        x, y = n["at"]
        w, h = n["wh"]
        if n.get("svg"):
            icon_h = h * 0.66
            m = SVGMobject(n["svg"], height=icon_h * PX).move_to(self.xy((x, y - h * 0.15)))
            if m.width > w * PX:
                m.scale_to_fit_width(w * PX)
            m.set_fill(opacity=0).set_stroke(color, width=6)
            subs = m.family_members_with_points()
            for s in subs:
                self.draw(s, 0.75 / len(subs))
            big = max(subs, key=lambda s: s.width * s.height)
            self.add(big.copy().set_stroke(width=0).set_fill(color, opacity=0.18).set_z_index(-1))
            label = lettering(n["label"], n["px"], color, w)
            self.write(label.move_to(self.xy((x, y + h * 0.36))), 0.45)
        else:
            label = lettering(n["label"], n["px"], color, w - 34)
            bw, bh = label.width + 0.5, max(label.height + 0.45, 56 * PX)
            cx, cy, _ = self.xy((x, y))
            self.draw(rough([(cx - bw / 2, cy + bh / 2), (cx + bw / 2, cy + bh / 2), (cx + bw / 2, cy - bh / 2),
                             (cx - bw / 2, cy - bh / 2), (cx - bw / 2, cy + bh / 2)], color), 0.6)
            self.write(label.move_to([cx, cy, 0]), 0.5)

    def do_link(self, e):
        a, b = self.xy(e["a"]), self.xy(e["b"])
        u = (b - a) / (np.linalg.norm(b - a) or 1)
        n = np.array([-u[1], u[0], 0])
        self.draw(rough([a, b], INK, 5), 0.3)
        self.draw(rough([b - u * 0.26 + n * 0.17, b, b - u * 0.26 - n * 0.17], INK, 5, 0.01), 0.1)
        if e.get("label"):
            t = lettering(e["label"], 17, INK, e["lw"]).move_to(self.xy(e["lat"]))
            self.play(FadeIn(t), run_time=0.15)
            self.t += 0.15

    # -- pencil -------------------------------------------------------------
    def place(self, p):
        p = np.array(p, float)
        self.pen.shift(p - self.pos)
        self.pos = p

    def goto(self, p):
        rt = 0.09
        p = np.array(p, float)
        self.play(self.pen.animate.shift(p - self.pos), run_time=rt)
        self.pos = p
        self.t += rt

    def draw(self, m, rt):
        rt = max(rt * self.k, 0.05)
        self.goto(m.get_start())
        full = m.copy()
        self.add(m)

        def up(x, a):
            x.pointwise_become_partial(full, 0, max(a, 1e-3))
            self.place(full.point_from_proportion(min(a, 1)))

        self.play(UpdateFromAlphaFunc(m, up), run_time=rt, rate_func=rate_functions.linear)
        self.t += rt

    def write(self, m, rt):
        rt = max(rt * self.k, 0.1)
        left, right = m.get_left(), m.get_right()
        self.goto(left)
        chars = list(m)
        for c in chars:
            c.set_opacity(0)
        self.add(m)

        def up(_, a):
            for i, c in enumerate(chars):
                c.set_opacity(min(1, max(0, a * len(chars) - i)))
            self.place(left + (right - left) * a + UP * m.height * 0.3 * np.sin(a * len(chars) * 4))

        self.play(UpdateFromAlphaFunc(VMobject(), up), run_time=rt, rate_func=rate_functions.linear)
        self.t += rt
