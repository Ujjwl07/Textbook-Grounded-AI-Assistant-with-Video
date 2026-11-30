"""Generic Manim scenes for the slide's visual panel.

No scene knows any topic. Each one draws whatever content the scene plan put in
the JSON file named by MANIM_SPEC, so a new topic needs no new code. The file is
run by the manim CLI in its own environment (see manim_renderer.py) and is never
imported by the backend. Only Text and pre-typeset SVG are used, so no TeX.
"""

import json
import os

from manim import (
    DOWN, LEFT, RIGHT, UP, ORIGIN, Arrow, Circle, Create, Dot, FadeIn, FadeOut, GrowArrow,
    GrowFromCenter, Indicate, Line, MoveAlongPath, RoundedRectangle, Scene, Text, Triangle,
    ValueTracker, VGroup, VMobject, Write, config, rate_functions,
)

SPEC = json.load(open(os.environ["MANIM_SPEC"], encoding="utf-8"))
THEME = SPEC.get("theme", {})
ACCENT = THEME.get("accent", "#FFD54F")
TEXT = THEME.get("text", "#FFFFFF")
HILITE = "#FFD54F" if ACCENT.lower() in ("#ffffff", "#fff") else ACCENT
FONT = SPEC.get("font", "Segoe UI")

# The panel is small (about 470x390 px), so work in a 4-unit-high frame.
config.frame_height = 4.0
config.frame_width = 4.0 * config.pixel_width / config.pixel_height
W = config.frame_width


def T(s, size=22, color=TEXT, weight="NORMAL"):
    return Text(str(s).strip() or "-", font=FONT, font_size=size, color=color, weight=weight)


def wrapped(s, size, max_w, color=TEXT, prefix=""):
    """Word-wrap into lines of one font size (never shrink a single line)."""
    words, lines, cur = str(s).split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and T(prefix + trial, size).width > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    mobs = [T((prefix if i == 0 else "") + ln, size, color) for i, ln in enumerate(lines)]
    group = VGroup(*mobs).arrange(DOWN, aligned_edge=LEFT, buff=0.06)
    if prefix and len(mobs) > 1:
        indent = mobs[0].width - T(lines[0], size).width
        for m in mobs[1:]:
            m.shift(RIGHT * indent)
    return group


class Timed(Scene):
    """Scene that runs its steps at given times and fills the full duration."""

    def setup(self):
        self.clock = 0.0

    def at(self, when, *anims, run_time=0.6):
        gap = when - self.clock
        if gap > 0.02:
            # frozen_frame=False: PNG output skips frozen waits, which would
            # shorten the clip and drift it ahead of the narration.
            self.wait(gap, frozen_frame=False)
            self.clock += gap
        self.play(*anims, run_time=run_time)
        self.clock += run_time

    def finish(self):
        rest = SPEC["duration"] - self.clock
        if rest > 0.05:
            self.wait(rest, frozen_frame=False)

    def beat(self, i, default):
        beats = SPEC.get("beats") or []
        return max(beats[i], self.clock) if i < len(beats) else max(default, self.clock)


class ProcessFlow(Timed):
    """Numbered steps drawn one by one, joined by arrows, each on its bullet beat."""

    def construct(self):
        steps = [str(s) for s in (SPEC["data"].get("steps") or [])][:4] or ["Step 1", "Step 2"]
        n = len(steps)
        h = min(0.72, 3.6 / n - 0.2)
        gap = (3.7 - n * h) / max(1, n - 1) if n > 1 else 0
        top = 1.85 - h / 2
        boxes = []
        for i, s in enumerate(steps):
            y = top - i * (h + gap)
            box = RoundedRectangle(corner_radius=0.12, width=W - 0.4, height=h, color=TEXT,
                                   stroke_width=2, fill_color=TEXT, fill_opacity=0.12).move_to(UP * y)
            num = Circle(radius=h * 0.3, color=HILITE, fill_opacity=1).move_to(box.get_left() + RIGHT * 0.35)
            nlab = T(i + 1, 18, "#1a1a1a", "BOLD").move_to(num)
            label = wrapped(s, 16, W - 1.3)
            if label.height > h - 0.1:
                label.scale_to_fit_height(h - 0.1)
            label.next_to(num, RIGHT, buff=0.2)
            boxes.append(VGroup(box, num, nlab, label))
        default = 0.4
        for i, b in enumerate(boxes):
            when = self.beat(i, default)
            if i:
                arrow = Arrow(boxes[i - 1].get_bottom(), b.get_top(), buff=0.03, color=HILITE,
                              stroke_width=4, max_tip_length_to_length_ratio=0.5)
                self.at(when, GrowArrow(arrow), run_time=0.3)
            self.at(self.clock, FadeIn(b[0], shift=RIGHT * 0.3), GrowFromCenter(b[1]), FadeIn(b[2]), run_time=0.45)
            self.at(self.clock, Write(b[3]), run_time=0.7)
            default = self.clock + 1.5
        self.at(self.clock + 0.8, *[Indicate(b[1], color=TEXT, scale_factor=1.3) for b in boxes], run_time=1.0)
        self.finish()


class Comparison(Timed):
    """Two cards slide in from the sides, then their points are written in turn."""

    def construct(self):
        data = SPEC["data"]
        cards = []
        for side, key, color in ((-1, "left", HILITE), (1, "right", TEXT)):
            part = data.get(key) or {}
            cw = W / 2 - 0.38
            head = T(part.get("title", ""), 30, color, "BOLD")
            if head.width > cw - 0.3:
                head.scale_to_fit_width(cw - 0.3)
            pts = VGroup(*[wrapped(p, 16, cw - 0.4, prefix="• ") for p in (part.get("points") or [])[:5]])
            pts.arrange(DOWN, aligned_edge=LEFT, buff=0.2)
            card_h = min(3.8, head.height + pts.height + 0.95)
            card = RoundedRectangle(corner_radius=0.15, width=cw, height=card_h,
                                    color=color, stroke_width=3, fill_color=color, fill_opacity=0.1)
            card.move_to(RIGHT * side * (W / 4))
            head.move_to(card.get_top() + DOWN * (0.3 + head.height / 2))
            pts.next_to(head, DOWN, buff=0.3).align_to(card, LEFT).shift(RIGHT * 0.18)
            cards.append((card, head, pts, side))
        vs = VGroup(Circle(radius=0.24, color=HILITE, fill_opacity=1), T("vs", 15, "#1a1a1a", "BOLD"))
        for card, head, _pts, side in cards:
            self.at(self.clock if self.clock > 0 else 0.3,
                    FadeIn(VGroup(card, head), shift=RIGHT * -side * 1.2), run_time=0.6)
        vs.move_to(UP * cards[0][0].get_center()[1])
        self.at(self.clock, GrowFromCenter(vs), run_time=0.4)
        i = 0
        for _card, _head, pts, _side in cards:
            for p in pts:
                self.at(self.beat(i, self.clock + 0.5), Write(p), run_time=0.5)
                i += 1
        self.at(self.clock + 0.5, Indicate(cards[0][1]), Indicate(cards[1][1]), run_time=1.0)
        self.finish()


class Alert(Timed):
    """A warning sign is drawn, pulses, and the caption is written under it."""

    def construct(self):
        tri = Triangle(color=HILITE, stroke_width=8).scale(1.1).shift(UP * 0.35)
        bang = T("!", 64, HILITE, "BOLD").move_to(tri.get_center() + DOWN * 0.12)
        cap = T(SPEC["data"].get("caption", "Common trap"), 20, TEXT, "BOLD")
        if cap.width > W - 0.4:
            cap.scale_to_fit_width(W - 0.4)
        cap.to_edge(DOWN, buff=0.35)
        self.at(0.3, Create(tri), run_time=0.9)
        self.at(self.clock, FadeIn(bang, scale=2.0), run_time=0.4)
        self.at(self.clock + 0.2, Write(cap), run_time=0.8)
        t = self.clock + 1.0
        while t + 1.0 < SPEC["duration"] - 0.5:
            self.at(t, Indicate(VGroup(tri, bang), color=TEXT, scale_factor=1.12), run_time=0.8)
            t = self.clock + 2.2
        self.finish()


class TopicCard(Timed):
    """Topic name written in, underline drawn, a body orbiting the card."""

    def construct(self):
        data = SPEC["data"]
        kicker = T(data.get("kicker", "NEET TOPIC"), 15, HILITE, "BOLD").shift(UP * 0.75)
        name = T(data.get("chapter", ""), 40, TEXT, "BOLD")
        if name.width > W - 0.8:
            name.scale_to_fit_width(W - 0.8)
        line = Line(LEFT * (W / 2 - 0.5), RIGHT * (W / 2 - 0.5), color=HILITE, stroke_width=4).shift(DOWN * 0.45)
        scope = T(data.get("scope", ""), 16).shift(DOWN * 0.8)
        orbit_r = (W / 2 - 0.25, 1.7)
        planet = Circle(radius=0.07, color=TEXT, fill_opacity=1)
        angle = ValueTracker(0.0)
        import numpy as np

        planet.add_updater(lambda m: m.move_to(np.array(
            [orbit_r[0] * np.cos(angle.get_value()), orbit_r[1] * np.sin(angle.get_value()), 0])))
        self.at(0.2, FadeIn(kicker, shift=DOWN * 0.2), run_time=0.5)
        self.at(self.clock, Write(name), run_time=0.9)
        self.at(self.clock, Create(line), FadeIn(scope), run_time=0.6)
        self.add(planet)
        rest = max(0.5, SPEC["duration"] - self.clock - 0.05)
        self.play(angle.animate.set_value(rest * 1.2), run_time=rest, rate_func=rate_functions.linear)
        self.clock += rest
        self.finish()


class Board(Timed):
    """Worked example on a board: formula, substitution, boxed answer."""

    def construct(self):
        from manim import SVGMobject, SurroundingRectangle, Rectangle

        data = SPEC["data"]
        board = RoundedRectangle(corner_radius=0.18, width=W - 0.15, height=3.85,
                                 color="#8D6E63", stroke_width=5, fill_color="#16241c", fill_opacity=0.92)
        chalk = "#F5F5F0"

        def load(path, color):
            m = SVGMobject(path)
            m.set_color(color)
            m.set_stroke(width=0)
            return m

        # One scale for every line (all were typeset at the same font size), so
        # the text size stays consistent: as large as the widest line allows.
        steps = [load(p, chalk) for p in data.get("svgs", [])]
        given = load(data["given_svg"], "#B0BEC5") if data.get("given_svg") else None
        if steps:
            ref_h = max(m.height for m in steps)
            factor = min(1.0 / ref_h, min((W - 0.6) / m.width for m in steps))
            for m in steps:
                m.scale(factor)
            if given:
                given.scale(factor * 0.75)
        if given and given.width > W - 0.6:
            given.scale_to_fit_width(W - 0.6)

        stack = VGroup(*([given] if given else []), *steps)
        stack.arrange(DOWN, buff=0.34)
        if stack.height > 3.4:
            stack.scale_to_fit_height(3.4)
        stack.move_to(ORIGIN)

        self.at(0.15, FadeIn(board, scale=0.96), run_time=0.5)
        if given:
            self.at(self.clock, Write(given), run_time=0.8)
        n = len(steps)
        for i, m in enumerate(steps):
            when = self.beat(i, self.clock + 0.6)
            # Leave time for the remaining lines and ~1.5s with the answer boxed.
            latest = SPEC["duration"] - (n - i) * 1.5 - 2.6
            when = max(self.clock, min(when, latest))
            self.at(when, Write(m), run_time=min(2.0, 0.9 + 0.08 * len(m.submobjects)))
        if steps:
            ans = steps[-1]
            ans.set_color(HILITE)
            box = SurroundingRectangle(ans, color=HILITE, buff=0.12, corner_radius=0.08, stroke_width=4)
            self.at(self.clock + 0.3, Create(box), run_time=0.6)
            self.at(self.clock + 0.2, Indicate(VGroup(ans, box), color=HILITE, scale_factor=1.08), run_time=0.9)
        self.finish()


class Checklist(Timed):
    """Items ticked off one at a time."""

    def construct(self):
        items = [str(x) for x in SPEC["data"]["items"]]
        rows = VGroup()
        for s in items:
            box = RoundedRectangle(corner_radius=0.05, width=0.28, height=0.28, color=HILITE, stroke_width=3)
            rows.add(VGroup(box, wrapped(s, 20, W - 1.2).next_to(box, RIGHT, buff=0.2)))
        rows.arrange(DOWN, aligned_edge=LEFT, buff=0.3)
        rows.scale(min(1, 3.4 / rows.height, (W - 0.4) / rows.width)).move_to(ORIGIN)
        for i, row in enumerate(rows):
            b = row[0]
            tick = VMobject(color=HILITE, stroke_width=5).set_points_as_corners(
                [b.get_left() + RIGHT * 0.05, b.get_bottom() + UP * 0.06, b.get_corner(UP + RIGHT)])
            self.at(self.beat(i, self.clock + 0.4), FadeIn(row, shift=RIGHT * 0.2), run_time=0.5)
            self.at(self.clock, Create(tick), run_time=0.3)
        self.finish()


class Graph(Timed):
    """Labelled nodes joined by arrows; a dot travels along each arrow."""

    def construct(self):
        import numpy as np

        data = SPEC["data"]
        names, edges = data["nodes"], data["edges"]
        n = len(names)
        # A node most edges touch goes in the middle; otherwise a ring.
        degree = [sum(i in (e["from"], e["to"]) for e in edges) for i in range(n)]
        hub = degree.index(max(degree)) if n > 3 and max(degree) >= 0.7 * len(edges) and max(degree) > 2 else None
        ring = [i for i in range(n) if i != hub]
        pos = {hub: ORIGIN} if hub is not None else {}
        for k, i in enumerate(ring):
            a = np.pi / 2 - 2 * np.pi * k / len(ring) + (np.pi / 4 if len(ring) == 4 else 0)
            pos[i] = np.array([(W / 2 - 0.72) * np.cos(a), 1.6 * np.sin(a), 0])
        nodes = []
        for i, name in enumerate(names):
            lab = wrapped(name, 17, 1.15)
            lab.scale(min(1, 1.2 / lab.width, 0.6 / lab.height))
            box = RoundedRectangle(corner_radius=0.12, width=lab.width + 0.24, height=lab.height + 0.24,
                                   color=HILITE if i == hub else TEXT, stroke_width=3,
                                   fill_color=HILITE if i == hub else TEXT, fill_opacity=0.14)
            nodes.append(VGroup(box, lab).move_to(pos[i]))

        def rim(i, toward):
            c, b = nodes[i].get_center(), nodes[i][0]
            v = toward - c
            v = v / (np.linalg.norm(v) or 1)
            t = min((b.width / 2 + 0.06) / (abs(v[0]) + 1e-6), (b.height / 2 + 0.06) / (abs(v[1]) + 1e-6))
            return c + v * t

        shown, caption = set(), None
        crowded = hub is None and n >= 5
        rt = min(0.5, SPEC["duration"] / (len(edges) * 4))
        for k, e in enumerate(edges):
            a, b = e["from"], e["to"]
            new = [i for i in (a, b) if i not in shown]
            when = self.beat(k, self.clock + 0.3)
            if new:
                self.at(when, *[GrowFromCenter(nodes[i]) for i in new], run_time=rt)
                shown.update(new)
            else:
                when = max(when, self.clock)
            p, q = rim(a, nodes[b].get_center()), rim(b, nodes[a].get_center())
            two_way = any(x["from"] == b and x["to"] == a for x in edges)
            if two_way:
                side = np.array([-(q - p)[1], (q - p)[0], 0])
                side = side / (np.linalg.norm(side) or 1) * 0.1
                p, q = p + side, q + side
            arrow = Arrow(p, q, buff=0, color=HILITE, stroke_width=4, max_tip_length_to_length_ratio=0.3)
            anims = [GrowArrow(arrow)]
            if e.get("label"):
                lab = T(e["label"], 13, HILITE)
                lab.scale(min(1, 1.1 / lab.width))
                back = RoundedRectangle(corner_radius=0.04, width=lab.width + 0.1, height=lab.height + 0.08,
                                        stroke_width=0, fill_color=THEME.get("bg", "#000000"), fill_opacity=0.9)
                mid = p + (q - p) * (0.3 if two_way else 0.5)
                if hub is None and not two_way:
                    # Beside the arrow, in the empty middle of the ring.
                    mid = mid * 0.62 if n > 2 else mid + UP * 0.22
                tag = VGroup(back, lab).move_to(mid)
                if crowded:
                    # No room beside every arrow: one caption in the middle,
                    # naming the arrow being drawn.
                    tag = lab.scale(1.4).move_to(ORIGIN)
                    if caption is not None:
                        self.remove(caption)
                    caption = tag
                anims.append(FadeIn(tag))
            elif caption is not None:
                self.remove(caption)
                caption = None
            self.at(max(when, self.clock), *anims, run_time=rt)
            dot = Dot(radius=0.07, color=TEXT)
            self.at(self.clock, MoveAlongPath(dot, Line(p, q)), run_time=rt)
            self.remove(dot)
        rest = [nodes[i] for i in range(n) if i not in shown]
        if rest:
            self.at(self.clock, *[FadeIn(m) for m in rest], run_time=0.4)
        if caption is not None:
            self.at(self.clock + 0.4, FadeOut(caption), run_time=0.3)
        self.finish()


class Plot(Timed):
    """A curve through the given points on labelled axes."""

    def construct(self):
        import numpy as np

        data = SPEC["data"]
        pts = data["points"]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, x1, y0, y1 = -W / 2 + 0.6, W / 2 - 0.3, -1.4, 1.5

        def at(x, y):
            return np.array([x0 + 0.1 + (x - min(xs)) / (max(xs) - min(xs)) * (x1 - x0 - 0.4),
                             y0 + 0.1 + (y - min(ys)) / ((max(ys) - min(ys)) or 1) * (y1 - y0 - 0.4), 0])

        ax = Arrow([x0, y0, 0], [x1, y0, 0], buff=0, color=TEXT, stroke_width=3, max_tip_length_to_length_ratio=0.05)
        ay = Arrow([x0, y0, 0], [x0, y1, 0], buff=0, color=TEXT, stroke_width=3, max_tip_length_to_length_ratio=0.05)
        xl = T(data["x_label"], 16)
        xl.scale(min(1, 3 / xl.width)).next_to(ax, DOWN, buff=0.12)
        yl = T(data["y_label"], 16).rotate(np.pi / 2)
        yl.scale(min(1, 2.6 / yl.height)).next_to(ay, LEFT, buff=0.12)
        if data.get("title"):
            head = T(data["title"], 18, HILITE)
            self.add(head.scale(min(1, (W - 0.4) / head.width)).to_edge(UP, buff=0.12))
        self.at(0.3, GrowArrow(ax), GrowArrow(ay), FadeIn(xl), FadeIn(yl), run_time=0.8)
        curve = VMobject(color=HILITE, stroke_width=5)
        corners = [at(*p) for p in pts]
        curve.set_points_as_corners(corners)
        self.at(self.beat(0, self.clock + 0.4), Create(curve), run_time=min(4, max(1, SPEC["duration"] * 0.3)))
        dot = Dot(radius=0.09, color=TEXT).move_to(corners[0])
        self.at(self.clock, FadeIn(dot), run_time=0.2)
        self.at(self.clock, MoveAlongPath(dot, curve), run_time=min(3, max(1, SPEC["duration"] * 0.2)))
        self.finish()


class Orbit(Timed):
    """Bodies circling a labelled centre, one ring at a time, with a key."""

    def construct(self):
        import numpy as np

        data = SPEC["data"]
        rings = data["rings"]
        cx = np.array([-W / 2 + 1.5, 0, 0])
        core = Circle(radius=0.34, color=HILITE, fill_color=HILITE, fill_opacity=0.9, stroke_width=0).move_to(cx)
        key = VGroup(wrapped(data["center"], 17, W - 3.15, HILITE))
        for r in rings:
            key.add(wrapped(f"{r['label']}: {r['count']}" if r["label"] else str(r["count"]), 17, W - 3.15))
        key.arrange(DOWN, aligned_edge=LEFT, buff=0.3)
        key.scale(min(1, 3.2 / key.height, (W - 3.1) / key.width))
        key.move_to(RIGHT * (W / 2 - 0.1 - key.width / 2))
        title = data.get("title")
        if title:
            head = T(title, 20, HILITE)
            head.scale(min(1, (W - 0.3) / head.width)).move_to(UP * 1.8)
            self.add(head)
            cx[1] = -0.25
            core.move_to(cx)
            key.scale(min(1, 2.8 / key.height)).set_y(-0.25)
        time = ValueTracker(0.0)

        self.at(0.3, GrowFromCenter(core), FadeIn(key[0]), run_time=0.7)
        rt = min(0.7, SPEC["duration"] / (len(rings) * 3))
        for k, r in enumerate(rings):
            radius = 0.6 + (1.38 - 0.62) * ((k + 1) / len(rings) if len(rings) > 1 else 0.6)
            path = Circle(radius=radius, color=TEXT, stroke_width=2, stroke_opacity=0.5).move_to(cx)
            dots = VGroup(*[Dot(radius=0.085 if r["count"] <= 12 else 0.05, color=TEXT) for _ in range(r["count"])])

            def place(group, radius=radius, k=k):
                for i, d in enumerate(group):
                    a = 2 * np.pi * i / len(group) + time.get_value() * 1.0 / (k + 1) + k * 0.4
                    d.move_to(cx + radius * np.array([np.cos(a), np.sin(a), 0]))

            place(dots)
            dots.add_updater(place)
            when = self.beat(k, self.clock + 0.3)
            gap = when - self.clock
            if gap > 0.05:
                self.play(time.animate.increment_value(gap), run_time=gap, rate_func=rate_functions.linear)
                self.clock += gap
            self.at(self.clock, Create(path), FadeIn(dots), FadeIn(key[k + 1]),
                    time.animate.increment_value(rt), run_time=rt)
        rest = SPEC["duration"] - self.clock - 0.05
        if rest > 0.1:
            self.play(time.animate.increment_value(rest), run_time=rest, rate_func=rate_functions.linear)
            self.clock += rest
        self.finish()
